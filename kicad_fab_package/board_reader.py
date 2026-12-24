"""Board facts from the .kicad_pcb file itself: the record of export_fab.pcbnew_dump() without KiCad's pcbnew module.

KiCad 11 has no pcbnew module any more, so kicad-fab-export reads the board file with this one there. It is a library
module, standard library only.

read_board(path)          -> the record (see export_fab.pcbnew_dump), from a board saved by KiCad 9, 10 or 11
plated_holes(text)        -> where the copper of each plated hole is
scaled_custom_pads(text)  -> the footprints that KiCad 11.0.0 RC1 plots at a wrong size

The numbers are KiCad's own (integer nanometres, rounded where KiCad rounds), with two differences:
  - the pad extents of a part at an angle other than a multiple of 90 degrees, and of custom pads, are exact. pcbnew
    gives them from a polygon inside the round corners, up to 0.01 mm smaller;
  - the box of a text on a paste or courtyard layer is estimated: the font metrics are not in the file.

A footprint's place is (at x y angle) up to KiCad 10 and (transform (translate x y) (rotate a) (scale sx sy)) from
KiCad 11 on. Its pads and graphics are in the footprint's frame: scaled, then rotated, then moved. A pad's angle is
absolute, its size and shape are in the pad's own frame.
"""
import json
import math
import os
import re

try:
    from . import sexp
except ImportError:  # imported as a plain module from its folder
    import sexp  # noqa: F401

MIN_FORMAT = 20240108        # KiCad 8: the oldest format with the item names read here
KNOWN_FORMAT = 20261031      # KiCad 11
VIA_PROTECTION_FORMAT = 20250228     # an older file has no filling / capping tokens: "no", not "as the board"
PASTE_LAYERS = ('F.Paste', 'B.Paste')
COURTYARD_LAYERS = ('F.CrtYd', 'B.CrtYd')
SHAPES = {'line', 'rect', 'circle', 'arc', 'poly', 'curve', 'ellipse', 'ellipse_arc'}
CLASSES = {'text': 'PCB_TEXT', 'text_box': 'PCB_TEXTBOX', 'table': 'PCB_TABLE', 'image': 'PCB_REFERENCE_IMAGE',
           'barcode': 'BARCODE', 'target': 'PCB_TARGET', 'dimension': 'PCB_DIMENSION'}
DIMENSIONS = {'aligned': 'PCB_DIM_ALIGNED', 'orthogonal': 'PCB_DIM_ORTHOGONAL', 'leader': 'PCB_DIM_LEADER',
              'center': 'PCB_DIM_CENTER', 'radial': 'PCB_DIM_RADIAL'}
VIA_TYPES = {'micro': 1, 'blind': 2, 'buried': 3}      # KiCad 10's VIATYPE; 4 = through
ESCAPES = {'dblquote': '"', 'quote': "'", 'lt': '<', 'gt': '>', 'backslash': '\\', 'slash': '/', 'bar': '|',
           'comma': ',', 'colon': ':', 'space': ' ', 'dollar': '$', 'tab': '\t', 'return': '\n', 'brace': '{'}


class BoardFormatError(Exception):
    pass


# ---------------------------------------------------------------------------------------------- tokens and numbers
def kiround(v):
    """KiCad's KiROUND: to the nearest integer, halves away from zero."""
    return int(v + 0.5) if v >= 0 else -int(0.5 - v)


def nm(token):
    return kiround(float(token) * 1e6)


def unquote(token):
    if token[:1] != '"':
        return token
    return re.sub(r'\\(.)', lambda m: {'n': '\n', 'r': '\r', 't': '\t'}.get(m.group(1), m.group(1)), token[1:-1],
                  flags=re.S)


def atom(node, key, default=None):
    """The first value of node's child (key value ...), unquoted."""
    c = sexp.get(node, key)
    return unquote(c[1]) if c is not None and len(c) > 1 and isinstance(c[1], str) else default


def point(node, key):
    """The first two values of node's child (key x y ...) in nm, or None."""
    c = sexp.get(node, key)
    return (nm(c[1]), nm(c[2])) if c is not None else None


def flag(node, key):
    """True for (key yes), (key) and a bare key."""
    c = sexp.get(node, key)
    return key in node[1:] or (c is not None and c[1:2] != ['no'])


def unescape(text):
    """KiCad's {slash}, {quote}, ... in a shown text; the braces of ${...}, ~{...}, ^{...} and _{...} stay."""
    return re.sub(r'(?<![$~^_])\{(%s)\}' % '|'.join(ESCAPES), lambda m: ESCAPES[m.group(1)], text)


# ---------------------------------------------------------------------------------------------- frames
def _cos_sin(deg):
    """cos and sin of an angle in degrees, exact at multiples of 90."""
    q = deg / 90.0
    if q == int(q):
        return ((1, 0), (0, 1), (-1, 0), (0, -1))[int(q) % 4]
    return math.cos(math.radians(deg)), math.sin(math.radians(deg))


def normalize_180(deg):
    while deg <= -180:
        deg += 360
    while deg > 180:
        deg -= 360
    return deg


def right_angle(deg):
    return abs(deg / 90.0 - round(deg / 90.0)) < 1e-6


class Frame:
    """An item's frame on the board: scale, then rotate (KiCad's sense: counter-clockwise on a screen with y down),
    then move. x, y in nm."""

    def __init__(self, x=0, y=0, deg=0.0, sx=1.0, sy=1.0):
        self.x, self.y, self.deg, self.sx, self.sy = x, y, deg, sx, sy
        self.c, self.s = _cos_sin(deg)
        self.mean = sx if sx == sy else (sx + sy) / 2.0      # KiCad's scale for widths and round things

    def vector(self, x, y):
        x, y = x * self.sx, y * self.sy
        return x * self.c + y * self.s, y * self.c - x * self.s

    def point(self, x, y):
        x, y = self.vector(x, y)
        return self.x + x, self.y + y

    def curve(self, e):
        """The curve e (see below) of this frame, on the board."""
        x, y, ux, uy, vx, vy, t0, t1, r = e
        return self.point(x, y) + self.vector(ux, uy) + self.vector(vx, vy) + (t0, t1, r if self.mean == 1 else
                                                                                kiround(2 * r * self.mean) / 2.0)


# Every outline is a list of curves (x, y, ux, uy, vx, vy, t0, t1, r): the points (x, y) + u cos t + v sin t for t0 <= t
# <= t1, drawn with a round pen of radius r. A corner or line end has u = v = 0; straight lines need no curve, because
# only the extents are asked for. An affine map of a frame maps the curve's vectors, so circles, arcs and ellipses stay
# exact at any angle and with any scale.
def dot(x, y, r=0):
    return x, y, 0, 0, 0, 0, 0, 0, r


def circle(x, y, radius, r=0):
    return x, y, radius, 0, 0, radius, 0, 2 * math.pi, r


def arc_through(start, mid, end, r=0):
    """The arc from start over mid to end."""
    (ax, ay), (bx, by), (cx, cy) = start, mid, end
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-3:
        return [dot(ax, ay, r), dot(bx, by, r), dot(cx, cy, r)]
    a2, b2, c2 = (ax - cx) ** 2 + (ay - cy) ** 2, (bx - cx) ** 2 + (by - cy) ** 2, 0.0     # about the end point
    x = cx + (a2 * (by - cy) + b2 * (cy - ay) + c2) / d
    y = cy + (a2 * (cx - bx) + b2 * (ax - cx) + c2) / d
    radius = math.hypot(ax - x, ay - y)
    t0, tm, t1 = (math.atan2(q - y, p - x) for p, q in (start, mid, end))
    tau = 2 * math.pi
    if (tm - t0) % tau > (t1 - t0) % tau:
        t0, t1 = t1, t0
    return [(x, y, radius, 0, 0, radius, t0, t0 + (t1 - t0) % tau, r), dot(ax, ay, r), dot(cx, cy, r)]


def extent(curves):
    """[x0, y0, x1, y1] of the curves."""
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for x, y, ux, uy, vx, vy, t0, t1, r in curves:
        if not (ux or uy or vx or vy):
            xs, ys = (x,), (y,)
        else:
            xs, ys = [], []
            for ts, vals, c, u, v in ((math.atan2(vx, ux), xs, x, ux, vx), (math.atan2(vy, uy), ys, y, uy, vy)):
                for t in (t0, t1):
                    vals.append(c + u * math.cos(t) + v * math.sin(t))
                for t, sign in ((ts, 1), (ts + math.pi, -1)):         # the two turning points, when on the curve
                    if (t - t0) % (2 * math.pi) <= t1 - t0:
                        vals.append(c + sign * math.hypot(u, v))
        x0, x1 = min(x0, min(xs) - r), max(x1, max(xs) + r)
        y0, y1 = min(y0, min(ys) - r), max(y1, max(ys) + r)
    return [x0, y0, x1, y1]


def merge(boxes):
    """The box around the boxes, or None."""
    boxes = [b for b in boxes if b]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
            max(b[3] for b in boxes)] if boxes else None


def _mm(box):
    return [kiround(v) / 1e6 for v in box] if box else None


# ---------------------------------------------------------------------------------------------- graphics
def stroke_width(node):
    """A shape's line width in nm. Like KiCad, a shape that is not filled gets 0.1 mm when the file says 0."""
    c = sexp.get(sexp.get(node, 'stroke') or node, 'width')
    width = nm(c[1]) if c is not None else 0
    if width > 0:
        return width
    filled = atom(node, 'fill') not in ('no', 'none') if sexp.get(node, 'fill') else node[0][3:] in (
        'rect', 'circle', 'poly')
    return 0 if filled else 100000


def _pts(node, r):
    """The curves of a (pts ...) list: points and arcs."""
    out = []
    for c in (sexp.get(node, 'pts') or [None])[1:]:
        if c[0] == 'xy':
            out.append(dot(nm(c[1]), nm(c[2]), r))
        elif c[0] == 'arc':
            out += arc_through(point(c, 'start'), point(c, 'mid'), point(c, 'end'), r)
    return out


def shape_curves(node, pen=True):
    """The curves of a gr_ / fp_ shape or a pad primitive in its own frame; pen=False: of its centre line."""
    kind = node[0].split('_', 1)[1]
    r = stroke_width(node) // 2 if pen else 0
    if kind == 'poly':
        return _pts(node, r)
    if kind == 'curve':
        p = [(nm(c[1]), nm(c[2])) for c in sexp.getall(sexp.get(node, 'pts'), 'xy')]
        n = 200
        return [dot(*[sum(w * q[k] for w, q in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), p))
                      for k in (0, 1)], r=r) for t in (i / n for i in range(n + 1))]
    if kind in ('circle', 'ellipse', 'ellipse_arc'):
        x, y = point(node, 'center')
        if kind == 'circle':
            ex, ey = point(node, 'end')
            return [circle(x, y, kiround(math.hypot(ex - x, ey - y)), r)]
        a, b = nm(atom(node, 'major_radius')), nm(atom(node, 'minor_radius'))
        rot = math.radians(float(atom(node, 'rotation_angle', '0')))
        t0, t1 = 0.0, 2 * math.pi
        if kind == 'ellipse_arc':
            t0, t1 = (math.radians(float(atom(node, k))) for k in ('start_angle', 'end_angle'))
            t1 = t0 + ((t1 - t0) % (2 * math.pi) or 2 * math.pi)
        return [(x, y, a * math.cos(rot), a * math.sin(rot), -b * math.sin(rot), b * math.cos(rot), t0, t1, r)]
    start, end = point(node, 'start'), point(node, 'end')
    if kind == 'arc':
        return arc_through(start, point(node, 'mid'), end, r)
    if kind == 'rect':
        x0, x1, y0, y1 = min(start[0], end[0]), max(start[0], end[0]), min(start[1], end[1]), max(start[1], end[1])
        q = min(nm(atom(node, 'radius', '0')), (x1 - x0) // 2, (y1 - y0) // 2)
        return [circle(x, y, q, r) if q else dot(x, y, r) for x in (x0 + q, x1 - q) for y in (y0 + q, y1 - q)]
    return [dot(start[0], start[1], r), dot(end[0], end[1], r)]


def _text_box(node, frame):
    """An estimated box of a text: 0.95 of its size per character, on a line pitch of 1.62 sizes."""
    eff = sexp.get(node, 'effects') or ['effects']
    font = sexp.get(eff, 'font') or ['font']
    size = point(font, 'size') or (1000000, 1000000)         # (size height width)
    lines = unescape(unquote(node[2] if node[0] == 'fp_text' else node[1])).split('\n')
    w = max(len(s) for s in lines) * 0.95 * size[1] * frame.mean
    h = (size[0] + (len(lines) - 1) * 1.62 * size[0]) * frame.mean
    just = sexp.get(eff, 'justify') or []
    left, top = -w / 2, -h / 2
    if 'left' in just or 'right' in just:
        left = 0 if ('left' in just) != ('mirror' in just) else -w
    if 'top' in just or 'bottom' in just:
        top = 0 if 'top' in just else -h
    at = sexp.get(node, 'at')
    x, y = frame.point(nm(at[1]), nm(at[2]))
    deg = float(at[3]) if len(at) > 3 and at[3] != 'unlocked' else 0.0
    if node[0] == 'fp_text' and 'unlocked' not in at and not -90 < normalize_180(deg) <= 90:
        deg += 180                                            # a footprint's text is kept upright
    turn = Frame(x, y, deg)
    return extent([turn.curve(dot(a, b)) for a in (left, left + w) for b in (top, top + h)])


def _all_points(node):
    """Every point written in an item: the fallback for items that are neither shapes nor texts."""
    out = []
    for c in node[1:]:
        if isinstance(c, list) and c:
            if c[0] in ('xy', 'at', 'start', 'mid', 'end', 'center') and len(c) > 2:
                out.append(dot(nm(c[1]), nm(c[2])))
            else:
                out += _all_points(c)
    return out


def graphic(node, frame):
    """(kind, layer, box in nm) of a board or footprint graphic, or None for an item that is not one. The box is given
    for the paste and courtyard layers only."""
    head = node[0]
    kind = head[3:] if head[:3] in ('gr_', 'fp_') else head
    if kind not in SHAPES and kind not in CLASSES:
        return None
    layers = sexp.get(node, 'layer') or sexp.get(node, 'layers')
    layer = unquote(layers[1]) if layers and len(layers) > 1 else None
    box = None
    if layer in PASTE_LAYERS or layer in COURTYARD_LAYERS:
        if kind in SHAPES:
            box = extent([frame.curve(e) for e in shape_curves(node)])
        elif kind == 'text':
            box = _text_box(node, frame)
        else:
            box = extent([frame.curve(e) for e in _all_points(node)] or [dot(frame.x, frame.y)])
    return kind, layer, box


def _graphic_record(node, kind, layer, box):
    cls = 'PCB_SHAPE' if kind in SHAPES else CLASSES[kind]
    if kind == 'dimension':
        cls = DIMENSIONS.get(atom(node, 'type'), cls)
    return {'layer': layer, 'class': cls, 'uuid': atom(node, 'uuid', ''), 'bbox_mm': _mm(box)}


# ---------------------------------------------------------------------------------------------- pads
def on_layer(layers, name):
    """Is layer name in a pad's (layers ...) list, which may use *.Paste and F&B.Paste?"""
    return any(x == name or (x.startswith(('*.', 'F&B.')) and x.split('.', 1)[1] == name.split('.', 1)[1])
               for x in layers)


class Pad:
    """One (pad ...) of a footprint at frame (the footprint's Frame)."""

    def __init__(self, node, frame):
        self.kind = node[2]
        self.layers = [unquote(x) for x in (sexp.get(node, 'layers') or ['layers'])[1:]]
        copper = any(x.endswith('.Cu') for x in self.layers)
        self.number = unquote(node[1]) if copper and self.kind != 'np_thru_hole' else ''    # as KiCad does on load
        at = sexp.get(node, 'at')
        self.deg = float(at[3]) if len(at) > 3 else 0.0
        self.pos = tuple(kiround(v) for v in frame.point(nm(at[1]), nm(at[2])))
        # a scale along the footprint's axes, in the pad's frame (KiCad keeps the diagonal part only)
        c, s = _cos_sin(self.deg - frame.deg)
        self.scale = ((1.0, 1.0) if frame.sx == 1 == frame.sy else
                      (frame.sx * c * c + frame.sy * s * s, frame.sx * s * s + frame.sy * c * c))
        self.mean = frame.mean
        self.shape = node[3]
        drill = sexp.get(node, 'drill') or ['drill']
        nums = [nm(x) for x in drill[1:] if isinstance(x, str) and x != 'oval']
        self.oval_drill = 'oval' in drill
        self.drill = (0, 0)
        if self.kind in ('thru_hole', 'np_thru_hole') and nums:
            size = (nums[0], nums[-1])
            self.drill = self._size(size, not self.oval_drill)
        self.wide_hole = max([nm(atom(c, 'size', '0')) for c in node[4:] if isinstance(c, list) and c and c[0] in (
            'backdrill', 'tertiary_drill', 'front_post_machining', 'back_post_machining')] or [0])
        self.front = self._curves(node, node[3], point(drill, 'offset'))
        layers = sexp.getall(sexp.get(node, 'padstack') or ['padstack'], 'layer')
        self.others = [self._curves(lay, atom(lay, 'shape', 'circle'), point(lay, 'offset')) for lay in layers]
        self.shapes = {self.shape} | {atom(lay, 'shape', 'circle') for lay in layers}
        self.offsets = [point(drill, 'offset') or (0, 0)] + [point(lay, 'offset') or (0, 0) for lay in layers]

    def _size(self, size, round_):
        fx, fy = (self.mean, self.mean) if round_ else self.scale
        return kiround(size[0] * fx), kiround(size[1] * fy)

    def _curves(self, node, shape, offset):
        """The copper outline of one layer, in the pad's frame about the pad's position."""
        w, h = self._size(point(node, 'size'), shape == 'circle')
        hx, hy = w // 2, h // 2
        anchor = shape
        if shape == 'custom':
            anchor = 'circle' if atom(sexp.get(node, 'options') or ['options'], 'anchor') != 'rect' else 'rect'
        if anchor == 'circle':
            out = [circle(0, 0, hx)]
        elif anchor == 'oval':
            r = min(hx, hy)
            out = [circle(x, y, r) for x, y in ((r - hx, r - hy), (hx - r, hy - r))]
        elif anchor == 'trapezoid':
            dx, dy = (kiround(v / 2.0) for v in point(node, 'rect_delta') or (0, 0))
            out = [dot(-hx - dy, hy + dx), dot(hx + dy, hy - dx), dot(hx - dy, dx - hy), dot(dy - hx, -hy - dx)]
        elif anchor == 'roundrect':
            r = kiround(min(point(node, 'size')) * min(0.5, float(atom(node, 'roundrect_rratio', '0'))))
            r = min(r, hx, hy)           # KiCad 11 takes the radius from the size before the footprint's scale
            cut = kiround(min(w, h) * float(atom(node, 'chamfer_ratio', '0')))
            chamfers = sexp.get(node, 'chamfer') or []
            out = []
            for name, sx, sy in (('top_left', -1, -1), ('top_right', 1, -1), ('bottom_left', -1, 1),
                                 ('bottom_right', 1, 1)):
                if name in chamfers:
                    out += [dot(sx * (hx - cut), sy * hy), dot(sx * hx, sy * (hy - cut))]
                else:
                    out.append((sx * (hx - r), sy * (hy - r), sx * r, 0, 0, sy * r, 0, math.pi / 2, 0))   # a quarter arc
        else:
            out = [dot(sx * hx, sy * hy) for sx in (-1, 1) for sy in (-1, 1)]
        if shape == 'custom':
            # a primitive takes the scale but, like KiCad, keeps its line width
            scaled = Frame(sx=self.scale[0], sy=self.scale[1])
            for p in (sexp.get(node, 'primitives') or [None])[1:]:
                if p[0] not in ('gr_bbox', 'gr_vector'):         # the number box and the spoke template: no copper
                    out += [scaled.curve(e)[:8] + (e[8],) for e in shape_curves(p)]
        if offset:
            ox, oy = self._size(offset, False)
            out = [(e[0] + ox, e[1] + oy) + e[2:] for e in out]
        return out

    def copper_centres(self):
        """Where the copper is centred on the front and on the other layers of a pad stack: at the pad's position, or
        beside it by an offset."""
        place = Frame(self.pos[0], self.pos[1], self.deg)
        return [place.point(*self._size(o, False)) for o in self.offsets]

    def slot(self):
        return self.drill[0] > 0 and self.drill[1] > 0 and self.drill[0] != self.drill[1]

    def box(self):
        """KiCad's bounding box in nm: the copper of every layer and the hole."""
        dx, dy = self.drill[0] // 2, self.drill[1] // 2
        r = min(dx, dy)
        hole = [circle(x, y, r) for x, y in ((r - dx, r - dy), (dx - r, dy - r))]
        if self.wide_hole and not self.slot():
            hole.append(circle(0, 0, self.wide_hole // 2))
        place = Frame(self.pos[0], self.pos[1], self.deg)
        curves = self.front + hole
        for c in self.others:
            curves = curves + c
        return [kiround(v) for v in extent([place.curve(e) for e in curves])]

    def extent_in(self, frame):
        """The copper outline's box in the footprint's frame (turned back, not unscaled), in nm."""
        x, y = Frame(deg=-frame.deg).point(self.pos[0] - frame.x, self.pos[1] - frame.y)
        turn = Frame(x, y, self.deg - frame.deg)
        return extent([turn.curve(e) for e in self.front])


# ---------------------------------------------------------------------------------------------- footprints and vias
def footprint_frame(node):
    """Position, angle and scale of a footprint, whichever way its KiCad version writes them."""
    t = sexp.get(node, 'transform')
    if t is None:
        at = sexp.get(node, 'at') or ['at', '0', '0']
        return Frame(nm(at[1]), nm(at[2]), normalize_180(float(at[3]) if len(at) > 3 else 0.0))
    x, y = point(t, 'translate') or (0, 0)
    sx, sy = (float(v) for v in (sexp.get(t, 'scale') or ['scale', '1', '1'])[1:3])
    return Frame(x, y, normalize_180(float(atom(t, 'rotate', '0'))), sx if sx > 0 else 1.0, sy if sy > 0 else 1.0)


def shown_fields(node, variables):
    """{field name: shown text}: ${NAME} resolved from the footprint's own fields, then from the text variables."""
    raw = {}
    for p in sexp.getall(node, 'property'):
        if len(p) > 2 and isinstance(p[2], str):
            raw[unquote(p[1])] = unquote(p[2])
    look = dict(variables)
    for k, v in raw.items():
        look[k] = v
        if k in ('Reference', 'Value', 'Footprint', 'Datasheet', 'Description'):
            look[k.upper()] = v

    def show(text, depth=0):
        if '${' not in text or depth > 8:
            return text
        return re.sub(r'\$\{([^{}]+)\}', lambda m: show(look[m.group(1)], depth + 1) if m.group(1) in look
                      else m.group(0), text)
    return raw, {k: unescape(show(v)) for k, v in raw.items()}


def footprint_record(node, variables):
    frame = footprint_frame(node)
    raw, fields = shown_fields(node, variables)
    attr = sexp.get(node, 'attr') or []
    pads = [Pad(p, frame) for p in sexp.getall(node, 'pad')]
    straight = right_angle(frame.deg)
    boxes, local, src, back = [], [], {}, Frame(deg=-frame.deg)
    for p in pads:
        box = p.box()
        boxes.append(box)
        if straight and right_angle(p.deg) and p.shape != 'custom':
            local.append(extent([back.curve(dot(x - frame.x, y - frame.y)) for x in box[::2] for y in box[1::2]]))
            src['bbox'] = src.get('bbox', 0) + 1
        else:
            local.append(p.extent_in(frame))
            src['polygon'] = src.get('polygon', 0) + 1
    paste, courtyard = [], []
    for c in node[2:]:
        g = graphic(c, frame) if isinstance(c, list) and c else None
        if g and g[1] in PASTE_LAYERS:
            paste.append(_graphic_record(c, *g))
        elif g and g[1] in COURTYARD_LAYERS:
            courtyard.append(g[2])
    ext = merge(local)
    pad1 = sorted((p for p in pads if p.number in ('1', 'A1')), key=lambda p: p.number != '1')
    models = []
    for m in sexp.getall(node, 'model'):
        # file None: a body KiCad 11 extrudes from an outline, (model (type extruded) ...)
        models.append({'file': unquote(m[1]) if isinstance(m[1], str) else None, 'show': not flag(m, 'hide')})
    return {
        'ref': raw.get('Reference', ''), 'value': fields.get('Value', ''), 'fpid': unquote(node[1]),
        'side': 'B' if atom(node, 'layer') == 'B.Cu' else 'F', 'orientation': frame.deg,
        'pos_mm': [frame.x / 1e6, frame.y / 1e6], 'pad_box_mm': _mm(merge(boxes)),
        'pad_extent_local_mm': [v / 1e6 for v in (ext[0], ext[2], ext[1], ext[3])] if ext else None,
        'kind': 'TH' if 'through_hole' in attr else ('SMD' if 'smd' in attr else 'unspecified'),
        'dnp': 'dnp' in attr, 'exclude_bom': 'exclude_from_bom' in attr, 'exclude_pos': 'exclude_from_pos_files' in attr,
        'board_only': 'board_only' in attr, 'n_pads': len(pads),
        'pth_pads': sum(p.kind == 'thru_hole' for p in pads), 'npth_pads': sum(p.kind == 'np_thru_hole' for p in pads),
        'slots': [[p.number, p.drill[0] / 1e6, p.drill[1] / 1e6] for p in pads if p.slot()],
        'mpn': fields.get('MPN'), 'manufacturer': fields.get('Manufacturer', fields.get('MANUFACTURER')),
        'models': models, 'pad_size_source': src,
        'paste_pads': [[p.number] + on for p, on in ((p, [n for n in PASTE_LAYERS if on_layer(p.layers, n)])
                                                     for p in pads) if on],
        'paste_graphics': paste, 'courtyard_box_mm': _mm(merge(courtyard)),
        'pad1_mm': [v / 1e6 for v in pad1[0].pos] if pad1 else None, 'pad1_count': len(pad1),
        'uuid': atom(node, 'uuid', ''),
    }


def via_record(node, version):
    x, y = point(node, 'at')
    old = 'no' if version < VIA_PROTECTION_FORMAT else 'none'
    modes = {'yes': '1', 'no': '2', 'none': '0'}         # KiCad 10's enums: 0 = as the board, 1 = yes, 2 = no
    return {'pos_mm': [x / 1e6, y / 1e6], 'drill_mm': nm(atom(node, 'drill', '0')) / 1e6,
            'type': next((n for k, n in VIA_TYPES.items() if k in node[1:3]), 4),
            'GetFillingMode': modes[atom(node, 'filling', old)], 'GetCappingMode': modes[atom(node, 'capping', old)]}


def project_variables(board_path):
    """The text variables of the project file beside the board."""
    try:
        with open(os.path.splitext(board_path)[0] + '.kicad_pro', encoding='utf-8') as f:
            tv = json.load(f).get('text_variables') or {}
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(k): str(v) for k, v in tv.items()}


def read_board(path):
    """The record export_fab.pcbnew_dump() writes, from the board file alone."""
    with open(path, encoding='utf-8') as f:
        text = sexp.mend(f.read())
    version = sexp.board_version(text)
    if not text.lstrip().startswith('(kicad_pcb') or version is None:
        raise BoardFormatError('%s is not a KiCad board file' % path)
    if version < MIN_FORMAT:
        raise BoardFormatError('%s has board format %d, older than KiCad 8 writes: open the board in KiCad and save '
                               'it' % (path, version))
    # the tracks and zone fills, nearly all of a large file, are never parsed
    items = [(head, start) for head, start, _ in sexp.top_spans(text)
             if head in ('general', 'layers', 'setup', 'property', 'footprint', 'via') or head in CLASSES
             or head.startswith('gr_')]

    def nodes(*heads):
        return [sexp.parse_span(text, start)[0] for head, start in items if head in heads]

    general, setup, layers = ((nodes(k) or [[k]])[0] for k in ('general', 'setup', 'layers'))
    out = {'edge_centreline_mm': None}
    for key, name in (('aux_origin_mm', 'aux_axis_origin'), ('grid_origin_mm', 'grid_origin')):
        out[key] = [v / 1e6 for v in point(setup, name) or (0, 0)]
    out['copper_layers'] = sum(unquote(x[1]).endswith('.Cu') for x in layers[1:])
    out['thickness_mm'] = nm(atom(general, 'thickness', '1.6')) / 1e6
    out['properties'] = {unquote(p[1]): unquote(p[2]) for p in nodes('property')}
    variables = dict(out['properties'], **project_variables(path))
    out['board_paste_graphics'], out['footprints'] = [], []
    edges, board = [], Frame()

    def edge(node, frame):
        layer = sexp.get(node, 'layer')
        if layer and unquote(layer[1]) == 'Edge.Cuts' and node[0][3:] in SHAPES:
            edges.append(extent([frame.curve(e) for e in shape_curves(node, pen=False)]))

    for node in nodes('footprint'):
        out['footprints'].append(footprint_record(node, variables))
        frame = footprint_frame(node)
        for c in node[2:]:
            if isinstance(c, list) and c and c[0].startswith('fp_'):
                edge(c, frame)
    out['vias'] = [via_record(n, version) for n in nodes('via')]
    for node in nodes(*{head for head, _ in items if head.startswith('gr_') or head in CLASSES}):
        edge(node, board)
        g = graphic(node, board)
        if g and g[1] in PASTE_LAYERS:
            out['board_paste_graphics'].append(_graphic_record(node, *g))
    if not edges:
        raise BoardFormatError('no Edge.Cuts shapes')
    out['edge_centreline_mm'] = _mm(merge(edges))
    return out


# ---------------------------------------------------------------------------------------------- facts beside the record
def plated_holes(text):
    """[(hole, copper centres, bare)] of every plated pad hole and via of a .kicad_pcb text, in nm. bare: the ring is
    removed where nothing connects to it, which can be an outer layer too."""
    out = []
    for head, start, _ in sexp.top_spans(text):
        if head not in ('footprint', 'via'):
            continue
        node = sexp.parse_span(text, start)[0]
        if head == 'via':
            at = point(node, 'at')
            items = [(node, at, [at])]
        else:
            pads = [(p, Pad(p, footprint_frame(node))) for p in sexp.getall(node, 'pad') if p[2] == 'thru_hole']
            items = [(p, pad.pos, pad.copper_centres()) for p, pad in pads]
        out += [(hole, centres, flag(n, 'remove_unused_layers') and not flag(n, 'keep_end_layers'))
                for n, hole, centres in items]
    return out


def scaled_custom_pads(text):
    """The references of the footprints with a scale other than 1 that have a custom-shape pad."""
    out = []
    for head, start, end in sexp.top_spans(text):
        if head == 'footprint' and re.search(r'\bcustom\b', text[start:end]):      # few have one: parse only those
            node = sexp.parse_span(text, start)[0]
            frame = footprint_frame(node)
            pads = [Pad(p, frame) for p in sexp.getall(node, 'pad')]
            if (frame.sx, frame.sy) != (1, 1) and any('custom' in p.shapes for p in pads):
                out.append(shown_fields(node, {})[0].get('Reference', ''))
    return out
