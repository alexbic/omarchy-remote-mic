# Installation and access

**English** · [Русский](system.ru.md)

Use Personal for the desktop owner or System for other authorized SSH accounts. Both accept simultaneous senders.

## Omarchy plugin · bundled Personal receiver

On the receiving desktop, review the repository and run:

```sh
omarchy plugin add https://github.com/alexbic/omarchy-remote-mic.git --enable
omarchy-shell alexbic.remote-mic status
```

Check the bundled receiver from the sender (replace `linux-box` with the verified desktop account alias):

```sh
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'test -x "$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive" && /usr/bin/pw-dump >/dev/null && printf "READY\n"'
```

Use the bundled path in [sender commands](clients.md). No `install.sh` step is needed. Already using System or standalone Personal? Keep the current path. Enabling the plugin adds diagnostics, not a second audio stream.

## Requirements

- Receiver: little-endian Linux, Python 3.10+, PipeWire with `libpipewire-module-combine-stream`, `pw-cat`, `pw-dump`, WirePlumber and a running desktop session. The plugin needs Git and Omarchy Quattro with Quickshell IPC and PipeWire. System also requires systemd, sysusers, tmpfiles and Polkit.
- Sender: microphone permission, FFmpeg with AVFoundation on macOS or `pw-record` on Linux. Verify the SSH host key and configure key authentication first.
- For standalone installs, work from a reviewed, trusted checkout. If an archive lost executable bits, restore them with `chmod +x install.sh remote-mic-receive system/remotemic.py`. Check permissions before running any elevated command. `--dry-run` only previews changes.

## Personal · standalone installation for one owner

As the desktop user, without administrator privileges:

```sh
./install.sh --mode personal --dry-run
./install.sh --mode personal
```

The installer writes `~/.local/bin/remote-mic-receive` and an installation record. It refuses to overwrite an existing manual installation. Keep it to try System at a separate path, or stop senders and back up the old executable before migrating.

From the sender check the executable and PipeWire access without opening the microphone:

```sh
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'test -x "$HOME/.local/bin/remote-mic-receive" && /usr/bin/pw-dump >/dev/null && printf "READY\n"'
```

`READY` is not a signal test.

## System · multiple accounts

**1. Install the broker.** Check `id -un` in the receiving desktop. Select one existing regular desktop user (UID ≥ 1000). Preview the plan:

```sh
./install.sh --mode system --desktop "$(id -un)" --dry-run
```

The following command requests administrator privileges. It installs files in `/usr/local`, sysusers and tmpfiles rules, and systemd units, then enables `remotemic.socket`. It neither changes SSH settings nor grants senders access. `pwd -P` resolves the physical directory.

```sh
pkexec "$(pwd -P)/install.sh" --mode system --desktop "$(id -un)"
```

**2. Enable the bridge** as the desktop owner without elevation:

```sh
systemctl --user daemon-reload
systemctl --user enable --now remotemic-bridge.service
systemctl is-active remotemic.socket
systemctl --user is-active remotemic-bridge.service
```

Both checks should print `active`. The source appears only when a sender connects. Do not use the service account `remotemic` for SSH or add senders to its service group.

**3. Grant access.** Replace `LOGIN` with an existing SSH account. This grants permission to inject sound into apps listening to the mix.

```sh
pkexec /usr/bin/gpasswd -a LOGIN remotemic-users
```

**4. Verify** from the sender with a fresh connection. Replace `sender@linux-box` with the authorized account and host:

```sh
ssh -T -S none -o BatchMode=yes -o StrictHostKeyChecking=yes sender@linux-box \
  'id -nG; test -x /usr/local/bin/remote-mic-receive && test -S /run/remotemic.sock && test -w /run/remotemic.sock && printf "READY\n"'
```

Look for `remotemic-users`. `READY` confirms socket access, not a working bridge. Try a [System sender](clients.md) without reusing an old SSH master after a group change.

## Revoke access and uninstall

To revoke future access replace `LOGIN` and run:

```sh
pkexec /usr/bin/gpasswd -d LOGIN remotemic-users
```

Existing sessions retain their groups. **Stop senders first.** From the trusted project root, for standalone Personal only:

```sh
./install.sh --mode personal --uninstall
```

For System, coordinate with all senders, revoke grants as needed and run in the desktop owner's session:

```sh
systemctl --user disable --now remotemic-bridge.service
pkexec "$(pwd -P)/install.sh" --mode system --desktop "$(id -un)" --uninstall
systemctl --user daemon-reload
```

The installer checks file ownership, modes and hashes. It leaves system accounts, groups and memberships in place. Review retained names before reinstalling. Do not delete unrelated accounts. No automatic fallback occurs between modes.

Skip `--uninstall` for a bundled-only receiver. After stopping senders remove the plugin:

```sh
omarchy plugin disable alexbic.remote-mic
omarchy plugin remove alexbic.remote-mic
```

[Connect a device](clients.md) · [Check audio](checks.md)
