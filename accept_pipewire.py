"""Run only with dbus-run-session; never open ALSA or the desktop PipeWire."""
from pathlib import Path
from capture_pcm import collect
import os, sys, time, json, tempfile, contextlib, subprocess as sp, threading, math, struct, signal
program = Path(sys.argv[1]).resolve(strict=True)
if not os.environ.get('DBUS_SESSION_BUS_ADDRESS', '').startswith('unix:') or '/run/user/' in os.environ['DBUS_SESSION_BUS_ADDRESS'] or (not __debug__):
    raise RuntimeError('Use dbus-run-session and enable assertions')
with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'), prefix='q-mic-') as tmp, contextlib.ExitStack() as cleanup:
    env = dict(HOME=tmp, PATH='/usr/bin', XDG_RUNTIME_DIR=tmp, PIPEWIRE_RUNTIME_DIR=tmp, XDG_CONFIG_HOME=tmp, XDG_STATE_HOME=tmp, XDG_CACHE_HOME=tmp, PIPEWIRE_REMOTE='pipewire-0', GIO_USE_VFS='local', DBUS_SESSION_BUS_ADDRESS=os.environ['DBUS_SESSION_BUS_ADDRESS'])

    def proc(cmd, stdin=sp.PIPE):
        p = sp.Popen(cmd, env=env, stdin=stdin, stdout=sp.PIPE if cmd[0] == program else sp.DEVNULL, stderr=sp.PIPE, bufsize=0)

        def close():
            assert p.stderr is not None
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(2)
            except sp.TimeoutExpired:
                p.kill()
                p.wait()
            if cmd[0] == program and p.returncode not in (-9, -15, 0):
                print('client exit', p.returncode, p.stderr.read(300))
            if p.stdin:
                p.stdin.close()
            if p.stdout:
                p.stdout.close()
            p.stderr.close()
        cleanup.callback(close)
        return p

    def run(*cmd):
        return sp.check_output(cmd, stdin=sp.DEVNULL, env=env, timeout=4)

    def wait(test, msg, limit=6):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if test():
                return
            time.sleep(0.07)
        raise AssertionError(msg)
    daemon = proc(['pipewire'])
    wait(lambda: (Path(tmp) / 'pipewire-0').is_socket(), 'daemon')
    policy = proc(['wireplumber', '--profile=policy'])
    time.sleep(0.65)
    assert policy.poll() is None

    def nodes():
        assert daemon.poll() is None and (Path(tmp) / 'pipewire-0').is_socket()
        data = [x['info']['props'] for x in json.loads(run('pw-dump')) if x['type'].endswith(':Node')]
        assert not any((x.get('node.name', '').startswith('alsa_') for x in data))
        return [x for x in data if x.get('node.name', '').startswith('RemoteMic')]

    def names():
        return sorted((x['node.name'] for x in nodes()))

    def serial():
        return next((x['object.serial'] for x in nodes() if x['node.name'] == 'RemoteMic'))

    def channel(hz, cmd=None):
        p = proc(cmd or [program])
        stop = threading.Event()
        pause = threading.Event()

        def write():
            data = b''.join((struct.pack('<h', int(2800 * math.sin(2 * math.pi * hz * i / 48000))) for i in range(9600)))
            try:
                while p.poll() is None and (not stop.is_set()):
                    if pause.wait(0):
                        time.sleep(0.02)
                        continue
                    p.stdin.write(data)
            except (BrokenPipeError, ValueError, OSError):
                pass
            finally:
                p.stdin.close()
        t = threading.Thread(target=write, daemon=True)
        t.start()
        p.stop = stop
        p.pause = pause
        return p

    def finish(p):
        p.stop.set()
        ret = p.wait(5)
        assert ret == 0, ret
        if p.stdout:
            for stream in (p.stdout, p.stderr):
                os.set_blocking(stream.fileno(), False)
                assert stream.read(512) == b'', 'unexpected reply or inherited client pipe'
            print('clean client disconnect, no number or list returned')

    def levels(wanted, desc, source='RemoteMic'):
        q = sp.Popen(['pw-cat', '-r', '--target', source, '--raw', '--rate', '48000', '--channels', '1', '--format', 's16', '-'], env=env, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.PIPE)
        data, first = collect(q, desc)
        print(f'{desc}: first={first}s; bytes={len(data)}')
        v = memoryview(data)[-48000:].cast('h')
        amps = {h: round(2 * abs(sum((t * complex(math.cos(h * i * math.pi / 24000), math.sin(h * i * math.pi / 24000)) for i, t in enumerate(v)))) / len(v)) for h in (440, 660, 880)}
        print(desc, amps)
        assert all((amps[k] > 700 if k in wanted else amps[k] < 150 for k in amps)), amps
    assert not nodes()
    if len(sys.argv) > 2 and sys.argv[2] == 'names':
        def descriptions():
            return {n['node.name']: n['node.description'] for n in nodes()}

        def add_named(hz, label, slot):
            p = channel(hz, [program, '--name', label])
            key = 'RemoteMic-%02d' % slot
            wait(lambda: key in names() or p.poll() is not None, 'no input')
            assert p.poll() is None, ('named receiver exited', p.returncode)
            expected = 'RemoteMic · ' + label if label.strip() else key
            assert descriptions()[key] == expected, descriptions()
            return p

        a = add_named(440, 'MacBook Air M1', 1)
        identity = serial()
        b = channel(660)
        wait(lambda: 'RemoteMic-02' in names(), 'anonymous input')
        assert descriptions()['RemoteMic-02'] == 'RemoteMic-02'
        c = add_named(880, 'MacBook Air M1', 3)
        print('duplicate labels, separate channels', descriptions())
        levels([440, 660, 880], 'named and numbered')
        finish(a)
        wait(lambda: 'RemoteMic-01' not in names(), 'release first')
        a = add_named(440, 'Телефон "Дом"', 1)
        print('recycled slot', descriptions())
        levels([440, 660, 880], 'quoted label')
        finish(c)
        wait(lambda: 'RemoteMic-03' not in names(), 'release third')
        c = add_named(880, '  ', 3)
        assert serial() == identity and descriptions()['RemoteMic'] == 'RemoteMic'
        levels([440, 660, 880], 'empty label fallback')
        for p in (a, b, c):
            finish(p)
        wait(lambda: not nodes(), 'cleanup named')
        print('PASS names, mixed audio, reuse and cleanup')
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[2] == 'stress':
        race = [channel(440) for _ in range(8)]
        time.sleep(2)
        print('race', names(), [p.poll() for p in race])
        assert names() == ['RemoteMic'] + ['RemoteMic-%02d' % i for i in range(1, 9)]
        assert all((p.poll() is None for p in race))
        for p in race:
            p.kill()
            p.wait(2)
        wait(lambda: not nodes(), 'cleanup all killed')
        print('concurrent 8/8 and all killed cleanup OK')
        sys.exit(0)
    legacy = channel(880, ['pw-cat', '-p', '--raw', '--rate', '48000', '--channels', '1', '--format', 's16', '--target', '0', '-P', '{ media.class = Audio/Source node.name = RemoteMic node.always-process = true node.virtual = true priority.session = 2400 }', '-'])
    wait(lambda: names() == ['RemoteMic'], 'legacy up')
    r = sp.run([program], env=env, capture_output=True, timeout=7, input=b'')
    assert r.returncode and names() == ['RemoteMic'] and (legacy.poll() is None)
    print('old receiver respected', r.returncode)
    finish(legacy)
    wait(lambda: not nodes(), 'legacy gone')
    a = channel(440)
    b = channel(660)
    time.sleep(1.4)
    print('two clients', names(), [a.poll(), b.poll()])
    assert names() == ['RemoteMic', 'RemoteMic-01', 'RemoteMic-02']
    identity = serial()
    levels([440, 660], 'mix')
    status = run('wpctl', 'inspect', '@DEFAULT_AUDIO_SOURCE@').decode()
    print('default mix', 'node.name = "RemoteMic"' in status)
    assert 'node.name = "RemoteMic"' in status
    c = channel(880)
    time.sleep(0.55)
    assert names() == ['RemoteMic', 'RemoteMic-01', 'RemoteMic-02', 'RemoteMic-03']
    levels([440, 660, 880], 'three clients')
    levels([880], 'individual', 'RemoteMic-03')
    b.kill()
    b.wait(3)
    time.sleep(0.5)
    levels([440, 880], 'lost one')
    assert serial() == identity
    b = channel(660)
    time.sleep(0.65)
    print('reused', names())
    assert names() == ['RemoteMic', 'RemoteMic-01', 'RemoteMic-02', 'RemoteMic-03']
    levels([440, 660, 880], 'rejoined')
    assert serial() == identity
    finish(b)
    finish(c)
    time.sleep(0.5)
    levels([440], 'single remaining')
    assert serial() == identity
    finish(a)
    wait(lambda: not nodes(), 'all gone')
    print('clean after EOF')
    d = channel(660)
    time.sleep(1)
    assert names() == ['RemoteMic', 'RemoteMic-01']
    levels([660], 'new session')
    finish(d)
    wait(lambda: not nodes(), 'cleanup reconnect')
    print('PASS real isolated PipeWire')
