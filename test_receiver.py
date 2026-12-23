import base64
import contextlib
import zlib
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

    def test_dump_spawn_failure_is_sanitized(self):
        with patch.object(r.subprocess, 'Popen', side_effect=OSError('secret')):
            with self.assertRaisesRegex(r.ReceiverError, '^pw-dump failed$'):
                r.dump_nodes()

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


class DumpTests(unittest.TestCase):
    # Only synthetic Python children: no shell, PipeWire, network or fixture files.
    def run_dump(self, code, fails=False, timeout=0.3):
        popen = subprocess.Popen
        children = []

        def spawn(argv, **kw):
            self.assertEqual(argv, ['/usr/bin/pw-dump', 'RemoteMic'])
            self.assertEqual(kw['stdin'], subprocess.DEVNULL)
            self.assertEqual(kw['stderr'], subprocess.DEVNULL)
            self.assertEqual(kw['stdout'], subprocess.PIPE)
            self.assertFalse(kw.get('text', False))
            child = popen(['/usr/bin/python3', '-B', '-c', code], **kw)
            children.append(child)
            return child

        start = r.time.monotonic()
        try:
            with patch.object(r.subprocess, 'Popen', side_effect=spawn), \
                 patch.object(r, 'DUMP_TIMEOUT', timeout, create=True):
                if fails:
                    with self.assertRaisesRegex(r.ReceiverError, '^pw-dump failed$') as caught:
                        r.dump_nodes()
                    self.assertIsNone(caught.exception.__cause__)
                    result = None
                else:
                    result = r.dump_nodes()
            self.assertLess(r.time.monotonic() - start, 2)
            for child in children:
                self.assertIsNotNone(child.returncode, 'child was not reaped')
                self.assertTrue(child.stdout.closed)
                with self.assertRaises(ChildProcessError):
                    os.waitpid(child.pid, os.WNOHANG)
            return result
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                child.stdout.close()

    def payload(self, data, fails=False):
        encoded = base64.b64encode(zlib.compress(data))
        return self.run_dump('import os, base64, zlib; data = zlib.decompress(base64.b64decode('
                             + repr(encoded) + '))\n'
                             'while data:\n'
                             ' n = os.write(1, data); data = data[n:]\n', fails)

    def test_empty_and_array(self):
        for data in (b'', b'[]', b' \n[ ]\t'):
            self.assertEqual(self.payload(data), [])

    def test_byte_limit_inclusive_and_sentinel(self):
        limit = 256 * 1024
        for size in (limit - 1, limit, limit + 1):
            with self.subTest(size=size):
                self.payload(b'[]' + b' ' * (size - 2), size > limit)
        # Count bytes, not Unicode code points, and never interpret a prefix as absence.
        self.payload(b'[{"padding":"' + 'я'.encode() * (limit // 2) + b'"}]', True)
        self.run_dump('import os, time\nos.write(1, b"[]" + b" " * (256*1024-1))\ntime.sleep(10)', True)

    def test_item_boundaries(self):
        for count in (31, 32, 33):
            with self.subTest(count=count):
                self.payload(r.json.dumps([{}] * count).encode(), count > 32)
        # Reject the 33rd item before asking the decoder to build it.
        with patch.object(r.json.JSONDecoder, 'raw_decode',
                          wraps=r.json.JSONDecoder().raw_decode) as decode:
            self.payload(b'[' + b'{},' * 32 + b'{}]', True)
            self.assertEqual(decode.call_count, 32)

    def test_malformed_and_shapes(self):
        for data in (b' ', b'\n\t', b'\xff', b'{}', b'null', b'[', b'[]secret',
                     b'[{},]', b'[,{}]', b'[{} {}]', b'[0]', b'[null]', b'[[]]',
                     b'[{"info":null}]', b'[{"info":[]}]',
                     b'[{"info":{"props":null}}]', b'[{"info":{"props":[]}}]',
                     b'[{"secret":NaN}]', b'[{"a":1,"a":2}]',
                     b'[' * 1000 + b']' * 1000):
            with self.subTest(data=data[:80]):
                self.payload(data, True)

    def test_exact_name_minimal_retention_legacy_and_duplicates(self):
        props = {'node.name': 'RemoteMic', 'remote.mix': 'v1',
                 'remote.labels': 'supported'}
        nodes = [{'id': 1, 'info': {'props': dict(props, secret='discard')}},
                 {'info': {'props': {'node.name': 'RemoteMic-01'}}},
                 {'info': {'props': {'node.name': 'prefixRemoteMic'}}}, {}]
        selected = self.payload(r.json.dumps(nodes).encode())
        self.assertEqual(selected, [{'info': {'props': props}}])
        self.assertTrue(r.has_mixer(selected))
        duplicate = self.payload(r.json.dumps(nodes[:1] * 2).encode())
        with self.assertRaisesRegex(r.ReceiverError, 'multiple'):
            r.has_mixer(duplicate)
        legacy = self.payload(b'[{"info":{"props":{"node.name":"RemoteMic"}}}]')
        with self.assertRaisesRegex(r.ReceiverError, 'migration'):
            r.has_mixer(legacy)

    def test_nonzero_even_with_empty_or_valid_output(self):
        for data in (b'', b'[]', b'secret'):
            self.run_dump('import os; os.write(1, ' + repr(data) + '); os._exit(7)', True)

    def test_stdin_eof_and_stderr_flood(self):
        self.assertEqual(self.run_dump(
            'import os\n'
            'assert os.read(0, 1) == b""\n'
            'for _ in range(128): os.write(2, b"secret" * 8192)\n'
            'os.write(1, b"[]")'), [])

    def test_hangs_open_closed_and_trickling_stdout(self):
        for prelude in ('', 'os.close(1)', 'os.write(1, b"[]"); os.close(1)'):
            with self.subTest(prelude=prelude):
                self.run_dump('import os, time\n' + prelude + '\ntime.sleep(10)', True)
        self.run_dump('import os, time\nwhile True:\n os.write(1, b" "); time.sleep(0.02)', True)

    def test_nesting_boundary_and_string_delimiters(self):
        # Outer array + object + nested arrays: exactly 32 levels is allowed.
        for depth in (31, 32, 33):
            data = b'[{"ignored":' + b'[' * (depth - 2) + b'0' + b']' * (depth - 2) + b'}]'
            with self.subTest(depth=depth):
                self.payload(data, depth > 32)
        self.payload(r.json.dumps([{'ignored': ('[{}]"\\' * 100)}]).encode())
        self.payload(b'[{"ignored":"\xc3"}]', True)
        self.payload(b'[{"info":{"props":{"node.name":"RemoteMic"}}}', True)

    def test_reads_are_capped_before_decoding(self):
        real_read = os.read
        consumed = 0
        sizes = []

        def read(fd, size):
            nonlocal consumed
            self.assertGreater(size, 0)
            self.assertLessEqual(size, 256 * 1024 + 1 - consumed)
            result = real_read(fd, size)
            consumed += len(result)
            sizes.append(size)
            return result

        # Popen itself reads its exec-error pipe: start recording only once
        # dump_nodes makes stdout nonblocking.
        real_set_blocking = os.set_blocking
        active = False

        def set_blocking(fd, blocking):
            nonlocal active
            real_set_blocking(fd, blocking)
            active = True

        def tracked_read(fd, size):
            return read(fd, size) if active else real_read(fd, size)

        with patch.object(r.os, 'read', side_effect=tracked_read), \
             patch.object(r.os, 'set_blocking', side_effect=set_blocking), \
             patch.object(r, 'parse_dump') as parse:
            self.payload(b'[]' + b' ' * (256 * 1024 - 1), True)
            parse.assert_not_called()
        self.assertEqual(consumed, 256 * 1024 + 1)
        self.assertTrue(sizes)

    def test_read_failure_kills_and_reaps(self):
        real_read = os.read
        real_set_blocking = os.set_blocking
        active = False

        def set_blocking(fd, blocking):
            nonlocal active
            real_set_blocking(fd, blocking)
            active = True

        def read(fd, size):
            if active:
                raise OSError('secret')
            return real_read(fd, size)

        with patch.object(r.os, 'read', side_effect=read), \
             patch.object(r.os, 'set_blocking', side_effect=set_blocking):
            self.run_dump('import os, time; os.write(1, b"[]"); time.sleep(10)', True)

    def test_default_deadline_includes_spawn_read_and_wait(self):
        self.assertEqual(r.DUMP_TIMEOUT, 3)
        # EOF does not grant a fresh timeout to wait().
        with patch.object(r.time, 'monotonic', side_effect=[10, 11, 12, 12.5, 12.6, 12.7]), \
             patch.object(r.select, 'select', return_value=([123], [], [])), \
             patch.object(r.os, 'set_blocking'), \
             patch.object(r.os, 'read', return_value=b''), \
             patch.object(r.subprocess, 'Popen') as spawn:
            child = spawn.return_value
            child.stdout.fileno.return_value = 123
            child.wait.return_value = 0
            self.assertEqual(r.dump_nodes(), [])
            self.assertEqual(child.wait.call_args.kwargs['timeout'], 0.5)
            child.kill.assert_not_called()


if __name__ == '__main__':
    unittest.main()
