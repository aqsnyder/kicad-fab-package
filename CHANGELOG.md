# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- Plated slots (oval pad holes, such as a USB-C connector's shell pads) were dropped from `NAME_PTH.drl` when the
  filled vias were split out. They are now written, and a check compares them with KiCad's own file.

### Changed

- Slots in the drill files fail the run only when `macrofab` is among the fabs. For PCBWay, Fumax and JLCPCB the check
  is that every oval pad hole is a slot in the files, and the spec sheet gives their number.

## [0.2.0] - 2026-12-15

### Added

- Fab profiles: `kicad-fab-export --fab` (config key `fab`) packages a commit for PCBWay, Fumax or JLCPCB as well as,
  or instead of, MacroFab. Each profile gets its own folder in the package, built from the Gerbers, drills and
  placement data the export has just written and checked (never a second plot), with every zip member compared byte
  for byte with its package file:
  - `pcbway`: a flat Gerber-and-drill zip under the `fab/` names (an empty filled-via drill file left out), a BOM
    xlsx in the columns of PCBWay's sample, a centroid csv per side (mm from the bottom-left outline corner,
    footprint origin, KiCad's rotation) and order notes;
  - `fumax`: one package zip with a spec `README.md`, `SHA256SUMS.txt`, Gerbers, drills, the layer map, ODB++, a BOM
    workbook (`BOM` with supply and substitution columns, `Do Not Place`, `Customer supplied`), a per-reference BOM
    csv, a pick-and-place csv (pad-pattern centre where it is away from the footprint origin), the assembly drawing,
    KiCad's position file and the STEP; and the flat Gerber-and-drill zip;
  - `jlcpcb`: a Gerber zip under Protel extensions, a BOM csv (`Comment`, `Designator`, `Footprint`, `LCSC Part #`
    from the symbols' `LCSC` field) and a CPL csv. Built from JLCPCB's documentation; no order has been placed with
    it yet, and it applies no rotation corrections;
  - `auto`: the profile the board's `FAB` text variable names, as kicad-project-template's `hw/fab.py set` writes it.

  The default stays `macrofab`, so a repository that sets nothing gets the same package as before. Without
  `macrofab` in the list the MacroFab upload zip is not written.
- The fab rules file, `fab-rules.toml` or `fab-rules.json` in the project folder (`--fab-rules`, config key
  `fab_rules`), read from the commit being exported: consigned parts, part numbers that must not be substituted or
  need approval, approved alternates, per-line notes, generic house parts, Do Not Place reasons, order settings
  that add to or replace rows of the PCB specification table, a request, fab and assembly notes, questions and
  remarks for the order form, with per-fab overrides. Unknown sections and keys are errors.
- A spec sheet per profile (Markdown): the files, the PCB specification from the board's stackup, tracks and drill
  files, the filled-and-capped vias, assembly facts, consigned parts, substitution rules, the placement file's
  conventions and the parts whose pad centre is away from their footprint origin.
- Checks per profile: the BOM and the placement files hold every fitted part once; every zip is CRC-clean and
  byte-identical to the package files; the rules name only part numbers that are on fitted parts (warning); every
  fitted part's origin is inside the outline box (warning); a surface finish and mask and silkscreen colours are
  stated (warning); for JLCPCB, every fitted part has an LCSC number (warning).
- The manifest records `fab`, `fab_rules` and, per profile, `fabs`: its files, zips (members, size, sha256), notes
  and counts. The summary has a `fab rules` step and a step per profile.
- `docs/fabs.md`, with examples from a public board repository.

### Changed

- `kicad-fab-export --zip-only` stops with a message on a package that was exported without `macrofab` in `--fab`
  (it has no MacroFab zip to re-pack).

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

[Unreleased]: https://github.com/aqsnyder/kicad-fab-package/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/aqsnyder/kicad-fab-package/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/aqsnyder/kicad-fab-package/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/aqsnyder/kicad-fab-package/releases/tag/v0.1.0
