"""Build v11 move evidence using the installed CNS and calibration duels."""
import csv
import gzip
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE / 'engine/combat-samples.csv'
FIELDS = ('fighter', 'form', 'state', 'attempts', 'hits', 'blocks', 'interruptions',
          'air_tries', 'air_hits', 'near', 'far', 'height', 'startup', 'last_box',
          'duration', 'damage', 'meter', 'follow_from')


def samples(folders):
    """Count complete attack sequences. Never treat a missing contact as a confirmed miss."""
    groups = defaultdict(list)
    for folder in folders:
        for path in sorted(Path(folder).glob('*.gz')):
            keys = path.stem.split('+')
            passed = False
            with gzip.open(path, 'rt', errors='replace') as stream:
                for line in stream:
                    if line.startswith('--- PASS: TestLiveDuel'):
                        passed = True
                    if line.startswith('MOVE11 '):
                        side, form, state, *row = map(int, line.split()[1:])
                        groups[keys[side], max(0, form), state].append(row)
            if not passed:
                raise ValueError(f'Incomplete duel {path}')
    return groups


def median(rows, index):
    return int(statistics.median([r[index] for r in rows if r[index] > 0] or [0]))


def summarize(rows):
    # x, y, air, first box, last box, contact, duration, hit, guard,
    # interrupted, damage, meter, previous confirmed attack
    contacts = [r for r in rows if r[5]]
    hits = [r for r in rows if r[7]]
    complete = [r for r in rows if not r[9]]
    links = Counter(r[12] for r in hits if r[12])
    link = min(links, key=lambda n: (-links[n], n), default=0)
    return (len(rows), len(hits), sum(r[8] and not r[7] for r in rows), sum(r[9] for r in rows),
            sum(r[2] for r in rows), sum(r[2] for r in hits),
            min((r[0] for r in contacts), default=0), max((r[0] for r in contacts), default=0),
            max((abs(r[1]) for r in contacts), default=0),
            median(rows, 3) or median(contacts, 5), median(complete, 4), median(complete, 6),
            median(hits, 10), median(rows, 11), link)


def calibrate(folders, dest):
    groups = samples(folders)
    if not groups:
        raise ValueError('No MOVE11 samples')
    with dest.open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(FIELDS)
        for key, rows in sorted(groups.items()):
            writer.writerow((*key, *summarize(rows)))


def numeric(value):
    return int(value) if re.fullmatch(r'\d{1,8}', value) else 0


def details(fighter):
    """Resolve literal animation and damage evidence. Dynamic scripts retain unknowns."""
    field = fighter.api['_bop25_field']
    animations, damage, variants = {}, {}, {}
    for blocks in fighter.blocks.values():
        for _, _, state, kind, header, body in blocks:
            if state is None or state < 0:
                continue
            if kind == 'statedef':
                animations[state] = numeric(field(body, 'anim'))
            elif 'BOP41 avatar eligible' in header:
                variants[numeric(header.split('eligible')[-1].strip(' ]\r\n'))] = state
            elif field(body, 'type').lower() in ('hitdef', 'projectile'):
                amount = numeric(field(body, 'damage').split(',')[0].strip())
                damage[state] = max(amount, damage.get(state, 0))
    return animations, damage, variants


def specifications(fighter, moves):
    animations, damage, variants = details(fighter)
    targets = set(moves) | fighter.ranked.keys() | variants.keys()
    targets.update(fighter.inputs.keys() & fighter.hits.keys())
    for state in sorted(targets & fighter.states):
        yield state, (animations.get(state, 0), fighter.costs.get(state, 0),
                      damage.get(state, 0), variants.get(state, 0))


def profile_source(tables, path=CALIBRATION):
    """Generate typed tables in the engine checkout. No CSV parsing during fights."""
    measured = defaultdict(list)
    with path.open() as stream:
        rows = csv.reader(stream)
        if tuple(next(rows)) != FIELDS:
            raise ValueError('Unexpected combat sample schema')
        for key, form, state, *stats in rows:
            if key in tables:
                measured[key].append((f'{{{int(form)},{int(state)}}}', tuple(map(int, stats))))
    lines = ['package main']
    for name, signature, records in [('bopSpecs', 'int32]bopSpec', tables),
                                     ('bopRecords', 'bopSlot]bopRecord', measured)]:
        lines.append(f'var {name}=map[string]map[{signature}{{')
        for key, entries in sorted(records.items()):
            items = ','.join(f'{n}:{{{",".join(map(str, values))}}}' for n, values in entries)
            lines.append(f'{json.dumps(key)}:{{{items}}},')
        lines.append('}')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    calibrate(args.folders, args.out)
