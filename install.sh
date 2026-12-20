#!/usr/bin/python3 -I
"""Conservative remote-mic installer. No shell, downloads, or privilege escalation."""
import argparse
import fcntl
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys

HELP = """
Run from the project root; payloads must be adjacent to this script:
  ./install.sh --mode personal [--dry-run | --uninstall]
  ./install.sh --mode system --desktop LOGIN [--dry-run | --uninstall]
  ./install.sh --mode system --desktop NUMERIC_UID --destdir ABSOLUTE [--dry-run | --uninstall]

Personal mode uses $HOME/.local/bin, refuses root and never invokes services.
Live system mode requires root, systemd, sysusers, tmpfiles, and an existing
unprivileged desktop account (UID >= 1000, not nobody, with a login shell).
Staging requires an existing empty directory, accepts only numeric desktop UIDs,
and NEVER queries service accounts, changes host accounts or runs services.
Repeat installation requires identical payload/config and intact managed files.
Updates or another desktop owner require uninstall first. Unknown files,
symlinks (including ancestor directories), hard links and changed managed files
are rejected. A private manifest records exact file contents, modes and owners.
Dry-run validates and prints the plan without creating directories or locks.

System install enables/starts ONLY remotemic.socket. It never adds group members
and never enables/starts a user unit. The chosen desktop owner must separately run:
  systemctl --user daemon-reload
  systemctl --user enable --now remotemic-bridge.service
An administrator separately grants access to remotemic-users; new group membership
requires a new login. SSH, PAM, PipeWire configuration and existing audio services
are never changed.

Before system uninstall the desktop owner should separately run:
  systemctl --user disable --now remotemic-bridge.service
System uninstall stops/disables the socket and stops its instantiated services,
then removes ONLY verified manifest-owned files and reloads systemd. It does not
contact any user manager. Accounts/groups, group membership, directories and runtime
contents are intentionally retained; no userdel/groupdel or recursive deletion.
A fresh live install refuses even retained accounts without its manifest; an
administrator must review such leftovers explicitly. Staging uninstall leaves
empty directories (reuse a new empty staging directory for another fresh install).
Missing/modified owned files cause refusal, not cleanup by guessing. Keep the
manifest until uninstall succeeds. No automatic rollback of account/service
operations: a failure is reported, installed files/manifest remain for retry.
The source tree and parent directories must be trusted and not concurrently
modified. Staging owner/modes represent files; package tooling must assign root
ownership when packaging as an unprivileged user. No runtime directory/socket is
created in staging. UID selection is a policy decision, not session autodetection.
"""

SYSTEM_MODES = {
    '/usr/local/lib/remotemic/receiver': 0o755,
    '/usr/local/lib/remotemic/remotemic.py': 0o755,
    '/usr/local/bin/remote-mic-receive': 0o755,
    '/etc/sysusers.d/remotemic.conf': 0o644,
    '/etc/tmpfiles.d/remotemic.conf': 0o644,
    '/etc/systemd/system/remotemic.socket': 0o644,
    '/etc/systemd/system/remotemic@.service': 0o644,
    '/etc/systemd/user/remotemic-bridge.service': 0o644,
}
SYSTEM_MANIFEST = '/usr/local/lib/remotemic/install-manifest.json'


class Refusal(Exception):
    pass


def fail(message):
    raise Refusal(message)


class Tree:
    """All path traversal uses directory FDs and O_NOFOLLOW, including ancestors."""
    def __init__(self, root, owner=None):
        self.owner = os.geteuid() if owner is None else owner
        root = str(root)
        if not root.startswith('/') or '..' in Path(root).parts:
            fail('absolute path without .. required: ' + root)
        fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in Path(root).parts[1:]:
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = nxt
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd

    def close(self):
        os.close(self.fd)

    def parent(self, path, create=False):
        parts = path.lstrip('/').split('/')
        if not parts or any(x in ('', '.', '..') for x in parts):
            fail('invalid internal path')
        fd = os.dup(self.fd)
        try:
            for part in parts[:-1]:
                try:
                    nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    os.mkdir(part, 0o755, dir_fd=fd)
                    nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                # Never write managed files inside an untrusted directory.
                s = os.fstat(nxt)
                if s.st_uid not in (0, self.owner) or stat.S_IMODE(s.st_mode) & 0o022:
                    os.close(nxt)
                    fail('untrusted destination directory: ' + path)
                os.close(fd)
                fd = nxt
            return fd, parts[-1]
        except BaseException:
            os.close(fd)
            raise

    def inspect(self, path):
        try:
            fd, name = self.parent(path)
        except FileNotFoundError:
            return None
        try:
            try:
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                fail('not a single regular file: ' + path)
            f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            try:
                actual = os.fstat(f)
                if (actual.st_dev, actual.st_ino) != (s.st_dev, s.st_ino):
                    fail('file changed during inspection: ' + path)
                with os.fdopen(os.dup(f), 'rb') as stream:
                    data = stream.read()
            finally:
                os.close(f)
            return data, {'sha256': hashlib.sha256(data).hexdigest(),
                          'mode': stat.S_IMODE(s.st_mode), 'uid': s.st_uid, 'gid': s.st_gid}
        finally:
            os.close(fd)

    def create(self, path, data, mode):
        fd, name = self.parent(path, create=True)
        try:
            out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                          mode, dir_fd=fd)
            try:
                with os.fdopen(out, 'wb') as stream:
                    stream.write(data)
                    stream.flush()
                    os.fchmod(stream.fileno(), mode)
                    os.fsync(stream.fileno())
            except BaseException:
                os.unlink(name, dir_fd=fd)
                raise
        finally:
            os.close(fd)

    def remove(self, path):
        fd, name = self.parent(path)
        try:
            os.unlink(name, dir_fd=fd)
        finally:
            os.close(fd)


def source_payload(name):
    # Do not resolve symlinks before opening: they must be refused, not followed.
    owner = os.stat(__file__, follow_symlinks=False).st_uid
    source = Tree(os.path.abspath(os.path.dirname(__file__)), owner=owner)
    try:
        found = source.inspect('/' + name)
        if (found is None or not found[1]['mode'] & 0o111
                or found[1]['uid'] not in (0, owner) or found[1]['mode'] & 0o022):
            fail('missing/non-executable payload: ' + name)
        return found[0]
    finally:
        source.close()


def configs(uid):
    return {
        '/etc/sysusers.d/remotemic.conf':
            'g remotemic-users -\ng remotemic -\n'
            'u remotemic -:remotemic "Remote microphone broker" /nonexistent /usr/sbin/nologin\n',
        '/etc/tmpfiles.d/remotemic.conf':
            f'd /run/remotemic-bridge 2710 {uid} remotemic -\n',
        '/etc/systemd/system/remotemic.socket':
            '[Unit]\nDescription=Remote microphone connections\n\n'
            '[Socket]\nListenStream=/run/remotemic.sock\nSocketMode=0660\n'
            'SocketUser=root\nSocketGroup=remotemic-users\nAccept=yes\n'
            'MaxConnections=32\nRemoveOnStop=yes\n\n[Install]\nWantedBy=sockets.target\n',
        '/etc/systemd/system/remotemic@.service':
            '[Unit]\nDescription=Remote microphone broker connection\n'
            'After=systemd-tmpfiles-setup.service\n\n[Service]\nType=exec\n'
            'User=remotemic\nGroup=remotemic\nStandardInput=socket\n'
            'StandardOutput=null\nStandardError=journal\n'
            f'ExecStart=/usr/local/lib/remotemic/remotemic.py broker {uid}\n'
            'NoNewPrivileges=yes\nProtectSystem=strict\nProtectHome=yes\n'
            'PrivateTmp=yes\nPrivateDevices=yes\nPrivateNetwork=yes\n'
            'RestrictAddressFamilies=AF_UNIX\nReadWritePaths=/run/remotemic-bridge\n'
            'ProtectKernelTunables=yes\nProtectKernelModules=yes\n'
            'ProtectControlGroups=yes\nProtectKernelLogs=yes\nProtectClock=yes\n'
            'ProtectHostname=yes\nRestrictSUIDSGID=yes\nRestrictRealtime=yes\n'
            'LockPersonality=yes\nMemoryDenyWriteExecute=yes\n'
            'CapabilityBoundingSet=\nAmbientCapabilities=\n'
            'SystemCallArchitectures=native\nUMask=0077\n',
        '/etc/systemd/user/remotemic-bridge.service':
            '[Unit]\nDescription=Desktop remote microphone bridge\n'
            f'ConditionUser={uid}\nAfter=pipewire.service\n\n'
            '[Service]\nType=exec\n'
            'ExecStart=/usr/local/lib/remotemic/remotemic.py bridge\n'
            'NoNewPrivileges=yes\nUMask=0077\n\n[Install]\nWantedBy=default.target\n',
    }


def lookup(function, name):
    try:
        return function(name)
    except KeyError:
        return None


def desktop_uid(value, staging):
    if staging:
        if not re.fullmatch(r'[1-9][0-9]{0,9}', value):
            fail('staging requires a canonical numeric desktop UID')
        uid = int(value)
    else:
        if re.fullmatch(r'[0-9]+', value):
            entry = lookup(pwd.getpwuid, int(value))
        elif re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}', value):
            entry = lookup(pwd.getpwnam, value)
        else:
            fail('invalid desktop login/UID')
        if entry is None or entry.pw_shell.rsplit('/', 1)[-1] in ('nologin', 'false', ''):
            fail('desktop must be an existing login account')
        uid = entry.pw_uid
    if not 1000 <= uid < 4294967295 or uid == 65534:
        fail('desktop must have an unprivileged UID >= 1000, excluding nobody')
    return uid


def accounts(managed):
    user = lookup(pwd.getpwnam, 'remotemic')
    group = lookup(grp.getgrnam, 'remotemic')
    access = lookup(grp.getgrnam, 'remotemic-users')
    # A group name used as a login is also a collision.
    if lookup(pwd.getpwnam, 'remotemic-users') is not None:
        fail('service group name collides with a login')
    if not managed:
        if any(x is not None for x in (user, group, access)):
            fail('preexisting service account/group; ownership cannot be established')
        return None
    if user is None or group is None or access is None:
        fail('managed service account/group missing; manual review required')
    if (not 0 < user.pw_uid < 1000 or group.gr_gid == 0 or access.gr_gid == 0 or
            group.gr_gid == access.gr_gid or user.pw_gid != group.gr_gid or
            user.pw_shell != '/usr/sbin/nologin' or user.pw_dir != '/nonexistent' or
            group.gr_mem or any(p.pw_gid == group.gr_gid and p.pw_name != 'remotemic'
                                for p in pwd.getpwall())):
        fail('unsafe service account/group collision')
    return {'uid': user.pw_uid, 'gid': group.gr_gid, 'access_gid': access.gr_gid}


def command(*args):
    print('+ ' + ' '.join(args), flush=True)
    subprocess.run(args, check=True, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin',
                                        'LANG': 'C', 'SYSTEMD_PAGER': 'cat'})


def runtime_preflight(uid, account_state, managed):
    for name in ('/run/remotemic-bridge', '/run/remotemic.sock',
                 '/etc/systemd/system/sockets.target.wants/remotemic.socket'):
        try:
            s = os.lstat(name)
        except FileNotFoundError:
            continue
        if not managed:
            fail('preexisting runtime/enablement path: ' + name)
        if name.endswith('remotemic-bridge'):
            if (not stat.S_ISDIR(s.st_mode) or stat.S_IMODE(s.st_mode) != 0o2710 or
                    s.st_uid != uid or s.st_gid != account_state['gid']):
                fail('runtime directory collision')
        elif name.endswith('.sock'):
            if (not stat.S_ISSOCK(s.st_mode) or s.st_uid != 0 or
                    s.st_gid != account_state['access_gid'] or stat.S_IMODE(s.st_mode) != 0o660):
                fail('runtime socket collision')
        elif not stat.S_ISLNK(s.st_mode) or os.readlink(name) != '/etc/systemd/system/remotemic.socket':
            fail('socket enablement collision')


def execute(args):
    staging = args.destdir is not None
    system = args.mode == 'system'
    if not system and (args.desktop is not None or staging):
        fail('--desktop/--destdir are only valid in system mode')
    if system and args.desktop is None:
        fail('system mode requires --desktop')
    if not system and os.geteuid() == 0:
        fail('personal mode must run as the desktop user, not root')
    if system and not staging and os.geteuid() != 0 and not args.dry_run:
        fail('live system mode requires root; installer never elevates privileges')
    uid = desktop_uid(args.desktop, staging) if system else None
    if staging:
        if not os.path.isabs(args.destdir) or '..' in Path(args.destdir).parts or args.destdir == '/':
            fail('--destdir must be an existing absolute staging directory, not /')
        root = args.destdir
    elif system:
        root = '/'
    else:
        root = os.environ.get('HOME', '')
        if not os.path.isabs(root) or root == '/':
            fail('HOME must be an absolute user home directory')
    tree = Tree(root)
    try:
        if staging or not system:
            root_stat = os.fstat(tree.fd)
            if (root_stat.st_uid != os.geteuid() or stat.S_IMODE(root_stat.st_mode) & 0o022
                    or os.path.samestat(root_stat, os.stat('/'))):
                fail('unsafe home or staging root')
        if not args.dry_run:
            # Directory locking adds no lock files and serializes this install root.
            fcntl.flock(tree.fd, fcntl.LOCK_EX)
        manifest_path = SYSTEM_MANIFEST if system else '/.local/bin/.remote-mic-receive.install.json'
        modes = SYSTEM_MODES if system else {'/.local/bin/remote-mic-receive': 0o700}
        previous = tree.inspect(manifest_path)
        state = None
        if previous:
            if previous[1]['mode'] != 0o600 or previous[1]['uid'] != os.geteuid():
                fail('untrusted manifest ownership/mode')
            state = json.loads(previous[0])
            if (state.get('version') != 1 or state.get('mode') != args.mode or
                    state.get('desktop_uid') != uid or set(state.get('files', {})) != set(modes)):
                fail('manifest contract or desktop mismatch')
            for path, mode in modes.items():
                found = tree.inspect(path)
                record = state['files'][path]
                if (not found or found[1] != record or record['mode'] != mode or
                        record['uid'] != os.geteuid()):
                    fail('managed file changed/missing: ' + path)
        else:
            for path in modes:
                if tree.inspect(path) is not None:
                    fail('refusing foreign file: ' + path)
            if staging and not args.uninstall and os.listdir(tree.fd):
                fail('initial staging directory must be empty')
        if args.uninstall and state is None:
            print('Nothing managed to uninstall.')
            return
        account_state = None
        if system and not staging:
            account_state = accounts(state is not None)
            if state is not None and account_state != state.get('accounts'):
                fail('service account numeric identities changed')
            runtime_preflight(uid, account_state, state is not None)
            # Commands use an explicit safe PATH, never a project-supplied program.
            for tool in ('/usr/bin/systemctl', '/usr/bin/systemd-sysusers',
                         '/usr/bin/systemd-tmpfiles', '/usr/sbin/nologin'):
                if not os.path.isfile(tool) or not os.access(tool, os.X_OK):
                    fail('missing system prerequisite: ' + tool)
        if args.uninstall:
            print('Uninstall verified managed files; retain accounts, directories and runtime data.')
            if args.dry_run:
                for path in [*modes, manifest_path]:
                    print('would remove ' + path)
                return
            if system and not staging:
                command('/usr/bin/systemctl', 'disable', '--now', 'remotemic.socket')
                command('/usr/bin/systemctl', 'stop', 'remotemic@*.service')
            for path in modes:
                tree.remove(path)
            tree.remove(manifest_path)
            if system and not staging:
                command('/usr/bin/systemctl', 'daemon-reload')
            print('Uninstalled.')
            return
        receiver = source_payload('remote-mic-receive')
        if system:
            payload = {p: text.encode() for p, text in configs(uid).items()}
            transport = source_payload('system/remotemic.py')
            payload.update({'/usr/local/lib/remotemic/receiver': receiver,
                            '/usr/local/bin/remote-mic-receive': transport,
                            '/usr/local/lib/remotemic/remotemic.py': transport})
        else:
            payload = {'/.local/bin/remote-mic-receive': receiver}
        if state:
            for path, data in payload.items():
                if hashlib.sha256(data).hexdigest() != state['files'][path]['sha256']:
                    fail('payload/config changed; uninstall first: ' + path)
        for path in modes:
            print(('would install ' if args.dry_run else 'verified/install ') + path +
                  f' {modes[path]:04o}')
        if args.dry_run:
            if system and not staging:
                print('would run sysusers, tmpfiles, daemon-reload, enable --now remotemic.socket')
            return
        if state is None:
            created = []
            try:
                for path, data in payload.items():
                    tree.create(path, data, modes[path])
                    created.append(path)
                state = {'version': 1, 'mode': args.mode, 'desktop_uid': uid,
                         'accounts': None,
                         'files': {path: tree.inspect(path)[1] for path in modes}}
                tree.create(manifest_path, (json.dumps(state, sort_keys=True, indent=2) + '\n').encode(), 0o600)
            except BaseException:
                for path in reversed(created):
                    tree.remove(path)
                raise
        if system and not staging:
            command('/usr/bin/systemd-sysusers', '/etc/sysusers.d/remotemic.conf')
            actual_accounts = accounts(True)
            # Persist numeric identities before any socket is started.
            if state['accounts'] is None:
                state['accounts'] = actual_accounts
                # Existing manifest is our own, verified above, never a foreign file.
                fd, name = tree.parent(manifest_path)
                try:
                    f = os.open(name, os.O_WRONLY | os.O_NOFOLLOW, dir_fd=fd)
                    with os.fdopen(f, 'wb') as stream:
                        stream.write((json.dumps(state, sort_keys=True, indent=2) + '\n').encode())
                        stream.truncate()
                        stream.flush()
                        os.fsync(stream.fileno())
                finally:
                    os.close(fd)
            command('/usr/bin/systemd-tmpfiles', '--create', '/etc/tmpfiles.d/remotemic.conf')
            command('/usr/bin/systemctl', 'daemon-reload')
            command('/usr/bin/systemctl', 'enable', '--now', 'remotemic.socket')
            print('Desktop owner must enable remotemic-bridge.service with systemctl --user separately.')
        print('Installed' + (' into staging (no host actions).' if staging else '.'))
    finally:
        tree.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mode', required=True, choices=('personal', 'system'))
    parser.add_argument('--desktop')
    parser.add_argument('--destdir')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--uninstall', action='store_true')
    args = parser.parse_args()
    try:
        execute(args)
    except (Refusal, OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print('install: refused/failed: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
