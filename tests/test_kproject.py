"""Project copies and library staging on synthetic git repositories (needs git; no KiCad)."""
import datetime
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from kicad_fab_package import config, kproject, models3d

from ._util import rmtree

HAVE_GIT = shutil.which('git') is not None


def git(cwd, *args):
    r = subprocess.run(['git', '-C', cwd, '-c', 'user.name=test', '-c', 'user.email=test', '-c',
                        'commit.gpgsign=false', '-c', 'core.autocrlf=false', '-c', 'core.longpaths=true'] + list(args),
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('git %s: %s' % (' '.join(args), r.stderr))
    return r.stdout.strip()


def put(root, rel, text='x'):
    p = os.path.join(root, *rel.split('/'))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    return rel


def new_repo(path):
    os.makedirs(path)
    git(path, '-c', 'init.defaultBranch=main', 'init', '-q')
    return path


def short_path(path):
    """Windows short (8.3) form of an existing path, or None where Windows gives none."""
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    return buf.value if 0 < n < len(buf) else None


PROJECT = {
    'myboard.kicad_pro': '{}',
    'myboard.kicad_pcb': '(kicad_pcb (version 20250000))\n',
    'myboard.kicad_sch': '(kicad_sch\n\t(sheet\n\t\t(property "Sheetfile" "sub.kicad_sch")\n\t)\n)\n',
    'sub.kicad_sch': '(kicad_sch)\n',
    'fp-lib-table': '(fp_lib_table)\n',
    'myboard.kicad_prl': '{}',
    'Templates/note.txt': 'template',
    'sheet.kicad_wks': '(kicad_wks)\n',
    'sheets/logo.kicad_wks': '(kicad_wks)\n',
    'docs/readme.md': 'not copied by default',
}


@unittest.skipUnless(HAVE_GIT, 'git not installed')
class ProjectCopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_proj_')
        self.repo = new_repo(os.path.join(self.tmp, 'repo'))
        files = [put(self.repo, 'hw/' + rel, text) for rel, text in PROJECT.items()]
        git(self.repo, 'add', '--', *files)
        git(self.repo, 'commit', '-qm', 'project')

    def tearDown(self):
        rmtree(self.tmp)

    def dest(self, name='copy'):
        return os.path.join(self.tmp, name)

    def test_build_auto_detects_and_copies_what_kicad_reads(self):
        info = kproject.build(self.dest(), self.repo, rev='HEAD')
        self.assertEqual(info['project_dir'], 'hw')
        self.assertEqual(info['name'], 'myboard')
        self.assertEqual(info['sheets'], ['myboard.kicad_sch', 'sub.kicad_sch'])
        self.assertEqual(info['library'], 'library: none configured')
        proj = os.path.join(self.dest(), 'hw')
        self.assertEqual(sorted(os.listdir(proj)), ['Templates', 'fp-lib-table', 'myboard.kicad_pcb',
                                                    'myboard.kicad_pro', 'myboard.kicad_sch', 'sheet.kicad_wks',
                                                    'sheets', 'sub.kicad_sch'])
        self.assertEqual(os.listdir(os.path.join(proj, 'sheets')), ['logo.kicad_wks'])    # a drawing sheet anywhere
        self.assertTrue(info['source'].startswith('git archive '))
        self.assertEqual(len(info['sha']), 40)

    def test_full_copy_and_worktree_mode(self):
        info = kproject.build(self.dest(), self.repo, rev='HEAD', project_dir='hw', full=True)
        self.assertTrue(os.path.exists(os.path.join(self.dest(), 'hw', 'docs', 'readme.md')))
        self.assertFalse(os.path.exists(os.path.join(self.dest(), 'hw', 'myboard.kicad_prl')))
        put(self.repo, 'hw/sub.kicad_sch', '(kicad_sch (changed))\n')
        info = kproject.build(self.dest('wt'), self.repo, worktree=True, project_dir='hw')
        with open(os.path.join(self.dest('wt'), 'hw', 'sub.kicad_sch'), encoding='utf-8') as f:
            self.assertIn('changed', f.read())
        self.assertTrue(info['source'].startswith('working tree of '))

    def test_checks(self):
        with self.assertRaises(kproject.ProjectError):
            kproject.build(self.dest(), self.repo, rev='HEAD', require_dru=True)    # no myboard.kicad_dru
        git(self.repo, 'rm', '-q', 'hw/sub.kicad_sch')
        git(self.repo, 'commit', '-qm', 'drop a sheet')
        with self.assertRaises(kproject.ProjectError) as e:
            kproject.build(self.dest('b'), self.repo, rev='HEAD')
        self.assertIn('lacks sheets', str(e.exception))
        os.makedirs(self.dest('c'))
        put(self.dest('c'), 'x', 'occupied')
        with self.assertRaises(kproject.ProjectError):
            kproject.build(self.dest('c'), self.repo, rev='HEAD')
        with self.assertRaises(kproject.ProjectError):
            kproject.build(self.dest('d'), self.repo, rev='no-such-rev')

    def commit(self, files):
        """Write files ({repo-relative path: text}) into the repository and commit them."""
        git(self.repo, 'add', '--', *[put(self.repo, rel, text) for rel, text in files.items()])
        git(self.repo, 'commit', '-qm', 'change')

    def test_schematic_sheets_in_subfolders(self):
        # a sheet's file name is relative to the folder of the sheet that names it, as in KiCad
        sheet = '(kicad_sch\n\t(sheet\n\t\t(property "Sheetfile" "%s")\n\t)\n)\n'
        self.commit({'hw/myboard.kicad_sch': sheet % 'sch/\u00dcbersicht.kicad_sch',
                     'hw/sch/\u00dcbersicht.kicad_sch': sheet % 'power/ldo.kicad_sch',
                     'hw/sch/power/ldo.kicad_sch': sheet % '../../sub.kicad_sch'})
        want = ['myboard.kicad_sch', 'sch/power/ldo.kicad_sch', 'sch/\u00dcbersicht.kicad_sch', 'sub.kicad_sch']
        self.assertEqual(kproject.build(self.dest(), self.repo, rev='HEAD')['sheets'], want)
        self.assertEqual(kproject.build(self.dest('wt'), self.repo, worktree=True)['sheets'], want)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(kproject.main([self.dest('cli'), '--rev', 'HEAD', '--repo', self.repo]), 0)
        self.assertIn(' 4 .kicad_sch (4 in the hierarchy', out.getvalue())
        git(self.repo, 'rm', '-q', 'hw/sch/power/ldo.kicad_sch')
        git(self.repo, 'commit', '-qm', 'drop a sheet')
        with self.assertRaises(kproject.ProjectError) as e:
            kproject.build(self.dest('b'), self.repo, rev='HEAD')
        self.assertIn("lacks sheets ['sch/power/ldo.kicad_sch']", str(e.exception))

    def test_drawing_sheets_outside_the_project_folder(self):
        def project(sch, pcb):
            return json.dumps({'schematic': {'page_layout_descr_file': sch}, 'pcbnew': {'page_layout_descr_file': pcb}})

        self.commit({'shared/a.kicad_wks': '(kicad_wks)', 'shared/b.kicad_wks': '(kicad_wks)'})
        both = ['${MY_SHEETS}/a.kicad_wks', '/abs/a.kicad_wks']
        cases = (('../shared/a.kicad_wks', '${KIPRJMOD}/../shared/b.kicad_wks', ['a.kicad_wks', 'b.kicad_wks'], []),
                 ('sheets/logo.kicad_wks', '..\\shared\\b.kicad_wks', ['b.kicad_wks'], []),
                 ('', 'empty.kicad_wks', [], []),                       # KiCad's default sheet, and none at all
                 ('kicad-embed://a.kicad_wks', None, [], []),
                 ('../shared/gone.kicad_wks', '../../a.kicad_wks', [], ['../shared/gone.kicad_wks',
                                                                         '../../a.kicad_wks']),
                 (both[0], both[1], [], both))
        for i, (sch, pcb, copied, missing) in enumerate(cases):
            self.commit({'hw/myboard.kicad_pro': project(sch, pcb)})
            for mode in ({'rev': 'HEAD'}, {'worktree': True}):
                dest = self.dest('%d%s' % (i, ''.join(mode)))
                info = kproject.build(dest, self.repo, **mode)
                self.assertEqual(info['missing_drawing_sheets'], missing)
                shared = os.path.join(dest, 'shared')
                self.assertEqual(sorted(os.listdir(shared)) if os.path.isdir(shared) else [], copied)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(kproject.main([self.dest('cli'), '--rev', 'HEAD', '--repo', self.repo]), 0)
        self.assertIn('WARNING: the drawing sheet /abs/a.kicad_wks, which the project names, is not in the copy',
                      out.getvalue())

    def test_the_models_the_board_names_in_the_repository(self):
        names = ('${KIPRJMOD}/lib/a (1).step', '${KIPRJMOD}\\\\lib\\\\b+c.stp', '$(KIPRJMOD)/../shared/d.step',
                 '${KIPRJMOD}/lib/gone.step', '${KIPRJMOD}/../../e.step', '${KICAD10_3DMODEL_DIR}/f.step', 'g.step',
                 '${KIPRJMOD}/parts/h.step', '${KIPRJMOD}/lib/v.wrl', '${KIPRJMOD}/lib/only_vrml.wrl')
        board = '(kicad_pcb\n%s)\n' % ''.join('\t(footprint "x"\n\t\t(model "%s"\n\t\t)\n\t)\n' % n for n in names)
        self.commit({'hw/myboard.kicad_pcb': board, 'hw/lib/a (1).step': 'a', 'hw/lib/b+c.stp': 'b', 'shared/d.step': 'd',
                     'hw/lib/unused.step': 'u', 'hw/parts/h.step': 'h', 'hw/parts/footprints/x.kicad_mod': 'x',
                     'hw/lib/v.wrl': 'v', 'hw/lib/v.step': 'v', 'hw/lib/only_vrml.wrl': 'o'})
        for mode in ({'rev': 'HEAD'}, {'worktree': True}):
            for i, (lib, n, h) in enumerate((({}, 6, True),
                                             ({'library_dir': 'parts', 'library_paths': ['footprints']}, 5, False))):
                dest = self.dest('m%d%s' % (i, ''.join(mode)))
                info = kproject.build(dest, self.repo, **mode, **lib)
                self.assertEqual(info['project_models'], n)
                self.assertEqual(sorted(os.listdir(os.path.join(dest, 'hw', 'lib'))),
                                 ['a (1).step', 'b+c.stp', 'v.step', 'v.wrl'])
                self.assertTrue(os.path.isfile(os.path.join(dest, 'shared', 'd.step')))
                self.assertEqual(os.path.isfile(os.path.join(dest, 'hw', 'parts', 'h.step')), h)

    def test_detect_project_dir(self):
        self.assertEqual(kproject.detect_project_dir(self.repo, 'HEAD'), 'hw')
        self.assertEqual(kproject.detect_project_dir(self.repo), 'hw')            # the index
        files = [put(self.repo, 'old/old.kicad_pro', '{}'), put(self.repo, 'old/old.kicad_pcb', '()')]
        git(self.repo, 'add', '--', *files)
        git(self.repo, 'commit', '-qm', 'second project')
        with self.assertRaises(kproject.ProjectError):
            kproject.detect_project_dir(self.repo, 'HEAD')

    def test_top_level_project(self):
        repo = new_repo(os.path.join(self.tmp, 'top'))
        files = [put(repo, rel, text) for rel, text in PROJECT.items()]
        git(repo, 'add', '--', *files)
        git(repo, 'commit', '-qm', 'top level')
        self.assertEqual(kproject.detect_project_dir(repo, 'HEAD'), '')
        info = kproject.build(self.dest(), repo, rev='HEAD', project_dir='.')
        self.assertEqual(info['project_dir'], '')
        self.assertTrue(os.path.isfile(info['board']))

    def test_cli(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = kproject.main([self.dest(), '--rev', 'HEAD', '--repo', self.repo])
        self.assertEqual(rc, 0)
        self.assertIn('2 in the hierarchy of myboard.kicad_sch, all present', out.getvalue())

    def test_project_paths_and_helpers(self):
        names = ['hw/a.kicad_pcb', 'hw/sub/b.kicad_sch', 'hw/Templates/t', 'hw/x.kicad_prl', 'other/c.kicad_pcb']
        self.assertEqual(kproject.project_paths(names, 'hw', False), ['hw/a.kicad_pcb', 'hw/sub/b.kicad_sch',
                                                                      'hw/Templates/t'])
        self.assertEqual(kproject.project_paths(names, 'hw', True), ['hw/a.kicad_pcb', 'hw/sub/b.kicad_sch',
                                                                     'hw/Templates/t'])
        self.assertEqual(kproject.norm_project_dir('./'), '')
        self.assertEqual(kproject.norm_project_dir('a\\b/'), 'a/b')
        self.assertEqual(kproject.under('', 'lib'), 'lib')
        self.assertEqual(kproject.under('hw', 'lib'), 'hw/lib')
        self.assertEqual(kproject.count_board_properties('(kicad_pcb\n\t(property "A" "1")\n\t(property "B" "2")\n'), 2)
        with self.assertRaises(kproject.ProjectError):
            kproject.kicad_cli(os.path.join(self.tmp, 'no-kicad-cli'))

    def test_iso_datetime_accepts_git_utc_z(self):
        utc = datetime.timezone.utc
        self.assertEqual(kproject.iso_datetime('2026-10-22T09:00:00Z'), datetime.datetime(2026, 10, 22, 9, tzinfo=utc))
        self.assertEqual(kproject.iso_datetime('2026-10-22T11:00:00+02:00\n'),       # git output ends in a newline
                         datetime.datetime(2026, 10, 22, 9, tzinfo=utc))

    def test_extract_tar_refuses_escapes(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w') as tf:
            for name in ('ok/file.txt', '../evil.txt', '/abs.txt'):
                data = b'data'
                ti = tarfile.TarInfo(name)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
        dest = self.dest('tar')
        self.assertEqual(kproject.extract_tar(buf.getvalue(), dest), 1)
        self.assertTrue(os.path.isfile(os.path.join(dest, 'ok', 'file.txt')))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'evil.txt')))


class DrcTest(unittest.TestCase):
    def test_refill_needs_kicad_10(self):
        done = subprocess.CompletedProcess([], 0, '', '')
        for major, refill, runs in ((9, True, False), (9, False, True), (10, True, True), (11, True, True)):
            with mock.patch.object(config, 'kicad_cli_version', return_value=('%d.0.1' % major, major)), \
                    mock.patch.object(kproject.subprocess, 'run', return_value=done) as run:
                with self.assertRaises(kproject.ProjectError) as e:       # the stand-in writes no report
                    kproject.run_drc('kicad-cli', 'b.kicad_pcb', 'out.json', refill=refill)
                self.assertIn('wrote no report' if runs else 'needs KiCad 10', str(e.exception))
                self.assertEqual(run.called, runs, (major, refill))
                if runs:
                    self.assertEqual('--refill-zones' in run.call_args[0][0], refill)


@unittest.skipUnless(HAVE_GIT, 'git not installed')
class LibraryTest(unittest.TestCase):
    """A library submodule: its own repository inside the project folder, recorded as a gitlink."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_lib_')
        self.repo = new_repo(os.path.join(self.tmp, 'repo'))
        files = [put(self.repo, 'hw/' + rel, text) for rel, text in PROJECT.items()]
        lib = new_repo(os.path.join(self.repo, 'hw', 'parts'))
        lib_files = [put(lib, rel) for rel in ('footprints/R.kicad_mod', 'symbols/R.kicad_sym', 'models/r.step',
                                               'models/sub/c.wrl')]
        git(lib, 'add', '--', *lib_files)
        git(lib, 'commit', '-qm', 'library')
        self.lib_sha = git(lib, 'rev-parse', 'HEAD')
        git(self.repo, 'add', '--', *files)
        git(self.repo, 'update-index', '--add', '--cacheinfo', '160000,%s,hw/parts' % self.lib_sha)
        git(self.repo, 'commit', '-qm', 'project with library')

    def tearDown(self):
        rmtree(self.tmp)

    def test_gitlink(self):
        self.assertEqual(kproject.gitlink(self.repo, 'HEAD', 'hw/parts'), self.lib_sha)
        self.assertEqual(kproject.gitlink(self.repo, None, 'hw/parts'), self.lib_sha)
        self.assertIsNone(kproject.gitlink(self.repo, 'HEAD', 'hw/none'))

    def test_same_dir(self):
        lib = os.path.join(self.repo, 'hw', 'parts')
        self.assertTrue(kproject.same_dir(lib, os.path.join(self.repo, 'hw', '.', 'parts')))
        self.assertTrue(kproject.same_dir(lib.replace('\\', '/'), lib))
        self.assertFalse(kproject.same_dir(lib, self.repo))
        self.assertFalse(kproject.same_dir(lib, os.path.join(self.tmp, 'missing')))

    @unittest.skipUnless(os.name == 'nt', 'Windows short (8.3) names')
    def test_build_from_a_short_name_path(self):
        # GitHub's Windows runners hand out temp folders as C:/Users/RUNNER~1/...: git reports the library's
        # top level in long form, so a plain string compare took the initialised library for a missing one.
        short = short_path(self.repo)
        if not short or os.path.normcase(short) == os.path.normcase(self.repo):
            self.skipTest('no distinct 8.3 name on this volume')
        info = kproject.build(os.path.join(self.tmp, 'copy_short'), short, rev='HEAD', library_dir='parts',
                              library_paths=['footprints'])
        self.assertEqual(info['library'], 'library: 1 files of parts %s (footprints)' % self.lib_sha[:9])

    def test_build_adds_the_library(self):
        dest = os.path.join(self.tmp, 'copy')
        info = kproject.build(dest, self.repo, rev='HEAD', library_dir='parts',
                              library_paths=['footprints', 'symbols'])
        self.assertEqual(info['library'], 'library: 2 files of parts %s (footprints, symbols)' % self.lib_sha[:9])
        self.assertTrue(os.path.isfile(os.path.join(dest, 'hw', 'parts', 'footprints', 'R.kicad_mod')))
        self.assertFalse(os.path.exists(os.path.join(dest, 'hw', 'parts', 'models')))
        dest2 = os.path.join(self.tmp, 'copy2')
        info = kproject.build(dest2, self.repo, rev='HEAD', library_dir='parts')
        self.assertEqual(info['library'], 'library: 4 files of parts %s (whole tree)' % self.lib_sha[:9])

    def test_a_drawing_sheet_in_the_library(self):
        pro = put(self.repo, 'hw/myboard.kicad_pro', '{"pcbnew": {"page_layout_descr_file": "parts/s.kicad_wks"}}')
        lib = os.path.join(self.repo, 'hw', 'parts')
        git(lib, 'add', '--', put(lib, 's.kicad_wks'))
        git(lib, 'commit', '-qm', 'a drawing sheet')
        git(self.repo, 'update-index', '--cacheinfo', '160000,%s,hw/parts' % git(lib, 'rev-parse', 'HEAD'))
        git(self.repo, 'add', '--', pro)
        git(self.repo, 'commit', '-qm', 'use it')
        for paths, missing in (([], []), (['footprints'], ['parts/s.kicad_wks'])):    # library_paths leaves it out
            info = kproject.build(os.path.join(self.tmp, 'copy%d' % len(paths)), self.repo, rev='HEAD',
                                  library_dir='parts', library_paths=paths)
            self.assertEqual(info['missing_drawing_sheets'], missing)

    def test_library_modes(self):
        self.assertEqual(kproject.add_library(self.repo, 'hw', self.lib_sha, self.tmp, 'no', 'parts'),
                         'library: skipped')
        with self.assertRaises(kproject.ProjectError):
            kproject.add_library(self.repo, 'hw', self.lib_sha, self.tmp, 'yes', None)
        msg = kproject.add_library(self.repo, 'hw', '0' * 40, self.tmp, 'auto', 'parts')
        self.assertIn('not available', msg)
        with self.assertRaises(kproject.ProjectError):
            kproject.add_library(self.repo, 'hw', '0' * 40, self.tmp, 'yes', 'parts')

    def test_library_models_tree_and_flat_copies(self):
        staging = os.path.join(self.tmp, 'staging')
        st = models3d.library_models(self.repo, 'HEAD', False, staging, 'hw', 'parts', ['models'])
        self.assertTrue(st.startswith('3-D models: 2 files of parts %s from ' % self.lib_sha[:9]))
        for rel in ('parts/models/r.step', 'parts/models/sub/c.wrl', 'r.step', 'c.wrl'):
            self.assertTrue(os.path.isfile(os.path.join(staging, *rel.split('/'))), rel)
        self.assertFalse(os.path.exists(os.path.join(staging, 'parts', 'footprints')))
        st = models3d.library_models(self.repo, None, True, os.path.join(self.tmp, 's2'), 'hw', 'parts')
        self.assertIn('4 files of parts', st)

    def test_library_models_errors(self):
        with self.assertRaises(models3d.ModelLibraryError):
            models3d.library_models(self.repo, 'HEAD', False, os.path.join(self.tmp, 's'), 'hw', 'nolib')
        # a gitlink to a commit that no checkout has
        git(self.repo, 'update-index', '--cacheinfo', '160000,%s,hw/parts' % ('1' * 40))
        git(self.repo, 'commit', '-qm', 'dangling gitlink')
        with self.assertRaises(models3d.ModelLibraryError) as e:
            models3d.library_models(self.repo, 'HEAD', False, os.path.join(self.tmp, 's'), 'hw', 'parts')
        self.assertIn('no parts checkout has commit', str(e.exception))


@unittest.skipUnless(HAVE_GIT, 'git not installed')
class FolderLibraryTest(unittest.TestCase):
    """A library that is a folder of the same repository, beside the board folders (hw/lib next to hw/board/), as
    kicad-project-template lays it out."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_flib_')
        self.repo = new_repo(os.path.join(self.tmp, 'repo'))
        files = [put(self.repo, 'hw/board/' + rel, text) for rel, text in PROJECT.items()]
        files += [put(self.repo, 'hw/lib/' + rel) for rel in ('footprints/R.kicad_mod', 'symbols/R.kicad_sym',
                                                               '3d_models/r.step', '3d_models/sub/c.wrl')]
        git(self.repo, 'add', '--', *files)
        git(self.repo, 'commit', '-qm', 'board and library folder')
        self.sha = git(self.repo, 'rev-parse', 'HEAD')

    def tearDown(self):
        rmtree(self.tmp)

    def test_library_path(self):
        self.assertEqual(kproject.library_path('hw/board', '../lib'), 'hw/lib')
        self.assertEqual(kproject.library_path('hw', 'parts'), 'hw/parts')
        self.assertEqual(kproject.library_path('', 'lib/'), 'lib')
        for project_dir, lib in (('hw', '../..'), ('', '../lib'), ('hw/board', '../..')):
            with self.assertRaises(kproject.ProjectError):
                kproject.library_path(project_dir, lib)

    def test_library_kind(self):
        self.assertEqual(kproject.library_kind(self.repo, 'HEAD', 'hw/lib'), 'folder')
        self.assertEqual(kproject.library_kind(self.repo, None, 'hw/lib'), 'folder')
        self.assertIsNone(kproject.library_kind(self.repo, 'HEAD', 'hw/none'))
        self.assertIsNone(kproject.library_kind(self.repo, None, 'hw/none'))

    def test_build_adds_the_folder(self):
        dest = os.path.join(self.tmp, 'copy')
        info = kproject.build(dest, self.repo, rev='HEAD', project_dir='hw/board', library_dir='../lib',
                              library_paths=['footprints'])
        self.assertEqual(info['library'], 'library: 1 files of ../lib (folder of this repository, %s) (footprints)'
                         % self.sha[:9])
        self.assertTrue(os.path.isfile(os.path.join(dest, 'hw', 'lib', 'footprints', 'R.kicad_mod')))
        self.assertFalse(os.path.exists(os.path.join(dest, 'hw', 'lib', '3d_models')))
        info = kproject.build(os.path.join(self.tmp, 'copy2'), self.repo, worktree=True, project_dir='hw/board',
                              library_dir='../lib')
        self.assertIn('4 files of ../lib (folder of this repository, working tree)', info['library'])
        info = kproject.build(os.path.join(self.tmp, 'copy3'), self.repo, rev='HEAD', project_dir='hw/board',
                              library='no', library_dir='../lib')
        self.assertEqual(info['library'], 'library: skipped')

    def test_a_drawing_sheet_in_the_library(self):
        pro = '{"schematic": {"page_layout_descr_file": "../lib/sheets/s.kicad_wks"}}'
        git(self.repo, 'add', '--', put(self.repo, 'hw/board/myboard.kicad_pro', pro),
            put(self.repo, 'hw/lib/sheets/s.kicad_wks'))
        git(self.repo, 'commit', '-qm', 'a sheet in the library folder')
        dest = os.path.join(self.tmp, 'copy')
        info = kproject.build(dest, self.repo, rev='HEAD', project_dir='hw/board', library_dir='../lib',
                              library_paths=['footprints'])
        self.assertEqual(info['missing_drawing_sheets'], [])
        self.assertTrue(os.path.isfile(os.path.join(dest, 'hw', 'lib', 'sheets', 's.kicad_wks')))

    def test_library_models_from_the_folder(self):
        staging = os.path.join(self.tmp, 'staging', 'hw', 'board')
        st = models3d.library_models(self.repo, 'HEAD', False, staging, 'hw/board', '../lib', ['3d_models'])
        self.assertEqual(st, '3-D models: 2 files of ../lib (folder of this repository, %s)' % self.sha[:9])
        root = os.path.join(self.tmp, 'staging')
        for rel in ('hw/lib/3d_models/r.step', 'hw/lib/3d_models/sub/c.wrl', 'hw/board/r.step', 'hw/board/c.wrl'):
            self.assertTrue(os.path.isfile(os.path.join(root, *rel.split('/'))), rel)
        self.assertFalse(os.path.exists(os.path.join(root, 'hw', 'lib', 'footprints')))
        st = models3d.library_models(self.repo, None, True, os.path.join(self.tmp, 's2', 'hw', 'board'), 'hw/board',
                                     '../lib')
        self.assertEqual(st, '3-D models: 4 files of ../lib (folder of this repository, working tree)')
        with self.assertRaises(models3d.ModelLibraryError):
            models3d.library_models(self.repo, 'HEAD', False, staging, 'hw/board', '../../..')

    def test_missing_subfolders_add_nothing(self):
        # a new library may have no models folder yet: that is no error (the STEP check names parts without models)
        st = models3d.library_models(self.repo, 'HEAD', False, os.path.join(self.tmp, 's3'), 'hw/board', '../lib',
                                     ['models', '3d_models'])
        self.assertTrue(st.startswith('3-D models: 2 files of ../lib'), st)
        st = models3d.library_models(self.repo, 'HEAD', False, os.path.join(self.tmp, 's4'), 'hw/board', '../lib',
                                     ['models'])
        self.assertTrue(st.startswith('3-D models: 0 files of ../lib'), st)
        info = kproject.build(os.path.join(self.tmp, 'copy4'), self.repo, rev='HEAD', project_dir='hw/board',
                              library_dir='../lib', library_paths=['nothing'])
        self.assertIn('library: 0 files of ../lib', info['library'])


if __name__ == '__main__':
    unittest.main()
