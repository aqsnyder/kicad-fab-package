"""End-to-end run on a real KiCad project. Skipped unless KiCad 9, 10 or 11 (kicad-cli, and on 9 and 10 its python),
git and a project are available. The project is KiCad's own pic_programmer demo, or the folder named by
KFP_TEST_KICAD_PROJECT (one .kicad_pro in it); it is committed into a scratch git repository first. Set
KFP_SKIP_INTEGRATION=1 to skip."""
import csv
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout

from kicad_fab_package import bom_check, config, export_fab, kproject, make_macrofab_xlsx

from ._board import K9, OUTLINE, board, footprint, place
from ._kicad import CLI, DEMOS, HAS_PCBNEW, KPY, missing, skip_reason
from ._util import rmtree


def find_project():
    given = os.environ.get('KFP_TEST_KICAD_PROJECT')
    if given:
        return given if os.path.isdir(given) else None
    for demo in ('pic_programmer', 'interf_u', 'video') if DEMOS else ():
        p = os.path.join(DEMOS, demo)
        if os.path.isdir(p) and len([f for f in os.listdir(p) if f.endswith('.kicad_pro')]) == 1:
            return p
    return None


PROJECT = find_project()
REASON = skip_reason(missing() or (
    'openpyxl not installed' if make_macrofab_xlsx.openpyxl is None else
    'no KiCad demo project found (set KFP_TEST_KICAD_PROJECT)' if not PROJECT else None))


def git(cwd, *args):
    # a UTC commit date: git prints it as ...Z, which Python before 3.11 cannot parse without help
    when = '2026-01-02T03:04:05+00:00'
    env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    subprocess.run(['git', '-C', cwd, '-c', 'user.name=test', '-c', 'user.email=test', '-c', 'commit.gpgsign=false',
                    '-c', 'core.longpaths=true', '-c', 'core.autocrlf=false'] + list(args), check=True,
                   capture_output=True, env=env)


@unittest.skipIf(REASON, REASON or '')
class KiCadIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='kfp_it_')
        cls.repo = os.path.join(cls.tmp, 'repo')
        shutil.copytree(PROJECT, os.path.join(cls.repo, 'hw'))
        git(cls.repo, '-c', 'init.defaultBranch=main', 'init', '-q')
        git(cls.repo, 'add', '-A')
        git(cls.repo, 'commit', '-qm', 'project')
        cls.out = os.path.join(cls.tmp, 'out')
        cls.bom = os.path.join(cls.out, 'bom')
        common = ['--repo', cls.repo, '--name', 'demo_v1', '--kicad-cli', CLI]
        with redirect_stdout(io.StringIO()) as cls.bom_log:
            cls.bom_rc = make_macrofab_xlsx.main(['HEAD', '--out', cls.bom] + common)
        with redirect_stdout(io.StringIO()) as cls.fab_log:
            cls.fab_rc = export_fab.main(['HEAD', '--out', cls.out, '--fab', 'macrofab,pcbway,fumax,jlcpcb',
                                          '--work', os.path.join(cls.tmp, 'work')] + common +
                                         (['--kicad-python', KPY] if HAS_PCBNEW else []))

    @classmethod
    def tearDownClass(cls):
        rmtree(cls.tmp)

    def test_bom_outputs(self):
        self.assertIn(self.bom_rc, (0, 1), self.bom_log.getvalue()[-2000:])     # 1: the demo has no MPNs
        for suffix in ('_macrofab.xlsx', '_bom.csv', '_bom_perref.csv', '_bom_checks.md'):
            self.assertTrue(os.path.isfile(os.path.join(self.bom, 'demo_v1' + suffix)), suffix)
        self.assertFalse(any(f.startswith('demo_v1_vs_') for f in os.listdir(self.bom)))   # no baseline configured

    def test_every_step_ran(self):
        self.assertIn(self.fab_rc, (0, 1), self.fab_log.getvalue()[-3000:])
        with open(os.path.join(self.out, 'docs', 'demo_v1_export_manifest.json'), encoding='utf-8') as f:
            m = json.load(f)
        failed = [s for s in m['steps'] if s[1] == 'FAIL']
        self.assertEqual(failed, [], failed)
        self.assertEqual(m['generator'], 'export_fab.py')
        self.assertTrue(all(o['path'] and len(o['sha256']) == 64 for o in m['outputs']))
        self.assertTrue(any(config.POS_NOTE_KEEPS in n for n in m['notes']))
        drill = {c['name']: c['ok'] for c in m['checks'] if c['name'].startswith('drill: ')}
        if not m['counts'].get('drill_filled'):           # no filled vias: passes unless require_filled_vias
            self.assertTrue(drill['drill: each filled via found exactly once in the PTH file'])
            self.assertTrue(drill['drill: %s sees the same filled vias (one filling/capping mode group = the '
                                  'board-text set)' % ('pcbnew' if HAS_PCBNEW else 'the board reader')])

    def test_fab_files(self):
        fab = os.path.join(self.out, 'fab')
        for kind in ('PTH', 'PTH_FILLED', 'NPTH'):
            self.assertTrue(os.path.isfile(os.path.join(fab, 'demo_v1_%s.drl' % kind)), kind)
        with open(os.path.join(fab, 'demo_v1_layer_map.csv'), encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        gerbers = [r for r in rows if r['kicad_layer'] != 'drill']
        self.assertGreaterEqual(len(gerbers), 9)
        for r in gerbers:
            self.assertTrue(os.path.isfile(os.path.join(fab, r['fab_file'])), r['fab_file'])

    def test_xyrs_and_zip(self):
        with open(os.path.join(self.out, 'assembly', 'demo_v1.XYRS'), encoding='ascii') as f:
            data = [l.rstrip('\n').split('\t') for l in f if not l.startswith('#')]
        self.assertTrue(data)
        self.assertTrue(all(len(r) == 12 for r in data))
        self.assertTrue(all(r[4] in ('1', '2') and r[10] in ('0', '1') for r in data))
        z = os.path.join(self.out, 'demo_v1_macrofab_upload.zip')
        self.assertTrue(os.path.isfile(z), self.fab_log.getvalue()[-2000:])
        with zipfile.ZipFile(z) as zf:
            names = zf.namelist()
            self.assertEqual(zf.getinfo('demo_v1.XYRS').date_time, (2026, 1, 2, 3, 4, 4))   # the commit date (even s)
        self.assertIn('demo_v1.XYRS', names)
        self.assertIn('demo_v1_macrofab.xlsx', names)
        self.assertTrue(all(n.count('.') == 1 for n in names))

    def test_other_fabs(self):
        with open(os.path.join(self.out, 'docs', 'demo_v1_export_manifest.json'), encoding='utf-8') as f:
            m = json.load(f)
        self.assertEqual(m['fab'], ['macrofab', 'pcbway', 'fumax', 'jlcpcb'])
        self.assertEqual(sorted(m['fabs']), ['fumax', 'jlcpcb', 'pcbway'])
        with open(os.path.join(self.out, 'fab', 'demo_v1_layer_map.csv'), encoding='utf-8') as f:
            gerbers = [r['fab_file'] for r in csv.DictReader(f) if r['kicad_layer'] != 'drill']
        filled = ['demo_v1_PTH_FILLED.drl'] if m['counts'].get('drill_filled') else []
        with zipfile.ZipFile(os.path.join(self.out, 'pcbway', 'demo_v1_pcbway_gerbers.zip')) as z:
            self.assertEqual(z.namelist(), gerbers + ['demo_v1_PTH.drl'] + filled + ['demo_v1_NPTH.drl'])
            with open(os.path.join(self.out, 'fab', gerbers[0]), 'rb') as f:
                self.assertEqual(z.read(gerbers[0]), f.read())
        with zipfile.ZipFile(os.path.join(self.out, 'jlcpcb', 'demo_v1_jlcpcb_gerbers.zip')) as z:
            names = z.namelist()
            self.assertTrue({'demo_v1.GTL', 'demo_v1.GBL', 'demo_v1.GKO', 'demo_v1-PTH.drl'} <= set(names), names)
        with zipfile.ZipFile(os.path.join(self.out, 'fumax', 'demo_v1_fumax_package.zip')) as z:
            names = z.namelist()
            self.assertEqual(names[:2], ['demo_v1/README.md', 'demo_v1/SHA256SUMS.txt'])
            self.assertIn('demo_v1/fab/gerber/' + gerbers[0], names)
            self.assertIn('demo_v1/fab/drill/demo_v1_PTH.drl', names)
        fitted = m['counts']['fitted']
        if fitted:
            with open(os.path.join(self.out, 'fumax', 'demo_v1_pick_and_place.csv'), encoding='utf-8', newline='') as f:
                pnp = list(csv.DictReader(f))
            with open(os.path.join(self.out, 'jlcpcb', 'demo_v1_jlcpcb_cpl.csv'), encoding='utf-8', newline='') as f:
                cpl = {r['Designator']: r for r in csv.DictReader(f)}
            with open(os.path.join(self.out, 'assembly', 'demo_v1_pos.csv'), encoding='utf-8-sig', newline='') as f:
                pos = {r['Ref']: r for r in csv.DictReader(f)}
            self.assertEqual(len(pnp), fitted)
            self.assertEqual(len(cpl), fitted)
            w, h = m['board_size_mm']
            for r in pnp:
                self.assertTrue(-0.5 <= float(r['Mid X (mm)']) <= w + 0.5 and -0.5 <= float(r['Mid Y (mm)']) <= h + 0.5,
                                r)
            # the JLCPCB CPL is KiCad's own position file under JLCPCB's column names
            for ref, r in cpl.items():
                if ref in pos:
                    self.assertAlmostEqual(float(r['Mid X']), float(pos[ref]['PosX']), places=3)
                    self.assertAlmostEqual(float(r['Mid Y']), float(pos[ref]['PosY']), places=3)
                    self.assertAlmostEqual(float(r['Rotation']) % 360, float(pos[ref]['Rot']) % 360, places=2)
                    self.assertEqual(r['Layer'], pos[ref]['Side'])
        failed = [c for c in m['checks'] if not c['ok'] and c['level'] == 'error' and
                  c['name'].startswith(('pcbway:', 'fumax:', 'jlcpcb:'))]
        self.assertEqual(failed, [])

    def test_bom_check_against_the_written_csv(self):
        with redirect_stdout(io.StringIO()) as log:
            rc = bom_check.main(['HEAD', '--repo', self.repo, '--kicad-cli', CLI,
                                 '--against', os.path.join(self.bom, 'demo_v1_bom.csv')])
        self.assertEqual(rc, 0, log.getvalue())

    def test_bom_check_export_only(self):
        d = os.path.join(self.tmp, 'bomcheck')
        with redirect_stdout(io.StringIO()) as log:
            rc = bom_check.main(['HEAD', '--repo', self.repo, '--kicad-cli', CLI, '--perref', '--out', d])
        self.assertEqual(rc, 0, log.getvalue())
        self.assertEqual(sorted(os.listdir(d)), ['HEAD.grouped.csv', 'HEAD.perref.csv'])
        with open(os.path.join(d, 'HEAD.grouped.csv'), 'rb') as a, \
                open(os.path.join(self.bom, 'demo_v1_bom.csv'), 'rb') as b:
            self.assertEqual(a.read(), b.read())      # the BOM tool writes the same grouped csv


@unittest.skipIf(REASON, REASON or '')
class SmallDesignsTest(unittest.TestCase):
    """Made-up designs that KiCad's kicad-cli opens."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_sd_')
        self.addCleanup(rmtree, self.tmp)

    def write(self, rel, text):
        p = os.path.join(self.tmp, *rel.split('/'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        return p

    def cli(self, *args):
        r = subprocess.run([CLI] + list(args), capture_output=True, text=True, encoding='utf-8', errors='replace')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_sheets_in_subfolders_and_a_shared_drawing_sheet(self):
        def sheet(n, text, child=None):
            uid = '00000000-0000-4000-8000-0000000000%02d'
            size = '(effects (font (size 1.27 1.27)))'
            return ('(kicad_sch (version 20250114) (generator "eeschema") (uuid "%s") (paper "A4") (lib_symbols)\n'
                    '(text "%s" (exclude_from_sim no) (at 50 100 0) %s (uuid "%s"))\n%s\n'
                    '(sheet_instances (path "/" (page "1"))))\n' % (
                        uid % n, text, size, uid % (n + 10),
                        '(sheet (at 50 50) (size 20 20) (stroke (width 0) (type solid)) (fill (color 0 0 0 0)) '
                        '(uuid "%s")\n(property "Sheetname" "S%d" (at 50 49 0) %s)\n'
                        '(property "Sheetfile" "%s" (at 50 71 0) %s))' % (uid % (n + 20), n, size, child, size)
                        if child else ''))
        self.write('repo/hw/b.kicad_pro', '{"schematic": {"page_layout_descr_file": "../shared/s.kicad_wks"}}')
        self.write('repo/hw/b.kicad_pcb', board(K9, OUTLINE))
        self.write('repo/hw/b.kicad_sch', sheet(1, 'ROOTTEXT', 'sch/a.kicad_sch'))
        self.write('repo/hw/sch/a.kicad_sch', sheet(2, 'MIDDLETEXT', 'deep/c.kicad_sch'))     # beside its parent
        self.write('repo/hw/sch/deep/c.kicad_sch', sheet(3, 'DEEPTEXT'))
        self.write('repo/shared/s.kicad_wks', '(kicad_wks (version 20220228) (generator "pl_editor") (setup '
                   '(textsize 1.5 1.5) (linewidth 0.15) (textlinewidth 0.15) (left_margin 10) (right_margin 10) '
                   '(top_margin 10) (bottom_margin 10)) (tbtext "SHAREDSHEET" (name "") (pos 100 40)))')
        repo = os.path.join(self.tmp, 'repo')
        git(repo, '-c', 'init.defaultBranch=main', 'init', '-q')
        git(repo, 'add', '-A')
        git(repo, 'commit', '-qm', 'hierarchy')
        info = kproject.build(os.path.join(self.tmp, 'copy'), repo, rev='HEAD')
        self.assertEqual(info['sheets'], ['b.kicad_sch', 'sch/a.kicad_sch', 'sch/deep/c.kicad_sch'])
        svg = os.path.join(self.tmp, 'svg')
        self.cli('sch', 'export', 'svg', '-o', svg, info['board'][:-len('.kicad_pcb')] + '.kicad_sch')
        pages = []
        for name in sorted(os.listdir(svg)):
            with open(os.path.join(svg, name), encoding='utf-8') as f:
                pages.append(f.read())
        self.assertEqual(len(pages), 3)
        for text, n in (('ROOTTEXT', 1), ('MIDDLETEXT', 1), ('DEEPTEXT', 1), ('SHAREDSHEET', 3)):
            self.assertEqual(sum(text in page for page in pages), n, text)

    def test_plated_hits_sit_on_the_copper_kicad_plots(self):
        ring, bare = '(remove_unused_layers no)', '(remove_unused_layers yes) (keep_end_layers no)'
        pads = (('circle', '(drill 1)', ring), ('rect', '(drill 0.75 (offset 0 0.4))', ring),
                ('oval', '(drill 0.75 (offset 0.2 0.1))', ring), ('circle', '(drill 1)', bare),
                ('roundrect', '(drill 1)', ring + ' (roundrect_rratio 0.25) (chamfer_ratio 0.2) (chamfer top_left)'),
                ('custom', '(drill 0.8)', ring + ' (options (clearance outline) (anchor circle)) (primitives (gr_poly '
                 '(pts (xy 0 0) (xy 3 0.2) (xy 1.2 1.9)) (width 0.1) (fill yes)))'))
        parts = [footprint('J%d' % i, place(K9, 10 + 10 * i, 20, 90 * i), '(pad "1" thru_hole %s (at 0 0 30) (size 1.6 '
                           '2) %s (layers "*.Cu" "*.Mask") %s)' % p, attr='(attr through_hole)')
                 for i, p in enumerate(pads)]
        via = '(via (at %d 40) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") %s (net 0) (uuid ' \
              '"00000000-0000-4000-8000-0000000000%d"))'
        text = board(K9, OUTLINE, *parts, via % (20, '', 20), via % (30, bare, 30))
        path = self.write('b.kicad_pcb', text)
        out = os.path.join(self.tmp, 'out') + os.sep
        self.cli('pcb', 'export', 'drill', '--excellon-separate-th', '-o', out, path)
        hits = [xy for _, xy, _ in export_fab.Excellon(out + 'b-PTH.drl').hits()]
        self.assertEqual(len(hits), 8)
        for flags in ([], ['--disable-aperture-macros']):
            for layer in ('F_Cu', 'B_Cu'):
                self.cli('pcb', 'export', 'gerbers', '-l', layer.replace('_', '.'), '--no-x2', '--no-netlist',
                         '--no-protel-ext', *flags, '-o', out, path)
                copper = export_fab.gerber_objects(out + 'b-%s.gbr' % layer)
                off, no_ring = export_fab.hits_off_copper(hits, copper, text, bool(flags))
                self.assertEqual((off, sorted(no_ring)), ([], [(30.0, -40.0), (40.0, -20.0)]), (flags, layer))
                moved = [(x + 0.01, y) for x, y in hits]                   # another frame
                self.assertIn((10.01, -20.0), export_fab.hits_off_copper(moved, copper, text, bool(flags))[0])


if __name__ == '__main__':
    unittest.main()
