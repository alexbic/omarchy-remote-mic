#!/usr/bin/python3 -I
"""Local-only transport tests. All path/identity substitution lives here, not in production."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
TARGET = HERE / 'remotemic.py'


def load():
    spec = importlib.util.spec_from_file_location('transport', TARGET)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def worker(config):
    m = load()
    m.PUBLIC_SOCKET = config['public']
    m.BRIDGE_DIR = config['directory']
    m.BRIDGE_SOCKET = config['bridge']
    m.RECEIVER = config['receiver']
    m.HEADER_TIMEOUT = 0.8
    m.STALL_TIMEOUT = 1.5
    m.FINISH_TIMEOUT = 1.0
    m.CONNECT_TIMEOUT = 0.8
    # Explicit test doubles: production still performs every SO_PEERCRED check.
    m.pwd = types.SimpleNamespace(getpwnam=lambda name: types.SimpleNamespace(
        pw_uid=config.get('authorized_uid', os.getuid())))
    m.grp = types.SimpleNamespace(getgrnam=lambda name: types.SimpleNamespace(gr_gid=os.getgid()))
    sys.argv = config['argv']
    raise SystemExit(m.main())


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='remotemic-test-')
        self.root = Path(self.tmp.name)
        self.directory = self.root / 'bridge'
        self.directory.mkdir(mode=0o710)
        self.directory.chmod(0o2710)
        self.result = self.root / 'record.json'
        self.audio = self.root / 'audio'
        self.receiver = self.root / 'receiver'
        self.receiver.write_text('#!' + sys.executable + '\n'
            'import sys,json,pathlib\n'
            'data=sys.stdin.buffer.read()\n'
            f'pathlib.Path({str(self.audio)!r}).write_bytes(data)\n'
            f'pathlib.Path({str(self.result)!r}).write_text(json.dumps(sys.argv[1:]))\n')
        self.receiver.chmod(0o700)
        self.config = dict(public=str(self.root / 'public.sock'),
            directory=str(self.directory), bridge=str(self.directory / 'in.sock'),
            receiver=str(self.receiver))
        self.children = []

    def tearDown(self):
        for p in self.children:
            if p.poll() is None:
                p.terminate()
            try:
                p.communicate(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
        self.tmp.cleanup()

    def spawn(self, argv, stdin=subprocess.PIPE, **updates):
        config = dict(self.config, argv=argv, **updates)
        p = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()),
                              '--worker', json.dumps(config)], stdin=stdin,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.children.append(p)
        return p

    def bridge(self, **updates):
        p = self.spawn(['remotemic.py', 'bridge'], **updates)
        end = time.monotonic() + 3
        while True:
            if p.poll() is not None:
                self.fail('bridge exited: ' + repr(p.communicate()))
            if time.monotonic() > end:
                self.fail('bridge did not start')
            try:
                with socket.socket(socket.AF_UNIX) as probe:
                    probe.connect(self.config['bridge'])
                if Path(self.config['bridge']).stat().st_mode & 0o7777 == 0o660:
                    # Allow the closed readiness probe to leave the worker set.
                    time.sleep(.05)
                    return p
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            time.sleep(.01)

    def broker(self, uid=None):
        a, b = socket.socketpair()
        p = self.spawn(['remotemic.py', 'broker', str(os.getuid() if uid is None else uid)], stdin=b)
        b.close()
        a.settimeout(4)
        return p, a

    def header(self, name=''):
        encoded = name.encode()
        return b'RMC1' + struct.pack('!H', len(encoded)) + encoded

    def status(self, sock):
        data = b''
        while True:
            block = sock.recv(1024)
            if not block:
                return data
            data += block

    def test_01_cli_invalid_and_stdout_empty(self):
        for argv in (['remotemic.py'], ['remotemic.py', 'bridge', 'x'],
                     ['remotemic.py', 'broker', '-1'], ['remotemic.py', 'broker', '١'],
                     ['remote-mic-receive', '--other'],
                     ['remote-mic-receive', '--name'],
                     ['remote-mic-receive', '--name=x', '--name=y'],
                     ['remote-mic-receive', '--name', 'x\ny'],
                     ['remote-mic-receive', '--name', 'x' * 65]):
            with self.subTest(argv=argv):
                p = self.spawn(argv)
                out, _ = p.communicate(timeout=3)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(out, b'')

    def test_02_headers_rejected_without_receiver(self):
        self.bridge()
        for packet in (b'BAD!\x00\x00', b'RMC1\x01\x01', self.header('a\nb'),
                       b'RMC1\x00\x01\xff', self.header('x' * 65), b'RMC1\x00'):
            with self.subTest(packet=packet):
                p, s = self.broker()
                with s:
                    s.sendall(packet)
                    s.shutdown(socket.SHUT_WR)
                    self.assertEqual(self.status(s), b'RMER000\n')
                self.assertNotEqual(p.wait(timeout=3), 0)
        self.assertFalse(self.result.exists())

    def test_03_broker_bridge_receiver_roundtrip_and_logs(self):
        self.bridge()
        p, s = self.broker()
        pcm = bytes(range(256)) * 4096
        with s:
            s.sendall(self.header('  микрофон ; $HOME  ') + pcm)
            s.shutdown(socket.SHUT_WR)
            self.assertEqual(self.status(s), b'RMOK000\n')
        out, err = p.communicate(timeout=3)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(out, b'')
        self.assertEqual(err.decode().splitlines(),
                         [f'start uid={os.getuid()}', f'end uid={os.getuid()}'])
        self.assertEqual(self.audio.read_bytes(), pcm)
        self.assertEqual(json.loads(self.result.read_text()), ['--name', 'микрофон ; $HOME'])

    def test_04_desktop_uid_mismatch_no_audio_needed(self):
        self.bridge()
        p, s = self.broker(os.getuid() + 1)
        with s:
            s.sendall(self.header())
            self.assertEqual(self.status(s), b'RMER000\n')
        self.assertNotEqual(p.wait(timeout=3), 0)
        self.assertFalse(self.result.exists())

    def test_05_bridge_authorization(self):
        self.bridge(authorized_uid=os.getuid() + 1)
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(self.config['bridge'])
            self.assertEqual(self.status(s), b'RMER000\n')
        self.assertFalse(self.result.exists())

    def test_06_receiver_early_failure_without_audio(self):
        self.receiver.write_text('#!' + sys.executable + '\nraise SystemExit(7)\n')
        self.bridge()
        p, s = self.broker()
        with s:
            s.sendall(self.header())
            self.assertEqual(self.status(s), b'RMER000\n')
        self.assertNotEqual(p.wait(timeout=3), 0)

    def test_07_bridge_header_timeout(self):
        self.bridge()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(self.config['bridge'])
            s.sendall(b'RM')
            self.assertEqual(self.status(s), b'RMER000\n')

    def test_08_foreign_file_and_restart_cleanup(self):
        path = Path(self.config['bridge'])
        path.write_text('do not delete')
        p = self.spawn(['remotemic.py', 'bridge'])
        self.assertNotEqual(p.wait(timeout=3), 0)
        self.assertEqual(path.read_text(), 'do not delete')
        path.unlink()
        first = self.bridge()
        second = self.spawn(['remotemic.py', 'bridge'])
        self.assertNotEqual(second.wait(timeout=3), 0)
        self.assertTrue(path.is_socket())
        first.terminate()
        self.assertEqual(first.wait(timeout=3), 0)
        self.assertFalse(path.exists())
        third = self.bridge()
        self.assertEqual(path.stat().st_mode & 0o7777, 0o660)
        self.assertEqual(path.stat().st_gid, os.getgid())
        third.terminate()
        self.assertEqual(third.wait(timeout=3), 0)

    def test_09_client_end_to_end_and_blank_name(self):
        self.bridge()
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(self.config['public'])
            listener.listen()
            client = self.spawn(['remote-mic-receive', '--name=   '])
            connection, _ = listener.accept()
            broker = self.spawn(['remotemic.py', 'broker', str(os.getuid())], stdin=connection)
            connection.close()
            out, _ = client.communicate(b'pcm\x00\xff', timeout=4)
            self.assertEqual(client.returncode, 0)
            self.assertEqual(out, b'')
            self.assertEqual(broker.wait(timeout=3), 0)
        self.assertEqual(self.audio.read_bytes(), b'pcm\x00\xff')
        self.assertEqual(json.loads(self.result.read_text()), [])

    def test_10_client_rejection_while_stdin_open(self):
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(self.config['public'])
            listener.listen()
            p = self.spawn(['remote-mic-receive'])
            s, _ = listener.accept()
            with s:
                s.recv(6)
                s.sendall(b'RMER000\n')
            self.assertNotEqual(p.wait(timeout=3), 0)
            self.assertEqual(p.stdout.read(), b'')

    def test_11_direct_bridge_header_validation(self):
        self.bridge()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(self.config['bridge'])
            s.sendall(self.header('bad\nname'))
            self.assertEqual(self.status(s), b'RMER000\n')
        self.assertFalse(self.result.exists())

    def test_12_capacity_and_shutdown_reaps_receivers(self):
        markers = self.root / 'pids'
        markers.mkdir()
        self.receiver.write_text('#!' + sys.executable + '\n'
            'import os,pathlib,sys\n'
            f'(pathlib.Path({str(markers)!r}) / str(os.getpid())).touch()\n'
            'sys.stdin.buffer.read()\n')
        bridge = self.bridge()
        sockets = []
        try:
            for _ in range(32):
                s = socket.socket(socket.AF_UNIX)
                sockets.append(s)
                s.settimeout(3)
                s.connect(self.config['bridge'])
                s.sendall(self.header())
            end = time.monotonic() + 1.2
            while len(list(markers.iterdir())) != 32 and time.monotonic() < end:
                time.sleep(.01)
            pids = [int(path.name) for path in markers.iterdir()]
            self.assertEqual(len(pids), 32)
            with socket.socket(socket.AF_UNIX) as extra:
                extra.settimeout(3)
                extra.connect(self.config['bridge'])
                self.assertEqual(self.status(extra), b'RMER000\n')
            bridge.terminate()
            self.assertEqual(bridge.wait(timeout=3), 0)
            for pid in pids:
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
        finally:
            for s in sockets:
                s.close()

    def test_13_client_disconnect_and_invalid_status_without_audio(self):
        for response in (b'', b'internal secret', b'RMOK000\n', b'RMER000\nextra'):
            with self.subTest(response=response):
                path = Path(self.config['public'])
                with socket.socket(socket.AF_UNIX) as listener:
                    listener.settimeout(3)
                    listener.bind(str(path))
                    listener.listen()
                    p = self.spawn(['remote-mic-receive'])
                    s, _ = listener.accept()
                    with s:
                        s.recv(6)
                        if response:
                            s.sendall(response)
                    self.assertNotEqual(p.wait(timeout=3), 0)
                    self.assertEqual(p.stdout.read(), b'')
                path.unlink()

    def test_14_finish_deadline_and_forced_reap(self):
        marker = self.root / 'pid'
        self.receiver.write_text('#!' + sys.executable + '\n'
            'import os,pathlib,signal,sys,time\n'
            'signal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
            f'pathlib.Path({str(marker)!r}).write_text(str(os.getpid()))\n'
            'sys.stdin.buffer.read()\n'
            'time.sleep(20)\n')
        self.bridge()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(4)
            s.connect(self.config['bridge'])
            s.sendall(self.header())
            s.shutdown(socket.SHUT_WR)
            self.assertEqual(self.status(s), b'RMER000\n')
        with self.assertRaises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)

    def test_15_stall_deadline(self):
        self.bridge()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(4)
            s.connect(self.config['bridge'])
            s.sendall(self.header())
            self.assertEqual(self.status(s), b'RMER000\n')

    def test_16_stale_socket_and_replacement_not_unlinked(self):
        path = Path(self.config['bridge'])
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(path))
            path.chmod(0o660)
        bridge = self.bridge()
        path.unlink()
        path.write_text('replacement')
        bridge.terminate()
        self.assertEqual(bridge.wait(timeout=3), 0)
        self.assertEqual(path.read_text(), 'replacement')

    def test_17_real_executable_dispatch(self):
        self.assertEqual(TARGET.read_bytes().splitlines()[0], b'#!/usr/bin/python3 -I')
        self.assertTrue(os.access(TARGET, os.X_OK))
        link = self.root / 'remote-mic-receive'
        link.symlink_to(TARGET)
        for command in ([str(TARGET)], [str(TARGET), 'broker', '-1'],
                        [str(link), 'bridge'], [str(link), '--name', 'bad\nname']):
            p = subprocess.run(command, input=b'', capture_output=True, timeout=3)
            self.assertEqual(p.returncode, 2)
            self.assertEqual(p.stdout, b'')

    def test_18_regular_file_stdin_and_fragmented_reply(self):
        pcm = b'\x00\xff' * 100000
        inputfile = self.root / 'input.pcm'
        inputfile.write_bytes(pcm)
        with socket.socket(socket.AF_UNIX) as listener, inputfile.open('rb') as audio:
            listener.settimeout(3)
            listener.bind(self.config['public'])
            listener.listen()
            p = self.spawn(['remote-mic-receive', '--name', 'Z'], stdin=audio)
            s, _ = listener.accept()
            with s:
                s.settimeout(3)
                request = self.status(s)
                self.assertEqual(request, self.header('Z') + pcm)
                for byte in b'RMOK000\n':
                    s.sendall(bytes([byte]))
                    time.sleep(.002)
            self.assertEqual(p.wait(timeout=3), 0)
            self.assertEqual(p.stdout.read(), b'')

    def test_19_utf8_limit_and_fragmented_header(self):
        self.bridge()
        p, s = self.broker()
        with s:
            for byte in self.header('😀' * 64):
                s.sendall(bytes([byte]))
            s.sendall(b'audio')
            s.shutdown(socket.SHUT_WR)
            self.assertEqual(self.status(s), b'RMOK000\n')
        self.assertEqual(p.wait(timeout=3), 0)
        self.assertEqual(json.loads(self.result.read_text()), ['--name', '😀' * 64])

    def test_20_untrusted_bridge_response_never_forwarded(self):
        with socket.socket(socket.AF_UNIX) as listener:
            listener.settimeout(3)
            listener.bind(self.config['bridge'])
            listener.listen()
            p, source = self.broker()
            with source:
                source.sendall(self.header())
                destination, _ = listener.accept()
                with destination:
                    destination.recv(6)
                    destination.sendall(b'secret traceback from backend')
                self.assertEqual(self.status(source), b'RMER000\n')
            self.assertNotEqual(p.wait(timeout=3), 0)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        worker(json.loads(sys.argv[2]))
    else:
        unittest.main(verbosity=2)
