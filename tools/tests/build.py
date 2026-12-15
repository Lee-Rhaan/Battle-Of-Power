"""Small, offline regression tests for incremental packaging and cache promotion."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile


def tool(name):
    path = Path(__file__).resolve().parents[1] / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


native = tool('optimize-native')
promotion = tool('build-promotion-v4')
cloud = tool('cloudflare-assets')


class IncrementalBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(tmp.cleanup)
        self.enterContext(contextlib.chdir(tmp.name))
        self.enterContext(patch.dict(os.environ, BOP_MEDIA_CACHE='.bop-media-cache',
                                     BOP_RANGE_CACHE='.bop-range-cache'))
        self.addCleanup(native.previous_zip_entries.cache_clear)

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

    def test_zip_skips_unchanged_large_assets_only(self):
        name = 'chars/demo/Demo A.sff'
        path = Path('content') / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b'a' * native.BOP_SPLIT_MIN)
        path.with_name('small.snd').write_bytes(b'b' * 8192)
        cold, expected = self.package()
        warm, actual = self.package()
        self.assertEqual(cold[name], zipfile.ZIP_DEFLATED)
        self.assertEqual(warm[name], zipfile.ZIP_STORED)
        self.assertEqual(warm['chars/demo/small.snd'], zipfile.ZIP_DEFLATED)
        self.assertEqual(actual, expected)
        path.write_bytes(b'c' * native.BOP_SPLIT_MIN)
        changed, current = self.package()
        self.assertEqual(changed[name], zipfile.ZIP_DEFLATED)
        self.assertNotEqual(current, expected)
        native.zip_index_path().write_text('truncated')
        self.assertEqual(self.package(), (changed, current))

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
        archive.write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError, 'digest'):
            promotion.unpack_cache()
        prepare('.bop-media-cache/../tools/file.py')
        with self.assertRaisesRegex(ValueError, 'entry'):
            promotion.unpack_cache()
        self.assertFalse(Path('tools/file.py').exists())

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
