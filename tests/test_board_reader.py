"""board_reader on small synthetic boards in the formats of KiCad 9, 10 and 11 (no KiCad)."""
import json
import os
import tempfile
import unittest

from kicad_fab_package import board_reader as br

from ._board import K9, K10, K11, OUTLINE, PCBNEW, board, footprint, pad, pad_board, place
from ._util import rmtree

VERSIONS = (K9, K10, K11)


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_brd_')
        self.addCleanup(rmtree, self.tmp)

    def read(self, text, project=None):
        p = os.path.join(self.tmp, 'b.kicad_pcb')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        if project is not None:
            with open(os.path.join(self.tmp, 'b.kicad_pro'), 'w', encoding='utf-8') as f:
                f.write(project)
        return br.read_board(p)

    def one(self, body, version=K11, where=None, **kw):
        """The record of a board's only footprint, at (50, 40) unless where says otherwise."""
        fp = footprint('U1', where or place(version, 50, 40), body, **kw)
        return self.read(board(version, OUTLINE, fp))['footprints'][0]

    def near(self, got, want, tolerance=2e-6, msg=None):
        self.assertEqual(len(got), len(want), msg)
        for a, b in zip(got, want):
            self.assertAlmostEqual(a, b, delta=tolerance, msg='%s: %s, not %s' % (msg, got, want))


class PadShapesTest(ReaderTest):
    def test_every_shape_as_pcbnew_has_it(self):
        for version in VERSIONS:
            fps = {f['ref']: f for f in self.read(pad_board(version))['footprints']}
            self.assertEqual(set(fps), set(PCBNEW))
            for ref, (box, ext) in PCBNEW.items():
                self.near(fps[ref]['pad_box_mm'], box, 0.0007, '%d %s box' % (version, ref))
                self.near(fps[ref]['pad_extent_local_mm'], ext, 0.0055, '%d %s extent' % (version, ref))

    def test_extents_by_hand(self):
        def pad_(rest, kind='smd'):
            return '(pad "1" %s %s (layers "F.Cu"))' % (kind, rest)
        for rest, box in (
                ('rect (at 1 2) (size 2 1)', (50, 41.5, 52, 42.5)),
                ('rect (at 1 2 90) (size 2 1)', (50.5, 41, 51.5, 43)),
                ('oval (at 0 0 45) (size 3 1)', (50 - 1.207107, 40 - 1.207107, 50 + 1.207107, 40 + 1.207107)),
                ('trapezoid (at 0 0) (size 2 1) (rect_delta 0.4 0)', (49, 39.3, 51, 40.7)),
                ('trapezoid (at 0 0) (size 2 1) (rect_delta 0 0.4)', (48.8, 39.5, 51.2, 40.5)),
                # turned by 45 degrees a round corner sticks out by its radius, a cut one by the middle of the cut
                ('roundrect (at 0 0 45) (size 2 2) (roundrect_rratio 0.25)',
                 [50 - 1.207107, 40 - 1.207107, 50 + 1.207107, 40 + 1.207107]),
                ('roundrect (at 0 0 45) (size 2 2) (roundrect_rratio 0) (chamfer_ratio 0.5) '
                 '(chamfer top_left top_right bottom_left bottom_right)',
                 [50 - 0.707107, 40 - 0.707107, 50 + 0.707107, 40 + 0.707107])):
            self.near(self.one(pad_(rest))['pad_box_mm'], box, msg=rest)

    def test_a_chamfer_larger_than_the_corner_radius(self):
        fp = self.one('(pad "1" smd roundrect (at 0 0) (size 2 1) (layers "F.Cu") (roundrect_rratio 0.5) '
                      '(chamfer_ratio 0.45) (chamfer top_left bottom_left))')
        self.near(fp['pad_box_mm'], (49, 39.5, 51, 40.5))

    def test_custom_pad(self):
        custom = ('(pad "1" smd custom (at 0 0 90) (size 1 %s) (layers "F.Cu") (options (clearance outline) '
                  '(anchor %s)) (primitives (gr_line (start 0 0) (end 2 0) (width 0.4)) '
                  '(gr_bbox (start -9 -9) (end 9 9))))')
        self.near(self.one(custom % (1, 'circle'))['pad_box_mm'], (49.5, 37.8, 50.5, 40.5))
        self.near(self.one(custom % (3, 'rect'))['pad_box_mm'], (48.5, 37.8, 51.5, 40.5))
        self.near(self.one(custom % (3, 'circle'))['pad_box_mm'], (49.5, 37.8, 50.5, 40.5))    # round, of the x size

    def test_the_offset_moves_the_copper_not_the_hole(self):
        fp = self.one('(pad "1" thru_hole circle (at 0 0) (size 1 1) (drill 0.6 (offset 1 0)) (layers "*.Cu"))')
        self.near(fp['pad_box_mm'], (49.7, 39.5, 51.5, 40.5))
        self.near(fp['pad_extent_local_mm'], (-0.3, 1.5, -0.5, 0.5))

    def test_a_pad_stack_counts_every_layer(self):
        fp = self.one('(pad "1" thru_hole circle (at 0 0) (size 1 1) (drill 0.6) (layers "*.Cu") (padstack '
                      '(mode front_inner_back) (layer "Inner" (shape circle) (size 0.8 0.8)) (layer "B.Cu" (shape rect) '
                      '(size 3 2) (offset 0.5 0))))')
        self.near(fp['pad_box_mm'], (49, 39, 52, 41))

    def test_turned_and_bottom_side_footprints(self):
        body = '(pad "1" smd rect (at 3 1 %s) (size 2 1) (layers "B.Cu"))'
        for version in VERSIONS:
            fp = self.one(body % 90, version, place(version, 50, 40, 90), side='B')
            self.assertEqual((fp['side'], fp['orientation'], fp['pos_mm']), ('B', 90, [50, 40]))
            self.near(fp['pad1_mm'], (51, 37))                      # counter-clockwise on the screen
            self.near(fp['pad_box_mm'], (50.5, 36, 51.5, 38))
            self.near(fp['pad_extent_local_mm'], (2, 4, 0.5, 1.5))
            self.assertEqual(fp['pad_size_source'], {'bbox': 1})
            fp = self.one(body % 30, version, place(version, 50, 40, 30), side='B')
            self.near(fp['pad_extent_local_mm'], (2, 4, 0.5, 1.5))
            self.assertEqual(fp['pad_size_source'], {'polygon': 1})


class ScaledFootprintTest(ReaderTest):
    """KiCad 11 can scale a footprint. The rules are those of its own Gerber and IPC-2581 files."""

    def scaled(self, body, sx, sy, deg=0):
        return self.one(body, K11, place(K11, 50, 40, deg, sx, sy))

    def test_positions_and_sizes(self):
        body = '(pad "1" smd rect (at 3 1 %s) (size 2 1) (layers "F.Cu"))'
        fp = self.scaled(body % 0, 2, 2)
        self.near(fp['pad1_mm'], (56, 42))
        self.near(fp['pad_box_mm'], (54, 41, 58, 43))
        self.near(self.scaled(body % 0, 2, 0.5)['pad_box_mm'], (54, 40.25, 58, 40.75))
        self.near(self.scaled(body % 90, 2, 0.5)['pad_box_mm'], (55, 40, 57, 41))     # the pad is turned in its part
        self.near(self.scaled(body % 90, 2, 0.5, 90)['pad_box_mm'], (50.25, 32, 50.75, 36))      # ... with it

    def test_round_things_take_the_mean_scale(self):
        fp = self.scaled('(pad "1" thru_hole circle (at 1 1) (size 1 1) (drill 0.5) (layers "*.Cu"))', 2, 1)
        self.near(fp['pad_box_mm'], (52 - 0.75, 41 - 0.75, 52 + 0.75, 41 + 0.75))
        fp = self.scaled('(pad "1" thru_hole rect (at 0 0) (size 1 1) (drill oval 0.6 0.8) (layers "*.Cu"))', 2, 1)
        self.assertEqual(fp['slots'], [['1', 1.2, 0.8]])

    def test_corner_radius_and_trapezoid_delta_are_not_scaled(self):
        # turned by 45 degrees: the reach of a corner is (half side - r) * sqrt 2 + r, r = 0.25 at scale 1 and 2
        fp = self.scaled('(pad "1" smd roundrect (at 0 0 45) (size 1 1) (layers "F.Cu") (roundrect_rratio 0.25))', 2, 2)
        reach = 0.75 * 2 ** 0.5 + 0.25
        self.near(fp['pad_box_mm'], (50 - reach, 40 - reach, 50 + reach, 40 + reach))
        fp = self.scaled('(pad "1" smd trapezoid (at 0 0) (size 2 1) (rect_delta 0.4 0) (layers "F.Cu"))', 2, 2)
        self.near(fp['pad_box_mm'], (48, 38.8, 52, 41.2))

    def test_custom_primitives_keep_their_line_width(self):
        fp = self.scaled('(pad "1" smd custom (at 0 0) (size 0.2 0.2) (layers "F.Cu") (options (clearance outline) '
                         '(anchor circle)) (primitives (gr_line (start 0 0) (end 2 0) (width 0.4))))', 2, 2)
        self.near(fp['pad_box_mm'], (49.8, 39.8, 54.2, 40.2))

    def test_courtyard(self):
        fp = self.scaled('(fp_circle (center 0 0) (end 1 0) (stroke (width 0.1) (type solid)) (fill no) '
                         '(layer "F.CrtYd"))', 2, 1)
        self.near(fp['courtyard_box_mm'], (50 - 2.075, 40 - 1.075, 50 + 2.075, 40 + 1.075))


class GraphicsTest(ReaderTest):
    def edge(self, *shapes, version=K10):
        return self.read(board(version, *shapes))['edge_centreline_mm']

    def test_outline_box_is_the_centre_line(self):
        w = '(stroke (width 0.2) (type solid))'
        for shapes, box in (
                (['(gr_line (start 1 2) (end 11 2) %s (layer "Edge.Cuts"))' % w,
                  '(gr_line (start 11 2) (end 11 8) %s (layer "Edge.Cuts"))' % w], (1, 2, 11, 8)),
                (['(gr_circle (center 10 10) (end 13 14) %s (fill no) (layer "Edge.Cuts"))' % w], (5, 5, 15, 15)),
                # three quarters of a circle about (10, 10), and the short way round
                (['(gr_arc (start 15 10) (mid 6.464466 13.535534) (end 10 5) %s (layer "Edge.Cuts"))' % w],
                 (5, 5, 15, 15)),
                (['(gr_arc (start 15 10) (mid 13.535534 6.464466) (end 10 5) %s (layer "Edge.Cuts"))' % w],
                 (10, 5, 15, 10)),
                (['(gr_poly (pts (xy 1 1) (xy 9 2) (xy 4 7)) %s (fill no) (layer "Edge.Cuts"))' % w], (1, 1, 9, 7)),
                (['(gr_curve (pts (xy 0 0) (xy 0 4) (xy 8 4) (xy 8 0)) %s (layer "Edge.Cuts"))' % w], (0, 0, 8, 3)),
                (['(gr_rect (start 1 2) (end 11 8) %s (fill no) (layer "Edge.Cuts"))' % w,
                  '(gr_line (start -50 0) (end 50 0) %s (layer "Dwgs.User"))' % w], (1, 2, 11, 8))):
            self.near(self.edge(*shapes), box, 1e-5, shapes[0])

    def test_kicad_11_ellipses(self):
        w = '(stroke (width 0.2) (type solid)) (layer "Edge.Cuts")'
        e = '(center 10 10) (major_radius 4) (minor_radius 2) '
        self.near(self.edge('(gr_ellipse %s (rotation_angle 90) %s)' % (e, w), version=K11), (8, 6, 12, 14))
        self.near(self.edge('(gr_ellipse_arc %s (rotation_angle 0) (start_angle 0) (end_angle 90) %s)' % (e, w),
                            version=K11), (10, 10, 14, 12))

    def test_an_outline_in_a_footprint_counts(self):
        cut = '(fp_line (start 0 0) (end 10 0) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))'
        for version in VERSIONS:
            got = self.edge(footprint('J1', place(version, 20, 30, 90), cut), version=version)
            self.near(got, (20, 20, 20, 30))

    def test_paste_and_courtyard_graphics(self):
        def rect(width, fill, layer='F.Paste'):
            return ('(fp_rect (start 0 0) (end 2 1) (stroke (width %s) (type solid)) (fill %s) (layer "%s") '
                    '(uuid "00000000-0000-4000-8000-000000000001"))' % (width, fill, layer))
        fp = self.one(rect(0, 'yes') + rect(0.1, 'no', 'F.CrtYd') + rect(0, 'no', 'B.CrtYd') + rect(9, 'no', 'F.Fab'))
        self.assertEqual([(g['layer'], g['class'], g['uuid'][-1]) for g in fp['paste_graphics']],
                         [('F.Paste', 'PCB_SHAPE', '1')])
        self.near(fp['paste_graphics'][0]['bbox_mm'], (50, 40, 52, 41))
        # KiCad draws an unfilled shape of width 0 with a line of 0.1 mm
        self.near(fp['courtyard_box_mm'], (49.95, 39.95, 52.05, 41.05))
        out = self.read(board(K10, OUTLINE, '(gr_text "paste" (at 20 20) (layer "B.Paste") (uuid "u-1") (effects '
                                            '(font (size 1 1) (thickness 0.15))))',
                              '(gr_circle (center 9 9) (end 9 10) (stroke (width 0) (type solid)) (fill yes) '
                              '(layer "F.Paste"))'))
        text, disc = sorted(out['board_paste_graphics'], key=lambda g: g['layer'])
        self.assertEqual((text['class'], disc['class']), ('PCB_TEXT', 'PCB_SHAPE'))
        self.near(text['bbox_mm'], (18, 19.5, 22, 20.5), 0.5)                          # an estimate
        self.near(disc['bbox_mm'], (8, 8, 10, 10))


class RecordTest(ReaderTest):
    PADS = ('(pad "2" smd rect (at 0 0) (size 1 1) (layers "F.Cu" "F.Mask")) '
            '(pad "A1" thru_hole circle (at 2 0) (size 1 1) (drill 0.6) (layers "*.Cu" "*.Mask")) '
            '(pad "1" smd rect (at 4 0) (size 1 1) (layers "F.Cu" "F.Paste" "F.Mask")) '
            '(pad "1" smd rect (at 6 0) (size 1 1) (layers "F.Paste")) '
            '(pad "" np_thru_hole oval (at 8 0) (size 1 2) (drill oval 1 2) (layers "*.Cu" "*.Mask"))')

    def test_footprint_facts(self):
        for version in VERSIONS:
            fp = self.one(self.PADS, version, attr='(attr through_hole exclude_from_pos_files exclude_from_bom dnp)',
                          fields=[('MPN', 'X{slash}1'), ('MANUFACTURER', 'Acme')])
            self.assertEqual((fp['ref'], fp['fpid'], fp['kind'], fp['side']), ('U1', 'Lib:FP', 'TH', 'F'))
            self.assertEqual((fp['dnp'], fp['exclude_bom'], fp['exclude_pos'], fp['board_only']),
                             (True, True, True, False))
            self.assertEqual((fp['mpn'], fp['manufacturer']), ('X/1', 'Acme'))
            self.assertEqual((fp['n_pads'], fp['pth_pads'], fp['npth_pads']), (5, 1, 1))
            self.assertEqual(fp['slots'], [['', 1, 2]])
            self.assertEqual((fp['pad1_mm'], fp['pad1_count']), ([54, 40], 2))    # "1" before "A1"; a paste-only pad
            self.assertEqual(fp['paste_pads'], [['1', 'F.Paste'], ['', 'F.Paste']])     # ... has no number
        fp = self.one('', attr='(attr board_only exclude_from_pos_files)')
        self.assertEqual((fp['kind'], fp['board_only'], fp['n_pads'], fp['pad_box_mm'], fp['pad1_mm']),
                         ('unspecified', True, 0, None, None))

    def test_field_text(self):
        fields = [('A', '${MPN} ${REFERENCE}'), ('MPN', '${BOARDVAR}-${PROJVAR}'), ('Manufacturer', 'a \\"b\\" ${NOPE}')]
        fp = self.read(board(K10, OUTLINE, footprint('U1', place(K10, 1, 1), '', fields=fields),
                             head='(property "BOARDVAR" "from {the} board")'),
                       json.dumps({'text_variables': {'PROJVAR': 'p'}}))['footprints'][0]
        self.assertEqual((fp['mpn'], fp['manufacturer']), ('from {the} board-p', 'a "b" ${NOPE}'))

    def test_models(self):
        xyz = '(offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0))'
        fp = self.one('(model "${KICAD11_3DMODEL_DIR}/a.step" %s) (model "b.wrl" (hide yes) %s) (model (type extruded) '
                      '(overall_height 5) (layer auto))' % (xyz, xyz))
        self.assertEqual(fp['models'], [{'file': '${KICAD11_3DMODEL_DIR}/a.step', 'show': True},
                                        {'file': 'b.wrl', 'show': False}, {'file': None, 'show': True}])

    def test_board_facts(self):
        out = self.read(board(K10, OUTLINE, setup='(aux_axis_origin 12.5 99.25) (grid_origin 3 4)',
                              head='(property "REVISION" "1.2")'))
        self.assertEqual(out['aux_origin_mm'], [12.5, 99.25])
        self.assertEqual(out['grid_origin_mm'], [3, 4])
        self.assertEqual((out['copper_layers'], out['thickness_mm'], out['properties']), (2, 1.6, {'REVISION': '1.2'}))
        self.assertEqual((out['footprints'], out['vias'], out['board_paste_graphics']), ([], [], []))
        self.assertEqual(self.read(board(K10, OUTLINE))['aux_origin_mm'], [0, 0])

    def test_vias(self):
        def via(rest='', kind=''):
            return '(via %s (at 10 20) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") %s (net 0))' % (kind, rest)
        out = self.read(board(K10, OUTLINE, via(), via('(capping yes) (filling yes)'), via('(capping no) (filling no)'),
                              via(kind='blind'), via(kind='micro')))['vias']
        self.assertEqual([(v['GetFillingMode'], v['GetCappingMode']) for v in out[:3]],
                         [('0', '0'), ('1', '1'), ('2', '2')])                  # as the board, yes, no
        self.assertEqual([v['type'] for v in out], [4, 4, 4, 2, 1])
        self.assertEqual((out[0]['pos_mm'], out[0]['drill_mm']), ([10, 20], 0.3))
        old = self.read(board(K9, OUTLINE, via()))['vias'][0]
        self.assertEqual((old['GetFillingMode'], old['GetCappingMode']), ('2', '2'))     # KiCad 9 cannot fill a via

    def test_a_kicad_9_file_with_a_missing_bracket(self):
        broken = pad('rect', 0, 0, 0)[:-1] + ('(teardrops (best_length_ratio 0.5) (curved_edges no)filter_ratio 0.9) '
                                              '(enabled yes)))')
        out = self.read(board(K9, OUTLINE, footprint('U1', place(K9, 1, 1), broken),
                              footprint('U2', place(K9, 2, 2), pad('rect', 0, 0, 0))))
        self.assertEqual([(f['ref'], f['n_pads']) for f in out['footprints']], [('U1', 1), ('U2', 1)])

    def test_refusals(self):
        for text, why in ((board(20221018, OUTLINE), 'older than KiCad 8'), ('(kicad_sch (version 20250114))', 'not a'),
                          ('(kicad_pcb)', 'not a'), (board(K10), 'no Edge.Cuts')):
            with self.assertRaises(br.BoardFormatError) as e:
                self.read(text)
            self.assertIn(why, str(e.exception))


if __name__ == '__main__':
    unittest.main()
