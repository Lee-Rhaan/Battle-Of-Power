"""Run independent headless CPU duels against an installed, patched WASM engine."""
import argparse
import csv
import gzip
import mmap
import os
import random
import re
import runpy
import struct
import subprocess
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROSTER = Path(__file__).resolve().parents[2] / 'docs/match-audit.csv'
MEDIA = re.compile(rb'(?im)^[ \t]*(?:sprite|sound|pal\d+|font\d+)\s*=[^\n]*')
ATTACK = 131072  # Ikemen MT_A
LIMIT = 3600
ROUND = 14400
PRESSURE = (
    ('whitebeard', 'kaido'), ('genos', 'master_roshi_definitive'), ('ichigo', 'gojo'),
    ('sanji', 'jinbei_pintax'), ('luffy', 'mihawk'), ('rayleigh', 'ace'), ('gaara_g6', 'naruto'),
    ('sakura_damaylor', 'raikage_a_konn12'), ('piccolo_planeptune', 'vegeta'),
    ('sengoku', 'ichigo_mugetsu'), ('grimmjow_petamynx', 'kratos'), ('sukuna_shibuya', 'sasuke_akatsuki_kimisei'),
)
EXCHANGE_FIELDS = ('starts', 'repeats', 'blocks', 'special', 'super', 'counter', 'charge', 'form', 'rapid')


def roster():
    with ROSTER.open() as stream:
        return [row['Fighter'] for row in csv.DictReader(stream)]


def schedule(extended, pairs_only=False, pressure=False):
    if pressure:
        for a, b in PRESSURE:
            yield a, b, 74
        return
    keys = roster()
    random.Random(220 if extended else 89).shuffle(keys)
    # With an odd roster one fighter plays on each side in different duels.
    for a, b in zip(keys[:(len(keys)+1)//2], keys[len(keys)//2:]):
        yield a, b, 319 if extended else 0
    if not extended and not pairs_only:
        for i, key in enumerate(keys):
            yield key, keys[(i+1) % len(keys)], 74


def sprite_index(folder, dest, api):
    # Keep the actual archive directory while omitting texture and audio data.
    refs = api['bop27_def'](folder)
    source = api['bop27_path'](folder, refs['sprite'])
    with source.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        sizes = api['bop50_sprite_sizes'](data)
    dest.mkdir(parents=True, exist_ok=True)
    records = (struct.pack('<4H', *sprite, *size) for sprite, size in sizes.items() if size)
    (dest / '.bop-sprites').write_bytes(b''.join(records))


def prepare(installed, root):
    api = runpy.run_path(str(ROSTER.parents[1] / 'tools/optimize-native.py'))
    for key in roster():
        folder = installed / key
        if not (folder / (key + '.def')).is_file():
            raise FileNotFoundError(folder)
        sprite_index(folder, root / key, api)
        for source in folder.rglob('*'):
            if source.name == '.bop-sprites':
                continue
            if not source.is_file() or source.suffix.lower() in {'.sff', '.snd', '.act'}:
                continue
            dest = root / source.relative_to(installed)
            dest.parent.mkdir(exist_ok=True, parents=True)
            if source.suffix.lower() == '.def':
                dest.write_bytes(MEDIA.sub(b'', source.read_bytes()))
            else:
                dest.symlink_to(source.resolve())


def run(args):
    limit = ROUND if args.extended or args.pressure else LIMIT
    args.output.mkdir(parents=True, exist_ok=False)
    command = [str(args.runner.resolve()), str(args.wasm.resolve()), '-test.run', '^TestLiveDuel$', '-test.v']
    with tempfile.TemporaryDirectory() as temp:
        prepare(args.chars, Path(temp))

        def play(pair):
            a, b, seed = pair
            env = dict(os.environ, BOP_CHAR_ROOT=temp, DUEL=f'{a} {b}', SEED=str(seed), LIMIT=str(limit))
            result = subprocess.run(command, cwd=args.engine, env=env, timeout=300,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
            path = args.output / f'{a}+{b}.gz'
            with gzip.open(path, 'wb') as stream:
                stream.write(result.stdout)
            if result.returncode or b'--- PASS: TestLiveDuel' not in result.stdout:
                raise RuntimeError(f'Duel failed, see {path}')
            print(path, flush=True)

        with ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(play, schedule(args.extended, args.pairs_only, args.pressure)))


def abilities(args):
    command = [str(args.runner.resolve()), str(args.wasm.resolve()), '-test.run', '^TestLiveAbilities$', '-test.v']
    with tempfile.TemporaryDirectory() as temp:
        prepare(args.chars, Path(temp))
        env = dict(os.environ, BOP_CHAR_ROOT=temp, BOP_CHECK_ABILITIES='1')
        result = subprocess.run(command, cwd=args.engine, env=env, timeout=300,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        print(result.stdout.decode(errors='replace'))
        if result.returncode or b'--- PASS: TestLiveAbilities' not in result.stdout:
            raise RuntimeError('Ability checks failed or missing from engine test binary')


class Player:
    """Count entries once across hit pause, repeated damage and animation changes."""

    def __init__(self):
        self.previous = None
        self.attack = False
        self.last_start = None
        self.escape_at = None
        self.momentum = None
        self.techniques = Counter()
        self.ticks = self.life = self.borrowed = self.longest = 0
        self.attacks = {}
        self.counts = Counter()
        self.drawing = None
        self.replacement = False
        self.poses = set()

    def finish_drawing(self, end):
        if self.drawing is None:
            return
        tick, own, state, anim, group, number, hidden = self.drawing
        ticks = end - tick
        if ticks < 0:
            raise ValueError('Invalid drawing chronology')
        if hidden:
            self.counts['hidden'] += ticks
        elif group == -1:
            self.counts['blank'] += ticks
            if own and anim == 6 and state != 6:
                self.counts['unexpected6'] += ticks
        elif group == -2:
            self.counts['unresolved' if own else 'borrowed'] += ticks
            if not own and self.replacement:
                self.counts['replacement'] += ticks
        else:
            self.poses.add((group, number))

    def draw(self, row):
        tick, side, state, anim, group, number, owner = map(int, row[1:8])
        self.finish_drawing(tick)
        self.drawing = tick, side == owner, state, anim, group, number, row[8] == 'true'
        self.replacement = False

    def layer(self, row, attacker):
        # Only accept the matching live transformation helper on this draw
        # transition. Unrelated projectile/effect helpers prove nothing.
        tick, _, helper, action, group = map(int, row[1:6])
        start, own, state, anim, sprite, _, _ = self.drawing
        if (attacker == 'jiraiya' and tick == start and not own and sprite == -2
                and 1682 <= state <= 1686 and helper == 1610 and action == anim - 72
                and 16310 <= action <= 16313 and 16310 <= group <= 16313):
            self.replacement = True

    def record(self, row):
        tick, side, state = map(int, row[1:4])
        own = int(row[15]) == side
        life = int(row[6])
        if self.previous:
            self.counts['loss'] += max(0, self.life - life)
            if self.escape_at is not None and tick > self.escape_at and life < self.life:
                self.counts['damage_within_12'] += tick - self.escape_at <= 12
                self.escape_at = None
        self.life = life
        if not own:
            if not self.previous or self.previous[1]:
                self.borrowed = tick
            self.longest = max(self.longest, tick - self.borrowed + 1)
        elif self.previous and not self.previous[1]:
            self.longest = max(self.longest, tick - self.borrowed)
        self.ticks = tick + 1
        changed = self.previous != (state, own)
        self.previous = state, own
        was_attacking = self.attack
        self.attack = own and int(row[12]) == ATTACK
        if not own or not changed:
            return
        kind = row[13]
        self.counts[kind] += 1
        if kind in ('special', 'super'):
            self.techniques[state] += 1
        if state in (150, 152, 154):
            self.counts['blocks'] += 1
        # Measure attack sequences, not individual hits or changes of
        # animation. A non-attacking frame separates consecutive sequences.
        if self.attack and not was_attacking:
            self.counts['starts'] += 1
            if self.last_start == state:
                self.counts['repeats'] += 1
            self.last_start = state
        if int(row[12]) == ATTACK or kind in ('special', 'super'):
            if tick - self.attacks.get(state, -30) < 30:
                self.counts['rapid'] += 1
            self.attacks[state] = tick
            self.counts['entries'] += 1


def read_trace(path):
    players = [Player(), Player()]
    passed = False
    with gzip.open(path, 'rt', errors='replace') as stream:
        for line in stream:
            if line.startswith(('ESCAPE ', 'MOVE11 ')):
                row = line.split()
                count_exchange(players[int(row[1])], row)
            if line.startswith('DUEL10 '):
                row = line.split()
                players[int(row[2])].momentum = list(map(int, row[5:8]))
            if line.startswith('AT '):
                # Keep an empty profile column for unclassified attacks.
                row = line.split(' ')
                players[int(row[2])].record(row)
            if line.startswith('DRAW '):
                row = line.split()
                players[int(row[2])].draw(row)
            if line.startswith('LAYER '):
                row = line.split()
                side = int(row[2])
                players[side].layer(row, path.stem.split('+')[1-side])
            if line.startswith('--- PASS: TestLiveDuel'):
                passed = True
    if not passed or any(p.previous is None for p in players):
        raise ValueError(f'Incomplete duel in {path}')
    for player in players:
        player.finish_drawing(player.ticks)
    return players


def stats(root):
    result = defaultdict(list)
    for a, b, _ in schedule(False):
        players = read_trace(root / f'{a}+{b}.gz')
        for key, player in zip((a, b), players):
            result[key].append(player)
    return result


COLUMNS = ['entries', 'rapid', 'special', 'super', 'charge', 'counter', 'form']


def summary(games):
    distinct = set().union(*(p.attacks for p in games))
    counts = sum((p.counts for p in games), Counter())
    return [len(distinct)] + [counts[key] for key in COLUMNS]


def compare(args):
    before, after = stats(args.before), stats(args.after)
    with args.output.open('w', newline='') as stream:
        rows = csv.writer(stream, lineterminator='\n')
        headers = [f'{version} {name}' for version in ('v8', 'v9') for name in ['distinct'] + COLUMNS]
        rows.writerow(['Fighter', 'Samples'] + headers)
        for key in roster():
            rows.writerow([key, len(before[key])] + summary(before[key]) + summary(after[key]))


def duel_metrics(player, opponent):
    return [player.ticks, len(player.attacks), opponent.counts['loss']] + [player.counts[k] for k in EXCHANGE_FIELDS]


def exchanges(args):
    rows = []
    fields = ('ticks', 'distinct', 'opponent HP loss', *EXCHANGE_FIELDS)
    for a, b, _ in schedule(False, pairs_only=True):
        name = f'{a}+{b}.gz'
        before, after = (read_trace(root / name) for root in (args.before, args.after))
        for side, (key, enemy) in enumerate(((a, b), (b, a))):
            player = after[side]
            if player.momentum is None or len(player.momentum) != 3:
                raise ValueError('Missing mechanic counters for ' + name)
            counts = player.counts
            if counts['unexpected6'] or counts['unresolved'] or counts['borrowed'] > counts['replacement']:
                raise ValueError('Check drawing gaps for ' + key)
            rows.append([key, enemy] + duel_metrics(before[side], before[1-side]) +
                        duel_metrics(player, after[1-side]) + player.momentum)
    with args.output.open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        headers = [f'{v} {f}' for v in ('v9.0.1', 'v10') for f in fields]
        writer.writerow(['Fighter', 'Opponent'] + headers + ['Pursuits', 'Push blocks', 'Breakaways'])
        writer.writerows(sorted(rows))


def rounds(args):
    with args.output.open('w', newline='') as stream:
        rows = csv.writer(stream, lineterminator='\n')
        extra = ['Starts', 'Repeats', 'Distinct specials and supers', 'Most frequent technique state', 'Uses'] if args.pressure else []
        rows.writerow(['Fighter', 'Opponent', 'Ticks', 'End HP', 'Opponent HP',
                       'Longest borrowed state sequence', 'Distinct'] + COLUMNS + extra)
        for a, b, _ in schedule(True, pressure=args.pressure):
            left, right = read_trace(args.traces / f'{a}+{b}.gz')
            for key, enemy, p, other in [(a, b, left, right), (b, a, right, left)]:
                row = [key, enemy, p.ticks, p.life, other.life, p.longest] + summary([p])
                if args.pressure:
                    state, uses = p.techniques.most_common(1)[0] if p.techniques else ('', 0)
                    row += [p.counts['starts'], p.counts['repeats'], len(p.techniques), state, uses]
                rows.writerow(row)


def visibility(args):
    data = stats(args.traces)
    failures = []
    fields = ['unexpected6', 'unresolved', 'borrowed', 'replacement', 'blank', 'hidden']
    with args.output.open('w', newline='') as stream:
        rows = csv.writer(stream, lineterminator='\n')
        rows.writerow(['Fighter', 'Samples', 'Ticks', 'Distinct sprites', 'Unexpected blank action 6',
                       'Unresolved own', 'Unresolved borrowed', 'Matching replacement helper',
                       'Blank elements', 'Explicitly hidden'])
        for key in roster():
            games = data[key]
            if any(p.drawing is None for p in games):
                raise ValueError('Missing DRAW records for ' + key)
            counts = sum((p.counts for p in games), Counter())
            if counts['unexpected6'] or counts['unresolved'] or counts['borrowed'] > counts['replacement']:
                failures.append(key)
            poses = set().union(*(p.poses for p in games))
            rows.writerow([key, len(games), sum(p.ticks for p in games), len(poses)] +
                          [counts[name] for name in fields])
    if args.check and failures:
        raise ValueError('Review drawing gaps for ' + ', '.join(failures))



OUTCOMES = ('ticks', 'starts', 'repeats', 'special', 'super', 'charge', 'form', 'sequences',
            'hit', 'block_only', 'interrupted', 'follow_hits', 'escapes_resolved',
            'control_first', 'damage_within_12', 'pursuits', 'push_blocks', 'damage_taken')


def count_exchange(player, row):
    # MOVE11 stores a completed sequence, not the individual hits.
    if row[0] == 'ESCAPE':
        player.escape_at = int(row[2])
        player.counts['escapes_resolved'] += 1
        player.counts['control_first'] += row[4] == 'true'
        return
    hit, guard, interrupted = map(int, row[11:14])
    player.counts['sequences'] += 1
    player.counts['hit'] += hit
    player.counts['block_only'] += guard and not hit
    player.counts['interrupted'] += interrupted
    player.counts['follow_hits'] += hit and int(row[16]) > 0


def outcome_values(player):
    counts = player.counts.copy()
    counts['ticks'] = player.ticks
    counts['damage_taken'] = counts['loss']
    counts['pursuits'], counts['push_blocks'], _ = player.momentum
    return [counts[k] for k in OUTCOMES]


def measured_pair(path):
    pair = read_trace(path)
    if not any(player.counts['sequences'] for player in pair):
        raise ValueError(f'No complete MOVE11 observations for {path}')
    for player in pair:
        c = player.counts
        if c['unexpected6'] or c['unresolved'] or c['borrowed'] > c['replacement']:
            raise ValueError(f'Unresolved pose in {path}')
    return pair


def outcomes(args):
    rows = []
    for a, b, seed in schedule(False, pairs_only=True, pressure=args.pressure):
        name = f'{a}+{b}.gz'
        pairs = [measured_pair(root / name) for root in (args.before, args.after)]
        for side, (key, enemy) in enumerate(((a, b), (b, a))):
            values = [v for pair in pairs for v in outcome_values(pair[side])]
            rows.append([key, enemy, seed] + values)
    with args.output.open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        headers = [f'{v} {k}' for v in ('v10', 'v11') for k in OUTCOMES]
        writer.writerow(['Fighter', 'Opponent', 'Seed'] + headers)
        writer.writerows(sorted(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    play = sub.add_parser('run')
    for arg in ('engine', 'chars', 'runner', 'wasm', 'output'):
        play.add_argument(arg, type=Path)
    group = play.add_mutually_exclusive_group()
    group.add_argument('--extended', action='store_true')
    group.add_argument('--pairs-only', action='store_true', help='102 seeded pairings covering all 203 fighters')
    group.add_argument('--pressure', action='store_true', help='12 long regression matchups with seed 74')
    play.add_argument('--jobs', type=int, default=2)
    play.set_defaults(action=run)
    effects = sub.add_parser('abilities')
    for arg in ('engine', 'chars', 'runner', 'wasm'):
        effects.add_argument(arg, type=Path)
    effects.set_defaults(action=abilities)
    report = sub.add_parser('compare')
    for arg in ('before', 'after', 'output'):
        report.add_argument(arg, type=Path)
    report.set_defaults(action=compare)
    measured = sub.add_parser('outcomes')
    for arg in ('before', 'after', 'output'):
        measured.add_argument(arg, type=Path)
    measured.add_argument('--pressure', action='store_true')
    measured.set_defaults(action=outcomes)
    tactics = sub.add_parser('exchanges')
    for arg in ('before', 'after', 'output'):
        tactics.add_argument(arg, type=Path)
    tactics.set_defaults(action=exchanges)
    drawings = sub.add_parser('visibility')
    drawings.add_argument('traces', type=Path)
    drawings.add_argument('output', type=Path)
    drawings.add_argument('--check', action='store_true', help='fail on unexpected blanks or unresolved poses')
    drawings.set_defaults(action=visibility)
    extended = sub.add_parser('rounds')
    extended.add_argument('traces', type=Path)
    extended.add_argument('output', type=Path)
    extended.add_argument('--pressure', action='store_true')
    extended.set_defaults(action=rounds)
    args = parser.parse_args()
    args.action(args)


if __name__ == '__main__':
    main()
