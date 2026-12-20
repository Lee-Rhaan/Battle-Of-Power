"""Fit a stable drawing profile to a fighter, independent of skin or pose."""
import json
from functools import lru_cache
import math
import re
import shutil
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ACCENTS = ROOT / 'engine/fighter_accents.json'
CELS = ROOT / 'engine/cels'
PUBLISHED_CELS = 'bop-ui/cels'
GO_PACKAGE = 'package main'


def lz5_pixels(payload, count):
    """Read a bounded SFF2 LZ5 sample, including the recycled fourth offset."""
    if not 0 < count <= 1024**2:
        raise ValueError('Unexpected sample dimensions')
    stream = iter(payload)
    result = bytearray()
    offset_bits = bits = 0
    try:
        while len(result) < count:
            flags = next(stream)
            for bit in range(8):
                if len(result) == count:
                    break
                token = next(stream)
                if not flags & (1 << bit):
                    run = token >> 5 or next(stream) + 8
                    result.extend(bytes([token & 31]) * run)
                    continue
                distance, length, offset_bits, bits = lz5_reference(token, stream, offset_bits, bits)
                if distance > len(result):
                    raise ValueError('Invalid LZ5 reference')
                for _ in range(length):
                    result.append(result[-distance])
    except StopIteration as exc:
        raise ValueError('Incomplete LZ5 sprite') from exc
    if len(result) != count:
        raise ValueError('LZ5 sprite exceeds its dimensions')
    return bytes(result)


def lz5_reference(token, stream, carry, bits):
    if token & 63 == 0:
        return (token << 2) + next(stream) + 1, next(stream) + 3, carry, bits
    length = (token & 63) + 1
    carry |= (token & 192) >> bits
    if bits == 6:
        return carry + 1, length, 0, 0
    return next(stream) + 1, length, carry, bits + 2


def palette_metrics(image):
    """Measure visible color only. Transparent padding must not count as ink."""
    if image is None or image.width * image.height > 4 * 1024**2:
        return None
    colors = image.getcolors(65536)
    if not colors:
        return None
    visible = [(count, rgba[:3]) for count, rgba in colors if rgba[3] >= 128]
    total = sum(count for count, _ in visible)
    if total < 8 or len(visible) < 2:
        return None
    ink = vivid = 0
    best = 0
    accent = '#89dfff'
    for count, rgb in visible:
        red, green, blue = rgb
        if 0.24 * red + 0.66 * green + 0.10 * blue < 52:
            ink += count
        saturation = (max(rgb) - min(rgb)) / 255
        vivid += count * saturation
        score = math.sqrt(count) * saturation * max(rgb)
        if score > best:
            best = score
            accent = '#%02x%02x%02x' % rgb
    return dict(ink=round(ink / total, 4), chroma=round(vivid / total, 4),
                colors=len(visible), accent=accent)


def profile(height, sample, accent=None):
    # A short sprite has fewer pixels to describe eyes and hair. Limit
    # diagonal joining for these and limit contrast on ink-heavy costumes.
    if not 0 < height <= 8192:
        raise ValueError('Invalid standing height')
    ink = sample['ink'] if sample else 0.33
    chroma = sample['chroma'] if sample else 0.28
    detail = min(1, max(0, (height - 36) / 68))
    grade = [0.63 + 0.32 * detail, 0.74 - 0.57 * ink, 1.14 - 0.13 * chroma]
    return dict(grade=[round(x, 4) for x in grade],
                accent=accent or (sample or {}).get('accent', '#89dfff'))


def ambient(image):
    from PIL import Image
    # A broad sky sample keeps the key light constant when the camera pans.
    sky = image.crop((0, 0, image.width, image.height // 2)).convert('RGB')
    rgb = sky.resize((1, 1), resample=Image.Resampling.BOX).getpixel((0, 0))
    return [round(0.19 + (v / 255) * 0.66, 4) for v in rgb]


def go_vector(values):
    return '[3]float32{' + ','.join(map(str, values)) + '}'


def sheet_rects(path, rects):
    """Validate and inset sampling to the outer pixel centres to avoid atlas bleed."""
    from PIL import Image
    if not rects:
        raise ValueError('Empty HD sheet ' + path.name)
    with Image.open(path, formats=['WEBP']) as image:
        if image.is_animated or image.mode != 'RGBA' or max(image.size) > 4096:
            raise ValueError('Expected a transparent still WebP sheet ' + path.name)
        width, height = image.size
        alpha = image.getchannel('A')
        for x, y, w, h in rects:
            if min(x, y) < 0 or min(w, h) < 2 or x+w > width or y+h > height:
                raise ValueError('Frame outside HD sheet ' + path.name)
            mask = alpha.crop((x, y, x+w, y+h))
            low, high = mask.getextrema()
            solid = mask.point([0]*128 + [255]*128).getbbox()
            if low > 28 or high < 240 or not solid or solid[3] < h - 6:
                raise ValueError('Transparent margins and grounded feet required in ' + path.name)
            yield [(x+.5)/width, (y+.5)/height, (w-1)/width, (h-1)/height]


def sheet_frames(path, rects, poses):
    # Group only by unique source IDs, in AIR order. Repeated frames and
    # backwards playback still show the same drawing on the return stroke.
    if not poses:
        raise ValueError('No matching poses for ' + path.name)
    uvs = list(sheet_rects(path, rects))
    for i, (group, number, *body) in enumerate(poses):
        uv = uvs[i * len(uvs) // len(poses)]
        region = ','.join(f'{v:.8f}' for v in uv)
        source = ','.join(map(str, body))
        yield f'{{{group},{number}}}:{{[4]float32{{{region}}},[5]float32{{{source}}}}},'


def compile_sheets(upstream, roster, report):
    """Match complete actions to AIR IDs and publish only installed sheets."""
    import hashlib
    sheets = sheet_catalog()
    folder = upstream/PUBLISHED_CELS
    folder.mkdir(parents=True, exist_ok=True)
    lines = [GO_PACKAGE, 'var bopSheets = map[string]map[int32]bopSheet{']
    previews = {}
    for key in sorted(roster.intersection(sheets)):
        if not re.fullmatch(r'[a-z0-9_-]+', key):
            raise ValueError('Invalid sheet owner')
        # Never mix partial HD poses and the original artwork in a fight.
        complete = report[key].get('coverage', {}).get('ready', False)
        if complete:
            lines.append(json.dumps(key) + ':{')
        for action, rects in sheets[key].items():
            index = int(action)
            path = CELS/f'{key}-{index}.webp'
            poses = report[key]['actions'][action]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
            name = f'{path.stem}-{digest}.webp'
            report[key].setdefault('sheets', {})[action] = name
            frames = list(sheet_frames(path, rects, poses))
            if complete:
                lines.append(f'{index}:{{"{name}",map[[2]int32]bopCel{{')
                lines.extend(frames)
                lines.append('}},')
            if action == '0':
                previews[key] = [name, rects]
            if complete or action == '0':
                shutil.copyfile(path, folder/name)
        if complete:
            lines.append('},')
    (folder/'index.json').write_text(json.dumps(previews, separators=(',', ':')))
    lines.append('}')
    (upstream/'engine/src/bop_sheets_js.go').write_text('\n'.join(lines)+'\n')


def air_actions(text):
    """Collect distinct source sprites in playback order, including repeated and aliased actions."""
    actions = {}
    current = None
    for line in text.splitlines():
        line = line.partition(';')[0].strip()
        if line.startswith('['):
            header = re.match(r'(?i)\[\s*begin\s+action\s+(\d+)\s*\]', line)
            current = actions.setdefault(int(header[1]), {}) if header else None
        elif current is not None and line and line[0] in '-0123456789':
            match = re.match(r'^(-?\d+)\s*,\s*(-?\d+)\s*,\s*-?\d+\s*,\s*-?\d+\s*,\s*-?\d+', line)
            if match:
                pair = (int(match[1]), int(match[2]))
                if -1 not in pair:
                    current[pair] = None
    return {str(action): list(pairs) for action, pairs in actions.items() if pairs}


def coverage(actions, sizes, sheets):
    # AIR includes projectile and effect actions as well as character bodies.
    # A conservative inventory also counts SFF-only IDs that RemapSprite may
    # select at runtime. Never infer full coverage from named states alone.
    referenced = {pair for pairs in actions.values() for pair in pairs}
    known = {pair for pair, dim in sizes.items() if dim and pair[0] != 9000}
    missing = sorted(set(actions).difference(sheets), key=int)
    return dict(actions=len(actions), referenced=len(referenced), unreferenced=len(known - referenced),
                missingActions=missing, ready=bool(actions) and not missing and known == referenced)


def measure_actions(key, text, sizes, boxes, decode):
    sheets = sheet_catalog().get(key, {})
    actions = air_actions(text)
    stats = coverage(actions, sizes, sheets)
    selected = {}
    for action, rects in sheets.items():
        poses = [pair for pair in actions.get(action, ()) if sizes.get(pair)]
        if not poses or (action != '0' and len(poses) != len(rects)):
            raise ValueError(f'{key} action {action} needs one drawing per distinct pose')
        selected[action] = poses
    extra = {pair for poses in selected.values() for pair in poses if pair not in boxes}
    if extra:
        decode(extra)
    frames = {a: pose_anchors(poses, sizes, boxes) for a, poses in selected.items()}
    return dict(actions=frames, coverage=stats)


def pose_anchors(pairs, sizes, boxes):
    poses = []
    for pair in dict.fromkeys(pairs):
        w, h = sizes[pair]
        left, top, right, bottom = boxes.get(pair, (0, 0, w, h))
        poses.append([*pair, (left + right) / 2, top, bottom - top, w, h])
    return poses


@lru_cache(maxsize=1)
def sheet_catalog():
    return json.loads((CELS/'sheets.json').read_text())


MOTION = ROOT / 'engine/motion'


def fit_motion_rect(mask, rect):
    """Remove only the narrow export gutter. Never touch the source anchors."""
    x, y, w, h = rect
    bounds = mask.crop((x, y, x+w, y+h)).getbbox()
    if not bounds:
        return rect
    left, top, right, bottom = bounds
    # Preserve deliberate negative space and tiny props. Cap each side
    # independently so a narrow drawing keeps its vertical alignment.
    if max(left, top, w-right, h-bottom) > 5:
        return rect
    left, top = min(left, w//30), min(top, h//30)
    right, bottom = min(w-right, w//30), min(h-bottom, h//30)
    return [x+left, y+top, w-left-right, h-top-bottom]


def motion_page(path, expected, target, rows):
    from PIL import Image
    import hashlib
    with Image.open(path, formats=['WEBP']) as page:
        if list(page.size) != expected or max(expected) > 2048 or page.mode != 'RGBA' or page.is_animated:
            raise ValueError('Invalid motion page ' + str(path))
        # bopIllustration discards alpha <= .11. Fit only those invisible
        # borders while this page is decoded, before any match can start.
        mask = page.getchannel('A').point(lambda a: 255 if a > 28 else 0)
        for row in rows:
            row[9:] = fit_motion_rect(mask, row[9:])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    name = f'{path.parent.name}-motion-{path.stem}-{digest}.webp'
    shutil.copyfile(path, target/name)
    return name


def motion_rows(atlas):
    seen = set()
    for row in sorted(atlas['frames']):
        if len(row) != 13 or not all(type(v) is int and 0 <= v <= 65535 for v in row):
            raise ValueError('Invalid motion record')
        group, number, w, h, left, top, width, height, page, x, y, dx, dy = row
        pair = group, number
        if pair in seen or not 0 <= page < len(atlas['pages']):
            raise ValueError('Duplicate sprite or unknown motion page')
        seen.add(pair)
        bw, bh = atlas['pages'][page]
        if min(width, height, dx, dy) < 1:
            raise ValueError('Invalid motion rectangle')
        if left + width > w or top + height > h or x + dx > bw or y + dy > bh:
            raise ValueError('Motion rectangle exceeds its page or source canvas')
        yield row


def motion_frames(atlas):
    """Sorted fixed-width records for bopAtlas.pose. Aliases can share a rectangle."""
    for row in motion_rows(atlas):
        yield struct.pack('>13H', *row)


def publish_motion_pages(folder, atlas, target):
    rows = [[] for _ in atlas['pages']]
    for row in motion_rows(atlas):
        rows[row[8]].append(row)
    return [motion_page(folder/f'{i}.webp', size, target, rows[i])
            for i, size in enumerate(atlas['pages'])]


def compile_motion(upstream, report):
    """Match the original sprite file before publishing pose-preserving remasters."""
    target = upstream/PUBLISHED_CELS
    catalog = {}
    lines = [GO_PACKAGE, 'var bopMotion = map[string]bopAtlas{']
    for manifest in sorted(MOTION.glob('*/atlas.json')):
        key = manifest.parent.name
        if key not in report or report[key].get('coverage', {}).get('ready'):
            continue
        atlas = json.loads(manifest.read_text())
        if atlas['sff'] != report[key].get('sourceDigest'):
            print(f'Skipping {key} motion art for a different sprite archive')
            continue
        pages = publish_motion_pages(manifest.parent, atlas, target)
        if not pages or not atlas['frames']:
            raise ValueError('Empty motion set for ' + key)
        catalog[key] = pages
        report[key]['motion'] = {'pages': pages, 'sprites': len(atlas['frames'])}
        files = ','.join(map(json.dumps, pages))
        # Store the index in the WASM data section. Avoid allocating one map
        # per fighter and thousands of map entries before the game starts.
        table = b''.join(motion_frames(atlas))
        escaped = ''.join(f'\\x{byte:02x}' for byte in table)
        sizes = ','.join(f'{{{w},{h}}}' for w, h in atlas['pages'])
        lines.append(f'{json.dumps(key)}:{{[]string{{{files}}},[][2]int32{{{sizes}}},"{escaped}"}},')
    lines.append('}')
    (target/'motion.json').write_text(json.dumps(catalog, separators=(',', ':')))
    (upstream/'engine/src/bop_motion_js.go').write_text('\n'.join(lines)+'\n')


def compile_roster(upstream, roster, scales):
    """Compile from the installed roster so future imports follow the same path."""
    if not roster or set(scales) != set(roster):
        raise ValueError('Fighter art coverage differs from installed roster')
    accents = json.loads(ACCENTS.read_text())
    report = {}
    lines = [GO_PACKAGE, 'var bopFighterArt = map[string]bopProfile{']
    for key in sorted(roster):
        info = scales[key]['art']
        material = profile(info['height'], info['sample'], accents.get(key))
        report[key] = {**info, **material}
        rgb = bytes.fromhex(material['accent'][1:])
        if len(rgb) != 3:
            raise ValueError('Invalid fighter accent for ' + key)
        color = [round(0.12 + 0.88 * channel / max(1, max(rgb)), 4) for channel in rgb]
        lines.append(f'{json.dumps(key)}:{{{go_vector(material["grade"])},{go_vector(color)}}},')
    lines.append('}')
    (upstream/'engine/src/bop_fighter_profiles_js.go').write_text('\n'.join(lines)+'\n')
    compile_sheets(upstream, set(roster), report)
    compile_motion(upstream, report)
    (upstream/'bop-fighter-art.json').write_text(json.dumps(report, indent=2)+'\n')
    samples = sum(row['sample'] is not None for row in report.values())
    print(f'Fighter art: {len(report)} profiles, {samples} sampled palettes, '
          f'{len(report)-samples} geometry-based grades', flush=True)
    return report


def audit_table(report, path):
    """Write an inventory of artwork and source references, including effect animations."""
    import csv
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['Fighter', 'Source actions', 'Referenced sprites', 'Stance drawings',
                         'Other drawings', 'Missing actions', 'Ready for combat'])
        for key, row in sorted(report.items()):
            info = row['coverage']
            art = sheet_catalog().get(key, {})
            writer.writerow([key, info['actions'], info['referenced'], len(art.get('0', [])),
                             sum(len(v) for k, v in art.items() if k != '0'),
                             len(info['missingActions']), 'yes' if info['ready'] else 'no'])


def verify_motion(upstream, report):
    folder = upstream/PUBLISHED_CELS
    motion = json.loads((folder/'motion.json').read_text())
    expected = {key for key, row in report.items() if 'motion' in row}
    if expected != motion.keys():
        raise ValueError(f'Motion catalog differs from fighter report {sorted(expected ^ motion.keys())}')
    source = (upstream/'engine/src/bop_motion_js.go').read_text()
    for key, pages in motion.items():
        info = report[key]['motion']
        if (not pages or info['pages'] != pages or info['sprites'] < 1 or
                any(name not in source or not (folder/name).is_file() for name in pages)):
            raise ValueError('Incomplete motion set for ' + key)
    return len(motion)


def verify(upstream, table=None):
    roster = set(json.loads((upstream/'roster-status.json').read_text())['roster'])
    report = json.loads((upstream/'bop-fighter-art.json').read_text())
    if not roster or roster != set(report):
        raise ValueError(f'Incomplete fighter art report {sorted(roster ^ set(report))}')
    generated = (upstream/'engine/src/bop_fighter_profiles_js.go').read_text()
    drawings = (upstream/'engine/src/bop_sheets_js.go').read_text()
    sheets = sheet_catalog()
    folder = upstream/PUBLISHED_CELS
    previews = json.loads((folder/'index.json').read_text())
    motion_count = verify_motion(upstream, report)
    for key, row in report.items():
        ready = row.get('coverage', {}).get('ready', False)
        if ready != (json.dumps(key) + ':' in drawings):
            raise ValueError('Inconsistent full moveset coverage for ' + key)
        for action in sheets.get(key, {}):
            filename = row.get('sheets', {}).get(action)
            if action == '0' and previews.get(key, [None])[0] != filename:
                raise ValueError('Invalid fighter preview for ' + key)
            if not filename or (ready and filename not in drawings):
                raise ValueError('Missing compiled HD sheet for ' + key)
            if (ready or action == '0') and not (folder/filename).is_file():
                raise ValueError('Missing published artwork for ' + key)
        if row['sprites'] < 1 or len(row['grade']) != 3 or json.dumps(key) + ':' not in generated:
            raise ValueError('Missing generated fighter art for ' + key)
    ready = sum(row.get('coverage', {}).get('ready', False) for row in report.values())
    print(f'Verified {len(roster)} profiles, {len(roster.intersection(sheets))} illustrated stances, '
          f'{motion_count} sprite-based motion packs, {ready} complete action-sheet sets')
    if table is not None:
        audit_table(report, table)
    return ready == len(roster)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Check the installed roster against the generated WebGL profiles')
    parser.add_argument('upstream', type=Path)
    parser.add_argument('--report', type=Path, help='Write a spreadsheet of roster art coverage')
    parser.add_argument('--require-complete', action='store_true',
                        help='Fail if any fighter is missing illustrated moves')
    args = parser.parse_args()
    if not verify(args.upstream, args.report) and args.require_complete:
        parser.error('Incomplete illustrated movesets. See bop-fighter-art.json for missing actions.')
