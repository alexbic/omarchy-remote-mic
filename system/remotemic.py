#!/usr/bin/python3 -I
"""Linux System PCM transport (stdlib only).

Install this identical executable as /usr/local/bin/remote-mic-receive and
/usr/local/lib/remotemic/remotemic.py. Dispatch is strictly by basename.
Public socket: /run/remotemic.sock, systemd Accept=yes, StandardInput=socket;
service runs as remotemic: remotemic.py broker DESKTOP_NUMERIC_UID.
Access to that socket is the ingress authorization boundary (set its group
and mode in the socket unit). No supplementary client identity is forwarded.

Desktop service: remotemic.py bridge. tmpfiles must precreate
/run/remotemic-bridge, desktop-owned, group remotemic, exactly mode 2710.
Bridge creates in.sock, mode 0660, inherited group. Receiver is the fixed
/usr/local/lib/remotemic/receiver [--name LABEL], no shell, stdin=PCM,
stdout/stderr=/dev/null, fixed environment. It must wait for EOF and exit 0.

Wire, both hops: b'RMC1', uint16 big-endian UTF-8 byte length (0..256),
label, arbitrary PCM until SHUT_WR/EOF. Labels: printable Unicode, strip,
maximum 64 characters; blank means no --name. Invalid UTF-8 is rejected.
Reply: exactly b'RMOK000\\n' or b'RMER000\\n', then EOF; no diagnostics on wire.
Success requires receiver exit 0 after input EOF. PCM format is not inspected.
Header/connect 5s; no progress 30s; EOF-to-completion 10s. Bounded 64KiB
buffers and 32 active sessions. No total duration limit for progressing audio.
SO_PEERCRED authenticates both internal directions before sending audio.
Only start/end plus kernel peer UID are logged; no labels, PCM or exceptions.
The bridge holds a directory flock; only its own stale socket may be removed,
and shutdown unlinks only the inode created by this instance.
"""
import errno
import fcntl
import grp
import os
import pwd
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time

PUBLIC_SOCKET = '/run/remotemic.sock'
BRIDGE_DIR = '/run/remotemic-bridge'
BRIDGE_SOCKET = '/run/remotemic-bridge/in.sock'
RECEIVER = '/usr/local/lib/remotemic/receiver'
HEADER_TIMEOUT = 5.0
CONNECT_TIMEOUT = 5.0
STALL_TIMEOUT = 30.0
FINISH_TIMEOUT = 10.0
MAX_CLIENTS = 32
BUFFER_SIZE = 65536
OK = b'RMOK000\n'
ERROR = b'RMER000\n'


class TransportError(Exception):
    pass


def normalize_name(value):
    if not value.isprintable() and value:
        raise ValueError('name')
    value = value.strip()
    if len(value) > 64:
        raise ValueError('name')
    return value


def parse_cli():
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    if name == 'remote-mic-receive':
        if not args:
            return ('client', '')
        if len(args) == 2 and args[0] == '--name':
            return ('client', normalize_name(args[1]))
        if len(args) == 1 and args[0].startswith('--name='):
            return ('client', normalize_name(args[0][7:]))
    elif name == 'remotemic.py':
        if args == ['bridge']:
            return ('bridge', None)
        if len(args) == 2 and args[0] == 'broker':
            uid = args[1]
            if uid and len(uid) <= 10 and all('0' <= c <= '9' for c in uid):
                number = int(uid)
                if number < 4294967295:
                    return ('broker', number)
    raise ValueError('arguments')


def check(deadline, stop=None):
    if (stop is not None and stop.is_set()) or time.monotonic() >= deadline:
        raise TransportError()


def poll(events, deadline, stop=None):
    check(deadline, stop)
    p = select.poll()  # poll, not epoll: regular-file stdin must also work.
    for fd, mask in events.items():
        p.register(fd, mask)
    return dict(p.poll(max(1, min(100, int((deadline - time.monotonic()) * 1000)))))


def receive_exact(sock, count, deadline, stop=None):
    data = bytearray()
    while len(data) < count:
        check(deadline, stop)
        try:
            block = sock.recv(count - len(data))
            if not block:
                raise TransportError()
            data.extend(block)
        except BlockingIOError:
            poll({sock.fileno(): select.POLLIN}, deadline, stop)
    return bytes(data)


def send_all(sock, data, deadline, stop=None):
    view = memoryview(data)
    while view:
        check(deadline, stop)
        try:
            sent = sock.send(view)
            if sent == 0:
                raise TransportError()
            view = view[sent:]
        except BlockingIOError:
            poll({sock.fileno(): select.POLLOUT}, deadline, stop)


def read_header(sock, stop=None):
    deadline = time.monotonic() + HEADER_TIMEOUT
    fixed = receive_exact(sock, 6, deadline, stop)
    magic, length = struct.unpack('!4sH', fixed)
    if magic != b'RMC1' or length > 256:
        raise TransportError()
    return normalize_name(receive_exact(sock, length, deadline, stop).decode('utf-8', 'strict'))


def header(name):
    encoded = normalize_name(name).encode('utf-8', 'strict')
    return struct.pack('!4sH', b'RMC1', len(encoded)) + encoded


def peer_uid(sock):
    return struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                             struct.calcsize('3i')))[1]


def connect(path, uid=None):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(CONNECT_TIMEOUT)
        sock.connect(path)
        if uid is not None and peer_uid(sock) != uid:
            raise TransportError()
        sock.setblocking(False)
        return sock
    except BaseException:
        sock.close()
        raise


def forward(source_fd, destination, prefix):
    """Bounded stdin->socket pump; always monitor the reverse status channel."""
    destination.setblocking(False)
    output = bytearray(prefix)
    reply = bytearray()
    eof = shut = False
    last = time.monotonic()
    finish = response_deadline = float('inf')
    while True:
        deadline = min(last + STALL_TIMEOUT, finish, response_deadline)
        events = {destination.fileno(): select.POLLIN | (select.POLLOUT if output else 0)}
        if not eof and len(output) < BUFFER_SIZE:
            events[source_fd] = select.POLLIN
        ready = poll(events, deadline)
        if destination.fileno() in ready:
            mask = ready[destination.fileno()]
            if mask & (select.POLLIN | select.POLLHUP | select.POLLERR):
                try:
                    block = destination.recv(9 - len(reply))
                except BlockingIOError:
                    block = None
                if block == b'':
                    if bytes(reply) == OK and shut:
                        return
                    raise TransportError()
                if block:
                    if not reply:
                        response_deadline = time.monotonic() + FINISH_TIMEOUT
                    reply.extend(block)
                    # Reject errors, arbitrary replies, trailing bytes, and premature success.
                    if not OK.startswith(reply) or (len(reply) == len(OK) and not shut):
                        raise TransportError()
            if mask & select.POLLOUT and output:
                try:
                    sent = destination.send(output)
                    if sent == 0:
                        raise TransportError()
                    del output[:sent]
                    last = time.monotonic()
                except BlockingIOError:
                    pass
        if source_fd in ready and not eof:
            try:
                block = os.read(source_fd, BUFFER_SIZE - len(output))
            except BlockingIOError:
                block = None
            if block == b'':
                eof = True
                finish = time.monotonic() + FINISH_TIMEOUT
            elif block:
                output.extend(block)
                last = time.monotonic()
        if eof and not output and not shut:
            destination.shutdown(socket.SHUT_WR)
            shut = True


def final_status(sock, success):
    try:
        sock.setblocking(False)
        send_all(sock, OK if success else ERROR,
                 time.monotonic() + min(1.0, FINISH_TIMEOUT))
        sock.shutdown(socket.SHUT_WR)
    except (OSError, TransportError):
        pass


def log(uid, phase):
    try:
        os.write(2, f'{phase} uid={uid}\n'.encode('ascii'))
    except OSError:
        pass


def client(name):
    with connect(PUBLIC_SOCKET) as sock:
        forward(0, sock, header(name))
    return 0


def broker(desktop_uid):
    # Duplicate fd0: socket ownership and fd lifetime are explicit.
    with socket.socket(fileno=os.dup(0)) as incoming:
        uid = peer_uid(incoming)
        log(uid, 'start')
        success = False
        try:
            incoming.setblocking(False)
            name = read_header(incoming)
            with connect(BRIDGE_SOCKET, desktop_uid) as outgoing:
                forward(incoming.fileno(), outgoing, header(name))
            success = True
        except (OSError, ValueError, TransportError):
            pass
        finally:
            final_status(incoming, success)
            log(uid, 'end')
        return 0 if success else 1


def reap(process):
    """Terminate the private process group and always wait for the direct child."""
    if process.stdin is not None and not process.stdin.closed:
        process.stdin.close()
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=.5)
    except subprocess.TimeoutExpired:
        pass
    # Also kill descendants that ignored TERM after the direct child exited.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def feed_receiver(incoming, process, stop):
    output = bytearray()
    eof = closed = False
    last = time.monotonic()
    finish = float('inf')
    fd = process.stdin.fileno()
    os.set_blocking(fd, False)
    while True:
        check(min(last + STALL_TIMEOUT, finish), stop)
        result = process.poll()
        if result is not None:
            if closed and result == 0:
                return
            raise TransportError()
        events = {}
        if not eof and len(output) < BUFFER_SIZE:
            events[incoming.fileno()] = select.POLLIN
        if output:
            events[fd] = select.POLLOUT
        ready = poll(events, min(last + STALL_TIMEOUT, finish), stop)
        if incoming.fileno() in ready:
            try:
                block = incoming.recv(BUFFER_SIZE - len(output))
            except BlockingIOError:
                block = None
            if block == b'':
                eof = True
                finish = time.monotonic() + FINISH_TIMEOUT
            elif block:
                output.extend(block)
                last = time.monotonic()
        if fd in ready and output:
            try:
                sent = os.write(fd, output)
                if sent == 0:
                    raise TransportError()
                del output[:sent]
                last = time.monotonic()
            except BlockingIOError:
                pass
        if eof and not output and not closed:
            process.stdin.close()
            closed = True


def bridge_session(incoming, authorized_uid, stop):
    process = None
    success = False
    uid = None
    try:
        incoming.setblocking(False)
        uid = peer_uid(incoming)
        log(uid, 'start')
        if uid != authorized_uid:
            raise TransportError()
        name = read_header(incoming, stop)
        argv = [RECEIVER] + (['--name', name] if name else [])
        process = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'},
                                   shell=False, close_fds=True, start_new_session=True,
                                   bufsize=0)
        feed_receiver(incoming, process, stop)
        success = True
    except (OSError, ValueError, TransportError):
        pass
    finally:
        if process is not None:
            reap(process)
        final_status(incoming, success)
        incoming.close()
        if uid is not None:
            log(uid, 'end')


def socket_identity(st):
    return st.st_dev, st.st_ino


def prepare_socket(directory_fd, group):
    info = os.fstat(directory_fd)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_gid != group or stat.S_IMODE(info.st_mode) != 0o2710):
        raise TransportError()
    fcntl.flock(directory_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        old = os.stat('in.sock', dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (not stat.S_ISSOCK(old.st_mode) or old.st_uid != os.geteuid()
            or old.st_gid != group or stat.S_IMODE(old.st_mode) != 0o660):
        raise TransportError()
    try:
        with connect(BRIDGE_SOCKET):
            raise TransportError()  # Live listener; never unlink it.
    except OSError as exc:
        if exc.errno != errno.ECONNREFUSED:
            raise
    current = os.stat('in.sock', dir_fd=directory_fd, follow_symlinks=False)
    if socket_identity(old) != socket_identity(current):
        raise TransportError()
    os.unlink('in.sock', dir_fd=directory_fd)


def bridge():
    authorized_uid = pwd.getpwnam('remotemic').pw_uid
    group = grp.getgrnam('remotemic').gr_gid
    directory_fd = os.open(BRIDGE_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    listener = None
    identity = None
    stop = threading.Event()
    workers = set()
    handlers = {}
    try:
        prepare_socket(directory_fd, group)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o177)
        try:
            listener.bind(BRIDGE_SOCKET)
        finally:
            os.umask(old_umask)
        info = os.stat('in.sock', dir_fd=directory_fd, follow_symlinks=False)
        identity = socket_identity(info)
        if info.st_uid != os.geteuid() or info.st_gid != group or not stat.S_ISSOCK(info.st_mode):
            raise TransportError()
        os.chmod('in.sock', 0o660, dir_fd=directory_fd, follow_symlinks=False)
        listener.listen(MAX_CLIENTS)
        listener.settimeout(.1)
        for signum in (signal.SIGTERM, signal.SIGINT):
            handlers[signum] = signal.signal(signum, lambda _s, _f: stop.set())
        while not stop.is_set():
            for thread in tuple(workers):
                if not thread.is_alive():
                    thread.join()
                    workers.remove(thread)
            try:
                incoming, _ = listener.accept()
            except socket.timeout:
                continue
            if len(workers) >= MAX_CLIENTS:
                try:
                    uid = peer_uid(incoming)
                    log(uid, 'start')
                    final_status(incoming, False)
                    log(uid, 'end')
                finally:
                    incoming.close()
                continue
            thread = threading.Thread(target=bridge_session,
                                      args=(incoming, authorized_uid, stop))
            workers.add(thread)
            thread.start()
        return 0
    finally:
        stop.set()
        if listener is not None:
            listener.close()
        for thread in workers:
            thread.join()
        if identity is not None:
            try:
                current = os.stat('in.sock', dir_fd=directory_fd, follow_symlinks=False)
                if stat.S_ISSOCK(current.st_mode) and socket_identity(current) == identity:
                    os.unlink('in.sock', dir_fd=directory_fd)
            except FileNotFoundError:
                pass
        os.close(directory_fd)
        for signum, handler in handlers.items():
            signal.signal(signum, handler)


def main():
    try:
        mode, value = parse_cli()
    except ValueError:
        return 2
    try:
        if mode == 'client':
            return client(value)
        if mode == 'broker':
            return broker(value)
        return bridge()
    except (OSError, ValueError, KeyError, TransportError):
        return 1
    except KeyboardInterrupt:
        return 1


if __name__ == '__main__':
    sys.exit(main())
