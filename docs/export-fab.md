# kicad-fab-export

```text
kicad-fab-export REV --out DIR [options]
kicad-fab-export --zip-only --out DIR
```

Exports the fabrication and assembly package of commit `REV` into `DIR`, checks it, and packs the MacroFab upload
zip. With `--fab pcbway`, `fumax`, `jlcpcb` or `auto` it also (or instead) writes that fab's own files from the same
package: see [Fab profiles](fabs.md). Every flag is in the [CLI reference](cli.md#kicad-fab-export).

## How a run goes

1. **Project copy.** `git archive REV` of the project folder (and, with `library_dir`, of the library: a submodule at
   the commit the board points it at, or a folder of the repository at `REV`) is unpacked into a temporary work folder. No design file is read from the
   working tree (only the optional [config file](configuration.md#the-config-file) is), and nothing in the repository
   is written. `REV` can be any commit, including one on no branch (that is a warning, see
   [checks](#checks)).
2. **Facts.** The board text (plot settings, layers, vias, the `REVISION` property), the footprint facts (outline,
   footprints, pads, paste, courtyards, vias), and the schematic netlist and BOM from `kicad-cli`. The footprint facts
   come from a `pcbnew` dump run with KiCad's Python on KiCad 9 and 10. KiCad 11 has no `pcbnew` module; there the tool
   reads them from the board file itself (see [The board reader](#the-board-reader)).
3. **Steps.** Gerbers, drill, placement (XYRS and position file), paste, schematic PDF, assembly PDF, STEP, ODB++,
   iBOM. A step whose inputs failed is skipped (`SKIP ... needs gerbers`), the others still run.
4. **Checks** are collected throughout (see [Checks](#checks)); then the layer map, the upload zip, the folders of
   the other [fab profiles](fabs.md) named with `--fab`, and the manifest are written, and a summary is printed.

The outputs are written even when a check fails, so you can look at what is wrong. On success the work folder is
deleted (unless `--work DIR` or `--keep-work`); on failure it is kept and the last summary line names it.

`NAME`, the prefix of every file, is `--name`, else the [`name_template`](configuration.md#name_template)
(`{project}_v{revision}` by default, with the board's `REVISION` property). It must match `[A-Za-z0-9_.-]+`.

## Output files

| File | What it is | Notes |
|---|---|---|
| `fab/NAME_<layer>.gbr` | Gerbers: every copper layer, F/B mask, F/B paste, F/B silkscreen, Edge.Cuts | plotted with `kicad-cli pcb export gerbers --board-plot-params` (the board's own plot settings). The layer part of the name is KiCad's file name without the `<project>-` prefix, every run of other characters made `_` (`L3 (+Sig2)` becomes `NAME_L3_Sig2.gbr`) |
| `fab/NAME_job.gbrjob` | KiCad's Gerber job file | cut to the fab Gerbers and renamed to match them |
| `fab/NAME_layer_map.csv` | KiCad layer, board layer name, function, polarity, fab file, KiCad file, upload file | one row per Gerber and per drill file (example below) |
| `fab/NAME_PTH.drl` | plated holes | Excellon, mm, decimal, absolute origin (the Gerber frame) |
| `fab/NAME_PTH_FILLED.drl` | filled-and-capped vias (IPC-4761 Type VII) | moved out of the PTH file; always written, empty on a board without filled vias |
| `fab/NAME_NPTH.drl` | non-plated holes | |
| `fab/NAME_PTH_drl_map.pdf`, `fab/NAME_NPTH_drl_map.pdf` | KiCad's drill maps | before the split |
| `fab/NAME_drill_report.txt` | KiCad's drill report | with the split and a tool table of the three final files appended |
| `fab/NAME_odb.zip` | ODB++ | reference only, never in the upload zip |
| `assembly/NAME.XYRS` | MacroFab placement file | see [XYRS](xyrs.md) |
| `assembly/NAME_pos.csv` | KiCad's position file | csv, mm, both sides, absolute origin (so Y is negative), raw KiCad rotation, DNP parts left out; reference only |
| `assembly/NAME_assembly.pdf` | assembly drawing: page 1 F.Fab + Edge.Cuts, page 2 B.Fab + Edge.Cuts mirrored | title block, 1:1, black and white, DNP parts sketched and crossed out. Without `pypdf`: two one-page files, `_assembly_top.pdf` and `_assembly_bottom.pdf` (the designator check still runs on them) |
| `assembly/NAME_ibom.html` | InteractiveHtmlBom page, pin 1 highlighted | only with `--ibom-pkg` |
| `docs/NAME_schematic.pdf` | the whole schematic hierarchy | KiCad's built-in default colour theme |
| `docs/NAME.step` | board and 3-D models | DNP parts left out (`--step-with-dnp` keeps them); origin = the XYRS corner, so the board spans 0..W x 0..H mm |
| `docs/NAME_export_manifest.json` | the record of the run | see [The manifest](#the-manifest) |
| `NAME_macrofab_upload.zip` | the upload | see [The upload zip](#the-upload-zip); written when `fab` holds `macrofab` (the default) |
| `pcbway/...`, `fumax/...`, `jlcpcb/...` | that fab's Gerber zip, BOM, placement file and spec sheet | only with `--fab pcbway`, `fumax`, `jlcpcb` or `auto`; see [Fab profiles](fabs.md) |
| `bom/...` | written by [`kicad-macrofab-bom`](bom.md) | read here (the xlsx goes into the zip), never written |

The layer map of the demo:

```text
order,kicad_layer,board_layer_name,function,polarity,fab_file,kicad_file,upload_file
1,F.Cu,top_layer,"Copper,L1,Top",Positive,pic_programmer_v1.0_top_layer.gbr,pic_programmer-top_layer.gbr,pic_programmer_v1_0.GTL
2,B.Cu,bottom_layer,"Copper,L2,Bot",Positive,pic_programmer_v1.0_bottom_layer.gbr,pic_programmer-bottom_layer.gbr,pic_programmer_v1_0.GBL
3,F.Paste,F.Paste,"SolderPaste,Top",Positive,pic_programmer_v1.0_F_Paste.gbr,pic_programmer-F_Paste.gbr,pic_programmer_v1_0.GTP
4,B.Paste,B.Paste,"SolderPaste,Bot",Positive,pic_programmer_v1.0_B_Paste.gbr,pic_programmer-B_Paste.gbr,pic_programmer_v1_0.GBP
5,F.Silkscreen,F.Silkscreen,"Legend,Top",Positive,pic_programmer_v1.0_F_Silkscreen.gbr,pic_programmer-F_Silkscreen.gbr,pic_programmer_v1_0.GTO
6,B.Silkscreen,B.Silkscreen,"Legend,Bot",Positive,pic_programmer_v1.0_B_Silkscreen.gbr,pic_programmer-B_Silkscreen.gbr,pic_programmer_v1_0.GBO
7,F.Mask,F.Mask,"SolderMask,Top",Negative,pic_programmer_v1.0_F_Mask.gbr,pic_programmer-F_Mask.gbr,pic_programmer_v1_0.GTS
8,B.Mask,B.Mask,"SolderMask,Bot",Negative,pic_programmer_v1.0_B_Mask.gbr,pic_programmer-B_Mask.gbr,pic_programmer_v1_0.GBS
9,Edge.Cuts,Edge.Cuts,Profile,Positive,pic_programmer_v1.0_Edge_Cuts.gbr,pic_programmer-Edge_Cuts.gbr,pic_programmer_v1_0.BOR
,drill,,"Plated holes, not filled",,pic_programmer_v1.0_PTH.drl,,pic_programmer_v1_0_PTH.XLN
,drill,,"Plated + Filled/Plugged, Non-Conductive (IPC-4761 VII)",,pic_programmer_v1.0_PTH_FILLED.drl,,pic_programmer_v1_0_PTH_FILLED.XLN
,drill,,Non-plated holes,,pic_programmer_v1.0_NPTH.drl,,pic_programmer_v1_0_NPTH.XLN
```

### Gerbers

The fab Gerbers come from the board's own plot settings, so what you see in KiCad's Plot dialog is what you get.
A second plot with explicit flags (`-l <the fab layers> --no-x2 --no-netlist --no-protel-ext --precision 6`, plus
`--subtract-soldermask` / `--disable-aperture-macros` when the board sets them) must give identical files, dates
aside: that check catches a plot setting nobody wrote down. Gerber X2 attributes and netlist attributes must be off.
If the board turns them on, the export does not fail: it takes the files from the explicit `--no-x2 --no-netlist`
plot instead, prints a warning per setting and says so in a `NOTE` (see the
[unmodified demo](troubleshooting.md#x2-attributes-and-protel-extensions)). Never `--check-zones`: the zone fills
committed in the board are what gets plotted.

Silkscreen strokes thinner than 0.127 mm (MacroFab's 5 mil minimum line) are counted per width in the summary and
the manifest. That is a count for the DFM email, not a check.

### Drills and filled vias

`kicad-cli pcb export drill` writes Excellon in mm with decimal coordinates, absolute origin and separate plated and
non-plated files. Then every via with `(filling yes)` and `(capping yes)` in the board (or inherited from the board's
`(setup ...)` defaults) is moved, by coordinate and drill size, out of the plated file into `NAME_PTH_FILLED.drl`,
because MacroFab marks fill per drill file. The selection is by those board tokens, never by tool size: a via drill
can sit a few micrometres from a pad drill. The demo's filled-via file:

```text
M48
; Filled and capped vias (IPC-4761 Type VII, non-conductive fill, capped): 4 holes split from pic_programmer_v1.0_PTH.drl by export_fab.py
; DRILL file KiCad 10.0.7 date 2026-10-25T06:37:49
; FORMAT={-:-/ absolute / metric / decimal}
...
METRIC
; #@! TA.AperFunction,Plated,PTH,ViaDrill
T1C0.400
%
G90
G05
T1
X122.0Y-134.0
X124.0Y-134.0
X126.0Y-134.0
X128.0Y-134.0
M30
```

The drill report keeps KiCad's tables (before the split) and appends the split and the final files:

```text
Filled-via split (export_fab.py):
    4 holes (vias with (filling yes) (capping yes) in the board, drill 0.400 mm) moved from pic_programmer-PTH.drl to pic_programmer_v1.0_PTH_FILLED.drl
    (IPC-4761 Type VII: non-conductive epoxy fill, capped). pic_programmer_v1.0_PTH.drl keeps 244 plated holes; pic_programmer_v1.0_NPTH.drl has 7.
    The tables above and the drill maps are KiCad's, before the split (248 plated holes).
    Renamed: pic_programmer-PTH.drl -> pic_programmer_v1.0_PTH.drl, pic_programmer-NPTH.drl -> pic_programmer_v1.0_NPTH.drl.

Final drill files (read back from the three files written; tool, finished diameter mm, hits):
    pic_programmer_v1.0_PTH.drl: 244 holes
        T2  0.600  x6
...
    pic_programmer_v1.0_PTH_FILLED.drl: 4 holes
        T1  0.400  x4
    pic_programmer_v1.0_NPTH.drl: 7 holes
        T1  3.500  x1
        T2  4.300  x6
```

A board without filled vias passes the filled-via checks and gets an empty `NAME_PTH_FILLED.drl`, unless you set
[`require_filled_vias`](configuration.md#require_filled_vias); pin the count with `--expect filled=N` either way.

### Placement, PDFs, STEP, ODB++, iBOM

- **XYRS and position file**: see [XYRS](xyrs.md). The manifest also records each row's pad-1 offset and the parts
  whose body (courtyard centre) is more than 0.25 mm from the XYRS point.
- **Assembly PDF**: `kicad-cli pcb export pdf` of F.Fab (page 1) and B.Fab mirrored (page 2), each with Edge.Cuts,
  the board's drawing sheet and `DOC_TYPE` set to `Top Assembly` / `Bottom Assembly`, merged with `pypdf` (two
  files without it). With PyMuPDF, every XYRS designator must be printed on its side's page; that check runs on
  the merged file or on the two files alike.
- **STEP**: `--subst-models --min-distance 0.01mm --user-origin <XYRS corner>`, DNP parts left out. Models resolve as
  in the repository checkout: `${KIPRJMOD}/<library_dir>/...` from the staged library, other `${KIPRJMOD}/...` files of
  the repository, and KiCad's own model library (`KICAD<N>_3DMODEL_DIR`, under whichever KiCad version's name the board
  uses). A footprint that names a bare file gets a flat copy only when it has no other model, so no part ends up with
  two coincident bodies. The origin is verified on a second, board-only STEP (its box includes the extremes of circular
  edges, so a round board measures its full size).
- **ODB++**: zip, mm, reference only.
- **iBOM**: run with KiCad's Python from the unpacked InteractiveHtmlBom package given by `--ibom-pkg`, with tracks,
  nets, the `MPN` field and pin 1 highlighted on every part; without `--ibom-pkg` it is skipped with a warning, and on
  KiCad 11, whose Python has no `pcbnew` module for InteractiveHtmlBom to use, always.

### The board reader

`board_reader.py` gives the same facts as the `pcbnew` dump from the `.kicad_pcb` file alone, for boards saved by
KiCad 9, 10 or 11. The export uses it with KiCad 11. On every demo board of KiCad 9.0.9 and 10.0.9 it agrees with
`pcbnew` to 0.00001 mm in positions, pad boxes, courtyards and the outline. Two things differ by design:

- the pad size of a part at an odd angle, and of a custom pad, is exact, while `pcbnew` measures a polygon inside the
  round corners and gives up to 0.005 mm less on those boards;
- the box of a text on a paste or courtyard layer is an estimate, because the font's measures are not in the file.

KiCad 11 can scale a footprint; its pads and graphics are read with that scale. KiCad 11.0.0 RC1 applies the scale twice
to the custom-shape pads of such a part in the Gerber and ODB++ files, so with KiCad 11 a warning names these parts:
compare the Gerbers with the board there.

## Checks

Where a check name below says `pcbnew`, KiCad 11 runs print `the board reader` (`pcbnew centre-line box` is `the board
reader's centre-line box` there), and the `pcbnew facts` step is `footprint facts`.

Each check prints `ok`, `WARN` (printed only) or `FAIL` (exit code 1). A step that raises an error prints `FAIL` in
the steps list and also makes the exit code 1. The names below are the exact check names (with the counts of your
board filled in).

### Board and Gerbers

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `project copy: every drawing sheet the project names is in it` | warn | the detail names a drawing sheet of the `.kicad_pro` that is not in the copy: it is not in the repository at that commit, its path is absolute or has a variable in it, or [`library_paths`](configuration.md#library_paths) leaves it out of a library submodule. The PDFs show KiCad's default sheet where KiCad cannot find the named one |
| `board: unique references on footprints with pads` | error | two footprints share a reference: annotate the board |
| `board: format A is newer than the newest the board reader knows (B)` | warn | only with KiCad 11 or newer: the board has a file format this version was not tested with; compare the XYRS with the KiCad position file |
| `board: N scaled footprints with custom-shape pads: compare the Gerbers with the board` | warn | only with KiCad 11, and only when there are any: the detail names the parts whose custom pads KiCad 11.0.0 RC1 plots at a wrong size ([why](#the-board-reader)) |
| `board plot params: X2 attributes off (usegerberattributes no)` | warn | X2 is on in the Plot dialog; the files come from the explicit X1 plot instead. Turn it off and save the board |
| `board plot params: netlist attributes off (usegerberadvancedattributes no)` | warn | the same for netlist attributes |
| `board plot params: absolute origin (useauxorigin no)` | error | "Use drill/place file origin" is on; the drills, Gerbers and XYRS must share the absolute frame |
| `gerbers: N copper + 7 fab layers in the gbrjob` | error | the board's plot settings do not select every fab layer; the step fails with `fab layer set incomplete` ([example](troubleshooting.md#fab-layer-set-incomplete)) |
| `gerbers: X2 off in all N files (no %TF/%TA/%TO/%TD lines)` | error | an X2 attribute line is in a written file |
| `gerbers: --board-plot-params output identical to the pinned flags (...)` | warn | the board's plot settings differ from the written-down flags (Protel extensions, precision, ...); the detail names each file, including files written by only one of the two plots |
| `outline: Edge.Cuts Gerber extents = pcbnew centre-line box (Y negated)` | error | the outline Gerber and the board disagree by 1 um or more: a broken or open outline, or graphics on Edge.Cuts outside the board |

### Drills

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `drill: Excellon header has METRIC and FMAT,2` | error | an unexpected Excellon header (a kicad-cli change) |
| `drill: no slots / routed holes (MacroFab wants slots on Edge.Cuts)` | error, only with `macrofab` among the fabs | an oval pad drill or a routed hole; draw the slot on Edge.Cuts instead |
| `drill: every oval pad hole is a slot in the drill files (N)` | error, for the other fabs | an oval pad drill is missing from KiCad's drill files |
| `drill: the slots of KiCad's files are all in the package files (N)` | error | a slot was lost when the filled vias were split into their own file |
| `drill: every via is a through via F.Cu-B.Cu` | error | a blind, buried or micro via |
| `drill: pcbnew and the board text list the same number of vias` | error | the board text parser and pcbnew disagree (report it as a bug) |
| `drill: pcbnew sees the same filled vias (...)` | error | the vias pcbnew reports as filled and capped are not the set found in the board text; with `require_filled_vias`, also a board with none |
| `drill: protected vias are all filled AND capped (Type VII)` | error | a via is filled but not capped, or capped but not filled |
| `drill: each filled via found exactly once in the PTH file` | error | a filled via has no hit (or more than one) at its coordinate and drill size in KiCad's PTH file; with `require_filled_vias`, also a board with none |
| `drill: map PTH/NPTH written` | error | KiCad wrote no drill map (only shown when it fails) |
| `drill: PTH + filled = KiCad PTH (a + b = c)` | error | holes were lost or duplicated in the split |
| `drill: all N hits inside the outline (...)` | error | a hit outside the board: a wrong drill origin |
| `drill/Gerber line-up on <layer>: every plated hit sits on a copper flash` | error | a plated hit without the copper of its pad or via on an outer layer: a frame mismatch. The copper is a flash at the hit, or beside it when the pad has an offset, or a region around it when the board plots without aperture macros. A ring that the pad or via setting removes from the layer is counted in the detail and is no failure |

### Placement

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `XYRS: every row inside 0..W x 0..H mil (no negatives)` | error | a part's pad box centre is outside the outline box |
| `XYRS: board and schematic agree (DNP, BOM exclusion, value, footprint, MPN; MPN on fitted parts; ASCII)` | error | the detail lists each disagreement (Update PCB from Schematic), each fitted part with no `MPN`, and each non-ASCII value, footprint or MPN |
| `XYRS: Populate 1 set = the kicad-cli BOM refs (N)` | error | the parts the XYRS marks fitted are not the parts in kicad-cli's BOM (usually a DNP part still in the BOM) |
| `XYRS: <ref> rotation r rounded to n`, `XYRS: <ref> has no pads: footprint origin used`, `XYRS: <ref> Populate 1 but Value/MPN ... contains DNP/DNM` | warn | an off-grid rotation (the XYRS has whole degrees), a part placed by its origin, or text MacroFab may read as "do not place" |
| `XYRS: N data rows, 12 tab fields each` | error | a tab or line break inside a field |
| `pos: rows = footprints not excluded from pos files and not DNP (N)` | error | KiCad's position file has other rows than expected |
| `pos: absolute frame = Gerber frame (...)` | error | KiCad's position file is not in the absolute frame |
| `XYRS vs KiCad pos: same frame on the N parts whose origin is the pad centre (...)` | error | the XYRS transform disagrees with KiCad's own file. A board with no such part passes, with `no such part: nothing to compare` |
| `XYRS vs KiCad pos: rotation = pos Rot (top) / pos Rot + 180 (bottom) on all N shared parts` | error | the rotation rule disagrees with KiCad's file |

### Paste on parts that are not placed

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `paste: no paste in the board on the N Populate 0 parts (...)` | error | a Populate 0 part has pads on a paste layer, or footprint graphics on F/B.Paste (a filled exposed-pad window is the usual one; named by uuid) |
| `paste: no paste flash, region or draw inside a Populate 0 part's pad box (its own side)` | error | the plotted paste Gerber prints paste where nothing will be placed |
| `paste: <ref> carries paste, accepted by --accept-dnp-paste: ...` | warn | you accepted it; tell MacroFab "no paste at `<ref>`" (also written as a `NOTE`) |
| `paste: <ref> is in --accept-dnp-paste but carries no paste: drop it from the list` | warn | a stale entry |
| `paste: every fitted SMT (Type 1) row has paste in its pad box (...)` | warn | a fitted SMT part without paste; also the control that the paste checks see paste at all |
| `paste: no board-level (non-footprint) graphics on F/B.Paste` | warn | board graphics on a paste layer, not tied to any part |

### PDFs, STEP, ODB++, iBOM

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `schematic PDF: N pages >= M hierarchy sheets` | error | sheets missing from the PDF |
| `assembly PDF: pypdf missing, written as two files` | warn | install `pypdf` (`[pdf]` extra); the designator check below still runs, on the two files |
| `assembly PDF: 2 pages (top, bottom mirrored)` | error | the merge went wrong |
| `assembly PDF: designators not checked (no PyMuPDF)` | warn | install PyMuPDF (`[pdf]` extra; AGPL-3.0) to run the next check |
| `assembly PDF: every XYRS designator is printed on its side's page (N)` | error | a placed part has no `${REFERENCE}` text on its Fab layer ([example](troubleshooting.md#designators-missing-on-the-assembly-drawing)) |
| `STEP: components in the file = parts with a resolved model (N)` | warn | the STEP has other components than expected |
| `STEP: parts whose footprint lists the same model file twice (...)` | warn | two coincident bodies |
| `STEP: <library_dir> 3-D models added to the project copy` | error | with `library_dir` set: the library's models could not be staged (no checkout has the commit) |
| `STEP: every placed part with a model entry gets a model` | error | every model entry of a part points at a file that does not exist |
| `STEP: N model entries do not resolve (each of these parts has another entry that does)` | warn | extra model entries that do not resolve |
| `STEP: fitted parts with no 3-D model in their footprint` | warn | the footprint has no model at all |
| `STEP: origin = XYRS corner (board spans 0..W x 0..H mm)` | error | the STEP origin is not the XYRS corner |
| `ODB++: components = footprints with pads (N)` | warn | kicad-cli's ODB++ lists other components |
| `ODB++: filling layer carries the filled vias` | warn | the ODB++ filling layer does not match the filled vias |
| `iBOM: skipped (no --ibom-pkg)` | warn | no iBOM was asked for |
| `iBOM: skipped, KiCad 11 cannot make it` | warn | InteractiveHtmlBom needs KiCad's `pcbnew` module ([why](troubleshooting.md#ibom-skipped-kicad-11-cannot-make-it)) |
| `iBOM: BOM parts = XYRS Populate 1 (...)` | error | the iBOM and the XYRS disagree on fitted parts or sides |
| `iBOM: title block revision = R` | error | the iBOM page shows another revision |
| `iBOM: pin 1 highlighted on every part (highlight_pin1 = all)` | warn | the InteractiveHtmlBom version ignored the option |

### Counts, commit and zip

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `expect KEY = N` | error | a `--expect` count changed ([example](troubleshooting.md#an-expected-count-changed)) |
| `source commit is on a branch or tag (...)` | warn | `REV` is a scratch commit on no branch or tag; its hash and subject go into the XYRS header, the manifest and the zip dates, so re-run on the final commit before keeping the outputs |
| `upload zip: member names are flat, start with BASE and have exactly one dot (before the extension)` | error | a member name MacroFab could misread |
| `xlsx vs XYRS: same designators (N), unique, same Populate` | error | `bom/NAME_macrofab.xlsx` and the XYRS disagree; the zip is **not** written (an existing zip is reported as out of date). Re-run both tools on the same commit |
| `xlsx vs XYRS: xlsx has a Designator column` | error | the xlsx in `bom/` is not a MacroFab BOM |
| `xlsx vs XYRS: openpyxl missing, not checked` | warn | install openpyxl |
| `upload zip: no bom/NAME_macrofab.xlsx yet (...)` | warn | the zip was packed without the BOM; run `kicad-macrofab-bom`, then `--zip-only` |
| `upload zip: N members, CRC ok, byte-identical to the package files, no PDF / ODB++ / gbrjob` | error | the zip is corrupt or differs from the files it was built from |

`--expect` keys: `fitted` (Populate 1 rows), `rows` (all XYRS rows), `pop0`, `fitted_top`, `fitted_bottom`, `pth`
(plated hits, filled vias excluded), `filled`, `npth`, `pages` (schematic PDF pages).

### Fab profiles

Each `--fab` profile other than `macrofab` adds checks named after it (`<fab>` is `pcbway`, `fumax` or `jlcpcb`;
`ZIP` a zip that profile wrote). The profiles themselves are described in [Fab profiles](fabs.md).

| Check | Level | A FAIL / WARN means |
|---|---|---|
| `<fab>: every part number the fab rules name is on a fitted part` | warn | a `[bom]` entry names a part number no fitted part has (a typo, or a part that left the design): its rule does nothing |
| `<fab>: the BOM lines hold every fitted part once (N parts on M lines)` | error | the BOM this profile wrote does not hold exactly the fitted parts of the placement data |
| `<fab>: every fitted part's footprint origin is inside the board outline box` | warn | a fitted part sits outside the outline box (an edge connector can; anything else is a misplaced footprint), so its placement coordinate is outside 0..W x 0..H |
| `<fab>: surface finish and the mask and silkscreen colours are in the board stackup or the fab rules` | warn | the spec has no finish, mask colour or silkscreen colour: set them in the board stackup or in `[spec]` |
| `<fab>: ZIP holds N members, CRC ok, each byte-identical to its package file` | error | the zip is corrupt, two members have the same name, or a member differs from the file it was built from |
| `pcbway: the centroid files hold every fitted part once (N)` | error | the two centroid files together do not hold exactly the fitted parts |
| `fumax: the pick-and-place file holds every fitted part once (N)` | error | the same, for the one pick-and-place file |
| `jlcpcb: every fitted part has an LCSC part number (the symbol's LCSC field)` | warn | those parts have no LCSC number |

## The manifest

`docs/NAME_export_manifest.json` records the run. Local paths are written as tags (`<repo>`, `<main-checkout>`,
`<work>`, `<out>`, `<export_fab.py>`, `<ibom-pkg>`, `kicad-cli`, `kicad-python`), so manifests from two machines can be
diffed. Its keys, with values from the demo's v1.1 package (trimmed):

| Key | Contents | Example |
|---|---|---|
| `name`, `upload_base` | NAME and the dot-free upload base | `"pic_programmer_v1.1"`, `"pic_programmer_v1_1"` |
| `board`, `revision`, `release_date` | the board's `BOARD_NAME`, `REVISION` and `RELEASE_DATE` properties | `null`, `"1.1"`, `null` |
| `commit`, `subject`, `commit_date`, `refs_containing_commit` | the source commit | `"b483688d28da..."`, `["refs/heads/main", "refs/tags/v1.1"]` |
| `kicad`, `generator`, `ibom`, `library` | tool versions and the library status | `"KiCad 10.0.7"`, `"export_fab.py"` |
| `fab`, `fab_rules`, `fabs` | the fab profiles of the run (`auto` resolved); with a profile other than `macrofab`, the rules file's path in the repository and, per profile, its files, zips, notes and counts ([Fab profiles](fabs.md#checks)) | `["macrofab"]` |
| `xyrs_origin_kicad_mm`, `board_size_mil`, `board_size_mm` | the XYRS frame | `[73.66, 139.7]`, `[6300.0, 3900.0]`, `[160.02, 99.06]` |
| `aux_origin_mm_not_used`, `plot_params`, `forced_x1` | the board's aux origin (ignored), its plot settings, whether X2 forced the X1 plot | `[62.23, 153.67]`, `{...}`, `false` |
| `layer_map` | the layer map rows | |
| `filled_vias`, `fiducials`, `xyrs_omitted`, `board_only_logos` | what was split out or left out | `[{"x_mm": 122.0, "y_mm": 134.0, "drill_mm": 0.4}, ...]` |
| `paste` | the paste findings | `{"populate0_checked": 1, "board_sources": {}, ...}` |
| `xyrs_pad1`, `xyrs_body_offsets` | placement-review data, see [XYRS](xyrs.md#placement-review-data) | |
| `models` | STEP model resolution | `{"entries": 54, "missing_entries": 0, "fitted_parts_without_model": ["P3", "RV1"], ...}` |
| `counts`, `notes`, `steps`, `checks` | what the summary prints | `{"name": ..., "level": "error", "ok": true, "detail": ""}` per check |
| `commands` | every external command, in order | `"kicad-cli pcb export gerbers --board-plot-params -o <work>/gerber_bpp/ <work>/proj/hw/pic_programmer.kicad_pcb"` |
| `upload_zip` | path, members, bytes, sha256 of the zip | |
| `outputs` | path, bytes, sha256 of every file this tool wrote | `{"path": "assembly/pic_programmer_v1.1.XYRS", "bytes": 6478, "sha256": "499f9faf..."}` |
| `other_files` | the same for every other file in DIR (`bom/`, `README.md`, ...) | `{"path": "README.md", "bytes": 123, ...}` |

## The upload zip

`NAME_macrofab_upload.zip` holds exactly what MacroFab reads, flat, under a dot-free base name `BASE` (NAME with
every `.` replaced by `_`), so the only dot in each member name is the one before the extension MacroFab identifies
the layer by:

| Member | Source |
|---|---|
| `BASE.GTL`, `BASE.G2L` ... `BASE.G<n>L` (`G<n>P` for a negative plane), `BASE.GBL` | copper, top to bottom |
| `BASE.GTS`, `BASE.GBS` | solder mask |
| `BASE.GTO`, `BASE.GBO` | silkscreen |
| `BASE.GTP`, `BASE.GBP` | paste |
| `BASE.BOR` | Edge.Cuts |
| `BASE_PTH.XLN`, `BASE_PTH_FILLED.XLN`, `BASE_NPTH.XLN` | the three drill files |
| `BASE.XYRS` | placement |
| `BASE_macrofab.xlsx` | `bom/NAME_macrofab.xlsx`, when it exists (its designators and Populate must equal the XYRS's) |

No PDF, ODB++ or job file goes in. Member dates are the commit date, so the zip of a commit is reproducible (only
the timestamps KiCad writes inside the Gerbers and drill files differ between runs). The demo's v1.1 zip:

```text
pic_programmer_v1_1.GTL                     66571  2026-10-22 09:00:00
pic_programmer_v1_1.GBL                    309036  2026-10-22 09:00:00
pic_programmer_v1_1.GTP                       510  2026-10-22 09:00:00
pic_programmer_v1_1.GBP                       510  2026-10-22 09:00:00
pic_programmer_v1_1.GTO                    115088  2026-10-22 09:00:00
pic_programmer_v1_1.GBO                      1818  2026-10-22 09:00:00
pic_programmer_v1_1.GTS                      9400  2026-10-22 09:00:00
pic_programmer_v1_1.GBS                      9985  2026-10-22 09:00:00
pic_programmer_v1_1.BOR                       809  2026-10-22 09:00:00
pic_programmer_v1_1_PTH.XLN                  5101  2026-10-22 09:00:00
pic_programmer_v1_1_PTH_FILLED.XLN            529  2026-10-22 09:00:00
pic_programmer_v1_1_NPTH.XLN                  522  2026-10-22 09:00:00
pic_programmer_v1_1.XYRS                     6478  2026-10-22 09:00:00
pic_programmer_v1_1_macrofab.xlsx            7750  2026-10-22 09:00:00
```

`kicad-fab-export --zip-only --out DIR` rebuilds the zip from the files in `DIR` (no KiCad, no commit needed: the
names come from the manifest) and refreshes the manifest's zip entry, checks and file hashes. Use it after
`kicad-macrofab-bom` wrote or rewrote `bom/`, or after you added a README. It is for the MacroFab zip only: a
package exported without `macrofab` in `--fab` has none, and the other fabs' files are rebuilt by running the
export again.

## Deliberate behaviours

Some behaviours look like shortcuts but are on purpose:

- **Outputs are written even when a check fails.** You see every problem in one run instead of one per run. Exit
  code 1 still tells scripts not to use them.
- **Non-ASCII characters become `?` in the XYRS.** A non-ASCII Value, Footprint or MPN fails the
  `XYRS: board and schematic agree ...` check, and the XYRS is written in ASCII with `?` in its place, so the rest of
  the package (and the other findings) are still produced. Fix the field; never upload that XYRS.
- **The pinned-flag cross-check warns, it does not crash, when one plot wrote a file the other did not** (for
  example Protel extensions on in the board, where one plot writes `.gtl` and the other `.gbr`). The detail names
  each such file as `(not written by both plots)`.
- **X2 or netlist attributes on in the board do not fail the export**: the explicit X1 plot is used, with a warning
  per setting and a `NOTE`.
- **No filled vias is not an error** unless `require_filled_vias` is set; `NAME_PTH_FILLED.drl` is written anyway (with
  no holes), so the upload always has the same three drill files.
- **A Gerber job file is always produced**, even when the board's settings turn the job file off (KiCad writes one all
  the same).
- **The outline corner is rounded to 0.1 um** before the XYRS frame is set, because pcbnew's bounding boxes can be
  1 nm off the outline, enough to flip the last printed digit of a coordinate.
- **Rotations are rounded to whole degrees** in the XYRS, with a warning for any part not on a whole degree.
- **The drill report and drill maps are KiCad's, from before the split**; the split and the final tool tables are
  appended to the report rather than editing KiCad's tables.
- **A scratch commit is a warning, not an error**, so you can try changes on a detached commit; the warning tells you
  not to keep those outputs.
- **Board-only footprints with no pads** (logos) and parts excluded from the board get no XYRS row and are listed in
  the header.
- **`--accept-dnp-paste REFS`** downgrades paste on those Populate 0 parts to a warning plus a `NOTE` for the order,
  for the case where the board cannot change before the order.
- **A failed export keeps its work folder**; delete it yourself after looking.

## Reproducibility

Re-running a commit reproduces the XYRS, the position file, the layer map, the BOM xlsx and csvs and the reports byte
for byte. Gerbers, drill files, the Gerber job, the drill report and the PDFs differ only in the timestamps KiCad
writes into them (and so does the upload zip's content). KiCad's STEP and ODB++ writers also renumber entities and
reorder features between runs, so compare those structurally. The xlsx is reproducible for a given openpyxl version,
with or without lxml installed (see [the xlsx](bom.md#the-xlsx) for `OPENPYXL_LXML`).
