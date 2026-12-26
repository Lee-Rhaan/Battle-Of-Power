#!/usr/bin/env python3
"""Install user-supplied, complete MUGEN archives without running their contents."""
import concurrent.futures
import hashlib, json, os, re, shutil, stat, sys, tempfile, zipfile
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
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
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
        # Extraction and staging share a volume. Keep just one copy of large archives.
        p.parent.rename(target)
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

def install_base(upstream, packs):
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

# Expansion archives are explicitly opted in via expansion.json. No network access.
EXPANSION_IDS = (
    'sanji','blackbeard','imu','shanks','mihawk','akainu','aokiji',
    'dragon','whitebeard','roger','garp','loki','kaido','rayleigh',
    'gaban','law','kid','saturn','mars','warcury','nusjuro','ju_peter',
    'naruto','sasuke','madara','itachi','minato','guy','obito','obito_war','kakashi','pain',
    'fujitora','doflamingo','lucci','ace','crocodile','kuma','katakuri','enel'
)


def repair_ichigo_actions(target, files):
    """Match the end helpers to the anim IDs already used in HOS Bankai and HOS Shikai."""
    air = find_relative(target, files['anim'])
    original = patched = air.read_bytes()
    # Keep the first action for each attack. Only the named end helpers reuse its ID.
    for label, old, new in (
        ('Explosion - Helper', 27550, 27560),
        ('Sword - Helper End', 31202, 31226),
        ('Sword - Helper II End', 31245, 31246),
    ):
        prefix = f'; {label}\r\n[Begin Action '.encode('ascii')
        patched = patched.replace(prefix + b'%d]' % old, prefix + b'%d]' % new, 1)
    # Pin the reviewed result so a different AIR file cannot be partially repaired.
    if hashlib.sha256(patched).hexdigest() != 'f6a66af5a95b8f8f3b83054842afa8009c4d71f4ea2dc63b783191d08e1f91db':
        raise ValueError('ichigo: unexpected AIR content after end helper repair')
    if patched != original:
        air.write_bytes(patched)

def stabilize_saitama(target, files):
    """Source-specific repair for the reviewed Stardust Style OPM pack."""
    cns=find_relative(target,files['cns']);cmd=find_relative(target,files['cmd'])
    # Salah replacement is prepared and checked separately; do not apply Stardust state edits.
    if sha256_file(cns)=='59d4ec802dcea8d5fb8eea03f36ddf9c6327d40b729dfb5285553f7ad6304597' and sha256_file(cmd)=='499b6f07528760fb75ebcfefb38c6c4be3b2ebde7305b80f4d9e32950c946061':
        return
    expected={cns:'531d8357484972e3786152a30f3533a286621e157343b8eb76d9448825fb0a92',cmd:'7ed0b788cc6d489cb8c33a792599387b1959ae46ccaf75d84802e234c9b09abf'}
    if any(hashlib.sha256(p.read_bytes()).hexdigest()!=h for p,h in expected.items()):
        raise ValueError('Saitama source changed: stability patch needs review')
    def edit(raw,n,fn):
        matches=list(re.finditer(r'(?im)^[ \t]*\[statedef\s+(-?\d+)\b[^\n]*\n',raw))
        indexes=[i for i,m in enumerate(matches) if int(m[1])==n]
        if len(indexes)!=1:raise ValueError(f'Saitama state {n}: expected one definition')
        i=indexes[0]; a=matches[i].start(); b=matches[i+1].start() if i+1<len(matches) else len(raw)
        return raw[:a]+fn(raw[a:b])+raw[b:]
    def replace(s,old,new,count=1):
        if s.count(old)!=count:raise ValueError('Saitama patch anchor mismatch: '+old)
        return s.replace(old,new)
    def ttl(s,n,t,extra=''):
        return s.rstrip()+f'\n\n[State {n}, BOP temporary helper lifetime]\ntype = DestroySelf\ntriggerall = IsHelper\ntrigger1 = Time >= {t}\ntrigger2 = RoundState != 2\ntrigger3 = Root, Life <= 0\n'+extra+'removeexplods = 1\nignorehitpause = 1\n\n'
    def no_repeat_pause(s):
        return replace(s,'type = pause\ntrigger1 = 1\ntime = 2\nmovetime = 2','type = pause\ntrigger1 = Time = 0\ntime = 2\nmovetime = 2')
    def ascent(s):
        return replace(replace(s,'y = -5\n','y = -12\n'),'trigger1 = pos y < -250\nvalue = 4003','trigger1 = pos y < -250\ntrigger2 = Time >= 40\nvalue = 4003')
    raw=cns.read_bytes().decode('latin1')
    raw=edit(raw,4000,lambda s:replace(replace(s,'time = 45','time = 20'),'trigger1 = animelem = 2\nvalue = 4001','trigger1 = animelem = 2\ntrigger2 = Time >= 50\nvalue = 4001'))
    raw=edit(raw,4001,lambda s:replace(s,'trigger1 = pos y < -250\nvalue = 4002','trigger1 = pos y < -250\ntrigger2 = Time >= 35\nvalue = 4002'))
    def phase2(s):
        # AssertSpecial already hides the background: the giant sprite is redundant.
        pattern=r'(?im)^\[state 0\]\ntype = explod\ntrigger1 = time = 0\nanim = 3040\nid = 3040\n(?:(?!^\[).)*?scale = 999999, 999999\n(?:(?!^\[).)*?(?=^\[)'
        s,n=re.subn(pattern,'',s,flags=re.S)
        if n!=1:raise ValueError('Saitama oversized background anchor missing')
        return ascent(no_repeat_pause(s))
    raw=edit(raw,4002,phase2)
    raw=edit(raw,4003,lambda s:replace(no_repeat_pause(s),'trigger1 = time > 0 && numhelper(4030) = 0\nvalue = 4004','trigger1 = time > 0 && numhelper(4030) = 0\ntrigger2 = Time >= 60\nvalue = 4004'))
    raw=edit(raw,4004,lambda s:replace(replace(replace(no_repeat_pause(s),'y = -1.25','y = -2.5'),'trigger1 = pos y < helper(4035), pos y + 90','triggerall = NumHelper(4035) > 0\ntrigger1 = pos y < helper(4035), pos y + 90'),'trigger2 = time = 200','trigger2 = Time >= 120'))
    def landing(s):
        s=replace(s,'trigger1 = time = 350','trigger1 = time = 45',5)
        s=replace(s,'triggerall = !animtime\ntrigger1 = anim = 4003\nvalue = 0','trigger1 = anim = 4003 && !animtime\ntrigger2 = Time >= 90\nvalue = 0')
        return replace(s,'type = posset\ntrigger1 = time = 45\ny = 0','type = posset\ntrigger1 = time >= 45\ny = 0')
    raw=edit(raw,4005,landing)
    raw=edit(raw,4030,lambda s:ttl(replace(s,'y = 5','y = 10'),4030,60,'trigger4 = Root, StateNo != 4003\n'))
    raw=edit(raw,4035,lambda s:ttl(replace(replace(replace(s,'y = 1.25','y = 2.5'),'var(1) >= 50 && numhelper(4040) = 0','var(1) >= 30 && numhelper(4040) = 0'),'var(1) = 50','var(1) >= 30',2),4035,120,'trigger4 = Root, StateNo != 4004\n'))
    raw=edit(raw,4040,lambda s:ttl(replace(replace(s,'trigger1 = time % 7 = 0','triggerall = Root, NumHelper(4050) < 4\ntrigger1 = Time < 120 && Time % 12 = 0'),'trigger1 = time = 300','trigger1 = Time >= 120'),4040,125))
    raw=edit(raw,4050,lambda s:ttl(replace(s,'trigger1 = time % 2 = 0','trigger1 = time % 5 = 0'),4050,120))
    raw=edit(raw,4055,lambda s:ttl(s,4055,20))
    raw=edit(raw,4080,lambda s:ttl(replace(replace(s,'scale = 1+time*.5, 1+time*.5','scale = cond(time < 50, 1+time*.06, 4), cond(time < 50, 1+time*.06, 4)'),'time = 100','time = 25'),4080,80))
    for n,t in ((1275,90),(40101,90)):raw=edit(raw,n,lambda s,n=n,t=t:ttl(s,n,t))
    commands=cmd.read_bytes().decode('latin1')
    for n,t in ((30000,120),(98010,90),(98000,90),(98120,90),(30802,120)):
        commands=edit(commands,n,lambda s,n=n,t=t:ttl(s,n,t))
    if 'scale = 999999, 999999' in raw or 'trigger1 = time = 350' in raw[raw.index('[statedef 4005]'):raw.index('[statedef 4030]')]:raise ValueError('Saitama repair verification failed')
    cns.write_bytes(raw.encode('latin1'));cmd.write_bytes(commands.encode('latin1'))
    print('Saitama stability repair: bounded cinematic, meteor effects and temporary helper lifetimes',flush=True)


def balance_garou(target):
    """Reviewed OPM pack: remove global hit evasion and bound the slash super."""
    expected={'IA.cns':'91c57fe5c241196f0e8bafdd6397e6d07c36bc33a4be6548c8af11aaefc29594','Specials.cns':'1d8f45495b733268e0abd9edfccccedc02636f6c2a8917bfd1d120abb3939d39'}
    sources={name:find_relative(target,name) for name in expected}
    for name,p in sources.items():
        if sha256_file(p)!=expected[name]:raise ValueError('Garou source changed: balance patch needs review: '+name)
    def edit(raw,n,fn):
        matches=list(re.finditer(r'(?im)^[ \t]*\[statedef\s+(-?\d+)\b[^\n]*\n',raw))
        indexes=[i for i,m in enumerate(matches) if int(m[1])==n]
        if len(indexes)!=1:raise ValueError(f'Garou state {n}: expected one definition')
        i=indexes[0];a=matches[i].start();b=matches[i+1].start() if i+1<len(matches) else len(raw)
        return raw[:a]+fn(raw[a:b])+raw[b:]
    def controllers(s,fn):
        return ''.join(fn(b) for b in re.split(r'(?im)(?=^[ \t]*\[state(?:def)?\b)',s))
    def field(b,key):
        m=re.search(r'(?im)^[ \t]*'+key+r'[ \t]*=[ \t]*([^;\r\n]+)',b)
        return m[1].strip().lower() if m else ''
    def set_field(b,key,value):
        result,n=re.subn(r'(?im)^([ \t]*'+key+r'[ \t]*=[ \t]*)[^;\r\n]+',lambda m:m[1]+value,b)
        if n!=1:raise ValueError('Garou field anchor mismatch: '+key)
        return result
    def neutral(b):
        typ=field(b,'type')
        if typ=='attackmulset':return set_field(b,'value','ifelse(var(2) = 1, 1.10, 0.95)')
        if typ=='defencemulset':return set_field(b,'value','ifelse(var(2) = 1, 0.95, 1.0)')
        if typ=='lifeadd':return set_field(b,'type','Null')
        if typ=='poweradd' and field(b,'value')=='3':return set_field(b,'value','1')
        return b
    ia=sources['IA.cns'].read_text(encoding='latin1')
    ia=edit(ia,-2,lambda s:controllers(s,neutral))
    def dodge(b):
        if field(b,'type')=='hitoverride' and field(b,'stateno')=='2335':return set_field(b,'type','Null')
        return b
    ia=edit(ia,-3,lambda s:controllers(s,dodge))
    if 'type=Null\ntrigger1=random%10' not in ia:raise ValueError('Garou dodge override anchor missing')
    raw=sources['Specials.cns'].read_text(encoding='latin1')
    def slash(b):
        t=field(b,'type')
        if t=='assertspecial' and field(b,'flag')=='unguardable':return set_field(b,'type','Null')
        if t=='helper' and field(b,'id')=='2340':
            b=set_field(b,'trigger1','MoveHit = 1 && NumHelper(2340) = 0 && NumHelper(2350) = 0')
            return b.rstrip()+'\npersistent = 0\n\n'
        if t=='changeanim':return set_field(b,'trigger1','Time = 47')
        if t=='changestate' and field(b,'value')=='2301':return set_field(b,'trigger1','Time >= 85')
        if t=='hitdef':return set_field(b,'damage','65, 5')
        return b
    raw=edit(raw,2300,lambda s:controllers(s,slash))
    def slash_helper(b):
        t=field(b,'type')
        if t=='assertspecial' and field(b,'flag')=='unguardable':return set_field(b,'type','Null')
        if t=='hitdef':
            b=set_field(b,'triggerall','Time < 60 && Time % 10 = 0')
            return set_field(b,'damage','18, 2')
        if t=='playsnd':return set_field(b,'trigger1','Time % 10 = 0')
        if t=='changestate' and field(b,'value')=='2355':return set_field(b,'trigger1','Time >= 60')
        return b
    raw=edit(raw,2350,lambda s:controllers(s,slash_helper))
    raw=edit(raw,2335,lambda s:controllers(s,lambda b:set_field(b,'trigger1','Time < 6') if field(b,'type')=='nothitby' else b))
    sources['IA.cns'].write_bytes(ia.encode('latin1'))
    sources['Specials.cns'].write_bytes(raw.encode('latin1'))
    print('Garou balance: removed global hit override, capped slash damage and duration, normalized passive modifiers',flush=True)


# These exact, source-reviewed Street Fighter scripts contain legacy CNS/command
# syntax despite noncanonical extensions. Keep the universal optimizer strict
# for every other source; normalize only the checksum-locked files we inspected.
STREET_FIGHTER_SCRIPT_ALIASES = {
    'akuma': ('st8', 'CONFIG.TXT', '.cns', '68dda3a57cddedd46585150444bb2adb26401624bb5b634dfd226536dd010cc9'),
    'oni': ('st8', 'CONFIG.TXT', '.cns', '68dda3a57cddedd46585150444bb2adb26401624bb5b634dfd226536dd010cc9'),
    'sagat': ('st5', 'Coding/xcostume.txt', '.cns', '13e3377dd704a27b13caf50455c1f961cfe4c7bf48bff2ac26b1cf0230071340'),
    'gouken': ('st6', 'config.txt', '.cns', 'b06f325fcdbdd0cc5bd48f3799ee6e1fc378f924586230842693301b3d3f327b'),
    'ken': ('cmd', 'Command.st', '.cmd', 'a12e87152c60d953e3f0b5f9008603fb71bee4b334846f349e2b3afc9e16acf3'),
}

def normalize_street_fighter_script(key, target, definition):
    reviewed = STREET_FIGHTER_SCRIPT_ALIASES.get(key)
    if reviewed is None:
        return
    field, expected, suffix, digest = reviewed
    files = read_def(definition).get('files', {})
    value = files.get(field, '')
    if value.casefold() != expected.casefold():
        raise ValueError(f'{key}: reviewed state/command reference changed: {field}')
    source = find_relative(target, value)
    if source.is_symlink() or not source.is_file() or sha256_file(source) != digest:
        raise ValueError(f'{key}: reviewed state/command content changed: {field}')
    destination = source.with_suffix(suffix)
    if any(p.name.casefold() == destination.name.casefold() for p in destination.parent.iterdir()):
        raise ValueError(f'{key}: canonical script filename collision')
    relative = destination.relative_to(target).as_posix()
    lines = definition.read_text(encoding='latin-1').splitlines()
    section = ''; count = 0
    for i, line in enumerate(lines):
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1].strip().lower()
        elif section == 'files' and '=' in stripped:
            k, _ = stripped.split('=', 1)
            if k.strip().lower() == field:
                lines[i] = k.strip() + ' = ' + relative
                count += 1
    if count != 1:
        raise ValueError(f'{key}: ambiguous reviewed script reference')
    source.rename(destination)
    definition.write_text('\n'.join(lines) + '\n', encoding='latin-1')
    if read_def(definition)['files'][field] != relative or sha256_file(destination) != digest:
        raise ValueError(f'{key}: state script normalization failed')
    print(f'{key}: normalized reviewed script {expected} -> {relative}', flush=True)


# Exact fingerprints of inspected, misnamed MUGEN data in the locked mega
# releases. Never relax the executable rejection for unknown files.
REVIEWED_MEGA_ALIASES = {
    'fused_zamasu_micheal': (
        ("common1.dll", ".cns", "fa10b8a4e81ca78e6a28e6cf904216faabb66d9a86392324ff83e0b01b971971"),
        ("AI.dat", ".cns", "3eb8f732c5671e499c664555c34c1ca4cd683d2125942cafa8290358f41e92b8"),
    ),
    'vegeta_majin_doly': (
        ("config.txt", ".cns", "9ddb9f83ffdf25586bf28d6f81fb7e34e389f125a317324e82d814e9ee4a23dc"),
    ),
    'champa_micheal': (
        ("common1.dll", ".cns", "c9b76ce74b424f112fd0405b6ec973dd108188eecd24cc9405d85cc52e3f3dd4"),
        ("AI.dat", ".cns", "384861dc60837582a5ac40e3d068d9c081f87e458b8dc14bbbfdabb4048fde44"),
    ),
    'gaara_kimisei': (
        ("common1.dll", ".cns", "a5280a0f4aab0014a0a16930153ee09f5198e21879382af61d5cc9faa3ced062"),
        ("AI.dat", ".cns", "f13a22bf7c77700570aa57b7ed678908c4f332efc6f6be3b6592e7cc2d4a0f46"),
    ),
    'janemba_knightmare': (
        ("-/-.dll", ".cns", "a6f5c9f7586a3633d906805a35a1a3a40f450e00f474a21a9d40234208786cfc"),
        ("-/-.dat", ".cns", "e8fdf7e56766535c9886cb3f3fe339dce723a7afff0702143357bb81b39f8a15"),
    ),
    'yoruichi_mee4': (
        ("add004basic.reb1", ".cns", "62589539550544a6a9b81bad72bca74851b8728d3027af8a885ce531b9967dd4"),
    ),
    'yoruichi_tybw_mounir': (
        ("add004basic.reb1", ".cns", "cc8f5f2c3a96765f54a0e00d25661eda89edf8b83026a377bd4dd7a8b030d16d"),
    ),
    'reverse_flash_kimisei': (
        ("common1.dll", ".cns", "f9167f10a01a639114b65e76b0b7551564385adc7cf5d6728c32d01ca2a8fa0b"),
        ("AI.dat", ".cns", "34af37fcdce2db9faaf3610bb820ef314234e1bd09bf1bda67ad8cfa3e3ecc98"),
    ),
    'sonic_2017x': (
        ("common1.dll", ".cns", "4a08902acf14f1dea3cfb3dba838017968f0871a200c67448cfd56c90a9d4c58"),
        ("AI.dat", ".cns", "f09ac60ec5a9deca5c0bc6a27960153b10cacee3cae2e9bc6dd4cb87f74bca89"),
    ),
    'furnace_sonic': (
        ("common1.dll", ".cns", "a4956505728f1e64737a91b690e17126b3171137a354dd0c4bc6fbbaf8b92f13"),
        ("AI.dat", ".cns", "e72ab80b74134cb82c384070670adfdd549e61f3e39deb309768b69864e36a2e"),
    ),
}

def normalize_mega_aliases(key, target, definition):
    reviewed = REVIEWED_MEGA_ALIASES.get(key, ())
    if not reviewed:
        return
    files = read_def(definition).get('files', {})
    replacements = {}
    for expected, suffix, digest in reviewed:
        fields = [field for field, value in files.items() if value.casefold() == expected.casefold()]
        if not fields:
            raise ValueError(f'{key}: reviewed alias no longer referenced: {expected}')
        if suffix == '.snd':
            valid_fields = all(field == 'sound' for field in fields)
        elif suffix == '.air':
            valid_fields = all(field == 'anim' for field in fields)
        else:
            valid_fields = all(field in ('cns', 'st', 'stcommon') or re.fullmatch(r'st\d+', field) for field in fields)
        if not valid_fields:
            raise ValueError(f'{key}: unexpected alias role: {expected}')
        source = find_relative(target, expected)
        if source.is_symlink() or not source.is_file() or sha256_file(source) != digest:
            raise ValueError(f'{key}: reviewed alias content changed: {expected}')
        if suffix == '.snd':
            with source.open('rb') as stream:
                valid_data = stream.read(12) == b'ElecbyteSnd\0'
        else:
            raw = source.read_bytes()
            header = rb'(?im)^\s*\[begin action\s+-?\d+\]' if suffix == '.air' else rb'(?im)^\s*\[(?:statedef|state|data|size|command|remap|defaults)\b'
            valid_data = not re.search(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]', raw) and bool(re.search(header, raw))
        if not valid_data:
            raise ValueError(f'{key}: alias is not supported MUGEN data: {expected}')
        # Keep original stems distinguishable, even where a common base name
        # is shared by multiple script types in the source archive.
        destination = source.with_name(source.stem + '_' + source.suffix[1:].lower() + suffix)
        if any(p.name.casefold() == destination.name.casefold() for p in destination.parent.iterdir()):
            raise ValueError(f'{key}: canonical alias collision')
        relative = destination.relative_to(target).as_posix()
        source.rename(destination)
        for field in fields:
            replacements[field] = relative
        print(f'{key}: verified MUGEN alias {expected} -> {relative}', flush=True)
    lines = definition.read_text(encoding='latin-1').splitlines()
    section = ''; seen = set()
    for i, line in enumerate(lines):
        stripped = line.split(';', 1)[0].strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1].strip().lower()
        elif section == 'files' and '=' in stripped:
            name, _ = stripped.split('=', 1)
            field = name.strip().lower()
            if field in replacements:
                if field in seen:
                    raise ValueError(f'{key}: ambiguous alias reference: {field}')
                lines[i] = name.strip() + ' = ' + replacements[field]
                seen.add(field)
    if seen != set(replacements):
        raise ValueError(f'{key}: alias reference rewrite incomplete')
    definition.write_text('\n'.join(lines) + '\n', encoding='latin-1')


def apply_mega_display_name(key, definition, row):
    # Preserve authored internal name, stable fighter ID and release hashes.
    if key != 'sonic_2017x':
        return
    label = 'Sonic.EXE (2017X)'
    lines = definition.read_text(encoding='latin-1').splitlines()
    info_start = next((i for i, line in enumerate(lines)
                       if line.split(';', 1)[0].strip().casefold() == '[info]'), None)
    if info_start is None:
        raise ValueError('sonic_2017x: missing Info section')
    end = next((i for i in range(info_start + 1, len(lines))
                if lines[i].split(';', 1)[0].strip().startswith('[')), len(lines))
    lines[info_start + 1:end] = [
        line for line in lines[info_start + 1:end]
        if line.split(';', 1)[0].partition('=')[0].strip().casefold() != 'displayname'
    ]
    lines.insert(info_start + 1, 'displayname = "' + label + '"')
    definition.write_text('\n'.join(lines) + '\n', encoding='latin-1')
    row['label'] = label


def install_expansion(upstream, packs, manifest_name='expansion.json', universal=False, manifest=None):
    manifest_path = packs / manifest_name
    if manifest is None:
        if not manifest_path.is_file():
            print('No expansion manifest: keeping existing roster.')
            return
        manifest = json.loads(manifest_path.read_text())
    if manifest.get('version') != 1 or not isinstance(manifest.get('fighters'), list):
        raise ValueError('Invalid expansion manifest')
    fighters = manifest['fighters']
    ids = [row['id'] for row in fighters]
    if len(ids) != len(set(ids)) or any(not valid_id(k) if universal else k not in EXPANSION_IDS for k in ids):
        raise ValueError('Invalid or duplicate expansion fighter ID')
    if universal:
        for row in fighters:validate_universal_row(row)
    # Retire Enel from all roster builds without modifying the locked release archives.
    fighters = [row for row in fighters if row['id'] != 'enel']
    ids = [row['id'] for row in fighters]
    if not ids: return
    status_path = upstream/'roster-status.json'
    status = json.loads(status_path.read_text())
    if not status.get('ready') or not status.get('roster'):
        raise ValueError('Install the existing Battle of Power roster first')
    if set(ids) & set(status['roster']): raise ValueError('Expansion would replace existing fighter')
    content=upstream/'content'; dest=content/'chars'; sel=content/'data/select.def'
    original=sel.read_text(encoding='latin-1')
    match=re.search(r'(?im)^\s*randomselect\s*(?:;[^\n]*)?$', original)
    if not match: raise ValueError('Expected existing randomselect entry')
    # Stage everything in temporary storage before changing the native roster.
    with tempfile.TemporaryDirectory(dir=content) as tmp:
        tmp=Path(tmp); staged=tmp/'chars'; staged.mkdir(); new={}; audit=[]
        def stage(row):
            key=row['id']
            if universal and 'archive' in row:
                archive=find_relative(packs,row['archive'])
                if not archive.is_file() or archive.is_symlink() or archive.suffix.lower()!='.zip' or not 0<archive.stat().st_size<=600*1024**2:raise ValueError(f'{key}: invalid incoming ZIP')
                if sha256_file(archive)!=row['sha256']:raise ValueError(f'{key}: archive hash mismatch')
            else:
                key=row['id']; parts=row['parts']; expected=row['sha256']
                if not isinstance(parts,list) or not 1<=len(parts)<=50: raise ValueError(f'{key}: invalid part count')
                archive=tmp/(key+'.zip'); h=hashlib.sha256()
                with archive.open('wb') as out:
                    for i, part in enumerate(parts,1):
                        name=f'{key}-{i:03d}.part'; path=packs/name
                        if part['file']!=name or not path.is_file() or path.is_symlink():
                            raise ValueError(f'{key}: missing or invalid {name}')
                        n=path.stat().st_size
                        if not 0<n<=20*1024**2 or n!=part['size']: raise ValueError(f'{name}: invalid size')
                        data=path.read_bytes()
                        if hashlib.sha256(data).hexdigest()!=part['sha256']: raise ValueError(f'{name}: hash mismatch')
                        out.write(data);h.update(data)
                if h.hexdigest()!=expected: raise ValueError(f'{key}: archive hash mismatch')
            archive_bytes=archive.stat().st_size
            try:ref=install(archive,key,staged)
            finally:
                if 'archive' not in row or not universal:archive.unlink()
            target=staged/key
            if universal:
                # Native director keys and the portrait loader use the DEF stem.
                selected=staged/ref;canonical=target/(key+'.def')
                if selected!=canonical:
                    if canonical.exists():raise ValueError(f'{key}: ambiguous canonical DEF')
                    selected.rename(canonical)
                ref=f'{key}/{key}.def'
                normalize_street_fighter_script(key, target, staged/ref)
                normalize_mega_aliases(key, target, staged/ref)
                apply_mega_display_name(key, staged/ref, row)
            if not ref.isascii() or any(c in ref for c in ',;\r\n'): raise ValueError(f'{key}: invalid roster reference')
            # Character packs are data, not native programs. Reject unexpected executables.
            banned={'.exe','.dll','.so','.dylib','.bat','.cmd.exe','.msi','.apk','.com','.scr','.ps1','.sh','.jar'}
            for f in target.rglob('*'):
                if f.is_file() and f.suffix.lower() in banned: raise ValueError(f'{key}: unexpected executable {f.name}')
            d=read_def(staged/ref); files=d['files']
            if universal:
                if not {'sprite','anim','cmd','cns'}<=files.keys():raise ValueError(f'{key}: incomplete definition')
                for field,value in files.items():
                    if not value:continue
                    if field=='stcommon' and value.casefold()=='common1.cns' and not (target/value).is_file():continue
                    if field in ('sprite','anim','cmd','cns','sound','stcommon') or re.fullmatch(r'(st\d*|pal\d+)',field):
                        if not find_relative(target,value).is_file():raise ValueError(f'{key}: missing {value}')
            for field in ('sprite','anim','cmd'):
                if not find_relative((staged/ref).parent,files[field]).is_file(): raise ValueError(f'{key}: missing {field}')
            with find_relative((staged/ref).parent,files['sprite']).open('rb') as f:
                if f.read(12)!=b'ElecbyteSpr\0': raise ValueError(f'{key}: invalid SFF signature')
            if files.get('sound'):
                with find_relative((staged/ref).parent,files['sound']).open('rb') as f:
                    if f.read(12)!=b'ElecbyteSnd\0': raise ValueError(f'{key}: invalid SND signature')
            if universal and key == 'saitama':stabilize_saitama(target,files)
            if universal and key == 'garou':balance_garou(target)
            if universal and key == 'ichigo':repair_ichigo_actions(target,files)
            return key,ref,{'id':key,'archiveBytes':archive_bytes,'installedBytes':sum(f.stat().st_size for f in target.rglob('*') if f.is_file()),'source':row.get('source',''),'author':d.get('info',{}).get('author',''),'universe':row.get('universe',''),'wave':row.get('wave',''),'label':row.get('label',''),**({'universal':True,'targetHeight':row.get('targetHeight'),'archiveSHA256':row['sha256']} if universal else {})}
        # Each verified ID owns its staging directory. Preserve manifest order.
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            for key,ref,record in pool.map(stage,fighters):
                new[key]=ref
                audit.append(record)
        # Existing motif currently offers 80 cells; fail rather than silently hide a fighter.
        motif=content/'data/ikemen1/system.def'
        if motif.is_file() and not universal:
            info=read_def(motif).get('select info',{})
            # read_def may include inline comments, stripped by parser.
            if 'rows' in info and 'columns' in info:
                if int(info['rows'])*int(info['columns']) < len(status['roster'])+len(new)+1:
                    raise ValueError('Character selection grid too small')
        if universal and len(status['roster'])+len(new)+1>320:raise ValueError('Native selection grid capacity reached (320 slots)')
        for key in new:
            if (dest/key).exists(): raise ValueError(f'{key}: destination already exists')
        for key in new:(staged/key).rename(dest/key)
        entries=''.join(f'{ref}, stages/stage0-720.def\n' for ref in new.values())
        # Retain stages, training dummy, options and existing fighter order.
        start=match.start(); insert=start
        while insert<len(original) and original[insert] in '\r\n': insert+=1
        sel.write_text(original[:insert]+entries+original[insert:],encoding='latin-1')
    status['roster'].update(new);status.setdefault('expansion',[]).extend(audit)
    status_path.write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps({'expansionInstalled':len(new),'rosterSize':len(status['roster']),'audit':audit}))

def main(upstream,packs):
    install_base(upstream,packs)
    install_expansion(upstream,packs)
    install_expansion(upstream,packs,'naruto-expansion.json')
    install_expansion(upstream,packs,'one-piece-expansion.json')
    install_universal(upstream,packs)

# Future packs opt in via an arbitrary safe ID, not a source-code whitelist.
def valid_id(k):
    return isinstance(k,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,47}',k) is not None and k not in ('training','randomselect')

def sha256_file(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def validate_universal_row(row):
    for k in ('universe','label'):
        v=row.get(k,'')
        if not isinstance(v,str) or not v.strip() or len(v)>80 or any(ord(c)<32 for c in v):raise ValueError(f"{row['id']}: invalid {k}")
    height=row.get('targetHeight')
    if height is not None and (isinstance(height,bool) or not isinstance(height,(float,int)) or not 45<=height<=115):raise ValueError(f"{row['id']}: invalid target height")
    if not re.fullmatch(r'[a-f0-9]{64}',row.get('sha256','')):raise ValueError(f"{row['id']}: invalid SHA256")
    if ('archive' in row)==('parts' in row):raise ValueError(f"{row['id']}: specify either archive or parts")
    if 'archive' in row:
        a=PurePosixPath(row['archive'])
        if len(a.parts)!=3 or a.parts[0]!='incoming' or a.suffix!='.zip' or a.stem!=row['id'] or '..' in a.parts or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,47}',a.parts[1]):raise ValueError(f"{row['id']}: invalid archive path")

RETIRED_UNIVERSAL={
    'goku_tta','black_frieza','oni','yoriichi','parallax',
    'superboy_prime','superman_red_son','constantine','supergirl_52','joker_society',
    'superman_elhuesos','spiderman_mvc','miles_morales','cyborg','blue_beetle','general_zod',
    'superman_planeptune','hulk_dano','hulk_world_breaker','ghost_rider','daredevil',
    'thor_knightmare','punisher','iron_man_mk50','thanos','toguro_arxhie',
}

def install_universal(upstream,packs):
    # All future manifest entries are combined and validated in one atomic staged pass.
    rows=[]
    for manifest in sorted(packs.glob('universal-*.json')):
        if manifest.is_symlink():raise ValueError('Symlink manifest')
        data=json.loads(manifest.read_text())
        if data.get('version')!=1 or not isinstance(data.get('fighters'),list):raise ValueError('Invalid '+manifest.name)
        rows.extend(data['fighters'])
    existing={r['id'] for r in rows}
    incoming=packs/'incoming'
    if incoming.exists():
        for z in sorted(incoming.glob('*/*.zip')):
            if z.is_symlink() or z.parent.is_symlink() or incoming.is_symlink():raise ValueError('Symlink incoming pack')
            if z.stem in existing:
                # Explicit metadata can refer to exactly this ZIP, not a second source.
                if not any(r.get('archive')==z.relative_to(packs).as_posix() and r['id']==z.stem for r in rows):raise ValueError('Duplicate source: '+z.stem)
                continue
            rows.append({'id':z.stem,'label':z.stem.replace('_',' ').title(),'universe':z.parent.name.replace('-',' ').replace('_',' ').title(),'wave':'universal','archive':z.relative_to(packs).as_posix(),'sha256':sha256_file(z)})
    # Retire specific fighters without rewriting shared, checksum-locked release bundles.
    rows=[row for row in rows if row['id'] not in RETIRED_UNIVERSAL]
    if rows:install_expansion(upstream,packs,'universal-generated.json',True,{'version':1,'fighters':rows})

def pack_command():
    # Desktop/CI convenience: make web-upload-friendly checksummed parts from a ZIP.
    import argparse
    p=argparse.ArgumentParser(description='Prepare a single future character ZIP for GitHub upload')
    p.add_argument('archive',type=Path);p.add_argument('id');p.add_argument('universe');p.add_argument('output',type=Path);p.add_argument('--label');p.add_argument('--height',type=float,default=None)
    a=p.parse_args(sys.argv[2:]);key=a.id
    if not valid_id(key) or a.archive.suffix.lower()!='.zip' or not a.archive.is_file() or a.archive.stat().st_size>600*1024**2:raise ValueError('Invalid ZIP or ID')
    with tempfile.TemporaryDirectory() as t:
        dest=Path(t);install(a.archive,key,dest) # Verify real character archive without executing it.
    row={'id':key,'universe':a.universe,'label':a.label or key.replace('_',' ').title(),'wave':'universal','targetHeight':a.height,'sha256':sha256_file(a.archive),'parts':[]};validate_universal_row(row)
    a.output.mkdir(parents=True,exist_ok=True)
    manifest=a.output/f'universal-{key}.json'
    if manifest.exists() or list(a.output.glob(key+'-*.part')):raise ValueError('Output already exists; use empty directory')
    with a.archive.open('rb') as f:
        for i,b in enumerate(iter(lambda:f.read(20*1024**2),b''),1):
            name=f'{key}-{i:03d}.part';(a.output/name).write_bytes(b);row['parts'].append({'file':name,'size':len(b),'sha256':hashlib.sha256(b).hexdigest()})
    manifest.write_text(json.dumps({'version':1,'fighters':[row]},indent=2)+'\n');print(manifest)

def prepare_workspace(arguments):
    # Both build and audit use fixed checkout locations. Never pass arbitrary
    # command-line paths through to the roster installer.
    workspace = Path.cwd().resolve()
    upstream = workspace / '_fiiight'
    packs = workspace / 'mugen-packs'
    if len(arguments) != 2 or Path(arguments[0]) != Path('_fiiight') or Path(arguments[1]) != Path('mugen-packs'):
        raise ValueError('Expected _fiiight and mugen-packs in the current workspace')
    if any(p.is_symlink() or not p.is_dir() for p in (upstream, packs)):
        raise ValueError('Expected local checkout directories')
    main(upstream, packs)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='pack':pack_command()
    else:prepare_workspace(sys.argv[1:])

