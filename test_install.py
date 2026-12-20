#!/usr/bin/python3 -I
"""Unprivileged tests. All fixtures stay inside the explicitly supplied TMPDIR."""
import json
import runpy
from unittest import mock
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parent


class InstallerTests(unittest.TestCase):
    def setUp(self):
        base = os.environ.get('TMPDIR')
        if not base or not Path(base).is_absolute():
            self.fail('TMPDIR must be an absolute, existing directory')
        self.tmp = tempfile.TemporaryDirectory(prefix='remotemic-test-', dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / 'source'
        self.src.mkdir()
        shutil.copyfile(PROJECT / 'install.sh', self.src / 'install.sh')
        (self.src / 'install.sh').chmod(0o755)
        (self.src / 'system').mkdir()
        for name in ('remote-mic-receive', 'system/remotemic.py'):
            p = self.src / name
            p.write_text('#!/usr/bin/python3\n# fixture: ' + name + '\n')
            p.chmod(0o755)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.stage = self.root / 'stage'
        self.stage.mkdir()
        self.env = dict(os.environ, HOME=str(self.home))

    def run_inst(self, *args, ok=True):
        p = subprocess.run([str(self.src / 'install.sh'), *args], env=self.env,
                           text=True, capture_output=True)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        else:
            self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def system(self, *extra, ok=True):
        return self.run_inst('--mode', 'system', '--desktop', '12345',
                             '--destdir', str(self.stage), *extra, ok=ok)

    def snapshot(self, root):
        return {str(p.relative_to(root)): (p.lstat().st_mode,
                    p.read_bytes() if p.is_file() and not p.is_symlink() else None)
                for p in root.rglob('*')}

    def test_personal_install_repeat_uninstall(self):
        self.run_inst('--mode', 'personal')
        p = self.home / '.local/bin/remote-mic-receive'
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o700)
        self.assertEqual(p.read_bytes(), (self.src / 'remote-mic-receive').read_bytes())
        before = self.snapshot(self.home)
        self.run_inst('--mode', 'personal')
        self.assertEqual(before, self.snapshot(self.home))
        self.run_inst('--mode', 'personal', '--uninstall')
        self.assertFalse(p.exists())
        self.run_inst('--mode', 'personal', '--uninstall')

    def test_personal_foreign_and_changed_files(self):
        p = self.home / '.local/bin/remote-mic-receive'
        p.parent.mkdir(parents=True)
        p.write_text('foreign')
        self.run_inst('--mode', 'personal', ok=False)
        self.run_inst('--mode', 'personal', '--uninstall', ok=False)
        self.assertEqual(p.read_text(), 'foreign')
        p.unlink()
        self.run_inst('--mode', 'personal')
        p.write_text('changed')
        self.run_inst('--mode', 'personal', '--uninstall', ok=False)
        self.assertEqual(p.read_text(), 'changed')

    def test_dry_run_is_read_only(self):
        self.run_inst('--mode', 'personal', '--dry-run')
        self.system('--dry-run')
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.stage.iterdir()), [])
        self.system()
        before = self.snapshot(self.stage)
        self.system('--uninstall', '--dry-run')
        self.assertEqual(before, self.snapshot(self.stage))

    def test_system_contract(self):
        self.system()
        def content(name):
            return (self.stage / name.lstrip('/')).read_text()
        for name in ('usr/local/lib/remotemic/receiver',
                     'usr/local/lib/remotemic/remotemic.py',
                     'usr/local/bin/remote-mic-receive'):
            p = self.stage / name
            self.assertFalse(p.is_symlink())
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o755)
        self.assertEqual(content('usr/local/bin/remote-mic-receive'),
                         content('usr/local/lib/remotemic/remotemic.py'))
        self.assertNotEqual(content('usr/local/bin/remote-mic-receive'),
                            content('usr/local/lib/remotemic/receiver'))
        socket = content('etc/systemd/system/remotemic.socket')
        for line in ('ListenStream=/run/remotemic.sock', 'SocketMode=0660',
                     'SocketUser=root', 'SocketGroup=remotemic-users',
                     'Accept=yes', 'MaxConnections=32'):
            self.assertIn(line + '\n', socket)
        service = content('etc/systemd/system/remotemic@.service')
        for line in ('User=remotemic', 'Group=remotemic', 'StandardInput=socket',
                     'StandardOutput=null', 'StandardError=journal',
                     'ExecStart=/usr/local/lib/remotemic/remotemic.py broker 12345',
                     'ProtectHome=yes', 'RestrictAddressFamilies=AF_UNIX',
                     'NoNewPrivileges=yes'):
            self.assertIn(line + '\n', service)
        user = content('etc/systemd/user/remotemic-bridge.service')
        for line in ('ConditionUser=12345', 'After=pipewire.service',
                     'ExecStart=/usr/local/lib/remotemic/remotemic.py bridge',
                     'WantedBy=default.target'):
            self.assertIn(line + '\n', user)
        self.assertEqual(content('etc/tmpfiles.d/remotemic.conf'),
                         'd /run/remotemic-bridge 2710 12345 remotemic -\n')
        accounts = content('etc/sysusers.d/remotemic.conf')
        self.assertIn('g remotemic-users -\n', accounts)
        self.assertIn('/nonexistent /usr/sbin/nologin', accounts)
        self.assertNotIn('\nm ', accounts)
        before = self.snapshot(self.stage)
        self.system()
        self.assertEqual(before, self.snapshot(self.stage))
        self.system('--uninstall')
        self.assertFalse((self.stage / 'usr/local/bin/remote-mic-receive').exists())
        self.system('--uninstall')

    def test_system_collisions_and_modified_mode(self):
        self.system()
        p = self.stage / 'etc/systemd/system/remotemic.socket'
        p.chmod(0o600)
        before = self.snapshot(self.stage)
        self.system('--uninstall', ok=False)
        self.system(ok=False)
        self.assertEqual(before, self.snapshot(self.stage))

    def test_symlinks_and_source_validation(self):
        (self.home / '.local').symlink_to(self.stage, target_is_directory=True)
        self.run_inst('--mode', 'personal', ok=False)
        self.assertEqual(list(self.stage.iterdir()), [])
        p = self.src / 'remote-mic-receive'
        p.chmod(0o644)
        self.system(ok=False)
        p.unlink()
        p.symlink_to('/usr/bin/true')
        self.system(ok=False)

    def test_foreign_stage_and_symlink_root(self):
        foreign = self.stage / 'foreign'
        foreign.write_text('keep')
        self.system(ok=False)
        self.assertEqual(foreign.read_text(), 'keep')
        link = self.root / 'link'
        link.symlink_to(self.stage, target_is_directory=True)
        self.run_inst('--mode', 'system', '--desktop', '12345',
                      '--destdir', str(link), ok=False)

    def test_invalid_arguments(self):
        for args in (('--mode', 'system', '--desktop', 'root', '--destdir', str(self.stage)),
                     ('--mode', 'system', '--desktop', '0', '--destdir', str(self.stage)),
                     ('--mode', 'system', '--desktop', '12345', '--destdir', 'relative'),
                     ('--mode', 'personal', '--desktop', '12345'),
                     ('--mode', 'personal', '--destdir', str(self.stage)),
                     ('--mode', 'system'),
                     ('--mode', 'system', '--desktop', '1\n[Service]')):
            self.run_inst(*args, ok=False)

    def test_no_host_operations_in_staging(self):
        module = runpy.run_path(str(self.src / 'install.sh'), run_name='installer_test')
        from argparse import Namespace
        args = Namespace(mode='system', desktop='12345', destdir=str(self.stage),
                         dry_run=False, uninstall=False)
        with mock.patch.object(module['subprocess'], 'run', side_effect=AssertionError('host command')), \
             mock.patch.object(module['pwd'], 'getpwnam', side_effect=AssertionError('host account lookup')), \
             mock.patch.object(module['grp'], 'getgrnam', side_effect=AssertionError('host group lookup')), \
             mock.patch('builtins.print'):
            module['execute'](args)
            args.uninstall = True
            module['execute'](args)

    def test_hardlink_and_destination_symlink(self):
        self.run_inst('--mode', 'personal')
        p = self.home / '.local/bin/remote-mic-receive'
        alias = self.root / 'alias'
        os.link(p, alias)
        self.run_inst('--mode', 'personal', '--uninstall', ok=False)
        alias.unlink()
        p.unlink()
        p.symlink_to(self.src / 'remote-mic-receive')
        self.run_inst('--mode', 'personal', '--uninstall', ok=False)
        self.assertTrue(p.is_symlink())

    def test_writable_stage_is_rejected(self):
        self.stage.chmod(0o777)
        self.system(ok=False)
        self.assertFalse(list(self.stage.iterdir()))

    def test_service_account_collisions_without_host_changes(self):
        module = runpy.run_path(str(PROJECT / 'install.sh'), run_name='installer_test')
        accounts = module['accounts']
        refusal = module['Refusal']
        user = pwd_entry = type('Entry', (), {
            'pw_uid': 987, 'pw_gid': 987, 'pw_shell': '/usr/sbin/nologin',
            'pw_dir': '/nonexistent', 'pw_name': 'remotemic'})()
        group = type('Group', (), {'gr_gid': 987, 'gr_mem': []})()
        access = type('Group', (), {'gr_gid': 986, 'gr_mem': []})()
        with mock.patch.object(module['pwd'], 'getpwnam',
                               side_effect=lambda n: user if n == 'remotemic' else (_ for _ in ()).throw(KeyError(n))), \
             mock.patch.object(module['grp'], 'getgrnam',
                               side_effect=lambda n: group if n == 'remotemic' else access), \
             mock.patch.object(module['pwd'], 'getpwall', return_value=[pwd_entry]):
            with self.assertRaises(refusal):
                accounts(False)
            self.assertEqual(accounts(True), {'uid': 987, 'gid': 987, 'access_gid': 986})
            for field, bad in (('pw_uid', 0), ('pw_uid', 12345),
                               ('pw_gid', 999), ('pw_shell', '/bin/sh'), ('pw_dir', '/home/broker')):
                old = getattr(user, field)
                setattr(user, field, bad)
                with self.assertRaises(refusal):
                    accounts(True)
                setattr(user, field, old)
            group.gr_mem = ['foreign']
            with self.assertRaises(refusal):
                accounts(True)

    def test_offline_systemd_parsers(self):
        tools = {name: shutil.which(name) for name in
                 ('systemd-analyze', 'systemd-sysusers', 'systemd-tmpfiles')}
        self.assertTrue(all(tools.values()), 'systemd parser tools required for verification')
        self.system()
        base = self.stage / 'etc/systemd/system'
        for name in ('sysinit.target', 'shutdown.target', 'sockets.target', 'basic.target'):
            (base / name).write_text('[Unit]\nDescription=Offline fixture target\n')
        (base / 'systemd-tmpfiles-setup.service').write_text(
            '[Service]\nType=oneshot\nExecStart=/usr/local/lib/remotemic/receiver\n')
        # --root makes validation resolve absolute ExecStart paths inside staging.
        args = [tools['systemd-analyze'], '--root=' + str(self.stage), '--man=no',
                'verify', '/etc/systemd/system/remotemic.socket',
                '/etc/systemd/system/remotemic@.service',
                '/etc/systemd/user/remotemic-bridge.service']
        result = subprocess.run(args, text=True, capture_output=True,
                                env=dict(os.environ, SYSTEMD_UNIT_PATH='/etc/systemd/system:/etc/systemd/user'))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([tools['systemd-sysusers'], '--root=' + str(self.stage),
                                 '--dry-run', str(self.stage / 'etc/sysusers.d/remotemic.conf')],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Explicit account fixtures for tmpfiles name resolution; no host lookup.
        (self.stage / 'etc/passwd').write_text(
            'root:x:0:0:root:/root:/bin/sh\n'
            'remotemic:x:987:987:fixture:/nonexistent:/usr/sbin/nologin\n'
            'desktop:x:12345:12345:fixture:/nonexistent:/bin/sh\n')
        (self.stage / 'etc/group').write_text(
            'root:x:0:\nremotemic:x:987:\nremotemic-users:x:986:\ndesktop:x:12345:\n')
        result = subprocess.run([tools['systemd-tmpfiles'], '--root=' + str(self.stage),
                                 '--dry-run', '--create', str(self.stage / 'etc/tmpfiles.d/remotemic.conf')],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.stage / 'run/remotemic-bridge').exists())

    def test_manifest_not_arbitrary_delete_authority(self):
        self.system()
        manifest = self.stage / 'usr/local/lib/remotemic/install-manifest.json'
        data = json.loads(manifest.read_text())
        victim = self.stage / 'victim'
        victim.write_text('keep')
        data['files']['/victim'] = dict(next(iter(data['files'].values())))
        manifest.write_text(json.dumps(data))
        self.system('--uninstall', ok=False)
        self.assertEqual(victim.read_text(), 'keep')


if __name__ == '__main__':
    unittest.main(verbosity=2)
