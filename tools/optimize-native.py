#!/usr/bin/env python3
"""Battle of Power browser performance patch. Run on CI, never on the uploads."""
import argparse, hashlib, io, json, re, struct, wave, zipfile
from pathlib import Path, PurePosixPath


def snd_entries(data):
    if data[:11] != b'ElecbyteSnd' or len(data) < 24:
        raise ValueError('Invalid SND signature')
    count, offset = struct.unpack_from('<II', data, 16)
    if count > 100000 or offset < 24 or offset > len(data):
        raise ValueError('Invalid SND directory')
    first = offset
    for i in range(count):
        if offset + 16 > len(data): raise ValueError('Truncated SND header')
        nxt, size, group, number = struct.unpack_from('<IIii', data, offset)
        end = offset + 16 + size
        if end > len(data): raise ValueError('Truncated SND clip')
        if i+1 < count and (nxt < end or nxt >= len(data)): raise ValueError('Invalid next SND offset')
        yield group, number, data[offset+16:end]
        offset = nxt


def optimize_wave(payload):
    # Python 3.12 ships audioop. Keep original low-rate mono clips byte-for-byte.
    import audioop
    with wave.open(io.BytesIO(payload), 'rb') as src:
        channels, width, rate, frames, compression, _ = src.getparams()
        if compression != 'NONE' or channels not in (1,2) or width not in (1,2,3,4):
            return payload
        if channels == 1 and rate <= 24000: return payload
        pcm = src.readframes(frames)
    # WAV 8-bit samples are unsigned; audioop expects signed samples.
    if width == 1: pcm = audioop.bias(pcm, 1, -128)
    if width != 2: pcm = audioop.lin2lin(pcm, width, 2)
    if channels == 2: pcm = audioop.tomono(pcm, 2, .5, .5)
    out_rate = min(rate, 24000)
    if out_rate != rate: pcm, _ = audioop.ratecv(pcm, 2, 1, rate, out_rate, None, 1, 1)
    out = io.BytesIO()
    with wave.open(out, 'wb') as dst:
        dst.setnchannels(1); dst.setsampwidth(2); dst.setframerate(out_rate); dst.writeframes(pcm)
    result = out.getvalue()
    return result if len(result) < len(payload) else payload


def optimize_snd(path):
    original = path.read_bytes()
    entries = list(snd_entries(original))
    first = struct.unpack_from('<I', original, 20)[0]
    out = bytearray(original[:first]); changed = 0
    for group, number, clip in entries:
        try: new = optimize_wave(clip)
        except (wave.Error, EOFError, ValueError): new = clip
        changed += new != clip
        nxt = len(out) + 16 + len(new)
        out.extend(struct.pack('<IIii', nxt, len(new), group, number)); out.extend(new)
    rebuilt = list(snd_entries(out))
    assert [(g,n) for g,n,_ in entries] == [(g,n) for g,n,_ in rebuilt], 'Sound ID mismatch'
    # Validate durations and every rewritten PCM file before replacing the staged copy.
    for (_,_,a),(_,_,b) in zip(entries, rebuilt):
        if a == b: continue
        with wave.open(io.BytesIO(a)) as wa, wave.open(io.BytesIO(b)) as wb:
            assert abs(wa.getnframes()/wa.getframerate()-wb.getnframes()/wb.getframerate()) <= .002
    if len(out) < len(original):
        path.write_bytes(out); after = len(out)
    else: after = len(original); changed = 0
    return {'file':path.name,'before':len(original),'after':after,'clips':len(entries),'converted':changed}


def prepare(upstream):
    # Only Luffy is changed by default; the two proven Zoro packs remain untouched.
    report=[]
    for path in sorted((upstream/'content/chars/luffy').glob('*')):
        if path.suffix.lower()=='.snd':
            report.append(optimize_snd(path))
    (upstream/'bop-audio-report.json').write_text(json.dumps(report,indent=2))
    print('Audio optimization:',json.dumps(report))


def stage_check(z, names):
    roster=names.get('data/select.def')
    if not roster: raise ValueError('Missing data/select.def')
    stages=set()
    for line in z.read(roster).decode('latin-1').splitlines():
        line=line.split(';',1)[0]
        for path in re.findall(r'(stages[/\\][^,;\r\n]+?\.def)',line,re.I):
            stages.add(path.replace('\\','/').strip())
    if not stages: raise ValueError('No stages found in select.def')
    for stage in sorted(stages):
        actual=names.get(stage.casefold())
        if not actual: raise ValueError('Missing stage: '+stage)
        section=''; sprite_refs=[]
        for line in z.read(actual).decode('latin-1').splitlines():
            line=line.split(';',1)[0].strip()
            if line.startswith('['): section=line.strip('[]').strip().lower()
            elif '=' in line and section=='bgdef':
                key,value=line.split('=',1)
                if key.strip().lower()=='spr' and value.strip(): sprite_refs.append(value.strip().strip('"').replace('\\','/'))
        for ref in sprite_refs:
            rel=str(PurePosixPath(stage).parent/ref)
            if ref.casefold() not in names and rel.casefold() not in names:
                raise ValueError(f'{stage}: missing sprite archive {ref}')
    return sorted(stages)


def once(source, anchor, replacement, label):
    if source.count(anchor)!=1: raise ValueError('Upstream changed: '+label+' (patch not applied)')
    return source.replace(anchor,replacement,1)


def patch_shell(web):
    fs=web/'fs-shim.js'; text=fs.read_text()
    text=once(text,'if (l.compSize === 0 && l.size === 0) {', '''if (l.asset) {
                                try {
                                        const raw = await globalThis.BOPAssets.read(l.asset, path);
                                        globalThis.BOPAssets.phase(path, "Decoding assets");
                                        if (l.method === 0) data = raw.slice();
                                        else if (l.method === 8) data = await inflateRaw(raw);
                                        else throw new Error("Unsupported asset compression: " + path);
                                        if (data.length !== l.size || crc32(data) !== l.crc) {
                                                await globalThis.BOPAssets.evict(l.asset);
                                                throw new Error("Asset checksum failed: " + path);
                                        }
                                } catch (err) {
                                        globalThis.BOPAssets.report(path, err);
                                        throw err;
                                } finally { globalThis.BOPAssets.done(path); }
                        } else if (l.compSize === 0 && l.size === 0) {''','lazy hydration')
    text=once(text,'globalThis.mountZipIndex = mountZipIndex;', '''globalThis.mountBopAssets = async function (mountPoint) {
                const manifest = await globalThis.BOPAssets.manifest();
                mountPoint = absPath(mountPoint);
                mkdirAt(mountPoint);
                for (const dir of manifest.dirs || []) mkdirAt(mountPoint + "/" + dir);
                let files = 0;
                for (const e of manifest.entries) {
                        setFileAt(mountPoint + "/" + e.path, makeLazyFile({
                                asset: e, compSize: e.bytes, size: e.raw, method: e.method, crc: e.crc
                        }));
                        lazyState.files++;
                        lazyState.bytes += e.bytes;
                        files++;
                }
                const restored = restoreSaves();
                return { lazy: true, files, restored, total: manifest.total };
        };
        globalThis.mountZipIndex = mountZipIndex;''','manifest mount')
    fs.write_text(text)
    main=web/'main.js'; text=main.read_text()
    text=once(text,'mountZipIndex("content.zip", "/ikemen", { onProgress: dlProgress })','globalThis.mountBopAssets("/ikemen")','boot loader')
    # Only the engine binary is intercepted, not arbitrary fetches or save data.
    if text.count('fetch("ikemen.wasm")') != 2: raise ValueError('Upstream changed: wasm fetch')
    text=text.replace('fetch("ikemen.wasm")','globalThis.BOPAssets.engine()')
    text=once(text,'overlay.classList.add("hidden");','overlay.classList.add("hidden");\n                globalThis.BOPAssets.ready();','ready notification')
    main.write_text(text)
    html=web/'index.html'; text=html.read_text()
    text=once(text,'<script src="main.js"></script>','<script src="bop-assets.js"></script>\n<script src="main.js"></script>','script order')
    text=text.replace('<h1>IKEMEN GO</h1>','<h1>BATTLE OF POWER</h1>').replace('content="Ikemen GO"','content="Battle of Power"')
    html.write_text(text)


def package(web):
    blobs=web/'asset-blobs'; blobs.mkdir(exist_ok=True)
    entries=[]; dirs=[]; seen=set()
    with zipfile.ZipFile(web/'content.zip') as z, (web/'content.zip').open('rb') as source:
        names={e.filename.casefold():e.filename for e in z.infolist() if not e.is_dir()}
        stages=stage_check(z,names)
        for e in z.infolist():
            path=e.filename; p=PurePosixPath(path)
            if p.is_absolute() or '..' in p.parts or '\\' in path: raise ValueError('Unsafe ZIP path: '+path)
            if e.is_dir():
                dirs.append(path.rstrip('/')); continue
            if path.casefold() in seen: raise ValueError('Duplicate asset path: '+path)
            seen.add(path.casefold())
            if e.compress_type not in (0,8) or e.flag_bits&1: raise ValueError('Unsupported ZIP entry: '+path)
            source.seek(e.header_offset); header=source.read(30)
            if header[:4]!=b'PK\x03\x04': raise ValueError('Bad local header')
            name_len,extra_len=struct.unpack_from('<HH',header,26)
            source.seek(name_len+extra_len,1)
            raw=source.read(e.compress_size)
            if len(raw)!=e.compress_size: raise ValueError('Truncated ZIP entry')
            sha=hashlib.sha256(raw).hexdigest(); target=blobs/(sha+'.bin')
            if not target.exists(): target.write_bytes(raw)
            entries.append({'path':path,'bytes':e.compress_size,'raw':e.file_size,'method':e.compress_type,'crc':e.CRC,'sha':sha})
    wasm=web/'ikemen.wasm'; engine={'sha':hashlib.sha256(wasm.read_bytes()).hexdigest(),'bytes':wasm.stat().st_size}
    manifest={'version':1,'entries':entries,'dirs':dirs,'total':sum(e['bytes'] for e in entries),'engine':engine,'stages':stages}
    (web/'bop-manifest.json').write_text(json.dumps(manifest,separators=(',',':')),encoding='utf-8')
    patch_shell(web)
    # The original ZIP is retained as an explicit ?eager=1 diagnostic fallback.
    print(f'Published {len(entries)} indexed files, {len(list(blobs.iterdir()))} unique blobs, {len(stages)} checked stages')


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('action',choices=['prepare','package']); parser.add_argument('path',type=Path); args=parser.parse_args()
    (prepare if args.action=='prepare' else package)(args.path)
