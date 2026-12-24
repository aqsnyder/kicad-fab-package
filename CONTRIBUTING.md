# Contributing

Bug reports, fixes and new checks are welcome. Please open an issue first for anything larger than a fix, so we can
agree on the approach.

## Development setup

```bash
git clone https://github.com/aqsnyder/kicad-fab-package
cd kicad-fab-package
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[test,pdf,toml]"
```

KiCad 9, 10 or 11 is needed only for the KiCad tests and for trying the commands on a real project.

## Tests

```bash
python -m pytest -rs
```

- The unit tests use synthetic fixtures only and need no KiCad (they do need `git` on `PATH`).
- `tests/test_docs.py` checks the docs against the tools' own text and against each other (for example the checks
  report lines that `docs/bom.md` quotes). When a message changes, re-run the docs example and paste the real output.
  It also checks that the newest release heading in `CHANGELOG.md` is the package's `__version__`, so a release adds
  its entry above the older ones and bumps the version in the same change.
- `tests/test_integration_kicad.py` commits KiCad's bundled `pic_programmer` demo (or the project folder named by
  `KFP_TEST_KICAD_PROJECT`) into a scratch repository and runs the whole flow. It also opens two small made-up designs:
  sheets in subfolders with a shared drawing sheet, and the plated pads whose copper is not a flash at their hole.
- `tests/test_board_reader_kicad.py` compares `board_reader.py` with KiCad: field by field with `pcbnew` on KiCad 9 and
  10, and on KiCad 11 with the same board in the older format and with KiCad's position file. A change of
  `pcbnew_dump()` in `export_fab.py` needs the same change in `board_reader.py`.
- These two skip themselves, with the reason, when KiCad 9, 10 or 11 is not found. Set `KFP_SKIP_INTEGRATION=1` to skip
  them on purpose, or `KFP_REQUIRE_KICAD=1` to make them fail instead of skipping.
- To make sure nothing is auto-detected (as on CI, which has no KiCad), point the KiCad paths at a file that does not
  exist: a path given in `KICAD_CLI` / `KICAD_PYTHON` is used as it is, so detection never runs:

  ```bash
  KICAD_CLI=/nonexistent/kicad-cli KICAD_PYTHON=/nonexistent/python python -m pytest -rs
  ```

CI (`.github/workflows/tests.yml`) runs the suite on Ubuntu and Windows with Python 3.9, 3.12 and 3.14, without KiCad,
and once in each of KiCad's own container images for 9, 10 and 11.

## Style

- Python 3.9 compatible, standard library only in the package except `openpyxl` (and the optional extras); KiCad's
  own Python runs one function of `export_fab.py` as a plain script, so that part must stay importable without the
  package.
- Keep lines to about 120 characters and follow the surrounding code.
- Messages say what is wrong and what to do about it, in plain words. A new check gets a name that reads as the
  expectation (`drill: no slots / routed holes`), a level (`error` fails the run, `warn` is printed), and a row in
  `docs/export-fab.md`.
- Outputs stay reproducible: no timestamps, local paths or random ordering in anything the tools write (use the
  commit date, and the manifest's path tags).
- Keep text files LF (`.gitattributes` enforces it).

## Pull requests

- One topic per pull request, with a test for every behaviour change.
- Update the docs (`README.md`, `docs/`) and `CHANGELOG.md` (under *Unreleased*) in the same pull request.
- Make sure `python -m pytest` passes without KiCad; if you have KiCad, run it once with KiCad too.
