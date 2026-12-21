"""Small, offline regression tests for incremental packaging and cache promotion."""
import configparser
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
import zipfile


def tool(name):
    path = Path(__file__).resolve().parents[1] / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


native = tool('optimize-native')
arenas = tool('arena_pack')
portraits = tool('portraits/install')
build_cache = tool('build-cache-v3')
promotion = tool('build-promotion-v4')
cloud = tool('cloudflare-assets')
prepare = tool('prepare-native')


class IncrementalBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, BOP_MEDIA_CACHE='.bop-media-cache',
                                     BOP_RANGE_CACHE='.bop-range-cache'))
        self.addCleanup(native.previous_zip_entries.cache_clear)

    def test_release_label_and_browser_revision(self):
        site = Path.cwd()
        web = site / 'native'
        web.mkdir()
        (site / 'index.html').write_text('launcher')
        (web / 'index.html').write_text('<script src="bop-assets.js"></script>'
                                        '<script src="main.js"></script>')
        assets = Path(__file__).resolve().parents[2] / 'bop-assets.js'
        self.assertIn(f"COMBAT_REV='{native.GAME_VERSION}'", assets.read_text())
        (web / 'bop-assets.js').write_bytes(assets.read_bytes())
        (web / 'bop-worker.js').write_text('// fixture')
        (web / 'bop-manifest.json').write_text('{}')
        with patch.dict(os.environ, GITHUB_REF='refs/pull/123/merge', GITHUB_RUN_NUMBER='456'):
            native.finalize(site)
        build = json.loads((site / 'build.json').read_text())
        self.assertEqual(build['pullRequest'], 123)
        self.assertEqual(build['run'], '456')
        self.assertEqual(build['version'], native.GAME_VERSION)

    def test_ogg_page_crc_and_stable_audio_conversion(self):
        self.assertEqual(native.ogg_crc(b'123456789'),0x89a1897f)
        if os.getenv('BOP_FAST_DEFLATE')!='1':return
        import wave
        data=io.BytesIO()
        with wave.open(data,'wb') as clip:
            clip.setparams((2,2,44100,0,'NONE','NONE'))
            clip.writeframes(bytes(44100*4))
        source=data.getvalue()
        snd=bytearray(24)
        snd[:11]=b'ElecbyteSnd'
        struct.pack_into('<II',snd,16,1,24)
        snd.extend(struct.pack('<IIii',40+len(source),len(source),2,4)+source)
        path=Path('voice.snd')
        encodings=[]
        for _ in range(2):
            path.write_bytes(snd)
            self.assertEqual(native.modern_snd(path)['ogg'],1)
            encodings.append(path.read_bytes())
        self.assertEqual(*encodings)
        payload=next(native.snd_entries(encodings[0]))[2]
        self.assertEqual(native.ogg_duration(payload,24000),1)
        subprocess.run(['ffmpeg','-v','error','-xerror','-i','pipe:0','-f','null','-'],input=payload,check=True)

    @unittest.skipUnless(importlib.util.find_spec("soundfile"), "requires libsndfile")
    def test_long_stereo_voice_uses_bounded_writes(self):
        # Same channel count, rate, width and odd frame count as Broly 10010,0.
        import wave
        frames=6388483
        data=io.BytesIO()
        with wave.open(data,'wb') as clip:
            clip.setparams((2,1,22050,0,'NONE','NONE'))
            clip.writeframes(bytes([128,145])*frames)
        result=native.encode_clip(data.getvalue())
        self.assertEqual(result[:4],b'OggS')
        self.assertEqual(native.ogg_duration(result,22050),frames/22050)
        self.assertTrue(native.verify_vorbis(result,2,22050,frames*4))

    def test_menu_definition_carries_native_selection_metadata(self):
        folder=Path('content/chars/hero')
        folder.mkdir(parents=True)
        definition=folder/'hero.def'
        definition.write_text('[Files]\nsprite = hero.sff\ncns = hero.cns')
        (folder/'hero.cns').write_text('[Size]\nxscale = .7\nyscale = .75\n')
        header=bytearray(68)
        header[15]=2
        struct.pack_into('<II',header,44,68,3)
        for group,index in [(1,3),(2,4),(1,1)]:
            header.extend(struct.pack('<HH12x',group,index))
        (folder/'hero.sff').write_bytes(header)
        native.write_menu_profiles(Path('.'))
        info=prepare.read_def(definition)['bopmenu']
        self.assertEqual(info,dict(palettes='1,3',xscale='.7',yscale='.75'))

    def test_embedded_costumes_survive_placeholder_overrides(self):
        folder=Path('hero')
        folder.mkdir()
        definition=folder/'hero.def'
        sprite=folder/'hero.sff'
        definition.write_text('[Files]\nsprite = hero.sff\nPal1 = bad.act\npal2 = alt.act\n')
        # A non-zero table index and a non-256 colour palette like Shunsui's.
        data=bytearray(68)
        data[15]=2
        struct.pack_into('<III',data,44,68,3,116)
        for slot in (0,1,2):
            data.extend(struct.pack('<4HII',1,slot,32,0,0,128))
        rgb=bytes(range(96))
        data.extend(b''.join(rgb[i:i+3]+bytes([255]) for i in range(0,96,3)))
        sprite.write_bytes(data)
        (folder/'bad.act').write_bytes(rgb.ljust(768,bytes(1)))
        (folder/'alt.act').write_bytes(bytes(range(256))*3)
        native.preserve_sprite_colors(folder,native.bop27_def(folder),sprite)
        refs=native.bop27_def(folder)
        self.assertNotIn('pal1',refs)
        self.assertEqual(refs['pal2'],'alt.act')
        self.assertEqual(sprite.read_bytes(),data)
        self.assertTrue(native.palette_placeholder(bytes([0,255,0])*256,bytes(data[116:])))
        self.assertFalse(native.palette_placeholder(bytes(768),bytes(data[116:])))
        self.assertFalse(native.palette_placeholder(bytes([0,255,0])*256,bytes(128)))

    def test_navigation_handoff_keeps_recovery_and_selected_archives(self):
        web=Path('_site/native')
        web.mkdir(parents=True)
        entries=[]
        for i,key in enumerate(['first','second','pain','other']):
            path='chars/'+key+'/test.sff'
            parts=[dict(parent=path,sha=h*64) for h in ['a',str(i)]]
            entries.extend([dict(path=path,sha='b'*64,rangeBytes=i+1,ranges=parts),*parts])
        groups=[dict(id=key,kind='fighter',paths=['chars/'+key+'/test.sff'])
                for key in ['first','second','pain','other']]
        manifest=dict(entries=entries,groups=groups,engine={'gzipSha':'c'*64})
        (web/'bop-manifest.json').write_text(json.dumps(manifest))
        out=Path('exclude')
        build_cache.navigation_assets(web.parent,out)
        self.assertEqual(out.read_text(),'_site/native/asset-blobs/'+'3'*64+'.bin\n')

    def test_animation_pages_survive_staging_and_pages_pruning(self):
        site, stage, cache = Path('site'), Path('stage'), Path('cache')
        native_root = site/'native'
        folder = native_root/cloud.CELS
        folder.mkdir(parents=True)
        (native_root/'asset-blobs').mkdir()
        sheet = b'motion page from the native cache'
        sha = cloud.digest(sheet)
        name = f'hero-motion-0-{sha[:16]}.webp'
        (folder/name).write_bytes(sheet)
        (folder/'portrait.webp').write_bytes(b'portrait')
        cloud.writejson(folder/'motion.json', {'hero':[name]})
        payload = bytes(cloud.THRESHOLD)
        asset = cloud.digest(payload)
        (native_root/'asset-blobs'/(asset+'.bin')).write_bytes(payload)
        entry = dict(path='chars/hero/hero.sff',sha=asset,bytes=len(payload))
        cloud.writejson(cloud.manifest(site), dict(version=2,entries=[entry],engine=dict(gzipSha='a'*64)))
        shutil.copytree(native_root, cache)
        old = cloud.digest(b'prior')
        old_name = f'hero-motion-0-{old[:16]}.webp'
        remote = dict(schema=1,base=cloud.HOST,blobs={},motion={old_name:dict(sha=old,bytes=5)})
        previous = dict(version=2,buildId='previous',remoteAssets=remote)
        cloud.prepare(site,stage,previous)
        self.assertEqual((stage/'deploy-required').read_text(),'true')
        dest = stage/'public/assets'
        self.assertEqual(cloud.readjson(dest.parent/'manifest.json')['parts'],
                         {old:5,sha:len(sheet),asset:len(payload)})
        cloud.prune(site)
        self.assertFalse((folder/name).exists())
        self.assertTrue((folder/'motion.json').is_file())
        self.assertEqual((folder/'portrait.webp').read_bytes(),b'portrait')
        self.assertEqual((dest/(sha+'.bin')).read_bytes(),sheet)
        with patch.object(cloud,'fetch',return_value=b'prior'):
            cloud.retain(site,stage)
        self.assertEqual((dest/(old+'.bin')).read_bytes(),b'prior')
        cloud.restore(site,cache)
        self.assertEqual((folder/name).read_bytes(),sheet)
        cloud.prune(site)
        self.assertEqual((cache/cloud.CELS/name).read_bytes(),sheet)

    def test_motion_routing_rejects_bad_names_and_corruption(self):
        folder, dest = Path('cels'), Path('dest')
        folder.mkdir()
        dest.mkdir()
        name = 'hero-motion-0-'+'0'*16+'.webp'
        (folder/name).write_bytes(b'corrupt')
        for bad in (name, '../'+name):
            cloud.writejson(folder/'motion.json', {'hero':[bad]})
            with self.assertRaises(ValueError):
                cloud.stage_motion(folder,dest)
        self.assertFalse(list(dest.iterdir()))
        remote = dict(schema=1,base=cloud.HOST,blobs={},motion={'../'+name:dict(sha='0'*64,bytes=7)})
        with self.assertRaises(ValueError):
            cloud.remote_parts(remote)

    def test_retention_runs_only_on_publish_and_verifies_old_payloads(self):
        web=Path('site/native')
        web.mkdir(parents=True)
        dest=Path('stage/public/assets')
        dest.mkdir(parents=True)
        sha=hashlib.sha256(b'old').hexdigest()
        (web/'bop-manifest.json').write_text(json.dumps(dict(remoteAssets=dict(schema=1,base=cloud.HOST,blobs={}))))
        (dest.parent/'manifest.json').write_text(json.dumps(dict(parts={sha:3})))
        with patch.object(cloud,'fetch',return_value=b'bad'):
            with self.assertRaises(ValueError):cloud.retain(web.parent,Path('stage'))
        with patch.object(cloud,'fetch',return_value=b'old'):
            cloud.retain(web.parent,Path('stage'))
        self.assertEqual((dest/(sha+'.bin')).read_bytes(),b'old')

    def test_verified_fighter_download_budget(self):
        key = 'zangetsu_kuro_v2'
        row = dict(id=key, universal=True, archiveSHA256='a'*64,
                   installedBytes=168484572)
        self.assertEqual(native.fighter_download_limit_mib(key),100)
        limit = native.fighter_download_limit_mib(key,{key:row})
        self.assertEqual(limit,202)
        self.assertGreater(limit * 1024**2,106.4 * 1024**2)
        for change in (dict(archiveSHA256='bad'),dict(universal=False),
                       dict(installedBytes=-1),dict(installedBytes=700*1024**2),
                       dict(id='another_fighter'),dict(installedBytes=True)):
            self.assertEqual(native.fighter_download_limit_mib(key,{key:dict(row,**change)}),100)
        self.assertEqual(native.fighter_download_limit_mib('gogeta'),200)

    def check_arena_spacing(self, stage):
        layout = configparser.ConfigParser()
        layout.read(stage)
        camera = layout['Camera']
        players = layout['PlayerInfo']
        starts = [players.getint(f'p{i}startx') for i in range(1, 5)]
        self.assertEqual(starts, [-432, 432, -536, 536])
        self.assertEqual((camera.getint('boundleft'), camera.getint('boundright')), (-650, 650))
        wide, close = camera.getfloat('zoomout'), camera.getfloat('zoomin')
        self.assertEqual((wide, close), (.80, 1.06))
        # Fit both partners at close zoom and a 1,380-unit ranged exchange at
        # maximum separation, with the normal screen margins on both sides.
        for edge in ('screenleft', 'screenright'):
            margin = layout.getint('Bound', edge)
            self.assertLess(max(map(abs, starts)) + margin, 640 / close)
            self.assertLess(1380 / 2 + margin, 640 / wide)

        # Landscape parallax follows only a fraction of camera pan and zoom.
        # Even a close-up at the wall needs enough paint beyond both edges.
        panorama = layout['BG Panorama']
        scale = float(panorama['scalestart'].split(',')[0])
        delta = float(panorama['delta'].split(',')[0])
        for zoom in (wide, 1, close):
            pan = camera.getint('boundright') + 640 / wide - 640 / zoom
            half_span = (1120 * scale / 2 - pan * delta) * (1 + (zoom - 1) * delta)
            self.assertGreaterEqual(half_span, 640 + 16)

    def test_native_stage_pack(self):
        content = Path('content')
        (content/'stages').mkdir(parents=True)
        (content/'data').mkdir()
        roster = content/'data/select.def'
        roster.write_bytes(b'[Characters]\nkfm, stages/takezo.def\n[ExtraStages]\n'
                           b'stages/stage0-720.def\nstages/takezo.def\n[Options]\n')
        retired = content/'stages/takezo.def'
        retired.touch()
        arenas.stages(content)
        self.assertFalse(retired.exists())
        self.assertNotIn('stages/takezo.def', roster.read_text())
        stages = roster.read_text().split('[ExtraStages]')[1].split('[Options]')[0].splitlines()
        self.assertEqual(stages[1:3], ['stages/stage0-720.def', 'stages/bop-21.def'])
        self.assertNotIn('stages/takezo.def', stages)
        self.assertEqual(len(stages[2:]), 99)
        for path, (name, *_) in zip(stages[3:23]+stages[2:3]+stages[23:], arenas.SCENES, strict=True):
            scenery = arenas.scenery_paths(path)
            self.assertEqual(len(scenery), 1)
            for material in scenery:
                source = arenas.ART/'portrait'/Path(material).name
                self.assertEqual((content/material).read_bytes(), source.read_bytes())
                with arenas.Image.open(content/material) as texture:
                    self.assertGreaterEqual(texture.width, 800)
                    self.assertGreaterEqual(texture.height, 1600)
                    self.assertLessEqual(max(texture.size), 4096)
                    texture.verify()
            stage = content/path
            self.check_arena_spacing(stage)
            self.assertIn(f'name = "{name}"', stage.read_text())
            pack = stage.with_suffix('.sff').read_bytes()
            self.assertEqual(pack[:12], b'ElecbyteSpr\0')
            header, count, _, _, base, size = struct.unpack_from('<6I', pack, 36)
            self.assertEqual((count, base+size), (2, len(pack)))
            for i in range(count):
                record = struct.unpack_from('<4H2hHBBIIHH', pack, header+i*28)
                offset, length = record[9:11]
                self.assertLessEqual(offset+length, size)
                with arenas.Image.open(io.BytesIO(pack[base+offset+4:base+offset+length])) as sprite:
                    self.assertEqual(sprite.size, record[2:4])
                    sprite.verify()

    def test_mega_mixed_cpu_route(self):
        body = ('type = ChangeState\ntriggerall = Power >= 1000\n'
                'triggerall = NumHelper(99000) = 0\n'
                'trigger1 = ((!AILevel) && (command = "skill_1"))\n'
                'trigger2 = ((AILevel) && (P2BodyDist X <= 80))\n'
                'trigger2 = P2BodyDist Y = [-45,5]\n'
                'trigger3 = ((AILevel) && (partner, Ctrl))\nvalue = 1000\n')
        item = {'reviewedMegaRoute': True, 'universalEvidence': {'attack': True, 'literalCost': 1000}}
        clone = native.bop50_clone('brook_inseph', 'special', 1000, body, item)
        self.assertIsNotNone(clone)
        for gate in ('Power >= 1000','NumHelper(99000) = 0','P2BodyDist X <= 80','P2BodyDist Y = [-45,5]'):
            self.assertIn(gate,clone)
        self.assertNotIn('command',clone)
        self.assertNotIn('partner',clone)
        self.assertIsNone(native.bop_mega_cpu_body(body.replace('Power >= 1000','var(1) := 1'),1000))

    def test_mega_sakura_dispatch_isolated_scratch_variable(self):
        path = Path('main.cns')
        raw = ('[Statedef -1]\n[State 0]\ntype = ChangeState\n'
               'triggerall = NumHelper(30990)\n'
               'trigger1 = (((ailevel) && (P2BodyDist X <= 45)) || ((!ailevel) && (command = "skill_1")))\n'
               'trigger1 = Power >= 1000\ntrigger1 = var(54) := 1000\n'
               'value = var(54)\n'
               '[Statedef 1000]\nmovetype = A\n[State 0]\ntype = HitDef\nattr = S, SA\n')
        path.write_text(raw)
        routes = native.bop_mega_sakura_routes('sakura_damaylor',[path])
        self.assertEqual([n for n,_,_,_ in routes],[1000])
        catalog = native.bop30_discover(Path('.'),[path],{},routes)
        catalog = native.bop50_discover([path],catalog,routes)
        native.bop_mega_catalog('sakura_damaylor',catalog)
        self.assertTrue(catalog[1000]['reviewedMegaRoute'])
        clone = native.bop50_clone('sakura_damaylor','special',1000,routes[0][3],catalog[1000])
        self.assertIsNotNone(clone)
        self.assertIn('Power >= 1000',clone)
        self.assertIn('NumHelper(30990)',clone)
        self.assertNotIn(':=',clone)
        self.assertEqual(path.read_text(),raw)
        path.write_text(raw+'\n[State 0]\ntype = Null\ntrigger1 = var(54) = 1000\n')
        self.assertEqual(native.bop_mega_sakura_routes('sakura_damaylor',[path]),[])

    def test_mega_neji_review_requires_actual_attack(self):
        catalog = {1500: {'universalEvidence': {'attack': False}}}
        native.bop_mega_catalog('neji_gabrieldra',catalog)
        self.assertNotIn('reviewedMegaRoute',catalog[1500])
        catalog[1500]['universalEvidence']['attack'] = True
        native.bop_mega_catalog('neji_gabrieldra',catalog)
        body = ('type = ChangeState\ntriggerall = command = "b" && power >= 400\n'
                'trigger1 = statetype = C\ntrigger1 = ctrl\nvalue = 1500\n')
        clone = native.bop50_clone('neji_gabrieldra','special',1500,body,catalog[1500])
        self.assertIsNotNone(clone)
        self.assertIn('power >= 400',clone)
        self.assertIn('statetype = C',clone)

    def test_reviewed_sasuke_scalar_scale(self):
        key = 'sasuke_the_last_vegetto'
        for field in ('xscale', 'yscale'):
            self.assertEqual(native.bop50_scalar_scale(key, field, '.7,7'), 0.7)
            self.assertEqual(native.bop50_scalar_scale('other', field, '0.8'), 0.8)
            with self.assertRaisesRegex(ValueError, 'invalid'):
                native.bop50_scalar_scale('other', field, '.7,7')
            with self.assertRaisesRegex(ValueError, 'unsafe'):
                native.bop50_scalar_scale(key, field, '0')
        folder = Path(key)
        folder.mkdir()
        cns = folder / 'Sasuke.cns'
        raw = '[Size]\nxscale = .7,7\nyscale = .7,7\n'
        cns.write_text(raw)
        def measure(d, refs, **kwargs):
            data = cns.read_text()
            sec = native.bop50_section(data, 'size')
            return cns, data, sec, 0.7, 0.7, 60.0, 1
        with patch.object(native, 'bop50_measure', side_effect=measure):
            report = native.bop50_scale(folder, {}, 60.0, exact=True)
        self.assertEqual(report['factor'], 1.0)
        self.assertNotIn('.7,7', cns.read_text())
        self.assertEqual(native._bop25_field(cns.read_text(), 'xscale'), '0.70000')
        self.assertEqual(native._bop25_field(cns.read_text(), 'yscale'), '0.70000')

    def test_reviewed_mugen_aliases_fail_closed(self):
        folder = Path('fighter')
        folder.mkdir()
        definition = folder / 'fighter.def'
        common = folder / 'common1.dll'
        ai = folder / 'AI.dat'
        script = b'[Statedef 0]\ntype = S\n'
        ai_script = b'[Statedef -1]\n'
        definition.write_text('[Files]\ncns = common1.dll\nstcommon = common1.dll\nst1 = AI.dat\n')
        common.write_bytes(script)
        ai.write_bytes(ai_script)
        reviewed = {'fixture': (
            ('common1.dll', '.cns', hashlib.sha256(script).hexdigest()),
            ('AI.dat', '.cns', hashlib.sha256(ai_script).hexdigest()),
        )}
        with patch.object(prepare, 'REVIEWED_MEGA_ALIASES', reviewed):
            prepare.normalize_mega_aliases('fixture', folder, definition)
        refs = prepare.read_def(definition)['files']
        self.assertEqual(refs['cns'], refs['stcommon'])
        self.assertEqual((folder / refs['cns']).read_bytes(), script)
        self.assertEqual((folder / refs['st1']).read_bytes(), ai_script)
        self.assertFalse(common.exists())
        self.assertFalse(ai.exists())

        definition.write_text('[Files]\nstcommon = common1.dll\n')
        binary = b'MZ\x00\x01'
        common.write_bytes(binary)
        with patch.object(prepare, 'REVIEWED_MEGA_ALIASES', {'fixture': (
            ('common1.dll', '.cns', hashlib.sha256(binary).hexdigest()),
        )}):
            with self.assertRaisesRegex(ValueError, 'not supported MUGEN data'):
                prepare.normalize_mega_aliases('fixture', folder, definition)
        self.assertEqual(common.read_bytes(), binary)
        with patch.object(prepare, 'REVIEWED_MEGA_ALIASES', {'fixture': (
            ('common1.dll', '.cns', hashlib.sha256(script).hexdigest()),
        )}):
            with self.assertRaisesRegex(ValueError, 'content changed'):
                prepare.normalize_mega_aliases('fixture', folder, definition)

    def test_sparse_pcx_menu_tracks_inherited_palettes(self):
        # An unused frame, a private palette, then a portrait inheriting it.
        size=32+1024
        raw=bytearray(512+4*size)
        raw[:12]=b'ElecbyteSpr\0'
        raw[15]=1
        struct.pack_into('<II',raw,20,4,512)
        for i,group in enumerate([0,10,11,9000]):
            off=512+i*size
            struct.pack_into('<IIhhHHHB',raw,off,off+size if i<3 else 0,
                             1024,0,0,group,0,0,int(i==3))
        menu=native.menu_pack(raw)
        count=struct.unpack_from('<I',menu,12)[0]
        spans=[struct.unpack_from('<II',menu,16+i*8) for i in range(count)]
        def contains(offset,length):
            return any(a<=offset and offset+length<=a+n for a,n in spans)
        self.assertTrue(contains(512+3*size-768,768))
        self.assertTrue(contains(512+3*size,size))
        self.assertFalse(contains(512+2*size-768,768))

    def test_roster_data_excludes_fight_programs(self):
        for ext in ('def','act','air','cmd','sff','snd','cns'):
            self.assertEqual(native.core_member(dict(path='chars/id/a.'+ext,bytes=120)),
                             ext in ('def','act'))

    def test_five_hundred_fighter_catalogue(self):
        keys=[f'hero{i}' for i in range(500)]
        with zipfile.ZipFile('roster.zip','w') as z:
            z.writestr('data/select.def','[Characters]\n'+'\n'.join(keys))
            for key in keys:
                root=f'chars/{key}/'
                z.writestr(root+key+'.def','[Files]\nsprite=a.sff\nanim=run.air\nsound=a.snd')
                for name in ('a.sff','run.air','a.snd'):
                    z.writestr(root+name,b'')
        with zipfile.ZipFile('roster.zip') as z:
            entries=[dict(path=name,raw=100,bytes=50) for name in z.namelist()]
            groups,_=native.catalogue(z,entries,[])
        self.assertEqual([g['id'] for g in groups if g['kind']=='fighter'],keys)
        self.assertEqual(groups[-5]['animations'],['chars/hero499/run.air'])
        bypath={e['path']:e for e in entries}
        bypath['chars/hero499/a.sff'].update(raw=32<<20,rangeBytes=1234,ranges=[{'raw':2<<20}]*16)
        report=native.mobile_asset_report(groups,bypath,{'hero499':{'bytes':45}})
        self.assertEqual(report[0]['id'],'hero499')
        self.assertEqual(report[0]['largestReadBytes'],2<<20)
        self.assertEqual(report[0]['primaryTransferBytes'],1379)

    def test_portrait_overrides_are_in_the_offline_bundle(self):
        ui = Path('native/bop-ui')
        ui.mkdir(parents=True)
        images = list(portraits.SOURCE.glob('*.webp'))
        self.assertTrue(images)
        groups = [dict(kind='fighter', id=path.stem) for path in images]
        index = ui.parent / 'bop-manifest.json'
        index.write_text(json.dumps(dict(groups=groups)))
        original = ui / 'unchanged.webp'
        original.write_bytes(b'original')
        (ui / images[0].name).write_bytes(b'pack-art')
        self.assertEqual(portraits.install(Path('.')), len(images))
        for asset in ('BarlowCondensed-BlackItalic.woff', 'OFL.txt', 'arena.css', 'live.css', 'live.js', 'motion-worker.js', 'cinema.js', 'podium.js', 'cinema.css'):
            self.assertTrue((ui / 'glacier' / asset).is_file())
        self.assertEqual(original.read_bytes(), b'original')
        paths = [str(p) for p in ui.rglob('*.webp') if p != original]
        packs = native.portrait_transfers(Path('.'), paths)
        members = {}
        for pack in packs:
            data = Path(pack['path']).read_bytes()
            for path, start, size in pack['members']:
                members[Path(path).relative_to(ui)] = data[start:start + size]
        expected = {Path(p.name): p.read_bytes() for p in images}
        for asset in ('cover.webp', 'scenes.webp', 'cup.webp', 'tour.webp', *(f'tour-{n}.webp' for n in range(1, 4)), 'trophy.webp', *(f'duel-{n}.webp' for n in range(1, 7))):
            path = Path('glacier') / asset
            expected[path] = (portraits.SOURCE / path).read_bytes()
        marks = list((portraits.SOURCE / 'glacier/logos').glob('*.webp'))
        self.assertEqual(len(marks), 13)
        for asset in marks:
            expected[asset.relative_to(portraits.SOURCE)] = asset.read_bytes()
        self.assertEqual(members, expected)

        groups.append(dict(kind='fighter', id='new_fighter'))
        index.write_text(json.dumps(dict(groups=groups)))
        with self.assertRaisesRegex(ValueError, 'new_fighter.webp'):
            portraits.install(Path('.'))
        index.write_text(json.dumps(dict(groups=[])))
        with self.assertRaisesRegex(ValueError, 'No matching fighter'):
            portraits.install(Path('.'))

    def test_bounded_portrait_bundles(self):
        ui=Path('native/bop-ui')
        ui.mkdir(parents=True)
        paths=[]
        for i in range(12):
            path=ui/f'{i}.webp'
            path.write_bytes(bytes([i])*102400)
            paths.append(str(path))
        packs=native.portrait_transfers(Path('.'),paths)
        self.assertEqual(len(packs),3)
        for pack in packs:
            blob=Path(pack['path']).read_bytes()
            self.assertLessEqual(len(blob),512*1024)
            self.assertEqual(hashlib.sha256(blob).hexdigest(),pack['sha'])
            for path,offset,size in pack['members']:
                self.assertEqual(blob[offset:offset+size],Path(path).read_bytes())

    def package(self):
        native.previous_zip_entries.cache_clear()
        options = native.zip_options(Path('.'))
        archive = Path('content.zip').resolve()
        archive.unlink(missing_ok=True)
        subprocess.run(['zip', '-qr', str(archive), 'chars'], cwd='content',
                       env=dict(os.environ, ZIPOPT=options), check=True)
        blobs = Path('blobs')
        blobs.mkdir(exist_ok=True)
        entries, methods = [], {}
        with zipfile.ZipFile(archive) as z, archive.open('rb') as source:
            for info in z.infolist():
                if info.is_dir():
                    continue
                methods[info.filename] = info.compress_type
                entry, parts = native.package_entry(z, source, info, blobs)
                entries.extend([entry, *parts])
                if parts:
                    raw = b''.join(native.decoded_blob(blobs, e) for e in parts if 'parent' in e)
                    self.assertEqual(raw, (Path('content') / info.filename).read_bytes())
        native.save_zip_entries(entries)
        return methods, entries

    def test_zip_stores_only_large_virtual_archives(self):
        name = 'chars/demo/Demo A.sff'
        path = Path('content') / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b'a' * native.BOP_SPLIT_MIN)
        path.with_name('small.snd').write_bytes(b'b' * 8192)
        cold, expected = self.package()
        warm, actual = self.package()
        self.assertEqual(cold[name], zipfile.ZIP_STORED)
        self.assertEqual(warm[name], zipfile.ZIP_STORED)
        self.assertEqual(warm['chars/demo/small.snd'], zipfile.ZIP_DEFLATED)
        self.assertEqual(actual, expected)
        path.write_bytes(b'c' * native.BOP_SPLIT_MIN)
        changed, current = self.package()
        self.assertEqual(changed[name], zipfile.ZIP_STORED)
        self.assertNotEqual(current, expected)
        native.zip_index_path().write_text('truncated')
        self.assertEqual(self.package(), (changed, current))

    def test_native_download_retry_requires_exact_full_digest(self):
        path = Path("site.tar")
        path.write_bytes(b"short")
        r = dict(run=123, site_sha=hashlib.sha256(b"complete").hexdigest(),
                 tar_sha=hashlib.sha256(b"publish").hexdigest())

        def download(args, **kwargs):
            self.assertIn("bop-site-123", args)
            self.assertFalse(path.exists())
            (Path(args[-1]) / path.name).write_bytes(b"complete")

        with patch.dict(os.environ, GITHUB_REPOSITORY="owner/repo"), patch.object(
                promotion.subprocess, "run", side_effect=download) as retry:
            promotion.verify_archive(path, r, True)
            promotion.verify_archive(path, r, True)
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                promotion.verify_archive(path, r, False)
            retry.assert_called_once()
            retry.side_effect = lambda args, **kwargs: (Path(args[-1]) / path.name).write_bytes(b"publish")
            path.write_bytes(b"short")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                promotion.verify_archive(path, r, True)
            self.assertEqual(retry.call_count, 2)
            self.assertFalse(path.exists())

    def test_only_authenticated_cache_data_can_be_promoted(self):
        archive = Path('_handoff/cache.tar')
        archive.parent.mkdir()
        name = '.bop-media-cache/sound/' + '1'*64 + '/' + '2'*64 + '.memo'
        receipt = dict(schema=1, run=1, attempt=1, tree='a'*40, source='b'*40,
                       upstream=promotion.UPSTREAM_REVISION, build='c'*24, previous_build='d'*24,
                       artifact='bop-site-1', asset_deploy='true', tar_sha='e'*64,
                       index_sha='f'*64, native='1'*64, site_sha='2'*64)
        self.enterContext(patch.object(promotion, 'git_tree', return_value=receipt['tree']))

        def prepare(member):
            with tarfile.open(archive, 'w') as tar:
                info = tarfile.TarInfo(member)
                info.size = 3
                tar.addfile(info, io.BytesIO(b'abc'))
            receipt['cache'] = dict(sha=promotion.file_sha(archive), media='2'*64, codec='3'*24)
            os.environ['BOP_PROMOTION_RECEIPT'] = json.dumps(receipt)

        prepare(name)
        promotion.unpack_cache()
        self.assertEqual(Path(name).read_bytes(), b'abc')
        trim = '.bop-media-cache/transparent-trim/' + '4'*64 + '/' + '5'*64 + '.memo'
        prepare(trim)
        promotion.unpack_cache()
        self.assertEqual(Path(trim).read_bytes(), b'abc')
        archive.write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError, 'digest'):
            promotion.unpack_cache()
        prepare('.bop-media-cache/../tools/file.py')
        with self.assertRaisesRegex(ValueError, 'entry'):
            promotion.unpack_cache()
        self.assertFalse(Path('tools/file.py').exists())

    def test_asset_propagation_retries_with_fresh_url(self):
        url=cloud.HOST+'/assets/'+'a'*64+'.bin'
        class Response(io.BytesIO):
            headers={'Access-Control-Allow-Origin':'*'}
        missing=urllib.error.HTTPError(url,404,'Not Found',None,None)
        with patch.object(cloud.urllib.request,'urlopen',side_effect=[missing,Response(b'abc')]) as fetch, patch.object(cloud.time,'sleep'):
            self.assertEqual(cloud.fetch(url,cors=True),b'abc')
            self.assertEqual(fetch.call_args_list[0].args[0].full_url,url)
            self.assertTrue(fetch.call_args_list[1].args[0].full_url.startswith(url+'?bop_verify='))
        with patch.object(cloud.urllib.request,'urlopen',side_effect=missing) as fetch, patch.object(cloud.time,'sleep'):
            with self.assertRaisesRegex(ValueError,'Remote HTTP 404'):
                cloud.fetch(url,cors=True)
            self.assertEqual(fetch.call_count,8)

    def test_conflict_retries_only_immutable_asset_reads(self):
        url = cloud.HOST + '/assets/' + 'a' * 64 + '.bin'
        conflict = urllib.error.HTTPError(url, 409, 'Conflict', None, None)
        response = io.BytesIO(b'abc')
        response.headers = {'Access-Control-Allow-Origin': '*'}
        with patch.object(cloud.urllib.request, 'urlopen', side_effect=[conflict, response]) as fetch, patch.object(cloud.time, 'sleep'):
            self.assertEqual(cloud.fetch(url, cors=True), b'abc')
            self.assertTrue(fetch.call_args_list[1].args[0].full_url.startswith(url + '?bop_verify='))
        for path, attempts in [(url, 8), (cloud.HOST + '/manifest.json', 1)]:
            with patch.object(cloud.urllib.request, 'urlopen', side_effect=conflict) as fetch, patch.object(cloud.time, 'sleep'):
                with self.assertRaisesRegex(ValueError, 'Remote HTTP 409'):
                    cloud.fetch(path, cors=True)
                self.assertEqual(fetch.call_count, attempts)

    def test_publication_waits_for_all_remote_checks(self):
        data = [b'one', b'two']
        chunks = {hashlib.sha256(b).hexdigest(): b for b in data}
        index = {'run': 'test', 'parts': {h: len(b) for h, b in chunks.items()}}
        path = Path('public/manifest.json')
        path.parent.mkdir()
        path.write_text(json.dumps(index))

        def fetch(url, cors):
            self.assertTrue(cors)
            if 'manifest.json' in url:
                return path.read_bytes()
            return chunks[Path(url).stem]

        with patch.object(cloud, 'fetch', fetch), patch.object(cloud, 'verify_loader') as browser:
            cloud.verify(Path('_site'), Path('.'))
            browser.assert_called_once()
            chunks[next(iter(chunks))] = b'bad'
            with self.assertRaisesRegex(ValueError, 'integrity'):
                cloud.verify(Path('_site'), Path('.'))


if __name__ == '__main__':
    unittest.main()
