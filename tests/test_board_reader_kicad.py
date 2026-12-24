"""board_reader against KiCad itself, on KiCad's demo boards and on the board of every pad shape. On KiCad 9 and 10 the
record must be the one pcbnew gives. KiCad 11 has no pcbnew: there a board must read the same before and after KiCad 11
converts it to its own format, and agree with KiCad 11's position file. Skipped without KiCad (see _kicad.py)."""
import csv
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from kicad_fab_package import board_reader, export_fab

from ._board import K9, K10, PCBNEW, pad_board
from ._kicad import CLI, DEMOS, HAS_PCBNEW, KPY, MAJOR, missing, skip_reason
from ._util import rmtree

REASON = skip_reason(missing() or (None if DEMOS else 'no KiCad demo projects found'))
MAX_BYTES = 4000000      # the demo boards above it take minutes
EXACT = 1.5e-6           # mm: the last digit of KiCad's nanometres
BOX = 0.0007             # ... where KiCad draws a chamfered pad as a polygon
POLYGON = 0.0055         # ... where pcbnew measures a polygon inside the round corners


def demo_boards():
    out = []
    for folder, _, files in os.walk(DEMOS):
        out += [os.path.join(folder, f) for f in files if f.endswith('.kicad_pcb')]
    return sorted(p for p in out if os.path.getsize(p) < MAX_BYTES)


def flat(value):
    return [n for v in value for n in flat(v)] if isinstance(value, (list, tuple)) else [value]


def differences(a, b, upgraded=False):
    """What differs between two records of one board, as texts. a is pcbnew's, or with upgraded the older file's."""
    out = []

    def same(what, x, y):
        if x != y:
            out.append('%s: %r, not %r' % (what, y, x))

    def near(what, x, y, tolerance=EXACT):
        x, y = flat(x), flat(y)
        if len(x) != len(y) or any((p is None) != (q is None) or (p is not None and abs(p - q) > tolerance)
                                   for p, q in zip(x, y)):
            out.append('%s: %r, not %r' % (what, y, x))

    def graphics(what, x, y):
        x, y = (sorted(g, key=lambda e: (e['uuid'], e['layer'])) for g in (x, y))
        same(what, [(e['layer'], e['class'], e['uuid']) for e in x], [(e['layer'], e['class'], e['uuid']) for e in y])
        for p, q in zip(x, y):          # the box of a text is an estimate
            near(what + ' box', p['bbox_mm'], q['bbox_mm'], EXACT if p['class'] == 'PCB_SHAPE' else 1)

    same('keys', sorted(a), sorted(b))
    near('outline', a['edge_centreline_mm'], b['edge_centreline_mm'], 2e-5)
    for k in ('aux_origin_mm', 'grid_origin_mm', 'thickness_mm'):
        near(k, a[k], b[k])
    for k in ('copper_layers', 'properties'):
        same(k, a[k], b[k])
    graphics('board paste', a['board_paste_graphics'], b['board_paste_graphics'])
    # KiCad 11 sorts the footprints and the vias anew when it saves
    fps = [sorted(r['footprints'], key=lambda f: f['uuid']) if upgraded else r['footprints'] for r in (a, b)]
    same('footprints', [f['uuid'] for f in fps[0]], [f['uuid'] for f in fps[1]])
    for f, g in zip(*fps):
        same('footprint keys', sorted(f), sorted(g))
        for k in f:
            what = '%s %s' % (f['ref'], k)
            if k in ('pos_mm', 'orientation', 'pad1_mm', 'courtyard_box_mm'):
                near(what, f[k], g[k])
            elif k == 'pad_box_mm':
                near(what, f[k], g[k], EXACT if upgraded else BOX)
            elif k == 'pad_extent_local_mm':
                near(what, f[k], g[k], POLYGON if 'polygon' in f['pad_size_source'] and not upgraded else EXACT)
            elif k == 'paste_graphics':
                graphics(what, f[k], g[k])
            else:
                same(what, f[k], g[k])

    # pcbnew 9 numbers the via types otherwise and knows no filling
    keys = ('type', 'GetFillingMode', 'GetCappingMode') if MAJOR != 9 else ()
    vias = [sorted((v['pos_mm'] + [v['drill_mm']] + [str(v[k]) for k in keys]) for v in r['vias']) for r in (a, b)]
    same('vias', len(vias[0]), len(vias[1]))
    for v, w in zip(*vias):
        near('via', v[:3], w[:3])
        same('via', v[3:], w[3:])
    return out


@unittest.skipIf(REASON, REASON or '')
class ReaderAgainstKiCadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_rk_')
        self.addCleanup(rmtree, self.tmp)

    def run_(self, *cmd):
        r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(r.returncode, 0, '%s\n%s%s' % (' '.join(cmd), r.stdout, r.stderr))

    def boards(self):
        """Copies of the demo boards with their project files (KiCad writes beside a board), and the pad board."""
        for i, src in enumerate(demo_boards()):
            p = os.path.join(self.tmp, str(i), os.path.basename(src))
            os.makedirs(os.path.dirname(p))
            shutil.copyfile(src, p)
            pro = src[:-len('.kicad_pcb')] + '.kicad_pro'
            if os.path.isfile(pro):
                shutil.copyfile(pro, p[:-len('.kicad_pcb')] + '.kicad_pro')
            yield p
        p = os.path.join(self.tmp, 'pads.kicad_pcb')
        with open(p, 'w', encoding='utf-8') as f:
            f.write(pad_board(K9 if MAJOR == 9 else K10))
        yield p

    @unittest.skipUnless(HAS_PCBNEW, 'this KiCad has no pcbnew module')
    def test_the_record_is_pcbnews(self):
        n = 0
        for board in self.boards():
            out = os.path.join(self.tmp, 'dump.json')
            self.run_(KPY, '-I', os.path.abspath(export_fab.__file__), '--pcbnew-dump', board, out)
            with open(out, encoding='utf-8') as f:
                want = json.load(f)
            with self.subTest(board=os.path.basename(board)):
                got = json.loads(json.dumps(board_reader.read_board(board)))
                self.assertEqual(differences(want, got)[:10], [])
                n += len(got['footprints'])
        self.assertGreater(n, 500)

    @unittest.skipIf(HAS_PCBNEW, 'KiCad 11 only')
    def test_kicad_11_format(self):
        n = 0
        for board in self.boards():
            old = board_reader.read_board(board)
            self.run_(CLI, 'pcb', 'upgrade', '--force', board)
            new = board_reader.read_board(board)
            with self.subTest(board=os.path.basename(board)):
                self.assertEqual(differences(old, new, upgraded=True)[:10], [])
                pos = os.path.join(self.tmp, 'pos.csv')
                self.run_(CLI, 'pcb', 'export', 'pos', '--format', 'csv', '--units', 'mm', '--side', 'both', '-o', pos,
                          board)
                with open(pos, encoding='utf-8-sig', newline='') as f:
                    rows = sorted((r['Ref'], float(r['PosX']), -float(r['PosY']), float(r['Rot']) % 360, r['Side'])
                                  for r in csv.DictReader(f))
                want = sorted((f['ref'], f['pos_mm'][0], f['pos_mm'][1], f['orientation'] % 360,
                               'bottom' if f['side'] == 'B' else 'top')
                              for f in new['footprints'] if not f['exclude_pos'])
                self.assertEqual([r[0::4] for r in rows], [w[0::4] for w in want])
                for r, w in zip(rows, want):
                    for a, b in zip(r[1:4], w[1:4]):
                        self.assertAlmostEqual(a, b, delta=0.0002, msg='%s, not %s' % (r, w))
                n += len(rows)
            if board.endswith('pads.kicad_pcb'):
                self.assertEqual({f['ref'] for f in new['footprints']}, set(PCBNEW))
        self.assertGreater(n, 500)


if __name__ == '__main__':
    unittest.main()
