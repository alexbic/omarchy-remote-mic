# Omarchy Remote Mic

**English** · [Русский](README.ru.md)

**Use your laptop’s microphone for calls and dictation on Omarchy.** Send audio over an existing SSH connection. Click the speaker in the bar, open **Input** and choose `RemoteMic` for all senders, or pick one device by name. No extra widget or device registration.

[Setup](docs/system.md) · [Senders](docs/clients.md) · [How it works](docs/architecture.md) · [Troubleshooting](docs/checks.md) · [Security](SECURITY.md)

[![Omarchy input menu with RemoteMic selected above the MacBook Air M1 channel](preview.png)](docs/audio-inputs.png)

*One laptop, two entries:* `RemoteMic` is the shared mix. `RemoteMic · MacBook Air M1` is just that laptop. [See the full Input section](docs/audio-inputs.png).

## Installation

**Requirements:** Omarchy Quattro with Quickshell’s PipeWire and IPC modules, Git, a running PipeWire / WirePlumber session, `libpipewire-module-combine-stream`, Python 3.10+, `pw-cat`, `pw-dump` and existing SSH access. For the Mac example, install FFmpeg with AVFoundation and grant Terminal microphone access. [Other senders](docs/clients.md).

Review the source before enabling a plugin: it runs inside your desktop shell. On the **receiving computer**, run:

```sh
omarchy plugin add https://github.com/alexbic/omarchy-remote-mic.git --enable
omarchy-shell alexbic.remote-mic status
```

The `service` plugin checks the local PipeWire graph on demand. `idle` is expected before the first sender connects. It does not record audio, connect to a network, change your default input or install privileged components. The bundled receiver runs when invoked over SSH, independently of the status service.

## Start sending from a Mac

For Personal mode, use the account that owns the Omarchy desktop. Verify the server key and set up SSH key access first. Replace `linux-box` with your SSH alias. This command uses the receiver in the installed plugin directly; no second installation is needed.

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive" --name "MacBook Air M1"'
```

Select `RemoteMic` in the call or dictation app. **Press Ctrl+C on the sender to stop streaming.** Stopping dictation does not stop the microphone. Check which input your app uses after disconnecting.

## Check the connection

Run `omarchy-shell alexbic.remote-mic status` on Omarchy. Example with one sender:

```json
{"state":"ready","channels":1,"mixers":1,"selected":"mix"}
```

`ready` means the expected nodes exist, not that speech is audible. `selected` reports the desktop default, not per-app routing. No device labels are returned. [Status values and checks](docs/checks.md).

## Receiver modes

| Mode | Who can send | Receiver path |
|---|---|---|
| Personal · bundled | Desktop owner, no root | `~/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive` |
| Personal · standalone | Same, installed with `./install.sh --mode personal` | `~/.local/bin/remote-mic-receive` |
| System | Authorized SSH accounts in `remotemic-users` | `/usr/local/bin/remote-mic-receive` |

Both modes mix simultaneous senders. `--name` is an optional display label, **not authentication**. The path selects the mode. [System setup](docs/system.md) is explicit and requires systemd, sysusers, tmpfiles and Polkit. The installer creates a dedicated broker account and a socket. The desktop owner enables a user bridge. No SSH settings are changed. Existing installations can use the plugin without reinstalling the receiver.

## Update and removal

Review changes before `omarchy plugin update alexbic.remote-mic`. Stop senders before updating or removing files. If you installed a separate receiver and want to remove it too, [uninstall it first](docs/system.md) from a trusted copy. Then remove the shell plugin:

```sh
omarchy plugin disable alexbic.remote-mic
omarchy plugin remove alexbic.remote-mic
```

Disabling only unloads the status service. It does **not** stop streams or revoke SSH access. Removing the plugin deletes its bundled receiver, not standalone Personal or System installations.

[Read online](https://alexbic.github.io/omarchy-remote-mic/) · [Offline guide](docs/index.html) · [Development and tests](DEVELOPMENT.md) · [MIT license](LICENSE)
