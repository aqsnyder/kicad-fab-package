"""3-D models of a library submodule or library folder, staged for a project copy (library module).

library_models() puts the model files of the library submodule <project_dir>/<library_dir>, at the commit the board's
revision points the submodule at, under <proj>/<library_dir>/... and also flat in <proj> (some footprints name a bare
model file, which KiCad resolves against the project folder). The library checkout is the work tree's own submodule if
it is initialised and has the commit, else the main checkout's (a linked git worktree usually has an empty submodule).
"""
import io
import os
import subprocess
import tarfile

try:
    from .kproject import ProjectError, library_kind, library_path, same_dir, tracked
except ImportError:  # imported as a plain module from its folder
    from kproject import ProjectError, library_kind, library_path, same_dir, tracked


class ModelLibraryError(Exception):
    pass


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise ModelLibraryError('command failed: %s\n%s\n%s' % (' '.join(cmd), r.stdout[-2000:], r.stderr[-2000:]))
    return r.stdout


def library_models(top, rev, worktree, proj, project_dir, library_dir, model_paths=None):
    """Stage the library's 3-D models into proj; returns a short status string.

    top: the repo work tree; rev: the commit (ignored with worktree=True, which reads the gitlink from the index);
    project_dir: repo-relative project folder ('' = top level); library_dir: the submodule folder relative to it;
    model_paths: folders inside the library to take (empty or None: the whole library).
    A library that is a folder of this repository (not a submodule) is taken from top at rev (worktree: from the
    working tree); library_dir may then climb out of the project folder (../lib).
    Raises ModelLibraryError when there is no gitlink or no checkout has the commit."""
    try:
        sub = library_path(project_dir, library_dir)
        kind = library_kind(top, None if worktree else rev, sub)
    except ProjectError as e:
        raise ModelLibraryError(str(e))
    paths = list(model_paths or [])
    if kind == 'folder':
        try:   # a model folder the library does not have (yet) adds nothing; git archive would fail on it
            specs = tracked(top, None if worktree else rev,
                            ['%s/%s' % (sub, p.replace('\\', '/').strip('/')) for p in paths] or [sub])
        except ProjectError as e:
            raise ModelLibraryError(str(e))
        items = []
        if not specs:
            pass
        elif worktree:
            for rel in _run(['git', '-C', top, 'ls-files', '--'] + specs).splitlines():
                src = os.path.join(top, *rel.split('/'))
                if os.path.isfile(src):
                    with open(src, 'rb') as f:
                        items.append((rel, f.read()))
        else:
            data = subprocess.run(['git', '-C', top, 'archive', '--format=tar', rev, '--'] + specs,
                                  capture_output=True)
            if data.returncode:
                raise ModelLibraryError('git archive %s -- %s: %s' % (rev, ' '.join(specs),
                                                                      data.stderr.decode('utf-8', 'replace').strip()))
            with tarfile.open(fileobj=io.BytesIO(data.stdout)) as tf:
                items = [(m.name, tf.extractfile(m).read()) for m in tf.getmembers() if m.isfile()]
        n = _stage(proj, library_dir, ((rel[len(sub) + 1:], blob) for rel, blob in items))
        return '3-D models: %d files of %s (folder of this repository, %s)' % (
            n, library_dir, 'working tree' if worktree else
            _run(['git', '-C', top, 'rev-parse', '--verify', rev + '^{commit}']).strip()[:9])
    if worktree:
        line = _run(['git', '-C', top, 'ls-files', '-s', sub]).split()
        sha = line[1] if len(line) > 1 else ''
    else:
        line = _run(['git', '-C', top, 'ls-tree', rev, sub]).split()
        sha = line[2] if len(line) > 2 else ''
    if not sha:
        raise ModelLibraryError('no %s gitlink at %s' % (library_dir, rev))
    common = _run(['git', '-C', top, 'rev-parse', '--path-format=absolute', '--git-common-dir']).strip()
    cands = [os.path.join(top, *sub.split('/')), os.path.join(os.path.dirname(common), *sub.split('/'))]
    for lib in cands:
        r = subprocess.run(['git', '-C', lib, 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
        own = r.returncode == 0 and bool(r.stdout.strip()) and same_dir(r.stdout.strip(), lib)
        if own and subprocess.run(['git', '-C', lib, 'cat-file', '-e', sha + '^{commit}'],
                                  capture_output=True).returncode == 0:
            data = subprocess.run(['git', '-C', lib, 'archive', '--format=tar', sha] + (['--'] + paths if paths else []),
                                  capture_output=True, check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                n = _stage(proj, library_dir, [(m.name, tf.extractfile(m).read()) for m in tf.getmembers()
                                               if m.isfile()])
            return '3-D models: %d files of %s %s from %s' % (n, library_dir, sha[:9], lib)
    raise ModelLibraryError('no %s checkout has commit %s (looked in %s)' % (library_dir, sha, ', '.join(cands)))


def _stage(proj, library_dir, items):
    """Write each (library-relative name, bytes) under proj/<library_dir>/ and flat in proj; returns the count."""
    n = 0
    for name, blob in items:
        parts = [x for x in name.split('/') if x]
        if not parts or '..' in parts:
            continue
        for dst in (os.path.normpath(os.path.join(proj, *library_dir.split('/'), *parts)),
                    os.path.join(proj, parts[-1])):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(blob)
        n += 1
    return n
