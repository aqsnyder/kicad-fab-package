"""A small board with every pad shape on both sides and at several angles, written the way KiCad 9, 10 or 11 does it."""
import uuid

K9, K10, K11 = 20241229, 20260206, 20261031

LAYERS = ('(0 "F.Cu" signal) (2 "B.Cu" signal) (13 "F.Paste" user) (15 "B.Paste" user) '
          '(5 "F.SilkS" user "F.Silkscreen") (7 "B.SilkS" user "B.Silkscreen") (1 "F.Mask" user) '
          '(3 "B.Mask" user) (25 "Edge.Cuts" user) '
          '(31 "F.CrtYd" user "F.Courtyard") (29 "B.CrtYd" user "B.Courtyard") (35 "F.Fab" user) (33 "B.Fab" user)')
SMD = '(layers "%s.Cu" "%s.Mask" "%s.Paste")'
PTH = '(layers "*.Cu" "*.Mask") (remove_unused_layers no)'
PADS = {   # shape: (pad type and shape, the rest of the pad)
    'circle': ('smd circle', '(size 1.2 1.2) ' + SMD),
    'rect': ('smd rect', '(size 2 0.8) ' + SMD),
    'oval': ('smd oval', '(size 0.7 2.1) ' + SMD),
    'roundrect': ('smd roundrect', '(size 1.6 1) ' + SMD + ' (roundrect_rratio 0.25)'),
    'chamfered': ('smd roundrect', '(size 1.6 1.2) ' + SMD + ' (roundrect_rratio 0.4) (chamfer_ratio 0.3) '
                                   '(chamfer top_left bottom_right)'),
    'trapezoid': ('smd trapezoid', '(size 2 1.5) (rect_delta 0 0.8) ' + SMD),
    'custom': ('smd custom', '(size 0.6 0.6) ' + SMD + ' (options (clearance outline) (anchor circle)) (primitives '
               '(gr_poly (pts (xy 0 0) (xy 1.5 0.2) (xy 1.2 0.9)) (width 0.1) (fill yes)) '
               '(gr_arc (start 0 0) (mid -0.8 0.4) (end -1 1.2) (width 0.2)))'),
    'custom rect': ('smd custom', '(size 0.8 0.8) ' + SMD + ' (options (clearance outline) (anchor rect)) (primitives '
                    '(gr_line (start 0 0) (end 2 -1) (width 0.3)))'),
    'offset': ('thru_hole oval', '(size 2.4 1.4) (drill 0.8 (offset 0.6 0.1)) ' + PTH),
    'slot': ('thru_hole rect', '(size 0.9 0.9) (drill oval 0.6 1.6) ' + PTH),
}
PLACES = (('F', 0, 0), ('F', 45, 75), ('B', -90, 180), ('B', 17.5, 47.5))      # side, footprint angle, pad angle


def place(version, x, y, deg=0, sx=1, sy=1):
    if version < 20260616:
        return '(at %s %s %s)' % (x, y, deg)
    return '(transform (translate %s %s) (rotate %s) (scale %s %s))' % (x, y, deg, sx, sy)


def footprint(ref, where, body, side='F', fields=(), attr='(attr smd)'):
    """where: the text of place(); body: pads, graphics and models."""
    props = ''.join(' (property "%s" "%s" (at 0 0 0) (layer "%s.Fab") (effects (font (size 1 1) (thickness 0.15))))'
                    % (k, v, side) for k, v in [('Reference', ref), ('Value', 'v')] + list(fields))
    return '(footprint "Lib:FP" (layer "%s.Cu") (uuid "%s") %s%s %s %s (embedded_fonts no))' % (
        side, uuid.uuid5(uuid.NAMESPACE_OID, ref), where, props, attr, body)


def pad(shape, x, y, deg, side='F', number='1'):
    kind, rest = PADS[shape]
    return '(pad "%s" %s (at %s %s %s) %s)' % (number, kind, x, y, deg, rest.replace('%s', side))


def board(version, *items, setup='', head=''):
    return ('(kicad_pcb (version %d) (generator "pcbnew") (general (thickness 1.6) (legacy_teardrops no)) (paper "A4") '
            '(layers %s) (setup (pad_to_mask_clearance 0) %s) %s\n%s\n)\n'
            % (version, LAYERS, setup, head, '\n'.join(items)))


OUTLINE = '(gr_rect (start 5 5) (end 105 65) (stroke (width 0.1) (type solid)) (fill no) (layer "Edge.Cuts"))'


def pad_board(version):
    """One footprint per pad shape (a row) and per entry of PLACES (a column), each with a round courtyard."""
    out = [OUTLINE]
    for row, shape in enumerate(PADS):
        for col, (side, deg, pad_deg) in enumerate(PLACES):
            body = pad(shape, 1, 0.5, pad_deg, side) + ' (fp_circle (center 0.5 0) (end 2.5 1) (stroke (width 0.05) ' \
                   '(type solid)) (fill no) (layer "%s.CrtYd"))' % side
            out.append(footprint('U%d%d' % (row, col), place(version, 10 + 20 * col, 10 + 5 * row, deg), body, side))
    return board(version, *out)


# what pcbnew 10.0.9 says about pad_board(): (pad_box_mm, pad_extent_local_mm)
PCBNEW = {
    'U00': ((10.4, 9.9, 11.6, 11.1), (0.4, 1.6, -0.1, 1.1)),
    'U01': ((30.4607, 9.0464, 31.6607, 10.2464), (0.4051, 1.5949, -0.0949, 1.0949)),
    'U02': ((48.9, 10.4, 50.1, 11.6), (0.4, 1.6, -0.1, 1.1)),
    'U03': ((70.5041, 9.5762, 71.7041, 10.7762), (0.4023, 1.5977, -0.0977, 1.0977)),
    'U10': ((10, 15.1, 12, 15.9), (0, 2, 0.1, 0.9)),
    'U11': ((30.4155, 13.577, 31.7058, 15.7159), (-0.066, 2.066, -0.3464, 1.3464)),
    'U12': ((48.5, 15.6, 50.5, 16.4), (0.6, 1.4, -0.5, 1.5)),
    'U13': ((70.1336, 14.1686, 72.0746, 16.1837), (-0.066, 2.066, -0.3464, 1.3464)),
    'U20': ((10.65, 19.45, 11.35, 21.55), (0.65, 1.35, -0.55, 1.55)),
    'U21': ((30.0345, 19.1153, 32.0868, 20.1776), (0.303, 1.697, -0.4532, 1.4532)),
    'U22': ((49.15, 19.95, 49.85, 22.05), (-0.05, 2.05, 0.15, 0.85)),
    'U23': ((70.238, 19.3532, 71.9702, 20.9991), (0.303, 1.697, -0.4532, 1.4532)),
    'U30': ((10.2, 25, 11.8, 26), (0.2, 1.8, 0, 1)),
    'U31': ((30.4268, 23.8005, 31.6945, 25.4924), (0.1508, 1.8492, -0.2394, 1.2394)),
    'U32': ((48.7, 25.5, 50.3, 26.5), (0.5, 1.5, -0.3, 1.3)),
    'U33': ((70.2982, 24.3518, 71.91, 26.0006), (0.1508, 1.8492, -0.2394, 1.2394)),
    'U40': ((10.2, 29.9, 11.8, 31.1), (0.2, 1.8, -0.1, 1.1)),
    'U41': ((30.3672, 28.8268, 31.7541, 30.4661), (0.1872, 1.8128, -0.2438, 1.2438)),
    'U42': ((48.7, 30.4, 50.3, 31.6), (0.4, 1.6, -0.3, 1.3)),
    'U43': ((70.3644, 29.3796, 71.8437, 30.9727), (0.1872, 1.8128, -0.2438, 1.2438)),
    'U50': ((9.6, 34.75, 12.4, 36.25), (-0.4, 2.4, -0.25, 1.25)),
    'U51': ((30.1809, 33.4883, 32.1475, 36.1929), (0.1054, 2.5874, -0.4495, 1.8495)),
    'U52': ((48.1, 35.25, 50.9, 36.75), (0.25, 1.75, -0.9, 1.9)),
    'U53': ((70.1458, 34.2271, 72.6029, 36.715), (0.1054, 2.5874, -0.4495, 1.8495)),
    'U60': ((9.8856, 40.2, 12.55, 41.8), (-0.1144, 2.5496, 0.2026, 1.7986)),
    'U61': ((30.7607, 38.1993, 32.2906, 41.023), (0.398, 2.5389, -0.123, 2.1378)),
    'U62': ((47.95, 39.7, 50.6144, 41.3), (-0.2986, 1.2974, -0.6144, 2.0496)),
    'U63': ((70.7434, 39.1554, 72.6283, 41.8241), (0.398, 2.5389, -0.123, 2.1378)),
    'U70': ((10.6, 44.35, 13.15, 45.9), (0.6, 3.1488, -0.6488, 0.9)),
    'U71': ((30.4624, 42.3058, 31.5506, 45.1363), (0.4536, 2.382, -1.516, 1.0464)),
    'U72': ((47.35, 45.6, 49.9, 47.15), (0.6, 2.1488, 0.1, 2.6488)),
    'U73': ((70.5389, 42.876, 71.868, 45.7413), (0.4536, 2.382, -1.516, 1.0464)),
    'U80': ((10.4, 49.9, 12.8, 51.3), (0.4, 2.8, -0.1, 1.3)),
    'U81': ((30.4831, 47.9098, 32.142, 50.2757), (0.437, 2.7023, -0.663, 1.2362)),
    'U82': ((47.7, 50.2, 50.1, 51.6), (0.2, 1.6, -0.1, 2.3)),
    'U83': ((70.5454, 48.7327, 72.6209, 50.87), (0.437, 2.7023, -0.663, 1.2362)),
    'U90': ((10.55, 54.7, 11.45, 56.3), (0.55, 1.45, -0.3, 1.3)),
    'U91': ((30.2777, 54.0953, 31.8436, 55.1976), (0.3853, 1.6147, -0.1147, 1.1147)),
    'U92': ((49.05, 55.2, 49.95, 56.8), (0.2, 1.8, 0.05, 0.95)),
    'U93': ((70.4354, 54.5384, 71.7727, 55.8139), (0.3853, 1.6147, -0.1147, 1.1147)),
}
