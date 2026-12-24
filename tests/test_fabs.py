"""Fab profiles (kicad_fab_package.fabs): rules, board facts, BOM lines, placement files, zips and the spec sheet.
Synthetic fixtures only; no KiCad."""
import csv
import datetime
import io
import json
import os
import re
import tempfile
import types
import unittest
import zipfile

from kicad_fab_package import config, export_fab as ef, fabs

from ._util import rmtree

BOARD = '''(kicad_pcb
\t(version 20260206)
\t(setup
\t\t(stackup
\t\t\t(layer "F.SilkS" (type "Top Silk Screen") (color "White"))
\t\t\t(layer "F.Mask" (type "Top Solder Mask") (color "Green") (thickness 0.01))
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "prepreg") (thickness 0.0925) (material "3313") (epsilon_r 4.45)
\t\t\t\t(loss_tangent 0.02))
\t\t\t(layer "In1.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 2" (type "core") (thickness 0.1 locked) (material "FR4") (epsilon_r 4.6) addsublayer
\t\t\t\t(thickness 0.13) (material "FR4") (epsilon_r 4.6))
\t\t\t(layer "In2.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 3" (type "prepreg") (thickness 0.0925) (material "3313") (epsilon_r 4.45))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (color "Green") (thickness 0.01))
\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen") (color "White"))
\t\t\t(copper_finish "ENIG")
\t\t\t(dielectric_constraints no)
\t\t\t(castellated_pads yes)
\t\t)
\t)
\t(segment
\t\t(start 1 1)
\t\t(end 2 1)
\t\t(width 0.2)
\t\t(layer "F.Cu")
\t)
\t(arc
\t\t(start 1 1)
\t\t(mid 1.5 1.2)
\t\t(end 2 1)
\t\t(width 0.15)
\t\t(layer "F.Cu")
\t)
)
'''


def row(ref, x, y, side=1, typ=1, pop=1, value='10k', fp='R_0402', mpn='RC0402-10K', rot=0.0):
    return {'ref': ref, 'x': x / fabs.MIL, 'y': y / fabs.MIL, 'side': side, 'type': typ, 'pop': pop, 'value': value,
            'footprint': fp, 'mpn': mpn, 'kicad_rot': rot}


def design():
    """Four fitted parts and a DNP one on a 30 x 20 mm board whose lower-left corner is KiCad (100, 80)."""
    rows = [row('R1', 5, 5), row('R2', 6, 5, rot=90.0), row('C1', 10, 10, value='100n', fp='C_0402', mpn='MF-CAP'),
            row('J1', 20.5, 4.0, side=2, typ=2, value='Conn', fp='JST_XH', mpn='B4B-XH', rot=270.0),
            row('R9', 8, 8, pop=0, mpn='')]
    comps = {'R1': {'fields': {'Manufacturer': 'Yageo', 'LCSC': 'C25744', 'Tolerance': '1%', 'Type': 'Thick film'}},
             'R2': {'fields': {'Manufacturer': 'Yageo', 'LCSC': 'C25744'}, 'description': 'Resistor'},
             'C1': {'fields': {'MANUFACTURER': 'MacroFab'}}, 'J1': {'fields': {'Manufacturer': 'JST'}},
             'R9': {'fields': {}}}
    # footprint origins in KiCad mm (Y down): the pad centre everywhere but J1, whose origin is pin 1
    fps = {'R1': {'pos_mm': [105.0, 75.0]}, 'R2': {'pos_mm': [106.0, 75.0]}, 'C1': {'pos_mm': [110.0, 70.0]},
           'J1': {'pos_mm': [117.5, 76.0]}, 'R9': {'pos_mm': [108.0, 72.0]}}
    return fabs.collect_parts(rows, comps, fps, (100.0, 80.0))


RULES = {'bom': {'supplied': ['B4B-XH'], 'no_substitution': ['B4B-XH', 'RC0402-10K'],
                 'alternates': {'RC0402-10K': 'Vishay CRCW040210K0FKED'}, 'notes': {'B4B-XH': 'Solder after reflow.'},
                 'generic': {'MF-CAP': ['Generic', 'Any', '100 nF, 16 V, X7R, 0402']},
                 'supplied_part': {'B4B-XH': 'B4B-XH-A'}, 'dnp_why': {'R9': 'Option resistor'}},
         'spec': {'quantity': 5, 'finish': 'ENIG 2U"', 'stencil': 'None'},
         'notes': {'request': 'Please quote 5 boards.', 'fab': ['Keep the dams.'], 'questions': ['Stackup #35?'],
                   'remarks': 'Build exactly as the Gerbers.'},
         'pcbway': {'spec': {'quantity': 10}, 'notes': {'remarks': 'PCBWay: no date code.'}}}


class FabNamesTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(fabs.parse_fabs(None), ['macrofab'])
        self.assertEqual(fabs.parse_fabs([]), ['macrofab'])
        self.assertEqual(fabs.parse_fabs('PCBWay, fumax,pcbway'), ['pcbway', 'fumax'])
        self.assertEqual(fabs.parse_fabs(['jlcpcb']), ['jlcpcb'])
        with self.assertRaises(fabs.RulesError) as e:
            fabs.parse_fabs('oshpark')
        self.assertIn('known: macrofab, pcbway, fumax, jlcpcb', str(e.exception))

    def test_auto_reads_the_board_fab_variable(self):
        self.assertEqual(fabs.parse_fabs(['auto']), ['auto'])       # before the board is read
        self.assertEqual(fabs.parse_fabs(['auto'], 'PCBWay standard'), ['pcbway'])
        self.assertEqual(fabs.parse_fabs(['auto', 'macrofab'], 'JLCPCB 4-6 layer'), ['jlcpcb', 'macrofab'])
        for text in ('', 'Acme Proto', 'PCBWay or JLCPCB'):
            with self.assertRaises(fabs.RulesError):
                fabs.parse_fabs(['auto'], text)

    def test_config_key_and_flag(self):
        self.assertEqual(config.KEYS['fab'], (['macrofab'], 'list'))
        a = ef.build_parser().parse_args(['HEAD', '--out', 'x', '--fab', 'pcbway,jlcpcb', '--fab-rules', 'r.toml'])
        self.assertEqual((a.fab, a.fab_rules), (['pcbway', 'jlcpcb'], 'r.toml'))


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_fabs_')
        self.addCleanup(rmtree, self.tmp)

    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def test_empty_rules(self):
        r = fabs.load_rules(None)
        self.assertEqual(r['bom']['supplied'], [])
        self.assertEqual(fabs.rules_for(r, 'pcbway')['notes']['remarks'], '')

    def test_json_rules_and_per_fab_overrides(self):
        r = fabs.load_rules(self.write('fab-rules.json', json.dumps(RULES)))
        general, pcbway = fabs.rules_for(r, 'fumax'), fabs.rules_for(r, 'pcbway')
        self.assertEqual((general['spec']['quantity'], pcbway['spec']['quantity']), (5, 10))
        self.assertEqual(pcbway['spec']['finish'], 'ENIG 2U"')
        self.assertEqual(general['notes']['remarks'], 'Build exactly as the Gerbers.')
        self.assertEqual(pcbway['notes']['remarks'], 'PCBWay: no date code.')
        self.assertEqual(pcbway['notes']['questions'], ['Stackup #35?'])

    def test_toml_rules(self):
        try:
            config._read_toml(self.write('probe.toml', 'a = 1\n'))
        except config.ConfigError:
            self.skipTest('no TOML reader on this Python')
        r = fabs.load_rules(self.write('fab-rules.toml', '[bom]\nsupplied = ["X1"]\n[bom.notes]\n"X1" = "n"\n'
                                                         '[jlcpcb.spec]\nquantity = "5"\n'))
        self.assertEqual((r['bom']['supplied'], r['bom']['notes'], r['jlcpcb']['spec']), (['X1'], {'X1': 'n'},
                                                                                       {'quantity': '5'}))

    def test_bad_rules_say_what_is_wrong(self):
        for data, said in (({'bomm': {}}, 'unknown section(s) bomm'),
                           ({'bom': {'consigned': []}}, 'unknown key(s) consigned'),
                           ({'bom': {'supplied': 'X1'}}, 'must be a list of strings'),
                           ({'bom': {'generic': {'M': ['Generic']}}}, '[part number, manufacturer, description]'),
                           ({'spec': {'quantity': [5]}}, 'table of strings or numbers'),
                           ({'pcbway': {'bom': {}}}, 'only the tables spec and notes'),
                           ({'notes': {'fab': 'one'}}, 'must be a list of strings')):
            with self.assertRaises(fabs.RulesError) as e:
                fabs.check_rules(data)
            self.assertIn(said, str(e.exception))
        with self.assertRaises(fabs.RulesError):
            fabs.load_rules(self.write('bad.json', '{'))


class BoardFactsTest(unittest.TestCase):
    def test_stackup(self):
        st = fabs.board_stackup(BOARD)
        self.assertEqual(st['copper_finish'], 'ENIG')
        self.assertFalse(st['impedance_controlled'])
        self.assertTrue(st['castellated_pads'])
        core = [l for l in st['layers'] if l['type'] == 'core'][0]
        self.assertEqual((core['thickness_mm'], core['material'], core['epsilon_r']), (0.23, 'FR4', 4.6))
        f = fabs.stackup_facts(st)
        self.assertEqual((f['finish'], f['solder_mask'], f['silkscreen']), ('ENIG', 'Green', 'White'))
        self.assertEqual(f['copper'], '1 oz outer, 1 oz inner')
        self.assertEqual(f['dielectrics'][0], 'F.Cu to In1.Cu: 0.0925 mm prepreg 3313, Er 4.45')
        self.assertEqual(f['dielectrics'][1], 'In1.Cu to In2.Cu: 0.23 mm core FR4, Er 4.6')
        self.assertEqual((f['impedance'], f['edge']), ('None', 'castellated pads'))
        self.assertIsNone(fabs.board_stackup('(kicad_pcb (setup (pad_to_mask_clearance 0)))'))
        self.assertEqual(fabs.stackup_facts(None), {})

    def test_castellated_pads_on_kicad_11(self):
        # KiCad 11 drops the stackup's token when it saves a board; the pads still say so
        def board(version, pads):
            return ('(kicad_pcb (version %d) (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035)))) '
                    '(footprint "J" %s))'
                    % (version, '(pad "1" thru_hole circle (property pad_prop_castellated))' * pads))
        for version, pads, want in ((20261031, 1, True), (20261031, 0, False), (20260206, 1, False)):
            self.assertEqual(fabs.board_stackup(board(version, pads))['castellated_pads'], want, (version, pads))

    def test_unset_finish_is_not_a_finish(self):
        st = fabs.board_stackup(BOARD.replace('"ENIG"', '"None"'))
        self.assertNotIn('finish', fabs.stackup_facts(st))

    def test_copper_weight(self):
        self.assertEqual([fabs.copper_weight(t) for t in (0.035, 0.0175, 0.07, 0.043, None)],
                         ['1 oz', '0.5 oz', '2 oz', '0.043 mm (1.2 oz)', None])

    def test_min_track_width(self):
        self.assertEqual(fabs.min_track_width(BOARD), 0.15)
        self.assertIsNone(fabs.min_track_width('(kicad_pcb)'))


class PartsTest(unittest.TestCase):
    def setUp(self):
        self.parts = design()
        self.bom = fabs.check_rules(RULES)['bom']

    def test_collect_parts(self):
        p = {q['ref']: q for q in self.parts}
        self.assertEqual((p['R1']['manufacturer'], p['C1']['manufacturer'], p['R1']['lcsc']), ('Yageo', 'MacroFab',
                                                                                              'C25744'))
        self.assertEqual((p['R1']['description'], p['R2']['description']), ('Thick film, 1%', 'Resistor'))
        self.assertEqual((p['J1']['side'], p['J1']['mount'], p['J1']['rot']), ('Bottom', 'THT', 270.0))
        self.assertEqual([round(v, 4) for v in p['J1']['origin_mm']], [17.5, 4.0])
        self.assertEqual([round(v, 4) for v in p['J1']['centre_mm']], [20.5, 4.0])
        self.assertEqual(p['J1']['gerber_mm'], (117.5, -76.0))
        self.assertEqual(fabs.pad_centre_offsets(self.parts), [('J1', 3.0, 0.0)])

    def test_bom_lines(self):
        lines = fabs.bom_lines(self.parts, self.bom)
        self.assertEqual([l['refs'] for l in lines], [['C1'], ['J1'], ['R1', 'R2']])
        c, j, r = lines
        self.assertEqual((c['mpn'], c['manufacturer'], c['description'], c['substitution']),
                         ('Generic', 'Any', '100 nF, 16 V, X7R, 0402', fabs.SUB_ANY))
        self.assertEqual((j['supply'], j['substitution'], j['supplied_part'], j['notes'], j['mount']),
                         (fabs.SUPPLY_CONSIGNED, fabs.SUB_EXACT, 'B4B-XH-A', 'Solder after reflow.', 'THT'))
        self.assertEqual((r['supply'], r['substitution'], r['alternates']),
                         (fabs.SUPPLY_TURNKEY, fabs.SUB_LISTED, 'Vishay CRCW040210K0FKED'))
        plain = fabs.bom_lines(self.parts, fabs.empty_rules()['bom'])
        self.assertEqual({l['substitution'] for l in plain}, {fabs.SUB_EQUIVALENT})
        self.assertEqual(fabs.substitution('X', dict(self.bom, approval_required=['X'])), fabs.SUB_APPROVAL)

    def test_rules_naming_a_part_that_is_not_fitted(self):
        self.assertEqual(fabs.rules_mpn_problems(self.parts, self.bom), [])
        self.assertEqual(fabs.rules_mpn_problems(self.parts, dict(self.bom, supplied=['B4B-XH', 'TYPO-1'])), ['TYPO-1'])

    def test_dnp_reason(self):
        self.assertEqual(fabs.dnp_reason('R9', self.bom), 'Option resistor')
        bom = dict(self.bom, dnp_why={'TP': 'Test pad: no part'})
        self.assertEqual(fabs.dnp_reason('TP12', bom), 'Test pad: no part')
        self.assertIn('no paste on its pads', fabs.dnp_reason('R9', bom))
        self.assertIn('keep paste off', fabs.dnp_reason('R9', bom, pasted={'R9'}))


class PlacementFilesTest(unittest.TestCase):
    def setUp(self):
        self.parts = design()

    def read(self, data):
        return list(csv.reader(io.StringIO(data.decode('utf-8'))))

    def test_centroid_at_the_footprint_origin(self):
        rows = self.read(fabs.centroid_csv(self.parts))
        self.assertEqual(rows[0], fabs.CENTROID_COLUMNS)
        self.assertEqual([r[0] for r in rows[1:]], ['C1', 'R1', 'R2', 'J1'])     # top first, DNP left out
        self.assertEqual(rows[-1], ['J1', 'Conn', 'JST_XH', '17.500', '4.000', '270', 'Bottom', 'THT', 'B4B-XH'])
        self.assertEqual(rows[3][3:6], ['6.000', '5.000', '90'])

    def test_centroid_at_the_pad_centre_and_generic_label(self):
        rows = self.read(fabs.centroid_csv(self.parts, 'pad_centre', None, RULES['bom']['generic']))
        self.assertEqual(rows[-1][3:5], ['20.500', '4.000'])
        self.assertEqual(rows[1][-1], 'Generic: 100 nF, 16 V, X7R, 0402')

    def test_one_side(self):
        self.assertEqual([r[0] for r in fabs.centroid_rows(self.parts, side='Bottom')], ['J1'])
        self.assertEqual(len(fabs.centroid_rows(self.parts, side='Top')), 3)

    def test_jlcpcb_files(self):
        cpl = self.read(fabs.jlc_cpl_csv(self.parts))
        self.assertEqual(cpl[0], ['Designator', 'Val', 'Package', 'Mid X', 'Mid Y', 'Rotation', 'Layer'])
        self.assertEqual(cpl[2], ['J1', 'Conn', 'JST_XH', '117.5000', '-76.0000', '270', 'bottom'])
        bom = self.read(fabs.jlc_bom_csv(self.parts))
        self.assertEqual(bom[0], ['Comment', 'Designator', 'Footprint', 'LCSC Part #'])
        self.assertIn(['10k', 'R1,R2', 'R_0402', 'C25744'], bom)
        self.assertIn(['Conn', 'J1', 'JST_XH', ''], bom)

    def test_jlc_bom_keeps_two_part_numbers_of_one_value_apart(self):
        parts = [dict(p) for p in self.parts]
        r2 = next(p for p in parts if p['ref'] == 'R2')
        r2['mpn'] = r2['mpn'] + '-OTHER'
        rows = self.read(fabs.jlc_bom_csv(parts))
        self.assertIn(['10k', 'R1', 'R_0402', 'C25744'], rows)
        self.assertIn(['10k', 'R2', 'R_0402', 'C25744'], rows)

    def test_per_reference_csv(self):
        rows = self.read(fabs.per_reference_csv(self.parts, RULES['bom']['generic']))
        self.assertEqual(rows[1], ['C1', '100n', 'C_0402', 'Generic', 'Any', '100 nF, 16 V, X7R, 0402', 'Top', 'SMT'])
        self.assertEqual(len(rows), 5)


class WorkbookTest(unittest.TestCase):
    def setUp(self):
        self.parts = design()
        self.bom = fabs.check_rules(RULES)['bom']
        self.lines = fabs.bom_lines(self.parts, self.bom)

    def test_pcbway_sheet(self):
        (title, header, rows, widths), = fabs.pcbway_bom_sheets(self.lines)
        self.assertEqual(header, ['Item #', 'Designator', 'Qty', 'Manufacturer', 'Mfg Part #', 'Description / Value',
                                  'Package/Footprint', 'Type', 'Your Instructions / Notes'])
        self.assertEqual(len(widths), len(header))
        self.assertEqual(rows[2][:5], [3, 'R1, R2', 2, 'Yageo', 'RC0402-10K'])
        self.assertEqual(rows[1][7], 'THT')
        self.assertEqual(rows[1][8], 'Customer supplied (consigned): B4B-XH-A Substitution: None: use this exact '
                                     'part Solder after reflow.')
        self.assertEqual(rows[2][8], 'Substitution: Only the alternates listed Alternates: Vishay CRCW040210K0FKED')

    def test_cm_sheets(self):
        bom, dnp, supplied = fabs.cm_bom_sheets(self.lines, self.parts, self.bom)
        self.assertEqual(bom[1], fabs.CM_BOM_COLUMNS)
        self.assertEqual(bom[2][1][:3], [2, 1, 'J1'])
        self.assertEqual(dnp[2], [['R9', '10k', 'R_0402', '', 'Option resistor']])
        self.assertEqual(supplied[2], [['J1', 'B4B-XH-A', 'JST', 1,
                                        'Shipped by us in manufacturer packaging, with spares.']])

    def test_xlsx_is_reproducible_and_reads_back(self):
        import openpyxl
        when = datetime.datetime(2026, 1, 2, 3, 4, 6)
        sheets = fabs.cm_bom_sheets(self.lines, self.parts, self.bom)
        a, b = (fabs.xlsx_bytes(sheets, when, 'kicad-fab-export', 't') for _ in range(2))
        self.assertEqual(a, b)
        with zipfile.ZipFile(io.BytesIO(a)) as z:
            self.assertEqual({i.date_time for i in z.infolist()}, {(2026, 1, 2, 3, 4, 6)})
            self.assertIn('xl/sharedStrings.xml', z.namelist())
        wb = openpyxl.load_workbook(io.BytesIO(a))
        self.assertEqual(wb.sheetnames, ['BOM', 'Do Not Place', 'Customer supplied'])
        self.assertEqual([c.value for c in wb['BOM'][1]], fabs.CM_BOM_COLUMNS)
        self.assertEqual(wb['BOM']['G4'].value, 'RC0402-10K')
        self.assertIsNone(wb['BOM']['K2'].value)      # an empty field is no cell


class ZipTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_fabs_')
        self.addCleanup(rmtree, self.tmp)
        self.a = os.path.join(self.tmp, 'a.gbr')
        with open(self.a, 'wb') as f:
            f.write(b'G04 a*\n')

    def test_write_zip_is_dated_and_checked(self):
        members = [(self.a, 'x/a.gbr'), (b'text', 'x/README.md')]
        z1, z2 = os.path.join(self.tmp, '1.zip'), os.path.join(self.tmp, '2.zip')
        for z in (z1, z2):
            fabs.write_zip(z, members, (2026, 1, 2, 3, 4, 4))
        with open(z1, 'rb') as f1, open(z2, 'rb') as f2:
            self.assertEqual(f1.read(), f2.read())
        self.assertEqual(fabs.zip_differences(z1, members), [])
        with open(self.a, 'wb') as f:
            f.write(b'G04 changed*\n')
        self.assertEqual(fabs.zip_differences(z1, members + [(b'', 'x/more')]), ['x/a.gbr', 'x/more (missing)'])
        self.assertEqual(fabs.zip_differences(z1, members[:1]), ['x/a.gbr', 'x/README.md (extra)'])

    def test_sha256sums_and_tree_order(self):
        text = fabs.sha256sums([(b'b', 'fab/b'), (b'a', 'README.md')])
        self.assertEqual(text.splitlines()[0].split('  ')[1], 'README.md')
        self.assertTrue(text.startswith('ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb  README.md'))
        names = ['T/fab/gerber/a.gbr', 'T/README.md', 'T/fab/x_odb.zip', 'T/3d/x.step', 'T/fab/drill/a.drl',
                 'T/SHA256SUMS.txt', 'T/assembly/p.csv']
        self.assertEqual([m[1] for m in fabs.tree_order([(b'', n) for n in names])],
                         ['T/README.md', 'T/SHA256SUMS.txt', 'T/3d/x.step', 'T/assembly/p.csv', 'T/fab/x_odb.zip',
                          'T/fab/drill/a.drl', 'T/fab/gerber/a.gbr'])


LAYER_MAP = [
    {'layer': 'F.Cu', 'board_name': 'L1 (Sig)', 'function': 'Copper,L1,Top', 'polarity': 'Positive',
     'kicad_file': 'b-L1 (Sig).gbr', 'fab_file': 'b_v1.2_L1_Sig.gbr', 'upload_file': 'b_v1_2.GTL'},
    {'layer': 'In1.Cu', 'board_name': 'L2 (GND)', 'function': 'Copper,L2,Inr', 'polarity': 'Positive',
     'kicad_file': 'b-L2 (GND).gbr', 'fab_file': 'b_v1.2_L2_GND.gbr', 'upload_file': 'b_v1_2.G2L'},
    {'layer': 'B.Cu', 'board_name': 'B.Cu', 'function': 'Copper,L4,Bot', 'polarity': 'Positive',
     'kicad_file': 'b-B_Cu.gbr', 'fab_file': 'b_v1.2_B_Cu.gbr', 'upload_file': 'b_v1_2.GBL'},
    {'layer': 'F.Mask', 'board_name': 'F.Mask', 'function': 'SolderMask,Top', 'polarity': 'Negative',
     'kicad_file': 'b-F_Mask.gbr', 'fab_file': 'b_v1.2_F_Mask.gbr', 'upload_file': 'b_v1_2.GTS'},
    {'layer': 'Edge.Cuts', 'board_name': 'Edge.Cuts', 'function': 'Profile', 'polarity': 'Positive',
     'kicad_file': 'b-Edge_Cuts.gbr', 'fab_file': 'b_v1.2_Edge_Cuts.gbr', 'upload_file': 'b_v1_2.BOR'},
]


class GerberSetTest(unittest.TestCase):
    def test_pcbway_keeps_the_package_names_and_drops_an_empty_filled_file(self):
        members, notes = fabs.gerber_set('fab', 'b_v1.2', LAYER_MAP, {'pth': 9, 'filled': 0, 'npth': 0}, 'pcbway')
        self.assertEqual([m[1] for m in members], [s['fab_file'] for s in LAYER_MAP] + ['b_v1.2_PTH.drl',
                                                                                     'b_v1.2_NPTH.drl'])
        self.assertEqual(notes, ['b_v1.2_PTH_FILLED.drl has no holes (no filled-and-capped vias) and is left out'])
        self.assertEqual(members[0][0], os.path.join('fab', 'b_v1.2_L1_Sig.gbr'))

    def test_filled_vias_keep_their_drill_file(self):
        members, notes = fabs.gerber_set('fab', 'b_v1.2', LAYER_MAP, {'pth': 9, 'filled': 2, 'npth': 1}, 'pcbway')
        self.assertEqual([m[1] for m in members][-3:], ['b_v1.2_PTH.drl', 'b_v1.2_PTH_FILLED.drl', 'b_v1.2_NPTH.drl'])
        self.assertEqual(notes, [])

    def test_jlcpcb_names(self):
        members, _ = fabs.gerber_set('fab', 'b_v1.2', LAYER_MAP, {'pth': 9, 'filled': 2, 'npth': 1}, 'jlcpcb')
        self.assertEqual([m[1] for m in members], ['b_v1_2.GTL', 'b_v1_2.G2', 'b_v1_2.GBL', 'b_v1_2.GTS', 'b_v1_2.GKO',
                                                   'b_v1_2-PTH.drl', 'b_v1_2-PTH_FILLED.drl', 'b_v1_2-NPTH.drl'])
        self.assertEqual(fabs.copper_position('Copper,L3,Inr'), (3, 'Inr'))
        self.assertEqual(fabs.copper_position('Profile'), (None, None))


def facts(**kw):
    st = fabs.board_stackup(BOARD)
    f = {'name': 'b_v1.2', 'project': 'b', 'board': 'Demo board', 'revision': '1.2', 'commit': 'abcdef0123456789',
         'commit_date': '2026-01-02T03:04:05+00:00', 'kicad': 'KiCad 10.0.9', 'size_mm': [30.0, 20.0],
         'copper_layers': 4, 'layer_names': [], 'thickness_mm': 0.595, 'stackup': st,
         'stackup_facts': fabs.stackup_facts(st), 'min_track_mm': 0.15,
         'drill_tools': {'pth': ['0.200 x7', '0.300 x2'], 'filled': ['0.200 x2'], 'npth': ['2.050 x1']},
         'drill_pth': 9, 'drill_filled': 2, 'drill_npth': 1,
         'fiducials': [{'ref': 'FID1', 'side': 'top', 'x_mil': 100.0, 'y_mil': 50.0}]}
    f.update(kw)
    return f


class SpecTest(unittest.TestCase):
    def setUp(self):
        self.parts = design()
        self.rules = fabs.check_rules(RULES)

    def test_spec_rows_come_from_the_board_and_the_rules_win(self):
        rows = dict(fabs.spec_rows(facts(), {}))
        self.assertEqual(rows['Layers'], '4')
        self.assertEqual(rows['Board size'], '30 x 20 mm (outline centre line)')
        self.assertEqual(rows['Surface finish'], 'ENIG')
        self.assertEqual(rows['Narrowest routed track'], '0.15 mm')
        self.assertEqual(rows['Minimum plated drill'], '0.2 mm')
        self.assertEqual(rows['Holes'], '9 plated, 2 plated filled-and-capped (IPC-4761 Type VII), 1 non-plated')
        self.assertNotIn('Quantity', rows)
        self.assertNotIn('Minimum track / gap', rows)
        ruled = fabs.spec_rows(facts(), {'quantity': 5, 'finish': 'ENIG 2U"', 'stencil': 'None',
                                         'min_track_space': '6 / 6 mil'})
        self.assertEqual(ruled[0], ('Quantity', 5))
        self.assertEqual(dict(ruled)['Surface finish'], 'ENIG 2U"')
        self.assertEqual(dict(ruled)['Minimum track / gap'], '6 / 6 mil')
        self.assertEqual(ruled[-1], ('Stencil', 'None'))
        named = dict(fabs.spec_rows(facts(layer_names=['L1 (Sig)', 'L2 (GND)', 'L3', 'L4']), {}))
        self.assertEqual(named['Layers'], '4: L1 (Sig) / L2 (GND) / L3 / L4')

    def test_missing_spec(self):
        bare = facts(stackup_facts={})
        self.assertEqual(fabs.missing_spec(bare, {}), ['finish', 'solder_mask', 'silkscreen'])
        self.assertEqual(fabs.missing_spec(bare, {'finish': 'ENIG', 'solder_mask': 'Green'}), ['silkscreen'])
        self.assertEqual(fabs.missing_spec(facts(), {}), [])

    def sheet(self, fab, **kw):
        r = fabs.rules_for(self.rules, fab)
        return fabs.spec_md(fab, facts(**kw), fabs.bom_lines(self.parts, r['bom']), self.parts, r,
                            [('x.zip', 'Upload this')])

    def test_pcbway_order_sheet(self):
        text = self.sheet('pcbway')
        self.assertTrue(text.startswith('# Demo board rev 1.2: PCBWay order\n'))
        for said in ('from commit `abcdef012` (2026-01-02), KiCad 10.0.9', '## Request', '| Quantity | 10 |',
                     '| Surface finish | ENIG 2U" |', '`b_v1.2_PTH_FILLED.drl`', '*Via in pad*', '- Keep the dams.',
                     '**Parts:** 4 fitted, 3 on top and 1 on the bottom.', '**Through-hole parts:** J1.',
                     '**Do Not Place:** R9.', 'FID1 top (2.54, 1.27) mm', '| J1 | B4B-XH-A | JST |',
                     'R1, R2 (RC0402-10K): Vishay CRCW040210K0FKED', 'one file per side',
                     'The pad pattern\'s centre is elsewhere on: J1 (+3.000, +0.000 mm)', '1. Stackup #35?',
                     'PCBWay: no date code.'):
            self.assertIn(said, text)
        self.assertNotIn('Build exactly as the Gerbers.', text)        # the fab's own remarks replace the general ones
        self.assertTrue(text.endswith('```\n'))

    def test_fumax_sheet_uses_the_pad_centre(self):
        text = self.sheet('fumax')
        self.assertIn('# Demo board rev 1.2: Fumax package', text)
        self.assertIn('away from the footprint origin (J1 +3.000, +0.000 mm)', text)
        self.assertIn('| Quantity | 5 |', text)
        self.assertIn('Build exactly as the Gerbers.', text)

    def test_jlcpcb_sheet_warns_about_rotations_and_lists_missing_lcsc(self):
        text = self.sheet('jlcpcb')
        self.assertIn('Without one: C1, J1.', text)
        self.assertIn('check every part, and every bottom-side part twice', text)
        self.assertIn('*Via Covering: Epoxy Filled & Capped*', text)

    def test_bare_board(self):
        bare = [dict(p, pop=False) for p in self.parts]
        r = fabs.rules_for(fabs.empty_rules(), 'pcbway')
        text = fabs.spec_md('pcbway', facts(drill_filled=0), [], bare, r, [('x.zip', 'Upload this')])
        self.assertIn('No fitted parts: a bare-board order.', text)
        self.assertNotIn('## 4.', text)
        self.assertNotIn('Filled vias', text)


class Ctx(ef.Ctx):
    pass


class BuildTest(unittest.TestCase):
    """fabs.build() on a package folder made of placeholder files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='kfp_fabs_')
        self.addCleanup(rmtree, self.tmp)
        C = self.C = Ctx(types.SimpleNamespace(ibom_pkg=None))
        C.out, C.work, C.prefix, C.pname, C.revision = self.tmp, self.tmp, 'b_v1.2', 'b', '1.2'
        C.props = {'BOARD_NAME': 'Demo board'}
        C.sha, C.commit_date, C.kicad_version = 'abcdef0123456789', '2026-01-02T03:04:05Z', 'KiCad 10.0.9'
        C.board_text = BOARD
        C.size_mil, C.origin = (30.0 / fabs.MIL, 20.0 / fabs.MIL), (100.0, 80.0)
        C.pcb = {'copper_layers': 4, 'thickness_mm': 0.595}
        C.counts.update({'drill_pth': 9, 'drill_filled': 0, 'drill_npth': 1, 'fitted': 4,
                         'drill_tools': {'pth': ['0.200 x9'], 'filled': [], 'npth': ['2.050 x1']}})
        C.fiducials = []
        parts = design()
        C.xyrs_rows = [row(p['ref'], p['centre_mm'][0], p['centre_mm'][1], 1 if p['side'] == 'Top' else 2,
                           2 if p['mount'] == 'THT' else 1, int(p['pop']), p['value'], p['footprint'], p['mpn'],
                           p['rot']) for p in parts]
        C.comps = {'R1': {'fields': {'Manufacturer': 'Yageo', 'LCSC': 'C25744'}, 'description': 'Resistor'},
                   'R2': {'fields': {'Manufacturer': 'Yageo', 'LCSC': 'C25744'}, 'description': 'Resistor'},
                   'C1': {'fields': {}}, 'J1': {'fields': {'Manufacturer': 'JST'}}, 'R9': {'fields': {}}}
        C.fp = {'R1': {'pos_mm': [105.0, 75.0]}, 'R2': {'pos_mm': [106.0, 75.0]}, 'C1': {'pos_mm': [110.0, 70.0]},
                'J1': {'pos_mm': [117.5, 76.0]}, 'R9': {'pos_mm': [108.0, 72.0]}}
        C.paste = {'board_sources': {'R9': ['x']}, 'plotted_inside_pad_box': {}}
        names = {'fab': [s['fab_file'] for s in LAYER_MAP] + ['b_v1.2_%s' % n for n in (
            'PTH.drl', 'PTH_FILLED.drl', 'NPTH.drl', 'job.gbrjob', 'PTH_drl_map.pdf', 'drill_report.txt', 'odb.zip')],
            'assembly': ['b_v1.2_pos.csv', 'b_v1.2_assembly.pdf'], 'docs': ['b_v1.2.step']}
        for sub, files in names.items():
            os.makedirs(os.path.join(self.tmp, sub))
            for n in files:
                with open(os.path.join(self.tmp, sub, n), 'wb') as f:
                    f.write(('content of %s\n' % n).encode())
        self.manifest = {'layer_map': LAYER_MAP}
        self.rules = fabs.check_rules(RULES)

    def failed(self, level='error'):
        return [c['name'] for c in self.C.checks if not c['ok'] and c['level'] == level]

    def test_pcbway(self):
        e = fabs.build(self.C, self.manifest, 'pcbway', self.rules)
        self.assertEqual(self.failed(), [])
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, 'pcbway'))), [
            'b_v1.2_pcbway_bom.xlsx', 'b_v1.2_pcbway_centroid_bottom.csv', 'b_v1.2_pcbway_centroid_top.csv',
            'b_v1.2_pcbway_gerbers.zip', 'b_v1.2_pcbway_order.md'])
        self.assertEqual(e['zips'][0]['path'], 'pcbway/b_v1.2_pcbway_gerbers.zip')
        with zipfile.ZipFile(os.path.join(self.tmp, 'pcbway', 'b_v1.2_pcbway_gerbers.zip')) as z:
            self.assertEqual(z.namelist(), [s['fab_file'] for s in LAYER_MAP] + ['b_v1.2_PTH.drl', 'b_v1.2_NPTH.drl'])
            self.assertEqual(z.read('b_v1.2_PTH.drl'), b'content of b_v1.2_PTH.drl\n')
            self.assertEqual({i.date_time for i in z.infolist()}, {(2026, 1, 2, 3, 4, 4)})
        self.assertEqual(e['notes'], ['b_v1.2_PTH_FILLED.drl has no holes (no filled-and-capped vias) and is left '
                                      'out'])
        self.assertEqual((e['bom_lines'], e['fitted']), (3, 4))
        self.assertTrue(all(os.path.join(self.tmp, 'pcbway', n) in self.C.outputs for n in e['files']))

    def test_fumax(self):
        e = fabs.build(self.C, self.manifest, 'fumax', self.rules)
        self.assertEqual(self.failed(), [])
        pkg, flat = (os.path.join(self.tmp, z['path']) for z in e['zips'])
        with zipfile.ZipFile(pkg) as z:
            names = z.namelist()
            # the order of the zip Fumax got: the top-level files, then each folder
            self.assertEqual(names[:4], ['b_v1.2/README.md', 'b_v1.2/SHA256SUMS.txt', 'b_v1.2/3d/b_v1.2.step',
                                         'b_v1.2/assembly/b_v1.2_assembly.pdf'])
            self.assertEqual(names[-1], 'b_v1.2/fab/gerber/b_v1.2_job.gbrjob')
            for n in ('b_v1.2/assembly/b_v1.2_kicad_pos.csv', 'b_v1.2/assembly/b_v1.2_pick_and_place.csv',
                      'b_v1.2/bom/b_v1.2_BOM.xlsx', 'b_v1.2/bom/b_v1.2_bom_per_reference.csv',
                      'b_v1.2/fab/b_v1.2_layer_map.csv', 'b_v1.2/fab/b_v1.2_odb.zip', 'b_v1.2/fab/drill/b_v1.2_PTH.drl',
                      'b_v1.2/fab/gerber/b_v1.2_L1_Sig.gbr', 'b_v1.2/fab/gerber/b_v1.2_job.gbrjob'):
                self.assertIn(n, names)
            self.assertNotIn('b_v1.2/fab/drill/b_v1.2_PTH_FILLED.drl', names)
            sums = z.read('b_v1.2/SHA256SUMS.txt').decode()
            self.assertEqual(sums, fabs.sha256sums([(z.read(n), n[len('b_v1.2/'):]) for n in names
                                                    if not n.endswith('SHA256SUMS.txt')]))
            self.assertIn(b'# Demo board rev 1.2: Fumax package', z.read('b_v1.2/README.md'))
            lm = z.read('b_v1.2/fab/b_v1.2_layer_map.csv').decode().splitlines()
            self.assertEqual(lm[0], 'order,kicad_layer,board_layer_name,function,polarity,file')
            self.assertEqual(lm[-1], ',drill,,Non-plated holes,,b_v1.2_NPTH.drl')
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(z.read('b_v1.2/bom/b_v1.2_BOM.xlsx')))
            self.assertEqual(wb['Do Not Place']['E2'].value, 'Option resistor')
        with zipfile.ZipFile(flat) as z:
            self.assertEqual(z.namelist(), sorted(z.namelist()))
            self.assertTrue(all('/' not in n for n in z.namelist()))
            self.assertIn('b_v1.2_layer_map.csv', z.namelist())
            self.assertIn('b_v1.2_drill_report.txt', z.namelist())

    def test_jlcpcb_warns_about_missing_lcsc_numbers(self):
        fabs.build(self.C, self.manifest, 'jlcpcb', self.rules)
        self.assertEqual(self.failed(), [])
        self.assertEqual(self.failed('warn'), ['jlcpcb: every fitted part has an LCSC part number (the symbol\'s '
                                               'LCSC field)'])
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, 'jlcpcb'))), [
            'b_v1.2_jlcpcb_bom.csv', 'b_v1.2_jlcpcb_cpl.csv', 'b_v1.2_jlcpcb_gerbers.zip', 'b_v1.2_jlcpcb_order.md'])

    def test_warnings(self):
        self.C.board_text = '(kicad_pcb)'
        rules = fabs.check_rules({'bom': {'supplied': ['NOT-ON-BOARD']}})
        fabs.build(self.C, self.manifest, 'pcbway', rules)
        self.assertEqual(self.failed(), [])
        self.assertEqual(self.failed('warn'), [
            'pcbway: every part number the fab rules name is on a fitted part',
            'pcbway: surface finish and the mask and silkscreen colours are in the board stackup or the fab rules'])

    def test_every_check_has_a_row_in_the_docs(self):
        for fab in ('pcbway', 'fumax', 'jlcpcb'):
            fabs.build(self.C, self.manifest, fab, self.rules)
        names = [c['name'] for c in self.C.checks]
        self.assertGreater(len(names), 15)
        for page in ('export-fab.md', 'fabs.md'):
            path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', page)
            if not os.path.isfile(path):
                self.skipTest('docs/ not present')
            with open(path, encoding='utf-8') as f:
                cells = re.findall(r'^\| `((?:<fab>|pcbway|fumax|jlcpcb): [^`]*)` \|', f.read(), re.M)
            self.assertEqual(len(cells), 8, page)
            rows = [re.compile(re.sub(r'\b[NM]\b', r'\\d+', re.escape(c).replace(re.escape('<fab>'),
                                                                                '(pcbway|fumax|jlcpcb)')
                                      .replace('ZIP', r'\S+')) + '$') for c in cells]
            for name in names:
                self.assertTrue(any(r.match(name) for r in rows), '%s has no row for %r' % (page, name))

    def test_a_missing_package_file_fails(self):
        os.remove(os.path.join(self.tmp, 'fab', 'b_v1.2_NPTH.drl'))
        with self.assertRaises(RuntimeError) as e:
            fabs.build(self.C, self.manifest, 'pcbway', self.rules)
        self.assertIn('b_v1.2_NPTH.drl', str(e.exception))


class ZipOnlyTest(unittest.TestCase):
    def test_zip_only_refuses_a_package_without_macrofab(self):
        tmp = tempfile.mkdtemp(prefix='kfp_fabs_')
        self.addCleanup(rmtree, tmp)
        os.makedirs(os.path.join(tmp, 'docs'))
        with open(os.path.join(tmp, 'docs', 'b_v1.2_export_manifest.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': 'b_v1.2', 'layer_map': [], 'commit_date': '2026-01-02T03:04:05Z', 'checks': [],
                       'fab': ['pcbway']}, f)
        buf = io.StringIO()
        from contextlib import redirect_stdout
        with redirect_stdout(buf):
            self.assertEqual(ef.main(['--zip-only', '--out', tmp]), 2)
        self.assertIn('this package was built for pcbway', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
