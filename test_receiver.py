import contextlib
import fcntl
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

loader = importlib.machinery.SourceFileLoader('receiver', str(Path(__file__).with_name('remote-mic-receive')))
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
r = importlib.util.module_from_spec(spec)
loader.exec_module(r)


class LabelTests(unittest.TestCase):
    def test_absent_and_empty(self):
        self.assertIsNone(r.parse_label([]))
        for args in (["--name", ""], ["--name", "   "], ["--name="],
                     ["--name=   "]):
            with self.subTest(args=args):
                self.assertIsNone(r.parse_label(args))

    def test_valid_labels(self):
        for label in ("Микрофон", "a=b", '"цитата"', "$(command)",
                      "`command`", "a; b", "🎤", "a" * 64):
            for args in (["--name", "  " + label + "  "],
                         ["--name=  " + label + "  "]):
                with self.subTest(args=args):
                    self.assertEqual(r.parse_label(args), label)

    def test_rejects_bad_arguments_without_echo(self):
        cases = [
            ["secret"], ["--name"], ["--other", "secret"],
            ["--name", "secret", "extra"],
            ["--name=secret", "--name=again"],
            ["--name", "secret", "--name", "again"],
            ["--name", "secret", "--name=again"],
            ["--name", "a" * 65], ["--name=" + "a" * 65],
            ["--name", None], ["--name", 7], [None],
        ]
        for char in ("\x00", "\t", "\n", "\r", "\x1f", "\x7f",
                     "\x85", "\u200b", "\u2028", "\u00a0", "\ud800"):
            for value in (char, char + "secret", "secret" + char,
                          "sec" + char + "ret"):
                cases.extend((["--name", value], ["--name=" + value]))
        messages = set()
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaises(ValueError) as caught:
                    r.parse_label(args)
                messages.add(str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(len(messages), 1)

    def test_description_without_label(self):
        self.assertEqual(r.description_value("RemoteMic-01", None),
                         "RemoteMic-01")
        self.assertEqual(r.description_value("internal-node", None),
                         "internal-node")

    def test_description_is_exact_json_string(self):
        for label in ("Микрофон", 'Кавычки " и \\', "$(command); `code`",
                      "", "🎤"):
            with self.subTest(label=label):
                result = r.description_value("RemoteMic-01", label)
                self.assertEqual(result, r.json.dumps("RemoteMic · " + label,
                                                   ensure_ascii=False))
                self.assertEqual(r.json.loads(result), "RemoteMic · " + label)
                self.assertTrue(result.startswith('"') and result.endswith('"'))
        self.assertEqual(r.description_value("RemoteMic-01", "Голос"),
                         '"RemoteMic · Голос"')


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.chmod(self.tmp.name, 0o700)
        self.env = patch.dict(os.environ, {'XDG_RUNTIME_DIR': self.tmp.name})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.directory, self.dfd = r.runtime_directory()
        self.addCleanup(os.close, self.dfd)

    def test_private_directory(self):
        self.assertEqual(os.stat(self.directory).st_mode & 0o777, 0o700)

    def test_reject_insecure_runtime(self):
        os.chmod(self.tmp.name, 0o755)
        with self.assertRaises(r.ReceiverError):
            r.runtime_directory()

    def test_reject_symlink_directory(self):
        os.rmdir(self.directory)
        os.symlink(self.tmp.name, self.directory)
        with self.assertRaises((r.ReceiverError, OSError)):
            r.runtime_directory()

    def test_lock_symlink_and_permissions(self):
        os.symlink('missing', 'bad.lock', dir_fd=self.dfd)
        with self.assertRaises(OSError):
            r.open_lock(self.dfd, 'bad.lock')
        fd = r.open_lock(self.dfd, 'good.lock')
        os.close(fd)
        os.chmod(self.directory / 'good.lock', 0o644)
        with self.assertRaises(r.ReceiverError):
            r.open_lock(self.dfd, 'good.lock')

    def test_number_locks_are_independent_and_reused(self):
        a, afd = r.reserve_number(self.dfd)
        b, bfd = r.reserve_number(self.dfd)
        try:
            self.assertEqual((a, b), (1, 2))
            os.close(afd)
            afd = None
            c, cfd = r.reserve_number(self.dfd)
            self.assertEqual(c, 1)
            os.close(cfd)
        finally:
            if afd is not None:
                os.close(afd)
            os.close(bfd)
        self.assertTrue((self.directory / 'channel-1.lock').exists())

    def test_shared_leases_survive_one_client_exit(self):
        a = r.open_lock(self.dfd, 'lease.lock')
        b = r.open_lock(self.dfd, 'lease.lock')
        watcher = r.open_lock(self.dfd, 'lease.lock')
        try:
            fcntl.flock(a, fcntl.LOCK_SH)
            fcntl.flock(b, fcntl.LOCK_SH)
            self.assertFalse(r.try_lock(watcher, fcntl.LOCK_EX))
            os.close(a)
            a = None
            self.assertFalse(r.try_lock(watcher, fcntl.LOCK_EX))
            os.close(b)
            b = None
            self.assertTrue(r.try_lock(watcher, fcntl.LOCK_EX))
        finally:
            for fd in (a, b, watcher):
                if fd is not None:
                    os.close(fd)

    def test_legacy_and_duplicate_sources_rejected(self):
        legacy = [{'info': {'props': {'node.name': 'RemoteMic'}}}]
        with self.assertRaisesRegex(r.ReceiverError, 'migration'):
            r.has_mixer(legacy)
        good = [{'info': {'props': {'node.name': 'RemoteMic', 'remote.mix': 'v1'}}}]
        self.assertTrue(r.has_mixer(good))
        with self.assertRaisesRegex(r.ReceiverError, 'multiple'):
            r.has_mixer(good + good)
        self.assertFalse(r.has_mixer([]))

    def test_dump_is_bounded_and_does_not_consume_stdin(self):
        with patch.object(r.subprocess, 'run', return_value=Mock(stdout='[]')) as run:
            self.assertEqual(r.dump_nodes(), [])
        args, kw = run.call_args
        self.assertEqual(args[0], ['/usr/bin/pw-dump'])
        self.assertIs(kw['stdin'], subprocess.DEVNULL)
        self.assertGreater(kw['timeout'], 0)

    def test_exact_channel_command(self):
        argv = r.channel_command(2)
        self.assertEqual(argv[:12], ['/usr/bin/pw-cat', '-p', '--raw', '--rate', '48000', '--channels', '1', '--format', 's16', '--target', '0', '-P'])
        self.assertIn('node.name = RemoteMic-02', argv[12])
        self.assertIn('remote.channel = v1', argv[12])
        self.assertEqual(argv[-1], '-')

    def test_config_recipe(self):
        for text in ('audio.convert.* = audioconvert/libspa-audioconvert',
                     'support.* = support/libspa-support',
                     'libpipewire-module-protocol-native',
                     'libpipewire-module-client-node',
                     'libpipewire-module-adapter',
                     'combine.mode = source', 'remote.mix = v1',
                     'node.name = "~^RemoteMic-[0-9]+$"',
                     'combine.audio.position = [ MONO ]'):
            self.assertIn(text, r.CONFIG)

    def test_named_channel_preserves_system_name(self):
        self.assertNotIn('node.description', r.CONFIG.split('stream.rules =', 1)[1])
        props = r.channel_command(2, 'MacBook Air M1')[12]
        self.assertIn('node.name = RemoteMic-02 ', props)
        self.assertIn('node.description = "RemoteMic · MacBook Air M1" ', props)
        self.assertIn('node.description = RemoteMic-02 ', r.channel_command(2)[12])

    def test_main_keeps_only_channel_and_lease_across_exec(self):
        lease = r.open_lock(self.dfd, 'test-lease.lock')
        number = r.open_lock(self.dfd, 'test-number.lock')

        def exec_failure(path, argv):
            self.assertEqual(path, '/usr/bin/pw-cat')
            self.assertEqual(argv, r.channel_command(2))
            self.assertTrue(os.get_inheritable(lease))
            self.assertTrue(os.get_inheritable(number))
            raise OSError('test exec')

        with patch.object(r, 'acquire_channel', return_value=(2, number, lease)), \
             patch.object(r.os, 'execv', side_effect=exec_failure), \
             patch.object(r.sys, 'argv', ['remote-mic-receive']), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(r.main(), 1)
        for fd in (lease, number):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_shutdown_only_uses_owned_child(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired('pipewire', 3), 0]
        r.stop_mixer(child)
        child.terminate.assert_called_once_with()
        child.kill.assert_called_once_with()
        self.assertEqual(child.wait.call_count, 2)

    def test_two_clients_get_live_independent_channels(self):
        with patch.object(r, 'dump_nodes', return_value=[]), \
             patch.object(r, 'start_supervisor') as start:
            first = r.acquire_channel()
            # Emulate a supervisor holding its inherited manager description.
            manager = r.open_lock(self.dfd, 'manager.lock')
            fcntl.flock(manager, fcntl.LOCK_EX)
            nodes = [{'info': {'props': {'node.name': 'RemoteMic', 'remote.mix': 'v1'}}}]
            try:
                with patch.object(r, 'dump_nodes', return_value=nodes):
                    second = r.acquire_channel()
                try:
                    self.assertEqual((first[0], second[0]), (1, 2))
                    start.assert_called_once()
                    probe = r.open_lock(self.dfd, 'lease.lock')
                    try:
                        self.assertFalse(r.try_lock(probe, fcntl.LOCK_EX))
                    finally:
                        os.close(probe)
                finally:
                    for fd in second[1:]:
                        os.close(fd)
            finally:
                os.close(manager)
                for fd in first[1:]:
                    os.close(fd)

    def test_supervisor_lifecycle_without_fork_or_audio(self):
        manager = r.open_lock(self.dfd, 'manager.lock')
        reader, writer = os.pipe()
        child = Mock()
        child.poll.return_value = None
        nodes = [{'info': {'props': {'node.name': 'RemoteMic', 'remote.mix': 'v1'}}}]
        opened = []
        real_open = r.open_lock

        def track_open(*args):
            fd = real_open(*args)
            opened.append(fd)
            return fd

        try:
            with patch.object(r.os, 'setsid'), patch.object(r, 'detach_fds') as detach, \
                 patch.object(r.signal, 'signal'), \
                 patch.object(r.subprocess, 'Popen', return_value=child) as popen, \
                 patch.object(r, 'dump_nodes', return_value=nodes), \
                 patch.object(r, 'open_lock', side_effect=track_open), \
                 patch.object(r.fcntl, 'flock') as flock, \
                 patch.object(r.os, '_exit', side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    r.supervise(self.directory, self.dfd, manager, writer)
                detach.assert_called_once_with({self.dfd, manager, writer})
                self.assertEqual(flock.call_args_list,
                                 [unittest.mock.call(opened[0], fcntl.LOCK_EX),
                                  unittest.mock.call(opened[1], fcntl.LOCK_EX)])
                self.assertEqual(popen.call_args.args[0][:2], ['/usr/bin/pipewire', '-c'])
                config = Path(popen.call_args.args[0][2])
                self.assertTrue(config.is_absolute())
                self.assertFalse(config.exists())
                child.terminate.assert_called_once_with()
                self.assertEqual(os.read(reader, 128), b'OK\n')
        finally:
            for fd in [reader, manager] + opened:
                os.close(fd)

    def test_startup_failure_does_not_leak_client_locks(self):
        with patch.object(r, 'dump_nodes', return_value=[]), \
             patch.object(r, 'start_supervisor', side_effect=r.ReceiverError('startup failed')):
            with self.assertRaisesRegex(r.ReceiverError, 'startup failed'):
                r.acquire_channel()
        for name in ('start.lock', 'lease.lock', 'manager.lock'):
            fd = r.open_lock(self.dfd, name)
            try:
                self.assertTrue(r.try_lock(fd, fcntl.LOCK_EX))
            finally:
                os.close(fd)

    def test_old_mixer_does_not_silently_drop_named_channels(self):
        old = [{'info': {'props': {'node.name': 'RemoteMic', 'remote.mix': 'v1'}}}]
        with patch.object(r, 'dump_nodes', return_value=old), patch.object(r, 'start_supervisor') as start:
            with self.assertRaisesRegex(r.ReceiverError, 'old mixer'):
                r.acquire_channel('MacBook')
            start.assert_not_called()

    def test_migration_error_never_starts_supervisor(self):
        legacy = [{'info': {'props': {'node.name': 'RemoteMic'}}}]
        with patch.object(r, 'dump_nodes', return_value=legacy), \
             patch.object(r, 'start_supervisor') as start:
            with self.assertRaisesRegex(r.ReceiverError, 'migration'):
                r.acquire_channel()
            start.assert_not_called()

    def test_dump_timeout_is_explicit(self):
        with patch.object(r.subprocess, 'run', side_effect=subprocess.TimeoutExpired('pw-dump', 3)):
            with self.assertRaisesRegex(r.ReceiverError, 'pw-dump failed'):
                r.dump_nodes()

    def test_startup_releases_start_lock_when_cleanup_has_lease(self):
        lease = r.open_lock(self.dfd, 'lease.lock')
        fcntl.flock(lease, fcntl.LOCK_EX)
        try:
            with patch.object(r.time, 'sleep', side_effect=RuntimeError('retry')):
                with self.assertRaisesRegex(RuntimeError, 'retry'):
                    r.acquire_channel()
            startup = r.open_lock(self.dfd, 'start.lock')
            try:
                self.assertTrue(r.try_lock(startup, fcntl.LOCK_EX))
            finally:
                os.close(startup)
        finally:
            os.close(lease)


if __name__ == '__main__':
    unittest.main()
