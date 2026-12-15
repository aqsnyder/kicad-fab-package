# Fab profiles: PCBWay, Fumax, JLCPCB

`kicad-fab-export` always writes the same checked package (`fab/`, `assembly/`, `docs/`). A **fab profile** then
puts those files into the shape one manufacturer takes them in: its file names, its BOM columns, its placement
file, and a spec sheet that says in words what the Gerbers cannot. Pick the profiles with `--fab` (or the
[`fab`](configuration.md#fab) config key):

```bash
kicad-fab-export HEAD --out ../fab/v0.2 --fab pcbway            # one fab
kicad-fab-export HEAD --out ../fab/v0.2 --fab pcbway,fumax      # a quote from two
kicad-fab-export HEAD --out ../fab/v0.2 --fab auto              # the fab the board itself names
```

| Profile | Writes | Shaped after |
|---|---|---|
| `macrofab` (the default) | `NAME_macrofab_upload.zip` at the top of the package, with the XYRS and the BOM xlsx of `kicad-macrofab-bom` | MacroFab's upload rules: see the [MacroFab walkthrough](macrofab.md) |
| `pcbway` | `pcbway/`: Gerber-and-drill zip, BOM xlsx, a centroid file per side, order notes | bare-board orders placed with PCBWay, and PCBWay's sample BOM and centroid files |
| `fumax` | `fumax/`: one package zip with a spec, checksums, Gerbers, drills, ODB++, BOM workbook, pick-and-place, drawings and STEP; a flat Gerber-and-drill zip | an assembled-board package quoted and built by Fumax |
| `jlcpcb` | `jlcpcb/`: Gerber zip with Protel extensions, BOM csv, CPL csv, order notes | JLCPCB's published file formats. **No order has been placed with this profile yet**: treat its first use as a trial, and check the layer assignment and every rotation in JLCPCB's previews |

Every profile is built from the files the export has just written and checked, never from a second plot: each
zip member is compared byte for byte with its file in `fab/`, `assembly/` or `docs/`. A profile's files are for
that fab only; the files in `fab/`, `assembly/` and `docs/` stay the record of the release.

The examples on this page are real output for the tag board of the public
[smart-climb-tag](https://github.com/aqsnyder/smart-climb-tag) repository (a round 2-layer board, parts on both
sides), with KiCad 10.0.9, from a scratch commit that adds the [rules file](#the-rules-file) shown below. Local
paths are shortened.

```text
$ kicad-fab-export HEAD --project-dir hw/tag-board --out ../fab/tag-board --fab macrofab,pcbway,fumax,jlcpcb
...
  ok   upload zip             14 members
  ok   fab rules              hw/tag-board/fab-rules.toml at 6bfb1a133
  ok   PCBWay package         pcbway/: tag-board_v0.2_pcbway_gerbers.zip (11 members), tag-board_v0.2_pcbway_bom.xlsx, tag-board_v0.2_pcbway_centroid_top.csv, tag-board_v0.2_pcbway_centroid_bottom.csv, tag-board_v0.2_pcbway_order.md
  ok   Fumax package          fumax/: tag-board_v0.2_fumax_package.zip (25 members), tag-board_v0.2_fumax_gerber_and_drill.zip (16 members), tag-board_v0.2_layer_map.csv, tag-board_v0.2_pick_and_place.csv, tag-board_v0.2_BOM.xlsx, tag-board_v0.2_bom_per_reference.csv, tag-board_v0.2_fumax_spec.md
  ok   JLCPCB package         jlcpcb/: tag-board_v0.2_jlcpcb_gerbers.zip (11 members), tag-board_v0.2_jlcpcb_bom.csv, tag-board_v0.2_jlcpcb_cpl.csv, tag-board_v0.2_jlcpcb_order.md
...
RESULT: ok (4 warnings)
```

## Choosing the fab

- `--fab F1,F2` on the command line, or `fab = ["pcbway"]` in [`kicad-fab.toml`](configuration.md#fab). The
  default is `macrofab`, so a repository that sets nothing gets exactly what it got before.
- Without `macrofab` in the list, the MacroFab upload zip is not written (and `--zip-only`, which re-packs that
  zip, stops with a message). The XYRS stays in `assembly/`: several checks are made on it.
- `auto` stands for the fab the board names in its **`FAB` text variable** (*Board Setup > Text Variables*): the
  one profile whose name is in the text, whatever the case, so `PCBWay standard` gives `pcbway`.
  [kicad-project-template](https://github.com/aqsnyder/kicad-project-template)'s `hw/fab.py set` writes that
  variable together with the fab's design rules, so `fab = ["auto"]` packages each board for the fab its rules
  were checked against. A variable that names no profile, or two, fails the run:

  ```text
    FAIL fab                    fab "auto": the board's FAB text variable is 'OSH Park', which names none (or more than one) of macrofab, pcbway, fumax, jlcpcb
  ```

- A profile's folder must be empty unless `--force` is given, like `fab/`, `assembly/` and `docs/`.
- A profile needs the Gerber, drill and placement steps to have passed; otherwise its step is skipped.

## The rules file

KiCad files do not say how many boards you want, which parts you will send yourself, or which part numbers must
not be swapped. Those go into **`fab-rules.toml`** (or `fab-rules.json`) in the project folder, next to the
`.kicad_pro`. It is read **from the commit being exported**, like every design file, so the package of a tag
always carries the rules of that tag. Another name is given with `--fab-rules FILE` (or the
[`fab_rules`](configuration.md#fab_rules) key), relative to the project folder. With no rules file, every profile
still works: the spec then holds only what the board says.

The example board's file:

```toml
# fab-rules.toml: what a fab needs to know that the KiCad files do not say.
# Read by kicad-fab-export --fab pcbway / fumax / jlcpcb, from the commit being exported.

[spec]                          # order settings: rows of the PCB specification table
quantity = 10
thickness = "1.0 mm"
finish = "ENIG"
solder_mask = "Green, both sides"
silkscreen = "White"
min_track_space = "0.15 / 0.15 mm (6 / 6 mil)"
"Via process" = "Tented"

[bom]
supplied = ["AN54LV-15"]                    # part numbers we send to the assembler (consigned)
no_substitution = ["FH34SRJ-24S-0.5SH(50)", "LIS2DS12TR", "MBR0530T1G"]

[bom.alternates]                            # part number -> alternates (the only ones allowed when the
                                            # part number is also in no_substitution)
"MBR0530T1G" = "MBR0530T3G"

[bom.notes]
"GX05300" = "Snap dome: place by hand after reflow."

[bom.dnp_why]                               # designator, or designator prefix, -> why it is not placed
TP = "Test point: bare pad"
J5 = "Debug header: fitted by us when needed"

[notes]
remarks = "Please build to the Gerbers as sent. Ask before changing any aperture or drill size."
fab = ["The 13 x 1.4 mm slot is for a flat cable: no burrs on its long edges, please."]
assembly = ["No stencil is needed for the bare-board order."]
questions = ["Can you hold the 0.2 mm drills at the standard price?"]

[pcbway.notes]                              # laid over [notes] for PCBWay only
remarks = "Standard 2-layer stackup, FR-4 TG 130-140. No impedance control."
```

Part numbers in `[bom]` are the symbols' **`MPN` field** values, exactly as written there. An unknown section or
key is an error, so a typo does not pass silently (`fab rules FAIL ... unknown key(s) suplied; known: ...`), and a
part number that is on no fitted part is a warning (the rule would silently do nothing).

### `[bom]`

| Key | Type | Meaning |
|---|---|---|
| `supplied` | list of part numbers | parts you send to the assembler. Supply reads `Customer supplied (consigned)` instead of `Turnkey`; they get their own sheet and their own table in the spec |
| `supplied_part` | table: part number -> text | what you actually ship for a supplied line, when it is not the design's part number (a kit, a pre-programmed part) |
| `no_substitution` | list of part numbers | Substitution reads `None: use this exact part`, or `Only the alternates listed` when the part number has an entry in `alternates` |
| `approval_required` | list of part numbers | Substitution reads `Only with our written approval` |
| `alternates` | table: part number -> text | approved alternates, written into the BOM and listed in the spec |
| `notes` | table: part number -> text | a note on that BOM line |
| `generic` | table: part number -> `[part number, manufacturer, description]` | a house part number that stands for any part of a kind (`"HOUSE-R-10K-0402" = ["Any 10k 1% 0402", "Any", "Thick film resistor, 10k, 1%, 0402, 1/16 W"]`). The BOM line shows the generic entry and `Any equivalent`; the pick-and-place file shows `Generic: <description>` instead of a part number no distributor knows |
| `dnp_why` | table: designator or designator prefix -> text | the reason on the `Do Not Place` sheet. Without one: `Do not place (no paste on its pads in the Gerbers)`, or, when the paste check found paste there, `Do not place. Its pads still have paste openings in the Gerbers: keep paste off them` |

Every other line reads `Equivalent allowed (same value, package, rating, tolerance, dielectric)`.

### `[spec]`

The PCB specification table starts from what the commit says: layer count and names, outline size, the
thickness, material, dielectrics, copper weights, finish, mask and silkscreen colours, impedance and edge
settings of the board's stackup (*Board Setup > Physical Stackup*), the narrowest routed track, the smallest
plated drill and the hole counts of the drill files. A `[spec]` entry with one of these keys **replaces** that
row; any other key **adds** a row under its own name (`"Via process" = "Tented"`).

| Key | Row | From the board when not given |
|---|---|---|
| `quantity` | Quantity | no row |
| `layers` | Layers | the copper layer count and the layers' names |
| `size` | Board size | the Edge.Cuts centre-line box |
| `thickness` | Thickness | the sum of the stackup's layers |
| `material` | Material | the dielectric materials of the stackup |
| `stackup` | Dielectrics (design) | every dielectric: thickness, type, material, Er |
| `copper` | Copper | outer and inner weight (`1 oz` within 8 % of 0.035 mm, else the thickness) |
| `finish` | Surface finish | the stackup's copper finish, unless it is `None` |
| `solder_mask`, `silkscreen` | Solder mask, Silkscreen | the stackup's colours |
| `min_track` | Narrowest routed track | measured over every track and arc |
| `min_track_space` | Minimum track / gap | no row: the gap is not measured, so state the fab capability you designed to |
| `min_hole` | Minimum plated drill | the smallest tool of the plated drill files |
| `holes` | Holes | plated, filled-and-capped and non-plated hit counts |
| `impedance` | Impedance control | the stackup's impedance-controlled flag |
| `edge` | Edge features | the stackup's castellated-pad, edge-plating and edge-connector settings |

A finish, mask colour or silkscreen colour that neither the stackup nor `[spec]` gives is a warning: a fab cannot
quote without them.

### `[notes]`

| Key | Type | Where it goes |
|---|---|---|
| `request` | text | a `Request` section at the top of the spec: what you are asking for (a quote for 50 assembled boards, ...) |
| `fab` | list of text | bullets under the PCB specification |
| `assembly` | list of text | bullets under the assembly facts |
| `questions` | list of text | a numbered `Questions` section |
| `remarks` | text | a `Remarks for the order form` section, in a block to paste into the order's remarks box |

### Per-fab tables

`[pcbway]`, `[fumax]`, `[jlcpcb]` (and `[macrofab]`, for a later use) may each hold a `spec` and a `notes` table
(`[pcbway.spec]`, `[fumax.notes]`). Their entries are laid over the general ones for that fab only: one board,
one rules file, a different quantity or remark per fab. `[bom]` is the same for every fab.

## The spec sheet

Each profile writes one Markdown sheet (`NAME_pcbway_order.md`, `NAME_fumax_spec.md` and the package's
`README.md`, `NAME_jlcpcb_order.md`) from the commit and the rules. The start of the example's PCBWay sheet:

```markdown
# Tag board rev 0.2: PCBWay order

Built by kicad-fab-export from commit `6bfb1a133` (2026-12-15), KiCad 10.0.9. Every file comes from that one commit; the Gerbers, drills and placement data describe the same board.

## 2. PCB specification

| Parameter | Value |
|---|---|
| Quantity | 10 |
| Layers | 2 |
| Board size | 66 x 66 mm (outline centre line) |
| Thickness | 1.0 mm |
| Material | FR4 |
| Dielectrics (design) | F.Cu to B.Cu: 0.91 mm core FR4, Er 4.5 |
| Copper | 1 oz outer |
| Surface finish | ENIG |
| Solder mask | Green, both sides |
| Silkscreen | White |
| Narrowest routed track | 0.2 mm |
| Minimum track / gap | 0.15 / 0.15 mm (6 / 6 mil) |
| Minimum plated drill | 0.2 mm |
| Holes | 222 plated, 0 plated filled-and-capped (IPC-4761 Type VII), 3 non-plated |
| Impedance control | None |
| Via process | Tented |
```

Its sections: **Request** (when given), **1. Files**, **2. PCB specification** (the table, a paragraph on the
filled-and-capped vias when the board has them, the outline note, your `fab` notes), **3. Assembly** (fitted
counts per side, through-hole parts, the Do Not Place list, fiducials, your `assembly` notes), **4. BOM and
parts** (consigned parts, the substitution rules in use, approved alternates), **5. Placement file** (columns,
origin, position, rotation, and the parts whose pad centre is away from their footprint origin), **Questions**
and **Remarks for the order form**. A board with no fitted parts gets a bare-board sheet without sections 3 to 5.

The sheet is text to read and to send. A fab's web form still has to be filled in by hand: the table gives you
every value to type.

## PCBWay

| File in `pcbway/` | What it is |
|---|---|
| `NAME_pcbway_gerbers.zip` | **the upload**: the Gerbers and the drill files, flat, under their names in `fab/` |
| `NAME_pcbway_bom.xlsx` | BOM for assembly, in the columns of PCBWay's sample BOM |
| `NAME_pcbway_centroid_top.csv`, `NAME_pcbway_centroid_bottom.csv` | centroid (pick-and-place) file per side; a side without fitted parts has none |
| `NAME_pcbway_order.md` | the spec sheet, with the remarks to paste |

The Gerber zip of the example:

```text
tag-board_v0.2_F_Cu.gbr            tag-board_v0.2_F_Mask.gbr
tag-board_v0.2_B_Cu.gbr            tag-board_v0.2_B_Mask.gbr
tag-board_v0.2_F_Paste.gbr         tag-board_v0.2_Edge_Cuts.gbr
tag-board_v0.2_B_Paste.gbr         tag-board_v0.2_PTH.drl
tag-board_v0.2_F_Silkscreen.gbr    tag-board_v0.2_NPTH.drl
tag-board_v0.2_B_Silkscreen.gbr
```

- **No job file, drill map, report or ODB++** goes in: PCBWay's reader takes the Gerbers and drills, and an extra
  file can be read as a layer.
- **`NAME_PTH_FILLED.drl` is left out when it has no holes** (a note says so). With filled-and-capped vias it is
  in the zip, and the sheet tells PCBWay which file is filled and that this is their *Via in pad* /
  resin-plugged option.
- **BOM columns:** `Item #`, `Designator`, `Qty`, `Manufacturer`, `Mfg Part #`, `Description / Value`,
  `Package/Footprint`, `Type` (`SMD`, `THT`), `Your Instructions / Notes` (consigned, the substitution rule when it
  is not the default, alternates, your note). One line per part number, value and footprint.
- **Centroid columns:** `Designator`, `Value`, `Package`, `Mid X (mm)`, `Mid Y (mm)`, `Rotation (deg)`, `Layer`,
  `Type`, `MPN`. Millimetres from the **bottom-left corner of the outline**, X right, Y up, seen from the top for
  both sides; the **footprint origin** and **KiCad's rotation**, exactly as in KiCad's position file.

  ```text
  Designator,Value,Package,Mid X (mm),Mid Y (mm),Rotation (deg),Layer,Type,MPN
  C4,4.7u,C_0402_1005Metric,49.200,45.600,90,Top,SMT,GRM155R60J475ME47
  C5,100n,C_0402_1005Metric,50.400,45.600,90,Top,SMT,GRM155R71C104KA88
  ```

- For a bare-board order, upload the zip and type the order form from section 2 of the sheet; paste the remarks.
  For assembly, add the BOM and both centroid files and attach the assembly drawing from `assembly/`.

The example board's Gerber zip was compared with the zip a PCBWay order of that board was placed with: the same
eleven members, each identical apart from the date and version comments KiCad writes.

## Fumax

Fumax takes an emailed package and a quote request, not a web upload, so this profile writes one zip that a
person can read top-down, and the flat Gerber-and-drill zip their CAM desk asks for.

| File in `fumax/` | What it is |
|---|---|
| `NAME_fumax_package.zip` | **the package**: one top folder `NAME/`, laid out as below |
| `NAME_fumax_gerber_and_drill.zip` | the Gerbers, job file, drill files, drill maps, drill report and layer map, flat |
| `NAME_fumax_spec.md` | the spec sheet (the package's `README.md`) |
| `NAME_BOM.xlsx`, `NAME_bom_per_reference.csv`, `NAME_pick_and_place.csv`, `NAME_layer_map.csv` | the files this profile makes for the package, also loose for review and diffing |

The package of the example:

```text
tag-board_v0.2/README.md
tag-board_v0.2/SHA256SUMS.txt
tag-board_v0.2/3d/tag-board_v0.2.step
tag-board_v0.2/assembly/tag-board_v0.2_assembly.pdf
tag-board_v0.2/assembly/tag-board_v0.2_kicad_pos.csv
tag-board_v0.2/assembly/tag-board_v0.2_pick_and_place.csv
tag-board_v0.2/bom/tag-board_v0.2_BOM.xlsx
tag-board_v0.2/bom/tag-board_v0.2_bom_per_reference.csv
tag-board_v0.2/fab/tag-board_v0.2_layer_map.csv
tag-board_v0.2/fab/tag-board_v0.2_odb.zip
tag-board_v0.2/fab/drill/tag-board_v0.2_NPTH.drl
tag-board_v0.2/fab/drill/tag-board_v0.2_NPTH_drl_map.pdf
tag-board_v0.2/fab/drill/tag-board_v0.2_PTH.drl
tag-board_v0.2/fab/drill/tag-board_v0.2_PTH_drl_map.pdf
tag-board_v0.2/fab/drill/tag-board_v0.2_drill_report.txt
tag-board_v0.2/fab/gerber/tag-board_v0.2_B_Cu.gbr
...
tag-board_v0.2/fab/gerber/tag-board_v0.2_job.gbrjob
```

- **`README.md`** is the spec sheet; **`SHA256SUMS.txt`** lists every other member, so the receiver can check the
  package arrived whole (`sha256sum -c SHA256SUMS.txt` inside the folder).
- **The layer map** names each Gerber's layer, function and polarity and each drill file's kind
  (`order,kicad_layer,board_layer_name,function,polarity,file`).
- **The interactive BOM** (`assembly/NAME_ibom.html`) is in the package when the export made one (`--ibom-pkg`).
- **BOM workbook**, three sheets:
  - `BOM`: `Item`, `Qty per board`, `Designators`, `Value`, `Footprint`, `Manufacturer`, `Manufacturer part
    number`, `Description`, `Supply` (`Turnkey` or `Customer supplied (consigned)`), `Substitution`, `Approved
    alternates`, `Notes`;
  - `Do Not Place`: `Designator`, `Value`, `Package`, `MPN (if any)`, `Why`;
  - `Customer supplied`: `Designators`, `Part`, `Manufacturer`, `Qty per board`, `Notes`.
- **Pick-and-place:** the centroid columns above, one file for both sides, CRLF line ends. Millimetres from the
  bottom-left outline corner, seen from the top; KiCad's rotation. The position is the **centre of the part's
  pads** wherever that is more than 0.02 mm from the footprint origin (connectors and modules drawn from pin 1 or
  a corner), the footprint origin everywhere else; the spec lists those parts with their offsets.

  ```text
  Designator,Value,Package,Mid X (mm),Mid Y (mm),Rotation (deg),Layer,Type,MPN
  C4,4.7u,C_0402_1005Metric,49.200,45.600,90,Top,SMT,GRM155R60J475ME47
  ```

- **`[notes] request`** is where the quote request goes: quantities, lead time, test and packing needs.

This profile was checked against a package Fumax quoted and built: the same Gerber-and-drill members in the same
order, a pick-and-place file with the same position, rotation, side and type for every part, and a BOM workbook
with the same lines, Do Not Place and Customer supplied sheets. That package also carried a PDF of the spec and
an extra plotted layer marking a special finish area; see [Limits](#limits).

## JLCPCB

| File in `jlcpcb/` | What it is |
|---|---|
| `NAME_jlcpcb_gerbers.zip` | the Gerbers under Protel extensions, and the drill files, flat |
| `NAME_jlcpcb_bom.csv` | `Comment` (the value), `Designator`, `Footprint`, `LCSC Part #`: one line per part number, as in the other BOMs, so two parts of one value and footprint stay two lines |
| `NAME_jlcpcb_cpl.csv` | `Designator`, `Val`, `Package`, `Mid X`, `Mid Y`, `Rotation`, `Layer`: KiCad's position file under JLCPCB's column names |
| `NAME_jlcpcb_order.md` | the spec sheet |

```text
tag-board_v0_2.GTL    tag-board_v0_2.GTO    tag-board_v0_2.GKO
tag-board_v0_2.GBL    tag-board_v0_2.GBO    tag-board_v0_2-PTH.drl
tag-board_v0_2.GTP    tag-board_v0_2.GTS    tag-board_v0_2-NPTH.drl
tag-board_v0_2.GBP    tag-board_v0_2.GBS
```

- **Names:** a dot-free base (NAME with `.` made `_`), then `GTL`, `G2`, `G3` ... `GBL` for copper top to bottom,
  `GTS` / `GBS` mask, `GTO` / `GBO` silkscreen, `GTP` / `GBP` paste, `GKO` outline, and `BASE-PTH.drl`,
  `BASE-PTH_FILLED.drl` (only with filled vias), `BASE-NPTH.drl`.
- **LCSC numbers** come from a symbol field named `LCSC` (also read: `LCSC Part #`, `LCSC Part`, `LCSC PN`,
  `JLCPCB Part #`, `JLC`). A fitted part without one is a warning and is listed in the sheet: JLCPCB will ask you
  to pick the part by hand, or it is a part you must consign.
- **The CPL is in the Gerber frame** (KiCad's absolute origin, Y negative), at the footprint origin, with KiCad's
  rotation, so JLCPCB can lay it over the Gerbers. JLCPCB's library has its own zero orientation for many
  packages: **check every part, and every bottom-side part twice, in JLCPCB's placement preview**, and correct
  rotations there. This tool does not apply a rotation table.
- The rules file's `supplied`, `no_substitution` and notes reach JLCPCB only through the sheet: its BOM format has
  no column for them.

## Checks

Each profile adds its own lines to the summary and the manifest, named after the profile:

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

The steps `fab rules` (the rules file found and read, or `none`) and `<Fab> package` are in the summary too. A
rules file that cannot be read fails `fab rules`, and every profile is then skipped rather than built without its
rules.

The manifest gains `fab` (the profiles of the run, `auto` resolved), `fab_rules` (the rules file's path in the
repository, or `null`) and `fabs`: per profile its folder, the files written, each zip with its members, size and
sha256, the notes, and the BOM line and fitted-part counts. Every file a profile writes is in `outputs` with its
sha256, like the rest of the package.

## Limits

- **JLCPCB is unproven**: built from JLCPCB's documentation, not from an order. No rotation corrections.
- **No PDF of the spec.** The sheet is Markdown; print it to PDF yourself when a fab wants one.
- **Only the fab layers are plotted** (copper, mask, paste, silkscreen, Edge.Cuts). A drawing on another layer that
  a fab needs, such as the area of a selective finish or a peelable mask, has to be plotted in KiCad and added to
  the package by hand, with a line in `[notes] fab`.
- **The track gap is not measured**; `min_track_space` is yours to state. The export does not run DRC against a
  fab's limits: do that in KiCad with the fab's design rules.
- **No panel.** The files describe one board; say in `[notes]` how you want it panelised.
- **The interactive BOM keeps the design's part numbers**, including house part numbers the BOM shows as generic.
- **`--zip-only` re-packs the MacroFab zip only.** After a change to the rules file, commit it and run the export
  again: a profile's files are never patched in place.
- A fab that is not listed gets the package itself: `fab/`, `assembly/` and `docs/` hold everything in plain,
  named files, and `fab/NAME_layer_map.csv` says which file is which.
