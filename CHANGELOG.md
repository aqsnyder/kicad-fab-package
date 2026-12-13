# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.1] - 2026-12-13

### Added

- `library_dir` can name a folder of the same repository, not only a submodule, and may climb out of the project
  folder: `library_dir = "../lib"` serves boards in `hw/<board>/` with the library in `hw/lib/`, as
  kicad-project-template lays them out. Its files and 3-D models are taken at the board's commit (`kicad-project-copy
  --worktree`: from the working tree); a `library_paths` or `library_model_paths` folder it does not have yet adds
  nothing. Before, such a library gave `no library 3-D models` and the STEP check failed on every library part.

### Fixed

- `STEP: origin = XYRS corner` failed on round and rounded boards: the board-only STEP box came from its points
  alone, and a circular outline has no vertex at its top or sides. Circular edges in an x-y plane now add their
  extremes.

## [0.1.0] - 2026-10-25

Initial public release.

### Added

- `kicad-fab-export`: exports a MacroFab fabrication and assembly package from any commit of a KiCad 10 project
  in a git repository, from a `git archive` project copy (the working tree is never read or written):
  - Gerbers (X2 off, checked against an explicit pinned-flag plot), the Gerber job file cut to them, and a layer
    map;
  - Excellon drills with plated, non-plated and filled-and-capped vias (IPC-4761 Type VII) in separate files,
    the filled vias selected by the board's `(filling yes) (capping yes)` tokens, plus KiCad's drill maps and an
    extended drill report;
  - the MacroFab XYRS placement file (mils, bottom-left origin, pad-box centres, bottom-side rotation rule) and
    KiCad's position file;
  - a two-page assembly PDF, the schematic PDF, an InteractiveHtmlBom page, a STEP model and ODB++;
  - the flat MacroFab upload zip, with one-dot member names and reproducible member dates;
  - a manifest with the commands, counts, checks, paste findings, pad-1 offsets and the sha256 of every file.
- Cross-checks: outline vs Gerber extents, drill hits on copper flashes, filled vias found exactly once, schematic
  vs board (DNP, BOM exclusion, value, footprint, MPN), XYRS vs the KiCad position file, no solder paste on parts
  that are not placed (board and plotted Gerbers), designators printed on the assembly drawing, STEP origin and
  models, ODB++ components, iBOM contents, xlsx vs XYRS designators.
- `kicad-macrofab-bom`: the per-designator MacroFab BOM xlsx (shared strings, byte-reproducible with or without lxml
  installed: openpyxl is kept on Python's own XML writer unless `OPENPYXL_LXML` is set), the grouped and
  per-reference BOM csvs, an optional per-designator diff against a baseline BOM xlsx, and a checks report with
  string-hygiene flags (odd MPN characters, house parts, manufacturer-name variants, value + package collisions,
  groups that mix fitted and unfitted parts) that points at the MacroFab walkthrough for checking the BOM lines
  after the import.
- `kicad-bom-check`: regenerates a commit's grouped BOM csv with a fixed kicad-cli recipe and compares it with a
  committed or local csv.
- `kicad-bomdiff`: per-reference diff of two BOM csvs; a missing or unreadable file, a csv without a `Reference`
  column or a grouped BOM is a setup error (exit 2) with a one-line message.
- `kicad-project-copy`: a checked KiCad project copy of a commit (or of the working tree), with an optional
  library submodule. A library checkout (here and in `kicad-fab-export`'s 3-D models) is recognised by comparing
  folders, not path strings, so a path that reaches the tools in another spelling (case, slash style, a Windows
  short 8.3 name) still counts as that checkout.
- Configuration through command-line flags, environment variables and an optional `kicad-fab.toml` /
  `kicad-fab.json` file. Configurable fiducial / mounting-hole recognition for the XYRS and the BOM, an optional
  requirement that the board has filled vias, and the labels used in the reports.
- KiCad install detection on Windows, macOS and Linux (kicad-cli, its Python, its 3-D model library). The newest
  standard install is preferred over `kicad-cli` on `PATH`, and a `kicad-cli` older than KiCad 10 gets a warning on
  stderr.
- Documentation in `docs/` (getting started, the export and its checks, a MacroFab walkthrough, the XYRS format, the
  BOM tools, CLI and configuration references, troubleshooting), with examples produced on KiCad's `pic_programmer`
  demo project.
- Unit tests that need no KiCad, an integration test that runs the whole flow when KiCad 10 is installed, and a
  GitHub Actions workflow (Ubuntu and Windows, Python 3.9 and 3.12).

[Unreleased]: https://github.com/aqsnyder/kicad-fab-package/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/aqsnyder/kicad-fab-package/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/aqsnyder/kicad-fab-package/releases/tag/v0.1.0
