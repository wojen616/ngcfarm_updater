"""Tests without network: python3 -m unittest"""
import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import ngcfarm_update as u


def package(name, version, extra=None):
    files = {f'{name}.toc': f'## Version: {version}\n'.encode(), 'Core/A.lua': version.encode(), **(extra or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for rel, data in files.items():
            archive.writestr(f'{name}/{rel}', data)
    return out.getvalue(), [f'{name}/{rel}' for rel in files]


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.game = self.tmp / 'drive_c/Program Files (x86)/World of Warcraft'
        self.flavor = self.game / '_forever_'
        self.addons = self.flavor / 'Interface/AddOns'
        self.addons.mkdir(parents=True)
        (self.flavor / 'Wow.exe').touch()
        self.releases = {}
        for patch in (mock.patch.object(u, 'fetch', self.fetch), mock.patch.object(u, 'KNOWN', ['NgcFarm', 'NgcFarm_Buff']),
                      mock.patch.object(u, 'config_path', lambda: self.tmp / 'cfg/config.json')):
            patch.start()
            self.addCleanup(patch.stop)

    def release(self, name, version, sha=None, extra=None):
        data, files = package(name, version, extra)
        tag = f'build-{version}-abcdef0'
        self.releases[name] = (tag, f'{name}-{version}-abcdef0', data, dict(
            name=name, version=version, tag=tag, files=files, sha256=sha or hashlib.sha256(data).hexdigest()))

    def fetch(self, url, limit=0):
        if 'api.github.com' in url:
            return url, json.dumps([{'name': n} for n in [*self.releases, 'Other', 'ngcfarm_updater']]).encode()
        name = url.split('/')[4]
        if name not in self.releases:
            raise u.urllib.error.HTTPError(url, 404, 'x', {}, None)
        tag, stem, data, manifest = self.releases[name]
        if url.endswith('/latest'):
            return url.replace('latest', 'tag/' + tag), b''
        return url, json.dumps(manifest).encode() if url.endswith(stem + '.json') else data

    def old(self, name, version):
        (self.addons / name).mkdir()
        (self.addons / name / f'{name}.toc').write_text(f'## Version: {version}\n')
        (self.addons / name / 'gone.lua').touch()

    def run_main(self, *args, answers=()):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('builtins.input', side_effect=list(answers) or EOFError):
            code = u.main(list(args))
        return code, out.getvalue()

    def version(self, name):
        return u.toc_version(self.addons / name, name)

    def test_update_backup_rollback(self):
        self.old('NgcFarm', '1.0.0')
        (self.addons / 'Other').mkdir()
        self.release('NgcFarm', '1.10.0')
        self.release('NgcFarm_Buff', '2.0.0')
        code, out = self.run_main('--yes', '--path', str(self.game))
        self.assertEqual((code, self.version('NgcFarm'), self.version('NgcFarm_Buff')), (0, '1.10.0', None), out)
        self.assertFalse((self.addons / 'NgcFarm/gone.lua').exists())
        self.assertTrue((self.addons / 'Other').is_dir())
        self.assertIn('Wszystko aktualne', self.run_main('--yes')[1])  # remembered path
        self.assertEqual(self.run_main('--yes', '--rollback', 'NgcFarm')[0], 0)
        self.assertEqual(self.version('NgcFarm'), '1.0.0')

    def test_new_family_member_and_declined(self):
        self.old('NgcFarm', '1.0.0')
        self.release('NgcFarm', '1.0.0')
        self.release('NgcFarm_New', '0.1.0')
        self.release('NgcFarm_Buff', '2.0.0')
        self.run_main('--path', str(self.addons), answers=['n'])
        self.assertIsNone(self.version('NgcFarm_New'))
        self.assertNotIn('Zainstalować', self.run_main(answers=['t'])[1])
        self.run_main('--yes', '--all')
        self.assertEqual(self.version('NgcFarm_New'), '0.1.0')

    def test_fresh_install_creates_addons(self):
        self.addons.rmdir()
        self.addons.parent.rmdir()
        self.release('NgcFarm', '1.0.0')
        self.release('NgcFarm_Buff', '1.0.0')
        self.assertEqual(self.run_main('--yes', '--path', str(self.game))[0], 0)
        self.assertEqual(self.version('NgcFarm_Buff'), '1.0.0')

    def test_bad_package_leaves_addon_and_updates_others(self):
        self.old('NgcFarm', '1.0.0')
        self.old('NgcFarm_Buff', '1.0.0')
        self.release('NgcFarm', '2.0.0', sha='0' * 64)
        self.release('NgcFarm_Buff', '2.0.0')
        code, out = self.run_main('--yes', '--path', str(self.game))
        self.assertEqual((code, self.version('NgcFarm'), self.version('NgcFarm_Buff')), (1, '1.0.0', '2.0.0'), out)

    def test_unsafe_path_refused(self):
        self.old('NgcFarm', '1.0.0')
        self.release('NgcFarm', '2.0.0', extra={'../../evil.lua': b'x'})
        self.release('NgcFarm_Buff', '2.0.0')
        self.assertIn('niedozwolona', self.run_main('--yes', '--path', str(self.game))[1])
        self.assertEqual(self.version('NgcFarm'), '1.0.0')

    def test_newer_local_and_git_copy_kept(self):
        self.old('NgcFarm', '3.0.0')
        self.old('NgcFarm_Buff', '1.0.0')
        (self.addons / 'NgcFarm_Buff/.git').mkdir()
        self.release('NgcFarm', '2.0.0')
        self.release('NgcFarm_Buff', '2.0.0')
        self.run_main('--yes', '--path', str(self.game))
        self.assertEqual((self.version('NgcFarm'), self.version('NgcFarm_Buff')), ('3.0.0', '1.0.0'))
        self.run_main('--yes', '--force')
        self.assertEqual((self.version('NgcFarm'), self.version('NgcFarm_Buff')), ('2.0.0', '1.0.0'))

    def test_failed_swap_restores(self):
        self.old('NgcFarm', '1.0.0')
        with self.assertRaises(OSError):
            u.swap_in(self.addons, 'NgcFarm', self.tmp / 'missing')
        self.assertEqual(self.version('NgcFarm'), '1.0.0')

    def test_check_changes_nothing(self):
        self.old('NgcFarm', '1.0.0')
        self.release('NgcFarm', '2.0.0')
        self.release('NgcFarm_Buff', '2.0.0')
        self.run_main('--check', '--path', str(self.game))
        self.assertEqual(self.version('NgcFarm'), '1.0.0')
        self.assertFalse((self.tmp / 'cfg').exists())

    def test_custom_path_after_wrong_guess(self):
        self.release('NgcFarm', '1.0.0')
        self.release('NgcFarm_Buff', '1.0.0')
        wrong = self.tmp / 'wrong/_forever_/Interface/AddOns'
        with mock.patch.object(u, 'scan', return_value=[wrong]):
            code, out = self.run_main(answers=['n', '/nope', f"'{self.game}'", 't', 't'])
        self.assertEqual((code, self.version('NgcFarm')), (0, '1.0.0'), out)

    def test_paths(self):
        for path in (self.game, self.flavor, self.addons.parent, self.addons, self.game.parent):
            self.assertEqual(u.resolve_input(path), [self.addons])
        self.assertEqual(u.resolve_input(self.tmp), [])
        self.assertEqual(list(u.walk_for_games(self.tmp, 5)), [self.game])
        if os.name != 'nt':
            self.assertEqual(u.clean_path(str(self.game).replace(' ', '\\ ')), self.game)


if __name__ == '__main__':
    unittest.main()
