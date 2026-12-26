"""Offline, asset-free checks of the production combat compiler."""
from pathlib import Path
import csv
import hashlib
import json
import runpy
import struct
import tempfile
import unittest

bop = runpy.run_path(str(Path(__file__).resolve().parents[1] / "optimize-native.py"))


class CombatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / "moves.cns"

    def compile_routes(self, key, script, profile=None):
        compiler = runpy.run_path(str(Path(bop['__file__']).with_name('combat_routes.py')))
        self.script.write_bytes(script.encode('latin1'))
        result = compiler['FighterRoutes'](key, [self.script], profile or {}, bop).compile()
        return result, self.script.read_bytes().decode('latin1')

    def test_orihime_heal_requires_matching_summon(self):
        patch = bop['bopbleach_controller']
        report = {}
        for state, helper, tick in ((27300, 27360, 220), (31100, 31101, 30)):
            summon = f'type = Helper\ntrigger1 = time = {tick}\nID = {helper}\nstateno = {helper}\n'
            fixed = patch('ichigo', state, 'state', summon, report)
            self.assertTrue(fixed.startswith(summon))
            self.assertEqual(fixed.count('type = LifeAdd'), 1)
            self.assertIn(f'Time = {tick + 1} && NumHelper({helper}) > 0', fixed)
            self.assertIn('!IsHelper && RoundState = 2 && Alive && Life < LifeMax', fixed)
            self.assertIn('persistent = 0', fixed)
            self.assertEqual(patch('ichigo', state + 1, 'state', summon, report), summon)
            self.assertEqual(patch('ichigo_fullbring_bankai', state, 'state', summon, report), summon)
            for changed in (summon.replace('ID = ', 'ID = 1'), summon.replace('time = ', 'time > ')):
                self.assertEqual(patch('ichigo', state, 'state', changed, report), changed)
        self.assertEqual(report['orihimeHeals'], [27300, 31100])

    def test_gojo_capture_uses_active_field_and_victim_cooldown(self):
        patch = bop['bop_crossover_controller']
        for state, helper in ((3007, 3004), (3062, 3060)):
            fixed = patch('gojo', state, 'statedef', '', 'type = U\n', {})
            self.assertIn(f'enemy, Helper({helper}), StateNo = {helper}', fixed)
            self.assertIn('GameTime >= Map(bop_void_next)', fixed)
            self.assertIn('value = GameTime + 45', fixed)
            self.assertIn('kill = 0', fixed)
            release = f'type = SelfState\ntriggerall = !ishelper\ntrigger1 = enemy,numhelper({helper}) = 0\nvalue = 0\n'
            out = patch('gojo', state, 'state', '', release, {})
            self.assertIn(f'trigger2 = enemy, Helper({helper}), StateNo != {helper}', out)
            self.assertEqual(patch('gojo', state + 1, 'state', '', release, {}), release)

    def test_paired_impact_requires_live_attack(self):
        for key, victim, owner, damage in (('boruto_sage', 3093, 3009, 450),
                                            ('jiren', 3012, 3003, 90),
                                            ('tsunade_babydesu', 3102, 3005, 500)):
            script = f'[Statedef {victim}]\n[State 0]\ntype = LifeAdd\ntrigger1 = Time = 170\nvalue = -{damage}\n'
            _, fixed = self.compile_routes(key, script)
            self.assertEqual(fixed, script.replace('trigger1', f'triggerall = StateOwner, StateNo = {owner}\ntrigger1'))
            self.assertEqual(self.compile_routes(key, fixed)[1], fixed)
            self.assertEqual(self.compile_routes('genos', script)[1], script)
            heal = script.replace('value = -', 'value = ')
            self.assertEqual(self.compile_routes(key, heal)[1], heal)

    def test_renji_finisher_returns_ownership(self):
        patch = bop['bopbleach_controller']
        exit_ = 'type = ChangeState\ntrigger1 = time = 200\nvalue = 5150\n'
        fixed = patch('renji', 3021, 'state', exit_, {})
        self.assertIn('triggerall = StateOwner, StateNo = 3001', fixed)
        self.assertIn('value = -floor(LifeMax / 3.0)', fixed)
        self.assertIn('type = SelfState', fixed)
        self.assertIn('ifelse(Alive, 5050, 5150)', fixed)
        self.assertEqual(patch('renji', 3020, 'state', exit_, {}), exit_)
        self.assertEqual(patch('ulquiorra_petamynx', 3021, 'state', exit_, {}), exit_)

    def test_scaled_life_preserves_pose_timing(self):
        script = """[Statedef -3]
[State -3, change]
type = changeanim
triggerall = !ishelper
trigger1 = sysfvar(4) = 0
trigger2 = (floor((floor(pi) + 248.5 * floor(e))/0.5)) != const(data.life)
trigger2 = animelemtime(animelemno(0) +1) < 0
trigger3 = const(data.power) != 3000
value = floor(floor(pi) * (floor(e)))
"""
        expected = script.splitlines(keepends=True)
        expected[5] = 'trigger2 = 4000 != Const(Data.Life)\n'
        for key in ('genos', 'neji_babydesu'):
            _, fixed = self.compile_routes(key, script)
            self.assertEqual(fixed, ''.join(expected))
            self.assertEqual(self.compile_routes(key, fixed)[1], fixed)
            helper = script.replace('!ishelper', 'ishelper')
            self.assertEqual(self.compile_routes(key, helper)[1], helper)
            different = script.replace('floor(floor(pi) * (floor(e)))', '6')
            self.assertEqual(self.compile_routes(key, different)[1], different)
        self.assertEqual(self.compile_routes('neji_gabrieldra', script)[1], script)

    def test_missing_pose_preserves_frame(self):
        compiler = runpy.run_path(str(Path(bop['__file__']).with_name('combat_routes.py')))
        repair = compiler['repair_poses']
        frame = '  1, 82, -7, 13, 175, H, A ; hold\r\n'
        script = '[Begin Action 3001]\r\nClsn1: 0\r\n-1,82,0,0,40\r\n' + frame + '[Begin Action 10]\r\n' + frame
        sizes = {(2, 82): (45, 98)}
        fixed = repair('aizen', script, sizes)
        self.assertEqual(fixed, script.replace('1, 82', '2, 82', 1))
        self.assertEqual(repair('aizen', fixed, sizes), fixed)
        self.assertEqual(repair('aizen', script, {}), script)
        self.assertEqual(repair('aizen', script, {**sizes, (1, 82): (40, 90)}), script)
        self.assertEqual(repair('aizen_mounir', script, sizes), script)
        for key, entries in compiler['POSE_REPAIRS'].items():
            atlas = Path(bop['__file__']).parent / 'engine/motion' / key / 'atlas.json'
            poses = {tuple(row[:2]) for row in json.loads(atlas.read_text())['frames']}
            self.assertTrue(set(entries.values()) <= poses, key)

    def test_duel_openings_and_pressure(self):
        api = runpy.run_path(str(Path(__file__).with_name('duels.py')))
        player = api['Player']()
        events = [(200, 0, 131072), (201, 0, 131072), (200, 1, 131072), (200, 0, 131072), (150, 0, 65536)]
        for tick, (state, owner, move) in enumerate(events):
            player.record(f'AT {tick} 0 {state} 1 0 4000 0 [0 0 0] false {move}  0 {owner}'.split(' '))
        self.assertEqual([player.counts[k] for k in ('starts', 'repeats', 'blocks')], [2, 1, 1])
        pairs = list(api['schedule'](False, pairs_only=True))
        self.assertEqual(len(pairs), 102)
        self.assertEqual({k for a, b, _ in pairs for k in (a, b)}, set(api['roster']()))
        for a, b in api['PRESSURE']:
            self.assertTrue({a, b} <= set(api['roster']()))

    def test_draw_trace_counts_ticks_by_cause(self):
        player = runpy.run_path(str(Path(__file__).with_name('duels.py')))['Player']()
        for row in ('DRAW 0 0 0 0 0 0 0 false', 'DRAW 10 0 1000 6 -1 -1 0 false',
                    'DRAW 24 0 1000 1000 -2 -2 0 false', 'DRAW 25 0 5000 1205 -2 -2 1 false',
                    'DRAW 30 0 5000 1205 -1 -1 1 true'):
            player.draw(row.split())
        player.finish_drawing(38)
        self.assertEqual(player.poses, {(0, 0)})
        self.assertEqual(player.counts, dict(unexpected6=14, blank=14, unresolved=1, borrowed=5, hidden=8))

    def test_only_matching_frog_helper_covers_borrowed_image(self):
        player = runpy.run_path(str(Path(__file__).with_name('duels.py')))['Player']()
        for i, opponent in enumerate(('jiraiya', 'guy', 'jiraiya')):
            player.draw(f'DRAW {i} 1 1685 16384 -2 -2 0 false'.split())
            helper = 1610 if i < 2 else 16001
            player.layer(f'LAYER {i} 1 {helper} 16312 16312 0'.split(), opponent)
        player.finish_drawing(3)
        self.assertEqual(player.counts, dict(borrowed=3, replacement=1))

    def test_live_damage_repairs(self):
        cases = [('zoro_wano', 623, 'HitDef', '85, 40', '26, 8'),
                 ('zoro_wano', 643, 'HitDef', '85, 40', '26, 8'),
                 ('abyss_rugal', 36001, 'Projectile', '42, 26', '11, 4')]
        for key, state, action, damage, expected in cases:
            script = f"""[Statedef {state}]
[State 0, Continuous]
type = {action}
trigger1 = time%7=0
projhits = 100
damage = {damage}
[State 0, Final]
type = HitDef
trigger1 = time>=241
damage = 17, 10
"""
            result, fixed = self.compile_routes(key, script)
            self.assertEqual(result['repairs'], 1)
            self.assertIn('damage = ' + expected, fixed)
            self.assertIn('damage = 17, 10', fixed)
            self.assertEqual(self.compile_routes('genos', script)[1], script)
            self.assertEqual(self.compile_routes(key, fixed)[1], fixed)

    def test_shunsui_contact_cancel(self):
        for state in (210, 300):
            script = f"""[Statedef {state}]
[State 0, Slash]
type = ChangeState
triggerall = movecontact
trigger1 = ailevel
trigger2 = roundstate = 2 && ailevel > 0 && random < 200
trigger2 = p2bodydist x < 39
value = 200
"""
            _, fixed = self.compile_routes('shunsui', script)
            self.assertEqual(fixed, script.replace('trigger1 = ailevel', 'trigger1 = 0'))
            human = script.replace('trigger1 = ailevel', 'trigger1 = !ailevel')
            self.assertEqual(self.compile_routes('shunsui', human)[1], human)

    def test_finishing_damage_once(self):
        script = """[Statedef 3001]
[State 0, Finish]
type = TargetLifeAdd
triggerall = NumTarget && !target,ishelper
triggerall = time >= 280
trigger1 = TIME%2
value = -420
triggerall = Time = 280
"""
        _, fixed = self.compile_routes('ichigo_fullbring_bankai', script)
        self.assertIn('trigger1 = Time = 280', fixed)
        self.assertIn('persistent = 0', fixed)
        self.assertIn('triggerall = NumTarget && !target,ishelper', fixed)
        normal = script.replace('-420', '-6')
        self.assertEqual(self.compile_routes('ichigo_fullbring_bankai', normal)[1], normal)

    def test_guarded_branch_requires_independent_exit(self):
        script = """[Statedef 200]
[State 200, Hit]
type = HitDef
attr = S,NA
[State 200, Continue]
type = ChangeState
triggerall = movecontact
trigger1 = !AILevel && command = "b"
trigger2 = AILevel > 0 && random < 900
value = 210
[State 200, End]
type = ChangeState
trigger1 = animtime = 0
value = 0
[Statedef 210]
[State 210, Hit]
type = HitDef
attr = S,NA
"""
        _, fixed = self.compile_routes('example', script)
        self.assertIn('MoveHit || !MoveGuarded || Map(bop11_reset) <= 0', fixed)
        self.assertEqual(fixed.count('bop11_reset'), 1)
        self.assertEqual(self.compile_routes('example', fixed)[1], fixed)
        for unsafe in ('time = 3', 'animtime = 0\ntrigger1 = numtarget', 'animtime = 0\ntriggerall = life < 200'):
            changed = script.replace('animtime = 0', unsafe)
            self.assertEqual(self.compile_routes('example', changed)[1], changed)
        forced = script.replace('AILevel > 0', 'NumTarget > 0')
        self.assertEqual(self.compile_routes('example', forced)[1], forced)

    def test_v11_generated_tables_and_calibration(self):
        compiler = runpy.run_path(str(Path(bop['__file__']).with_name('combat_profiles.py')))
        with compiler['CALIBRATION'].open() as stream:
            rows = list(csv.DictReader(stream))
        with (Path(__file__).resolve().parents[2] / 'docs/match-audit.csv').open() as stream:
            roster = {r['Fighter'] for r in csv.DictReader(stream)}
        self.assertEqual(roster, {r['fighter'] for r in rows})
        unique = {(r['fighter'], r['form'], r['state']) for r in rows}
        self.assertEqual(len(unique), len(rows))
        self.assertTrue(all(int(r['attempts']) >= int(r['hits']) + int(r['blocks']) for r in rows))
        folder = self.root / 'genos'
        folder.mkdir()
        (folder / 'genos.def').write_text('[Files]\ncns = fighter.cns\n')
        (folder / 'fighter.cns').write_text('[Statedef 1200]\nanim = 1201\npoweradd = -500\n'
                                            '[State 0]\ntype = HitDef\nattr = S, SA\ndamage = 55, 2\n')
        bop['bop_compile_combat'](self.root, {'genos': {'super': [1200]}}, [folder])
        generated = (self.root / 'bop_data.go').read_text()
        self.assertIn('1200:{1201,500,55,0}', generated)
        self.assertIn('{0,1200}:', generated)
        self.assertNotIn('"kaido":', generated)

    def test_v11_sequence_aggregation(self):
        model = runpy.run_path(str(Path(bop['__file__']).with_name('combat_profiles.py')))
        # The third attempt was interrupted before any active box.
        rows = [[42, -3, 0, 4, 12, 4, 20, 1, 0, 0, 170, 300, 250],
                [33, 40, 1, 6, 15, 8, 26, 0, 1, 0, 5, 300, 0],
                [125, 0, 0, 0, 0, 0, 2, 0, 0, 1, 0, 300, 0]]
        self.assertEqual(model['summarize'](rows), (3, 1, 1, 1, 1, 0, 33, 42, 40, 5, 13, 23, 170, 300, 250))

    def test_command_hook_anchors(self):
        commands = self.root / 'bytecode.go'
        commands.write_text('crun.changeState(v, a, ctrl, ffx)\ncrun.selfState(v, a, r, ctrl, ffx)')
        inputs = self.root / 'input.go'
        inputs.write_text('buttons = sys.aiInput[idx].Buttons()')
        bop['patch_exchange'](self.root)
        self.assertIn('crun == c && r < 0 && bopDeferOpener', commands.read_text())
        self.assertIn('crun == c && bopDeferOpener', commands.read_text())
        self.assertIn('bopFootwork(char, &buttons)', inputs.read_text())
        for script in ('bop_exchange.go', 'bop_duel.go', 'bop_momentum.go', 'bop_profile.go',
                       'bop_learning.go', 'bop_decisions.go'):
            self.assertTrue((self.root / script).is_file())
        self.assertEqual(bop['BOP29_GO'].count('bopResolveDuels(s)'), 1)

    def test_ground_motion_ignores_roster_scale(self):
        for axis in 'xy':
            script = f"""[Statedef -2]
[State 0, VelSet]
type = VelSet
trigger1 = const (size.{axis}scale) != 1
trigger1 = 1
{axis} = 30-random%60
"""
            _, fixed = self.compile_routes('minato_armor_broken', script)
            self.assertIn('triggerall = 0', fixed)
            self.assertEqual(self.compile_routes('minato_armor_broken', fixed)[1], fixed)
            original = script.replace('30-random%60', '2')
            self.assertEqual(self.compile_routes('minato_armor_broken', original)[1], original)

    def test_sand_wave_has_an_exit_when_interrupted(self):
        script = """[Statedef 1202]
[State 0, Sand Wave]
type = ChangeState
trigger1 = time = 200 && numhelper(1211) = 1
value = 1206
ctrl = 1
"""
        _, fixed = self.compile_routes('gaara_kimisei', script)
        self.assertIn('trigger1 = Time >= 200', fixed)
        self.assertIn('value = IfElse(NumHelper(1211) > 0, 1206, 0)', fixed)
        self.assertIn('ctrl = 1', fixed)

    def test_orochi_ordinary_guard_flags(self):
        script = """[Statedef 300]
[State 0, Column]
type = Projectile
trigger1 = Time = 1
;guardflag = MA
damage = 5, 3
"""
        _, fixed = self.compile_routes('orochi_bluerose', script)
        self.assertEqual(fixed, script.replace(';guardflag', 'guardflag'))
        throw = script.replace('Statedef 300', 'Statedef 1300')
        self.assertEqual(self.compile_routes('orochi_bluerose', throw)[1], throw)

    def test_miss_only_recovery(self):
        cases = [('goku_dbs', 25602, 30, 50), ('as_nodt', 3602, 15, 0)]
        for key, state, tick, recovery in cases:
            hit = f"""[Statedef {state}]
[State 0, On hit]
type = ChangeState
trigger1 = MoveHit && Time = {tick}
value = {state+1}
"""
            miss = f"""[State 0, Miss]
type = ChangeState
trigger1 = time = {tick}
value = {state}
"""
            _, fixed = self.compile_routes(key, hit + miss)
            self.assertTrue(fixed.startswith(hit))
            self.assertIn('triggerall = !MoveHit', fixed)
            self.assertIn(f'value = {recovery}\n', fixed)
            self.assertIn('ctrl = 1', fixed)

    def test_neutral_openings_preserve_command_groups(self):
        original = """[Statedef -1]
[State -1, uppercut]
type = ChangeState
triggerall = !AILevel
triggerall = Power >= 700
triggerall = command = "uppercut"
trigger1 = Var(2) = 1
trigger1 = Ctrl
trigger2 = Var(2) = 3
trigger2 = NumHelper(901) = 0
trigger2 = Ctrl
trigger3 = MoveContact && StateNo = 240
value = 310
ctrl = 0
[Statedef -2]
[Statedef 310]
poweradd = -800
[State 310, hit]
type = HitDef
trigger1 = Time = 3
attr = S, SA
[State 310, native combo]
type = ChangeState
trigger1 = MoveHit
value = 310
"""
        report, out = self.compile_routes('test', original)
        self.assertEqual(report['alternatives'], [310])
        self.assertIn('!AILevel || IsHelper || !Ctrl || MoveType != I', out)
        self.assertIn('Map(bop33_safe) > 0', out)
        self.assertEqual(out.split('[Statedef 310]')[1], original.split('[Statedef 310]')[1])
        self.assertEqual(out.count('command = "uppercut"'), 1)
        probe = out.split('BOP8 compare 310]')[1].split('BOP8 use')[0]
        for text in ('Power >= 800', 'trigger1 = Var(2) = 1', 'trigger2 = Var(2) = 3',
                     'trigger2 = NumHelper(901) = 0', 'P2BodyDist X', 'Map(bop8_previous)'):
            self.assertIn(text, probe)
        self.assertNotIn('MoveContact', probe)
        self.assertNotIn('command', probe)

    def test_refuse_ambiguous_cpu_entry(self):
        for gate in ('command = "x" || Power > 500', 'command = "debug"',
                     'command = "x" && (Var(5) := 1)', 'command = "x" && MoveHit'):
            report, out = self.compile_routes('test', f"""[Statedef -1]
[State -1, special]
type = ChangeState
triggerall = {gate}
trigger1 = Ctrl
value = 300
[Statedef -2]
[Statedef 300]
[State 300]
type = HitDef
trigger1 = 1
attr = S, NA
""")
            self.assertEqual(report['alternatives'], [])
            self.assertNotIn('BOP8 compare', out)

    def test_missing_state_redirect_is_pack_local(self):
        script = """[Statedef -1]
[State -1, step]
type = ChangeState
trigger1 = Ctrl
value = 300
[Statedef 30099]
"""
        self.assertIn('value = 30099', self.compile_routes('sagat', script)[1])
        self.assertEqual(self.compile_routes('other', script)[1], script)
        complete = script + '[Statedef 300]\n'
        self.assertEqual(self.compile_routes('sagat', complete)[1], complete)

    def test_adult_toshiro_requires_bankai_and_full_price(self):
        body = """type = ChangeState
triggerall = !var(2)=2
triggerall = power >= 1500
trigger1 = ctrl
value = 190000
"""
        fixed = bop['bop_repair_controller']('toshiro', -2, body, {190000})
        self.assertIn('Var(2) = 1', fixed)
        self.assertIn('Power >= 2000', fixed)
        self.assertEqual(body, bop['bop_repair_controller']('toshiro', -1, body, {190000}))

    def test_neji_hit_sounds_keep_their_form_gate(self):
        for comparison in ('!=', '='):
            script = ('[Statedef 5010]\n[State 0, PlaySnd]\ntype = PlaySnd\n'
                      f'trigger1 var(0) {comparison} 55\ntrigger1 = time = 1\nvalue = 5000,1\n')
            _, out = self.compile_routes('neji_gabrieldra', script)
            self.assertIn(f'trigger1 = var(0) {comparison} 55', out)
            self.assertIn('trigger1 = time = 1', out)

    def test_transformation_meter_probe_is_advisory(self):
        profile = {'form': [800]}
        script = """[Statedef -2]
[State -2, BOP40 eligible form 800]
type = MapSet
triggerall = Power >= 1000-Var(2)*500
triggerall = Var(2) < 2
trigger1 = Ctrl
map = "bop40_eligible_800"
value = (GameTime + 1)
[Statedef 800]
"""
        report, out = self.compile_routes('goku_dbs', script, profile)
        self.assertEqual(report['discounts'], {800: 500})
        self.assertEqual(profile['objectiveCosts'], {800: 1000})
        self.assertEqual(out.count('Power >= 1000-Var(2)*500'), 1)
        self.assertEqual(out.count('Var(2) < 2'), 2)
        self.assertIn('value = Map(bop40_clock)', out)
        ambiguous = script.replace('*500', '*500 || Var(3) = 1')
        self.assertEqual(self.compile_routes('goku_dbs', ambiguous)[1], ambiguous)

    def test_awakening_keeps_native_windup(self):
        body = """
type = ChangeState
triggerall = Var(2) = 0
triggerall = Life < LifeMax / 2
triggerall = Power = 3000
triggerall = command = "s"
trigger1 = StateType != A
trigger1 = Ctrl
value = 550
"""
        profile = dict(form=[], commandFallback=[], catalog=[], expansionTuned=True)
        routes = bop['bop8_forms']('konan_frak20', {550, 552}, {550: [(None, '', body)]}, profile)
        out, count = bop['bop40_rank_block']('[Statedef -2]\n' + ''.join(routes), profile)
        self.assertEqual(count, 1)
        self.assertIn('BOP40 execute form 550', out)
        self.assertIn('BOP40 ready form 550', out)
        self.assertIn('Life < LifeMax / 2', out)
        self.assertIn('Var(2) = 0', out)
        self.assertIn('Power = 3000', out)
        self.assertNotIn('value = 552', out)

    def test_fighter_art_lz5(self):
        decode = bop['fighter_art']()['lz5_pixels']
        # Four short copies, including a recycled two-byte distance.
        raw = bytes([0b111100, 33, 34, 1, 1, 1, 1, 1, 1, 65])
        self.assertEqual(decode(raw, 10), bytes([1, 2]) * 5)
        self.assertEqual(decode(bytes([2, 5, 0, 0, 0, 1]), 12), bytes([5]) * 12)
        for payload in (bytes([1, 2, 0]), bytes([0, 64]), b''):
            with self.assertRaises(ValueError):
                decode(payload, 1)

    def test_fighter_art_roster_and_new_import(self):
        art = bop['fighter_art']()
        folder = self.root / 'engine/src'
        folder.mkdir(parents=True)
        roster = {'m_bison', 'new_character'}
        sample = dict(ink=.28, chroma=.34, accent='#12c4fa')
        stats = {'new_character': dict(art=dict(height=44, sprites=90, sample=sample)),
                 'm_bison': dict(art=dict(height=102, sprites=300, sample=None,
                                          actions={'0': [[0, 0, 36, 2, 102, 72, 105]]}))}
        (self.root / 'roster-status.json').write_text(json.dumps(dict(roster=sorted(roster))))
        report = art['compile_roster'](self.root, roster, stats)
        self.assertFalse(art['verify'](self.root))
        generated = (folder/'bop_sheets_js.go').read_text()
        self.assertNotIn('m_bison', generated)
        self.assertIn('m_bison', json.loads((self.root/'bop-ui/cels/index.json').read_text()))
        self.assertEqual(report['new_character']['accent'], sample['accent'])
        self.assertNotEqual(report['m_bison']['accent'], '#89dfff')
        self.assertGreater(report['m_bison']['grade'][0], report['new_character']['grade'][0])
        with self.assertRaises(ValueError):
            art['compile_roster'](self.root, roster | {'missing'}, stats)
        (folder / 'bop_fighter_profiles_js.go').write_text('')
        with self.assertRaises(ValueError):
            art['verify'](self.root)

    def test_illustrated_stance_coverage_and_rectangles(self):
        art = bop['fighter_art']()
        folder = art['CELS']
        sheets = json.loads((folder/'sheets.json').read_text())
        self.assertEqual(set(sheets), set(json.loads(art['ACCENTS'].read_text())))
        self.assertEqual(len(sheets), len(list(folder.glob('*-0.webp'))))
        for key, actions in sheets.items():
            with self.subTest(key=key):
                rects = actions['0']
                self.assertGreaterEqual(len(rects), 4)
                for action, regions in actions.items():
                    path = folder/f'{key}-{action}.webp'
                    self.assertEqual(len(list(art['sheet_rects'](path, regions))), len(regions))
        with self.assertRaises(ValueError):
            list(art['sheet_rects'](path, [[0, 0, 5000, 1]]))

    def test_sheet_anchors_and_air_order(self):
        art = bop['fighter_art']()
        a, b = (200, 2), (200, 1)
        sizes = {a: (1790, 742), b: (80, 79)}
        boxes = {a: (250, 347, 325, 427)}
        actions = art['pose_anchors']([a, b, a], sizes, boxes)
        self.assertEqual(actions, [[200, 2, 287.5, 347, 80, 1790, 742],
                                        [200, 1, 40, 0, 79, 80, 79]])
        air = '[Begin Action 000]\n200,2,0,0,5\n200,2,0,0,5\n[Begin Action 200]\n200,1,0,0,2'
        poses = art['air_actions'](air)
        self.assertEqual(poses, {'0': [a], '200': [b]})
        self.assertFalse(art['coverage'](poses, sizes, {'0': []})['ready'])
        self.assertTrue(art['coverage'](poses, sizes, poses)['ready'])
        sizes[(8000, 12)] = (200, 200)
        self.assertFalse(art['coverage'](poses, sizes, poses)['ready'])

    def test_entire_roster_shares_one_standing_height(self):
        self.assertEqual(bop['BOP_REFERENCE_HEIGHT'], 76)
        roster = {'chopper_mikel', 'kaido', 'm_bison', 'vegeta', 'luffy'}
        scales = {key: dict(target=76, after=76) for key in roster}
        verify = bop['bop_verify_heights']
        verify(roster, scales)
        with self.assertRaisesRegex(ValueError, 'Missing standing'):
            verify(roster | {'newcomer'}, scales)
        for key, target, actual in [('chopper_mikel', 72.16, 72.16), ('kaido', 76, 77.5)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                verify(roster, {**scales, key: dict(target=target, after=actual)})

    def test_idle_weapons_do_not_trigger_wide_camera_hold(self):
        director = bop['bop_standing_camera'](bop['BOP29_GO'])
        skip = 'if c==root && c.ss.no==0 && c.animNo==0 {continue}'
        self.assertLess(director.index(skip), director.index('largest=Max(largest'))
        self.assertIn('all.add(', bop['BOP42_CAMERA'])

    def test_weapon_landmarks_and_air_breathing(self):
        frames = list(bop['bop_idle_frames'](
            '2,0,0,0,3,,,1,0.95\n2,1,0,0,3,,,1,-1.05\n2,2,0,0,3,,,,'))
        self.assertEqual([f[2] for f in frames], [.95, 1.05, 1])
        height = bop['bop_standing_height']
        self.assertEqual(height('nnoitra', frames, [129, 127, 128]), 78)
        self.assertEqual(height('other', frames, [129, 127, 128]), 128)
        self.assertAlmostEqual(height('other', frames[:1], [100]), 95)
        with self.assertRaisesRegex(ValueError, 'review standing'):
            height('nnoitra', frames, [100, 100, 100])
        with self.assertRaises(ValueError):
            list(bop['bop_idle_frames']('2,0,0,0,3,,,1,nan'))

    def test_non_idle_art_requires_distinct_drawings(self):
        art = bop['fighter_art']()
        sizes = {(0, 1): (41, 65), (200, 12): (40, 60)}
        air = '[Begin Action 0]\n0,1,0,0,4\n[Begin Action 200]\n200,12,0,0,3'
        with self.assertRaisesRegex(ValueError, 'action 200'):
            art['measure_actions']('luffy', air, sizes, {}, lambda _: None)

    def test_mihawk_cooldown_follows_the_selected_special(self):
        guard = bop['bop_academy_cooldowns']
        choice = 'trigger7 = var(54) := cond(var(2), 1500, 1600)\r\n'
        known = 'trigger2 = var(54) := 1400\r\n'
        other = 'trigger9 = var(54) := 9000\r\n'
        result = guard('mihawk', {1400, 1500, 1600}, choice + known + other)
        self.assertIn('trigger7 = !AILevel || !Ctrl || MoveType != I', result)
        self.assertIn('Cond(var(2), Map(bop30_cd_1500), Map(bop30_cd_1600)) <= 0\n' + choice, result)
        self.assertIn('Map(bop30_cd_1400) <= 0\n' + known, result)
        self.assertNotIn('bop30_cd_9000', result)
        self.assertTrue(result.endswith(other))
        self.assertEqual(guard('rayleigh', {1400}, choice), choice)

    def test_scaled_entei_targets_the_release_position(self):
        original = 'type = VelSet\ntrigger1 = time = 0\nx = 7\ny = 5\n'
        repair = bop['bop_match_controller']
        aimed = repair('ace', 3260, '', original, 'velset', [])
        self.assertIn('P2Dist X / Max(1.0, Ceil((-10.0 - Pos Y) / 5.0))', aimed)
        self.assertIn('trigger1 = time = 0', aimed)
        self.assertEqual(bop['_bop25_field'](aimed, 'y'), '5')
        self.assertEqual(repair('ace', 3250, '', original, 'velset', []), original)
        self.assertEqual(repair('other', 3260, '', original, 'velset', []), original)

    def test_haki_airborne_victim_has_descent(self):
        hit = 'type = ChangeAnim\ntrigger1 = pos y < 0\nvalue = 5030+var(10)\nelem = 1\n'
        repair = bop['bop_match_controller']
        fixed = repair('jinbei_pintax', 990, '', hit, 'changeanim', [])
        self.assertTrue(fixed.startswith(hit))
        self.assertIn('trigger1 = Time = 0 && Pos Y < 0', fixed)
        self.assertEqual(bop['_bop25_field'](fixed, 'y'), '4')
        self.assertEqual(repair('jinbei_wano', 990, '', hit, 'changeanim', []), hit)
        ground = hit.replace('5030', '5300')
        self.assertEqual(repair('jinbei_pintax', 990, '', ground, 'changeanim', []), ground)

    def test_draw_scale_and_camera_exceptions(self):
        stable = bop['bop_stable_scale']
        for period in ('50', '50.0'):
            body = f'trigger1 = time <= 5\nscale = .95, 1.05 - (sin((time/ {period}) * (pi / 2)) * 0.0125)\n'
            self.assertIn('scale = 1, 1', stable('rayleigh', 5000, body))
        hit = 'triggerall = StateNo = 5000\nscale = ((const(size.xscale) * 1.475)), ((const(size.yscale) * 1.475))\n'
        self.assertIn('scale = 1, 1', stable('kaguya_babydesu', -1, hit))
        self.assertEqual(stable('other', 3000, hit), hit)
        self.assertIn('scale = 1, 1', stable('sengoku', -3, 'scale = .92,.92\n'))
        for form in ('0.65,0.65', '1.56,1.56', '2.5,2.5'):
            body = f'scale = {form}\n'
            self.assertEqual(stable('sengoku', -3, body), body)
        self.assertIn('!c.csf(CSF_movecamera_y)', bop['BOP42_CAMERA'])
        self.assertIn('if root.csf(CSF_movecamera_y)', bop['bop_standing_camera'](bop['BOP29_GO']))

    def test_extreme_shakes_and_danger_flash(self):
        limit = bop['bop_limit_quake']
        shake = 'type = EnvShake\ntrigger1 = time = 170\ntime = 170\nfreq = 917\nampl = -40\n'
        result = limit(shake)
        self.assertIn('trigger1 = time = 170', result)
        self.assertIn('time = 32\nfreq = 120\nampl = -9', result)
        self.assertEqual(limit(result), result)
        normal = shake.replace('-40', '-6')
        self.assertEqual(limit(normal), normal)
        flash = 'type = PalFX\ntriggerall = life < lifemax / 2.5\n'
        repair = bop['bop_match_controller']
        self.assertIn('type = Null', repair('mihawk', -2, '[state > danger mode]', flash, 'palfx', []))
        self.assertEqual(repair('mihawk', -2, '[state > armor]', flash, 'palfx', []), flash)

    def test_whitebeard_paid_selector_and_followups(self):
        gate = bop['bop_whitebeard_entry']
        choice = 'ifelse(random >550,1200,1300)'
        body = f'type = ChangeState\ntrigger1 = Ctrl\nvalue = {choice}\n'
        guarded = gate('whitebeard', body, choice)
        self.assertEqual(guarded.count(choice), 1)
        for term in ('Power >= 1000', 'bop30_cd_1200', 'bop30_cd_1300', 'bop_burst_until'):
            self.assertIn(term, guarded)
        profile = {'super': [3100], 'special': [1290]}
        for state in ('3100', '1290'):
            gated = gate('whitebeard', body.replace(choice, state), state, profile)
            self.assertIn('!AILevel || IsHelper', gated)
            self.assertIn('MoveType = A && MoveContact', gated)
            self.assertIn('Map(bop40_clock) >= Map(bop_burst_until)', gated)

    def test_safe_meter_routes_keep_form_art_and_native_charges(self):
        charge = bop['bop_add_charge']
        for key in ('ace', 'kuma', 'law', 'shanks', 'ben_ultimate_alien', 'genos'):
            folder = self.root/key
            folder.mkdir()
            script = folder/'main.cns'
            original = '[Statedef -2]\n'
            script.write_text(original)
            profile = {'charge': []}
            clones = []
            charge(folder, [script], profile, clones)
            charge(folder, [script], profile, clones)
            self.assertEqual(len(clones), 1)
            self.assertIn('AILevel > 0', clones[0])
            self.assertIn('P2MoveType != A', clones[0])
            if key == 'genos':
                self.assertEqual(profile['charge'], [115])
                self.assertEqual(script.read_text(), original)
            else:
                self.assertIn('anim = ' + bop['BOP_CHARGE_IDLE'][key], script.read_text())
                self.assertIn('P2BodyDist X < 40', script.read_text())
        exit_route = bop['bop_genos_charge'](115, '', 'type = ChangeState\n', '116')
        self.assertIn('Time >= 150', exit_route)
        self.assertIn('value = 116', exit_route)

    def test_neji_native_body_bindings(self):
        folder = bop['fighter_art']()['MOTION']/'neji_gabrieldra'
        atlas = json.loads((folder/'atlas.json').read_text())
        rows = list(bop['fighter_art']()['motion_rows'](atlas))
        self.check_motion_pages(folder, atlas['pages'], rows)
        self.assertEqual(len(rows), 202)
        self.assertEqual(len({tuple(r[8:]) for r in rows}), 137)
        geometry = json.dumps([r[:8] for r in rows], separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(geometry).hexdigest(), 'fc31f11c16ac50bf1cbf39c58c2a754b74d1d4cb7050dc0108320a3963c9da17')
        self.assertLess(sum(page.stat().st_size for page in folder.glob('*.webp')), 2 * 1024**2)

    def test_naruto_repairs_are_scoped_to_missing_targets(self):
        source = """[Statedef 39001]
type = S
[Statedef 39501]
type = S
[State 0, End]
type = ChangeState
trigger1 = power = 3000
value = 33000
[Statedef 39086]
anim = 39086
"""
        repair = bop['bop_repair_scripts']
        self.script.write_text(source)
        repair('kakashi', [self.script], '[Begin Action 39081]')
        result = self.script.read_text()
        self.assertIn('value = 39001', result)
        self.assertIn('anim = 39081', result)
        self.assertIn('trigger1 = power = 3000', result)
        native = source + '[Statedef 33000]\ntype = S\n'
        self.script.write_text(native)
        repair('kakashi', [self.script], '[Begin Action 39086]')
        self.assertEqual(self.script.read_text(), native)

    def test_naruto_visual_helper_is_bounded(self):
        self.script.write_text('[Statedef 2207]\n[State 0, Rocks]\ntype = Helper\ntrigger1 = !Time\nstateno = 6082\n')
        repair = bop['bop_repair_scripts']
        repair('goruto', [self.script], '')
        self.assertNotIn('[Statedef 6082]', self.script.read_text())
        for _ in range(2):
            repair('goruto', [self.script], '[Begin Action 6082]')
        result = self.script.read_text()
        self.assertEqual(1, result.count('[Statedef 6082]'))
        self.assertIn('anim = 6082', result)
        self.assertIn('type = DestroySelf', result)
        self.assertNotIn('HitDef', result)

    def test_naruto_sage_summon_and_throw(self):
        repair = bop['bop_repair_controller']
        summon = 'type = ChangeState\ntriggerall = var(2) = 1\ntrigger1 = power >= 1000\nvalue = 29900\n'
        self.assertEqual(repair('naruto', -2, summon, {25900, 29300}), summon.replace('29900', '25900'))
        self.assertEqual(repair('naruto_hokage', -2, summon, {25900}), summon)
        throw = 'type = HitDef\ntrigger1 = animelem = 1\np2stateno = 105054\ndamage = 25\n'
        self.assertEqual(repair('rock_lee', 3106, throw, {105053}), throw.replace('105054', '105053'))
        self.assertEqual(repair('rock_lee', 3106, throw, {105053, 105054}), throw)

    def test_naruto_optional_targets_and_costumes(self):
        adjust = bop['bop_repair_controller']
        for kind in ('Helper', 'HitOverride'):
            body = f'type = {kind}\ntrigger1 = Time = 0\nstateno = 9000\n'
            guarded = adjust('goruto', 1100, body, set())
            self.assertIn('triggerall = SelfStateNoExist(9000)', guarded)
            self.assertEqual(adjust('goruto', 1100, body, {9000}), body)
        define = bop['bop_repair_definition']
        dash = 'anim = 102+var(11)\n'
        self.assertIn('Cond(SelfAnimExist(102+var(11)), 102+var(11), 110)',
                      define('kabuto_cloak_g6', 65, dash, {110, 2102}))
        self.assertEqual(define('kabuto_cloak_g6', 65, dash, {2102}), dash)

    def test_naruto_separates_overlapping_helpers(self):
        path = self.root / 'Specials.cns'
        path.write_text("""[Statedef 1280]
type = A
anim = 9999
[Statedef 1259]
[State 0, Raikiri]
type = Helper
id = 1280
trigger1 = Time = 0
stateno = 1280
[Statedef 1280]
type = S
anim = 7056
[Statedef 1901]
[State 0, P2]
type = Helper
id = 1280
trigger1 = Time = 0
stateno = 1280
""")
        bop['bop_repair_scripts']('kakashi', [path], '[Begin Action 7056]')
        script = path.read_text()
        self.assertIn('[Statedef 751280]\ntype = S\nanim = 7056', script)
        self.assertIn('stateno = 751280', script.split('[Statedef 1901]')[0])
        self.assertIn('stateno = 1280', script.split('[Statedef 1901]')[1])
        self.assertEqual(2, script.count('id = 1280'))

    def test_naruto_timers_and_expired_helpers(self):
        define = bop['bop_repair_definition']
        self.assertIn('anim = -2', define('sasuke_fms', 9999, 'type = U\n', set()))
        drawable = 'type = A\nanim = 450\n'
        self.assertEqual(drawable, define('sasuke_fms', 9999, drawable, {450}))
        self.assertIn('type = DestroySelf', define('boruto_sage', 3525, drawable, {450}))
        end = 'type = ChangeState\ntrigger1 = movecontact\nvalue = 102\n'
        result = bop['bop_repair_controller']('minato', 2416, end, {0, 50})
        self.assertIn('type = DestroySelf', result)
        self.assertIn('triggerall = !IsHelper', result)
        self.assertEqual(result.count('trigger1 = movecontact'), 2)

    def test_naruto_motion_coverage(self):
        self.assertEqual(len(bop['BOP_NARUTO_KEYS']), 56)
        self.check_motion_coverage('naruto', bop['BOP_NARUTO_KEYS'],
                                   'e06b9164d85cec590573059dce20289b058b59cae20d39bfc3182b5fb9cc6fb9')

    def test_bleach_routes_follow_installed_form(self):
        repair = bop['bop_repair_controller']
        for key, state, old, new in (
                ('ichigo', -2, 470, 450), ('ichigo', -2, 640, 650), ('mayuri', -2, 220, 300),
                ('tenjiro', 600, 610, 640), ('merged_zangetsu', 600, 17610, 610),
                ('zangetsu_kuro_v2', 50600, 17610, 50610), ('toshiro', 2070, 1620, 11620)):
            with self.subTest(key=key, state=state, old=old):
                body = f'type = ChangeState\ntrigger1 = MoveContact\nvalue = {old}\n'
                self.assertEqual(repair(key, state, body, {new}), body.replace(str(old), str(new)))
                self.assertEqual(repair(key, state, body, {new, old}), body)
        optional = 'type = ChangeState\ntrigger1 = var(46) = 1\nvalue = 104000\n'
        gated = repair('shunsui', -2, optional, set())
        self.assertIn('triggerall = SelfStateNoExist(104000)', gated)
        self.assertEqual(repair('shunsui', -2, gated, set()), gated)

    def test_bleach_throw_release_and_ice(self):
        repair = bop['bop_repair_controller']
        hit = 'type = HitDef\ntrigger1 = !time\ndamage = 13,2\np2stateno = 723\n'
        self.assertEqual(repair('toshiro', 13721, hit, {13723}), hit.replace('723', '13723'))
        release = 'type = ChangeState\ntrigger1 = p2stateno = 3507\nvalue = 8001\n'
        body = repair('nnoitra', 8100, release, {5050})
        self.assertIn('type = SelfState', body)
        self.assertIn('value = 5050', body)
        effect = 'type = Explod\nid = 7045\nremovetime = -1\n'
        self.assertIn('removeonchangestate = 1', repair('nnoitra', 3506, effect, set()))
        self.assertEqual(repair('nnoitra', 3507, effect, set()), effect)

    def test_bleach_illustrations_keep_distinct_poses(self):
        root = bop['fighter_art']()['MOTION']
        for key, group, numbers in (
                ('merged_zangetsu', 201, range(4, 11)),
                ('zangetsu_kuro_v2', 50201, range(3, 13)),
                ('yoruichi_tybw_mounir', 1, range(52, 64))):
            frames = json.loads((root / key / 'atlas.json').read_text())['frames']
            poses = {tuple(r[8:]) for r in frames if r[0] == group and r[1] in numbers}
            self.assertEqual(len(poses), len(numbers), key)

    def test_bleach_portraits_and_wall_fx(self):
        define = bop['bop_repair_definition']
        for key, states in bop['BOP_PORTRAITS'].items():
            for number in states:
                body = define(key, number, 'type = S\n', set())
                self.assertIn('anim = -2', body)
                self.assertIn('triggerall = IsHelper', body)
                self.assertIn('type = DestroySelf', body)
        path = self.root / 'Aizen.cns'
        path.write_text("""[Statedef 460]
type = S
anim = 460
[Statedef 460]
type = S
anim = 9999
[Statedef -3]
[State 0, Wall]
type = Helper
trigger1 = movehit
id = 460
stateno = 460
""")
        bop['bop_repair_scripts']('aizen_akashi', [path], '[Begin Action 460]')
        result = path.read_text()
        self.assertEqual(result.count('[Statedef 460]'), 1)
        self.assertIn('[Statedef 750460]', result)
        self.assertIn('id = 460\nstateno = 750460', result)

    def test_bleach_motion_coverage(self):
        keys = bop['BOP_BLEACH_KEYS']
        self.assertEqual(len(keys), 43)
        self.assertLessEqual(bop['BOP_BLEACH_FORMS'].keys() | bop['BOP_BLEACH_CHARGE'].keys(), keys)
        self.check_motion_coverage('bleach', keys,
                                   'c6a6a08326c0d90a2d58c63d0a3159f05dc3379c7a429dc9e52da9e6ad02f277')

    def test_dragon_ball_motion_coverage(self):
        keys = bop['BOP_DRAGON_KEYS']
        self.assertEqual(len(keys), 30)
        self.assertLessEqual(bop['BOP_DB_KEYS'], keys)
        self.check_motion_coverage('dragon-ball', keys,
                                   'f098832f00fb9eaecb7b213f14ef02b7033247ec76c7deabdf2012a1d3d479d9')

    def test_remaining_motion_coverage(self):
        keys = bop['BOP_REMAINING_KEYS']
        self.assertEqual(len(keys), 30)
        self.check_motion_coverage('remaining', keys,
                                   '5251a49937afbbdbc748bfa97c24d10651891da3538a2c6d461ef37322d27458')

    def test_genos_padded_frames(self):
        # Isolated marks several thousand pixels below the fighter must not
        # stretch the illustration. Keep the canvas for the engine's origin.
        path = bop['fighter_art']()['MOTION'] / 'genos' / 'atlas.json'
        frames = json.loads(path.read_text())['frames']
        padded = [row for row in frames if max(row[2:4]) >= 500]
        self.assertEqual(len(padded), 24)
        for frame in padded:
            self.assertLessEqual(max(frame[6:8]), 74, frame[:2])
        walk = next(row for row in padded if row[:2] == [20, 0])
        self.assertEqual(walk[2:8], [444, 3280, 426, 0, 18, 67])

    def test_roster_has_motion_art(self):
        docs = Path(__file__).resolve().parents[2] / 'docs'
        with (docs / 'match-audit.csv').open(encoding='utf-8', newline='') as source:
            roster = {row['Fighter'] for row in csv.DictReader(source)}
        pages = bop['fighter_art']()['MOTION'].glob('*/atlas.json')
        self.assertEqual({page.parent.name for page in pages}, roster)

    def test_dragon_ball_routes(self):
        repair = bop['bop_repair_controller']
        field = bop['_bop25_field']
        for key, routes in bop['BOP_REPAIR_ROUTES'].items():
            if key not in bop['BOP_DRAGON_KEYS']:
                continue
            for (state, old), new in routes.items():
                body = f'type = ChangeState\ntrigger1 = MoveContact\nvalue = {old}\n'
                fixed = repair(key, state, body, {new})
                self.assertEqual(field(fixed, 'value'), str(new))
                self.assertEqual(field(fixed, 'trigger1'), 'MoveContact')
                self.assertEqual(repair(key, state, body, {old, new}), body)

    def test_dragon_ball_missing_specials(self):
        specials = bop['bop_buu_specials']
        actions = {605, 1000, 1650, 1660, 1800, 1850}
        self.assertEqual(set(dict(specials(set(), actions))), {1600, 1700, 1800})
        self.assertEqual(set(dict(specials({1700}, actions - {1850}))), {1600})
        self.assertFalse(dict(specials(set(), set())))

    def test_vegito_aerial_combo(self):
        fix = bop['bop_vegito_actions']
        air = ('; C - 1\n[Begin Action 12650]\n12200,581, 0,0, 3\n'
               '; A + B (Aire) - Combo\n[Begin Action 12650]\n12200,518, 0,0, 3\n')
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'vegito.air'
            path.write_text(air)
            corrected = fix(path, air)
            self.assertIn('[Begin Action 12650]\n12200,581', corrected)
            self.assertIn('[Begin Action 12670]\n12200,518', corrected)
            self.assertEqual(fix(path, corrected), corrected)
            self.assertEqual(path.read_text(), corrected)

    def test_art_preserves_input_profiles(self):
        use = bop['bop_uses_short_rolls']
        for key in bop['BOP_BLEACH_KEYS'] | bop['BOP_DRAGON_KEYS'] | bop['BOP_REMAINING_KEYS'] | {'luffy'}:
            self.assertFalse(use(key), key)
        for key in ('naruto', 'zoro'):
            self.assertTrue(use(key), key)

    def check_motion_coverage(self, universe, keys, expected_geometry):
        art = bop['fighter_art']()
        docs = Path(__file__).resolve().parents[2] / 'docs'
        with (docs / f'{universe}-motion.csv').open(encoding='utf-8', newline='') as source:
            inventory = list(csv.DictReader(source))
        self.assertEqual(len(inventory), len(keys))
        self.assertEqual(len({row['Fighter'] for row in inventory}), len(inventory))
        with (docs / 'match-audit.csv').open(encoding='utf-8', newline='') as source:
            matches = {row['Fighter']: row for row in csv.DictReader(source)}
        gaps = {}
        with (docs / f'{universe}-motion-gaps.csv').open(encoding='utf-8', newline='') as source:
            for gap in csv.DictReader(source):
                pairs = gaps.setdefault(gap['Fighter'], set())
                group = int(gap['Sprite group'])
                pairs.update((group, int(n)) for n in gap['Absent numbers'].split())
        self.assertLessEqual(gaps.keys(), {row['Fighter'] for row in inventory})
        self.assertEqual({row['Fighter'] for row in inventory}, keys)
        geometry = []
        for row in inventory:
            key = row['Fighter']
            with self.subTest(fighter=key):
                folder = art['MOTION'] / key
                atlas = json.loads((folder / 'atlas.json').read_text())
                frames = list(art['motion_rows'](atlas))
                for field in ('AIR actions', 'Referenced sprite IDs', 'Motion atlas IDs', 'Actions using atlas'):
                    self.assertEqual(row[field], matches[key][field])
                if key == 'kakashi':
                    guardian = {r[1] for r in frames if r[0] == 3000}
                    self.assertEqual(guardian, set(range(18)) | {19, 22, 23, 24})
                absent = gaps.get(key, set())
                self.assertEqual(len(absent), int(row['Absent source IDs']))
                self.assertTrue(absent.isdisjoint(tuple(frame[:2]) for frame in frames))
                self.assertEqual(len(frames), int(row['Motion atlas IDs']))
                self.assertEqual(len({tuple(r[8:]) for r in frames}), int(row['Distinct drawings']))
                self.assertEqual(len(atlas['pages']), int(row['Pages']))
                self.assertEqual(len(frames) - int(row['Outside AIR']) + int(row['Native IDs'])
                                 + int(row['Absent source IDs']), int(row['Referenced sprite IDs']))
                self.assertLessEqual(int(row['Actions using atlas']), int(row['AIR actions']))
                size = sum(page.stat().st_size for page in folder.glob('*.webp'))
                self.assertEqual(size, int(row['WebP bytes']))
                self.assertLess(size, 16 * 1024**2)
                self.check_motion_pages(folder, atlas['pages'], frames)
                geometry.append([key, atlas['sff'], [r[:8] for r in frames]])
        # Protect the source archives, sprite IDs, canvas sizes and attachment offsets
        # while allowing an artist to repack or refine any texture page.
        data = json.dumps(geometry, separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(data).hexdigest(), expected_geometry)

    def test_whitebeard_neutral_choices(self):
        gate = bop['bop_whitebeard_entry']
        body = 'type = ChangeState\ntriggerall = AILevel > 0\ntrigger1 = Ctrl\nvalue = 240\n'
        for key, reach in [('whitebeard', 60), ('whitebeard_prime', 48)]:
            guarded = gate(key, body, '240')
            self.assertIn('!AILevel || IsHelper || !Ctrl || MoveType != I', guarded)
            self.assertIn('Map(bop_last_basic) != 240', guarded)
            self.assertIn('Map(bop40_clock) >= Map(bop_basic_until)', guarded)
            self.assertEqual('P2BodyDist X < 45' in guarded, key == 'whitebeard_prime')
            run = body.replace('Ctrl', 'Ctrl && p2bodydist x > 100').replace('240', '100')
            self.assertIn(f'P2BodyDist X >= {reach}', gate(key, run, '100'))
            self.assertEqual(gate(key, run, '500'), run)
            human = run.replace('AILevel > 0', 'command = "FF"')
            self.assertEqual(gate(key, human, '100'), human)

    def test_command_boundaries_include_the_final_unterminated_command(self):
        first = '  [CoMmAnD] ; heading\r\nname = "one"\r\ncommand = ~D,DF,F,a\r\n'
        other = '\t[Remap]\r\na = b\r\n; [Command]\r\n'
        last = '[Command]\nname = "two"\ncommand = ~D,DB,b'
        text = first + other + last
        self.assertEqual(list(bop['bop_command_sections'](text)), [
            (len(first), first.partition('\n')[2]),
            (len(text), last.partition('\n')[2]),
        ])
        self.script.write_bytes(text.encode('latin1'))
        self.assertEqual(bop['bop_short_rolls'](self.script), 2)
        result = self.script.read_bytes()
        self.assertTrue(result.startswith(text.encode('latin1')))
        self.assertIn(b'command = ~D,F,a', result)
        self.assertIn(b'command = ~D,B,b', result)

    def test_touch_rolls_preserve_commands_and_do_not_shadow_other_moves(self):
        def command(name, motion):
            return f'[Command]\nname = "{name}"\ncommand = {motion}\ntime = 18\n'
        originals = (command('slash', '~D,DF,F,a') + command('counter', 'D,F,a') +
                     command('wave', '~D,DB,b+c') + command('wave', '~D,DB,B,b+c') +
                     command('upper', 'D,DF,F,c') + command('double', '~D,DF,F,D,DF,F,b') +
                     command('left', '~D,DB,x') + command('other', '~D,DB,B,x'))
        state = '[Statedef -1]\n[State -1, Slash]\ntype = ChangeState\nvalue = 200\n'
        self.script.write_text(originals + state)
        add = bop['bop_short_rolls']
        self.assertEqual(add(self.script), 2)
        result = self.script.read_text()
        self.assertTrue(result.startswith(originals))
        self.assertTrue(result.endswith(state))
        self.assertNotIn('command = ~D,F+a', result)
        self.assertIn('command = ~D,B,b+c', result)
        self.assertIn('command = ~D,F,c', result)
        self.assertNotIn('command = ~D,F,a', result)
        self.assertNotIn('command = ~D,B+x', result)
        self.assertNotIn('command = ~D,F,b', result)
        self.assertEqual(add(self.script), 0)
        self.assertEqual(self.script.read_text(), result)

    def test_luffy_motion_assets(self):
        art = bop['fighter_art']()
        atlas = json.loads((art['MOTION']/'luffy/atlas.json').read_text())
        (self.root/'engine/src').mkdir(parents=True)
        folder = self.root/'bop-ui/cels'
        folder.mkdir(parents=True)
        report = {'luffy': dict(sourceDigest='different archive')}
        art['compile_motion'](self.root, report)
        self.assertEqual(json.loads((folder/'motion.json').read_text()), {})
        report['luffy']['sourceDigest'] = atlas['sff']
        art['compile_motion'](self.root, report)
        self.assertEqual(report['luffy']['motion']['sprites'], 1876)
        catalog = json.loads((folder/'motion.json').read_text())
        self.assertTrue(all((folder/name).is_file() for name in catalog['luffy']))
        self.assertEqual(art['verify_motion'](self.root, report), 1)
        (folder/'motion.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Motion catalog.*luffy'):
            art['verify_motion'](self.root, report)
        poses = {(row[0], row[1]) for row in atlas['frames']}
        for pose in ((0, 1), (200, 12), (5300, 3), (0, 706), (0, 1689)):
            self.assertIn(pose, poses)

    def test_luffy_illustrations_preserve_combat_geometry(self):
        from PIL import Image
        folder = bop['fighter_art']()['MOTION'] / 'luffy'
        atlas = json.loads((folder / 'atlas.json').read_text())
        # Pin only sprite IDs, source dimensions and visible bounds from the
        # Egghead archive. Texture locations can change on every repack.
        geometry = sorted(row[:8] for row in atlas['frames'])
        encoded = json.dumps(geometry, separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         '1af387191b6b634fb4f1865c68835b28a71d50da61eb2d749870464d83315c69')
        # Ordered alpha masks catch a valid but wrong drawing (such as a foot
        # closing the grab) without tying a pose to a page or lossy RGB values.
        reviewed = [
            ('Giant Hand, fist, Sky Fury sandal', 0, 1762, 1764, 'f2c1b17c908f65cc12a4'),
            ('Giant Head', 0, 1753, 1757, 'ab284c84407ccd8b8cf6'),
            ('Gigant Stomp', 0, 1558, 1565, 'b970dbb5313e372abdf6'),
            ('Bajrang Gun reach', 0, 1652, 1655, '6389702bf44cdbda51c5'),
            ('Gear 5 flurry', 0, 1749, 1752, 'f4452f0656dfb4b3447d'),
            ('Gear 5 cloud', 0, 1721, 1725, '53874e5aacbc4a76a45b'),
            ('Gear 5 spin', 0, 1686, 1688, '43374ec7f8eab95cd1ca'),
            ('Stretch attacks', 200, 451, 468, 'd5a51a47b474b34e9fa0'),
            ('Gear 4 reach', 300, 162, 165, '1e0e6feda2d5b7f16216'),
            ('TankMan armor, cannon, compression and roll', 0, 1842, 1846, 'c932302be4859dfdfad5'),
            ('TankMan inflation', 0, 2297, 2302, '27d79cb296c968facc0c'),
        ]
        tracked = {(group, n) for _, group, start, end, _ in reviewed for n in range(start, end+1)}
        silhouettes = {}
        for index, size in enumerate(atlas['pages']):
            with Image.open(folder / f'{index}.webp') as image:
                self.assertEqual(list(image.size), size)
                alpha = image.getchannel('A')
                for group, number, *_, page, x, y, w, h in atlas['frames']:
                    if index == page:
                        crop = alpha.crop((x, y, x+w, y+h))
                        self.assertIsNotNone(crop.getbbox(), f'Empty sprite {group},{number}')
                        if (group, number) in tracked:
                            silhouettes[group, number] = crop.tobytes()

        for move, group, start, end, expected in reviewed:
            masks = (silhouettes[group, i] for i in range(start, end+1))
            self.assertEqual(hashlib.sha256(b''.join(masks)).hexdigest()[:20], expected, move)

    def test_luffy_rolls_and_overlapping_buttons(self):
        command = self.root / 'Luffy Egg Head.cmd'
        motions = [('Nightmare', 'F', 'x', 1)]
        for button in 'abcyz':
            for direction in 'FB':
                motions.append((direction + button, direction, button, 15))
        original = ''.join(
            f'[Command]\nname = "{name}"\ncommand = ~D,D{direction},{direction},{button}\ntime = {time}\n\n'
            for name, direction, button, time in motions)
        original += '[Statedef -1]\n'
        for state, name in [(900, 'BoundMan'), (66300, 'x'), (66315, 'BoundMan'),
                            (66345, 'SnakeMan'), (70319, 'z'), (71150, 'Ba')]:
            original += (f'[State -1]\ntype = ChangeState\nvalue = {state}\n'
                         f'triggerall = command = "{name}"\n')
            if state == 70319:
                original += 'triggerall = p2dist x >= 175\n'
            original += 'triggerall = power >= 1000\ntrigger1 = ctrl\n'
        command.write_bytes(original.replace('\n', '\r\n').encode())
        repair = bop['luffy_commands']
        repair(command)
        fixed = command.read_text()
        repair(command)
        self.assertEqual(fixed, command.read_text())
        for _, direction, button, _ in motions:
            self.assertIn(f'~D,D{direction},{direction},{button}\ntime = 15', fixed)
            self.assertIn(f'~D,{direction},{button}\ntime = 10', fixed)
        bodies = {bop['_bop25_field'](body, 'value'): body
                  for _, _, _, kind, _, body in bop['_bop25_blocks'](fixed) if kind == 'state'}
        for state in ('900', '66300'):
            self.assertIn('command != "Nightmare"', bodies[state])
        self.assertIn('command != "holddown"', bodies['900'])
        self.assertIn('command = "Nightmare"', bodies['66315'])
        self.assertIn('command != "Sword MAX" && command != "Jet Python Left Arm"', bodies['66345'])
        self.assertIn('statetype = A || p2dist x >= 175', bodies['70319'])
        self.assertTrue(fixed.endswith(original[original.rindex('[State -1]'):]))

    def test_luffy_tankman_routes_and_recovery(self):
        refs = dict(cmd='Luffy Egg Head.cmd', cns='Luffy Egg Head.cns', anim='Luffy Egg Head.air')
        player, main, air = (self.root / name for name in refs.values())
        cpu = self.root / 'IA.cns'
        files = [main, player, cpu]
        disabled = 'triggerall = 0 ; BOP: missing target state '
        for path, gate in ((player, 'command = "holddown"'), (cpu, 'ailevel > 0')):
            path.write_text(f'[State -1]\ntype = ChangeState\n{disabled}13600\n'
                            f'triggerall = power >= 1000\ntriggerall = {gate}\n'
                            f'trigger1 = ctrl\nvalue = 13600\n[State -1]\n{disabled}4075\n')
        poses = [(9900, 2302), (11400, 1845), (11401, 1845), (11402, 1842),
                 (11403, 1842), (13100, 1846), (21500, 1843)]
        actions = ''.join(f'[Begin Action {n}]\n0,{sprite},0,0,1\n' for n, sprite in poses)
        install = bop['install_tankman']
        main.write_text('[Statedef 0]\n')
        air.write_text(actions.replace('0,1846', '0,1'))
        with self.assertRaisesRegex(ValueError, '13100'):
            install(self.root, refs, files)
        self.assertIn(disabled + '13600', player.read_text())
        air.write_text(actions)
        install(self.root, refs, files)
        for path in (player, cpu):
            text = path.read_text()
            self.assertNotIn(disabled + '13600', text)
            self.assertIn(disabled + '4075', text)
            self.assertIn('power >= 1000', text)
        self.assertEqual(bop['BOP41_FORMS']['luffy'][13600], 'TankMan')
        script = main.read_text()
        self.assertEqual(script.count('poweradd = -1000'), 1)
        self.assertEqual(script.count('GameTime + 600'), 1)
        self.assertIn('GameTime >= Map(bop_tank_until)', script)
        for button, state in zip('abcyx', (13602, 13603, 13604, 13605, 13607)):
            route = script.split(f'command = "{button}"', 1)[1].split('\n\n', 1)[0]
            self.assertIn(f'value = {state}', route)
        self.assertIn('p1stateno = 13606', script)
        self.assertIn('value = 0\nctrl = 1', script)
        with self.assertRaisesRegex(ValueError, 'state conflict'):
            install(self.root, refs, files)
        self.assertEqual(main.read_text(), script)

    def test_luffy_fixed_giants_keep_world_offsets(self):
        self.script.write_text(''.join(
            f'[Statedef {state}]\nmovetype = A\n[State 0]\ntype = Helper\n'
            f'stateno = {helper}\npostype = p1\npos = {offset}\n'
            for state, helper, offset in [(71151, 71152, '0,70'), (71151, 693, '-3,-335'),
                                          (71505, 71506, '-300+random%700,-185'), (71001, 71003, '70,-6')]))
        original = self.script.read_bytes()
        scale = bop['bopscale_geometry']
        self.assertEqual(scale([self.script], 1.5, 'luffy')['spawnOffsets'], 1)
        self.assertEqual(self.script.read_bytes(), original.replace(b'70,-6', b'105, -9'))
        self.script.write_bytes(original)
        self.assertEqual(scale([self.script], 1.5, 'other')['spawnOffsets'], 4)

    def test_motion_gutter_keeps_faint_strokes_and_intentional_spacing(self):
        from PIL import Image
        fit = bop['fighter_art']()['fit_motion_rect']
        mask = Image.new('L', (200, 200))
        rect = [10, 10, 120, 150]
        self.assertEqual(fit(mask, rect), rect)
        mask.paste(255, (16, 12, 128, 158))
        self.assertEqual(fit(mask, rect), rect)
        mask.putpixel((13, 11), 255)
        self.assertEqual(fit(mask, rect), [13, 11, 115, 147])
        self.assertEqual(fit(mask, [11, 10, 12, 16]), [11, 10, 12, 16])

    def test_motion_rectangles_preserve_source_padding_and_reject_bleed(self):
        frames = bop['fighter_art']()['motion_frames']
        row = [1, 2, 24, 32, 3, 4, 19, 25, 0, 8, 10, 38, 50]
        atlas = dict(pages=[[48, 64]], frames=[row])
        pose = next(frames(atlas))
        self.assertEqual(list(struct.unpack('>13H', pose)), row)
        atlas['frames'] = [[4, 1, *row[2:]], row, [1, 1, *row[2:]]]
        self.assertEqual([struct.unpack_from('>HH', p) for p in frames(atlas)],
                         [(1, 1), (1, 2), (4, 1)])
        for index, invalid in [(0, 65536), (1, -1), (4, 6), (8, -1), (9, 11), (12, 55)]:
            with self.subTest(index=index), self.assertRaises(ValueError):
                atlas['frames'] = [row[:index] + [invalid] + row[index+1:]]
                list(frames(atlas))
        atlas['frames'] = [row, row]
        with self.assertRaises(ValueError):
            list(frames(atlas))

    def check_motion_pages(self, folder, sizes, rows):
        from PIL import Image
        # Pin the reviewed movement, attack and helper silhouettes so an
        # older page cannot silently bring back individual pixel-art frames.
        transitions = {
            # Bleach transformation starts and Toshiro's winged dash.
            'ichigo': ({
                1: [82, 81, 83, 50, 66, 103, 39, 65, 69, 96, 97, 98],
                2: [19, 20, 3, 4, 55, 45],
                6: [3, 4, 55, 45],
                4: [21],
            }, '7b5962acc72252a89a34'),
            'byakuya': ({700: [9, 0, 1, 2, 3, 4]}, '694d3078ccdd523f8893'),
            'ikkaku': ({
                6: [0, 2, 5],
                200: [34],
                1: [0],
            }, '449a58eb05ec14da53f5'),
            'kenpachi': ({
                2000: [8, 24, 0],
                5: [0],
                3000: [5, 4, 66, 68],
                3300: [0, 71, 72, 69],
            }, 'ad5d9d27019fd8dbf907'),
            'toshiro': ({
                200: [56, 57],
                7: [1, 0],
                201: [0, 2, 3, 4],
                20001: [4, 5, 6, 7],
                13000: [48, 460, 0],
                21: [0],
            }, '06239cb747b94c272751'),
            'shunsui': ({
                200: [12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24],
            }, '50881271262742e7564b'),
            'renji': ({230: [0, 1, 2]}, '5521ef3114184b1c8dcf'),
            'brook_inseph': ({100: [0, 1, 2], 200: [52]}, '058abcbe37b90e683d3f'),
            'brook_shadowmercer': ({8805: [11, 12]}, '9091c103dc43c90aeeb3'),
            'chopper_mikel': ({200: [247]}, '1e6c84530e9885039212'),
            'crocodile': ({200: [23, 24, 36]}, '310bb99c75ea922b54b7'),
            'franky_shadowmercer': ({574: range(1, 9), 575: range(1, 9)}, 'ed3c7c43415be637050d'),
            'rayleigh': ({7: [19]}, '5cac8d773ce12afcaa92'),
            'robin_onigashima': ({200: [194, 195, 239, 409, 521, 522, 523, 525]}, 'a861662a5dd6b8433927'),
            'ryokugyu': ({200: [75]}, '16e3dd8f1b49285d6114'),
            'zoro_d': ({12: [1], 27: [2, 3], 35: [14, 15, 21, 22], 38: [15]}, 'b0325efc74a89d041930'),
            'zoro_wano': ({0: [205, 215, 317], 2000: [9]}, '70bec2a5bb64af226139'),
        }
        groups, digest = transitions.get(folder.name, ({}, None))
        masks = {}
        expected = {f'{index}.webp' for index in range(len(sizes))}
        self.assertEqual({p.name for p in folder.glob('*.webp')}, expected)
        for page, size in enumerate(sizes):
            with Image.open(folder / f'{page}.webp') as image:
                self.assertEqual(list(image.size), size)
                alpha = image.getchannel('A')
                for g, n, *_, index, x, y, w, h in rows:
                    if index != page:
                        continue
                    crop = alpha.crop((x, y, x+w, y+h))
                    self.assertIsNotNone(crop.getbbox(), f'{folder.name} empty pose {g},{n}')
                    if n in groups.get(g, ()):
                        masks[g, n] = crop.tobytes()
        if digest:
            poses = (masks[g, n] for g, numbers in groups.items() for n in numbers)
            self.assertEqual(hashlib.sha256(b''.join(poses)).hexdigest()[:20], digest, folder.name)

    def test_motion_audit_matches_shipped_drawings(self):
        base = Path(__file__).resolve().parents[2] / 'docs'
        motion = bop['fighter_art']()['MOTION']
        with (base/'motion-audit.csv').open(encoding='utf-8', newline='') as source:
            inventory = {row['Fighter']: row for row in csv.DictReader(source)}
        with (base/'motion-changes.csv').open(encoding='utf-8', newline='') as source:
            changes = list(csv.DictReader(source))
        self.assertEqual(len(inventory), 45)
        self.assertEqual(len(changes), 129)
        for key, report in inventory.items():
            with self.subTest(fighter=key):
                groups = ('Atlas IDs in actions', 'Other native IDs', 'Absent source IDs')
                self.assertEqual(sum(int(report[field]) for field in groups), int(report['Referenced IDs']))
                atlas = json.loads((motion/key/'atlas.json').read_text())
                poses = {tuple(r[:2]): tuple(r[8:]) for r in atlas['frames']}
                edits = [r for r in changes if r['Fighter'] == key]
                pairs = [(int(r['Group']), int(r['Number'])) for r in edits]
                self.assertEqual(len(set(pairs)), len(pairs))
                self.assertTrue(set(pairs) <= poses.keys())
                drawings = [poses[pair] for pair, r in zip(pairs, edits) if r['Art'] == 'new']
                self.assertEqual(len(set(drawings)), int(report['New drawings']))
                self.assertEqual(len(edits) - len(drawings), int(report['Reused drawings']))
                self.assertTrue(all(r['AIR actions'] for r in edits))

    def test_one_piece_drawing_inventory(self):
        motion = bop['fighter_art']()['MOTION']
        inventory = Path(__file__).resolve().parents[2] / 'docs/one-piece-motion.csv'
        with inventory.open(newline='', encoding='utf-8') as source:
            entries = list(csv.DictReader(source))
        self.assertEqual(len(entries), 43)
        self.assertEqual(len({entry['Fighter'] for entry in entries}), len(entries))
        for entry in entries:
            with self.subTest(fighter=entry['Fighter']):
                folder = motion / entry['Fighter']
                atlas = json.loads((folder / 'atlas.json').read_text())
                poses = {tuple(r[:2]): tuple(r[8:]) for r in atlas['frames']}
                keys = entry['Redrawn sprite IDs (group/number)'].split()
                drawings = [poses[tuple(map(int, key.split('/')))] for key in keys]
                self.assertGreaterEqual(len(drawings), 6)
                self.assertEqual(len(set(drawings)), len(drawings))
                self.assertEqual(len(drawings), int(entry['New drawings in 7.3.0']))
                added = entry['Added sprite IDs in 7.4.1'].split()
                cells = {poses[tuple(map(int, item.split('/')))] for item in added}
                prior = {rect for (g, n), rect in poses.items() if f'{g}/{n}' not in added}
                count = int(entry['New drawings in 7.4.1'])
                self.assertEqual(len(cells - prior), count)
                if entry['Fighter'] == 'franky_shadowmercer':
                    self.assertEqual(poses[7010, 0], poses[200, 69])
                self.assertEqual(len(drawings) + int(entry['Refined illustrations in 7.3.0']) + count,
                                 int(entry['Illustrated poses']))
                self.assertEqual(len(set(poses.values())), int(entry['Unique poses']))
                self.assertEqual(len(poses), int(entry['Sprite IDs']))
                self.assertEqual(len(atlas['pages']), int(entry['WebP pages']))
                size = sum(page.stat().st_size for page in folder.glob('*.webp'))
                self.assertEqual(size, int(entry['WebP bytes']))
                self.assertLessEqual(size, 12 * 1024**2)

    def test_one_piece_combat_art(self):
        art = bop['fighter_art']()
        names = """
            ace akainu aokiji_kaiser arlong blackbeard_kuro bonney_v2 brook_inseph
            brook_shadowmercer buggy captain_morgan chopper_mikel crocodile doflamingo
            franky_mikel franky_shadowmercer fujitora jinbei_pintax jinbei_wano kaido
            katakuri kid kizaru_martix kuma law lucci mihawk nami_onigashima rayleigh
            robin_onigashima roger_kaiser ryokugyu sanji sengoku shanks shiryu
            smoker_kaiser smoker_mikel usopp_mikel whitebeard whitebeard_prime
            zoro zoro_d zoro_wano
        """.split()
        inventory = Path(__file__).resolve().parents[2] / 'docs/one-piece-motion.csv'
        with inventory.open(encoding='utf-8', newline='') as source:
            added = {r['Fighter']: set(r['Added sprite IDs in 7.4.1'].split())
                     for r in csv.DictReader(source)}
        geometry = []
        additions = []
        aliases = []
        for key in names:
            folder = art['MOTION'] / key
            atlas = json.loads((folder / 'atlas.json').read_text())
            rows = sorted(atlas['frames'])
            self.assertEqual(len(list(art['motion_frames'](atlas))), len(rows))
            self.check_motion_pages(folder, atlas['pages'], rows)
            original = []
            for row in rows:
                if f'{row[0]}/{row[1]}' in added[key]:
                    additions.append([key, row[:8]])
                else:
                    original.append(row)
            geometry.append([key, atlas['sff'], [r[:8] for r in original]])
            poses = {}
            for row in original:
                source = poses.setdefault(tuple(row[8:]), row[:2])
                if source != row[:2]:
                    aliases.append([key, row[:2], source])
        # Pin archive bindings, IDs, canvases and visible bounds, independent of
        # repacking or color edits. Includes Kaido's dragon and group 8805 attacks.
        encoded = json.dumps(geometry, separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(encoded).hexdigest(),
                         '7b138de59c44add08e7f6a1a76175e9945231d00cba03bd4ca8b9fcf4234e24a')
        # Keep the earlier baseline intact and lock the added bindings separately.
        new_cells = json.dumps(sorted(additions), separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(new_cells).hexdigest(),
                         '6f93940cde1fcd44462a6110f164714c6224ed6199fb63f28405fb5687690cc0')
        # Compare the original shared poses by sprite ID, independent of page
        # coordinates. This catches collapsed animation frames after repacking.
        self.assertEqual(len(aliases), 1047)
        links = json.dumps(aliases, separators=(',', ':')).encode()
        self.assertEqual(hashlib.sha256(links).hexdigest(),
                         '93ce2a66bea3fe423d5dbdb86bc3a6f43048de51b9b2211ac369b3032b84f4f5')

    def test_fighter_palette_ignores_transparent_padding(self):
        from PIL import Image
        art = bop['fighter_art']()
        image = Image.new('RGBA', (8, 8))
        self.assertIsNone(art['palette_metrics'](image))
        for i, color in enumerate(('black', 'white', 'red')):
            image.paste(color, (i, 0, i+1, 4))
        sample = art['palette_metrics'](image)
        self.assertEqual(sample['ink'], .3333)
        self.assertEqual(sample['accent'], '#ff0000')

    def test_wave_pressure_and_damage(self):
        profile = dict(charge=[500], form=[700], super=[3000], special=[], counter=[], mobility=[],
                       catalog=[{'state':200, 'universalEvidence':{'attack':True}}])
        self.script.write_text(
            '[Statedef -1]\n[State -1, opener]\ntype = ChangeState\ntriggerall = AILevel\n'
            'trigger1 = Ctrl\nvalue = 200\n[Statedef 200]\nmovetype = A\n'
            '[State 200, hit]\ntype = HitDef\nattr = S, NA\ndamage = 999999, 99\nground.hittime = 999\n')
        bop['bop_wave_balance']('furnace_sonic',[self.script],profile)
        out = self.script.read_text()
        self.assertIn('bop_wave_cd_200',out)
        self.assertIn('!AILevel || IsHelper',out)
        self.assertIn('Map(bop297_rest) <= 0',out)
        self.assertEqual(bop['_bop25_field'](out,'damage'),'240, 40')
        self.assertEqual(bop['_bop25_field'](out,'ground.hittime'),'22')
        for value in ('0, 0','10, 1','ceil(100 * fvar(1)), 0','-20'):
            source = 'damage = '+value+'\n'
            self.assertEqual(bop['bop_wave_damage'](source),source)

    def tune_wave(self,key,script,forms=()):
        self.script.write_text(script)
        profile = dict(charge=[], form=forms, super=[], special=[], counter=[], mobility=[], catalog=[])
        bop['bop_wave_balance'](key,[self.script],profile)
        return self.script.read_text()

    def test_wave_pause_is_bounded_without_truncating_form(self):
        out = self.tune_wave('furnace_sonic',
            '[Statedef -2]\n[State -2]\ntype = Pause\ntrigger1 = 1\ntime = 1\n'
            '[Statedef 700]\n[State 700]\ntype = SuperPause\ntrigger1 = Time = 0\ntime = 450\nmovetime = 450\n'
            '[Statedef 800]\n[State 800]\ntype = Pause\ntrigger1 = time >= 0\ntime = 999999\nmovetime = 999999\n'
            '[State 800]\ntype = AssertSpecial\ntrigger1 = 1\nflag = TimerFreeze\nflag2 = NoShadow\n',[700])
        self.assertIn('type = Null',out)
        self.assertIn('time = 450\nmovetime = 450',out)
        self.assertIn('time = 24\nmovetime = 24',out)
        self.assertEqual(out.count('persistent = 0'),2)
        self.assertNotIn('TimerFreeze',out)
        self.assertIn('flag = NoShadow',out)

    def test_wave_capture_graph_respects_existing_exits(self):
        out = self.tune_wave('vegeta_majin_doly',
            '[Statedef 200]\n[State 200]\ntype = HitDef\np2stateno = 280\n'
            '[State 200]\ntype = HitDef\np2stateno = 450\np2getp1state = 0\n'
            '[State 200]\ntype = TargetState\nvalue = 300\n'
            '[Statedef 280]\n[State 280]\ntype = ChangeState\nvalue = 281\n'
            '[Statedef 281]\n[State 281]\ntype = ChangeState\nvalue = 280\n'
            '[Statedef 300]\n[State 300]\ntype = ChangeState\nvalue = 301\n'
            '[Statedef 301]\n[State 301]\ntype = SelfState\nvalue = 0\n')
        self.assertEqual(out.count('!IsHelper && InCustomState'),2)
        self.assertIn('p2stateno = 450',out)
        self.assertNotIn('interrupted capture',out.split('[Statedef 300]')[1])

    def test_rugal_counter_keeps_finisher_and_only_one_counter_tick(self):
        tick = '[State -2, Counter Hit5]\ntype = VarAdd\ntrigger1 = var(22) >= 1\nvar(22) = 1\n'
        out = self.tune_wave('abyss_rugal','[Statedef -2]\n'+tick+tick+
            '[Statedef 1850]\n[State 1850]\ntype = HitDef\np2stateno = 1820\ndamage = 50\n'
            '[Statedef 3902]\n[State 3902]\ntype = TargetState\ntrigger1 = Time < 76\nvalue = 3430\n'
            '[State 3902]\ntype = TargetState\ntrigger1 = Time = 76\nvalue = 3425\n'
            '[Statedef 3425]\n[State 3425]\ntype = SelfState\nvalue = 5120\n'
            '[Statedef 3903]\n[State 3903]\ntype = SelfState\ntrigger1 = time > 100\nvalue = 5050\n')
        self.assertEqual(out.count('type = VarAdd'),1)
        self.assertNotIn('p2stateno = 1820',out)
        self.assertIn('type = HitDef',out)
        self.assertEqual(out.count('type = TargetState'),1)
        self.assertIn('trigger1 = Time = 76\nvalue = 3425',out)
        self.assertIn('StateOwner, StateNo != [3901,3902]',out)

    def test_wave_startups_use_existing_actions(self):
        for key,state,action in [('juugo_kamui',1180,1100),('sasuke_akatsuki_kimisei',1100,1180)]:
            out = self.tune_wave(key,f'[Statedef {state}]\nanim = {state}\n')
            self.assertIn(f'anim = {action}',out)
            self.assertIn(f'[Statedef {state}]',out)

    def test_wave_form_requires_expected_flag(self):
        catalog = {500:{'universalEvidence':{'positiveMeter':False}},
                   700:{'universalEvidence':{'stateWrites':[(3,1)]}},
                   701:{'universalEvidence':{'stateWrites':[(3,0)]}}}
        bop['bop_wave_catalog']('furnace_sonic',catalog)
        self.assertEqual(catalog[500]['kind'],'charge')
        self.assertEqual(catalog[700]['universalForm'],(3,1))
        self.assertNotIn('universalForm',catalog[701])

    def test_furnace_palette_preserves_form_slots(self):
        d = self.root/'furnace_sonic'
        d.mkdir()
        header = bytearray(80)
        struct.pack_into('<III',header,44,64,1,80)
        struct.pack_into('<4HII',header,64,1,1,256,0,0,1024)
        (d/'base.sff').write_bytes(header+b''.join(bytes([i,1,2,255]) for i in range(256)))
        (d/'1.act').write_bytes(bytes([0,255,0])*256)
        path = d/'furnace_sonic.def'
        path.write_text('[Files]\nsprite = base.sff\npal1 = 1.act\npal2 = 1.act\npal3 = 1.act\n')
        bop['bop_wave_palette'](d,bop['bop27_def'](d))
        self.assertEqual(bop['bop27_def'](d),{'sprite':'base.sff','pal3':'1.act'})
        self.assertEqual((d/'1.act').read_bytes(),b''.join(bytes([i,1,2]) for i in reversed(range(256))))

    def test_rugal_command_and_reference_share_one_name(self):
        name = bytes.fromhex('82 66 81 45 83 74 83 8a 83 85 3f 83 51 83 8b')
        self.script.write_bytes(b'[Command]\nname = "'+name.replace(b'\x85',b'\n')+
                                b'"\ncommand = x\n[Statedef -1]\n[State -1]\ntrigger1 = command = "'+name+b'"\n')
        profile = dict(charge=[], form=[], super=[], special=[], counter=[], mobility=[], catalog=[])
        bop['bop_wave_balance']('abyss_rugal',[self.script],profile)
        self.assertEqual(self.script.read_bytes().count(b'"bop_rugal_fluegel"'),2)

    def test_legends_charge_covers_bar_boundaries(self):
        body = ('type = ChangeState\nvalue = 500\ntriggerall = RoundState = 2 && AILevel > 0\n'
                'triggerall = Power < 3000\ntriggerall = Ctrl\ntriggerall = P2BodyDist X >= 100\n'
                'trigger1 = power < 1000 && Random = [600,800]\n'
                'trigger2 = power < 2000 && power > 1000 && Random = [300,500]\n'
                'trigger3 = power < 3000 && power > 2000 && Random = [100,200]\n')
        for key in bop['BOP_LEGENDS_BANDS']:
            clone = bop['bop_legends_clone'](key,'charge',500,body,{'reviewedLegendsRoute':True})
            self.assertIn('Power >= 1000 && Power < 2000',clone)
            self.assertIn('Power >= 2000 && Power < 3000',clone)
            self.assertIn('!InGuardDist',clone)
            self.assertIn('P2MoveType != A',clone)
            self.assertNotIn('Random = [',clone)
        for gate in ('Random = [0,50] || Var(1)', 'Power > 1000 && Random = [300,500]'):
            self.assertEqual(bop['bop_legends_predicate']('jiraiya','charge',gate),gate)

    def test_legends_progress_preserves_mode_and_meter_gates(self):
        body = ('type = ChangeState\nvalue = 1600\ntriggerall = power >= 3000\n'
                'triggerall = var(4) = 0\ntriggerall = var(3) = 0\ntriggerall = statetype != A\n'
                'triggerall = command = "holddown"\ntriggerall = command = "a"\ntrigger1 = ctrl\n')
        def clone(source):
            return bop['bop_legends_clone']('hit','form',1600,source,{'reviewedLegendsRoute':True})
        result = clone(body)
        self.assertNotIn('command',result)
        for gate in ('power >= 3000','var(4) = 0','var(3) = 0','statetype != A'):
            self.assertIn(gate,result)
            self.assertIsNone(clone(body.replace(gate,'1')))
        self.assertIsNone(clone(body.replace('command = "a"','command = "debug"')))
        self.assertIn('AILevel > 0',result)

    def test_legends_native_changes_are_scoped(self):
        adjust = bop['bop_legends_native']
        intro = 'type = ChangeState\nvalue = ifelse(random%2,195,191)\n'
        self.assertIn('ifelse(AILevel > 0,195,ifelse(random%2,195,191))',adjust('gogeta',190,'state','',intro))
        heal = 'type = ChangeState\ntriggerall = var(13) < 1\nvalue = 3100\n'
        self.assertIn('Var(14) < 1',adjust('orochimaru',-2,'state','',heal))
        self.assertEqual(heal,adjust('kabuto',-2,'state','',heal))
        exit_mode = 'type = ChangeState\nvalue = 2191\ntrigger1 = Random = [0,10]\n'
        self.assertIn('Var(3) <= 50',adjust('raikage_ay',-2,'state','',exit_mode))
        for state in (-1,-3):
            self.assertEqual(exit_mode,adjust('raikage_ay',state,'state','',exit_mode))

    def test_legends_persistent_form_tracking(self):
        profiles = {}
        for key in ('vegito','gogeta','hit','android_17'):
            forms = bop['BOP_LEGENDS_FORMS'][key]
            catalog = [{'state':n,'universalForm':data[2:]} for n,data in forms.items()]
            profiles[key] = dict(universal=True,form=list(forms),catalog=catalog)
        source = bop['bop50_go'](bop['BOP41_GO'],profiles,form=True)
        self.assertIn('case 6:f=803;',source)
        self.assertNotIn('case 6:f=12800;',source)
        self.assertIn('case 7:f=812;',source)
        self.assertIn('case c.varGet(8).ToI()==1: f=37700;',source)
        for var in (4,50):
            self.assertIn(f'switch c.varGet({var}).ToI() {{case 1:f=1600;',source)

    def test_legends_certification_rejects_missing_techniques(self):
        certify = bop['bop_legends_certify']
        for key in bop['BOP_LEGENDS_CHARGE']:
            profile = dict(charge=bop['BOP_LEGENDS_CHARGE'][key],form=bop['BOP_LEGENDS_FORMS'].get(key,{}),
                           special=bop['BOP_LEGENDS_SUPPORT'].get(key,()),super=[3000,3100,1500])
            if key=='gogeta':
                profile['special']=[1400,1500,27300,27500,32000]
            certify(key,profile,{})
            for kind in ('charge','form','special'):
                if profile[kind]:
                    with self.assertRaisesRegex(ValueError,kind):
                        certify(key,{**profile,kind:[]},{})

    def test_crossover_damage_and_recovery(self):
        def tune(key,body):
            return bop['bop_crossover_controller'](key,1000,'state','',body,{})
        for key,damage in dict(kratos=58,sung_jinwoo=52,sukuna_heian=55,
                               sukuna_shibuya=48,gojo=58,tanjiro=52).items():
            for kind in ('HitDef','Projectile'):
                out=tune(key,f'type = {kind}\ndamage = 100, 0\n')
                self.assertEqual(bop['_bop25_field'](out,'damage'),f'{damage}, 0')
            heal='type = LifeAdd\nvalue = 50\n'
            self.assertEqual(tune(key,heal),heal)
            self.assertIn('-180',tune(key,'type = TargetLifeAdd\nvalue = -900\n'))
        lock='type = HitDef\nground.hittime = 60\nair.hittime = var(12)\n'
        self.assertIn('22',tune('sung_jinwoo',lock))
        grab=lock+'p2stateno = 3000\n'
        self.assertEqual(tune('sung_jinwoo',grab),grab)

    def test_crossover_retirement_keeps_shared_pack(self):
        import json
        from unittest.mock import Mock
        importer = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'prepare-native.py'))
        install = importer['install_universal']
        spy = Mock()
        install.__globals__['install_expansion'] = spy
        retired = importer['RETIRED_UNIVERSAL']
        self.assertTrue({'yoriichi','parallax','toguro_arxhie','superman_elhuesos','hulk_dano',
                         'hulk_world_breaker','spiderman_mvc','miles_morales'} <= retired)
        rows = [{'id':'tanjiro'}] + [{'id':key} for key in sorted(retired)]
        portraits = Path(__file__).resolve().parents[1]/'portraits'
        self.assertFalse(retired & {p.stem for p in portraits.glob('*.webp')})
        (self.root/'universal-shared.json').write_text(json.dumps({'version':1,'fighters':rows}))
        install(self.root, self.root)
        self.assertEqual(spy.call_args.args[-1]['fighters'], rows[:1])
        self.assertEqual(set(bop['BOP61_REST']), set(bop['BOP_CROSSOVER_DAMAGE']))
        self.assertEqual(len(bop['BOP61_REST']), 6)

    def test_root_protection_and_recovery(self):
        def tune(key,n,body):
            return bop['bop_crossover_controller'](key,n,'state','',body,{})
        for key in bop['BOP61_REST']:
            hit=tune(key,200,'type = HitDef\npausetime = 0,900\nair.hittime = 999\nguard.hittime = 200\n')
            self.assertIn('pausetime = 0, 5',hit)
            self.assertIn('air.hittime = 25',hit)
            self.assertIn('guard.hittime = 12',hit)
        shield=tune('sukuna_shibuya',41300,'type = NotHitBy\ntrigger1 = 1\ntime = 9999\n')
        self.assertIn('Time < 5',shield)
        self.assertIn('IsHelper || MoveType = H',shield)
        auto=tune('tanjiro',-3,'type = HitOverride\ntrigger1 = Random < 150\nstateno = 1503\n')
        self.assertIn('Ctrl && MoveType = I && InGuardDist',auto)
        self.assertIn('Map(bop61_counter)',auto)
        recovery=tune('sung_jinwoo',4200,'type = LifeAdd\ntrigger1 = 1\nvalue = 1000\n')
        self.assertIn('value = 160',recovery)
        self.assertIn('persistent = 0',recovery)
        for controller in ('Helper','DestroySelf'):
            expiry=tune('gojo',2931,f'type = {controller}\r\ntrigger1 = time >= 600\r\ntrigger2 = power <= 0\r\n')
            self.assertIn('time >= 48',expiry)
            self.assertIn('power <= 0',expiry)

    def test_crossover_captures_and_escapes(self):
        def tune(key,n,body):
            return bop['bop_crossover_controller'](key,n,'state','',body,{})
        field=bop['_bop25_field']
        escape='type = ChangeState\ntrigger1 = AILevel > 0\nvalue = 503\n'
        for state in (5000,5001,5010,5011):
            self.assertIn('HitOver',tune('gojo',state,escape))
        pulse=tune('tanjiro',1810,'type = HitDef\ntrigger1 = timemod = 2,1\np2stateno = 54755\n')
        self.assertEqual(field(pulse,'trigger1'),'TimeMod = 10, 1')
        combo=tune('tanjiro',30200,'type = ChangeState\ntrigger1 = Var(26) >= 10\nvalue = 3001\n')
        self.assertEqual(field(combo,'trigger1'),'Var(26) >= 4')
        victim=tune('tanjiro',7583008,'type = LifeAdd\ntrigger1 = time = 0\nvalue = -lifemax/5\n')
        self.assertEqual(field(victim,'value'),'ceil((-LifeMax / 12) * 0.52)')
        grab=tune('sukuna_shibuya',4809,'type = HitDef\npausetime = 0,900\np2stateno = 4812\n')
        self.assertEqual(field(grab,'pausetime'),'4, 8')
        self.assertEqual(field(grab,'p2stateno'),'4812')
        self.assertEqual(bop['BOP6_CAPTURE_EXITS']['sukuna_shibuya'][4812],90)

    def test_kratos_charge_respects_intro_selection(self):
        self.script.write_text('[Statedef -2]\n')
        state=bop['bopstreet_charge'](self.root,[self.script],condition='Var(12) != 2',animation='Var(11)')
        alternate=self.script.read_text()
        self.assertIn('triggerall = Var(12) != 2',alternate)
        self.assertIn('anim = Var(11)',alternate)
        self.assertIn('P2MoveType = A',alternate)
        self.assertIn('Time >= 150',alternate)
        self.assertNotEqual(state,20500)
        native=bop['bop61_preparation']('kratos','charge',20500,None)
        self.assertIn('Var(12) = 2',native)

    def test_kratos_giant_uses_body_and_pays_once(self):
        def tune(n,body,kind='state'):
            return bop['bop_crossover_controller']('kratos',n,kind,'',body,{})
        field=bop['_bop25_field']
        entry='type = S\npoweradd = -3000\n'
        self.assertEqual(field(tune(161500,entry,'statedef'),'poweradd'),'-3000')
        self.assertEqual(field(tune(161549,entry,'statedef'),'poweradd'),'0')
        proxy='type = Helper\ntrigger1 = numhelper(10080) = 0\nstateno = 161580\n'
        self.assertEqual(field(tune(-3,proxy),'type'),'Null')
        self.assertEqual(field(tune(-3,'type = LifeAdd\nvalue = -var(16)\n'),'type'),'Null')
        self.script.write_text('[Begin Action 161500]\n220,26,0,0,20\n[Begin Action 161523]\n220,146,0,0,4\n')
        self.assertEqual(bop['bop61_hurtboxes']('kratos',self.script),[161500,161523])
        out=self.script.read_text()
        self.assertIn('-16, -60, 15, 2',out)
        self.assertIn('-67, -260, 70, 9',out)

    def test_crossover_hurtbox_scope(self):
        raw=('[Begin Action 120]\nLoopStart\n10,0,0,0,3\n-1,0,0,0,7\n'
             '[Begin Action 220]\nClsn1: 1\nClsn1[0] = 0,0,24,10\n10,1,0,0,2\n'
             '[Begin Action 310]\nClsn2: 0\n12,0,0,0,1\n'
             '[Begin Action 7000]\n10,2,0,0,1\n')
        self.script.write_text(raw)
        repair=bop['bop61_hurtboxes']
        self.assertEqual(repair('sukuna_shibuya',self.script),[120,220])
        out=self.script.read_text()
        self.assertEqual(out.count('Clsn2: 1'),2)
        self.assertIn('Clsn1[0] = 0,0,24,10',out)
        self.assertIn('10,0,0,0,3\n-1,0,0,0,7',out)
        self.assertEqual(repair('sukuna_shibuya',self.script),[])

    def test_empty_action_and_final_frame_keep_section_boundaries(self):
        prefix=b'; AIR\r\n[Begin Action 120]\r\n  [Begin Action 7000]\r\n10,1,0,0,2\r\n'
        last=b'\t[Begin Action 220] ; final\r\n'
        frame=b'10,2,0,0,1'
        self.script.write_bytes(prefix+last+frame)
        self.assertEqual(bop['bop61_hurtboxes']('sukuna_shibuya',self.script),[220])
        out=self.script.read_bytes()
        self.assertTrue(out.startswith(prefix+last+b'Clsn2: 1'))
        self.assertTrue(out.endswith(frame))

    def test_crossover_native_and_ranked_entries_share_recovery(self):
        native='[Statedef -3]\n[State -3, IA]\ntype = ChangeState\ntriggerall = AILevel\ntrigger1 = Ctrl\nvalue = ifelse(pos y < 0,2935,2929)\n'
        follow='[Statedef 201]\n[State 201, continue]\ntype = ChangeState\ntrigger1 = MoveHit\nvalue = 202\n'
        clone=bop['bop28_clone']('gojo','special',2929,'type = ChangeState\ntrigger1 = Ctrl\nvalue = 2929\n')
        self.script.write_text(native+'[Statedef -2]\n'+bop['bop30_tune_clone'](clone,'special',2929)+follow)
        r={k:[] for k in bop['BOP30_KINDS']}
        r['special']=[2929]
        stats=bop['bop61_pressure']('gojo',[self.script],r)
        out,count=bop['bop40_rank_block'](self.script.read_text(),r)
        self.assertEqual((stats['entries'],count),(2,1))
        self.assertEqual(out.count('Map(bop297_rest)'),2)
        self.assertEqual(out.count('Map(bop61_move_2929)'),2)
        self.assertIn('IsHelper || !AILevel',out)
        self.assertIn('Map(bop33_safe) > 0',out)
        self.assertIn(follow,out)
        for key,(num,var,condition,cost) in bop['BOP61_FORMS'].items():
            route=bop['bop61_preparation'](key,'form',num,None)
            self.assertIn(condition,route)
            self.assertIn(f'Power >= {cost}',route)
            self.assertIn('P2MoveType != A',route)
        for key in bop['BOP61_REST']:
            route=bop['bop61_preparation'](key,'charge',20500 if key=='kratos' else 500,None)
            self.assertIn('Power < PowerMax',route)
            self.assertIn('!InGuardDist',route)

    def test_split_body_and_frame_overrides(self):
        action = """Clsn2Default: 3
Clsn2[0] = -4,-51,4,-34
Clsn2[1] = -6,-34,6,-16
Clsn2[2] = -5,0,5,-16
0,0,0,0,3
Clsn2: 2
Clsn2[0] = -4,-45,4,-1
Clsn2[1] = -6,-100,6,-90 ; detached effect
0,1,0,0,3
Clsn2: 0
0,2,0,0,3
0,3,0,0,3
"""
        self.assertEqual([h for _, h, _ in bop["bop_idle_frames"](action)], [51, 44, None, 51])

    def test_linked_pixels_win_over_torso_and_padding(self):
        # A 50-pixel silhouette plus 10 transparent rows and a linked frame.
        data = bytearray(64 + 2*28)
        data[:12] = b"ElecbyteSpr\0"
        data[15] = 2
        struct.pack_into("<8I", data, 36, 64, 2, 0, 0, len(data), 60, 0, 0)
        for index, size in enumerate((60, 0)):
            struct.pack_into("<7HBBIIHH", data, 64 + 28*index,
                             0, index, 1, 60, 0, 0, 0, 0, 8, 0, size, 0, 0)
        (self.root / "test.sff").write_bytes(data + bytes(10) + bytes([1])*50)
        (self.root / "test.air").write_text(
            "[Begin Action 0]\nClsn2Default: 1\nClsn2[0]=-4,-30,4,-5\n0,1,0,0,5\n")
        (self.root / (self.root.name+".def")).write_text("[Info]\nlocalcoord=640,480\n")
        self.script.write_text("[Size]\nxscale=1.5\nyscale=2\nhead.pos=1,-20\n")
        refs = dict(sprite="test.sff", anim="test.air", cns=self.script.name)
        result = bop["bop50_scale"](self.root, refs, 67, exact=True)
        self.assertEqual(result["heightSources"]["pixels"], 1)
        self.assertEqual(result["bodyDisagreements"], 1)
        self.assertEqual(result["idleHeight320"], 50)
        self.assertEqual(result["canvasHeight320"], 60)
        self.assertEqual(result["after"], 67)
        self.assertEqual(result["newScale"], [2.01, 2.68])
        # A 1.5% difference used to survive exact normalization. AIR scales
        # apply on top of the CNS, even for a linked sprite with padding.
        air = self.root / "test.air"
        air.write_text("[Begin Action 0]\n0,1,0,0,5,,,1,1.015\n")
        result = bop["bop50_scale"](self.root, refs, 67, exact=True)
        self.assertNotEqual(result["factor"], 1)
        self.assertAlmostEqual(bop["bop50_measure"](self.root, refs)[5], 67, places=3)
        self.assertEqual(air.read_text(), "[Begin Action 0]\n0,1,0,0,5,,,1,1.015\n")

    def test_street_charge_protects_native_and_generated_entries(self):
        body = "type = ChangeState\ntriggerall = power >= 1000\ntrigger1 = AILevel > 0 && Ctrl\nvalue = 3000\n"
        self.script.write_text("[Statedef -2]\n[State -2, native]\n"+body)
        files = [self.script]
        bop["bopstreet_charge"](self.root, files)
        self.assertNotIn("StateNo != 889990", self.script.read_text())
        item = {"universalEvidence": {"attack": True, "literalCost": 1000}}
        clone = bop["bop50_clone"]("ryu", "super", 3000, body, item)
        self.assertIn("Power >= 1000", clone)
        for gate in ("MoveType = H", "(MoveType = H) && Ctrl"):
            escape = body.replace("trigger1", "triggerall = "+gate+"\ntrigger1")
            self.assertIsNone(bop["bop50_clone"]("ryu", "super", 3000, escape, item))
        self.script.write_text(self.script.read_text().replace("[State -2, native]", clone+"[State -2, native]"))
        bop["bopstreet_protect_charge"](files)
        transitions = [body for _, _, state, _, _, body in bop["_bop25_blocks"](self.script.read_text())
                       if state == -2 and bop["_bop25_field"](body, "value") == "3000"]
        self.assertEqual(len(transitions), 2)
        for transition in transitions:
            self.assertIn("StateNo != 889990 || MoveType = H", transition)

    def test_charge_alone_fails_certification(self):
        profile = dict(charge=[889990], catalog=[], rankedRoutes=1)
        with self.assertRaisesRegex(ValueError, "offensive"):
            bop["bop50_certify"](self.root, {"ryu": profile}, {"ryu": {}})

    def test_ben_projectile_scale_and_offset(self):
        self.script.write_text("".join(
            f"[Statedef {state}]\nmovetype=A\n[State {state}]\ntype=Projectile\n"
            f"projanim={anim}\nprojscale=.7,.7\noffset=23,-23\n"
            for state, anim in bop["BOP_BEN_PROJECTILES"].items()))
        report = bop["bopscale_geometry"]([self.script], .5, "ben_ultimate_alien")
        self.assertEqual(report["projectiles"], 4)
        text = self.script.read_text()
        self.assertEqual(text.count("projscale=0.35, 0.35"), 4)
        self.assertEqual(text.count("projclsnscale = 0.35, 0.35"), 4)
        self.assertEqual(text.count("offset=11.5, -11.5"), 4)

    def test_kurama_armor_tracks_fighter_scale(self):
        helper = """[State 0, FX]
type = Helper
trigger1 = stateno = 40001 && time >= 180
ID = 40005
stateno = 40005
Size.Xscale = .65*Helper(999999),Fvar(16)
Size.Yscale = .65*Helper(999999),Fvar(16)
"""
        prefix = "[Statedef -3]\n" + helper.replace("40005", "40010")
        script = prefix + helper
        self.script.write_text(script)
        geometry = bop["bopscale_geometry"]
        geometry([self.script], 1.52, "naruto_hokage")
        self.assertEqual(self.script.read_text(), script)
        report = geometry([self.script], 1.52, "naruto")
        self.assertEqual(report["helperScales"], 1)
        expected = helper.replace("Helper(999999),Fvar(16)", "Const(size.xscale)", 1)
        self.assertEqual(self.script.read_text(), prefix + expected.replace(
            "Helper(999999),Fvar(16)", "Const(size.yscale)"))
        self.script.write_text(script.replace(".65*", ".8*"))
        with self.assertRaisesRegex(ValueError, "Kurama"):
            geometry([self.script], 1.52, "naruto")

    def test_beerus_collision_tracks_draw_windows(self):
        self.script.write_text("""[Statedef 1000]
[State 0]
type=Helper
stateno=1030
size.xscale=.4*Helper(999999),Fvar(16)
size.yscale=.4*Helper(999999),Fvar(16)
[Statedef 1030]
[State 0]
type=AngleDraw
trigger1=time < 50
scale=.1+time*.02,.1+time*.02
[State 0]
type=AngleDraw
trigger1=time > 50
scale=1,1.1
""")
        bop["bop_attack_scales"]([self.script], 1, "beerus")
        self.assertIn("ownclsnscale = 1", self.script.read_text())
        field = bop["_bop25_field"]
        states = [(field(b, "type"), field(b, "trigger1"), field(b, "scale"))
                  for _, _, n, k, _, b in bop["_bop25_blocks"](self.script.read_text())
                  if n == 1030 and k == "state"]
        self.assertEqual([r[0] for r in states], ["AngleDraw", "TransformClsn"]*2)
        self.assertEqual([r[1:] for r in states[::2]], [r[1:] for r in states[1::2]])


if __name__ == "__main__":
    unittest.main()
