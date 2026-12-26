"""Regression checks for native preparation and roster selection."""
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock

TOOLS = Path(__file__).resolve().parents[1]
compiler = runpy.run_path(str(TOOLS/'optimize-native.py'))
installer = runpy.run_path(str(TOOLS/'prepare-native.py'))


class RosterSafety(unittest.TestCase):
    def test_fields(self):
        excluded = compiler['excluded_from_roster']
        for row in ('exclude=1', 'luffy, EXCLUDE = 1, order=1', 'zoro,exclude=1'):
            self.assertTrue(excluded(row))
        for row in ('exclude=10','noexclude=1','exclude=1x','exclude=0'):
            self.assertFalse(excluded(row))

    def test_guard_exit(self):
        pattern = compiler['GUARD_EXIT_TRIGGER']
        first = 'trigger1 = command != "holdback"'
        for suffix in ('',' ;comment','\n', '\r\n'):
            self.assertTrue(pattern.search(first+suffix))
        self.assertFalse(pattern.search(first+' && ctrl'))

    def test_threshold(self):
        adjust = compiler['raise_neutral_threshold']
        prefix = 'trigger1 = random < '
        condition = '(AILevel * 11) / 2'
        script = prefix + 'var(4)\n' + prefix + condition + '  ;comment\r\n'
        changed = adjust(script)
        self.assertTrue(changed.startswith(prefix + 'var(4)\n' + prefix + 'ifelse('))
        self.assertTrue(changed.endswith('  ;comment\r\n'))
        self.assertEqual(changed.count(condition), 3)
        for expr in ['var(1)', condition + ' && ctrl', '(AILevel * 2)/0']:
            self.assertEqual(adjust(prefix + expr), prefix + expr)

    def test_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            previous = Path.cwd()
            try:
                os.chdir(folder)
                Path('_fiiight').mkdir()
                Path('mugen-packs').mkdir()
                prepare = installer['prepare_workspace']
                mock = Mock()
                original = prepare.__globals__['main']
                try:
                    prepare.__globals__['main'] = mock
                    prepare(['_fiiight','mugen-packs'])
                    mock.assert_called_once_with(Path.cwd()/'_fiiight',Path.cwd()/'mugen-packs')
                    for args in (['../_fiiight','mugen-packs'],['_fiiight','/tmp'],[]):
                        with self.assertRaises(ValueError):
                            prepare(args)
                    Path('mugen-packs').rmdir()
                    Path('mugen-packs').symlink_to('_fiiight',target_is_directory=True)
                    with self.assertRaises(ValueError):
                        prepare(['_fiiight','mugen-packs'])
                    self.assertEqual(mock.call_count,1)
                finally:
                    prepare.__globals__['main'] = original
            finally:
                os.chdir(previous)


if __name__=='__main__':
    unittest.main()
