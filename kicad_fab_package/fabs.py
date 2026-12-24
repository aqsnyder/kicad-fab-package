"""Fab profiles: what each fab house gets besides the common package (fab/, assembly/, docs/). Library module,
used by kicad-fab-export (--fab / the `fab` config key).

Every profile is built from the files and facts kicad-fab-export has already written and checked, so a fab's files
are the package's files under that fab's names, never a second plot. The formats follow real orders:

  macrofab   NAME_macrofab_upload.zip (export_fab.build_zip; the XYRS and kicad-macrofab-bom's xlsx). Not in this
             module.
  pcbway     DIR/pcbway/: NAME_pcbway_gerbers.zip (flat: the Gerbers as named in fab/, the plated and non-plated
             drill files, and the filled-via drill file only when it has holes), NAME_pcbway_bom.xlsx (the columns of
             PCBWay's sample BOM), NAME_pcbway_centroid_top.csv / _bottom.csv (mm from the board's lower-left
             outline corner seen from the top, footprint origin, raw KiCad rotation), NAME_pcbway_order.md (the
             order-form settings the board file gives, the remarks to paste and the questions to send).
  fumax      DIR/fumax/: NAME_fumax_package.zip (one folder NAME/: fab/gerber, fab/drill, the ODB++, assembly/, bom/,
             3d/, README.md = the spec, SHA256SUMS.txt), NAME_fumax_gerber_and_drill.zip (the Gerbers and drills in
             one flat folder, which Fumax asked for), and the generated members loose: NAME_BOM.xlsx (sheets BOM,
             Do Not Place, Customer supplied), NAME_pick_and_place.csv (mm from the lower-left outline corner,
             pad-pattern centre, raw KiCad rotation), NAME_bom_per_reference.csv, NAME_layer_map.csv,
             NAME_fumax_spec.md.
  jlcpcb     DIR/jlcpcb/: NAME_jlcpcb_gerbers.zip (flat, Protel extensions), NAME_jlcpcb_bom.csv (Comment,
             Designator, Footprint, LCSC Part #), NAME_jlcpcb_cpl.csv (Designator, Val, Package, Mid X, Mid Y,
             Rotation, Layer; the Gerber frame), NAME_jlcpcb_order.md. Not proven by an order yet.

What a board file cannot say (consigned parts, alternates, substitution rules, part notes, order quantities, remarks,
questions) comes from an optional rules file in the project folder, read from the commit: fab-rules.toml or
fab-rules.json (the `fab_rules` config key names another). See docs/fabs.md.
"""
import collections
import csv
import hashlib
import io
import json
import os
import re
import zipfile

try:
    from . import config, make_macrofab_xlsx, sexp
except ImportError:  # imported as a plain module from its folder
    import config  # noqa: F401
    import make_macrofab_xlsx  # noqa: F401
    import sexp  # noqa: F401

MIL = 0.0254
PROFILES = collections.OrderedDict([
    ('macrofab', 'MacroFab'),
    ('pcbway', 'PCBWay'),
    ('fumax', 'Fumax'),
    ('jlcpcb', 'JLCPCB'),
])
RULES_NAMES = ('fab-rules.toml', 'fab-rules.json')
LCSC_FIELDS = ('lcsc', 'lcsc part #', 'lcsc part', 'lcsc pn', 'lcsc#', 'jlcpcb part #', 'jlc')
DESCRIPTION_FIELDS = ('Type', 'Voltage', 'Tolerance', 'TempCo')
BOM_LISTS = ('supplied', 'no_substitution', 'approval_required')
BOM_MAPS = ('alternates', 'notes', 'generic', 'supplied_part', 'dnp_why')
NOTE_LISTS = ('fab', 'assembly', 'questions')
NOTE_TEXTS = ('request', 'remarks')
SUB_EXACT = 'None: use this exact part'
SUB_LISTED = 'Only the alternates listed'
SUB_APPROVAL = 'Only with our written approval'
SUB_ANY = 'Any equivalent'
SUB_EQUIVALENT = 'Equivalent allowed (same value, package, rating, tolerance, dielectric)'
SUPPLY_CONSIGNED = 'Customer supplied (consigned)'
SUPPLY_TURNKEY = 'Turnkey'
PCBWAY_BOM_COLUMNS = ['Item #', 'Designator', 'Qty', 'Manufacturer', 'Mfg Part #', 'Description / Value',
                      'Package/Footprint', 'Type', 'Your Instructions / Notes']
CM_BOM_COLUMNS = ['Item', 'Qty per board', 'Designators', 'Value', 'Footprint', 'Manufacturer',
                  'Manufacturer part number', 'Description', 'Supply', 'Substitution', 'Approved alternates', 'Notes']
CENTROID_COLUMNS = ['Designator', 'Value', 'Package', 'Mid X (mm)', 'Mid Y (mm)', 'Rotation (deg)', 'Layer', 'Type',
                    'MPN']
JLC_BOM_COLUMNS = ['Comment', 'Designator', 'Footprint', 'LCSC Part #']
JLC_CPL_COLUMNS = ['Designator', 'Val', 'Package', 'Mid X', 'Mid Y', 'Rotation', 'Layer']
JLC_EXT = {'F.Mask': 'GTS', 'B.Mask': 'GBS', 'F.Silkscreen': 'GTO', 'B.Silkscreen': 'GBO', 'F.Paste': 'GTP',
           'B.Paste': 'GBP', 'Edge.Cuts': 'GKO'}
DRILL_KINDS = (('PTH', 'pth', 'Plated holes, not filled'),
               ('PTH_FILLED', 'filled', 'Plated + Filled/Plugged, Non-Conductive (IPC-4761 VII)'),
               ('NPTH', 'npth', 'Non-plated holes'))
PAD_CENTRE_EPS_MM = 0.02     # a pad-pattern centre this far from the footprint origin is reported


class RulesError(Exception):
    """The fab setting or the rules file is not usable."""


def natural_key(ref):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', ref)]


def fab_of_board(text):
    """The profile a board's FAB text variable names ('PCBWay standard' -> 'pcbway'), or None."""
    low = (text or '').lower()
    hits = [name for name in PROFILES if name in low]
    return hits[0] if len(hits) == 1 else None


def parse_fabs(value, board_fab=None):
    """The `fab` setting (a list, or 'pcbway,fumax') as a list of profile names, in the order given, without
    repeats. An empty setting is ['macrofab']. 'auto' stands for the fab the board's FAB text variable names
    (board_fab: that variable's text; None keeps 'auto' in the list, for a first check of the names)."""
    items = value if isinstance(value, (list, tuple)) else str(value or '').split(',')
    out = []
    for item in items:
        name = str(item).strip().lower()
        if not name:
            continue
        if name == 'auto' and board_fab is not None:
            name = fab_of_board(board_fab)
            if not name:
                raise RulesError('fab "auto": the board\'s FAB text variable is %r, which names none (or more than '
                                 'one) of %s' % (board_fab, ', '.join(PROFILES)))
        elif name not in PROFILES and name != 'auto':
            raise RulesError('unknown fab %r; known: %s, auto' % (item, ', '.join(PROFILES)))
        if name not in out:
            out.append(name)
    return out or ['macrofab']


# ------------------------------------------------------------------------------------------------ rules file
def empty_rules():
    return {'bom': dict([(k, []) for k in BOM_LISTS] + [(k, {}) for k in BOM_MAPS]), 'spec': {},
            'notes': dict([(k, []) for k in NOTE_LISTS] + [(k, '') for k in NOTE_TEXTS])}


def _check_section(where, data, lists, maps, texts=()):
    if not isinstance(data, dict):
        raise RulesError('%s must be a table' % where)
    unknown = sorted(set(data) - set(lists) - set(maps) - set(texts))
    if unknown:
        raise RulesError('%s: unknown key(s) %s; known: %s' % (where, ', '.join(unknown),
                                                              ', '.join(tuple(lists) + tuple(maps) + tuple(texts))))
    for k in lists:
        v = data.get(k, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise RulesError('%s.%s must be a list of strings' % (where, k))
    for k in maps:
        v = data.get(k, {})
        if not isinstance(v, dict):
            raise RulesError('%s.%s must be a table' % (where, k))
    for k in texts:
        if not isinstance(data.get(k, ''), str):
            raise RulesError('%s.%s must be a string' % (where, k))


def _check_spec(where, data):
    if not isinstance(data, dict) or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool)
                                              for v in data.values()):
        raise RulesError('%s must be a table of strings or numbers' % where)


def check_rules(data, where='fab rules'):
    """Validate the parsed rules file; returns it with every section present."""
    if not isinstance(data, dict):
        raise RulesError('%s: the top level must be a table / object' % where)
    unknown = sorted(set(data) - {'bom', 'spec', 'notes'} - set(PROFILES))
    if unknown:
        raise RulesError('%s: unknown section(s) %s; known: bom, spec, notes, %s' % (where, ', '.join(unknown),
                                                                                    ', '.join(PROFILES)))
    out = empty_rules()
    bom = data.get('bom', {})
    _check_section(where + ': [bom]', bom, BOM_LISTS, BOM_MAPS)
    for k, v in bom.get('generic', {}).items():
        if not (isinstance(v, list) and len(v) == 3 and all(isinstance(x, str) for x in v)):
            raise RulesError('%s: [bom.generic] %s must be [part number, manufacturer, description]' % (where, k))
    for k in ('alternates', 'notes', 'supplied_part', 'dnp_why'):
        if not all(isinstance(x, str) for x in bom.get(k, {}).values()):
            raise RulesError('%s: [bom.%s] values must be strings' % (where, k))
    out['bom'].update(bom)
    _check_spec(where + ': [spec]', data.get('spec', {}))
    out['spec'] = dict(data.get('spec', {}))
    _check_section(where + ': [notes]', data.get('notes', {}), NOTE_LISTS, (), NOTE_TEXTS)
    out['notes'].update(data.get('notes', {}))
    for fab in PROFILES:
        sec = data.get(fab, {})
        if not isinstance(sec, dict) or set(sec) - {'spec', 'notes'}:
            raise RulesError('%s: [%s] may hold only the tables spec and notes' % (where, fab))
        _check_spec('%s: [%s.spec]' % (where, fab), sec.get('spec', {}))
        _check_section('%s: [%s.notes]' % (where, fab), sec.get('notes', {}), NOTE_LISTS, (), NOTE_TEXTS)
        out[fab] = {'spec': dict(sec.get('spec', {})), 'notes': dict(sec.get('notes', {}))}
    return out


def load_rules(path):
    """The validated rules of a fab-rules.toml / .json file; path None gives the empty rules."""
    if path is None:
        return check_rules({})
    try:
        if path.lower().endswith('.toml'):
            data = config._read_toml(path)
        else:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
    except config.ConfigError as e:
        raise RulesError(str(e))
    except (OSError, ValueError) as e:
        raise RulesError('%s: %s' % (config.show_path(path), e))
    return check_rules(data, os.path.basename(path))


def find_rules(repo, sha, project_dir, work, name=None):
    """The rules file of the project at commit sha, copied into the folder work: name (relative to the project
    folder), else fab-rules.toml / .json there. Returns (path of the copy or None, its path in the repository)."""
    import subprocess
    base = project_dir.strip('/')
    for n in ([name.replace('\\', '/')] if name else RULES_NAMES):
        rel = os.path.normpath(os.path.join(base, n)).replace(os.sep, '/')
        r = subprocess.run(['git', '-C', repo, 'show', '%s:%s' % (sha, rel)], capture_output=True)
        if r.returncode == 0:
            path = os.path.join(work, os.path.basename(rel))
            with open(path, 'wb') as f:
                f.write(r.stdout)
            return path, rel
    if name:
        raise RulesError('fab rules file %s is not in the project folder at commit %s' % (name, sha[:9]))
    return None, None


def rules_for(rules, fab):
    """The rules one fab sees: the general spec and notes with that fab's own entries laid over them."""
    own = rules.get(fab, {})
    spec = dict(rules['spec'])
    spec.update(own.get('spec', {}))
    notes = dict(rules['notes'])
    notes.update({k: v for k, v in own.get('notes', {}).items() if v})
    return {'bom': rules['bom'], 'spec': spec, 'notes': notes}


# ------------------------------------------------------------------------------------------------ board facts
def _unq(tok):
    return tok[1:-1].replace('\\"', '"') if isinstance(tok, str) and tok[:1] == '"' else tok


def _atom(node, key, default=None):
    child = sexp.get(node, key) if node else None
    return _unq(child[1]) if child and len(child) > 1 and isinstance(child[1], str) else default


KICAD_10_FORMAT = 20260206


def board_stackup(board_text):
    """The (stackup ...) of a .kicad_pcb as a dict: layers [{name, type, thickness_mm, material, epsilon_r, color}],
    copper_finish, impedance_controlled, edge_connector, castellated_pads, edge_plating. None when the board has no
    stackup. KiCad 11 no longer keeps castellated_pads there: the pads made as castellated pads tell."""
    setup = next((sexp.parse_span(board_text, start)[0] for head, start, _ in sexp.top_spans(board_text)
                  if head == 'setup'), None)
    st = sexp.get(setup, 'stackup') if setup else None
    if not st:
        return None
    castellated = _atom(st, 'castellated_pads') == 'yes' or (
        (sexp.board_version(board_text) or 0) > KICAD_10_FORMAT and '(property pad_prop_castellated)' in board_text)
    layers = []
    for lay in sexp.getall(st, 'layer'):
        thick = [float(t[1]) for t in sexp.getall(lay, 'thickness')]
        eps = _atom(lay, 'epsilon_r')
        layers.append({'name': _unq(lay[1]), 'type': _atom(lay, 'type', ''),
                       'thickness_mm': round(sum(thick), 6) if thick else None, 'material': _atom(lay, 'material'),
                       'epsilon_r': float(eps) if eps else None, 'color': _atom(lay, 'color')})
    return {'layers': layers, 'copper_finish': _atom(st, 'copper_finish'),
            'impedance_controlled': _atom(st, 'dielectric_constraints') == 'yes',
            'edge_connector': _atom(st, 'edge_connector'),
            'castellated_pads': castellated,
            'edge_plating': _atom(st, 'edge_plating') == 'yes'}


_TRACK_WIDTH = re.compile(r'\((?:segment|arc)\s+\(start[^)]*\)\s+(?:\(mid[^)]*\)\s+)?\(end[^)]*\)\s+'
                          r'\(width ([\d.]+)\)')


def min_track_width(board_text):
    """The narrowest routed track or arc of the board, mm (None for an unrouted board)."""
    widths = [float(w) for w in _TRACK_WIDTH.findall(board_text)]
    return min(widths) if widths else None


def copper_weight(thickness_mm):
    """'1 oz' for 0.035 mm, '0.5 oz' for 0.0175 mm, '2 oz' for 0.07 mm (within 8 %); another thickness, such as an
    outer layer entered with its plating, as '0.043 mm (1.2 oz)'."""
    if not thickness_mm:
        return None
    oz = thickness_mm / 0.035
    half = round(oz * 2) / 2.0
    if half >= 0.5 and abs(oz - half) <= 0.08 * half:
        return '%g oz' % half
    return '%s mm (%.1f oz)' % (_mm(thickness_mm), oz)


def _mm(v):
    return ('%.4f' % v).rstrip('0').rstrip('.')


def stackup_facts(stackup):
    """What the spec table says from a board_stackup(): finish, mask and silkscreen colours, copper weights, the
    dielectric list."""
    if not stackup:
        return {}
    lay = stackup['layers']
    cu = [l for l in lay if l['type'] == 'copper']
    out = {}
    if stackup['copper_finish'] and stackup['copper_finish'].lower() not in ('none', 'user defined', ''):
        out['finish'] = stackup['copper_finish']
    for key, kind in (('solder_mask', 'Solder Mask'), ('silkscreen', 'Silk Screen')):
        cols = [l['color'] for l in lay if l['type'].endswith(kind) and l['color']]
        if cols:
            out[key] = cols[0] if len(set(cols)) == 1 else '%s top, %s bottom' % (cols[0], cols[-1])
    if cu:
        outer = copper_weight(cu[0]['thickness_mm'])
        inner = sorted({copper_weight(l['thickness_mm']) or '?' for l in cu[1:-1]})
        if outer:
            out['copper'] = '%s outer' % outer + (', %s inner' % ' / '.join(inner) if inner else '')
    diel = []
    names = [l['name'] for l in lay]
    for i, l in enumerate(lay):
        if l['type'] in ('core', 'prepreg') and l['thickness_mm'] is not None:
            above = next((n for n in reversed(names[:i]) if n.endswith('.Cu')), '?')
            below = next((n for n in names[i + 1:] if n.endswith('.Cu')), '?')
            diel.append('%s to %s: %s mm %s%s%s' % (above, below, _mm(l['thickness_mm']), l['type'],
                                                  ' ' + l['material'] if l['material'] else '',
                                                  ', Er %g' % l['epsilon_r'] if l['epsilon_r'] else ''))
    if diel:
        out['dielectrics'] = diel
    mats = sorted({l['material'] for l in lay if l['type'] in ('core', 'prepreg') and l['material']})
    if mats:
        out['material'] = ' / '.join(mats)
    out['impedance'] = ('Yes: the board marks its dielectrics impedance controlled' if stackup['impedance_controlled']
                        else 'None')
    extras = [label for flag, label in ((stackup['castellated_pads'], 'castellated pads'),
                                        (stackup['edge_plating'], 'plated board edge')) if flag]
    if stackup['edge_connector'] and stackup['edge_connector'] != 'no':
        extras.append('edge connector (%s)' % stackup['edge_connector'])
    if extras:
        out['edge'] = ', '.join(extras)
    return out


# ------------------------------------------------------------------------------------------------ parts and BOM
def field(fields, names):
    """The first non-empty value of fields whose name, lower-cased, is in names."""
    low = {k.lower(): v for k, v in fields.items()}
    for n in names:
        if low.get(n, '').strip():
            return low[n].strip()
    return ''


def describe(fields, description=''):
    """A part's description: its Type, Voltage, Tolerance and TempCo fields, else the symbol's description."""
    text = ', '.join(fields[k].strip() for k in DESCRIPTION_FIELDS if fields.get(k, '').strip())
    return text or (description or fields.get('Description', '')).strip()


def collect_parts(rows, comps, footprints, origin):
    """One dict per placement row (kicad-fab-export's checked XYRS rows), with what the fab files need.

    rows: xyrs rows (ref, x, y in mil from the lower-left outline corner at the pad-pattern centre, side 1/2, type
    1/2, pop, value, footprint, mpn, kicad_rot). comps: schematic symbols by ref ({fields, description}).
    footprints: board footprints by ref ({pos_mm}). origin: (left, bottom) of the outline in KiCad mm (Y down)."""
    x0, y1 = origin
    out = []
    for r in rows:
        c, fp = comps.get(r['ref'], {}), footprints[r['ref']]
        fields = c.get('fields', {})
        px, py = fp['pos_mm']
        out.append({
            'ref': r['ref'], 'value': r['value'], 'footprint': r['footprint'], 'mpn': r['mpn'], 'pop': bool(r['pop']),
            'manufacturer': field(fields, ('manufacturer',)), 'lcsc': field(fields, LCSC_FIELDS),
            'description': describe(fields, c.get('description', '')),
            'side': 'Top' if r['side'] == 1 else 'Bottom', 'mount': 'THT' if r['type'] == 2 else 'SMT',
            'rot': r['kicad_rot'] % 360,
            'centre_mm': (r['x'] * MIL, r['y'] * MIL),          # pad-pattern centre, board frame (Y up)
            'origin_mm': (px - x0, y1 - py),                    # footprint origin, board frame (Y up)
            'gerber_mm': (px, -py),                             # footprint origin, Gerber frame (KiCad's pos file)
        })
    return out


def pad_centre_offsets(parts):
    """[(ref, dx, dy)] mm of the fitted parts whose pad-pattern centre is away from the footprint origin."""
    out = []
    for p in parts:
        dx, dy = p['centre_mm'][0] - p['origin_mm'][0], p['centre_mm'][1] - p['origin_mm'][1]
        if p['pop'] and (abs(dx) > PAD_CENTRE_EPS_MM or abs(dy) > PAD_CENTRE_EPS_MM):
            out.append((p['ref'], round(dx, 3) + 0.0, round(dy, 3) + 0.0))
    return out


def substitution(mpn, bom, generic=False):
    if mpn in bom['no_substitution']:
        return SUB_LISTED if mpn in bom['alternates'] else SUB_EXACT
    if mpn in bom['approval_required']:
        return SUB_APPROVAL
    return SUB_ANY if generic else SUB_EQUIVALENT


def bom_lines(parts, bom):
    """The fitted parts grouped into BOM lines by (MPN, value, footprint), in designator order. A [bom.generic] part
    number is replaced by its generic part number, manufacturer and description."""
    groups = collections.OrderedDict()
    for p in sorted((p for p in parts if p['pop']), key=lambda p: natural_key(p['ref'])):
        groups.setdefault((p['mpn'], p['value'], p['footprint']), []).append(p)
    lines = []
    for (mpn, value, fpname), ps in groups.items():
        gen = bom['generic'].get(mpn)
        mfrs = sorted({p['manufacturer'] for p in ps if p['manufacturer']})
        descs = [p['description'] for p in ps if p['description']]
        lines.append({
            'refs': [p['ref'] for p in ps], 'value': value, 'footprint': fpname, 'design_mpn': mpn,
            'mpn': gen[0] if gen else mpn, 'manufacturer': gen[1] if gen else ' / '.join(mfrs),
            'description': gen[2] if gen else (descs[0] if descs else ''),
            'mount': '/'.join(sorted({p['mount'] for p in ps})),
            'lcsc': ' / '.join(sorted({p['lcsc'] for p in ps if p['lcsc']})),
            'supply': SUPPLY_CONSIGNED if mpn in bom['supplied'] else SUPPLY_TURNKEY,
            'substitution': substitution(mpn, bom, bool(gen)),
            'alternates': bom['alternates'].get(mpn, ''), 'notes': bom['notes'].get(mpn, ''),
            'supplied_part': bom['supplied_part'].get(mpn, mpn),
        })
    return lines


def rules_mpn_problems(parts, bom):
    """Part numbers the rules name that no fitted part has (a typo, or a part that left the design)."""
    have = {p['mpn'] for p in parts if p['pop']}
    named = set()
    for k in BOM_LISTS:
        named.update(bom[k])
    for k in ('alternates', 'notes', 'generic', 'supplied_part'):
        named.update(bom[k])
    return sorted(named - have)


def dnp_reason(ref, bom, pasted=()):
    """Why a Populate 0 part is not placed: the [bom.dnp_why] entry for its designator, else for its prefix, else
    whether the paste Gerbers still print paste on it (pasted: those designators)."""
    why = bom['dnp_why']
    prefix = re.match(r'[A-Za-z_]*', ref).group(0)
    return why.get(ref) or why.get(prefix) or (
        'Do not place. Its pads still have paste openings in the Gerbers: keep paste off them' if ref in pasted else
        'Do not place (no paste on its pads in the Gerbers)')


# ------------------------------------------------------------------------------------------------ writers
def _csv_bytes(header, rows, eol='\r\n', quoting=csv.QUOTE_MINIMAL):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator=eol, quoting=quoting)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode('utf-8')


def _rot(deg):
    return '%g' % (round(deg, 3) % 360)


def centroid_rows(parts, position='origin', side=None, generic=None):
    """Rows of CENTROID_COLUMNS for the fitted parts (of one side: 'Top' / 'Bottom'), sorted by side and designator.
    position 'origin': the footprint origin, as KiCad's position file gives it; 'pad_centre': the centre of the pad
    pattern where it is more than 0.02 mm from the origin (KiCad's exact origin everywhere else)."""
    generic = generic or {}
    out = []
    for p in sorted(parts, key=lambda p: (p['side'] != 'Top', natural_key(p['ref']))):
        if not p['pop'] or (side and p['side'] != side):
            continue
        x, y = p['origin_mm']
        if position == 'pad_centre':
            cx, cy = p['centre_mm']
            if abs(cx - x) > PAD_CENTRE_EPS_MM or abs(cy - y) > PAD_CENTRE_EPS_MM:
                x, y = cx, cy
        mpn = '%s: %s' % tuple(generic[p['mpn']][::2]) if p['mpn'] in generic else p['mpn']
        out.append([p['ref'], p['value'], p['footprint'], '%.3f' % (x + 0.0), '%.3f' % (y + 0.0), _rot(p['rot']), p['side'],
                    p['mount'], mpn])
    return out


def centroid_csv(parts, position='origin', side=None, generic=None):
    return _csv_bytes(CENTROID_COLUMNS, centroid_rows(parts, position, side, generic))


def jlc_cpl_csv(parts):
    """JLCPCB's CPL: the fitted parts at their footprint origin in the Gerber frame (KiCad's own position file under
    JLCPCB's column names), raw KiCad rotation."""
    rows = [[p['ref'], p['value'], p['footprint'], '%.4f' % p['gerber_mm'][0], '%.4f' % p['gerber_mm'][1],
             _rot(p['rot']), p['side'].lower()]
            for p in sorted(parts, key=lambda p: natural_key(p['ref'])) if p['pop']]
    return _csv_bytes(JLC_CPL_COLUMNS, rows)


def jlc_bom_csv(parts):
    """JLCPCB's BOM: one line per (value, footprint, LCSC part number, MPN). The MPN is not a column of the format,
    but two part numbers of one value and footprint (a 25 V and a 50 V capacitor) must not share a line."""
    groups = collections.OrderedDict()
    for p in sorted((p for p in parts if p['pop']), key=lambda p: natural_key(p['ref'])):
        groups.setdefault((p['value'], p['footprint'], p['lcsc'], p['mpn']), []).append(p['ref'])
    return _csv_bytes(JLC_BOM_COLUMNS, [[v, ','.join(refs), f, l] for (v, f, l, _), refs in groups.items()],
                      quoting=csv.QUOTE_ALL)


def per_reference_csv(parts, generic=None):
    """One row per fitted designator, [bom.generic] part numbers given as their generic spec."""
    generic = generic or {}
    rows = []
    for p in sorted(parts, key=lambda p: natural_key(p['ref'])):
        if not p['pop']:
            continue
        gen = generic.get(p['mpn'])
        rows.append([p['ref'], p['value'], p['footprint'], gen[0] if gen else p['mpn'],
                     gen[1] if gen else p['manufacturer'], gen[2] if gen else p['description'], p['side'],
                     p['mount']])
    return _csv_bytes(['Reference', 'Value', 'Footprint', 'MPN', 'Manufacturer', 'Description', 'Side', 'Mount'],
                      rows, eol='\n', quoting=csv.QUOTE_ALL)


def pcbway_bom_sheets(lines):
    """[(sheet title, header, rows, column widths)] of the PCBWay BOM: the columns of PCBWay's sample BOM, with the
    supply, the substitution rule, the alternates and the notes of a line in its instructions cell."""
    rows = []
    for i, l in enumerate(lines, 1):
        notes = [SUPPLY_CONSIGNED + ('' if l['supplied_part'] == l['design_mpn'] else ': ' + l['supplied_part'])
                 if l['supply'] == SUPPLY_CONSIGNED else '',
                 '' if l['substitution'] == SUB_EQUIVALENT else 'Substitution: ' + l['substitution'],
                 'Alternates: ' + l['alternates'] if l['alternates'] else '', l['notes']]
        rows.append([i, ', '.join(l['refs']), len(l['refs']), l['manufacturer'], l['mpn'],
                     ', '.join(x for x in (l['value'], l['description']) if x), l['footprint'],
                     {'SMT': 'SMD', 'THT': 'THT'}.get(l['mount'], 'Hybrid'), ' '.join(n for n in notes if n)])
    return [('BOM', PCBWAY_BOM_COLUMNS, rows, [7, 34, 6, 22, 26, 36, 28, 8, 60])]


def cm_bom_sheets(lines, parts, bom, pasted=()):
    """[(sheet title, header, rows, column widths)] of a contract manufacturer's BOM workbook, as Fumax got it:
    BOM (supply, substitution rule, approved alternates, notes), Do Not Place, Customer supplied."""
    main = [[i, len(l['refs']), ', '.join(l['refs']), l['value'], l['footprint'], l['manufacturer'], l['mpn'],
             l['description'], l['supply'], l['substitution'], l['alternates'], l['notes']]
            for i, l in enumerate(lines, 1)]
    dnp = [[p['ref'], p['value'], p['footprint'], p['mpn'], dnp_reason(p['ref'], bom, pasted)]
           for p in sorted(parts, key=lambda p: natural_key(p['ref'])) if not p['pop']]
    supplied = [[', '.join(l['refs']), l['supplied_part'], l['manufacturer'], len(l['refs']),
                 'Shipped by us in manufacturer packaging, with spares.']
                for l in lines if l['supply'] == SUPPLY_CONSIGNED]
    return [('BOM', CM_BOM_COLUMNS, main, [6, 8, 34, 14, 26, 22, 26, 34, 22, 26, 44, 52]),
            ('Do Not Place', ['Designator', 'Value', 'Package', 'MPN (if any)', 'Why'], dnp, [12, 22, 34, 22, 52]),
            ('Customer supplied', ['Designators', 'Part', 'Manufacturer', 'Qty per board', 'Notes'], supplied,
             [16, 24, 22, 10, 50])]


def xlsx_bytes(sheets, when, creator, title):
    """A workbook of sheets [(title, header, rows, widths)], byte-reproducible for one openpyxl version: document
    dates and zip member dates are `when` (the commit date)."""
    os.environ.setdefault('OPENPYXL_LXML', 'False')   # the same bytes with or without lxml installed
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    for n, (name, header, rows, widths) in enumerate(sheets):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = name
        ws.append(header)
        for r in rows:
            ws.append([None if v == '' else v for v in r])
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.data_type == 'f':      # a value starting with '=' is text, never a formula
                    c.data_type = 's'
                c.alignment = Alignment(wrap_text=True, vertical='top')
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill('solid', fgColor='DDEBF7')
        ws.freeze_panes = 'A2'
    p = wb.properties
    p.creator, p.title = creator, title
    p.created = p.modified = when
    buf = io.BytesIO()
    wb.save(buf)
    stamp = when.strftime('%Y-%m-%dT%H:%M:%SZ').encode()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src:
        parts = collections.OrderedDict((info.filename, src.read(info.filename)) for info in src.infolist())
        attrs = {info.filename: info.external_attr for info in src.infolist()}
    parts = make_macrofab_xlsx.shared_strings(parts)    # shared strings, the layout Excel itself writes
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for fname, data in parts.items():
            if fname == 'docProps/core.xml':
                data = re.sub(rb'(<dcterms:modified\b[^>]*>)[^<]*(</dcterms:modified>)',
                              rb'\g<1>' + stamp + rb'\g<2>', data)
            zi = zipfile.ZipInfo(fname, date_time=when.timetuple()[:6])
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = attrs.get(fname, attrs.get('xl/worksheets/sheet1.xml', 0))
            z.writestr(zi, data)
    return out.getvalue()


def write_zip(path, members, stamp):
    """Write [(source path or bytes, member name)] in the order given, every member dated stamp (y, m, d, h, m, s):
    the same inputs give the same bytes for one zlib."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for src, arc in members:
            zi = zipfile.ZipInfo(arc, date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o100644 << 16
            if isinstance(src, bytes):
                z.writestr(zi, src)
            else:
                with open(src, 'rb') as f:
                    z.writestr(zi, f.read())


def zip_differences(path, members):
    """Member names of path whose bytes are not the source's, and the names that are missing or extra."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        bad = [] if z.testzip() is None else ['CRC']
        for src, arc in members:
            if arc not in names:
                bad.append(arc + ' (missing)')
                continue
            if isinstance(src, bytes):
                want = src
            else:
                with open(src, 'rb') as f:
                    want = f.read()
            if z.read(arc) != want:
                bad.append(arc)
    return bad + [n + ' (extra)' for n in names if n not in {a for _, a in members}]


def sha256sums(members):
    """SHA256SUMS.txt text for [(source path or bytes, member name)], sorted by member name."""
    lines = []
    for src, arc in sorted(members, key=lambda m: m[1]):
        if isinstance(src, bytes):
            data = src
        else:
            with open(src, 'rb') as f:
                data = f.read()
        lines.append('%s  %s\n' % (hashlib.sha256(data).hexdigest(), arc))
    return ''.join(lines)


def tree_order(members):
    """Members of a package zip (names TOP/...) in its order: the top-level files, then each folder, names sorted."""
    def key(m):
        inner = m[1].split('/', 1)[1]
        return (inner.rsplit('/', 1)[0] if '/' in inner else '', inner)
    return sorted(members, key=key)


def jlc_gerber_name(base, layer, n, where):
    """JLCPCB member name of a Gerber: Protel extensions on a dot-free base name (GTL, G2, G3, .., GBL for copper
    layer n of where 'Top' / 'Inr' / 'Bot')."""
    if layer.endswith('.Cu'):
        ext = 'GTL' if where == 'Top' else ('GBL' if where == 'Bot' else 'G%d' % n)
    else:
        ext = JLC_EXT[layer]
    return '%s.%s' % (base, ext)


def copper_position(function):
    """(n, where) of a gbrjob copper FileFunction 'Copper,L2,Inr'; (None, None) for another layer."""
    m = re.match(r'Copper,L(\d+),(Top|Inr|Bot)', function or '')
    return (int(m.group(1)), m.group(2)) if m else (None, None)


def gerber_set(fab_dir, prefix, layer_map, drill_counts, fab):
    """([(source, member name)], notes) of the Gerber + drill zip of pcbway or jlcpcb. A drill file without holes
    is left out, apart from the plated and non-plated pair every fab expects."""
    members, notes = [], []
    base = prefix.replace('.', '_')
    for s in layer_map:
        src = os.path.join(fab_dir, s['fab_file'])
        if fab == 'jlcpcb':
            n, where = copper_position(s['function'])
            members.append((src, jlc_gerber_name(base, s['layer'], n, where)))
        else:
            members.append((src, s['fab_file']))
    for kind, key, _ in DRILL_KINDS:
        src = os.path.join(fab_dir, '%s_%s.drl' % (prefix, kind))
        if kind == 'PTH_FILLED' and not drill_counts.get(key):
            notes.append('%s has no holes (no filled-and-capped vias) and is left out' % os.path.basename(src))
            continue
        members.append((src, '%s-%s.drl' % (base, kind) if fab == 'jlcpcb' else os.path.basename(src)))
    return members, notes


# ------------------------------------------------------------------------------------------------ the spec text
def md_table(rows, header=('', '')):
    out = ['| %s |' % ' | '.join(header), '|%s|' % '|'.join(['---'] * len(header))]
    out += ['| %s |' % ' | '.join(str(c).replace('|', '\\|').replace('\n', ' ') for c in r) for r in rows]
    return '\n'.join(out)


def spec_rows(facts, spec):
    """The PCB specification table: what the board file and the drill files say, with the [spec] entries of the
    rules laid over them (a known key replaces its row; any other key adds a row)."""
    s = facts.get('stackup_facts', {})
    w, h = facts['size_mm']
    tools = facts.get('drill_tools', {})
    dias = [float(t.split(' x')[0]) for k in ('pth', 'filled') for t in tools.get(k, [])]
    track = facts.get('min_track_mm')
    rows = collections.OrderedDict()
    rows['quantity'] = ('Quantity', None)
    rows['layers'] = ('Layers', '%d%s' % (facts['copper_layers'], ': ' + ' / '.join(facts['layer_names'])
                                          if facts.get('layer_names') else ''))
    rows['size'] = ('Board size', '%s x %s mm (outline centre line)' % (_mm(w), _mm(h)))
    rows['thickness'] = ('Thickness', '%s mm (the board file\'s stackup)' % _mm(facts['thickness_mm']))
    rows['material'] = ('Material', s.get('material'))
    rows['stackup'] = ('Dielectrics (design)', '; '.join(s['dielectrics']) if s.get('dielectrics') else None)
    rows['copper'] = ('Copper', s.get('copper'))
    rows['finish'] = ('Surface finish', s.get('finish'))
    rows['solder_mask'] = ('Solder mask', s.get('solder_mask'))
    rows['silkscreen'] = ('Silkscreen', s.get('silkscreen'))
    rows['min_track'] = ('Narrowest routed track', '%s mm' % _mm(track) if track else None)
    rows['min_track_space'] = ('Minimum track / gap', None)     # the gap is not measured: [spec] gives it
    rows['min_hole'] = ('Minimum plated drill', '%s mm' % _mm(min(dias)) if dias else None)
    rows['holes'] = ('Holes', '%d plated, %d plated filled-and-capped (IPC-4761 Type VII), %d non-plated%s' % (
        facts.get('drill_pth', 0), facts.get('drill_filled', 0), facts.get('drill_npth', 0),
        ', %d slots' % facts['drill_slots'] if facts.get('drill_slots') else ''))
    rows['impedance'] = ('Impedance control', s.get('impedance'))
    rows['edge'] = ('Edge features', s.get('edge'))
    out = []
    for key, (label, value) in rows.items():
        value = spec.get(key, value)
        if value not in (None, ''):
            out.append((label, value))
    out += [(k.replace('_', ' ').capitalize(), v) for k, v in spec.items() if k not in rows and v not in (None, '')]
    return out


def missing_spec(facts, spec):
    """Order settings neither the board file nor the rules give (finish, mask and silkscreen colour)."""
    have = dict(facts.get('stackup_facts', {}))
    have.update({k: v for k, v in spec.items() if v not in (None, '')})
    return [k for k in ('finish', 'solder_mask', 'silkscreen') if not have.get(k)]


def _bullets(items):
    return '\n'.join('- ' + i for i in items)


def spec_md(fab, facts, lines, parts, rules, files):
    """The order / spec sheet of a fab as Markdown. files: [(name, what it is)] of that fab's deliverables."""
    label = PROFILES[fab]
    name, notes, bom = facts['name'], rules['notes'], rules['bom']
    fitted = [p for p in parts if p['pop']]
    top = [p for p in fitted if p['side'] == 'Top']
    tht = [p['ref'] for p in fitted if p['mount'] == 'THT']
    dnp = [p['ref'] for p in parts if not p['pop']]
    out = ['# %s rev %s: %s %s' % (facts.get('board') or facts['project'], facts['revision'], label,
                                   'order' if fab in ('pcbway', 'jlcpcb') else 'package'), '',
           'Built by kicad-fab-export from commit `%s` (%s), %s. Every file comes from that one commit; the Gerbers, '
           'drills and placement data describe the same board.' % (facts['commit'][:9], facts['commit_date'][:10],
                                                                 facts['kicad']), '']
    if notes['request']:
        out += ['## Request', '', notes['request'].strip(), '']
    out += ['## 1. Files', '', md_table(files, ('File', 'Contents')), '']
    out += ['## 2. PCB specification', '', md_table(spec_rows(facts, rules['spec']), ('Parameter', 'Value')), '']
    if facts.get('drill_filled'):
        out += ['**Filled vias.** %d vias are marked filled and capped in the design and sit in their own drill file, '
                '`%s_PTH_FILLED.drl`. They must be IPC-4761 Type VII: filled with non-conductive epoxy, planarised and '
                'copper-capped%s. `%s_PTH.drl` holds the other %d plated holes; `%s_NPTH.drl` holds %d non-plated '
                'holes. Load all three files.' % (
                    facts['drill_filled'], name,
                    {'pcbway': ' (PCBWay: *Via in pad* / resin-plugged vias, an advanced option)',
                     'jlcpcb': ' (JLCPCB: *Via Covering: Epoxy Filled & Capped*)'}.get(fab, ''),
                    name, facts.get('drill_pth', 0), name, facts.get('drill_npth', 0)), '']
    n_slots = facts.get('drill_slots', 0)
    out += ['**Outline.** ' + ('Every cut-out is on the outline layer (`Edge_Cuts`); the drill files hold %d slots besides '
                               'the round holes, as routed moves (`G00` / `G01`).' % n_slots if n_slots else
                               'Every cut-out and slot is on the outline layer (`Edge_Cuts`); the drill files hold '
                               'round holes only.') + ' Route to the centre of the outline line.', '']
    if notes['fab']:
        out += [_bullets(notes['fab']), '']
    out += ['## 3. Assembly', '']
    if not fitted:
        out += ['No fitted parts: a bare-board order.', '']
    else:
        out += [_bullets([
            '**Parts:** %d fitted, %d on top and %d on the bottom.' % (len(fitted), len(top), len(fitted) - len(top)),
            '**Through-hole parts:** %s.' % (', '.join(tht) if tht else 'none'),
            '**Do Not Place:** %s.' % (', '.join(dnp) if dnp else 'none'),
            '**Fiducials:** %s.' % ('; '.join('%s %s (%s, %s) mm' % (f['ref'], f['side'], _mm(f['x_mil'] * MIL),
                                                                    _mm(f['y_mil'] * MIL))
                                              for f in facts.get('fiducials') or []) or
                                    'none on the board: add panel fiducials')] + notes['assembly']), '']
        cons = [l for l in lines if l['supply'] == SUPPLY_CONSIGNED]
        strict = collections.Counter(l['substitution'] for l in lines)
        out += ['## 4. BOM and parts', '',
                'One line per part number: designators, manufacturer and part number, and what may be substituted. '
                '%d lines, %d parts.' % (len(lines), len(fitted)), '']
        if cons:
            out += ['**Parts we supply (consigned),** in manufacturer packaging, with spares:', '',
                    md_table([(', '.join(l['refs']), l['supplied_part'], l['manufacturer']) for l in cons],
                             ('Designator', 'Part', 'Manufacturer')), '']
        out += ['**Substitution.** %s Please list every substitution in the quote.' % ' '.join(
            '"%s": %d line%s.' % (k, n, '' if n == 1 else 's') for k, n in strict.items()), '']
        alts = [l for l in lines if l['alternates']]
        if alts:
            out += ['**Approved alternates:**', '', _bullets('%s (%s): %s' % (', '.join(l['refs']), l['design_mpn'],
                                                                              l['alternates']) for l in alts), '']
        if fab == 'jlcpcb':
            no = [r for l in lines if not l['lcsc'] for r in l['refs']]
            out += ['**LCSC part numbers** come from the symbols\' `LCSC` field. Without one: %s.' % (
                ', '.join(no) if no else 'none'), '']
        out += ['## 5. Placement file', '']
        moved = pad_centre_offsets(parts)
        if fab == 'jlcpcb':
            out += [_bullets([
                'Columns: %s. Fitted parts only.' % ', '.join(JLC_CPL_COLUMNS),
                '**Origin:** the Gerber frame (KiCad\'s absolute page origin; Y is negative), mm, at the footprint '
                'origin: the same numbers as KiCad\'s own position file.',
                '**Rotation:** KiCad\'s footprint orientation, unchanged. JLCPCB\'s part library has its own zero '
                'orientation for many packages, so check every part, and every bottom-side part twice, in JLCPCB\'s '
                'placement preview and correct it there.']), '']
        else:
            pos = ('the centre of the part\'s pads where that is away from the footprint origin (%s), the footprint '
                   'origin everywhere else' % (', '.join('%s %+.3f, %+.3f mm' % m for m in moved) or 'no part here')
                   if fab == 'fumax' else
                   'the footprint origin, as in KiCad\'s own position file' + (
                       '. The pad pattern\'s centre is elsewhere on: %s' % ', '.join(
                           '%s (%+.3f, %+.3f mm)' % m for m in moved) if moved else ''))
            out += [_bullets([
                'Columns: %s. Fitted parts only%s.' % (', '.join(CENTROID_COLUMNS),
                                                       '; one file per side' if fab == 'pcbway' else ''),
                '**Origin:** the bottom-left corner of the board outline (outline centre line), X to the right, Y '
                'up, mm. Bottom-side coordinates are as seen from the top (X not mirrored).',
                '**Position:** %s.' % pos,
                '**Rotation:** KiCad\'s footprint orientation, exactly as in KiCad\'s own position file. Please '
                'check the bottom side against the assembly drawing.']), '']
    n = 6 if fitted else 4
    if notes['questions']:
        out += ['## %d. Questions' % n, '', '\n'.join('%d. %s' % (i, q) for i, q in enumerate(notes['questions'], 1)),
                '']
        n += 1
    if notes['remarks']:
        out += ['## %d. Remarks for the order form' % n, '', 'Paste into the order\'s remarks box:', '', '```text',
                notes['remarks'].strip(), '```', '']
    return '\n'.join(out).rstrip('\n') + '\n'


# ------------------------------------------------------------------------------------------------ the builder
def board_facts(C, manifest):
    """The facts the spec sheets quote, from kicad-fab-export's context C (after its steps ran)."""
    st = board_stackup(C.board_text)
    names = [s['board_name'] for s in manifest['layer_map'] if s['layer'].endswith('.Cu')]
    return {
        'name': C.prefix, 'project': C.pname, 'board': C.props.get('BOARD_NAME'), 'revision': C.revision,
        'commit': C.sha, 'commit_date': C.commit_date, 'kicad': C.kicad_version,
        'size_mm': [round(v * MIL, 4) for v in C.size_mil], 'copper_layers': C.pcb['copper_layers'],
        'layer_names': names if any(n not in ('F.Cu', 'B.Cu') and not re.match(r'In\d+\.Cu$', n) for n in names)
        else [], 'thickness_mm': C.pcb['thickness_mm'], 'stackup': st, 'stackup_facts': stackup_facts(st),
        'min_track_mm': min_track_width(C.board_text),
        'drill_tools': C.counts.get('drill_tools', {}), 'drill_pth': C.counts.get('drill_pth', 0),
        'drill_filled': C.counts.get('drill_filled', 0), 'drill_npth': C.counts.get('drill_npth', 0),
        'drill_slots': C.counts.get('drill_slots', 0),
        'fiducials': getattr(C, 'fiducials', []),
    }


def _existing(*paths):
    return [p for p in paths if os.path.exists(p)]


def build(C, manifest, fab, rules):
    """Write DIR/<fab>/ for pcbway, fumax or jlcpcb from the package kicad-fab-export has written, and record its
    checks on C. Returns the manifest entry of the fab: {'folder', 'files': [...], 'zips': [{path, members, bytes,
    sha256}], 'notes': [...]}."""
    label, prefix = PROFILES[fab], C.prefix
    r = rules_for(rules, fab)
    out = os.path.join(C.out, fab)
    os.makedirs(out, exist_ok=True)
    fab_dir, asm_dir, docs_dir = (os.path.join(C.out, d) for d in ('fab', 'assembly', 'docs'))
    when = config_datetime(C.commit_date)
    stamp = when.timetuple()[:6]
    comps = {ref: dict(c, description=c.get('description', '')) for ref, c in C.comps.items()}
    parts = collect_parts(C.xyrs_rows, comps, C.fp, C.origin)
    fitted = [p for p in parts if p['pop']]
    lines = bom_lines(parts, r['bom'])
    facts = board_facts(C, manifest)
    notes, written, zips = [], [], []
    paste = getattr(C, 'paste', None) or {}
    pasted = set(paste.get('board_sources', {})) | set(paste.get('plotted_inside_pad_box', {}))

    def put(name, data):
        path = C.put(os.path.join(out, name))
        with open(path, 'wb') as f:
            f.write(data)
        written.append(name)
        return path

    def put_zip(name, members):
        path = C.put(os.path.join(out, name))
        missing = [arc for src, arc in members if not isinstance(src, bytes) and not os.path.exists(src)]
        if missing:
            raise RuntimeError('%s: members missing: %s' % (name, ', '.join(missing)))
        write_zip(path, members, stamp)
        bad = zip_differences(path, members)
        arcs = [a for _, a in members]
        C.check('%s: %s holds %d members, CRC ok, each byte-identical to its package file' % (fab, name, len(arcs)),
                not bad and len({a.lower() for a in arcs}) == len(arcs), ', '.join(bad))
        with open(path, 'rb') as f:
            data = f.read()
        zips.append({'path': '%s/%s' % (fab, name), 'members': arcs, 'bytes': len(data),
                     'sha256': hashlib.sha256(data).hexdigest()})
        return path

    unknown = rules_mpn_problems(parts, r['bom'])
    C.check('%s: every part number the fab rules name is on a fitted part' % fab, not unknown, ', '.join(unknown),
            level='warn')
    n_lines = sum(len(l['refs']) for l in lines)
    C.check('%s: the BOM lines hold every fitted part once (%d parts on %d lines)' % (fab, len(fitted), len(lines)),
            n_lines == len(fitted) == C.counts.get('fitted'), '%d on the lines' % n_lines)
    W, H = facts['size_mm']
    off = [p['ref'] for p in fitted if not (-0.001 <= p['origin_mm'][0] <= W + 0.001 and
                                            -0.001 <= p['origin_mm'][1] <= H + 0.001)]
    C.check('%s: every fitted part\'s footprint origin is inside the board outline box' % fab, not off,
            ', '.join(off[:10]), level='warn')
    miss = missing_spec(facts, r['spec'])
    C.check('%s: surface finish and the mask and silkscreen colours are in the board stackup or the fab rules' % fab,
            not miss, 'not set: %s (Board Setup > Physical Stackup, or [spec] in fab-rules.toml)' % ', '.join(miss)
            if miss else '', level='warn')
    if facts['drill_filled']:
        notes.append('%d filled-and-capped vias: %s must be told (they are in %s_PTH_FILLED.drl and in the order '
                     'sheet)' % (facts['drill_filled'], label, prefix))

    if fab in ('pcbway', 'jlcpcb'):
        members, set_notes = gerber_set(fab_dir, prefix, manifest['layer_map'], facts_counts(facts), fab)
        notes += set_notes
        zname = '%s_%s_gerbers.zip' % (prefix, fab)
        put_zip(zname, members)
        files = [(zname, 'Upload this: %d Gerbers (RS-274X, mm) and %d Excellon drill files (mm, decimal), flat' % (
            len(manifest['layer_map']), len(members) - len(manifest['layer_map'])))]
        if fab == 'pcbway' and fitted:
            put('%s_pcbway_bom.xlsx' % prefix, xlsx_bytes(pcbway_bom_sheets(lines), when, 'kicad-fab-export',
                                                          '%s PCBWay BOM' % prefix))
            files.append(('%s_pcbway_bom.xlsx' % prefix, 'BOM for assembly: %d lines, %d parts' % (len(lines),
                                                                                              len(fitted))))
            total = 0
            for side in ('Top', 'Bottom'):
                rows = centroid_rows(parts, 'origin', side)
                total += len(rows)
                if rows:
                    name = '%s_pcbway_centroid_%s.csv' % (prefix, side.lower())
                    put(name, centroid_csv(parts, 'origin', side))
                    files.append((name, 'Centroid (pick-and-place) file, %s side: %d parts' % (side.lower(),
                                                                                           len(rows))))
            C.check('pcbway: the centroid files hold every fitted part once (%d)' % len(fitted), total == len(fitted))
        if fab == 'jlcpcb' and fitted:
            put('%s_jlcpcb_bom.csv' % prefix, jlc_bom_csv(parts))
            put('%s_jlcpcb_cpl.csv' % prefix, jlc_cpl_csv(parts))
            files += [('%s_jlcpcb_bom.csv' % prefix, 'BOM for assembly (%s)' % ', '.join(JLC_BOM_COLUMNS)),
                      ('%s_jlcpcb_cpl.csv' % prefix, 'Placement file (CPL): %d parts' % len(fitted))]
            no = sorted((p['ref'] for p in fitted if not p['lcsc']), key=natural_key)
            C.check('jlcpcb: every fitted part has an LCSC part number (the symbol\'s LCSC field)', not no,
                    ', '.join(no[:30]), level='warn')
        if fitted:
            files += [('../assembly/', 'Assembly drawing (every designator, both sides) and KiCad\'s own position '
                                       'file, for reference')]
        oname = '%s_%s_order.md' % (prefix, fab)
        files.append((oname, 'This sheet'))
        put(oname, spec_md(fab, facts, lines, parts, r, files).encode('utf-8'))

    elif fab == 'fumax':
        top = prefix
        lm = [[i, s['layer'], s['board_name'], s['function'], s['polarity'], s['fab_file']]
              for i, s in enumerate(manifest['layer_map'], 1)]
        drills = [(kind, key, what) for kind, key, what in DRILL_KINDS
                  if kind != 'PTH_FILLED' or facts['drill_filled']]
        if len(drills) < len(DRILL_KINDS):
            notes.append('%s_PTH_FILLED.drl has no holes (no filled-and-capped vias) and is left out' % prefix)
        lm += [['', 'drill', '', what, '', '%s_%s.drl' % (prefix, kind)] for kind, _, what in drills]
        layer_map = put('%s_layer_map.csv' % prefix, _csv_bytes(
            ['order', 'kicad_layer', 'board_layer_name', 'function', 'polarity', 'file'], lm, eol='\n'))
        gerbers = [os.path.join(fab_dir, s['fab_file']) for s in manifest['layer_map']] + \
            _existing(os.path.join(fab_dir, '%s_job.gbrjob' % prefix))
        drill_files = [os.path.join(fab_dir, '%s_%s.drl' % (prefix, kind)) for kind, _, _ in drills] + _existing(
            os.path.join(fab_dir, '%s_PTH_drl_map.pdf' % prefix), os.path.join(fab_dir, '%s_NPTH_drl_map.pdf' % prefix),
            os.path.join(fab_dir, '%s_drill_report.txt' % prefix))
        flat = sorted([(p, os.path.basename(p)) for p in gerbers + drill_files + [layer_map]], key=lambda m: m[1])
        gname = '%s_fumax_gerber_and_drill.zip' % prefix
        members = [(p, '%s/fab/gerber/%s' % (top, os.path.basename(p))) for p in gerbers]
        members += [(p, '%s/fab/drill/%s' % (top, os.path.basename(p))) for p in drill_files]
        members.append((layer_map, '%s/fab/%s_layer_map.csv' % (top, prefix)))
        files = [('fab/gerber/', '%d Gerber files (RS-274X, mm) and the Gerber job file' % len(manifest['layer_map'])),
                 ('fab/drill/', '%d Excellon drill files (mm, decimal), the drill maps and the drill report' %
                  len(drills)),
                 ('fab/%s_layer_map.csv' % prefix, 'Which file is which layer')]
        odb = os.path.join(fab_dir, '%s_odb.zip' % prefix)
        if os.path.exists(odb):
            members.append((odb, '%s/fab/%s_odb.zip' % (top, prefix)))
            files.append(('fab/%s_odb.zip' % prefix, 'ODB++ of the same design, as a cross-reference'))
        if fitted:
            pnp = put('%s_pick_and_place.csv' % prefix, centroid_csv(parts, 'pad_centre', None, r['bom']['generic']))
            members.append((pnp, '%s/assembly/%s_pick_and_place.csv' % (top, prefix)))
            files.append(('assembly/%s_pick_and_place.csv' % prefix, 'Pick-and-place file, %d fitted parts' %
                          len(fitted)))
            C.check('fumax: the pick-and-place file holds every fitted part once (%d)' % len(fitted),
                    len(centroid_rows(parts, 'pad_centre')) == len(fitted))
            pos = os.path.join(asm_dir, '%s_pos.csv' % prefix)
            if os.path.exists(pos):
                members.append((pos, '%s/assembly/%s_kicad_pos.csv' % (top, prefix)))
                files.append(('assembly/%s_kicad_pos.csv' % prefix, 'KiCad\'s own position file (absolute '
                                                                    'coordinates), for reference'))
            for name, what in (('%s_assembly.pdf' % prefix, 'Assembly drawing: top (page 1) and bottom (page 2), '
                                                            'every designator'),
                               ('%s_assembly_top.pdf' % prefix, 'Assembly drawing, top'),
                               ('%s_assembly_bottom.pdf' % prefix, 'Assembly drawing, bottom (mirrored)'),
                               ('%s_ibom.html' % prefix, 'Interactive BOM: open in a browser to find any part by '
                                                         'designator')):
                if os.path.exists(os.path.join(asm_dir, name)):
                    members.append((os.path.join(asm_dir, name), '%s/assembly/%s' % (top, name)))
                    files.append(('assembly/' + name, what))
            xlsx = put('%s_BOM.xlsx' % prefix, xlsx_bytes(cm_bom_sheets(lines, parts, r['bom'], pasted), when,
                                                          'kicad-fab-export', '%s BOM' % prefix))
            perref = put('%s_bom_per_reference.csv' % prefix, per_reference_csv(parts, r['bom']['generic']))
            members += [(xlsx, '%s/bom/%s_BOM.xlsx' % (top, prefix)),
                        (perref, '%s/bom/%s_bom_per_reference.csv' % (top, prefix))]
            files += [('bom/%s_BOM.xlsx' % prefix, 'BOM: %d lines, %d parts; sheets for Do Not Place and '
                                                   'customer-supplied parts' % (len(lines), len(fitted))),
                      ('bom/%s_bom_per_reference.csv' % prefix, 'One row per fitted designator')]
        step = os.path.join(docs_dir, '%s.step' % prefix)
        if os.path.exists(step):
            members.append((step, '%s/3d/%s.step' % (top, prefix)))
            files.append(('3d/%s.step' % prefix, '3D model of the assembled board'))
        spec = put('%s_fumax_spec.md' % prefix, spec_md(fab, facts, lines, parts, r, files).encode('utf-8'))
        members.append((spec, '%s/README.md' % top))
        members = tree_order(members)
        members.append((sha256sums([(s, a[len(top) + 1:]) for s, a in members]).encode('utf-8'),
                        '%s/SHA256SUMS.txt' % top))
        put_zip('%s_fumax_package.zip' % prefix, tree_order(members))
        put_zip(gname, flat)
    else:
        raise RulesError('no builder for fab %r' % fab)
    return {'folder': fab, 'files': written, 'zips': zips, 'notes': notes,
            'bom_lines': len(lines), 'fitted': len(fitted)}


def facts_counts(facts):
    return {'pth': facts['drill_pth'], 'filled': facts['drill_filled'], 'npth': facts['drill_npth']}


def config_datetime(text):
    """A commit date (ISO 8601, with offset or Z) as a naive UTC datetime."""
    import datetime
    d = datetime.datetime.fromisoformat(text.strip().replace('Z', '+00:00'))
    if d.tzinfo is not None:
        d = d.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return d
