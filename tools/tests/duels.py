"""Run independent headless CPU duels against an installed, patched WASM engine."""
import argparse
import csv
import gzip
import os
import random
import re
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


def roster():
    with ROSTER.open() as stream:
        return [row['Fighter'] for row in csv.DictReader(stream)]


def schedule(extended):
    keys = roster()
    random.Random(220 if extended else 89).shuffle(keys)
    # With an odd roster one fighter plays on each side in different duels.
    for a, b in zip(keys[:(len(keys)+1)//2], keys[len(keys)//2:]):
        yield a, b, 319 if extended else 0
    if not extended:
        for i, key in enumerate(keys):
            yield key, keys[(i+1) % len(keys)], 74


def prepare(installed, root):
    for key in roster():
        folder = installed / key
        if not (folder / (key + '.def')).is_file():
            raise FileNotFoundError(folder)
        for source in folder.rglob('*'):
            if not source.is_file() or source.suffix.lower() in {'.sff', '.snd', '.act'}:
                continue
            dest = root / source.relative_to(installed)
            dest.parent.mkdir(exist_ok=True, parents=True)
            if source.suffix.lower() == '.def':
                dest.write_bytes(MEDIA.sub(b'', source.read_bytes()))
            else:
                dest.symlink_to(source.resolve())


def run(args):
    limit = ROUND if args.extended else LIMIT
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
            list(pool.map(play, schedule(args.extended)))


class Player:
    """Count entries once across hit pause, repeated damage and animation changes."""

    def __init__(self):
        self.previous = None
        self.ticks = self.life = self.borrowed = self.longest = 0
        self.attacks = {}
        self.counts = Counter()

    def record(self, row):
        tick, side, state = map(int, row[1:4])
        own = int(row[15]) == side
        self.life = int(row[6])
        if not own:
            if not self.previous or self.previous[1]:
                self.borrowed = tick
            self.longest = max(self.longest, tick - self.borrowed + 1)
        elif self.previous and not self.previous[1]:
            self.longest = max(self.longest, tick - self.borrowed)
        self.ticks = tick + 1
        changed = self.previous != (state, own)
        self.previous = state, own
        if not own or not changed:
            return
        kind = row[13]
        self.counts[kind] += 1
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
            if line.startswith('AT '):
                # Keep an empty profile column for unclassified attacks.
                row = line.split(' ')
                players[int(row[2])].record(row)
            if line.startswith('--- PASS: TestLiveDuel'):
                passed = True
    if not passed or any(p.previous is None for p in players):
        raise ValueError(f'Incomplete duel in {path}')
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


def rounds(args):
    with args.output.open('w', newline='') as stream:
        rows = csv.writer(stream, lineterminator='\n')
        rows.writerow(['Fighter', 'Opponent', 'Ticks', 'End HP', 'Opponent HP',
                       'Longest borrowed state sequence', 'Distinct'] + COLUMNS)
        for a, b, _ in schedule(True):
            left, right = read_trace(args.traces / f'{a}+{b}.gz')
            for key, enemy, p, other in [(a, b, left, right), (b, a, right, left)]:
                rows.writerow([key, enemy, p.ticks, p.life, other.life, p.longest] + summary([p]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    play = sub.add_parser('run')
    for arg in ('engine', 'chars', 'runner', 'wasm', 'output'):
        play.add_argument(arg, type=Path)
    play.add_argument('--extended', action='store_true')
    play.add_argument('--jobs', type=int, default=2)
    play.set_defaults(action=run)
    report = sub.add_parser('compare')
    for arg in ('before', 'after', 'output'):
        report.add_argument(arg, type=Path)
    report.set_defaults(action=compare)
    extended = sub.add_parser('rounds')
    extended.add_argument('traces', type=Path)
    extended.add_argument('output', type=Path)
    extended.set_defaults(action=rounds)
    args = parser.parse_args()
    args.action(args)


if __name__ == '__main__':
    main()
