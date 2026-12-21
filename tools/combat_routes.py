"""Compile CPU openings from installed controllers after the native ranking pass."""
import json
import mmap
import runpy
import re
from collections import defaultdict
from pathlib import Path

# Only when the old destination is missing and the pack defines the replacement.
REDIRECT = {
    'sagat': {255: 254, 300: 30099, 310: 31099, 320: 32099},
    'bang': {612: 610},
    'blackbeard_kuro': {105: 70},
    'reverse_flash_kimisei': {62: 110, 72: 115},
}
ROOT = ('!IsHelper && AILevel > 0 && RoundState = 2 && Alive && NumEnemy > 0'
        ' && Map(bop33_own) > 0 && Map(bop33_safe) = 0')
NEUTRAL = (ROOT + ' && Ctrl && MoveType = I && StateType != L && P2StateType != L'
           ' && Map(bop44_recover) <= 0 && GameTime % 3 = 0')
BYPASS = ('!AILevel || IsHelper || !Ctrl || MoveType != I || RoundState != 2'
          ' || Map(bop33_own) <= 0 || Map(bop33_safe) > 0')
COUNTER = '''
[Statedef 750]
type = S
physics = S
movetype = I
anim = 750
ctrl = 0
velset = 0,0
poweradd = -2000

[State 750, Remember the counter input]
type = MapSet
trigger1 = Time = 0
map = "bop8_kick"
value = ifelse(AILevel > 0, P2StateType = C, Command = "Counter_K")

[State 750, Leave the held counter pose]
type = ChangeState
trigger1 = Time >= 2
value = ifelse(Map(bop8_kick),250,220)
'''
COUNTER_AI = f'''
[State -2, BOP8 Guard counter]
type = ChangeState
triggerall = {ROOT}
triggerall = StateNo = 150 || StateNo = 152
triggerall = StateType != A && !Var(20) && Power >= 2000 && Map(bop33_save) <= 0
trigger1 = P2BodyDist X = [-5,35] && P2MoveType = A && Random < AILevel * 5
value = 750
'''
JUMP = '''
[Statedef 80]
type = S
physics = S
movetype = I
anim = 40 + Var(11)
ctrl = 0
velset = 0,0

[State 80, Super jump]
type = VelSet
trigger1 = AnimTime = 0 || Time >= 4
x = ifelse(Command = "holdfwd", Const(velocity.jump.fwd.x), ifelse(Command = "holdback", Const(velocity.jump.back.x), Const(velocity.jump.neu.x)))
y = Const(velocity.jump.y) * 1.25

[State 80, Use normal airborne controls]
type = ChangeState
trigger1 = AnimTime = 0 || Time >= 4
value = 50
ctrl = 1
'''


def repair(key, old, body, states, api):
    if old in states:
        return old, body
    gate = api['_bop25_gate']
    if old == 5950 and 'sysvar(4) = 7' in body and '!Life' in body:
        return old, gate(body, 'SelfStateNoExist(5950)')
    if key == 'sagat' and old in (195500, 190190):
        return old, gate(body, f'SelfStateNoExist({old})')
    target = REDIRECT.get(key, {}).get(old)
    if target not in states:
        return old, body
    if key == 'blackbeard_kuro':
        body = gate(body, 'StateType = S && StateNo != 70 && BackEdgeBodyDist > 50 && P2MoveType = A')
    if key == 'reverse_flash_kimisei':
        body = gate(body, 'StateNo != 110 && StateNo != 115')
    return target, api['_bop25_set'](body, 'value', str(target))


def meter_probe(key, number, body, profile, api):
    """Strip only a reviewed variable price, only for deciding what to save for."""
    if key not in ('goku_dbs', 'gotenks_mikel') or number in profile.get('objectiveCosts', {}):
        return None
    triggers = api['bop28_triggers'](body)
    powers = {(name, expr) for name, expr in triggers if re.search(r'\bpower\b', expr, re.I)}
    if len(powers) != 1:
        return None
    name, price = powers.pop()
    match = re.fullmatch(r'power>=(\d+)-(?:var\(2\)\*(\d+)|\(var\(2\)\*(\d+)\))', ''.join(price.lower().split()))
    if not match or name != 'triggerall':
        return None
    profile.setdefault('objectiveCosts', {})[number] = int(match[1])
    keep = [f'{g} = {v}' for g, v in triggers
            if v != price and 'bop33_save' not in v and 'bop33_scan' not in v]
    probe = (f'\n[State -2, BOP8 ready form {number}]\ntype = MapSet\n'
             'triggerall = Ctrl && MoveType = I\n' + '\n'.join(keep) +
             f'\nmap = "bop40_ready_{number}"\nvalue = Map(bop40_clock)\n\n')
    return int(match[2] or match[3]), probe


def commands(body, api):
    """Translate input predicates only. Reject ambiguous, combo and side-effect gates."""
    groups = defaultdict(list)
    for name, expr in api['bop28_triggers'](body):
        # The wave packs include a generated random throttle inside a
        # compound guard. Keep the entire guard and evaluate it just once.
        if ':=' in expr or (re.search(r'\brandom\b', expr, re.I) and 'bop_wave_cd_' not in expr):
            return []
        # Exclusive directional buttons distinguish the player's standing
        # normal from a crouch or command normal. Only a pure conjunction of
        # negative directions may be omitted, never a mixed resource test.
        if all(re.fullmatch(r'command\s*!=\s*"hold(?:down|fwd|back|up)"', x.strip(), re.I)
               for x in expr.split('&&')):
            continue
        groups[name].append(expr)
    common = groups.pop('triggerall', [])
    result = []
    for group in groups.values():
        parts = api['bop298_gate_parts'](common + group, True)
        if not parts or not parts[1]:
            continue
        gates = parts[0]
        if not any(re.search(r'\bctrl\b', g, re.I) and 'bop' not in g.lower() for g in gates):
            continue
        if any(re.search(r'\b(?:movehit|movecontact|moveguarded|prevstateno)\b', g, re.I) for g in gates):
            continue
        result.append(gates)
    return result


def rest_gate(index):
    return f'(Map(bop8_last) != {index} && Map(bop8_previous) != {index})'


def fallback(number, index, traits, cost, groups, fields):
    grab, ranged, _ = traits
    distance = 24 if grab else 180 if ranged else 42
    score = f'Map(bop8_score_{number})'
    gates = [f'{score} > Map(bop8_best)', rest_gate(index),
             f'P2BodyDist X = [-8,{distance}]', f'StateNo != {number}']
    if cost:
        gates.append(f'Power >= {cost} && Map(bop33_save) <= 0')
    if grab:
        gates.append('P2StateType != A && P2MoveType != H')
    probe = f'\n[State -2, BOP8 compare {number}]\ntype = MapSet\ntriggerall = {NEUTRAL}\n'
    probe += ''.join(f'triggerall = {g}\n' for g in gates)
    for i, group in enumerate(groups, 1):
        probe += ''.join(f'trigger{i} = {g}\n' for g in group)
    probe += f'map = "bop8_best"\nvalue = {score}\n'
    execute = (f'\n[State -2, BOP8 use {number}]\ntype = ChangeState\ntriggerall = {NEUTRAL}\n'
               f'trigger1 = Map(bop8_best) > 0 && Map(bop8_best) = {score}\nvalue = {number}\n' + fields)
    return probe, execute


def hit_traits(hits):
    attrs = {a.split(',')[-1].strip().upper() for _, a in hits}
    grab = bool(attrs & {'NT', 'ST', 'HT'})
    ranged = bool(attrs & {'NP', 'SP', 'HP'}) or any(t == 'projectile' for t, _ in hits)
    return grab, ranged, any(t == 'hitdef' for t, _ in hits)


def inspect(blocks, field):
    states, hits, costs = set(), defaultdict(list), {}
    for _, _, n, kind, _, body in blocks:
        if n is None or n < 0:
            continue
        if kind == 'statedef':
            states.add(n)
            cost = field(body, 'poweradd')
        else:
            action = field(body, 'type').lower()
            if action in ('hitdef', 'projectile', 'reversaldef'):
                hits[n].append((action, field(body, 'attr')))
            if action != 'poweradd':
                continue
            cost = field(body, 'value')
        if re.fullmatch(r'-\d+', cost):
            costs[n] = max(costs.get(n, 0), -int(cost))
    return states, hits, costs


def extra_states(key, states, targets):
    if key == 'm_bison' and 750 in targets - states and {220, 250} <= states:
        return COUNTER, COUNTER_AI
    if key == 'sukuna_shibuya' and 80 in targets - states and {40, 50} <= states:
        return JUMP, ''
    return '', ''


# A failed attack must release control. Successful transitions are
# separate controllers with their original hit-confirm predicates.
MISSED_EXITS = {
    'as_nodt': (3602, 'time=15', '0'),
    'goku_dbs': (25602, 'time=30', '50'),
}

SCRIPTED_IMPACTS = {
    # Victim state, active attack state, original life adjustment.
    'boruto_sage': (3093, 3009, -450),
    'jiren': (3012, 3003, -90),
    'tsunade_babydesu': (3102, 3005, -500),
}

LIVE_STATES = {
    **{key: {route[0]} for key, route in MISSED_EXITS.items()},
    **{key: {impact[0]} for key, impact in SCRIPTED_IMPACTS.items()},
    'genos': {-3},
    'neji_babydesu': {-3},
    'minato_armor_broken': {-2},
    'gaara_kimisei': {1202},
    'orochi_bluerose': {200, 210, *range(220, 226), 230, 300, 310, 450, 1000, 1100},
    'shunsui': {210, 300},
    'abyss_rugal': {36001},
    'zoro_wano': {623, 643},
    'ichigo_fullbring_bankai': {3001},
}


def repair_movement(key, state, body, api):
    field, replace = api['_bop25_field'], api['_bop25_set']
    action = field(body, 'type').lower()
    condition = ''.join(field(body, 'trigger1').lower().split())
    if key in MISSED_EXITS and action == 'changestate':
        source, clock, recovery = MISSED_EXITS[key]
        if condition == clock and field(body, 'value') == str(source):
            guarded = api['_bop25_gate'](body, '!MoveHit')
            return replace(replace(guarded, 'value', recovery), 'ctrl', '1')
    if (key, state, action) == ('minato_armor_broken', -2, 'velset'):
        # Roster normalization sets a non-unit scale. Two old controllers
        # then wrote random velocities even during idle, charge and throws.
        for axis in ('x', 'y'):
            velocity = field(body, axis).lower().replace(' ', '')
            if condition == f'const(size.{axis}scale)!=1' and velocity == '30-random%60' and 'triggerall = 0' not in body:
                return api['_bop25_gate'](body, '0')
    if (key, state, action) == ('gaara_kimisei', 1202, 'changestate'):
        # If the sand helper was interrupted there is no second exit.
        if condition == 'time=200&&numhelper(1211)=1' and field(body, 'value') == '1206':
            return replace(replace(body, 'trigger1', 'Time >= 200'), 'value', 'IfElse(NumHelper(1211) > 0, 1206, 0)')
    return body


def scaled_life_check(body, field, life):
    # The pack compares its unscaled base life (1000) with the installed
    # life (4000), then selects empty action 6 in the middle of any pose.
    # Only change that comparison. Other groups, including element timing,
    # must retain their original semantics. Helpers use action 6 deliberately.
    if field(body, 'triggerall').lower() != '!ishelper':
        return body
    if field(body, 'value').replace(' ', '').lower() != 'floor(floor(pi)*(floor(e)))':
        return body
    expected = '(floor((floor(pi)+248.5*floor(e))/0.5))!=const(data.life)'
    if field(body, 'trigger2').replace(' ', '').lower() != expected:
        return body
    return re.sub(r'(?im)^([ \t]*trigger2[ \t]*=[ \t]*)[^;\r\n]*',
                  rf'\g<1>{life} != Const(Data.Life)', body, count=1)


def live_repair(key, state, body, api):
    """Corrections verified in continuous CPU rounds, after pack balancing."""
    if state not in LIVE_STATES.get(key, ()):
        return body
    field, replace = api['_bop25_field'], api['_bop25_set']
    action = field(body, 'type').lower()
    if key in ('genos', 'neji_babydesu') and action == 'changeanim':
        return scaled_life_check(body, field, api['BOP_ROSTER_HP'])
    if key == 'orochi_bluerose' and action in ('projectile', 'hitdef') and not field(body, 'guardflag'):
        # The ordinary strings had block sound and chip damage but disabled guard flags.
        return re.sub(r'(?im)^;(?=guardflag[ \t]*=[ \t]*MA[ \t]*\r?$)', '', body)
    if key in MISSED_EXITS or key in ('minato_armor_broken', 'gaara_kimisei'):
        return repair_movement(key, state, body, api)
    # An unconditional AI branch preempted the ranged, randomized cancel
    # on every contact. Keep the second branch and its full set of gates.
    if (key == 'shunsui' and state in (210, 300) and action == 'changestate'
            and field(body, 'value') == '200' and field(body, 'trigger1').lower() == 'ailevel'
            and 'random' in field(body, 'trigger2').lower()):
        return replace(body, 'trigger1', '0')
    return repair_damage(key, state, body, api)


def repair_damage(key, state, body, api):
    field, replace = api['_bop25_field'], api['_bop25_set']
    action = field(body, 'type').lower()
    if key in SCRIPTED_IMPACTS and action == 'lifeadd':
        victim, attack, amount = SCRIPTED_IMPACTS[key]
        guard = f'StateOwner, StateNo = {attack}'
        if state == victim and field(body, 'value') == str(amount) and guard not in body:
            return api['_bop25_gate'](body, guard)
    damage = field(body, 'damage').replace(' ', '')
    if (key, state, action) == ('abyss_rugal', 36001, 'projectile'):
        # One beam can connect 100 times. Preserve its duration and rhythm.
        if field(body, 'projhits') == '100' and damage == '42,26':
            return replace(body, 'damage', '11, 4')
    if key == 'zoro_wano' and state in (623, 643) and action == 'hitdef' and damage == '85,40':
        # 623 creates eleven triple cuts. 643 hits every seven ticks for 240 ticks.
        return replace(body, 'damage', '26, 8')
    if (key, state, action) == ('ichigo_fullbring_bankai', 3001, 'targetlifeadd'):
        # The single finisher's even tick was incompatible with the old
        # odd-tick damage loop. Do not change the preceding damage ticks.
        gates = {(g, ''.join(v.lower().split())) for g, v in api['bop28_triggers'](body)}
        if field(body, 'value') == '-420' and {('triggerall', 'time=280'), ('trigger1', 'time%2')} <= gates:
            return replace(replace(body, 'trigger1', 'Time = 280'), 'persistent', '0')
    return body



# Only optional CPU branches with a separate, unconditional animation exit.
# A forced transition may own target binds, helper cleanup or cinematic audio.
CONTACT_GATE = ('!AILevel || IsHelper || Map(bop33_safe) > 0 || Map(bop33_own) <= 0'
                ' || MoveHit || !MoveGuarded || Map(bop11_reset) <= 0')


def is_release(body, target):
    # Additional trigger1 lines are AND conditions, so this exit isn't guaranteed.
    return target in (0, 11, 50, 22201, 33000, 40000, 39001, 35001, 2001) and len(
        re.findall(r'(?im)^\s*trigger1\s*=', body)) == 1


def optional_links(blocks, hits, field):
    exits = set()
    changes = []
    for start, _, n, kind, _, body in reversed(blocks):
        if kind == 'statedef':
            exits.discard(n)
            continue
        if n not in hits or field(body, 'type').lower() != 'changestate':
            continue
        target = field(body, 'value')
        if not target.isdigit():
            continue
        if re.fullmatch(r'(?i)animtime\s*=\s*0', field(body, 'trigger1')) and not field(body, 'triggerall'):
            if is_release(body, int(target)):
                exits.add(n)
            continue
        if n not in exits or int(target) not in hits or 'bop11_reset' in body:
            continue
        if not re.fullmatch(r'(?i)movecontact(?:\s*&&\s*[^|]+)?', field(body, 'triggerall')):
            continue
        if re.search(r'(?im)^\s*trigger\d+\s*=.*\bailevel\s*>\s*0', body):
            changes.append((start, body))
    return changes


class FighterRoutes:
    """Resolve incoming commands across files before changing any controllers."""

    def __init__(self, key, files, profile, api):
        self.key = key
        self.api = api
        self.profile = profile
        self.raw = {p: p.read_bytes().decode('latin1') for p in files}
        self.blocks = {p: api['_bop25_blocks'](s) for p, s in self.raw.items()}
        all_blocks = (b for group in self.blocks.values() for b in group)
        self.states, self.hits, self.costs = inspect(all_blocks, api['_bop25_field'])
        self.ranked = {n: kind for kind in api['BOP30_KINDS'] for n in profile.get(kind, [])}
        self.inputs = defaultdict(list)
        self.updates = {}
        self.discounts = {}
        self.readiness = {}
        self.probes = []
        self.executions = []
        self.anchor = None

    def scan(self):
        for path, group in self.blocks.items():
            for start, body in optional_links(group, self.hits, self.api['_bop25_field']):
                self.updates[path, start] = self.api['_bop25_gate'](body, CONTACT_GATE)
            for start, end, owner, kind, header, body in group:
                if kind == 'state' and owner in LIVE_STATES.get(self.key, ()):
                    fixed = live_repair(self.key, owner, body, self.api)
                    if fixed != body:
                        self.updates[path, start] = fixed
                if self.key == 'neji_gabrieldra' and owner == 5010 and kind == 'state':
                    self.repair_hit_sound((path, start), body)
                if owner not in (-1, -2, -3):
                    continue
                if owner == -2 and (kind == 'statedef' and not self.anchor or 'BOP40 execute' in header):
                    self.anchor = path, end
                if kind == 'state':
                    self.controller((path, start), owner, header, body)

    def repair_hit_sound(self, loc, body):
        # Two malformed predicates played both variants on the same hit.
        if self.api['_bop25_field'](body, 'type').lower() == 'playsnd':
            fixed = re.sub(r'(?im)^([ \t]*trigger1)[ \t]+(?=var\(0\)\s*!?=\s*55\b)', r'\1 = ', body)
            if fixed != body:
                self.updates[loc] = fixed

    def controller(self, loc, owner, header, body):
        field = self.api['_bop25_field']
        # The Rikudou activation predicate had been commented out,
        # setting the first form before either player could move.
        if (self.key == 'obito' and owner == -3 and 'Rikudou Mode' in header
                and field(body, 'v') == '2' and field(body, 'trigger1') == '1'
                and {900, 950} <= self.states):
            self.updates[loc] = self.api['_bop25_set'](body, 'trigger1', 'NumHelper(950) > 0')
        form = re.search(r'BOP40 eligible form (\d+)', header)
        if form:
            n = int(form[1])
            probe = meter_probe(self.key, n, body, self.profile, self.api)
            if probe:
                self.discounts[n] = probe[0]
                # Observe before any ranked move can end this controller pass.
                self.readiness[loc] = probe[1]
        if 'BOP40' in header or field(body, 'type').lower() not in ('changestate', 'selfstate'):
            return
        value = field(body, 'value')
        if value.isdigit():
            n, new = repair(self.key, int(value), body, self.states, self.api)
            if new != body:
                self.updates[loc] = new
            self.inputs[n].append((loc, header, new))

    def options(self, n, index):
        field = self.api['_bop25_field']
        options = defaultdict(list)
        for loc, header, body in self.inputs[n]:
            if re.search(r'debug|cheat|testmode|:=', header + body, re.I):
                continue
            self.updates[loc] = self.api['_bop25_gate'](body, BYPASS + ' || ' + rest_gate(index))
            if n in self.ranked or not self.anchor or 5000 <= n < 6000:
                continue
            if field(body, 'type').lower() != 'changestate':
                continue
            fields = ''.join(f'{f} = {field(body, f)}\n' for f in ('ctrl', 'anim') if field(body, f))
            options[fields].extend(commands(body, self.api))
        # Don't cross two commands with incompatible execution attributes.
        if len(options) != 1 or not any(options.values()):
            return None
        fields, groups = next(iter(options.items()))
        if any(action == 'reversaldef' for action, _ in self.hits[n]):
            groups = [g + ['P2MoveType = A'] for g in groups]
        return groups, fields

    def compile(self):
        self.scan()
        targets = set(self.inputs)
        attacks = {n for n in targets & self.hits.keys() if n >= 200 and n not in self.ranked}
        attacks.update(n for n, k in self.ranked.items() if k in ('special', 'super'))
        additions, counter = extra_states(self.key, self.states, targets)
        moves, alternatives = {}, []
        repairs = len(self.updates) + bool(additions)
        for index, n in enumerate(sorted(attacks), 1):
            traits = hit_traits(self.hits[n])
            option = self.options(n, index)
            if option:
                probe, execute = fallback(n, index, traits, self.costs.get(n, 0), *option)
                self.probes.append(probe)
                self.executions.append(execute)
                alternatives.append(n)
            moves[n] = (index, *traits, f'bop8_score_{n}' if option else '')
        if self.executions:
            reset = f'\n[State -2, BOP8 reset]\ntype = MapSet\ntrigger1 = {NEUTRAL}\nmap = "bop8_best"\nvalue = 0\n'
            self.probes.insert(0, reset)
        self.write(additions, counter)
        return dict(moves=moves, alternatives=alternatives, discounts=self.discounts, repairs=repairs)

    def write(self, additions, counter):
        for p, group in self.blocks.items():
            parts, pos = [], 0
            for start, end, _, _, header, body in group:
                parts.extend((self.raw[p][pos:start], self.readiness.get((p, start), ''),
                              header, self.updates.get((p, start), body)))
                pos = end
                if self.anchor == (p, end):
                    parts.extend([counter, *self.probes, *self.executions])
            parts.append(self.raw[p][pos:])
            if self.anchor and p == self.anchor[0]:
                parts.append(additions)
            result = ''.join(parts)
            if result != self.raw[p]:
                p.write_bytes(result.encode('latin1'))


# (action, absent sprite group, number) -> compatible existing pose.
# The combat frame itself must survive, including its boxes, timing and flips.
# Do not infer a fallback for arbitrary effects or deliberate -1 elements.
POSE_REPAIRS = {
    'aizen': {(170, 1, 10): (2, 10), (1904, 0, 71): (2, 71), (3001, 1, 82): (2, 82)},
    'beerus': {(310, 2, 0): (200, 63)},
    'byakuya': {(1103, 200, 4): (5, 20)},
    'crocodile': {(231, 800, 11): (200, 18)},
    'ikkaku': {(5040, 40, 2): (40, 0)},
    'itachi': {(150, 120, 1): (120, 0)},
    'jiren_full_power': {(5040, 0, 40): (40, 1), (5040, 0, 50): (40, 2)},
    'majin_buu': {(220, 200, 19): (200, 23)},
    'rayleigh': {(231, 1, 0): (0, 0), (302, 3, 3): (7, 16), (302, 3, 4): (7, 18),
                 (1801, 3, 3): (7, 33), (1806, 3, 3): (7, 16), (1806, 3, 4): (7, 18)},
    'tenjiro': {(5011, 1, 201): (1, 18), (5012, 1, 201): (1, 18)},
}
ACTION = re.compile(r'\s*\[begin\s+action\s+(-?\d+)\s*\]', re.I)
ELEMENT = re.compile(r'(\s*)(\d+)(\s*,\s*)(\d+)(?=\s*,)')


def repair_poses(key, text, sizes):
    rules = POSE_REPAIRS.get(key, {})
    action = None
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        header = ACTION.match(line)
        if header:
            action = int(header[1])
            continue
        element = ELEMENT.match(line)
        if not element:
            continue
        sprite = int(element[2]), int(element[4])
        target = rules.get((action, *sprite))
        if target and not sizes.get(sprite) and sizes.get(target):
            lines[i] = f'{element[1]}{target[0]}{element[3]}{target[1]}' + line[element.end():]
    return ''.join(lines)


def install_poses(directory, refs, api):
    if directory.name not in POSE_REPAIRS:
        return
    path = api['bop27_path'](directory, refs['anim'])
    sprite = api['bop27_path'](directory, refs['sprite'])
    with sprite.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        sizes = api['bop50_sprite_sizes'](data)
    text = path.read_bytes().decode('latin1')
    fixed = repair_poses(directory.name, text, sizes)
    if fixed != text:
        path.write_bytes(fixed.encode('latin1'))


def compile_roster(src, profiles, directories, api):
    report = {}
    model = runpy.run_path(str(Path(__file__).with_name('combat_profiles.py')))
    tables = {}
    for directory in directories:
        key = directory.name
        if key not in profiles:
            continue
        refs = api['bop27_def'](directory)
        install_poses(directory, refs, api)
        files = api['bop28_scripts'](directory, refs)
        fighter = FighterRoutes(key, files, profiles[key], api)
        report[key] = fighter.compile()
        tables[key] = list(model['specifications'](fighter, report[key]['moves']))
    (src / 'bop_data.go').write_text(model['profile_source'](tables))
    script = (Path(__file__).parent / 'engine/bop_strategy.go').read_text()
    tables = {'bopMoves': 'map[int32]bopMove', 'bopAlternatives': '[]int32', 'bopDiscounts': 'map[int32]int32'}
    for name, typ in tables.items():
        script += f'\nvar {name} = map[string]{typ}{{\n'
        for key, data in sorted(report.items()):
            if name == 'bopMoves':
                entries = [f'{n}:{{{",".join(map(json.dumps, row))}}}' for n, row in data['moves'].items()]
            elif name == 'bopAlternatives':
                entries = list(map(str, data['alternatives']))
            else:
                entries = [f'{n}:{v}' for n, v in data['discounts'].items()]
            if entries:
                script += json.dumps(key) + ':{' + ','.join(entries) + '},\n'
        script += '}\n'
    (src / 'bop_strategy.go').write_text(script)
    return report
