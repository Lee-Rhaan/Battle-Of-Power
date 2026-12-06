#!/usr/bin/env python3
"""Install user-supplied, complete MUGEN archives without running their contents."""
import hashlib, json, re, shutil, stat, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath

def extract(zippath, dst):
    with zipfile.ZipFile(zippath) as z:
        infos=z.infolist()
        if len(infos)>20000 or sum(x.file_size for x in infos)>600*1024**2:
            raise ValueError(f'{zippath}: archive too large')
        seen=set()
        for item in infos:
            p=PurePosixPath(item.filename.replace('\\','/'))
            if p.is_absolute() or '..' in p.parts or ':' in str(p) or stat.S_ISLNK(item.external_attr>>16):
                raise ValueError(f'Unsafe ZIP entry {item.filename}')
            if item.is_dir(): continue
            key=str(p).casefold()
            if key in seen: raise ValueError(f'Duplicate ZIP path {p}')
            seen.add(key)
            out=dst.joinpath(*p.parts);out.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as src, out.open('wb') as target: shutil.copyfileobj(src,target)

def read_def(p):
    sections={}; section=''
    for line in p.read_text(encoding='latin-1').splitlines():
        line=line.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'): section=line[1:-1].strip().lower()
        elif '=' in line:
            k,v=line.split('=',1);sections.setdefault(section,{})[k.strip().lower()]=v.strip().strip('"')
    return sections

def candidates(root):
    return [(p,read_def(p)) for p in root.rglob('*') if p.is_file() and p.suffix.lower()=='.def' and '__MACOSX' not in p.parts]

def find_relative(parent, value):
    q=PurePosixPath(value.replace('\\','/'))
    if q.is_absolute() or '..' in q.parts or ':' in str(q): raise ValueError(f'External file reference {value}')
    path=parent
    for part in q.parts:
        exact=path/part
        if exact.exists(): path=exact; continue
        matches=[x for x in path.iterdir() if x.name.casefold()==part.casefold()] if path.is_dir() else []
        if len(matches)!=1: raise FileNotFoundError(value)
        path=matches[0]
    return path

def install(source, key, dest):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        if source.is_file(): extract(source,root)
        else:
            for p in source.rglob('*'):
                if p.is_symlink(): raise ValueError(f'Symlink in {source}')
            shutil.copytree(source,root,dirs_exist_ok=True)
        choices=[(p,d) for p,d in candidates(root) if {'sprite','anim','cmd'}<=d.get('files',{}).keys()]
        if not choices: raise ValueError(f'{key}: no complete character DEF found')
        match=[(p,d) for p,d in choices if key in (p.stem+' '+d.get('info',{}).get('name','')+' '+d.get('info',{}).get('displayname','')).lower()]
        if len(match)==1: chosen=match[0]
        elif len(choices)==1: chosen=choices[0]
        else: raise ValueError(f'{key}: multiple character definitions; keep only the desired DEF')
        p,d=chosen; files=d['files']; required=['sprite','anim','cmd']; required += [k for k in files if re.fullmatch(r'(cns|st\d*|sound|pal\d+)',k) and files[k] and not (k=='stcommon' or files[k].lower()=='common1.cns')]
        if not any(k=='cns' or k.startswith('st') for k in required): raise ValueError(f'{key}: CNS/state files missing')
        for k in required:
            if not find_relative(p.parent,files[k]).is_file(): raise ValueError(f'{key}: missing {files[k]}')
        target=dest/key
        if target.exists(): shutil.rmtree(target)
        shutil.copytree(p.parent,target)
        # Keep original filenames; Linux case mismatch in a DEF is normalized.
        selected=target/p.name
        lines=selected.read_text(encoding='latin-1').splitlines(); section=''
        for i,line in enumerate(lines):
            stripped=line.split(';',1)[0].strip()
            if stripped.startswith('[') and stripped.endswith(']'): section=stripped[1:-1].strip().lower()
            elif section=='files' and '=' in stripped:
                k,v=stripped.split('=',1); value=v.strip().strip('"')
                if value:
                    try: actual=find_relative(target,value).relative_to(target).as_posix();lines[i]=k.strip()+' = '+actual
                    except (FileNotFoundError, ValueError): pass
        selected.write_text('\n'.join(lines)+'\n',encoding='latin-1')
        return f'{key}/{p.name}'

def install_split_roster(upstream, packs):
    manifest_path = packs / 'bop-roster.json'
    parts = list(packs.glob('bop-roster-*.part'))
    if not manifest_path.is_file():
        if parts: raise ValueError('Missing bop-roster.json; upload the entire split roster.')
        return False
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('version') != 1: raise ValueError('Unsupported roster manifest')
    expected = {'luffy': 'luffy/luffy.def', 'zoro': 'zoro/zoro.def', 'zoro_d': 'zoro_d/zoro_d.def'}
    if manifest.get('roster') != expected: raise ValueError('Unexpected roster definitions')
    entries = manifest['parts']
    if not 1 <= len(entries) <= 30: raise ValueError('Invalid number of roster parts')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp); archive = root/'roster.zip'; digest = hashlib.sha256()
        with archive.open('wb') as target:
            for i, item in enumerate(entries, 1):
                name = f'bop-roster-{i:03d}.part'
                if item['file'] != name: raise ValueError('Roster parts must be in sequence')
                path = packs / name
                if not path.is_file(): raise ValueError(f'Missing {name}')
                if path.stat().st_size != item['size'] or not 0 < item['size'] <= 20*1024**2:
                    raise ValueError(f'Wrong size for {name}')
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() != item['sha256']: raise ValueError(f'Checksum failed: {name}')
                target.write(data); digest.update(data)
        if digest.hexdigest() != manifest['sha256']: raise ValueError('Roster archive checksum failed')
        extracted = root/'extracted'; extracted.mkdir(); extract(archive, extracted)
        content = upstream/'content'; dest = content/'chars'; dest.mkdir(parents=True, exist_ok=True)
        # Verify all required files again before moving a character into the build.
        for key, ref in expected.items():
            src = extracted/'chars'/key; d = read_def(extracted/'chars'/ref); files = d['files']
            if not {'sprite','anim','cmd','cns'} <= files.keys(): raise ValueError(f'{key}: incomplete character')
            for k, v in files.items():
                if not v: continue
                if k == 'stcommon' and v.lower() == 'common1.cns' and not (src/v).is_file():
                    # Daniel's Zoro uses the stock engine common states.
                    if not any((folder/name).is_file() for folder in (upstream/'engine/data', content/'data') for name in ('common1.cns','common1.cns.zss')):
                        raise ValueError(f'{key}: engine common1.cns missing')
                    continue
                if k in ('sprite','anim','cmd','cns','stcommon','sound') or re.fullmatch(r'(st\d*|pal\d+)', k):
                    if not find_relative(src,v).is_file(): raise ValueError(f'{key}: missing {v}')
            target = dest/key
            if target.exists(): shutil.rmtree(target)
            shutil.copytree(src,target)
        # Use the prepared roster with a training dummy and bundled stages.
        (content/'data').mkdir(exist_ok=True)
        shutil.copy2(extracted/'data/select.def', content/'data/select.def')
    status = {'ready':True,'roster':expected,'engine':'Ikemen GO WebAssembly / fiiight','note':'User-provided original character scripts and assets; live gameplay compatibility not yet verified.'}
    (upstream/'roster-status.json').write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps(status)); return True

def main(upstream, packs):
    if install_split_roster(upstream, packs): return
    content=upstream/'content'; dest=content/'chars'; dest.mkdir(parents=True,exist_ok=True)
    sources={k:next((p for p in [packs/(k+'.zip'),packs/k] if p.exists()),None) for k in ['luffy','zoro']}
    roster={}
    if any(sources.values()) and not all(sources.values()): raise ValueError('Supply both luffy and zoro packs in mugen-packs/ or neither for demo mode.')
    if all(sources.values()):
        for key,src in sources.items(): roster[key]=install(src,key,dest)
        sel=content/'data'/'select.def'; text=sel.read_text(encoding='latin-1')
        # Retain upstream stage selection and options; replace only roster entries.
        start=re.search(r'^\s*\[Characters\]\s*$',text,re.M|re.I);end=re.search(r'^\s*\[ExtraStages\]\s*$',text,re.M|re.I)
        if not start or not end or start.end()>end.start(): raise ValueError('Upstream select.def structure changed')
        entries='\n'+''.join(f'{v}, stages/stage0-720.def\n' for v in roster.values())+'randomselect\n\n'
        sel.write_text(text[:start.end()]+entries+text[end.start():],encoding='latin-1')
    status={'ready':len(roster)==2,'roster':roster,'engine':'Ikemen GO WebAssembly / fiiight','note':'Demo roster' if not roster else 'Archive-defined moves, forms and AI; runtime compatibility not guaranteed.'}
    (upstream/'roster-status.json').write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps(status))
if __name__=='__main__': main(Path(sys.argv[1]),Path(sys.argv[2]))
