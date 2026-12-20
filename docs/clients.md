# Send audio from another device

**English** · [Русский](clients.ru.md)

[Set up the receiver](system.md) first. Use one sender per microphone. Running an app and a terminal command for the same mic can duplicate your voice.

## Personal from the plugin directory

Paste this into the remote command field for the bundled receiver:

```sh
exec "$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive" --name "MacBook Air M1"
```

For the remaining Personal examples, replace `$HOME/.local/bin/remote-mic-receive` with `$HOME/.config/omarchy/plugins/alexbic.remote-mic/remote-mic-receive` if using the bundled receiver.

## Apps with a remote command field

The app must capture audio and write it to the remote process, not just open an SSH terminal.

| Setting | Value |
|---|---|
| Server | Omarchy host, e.g. `linux-box` if aliases are supported |
| User | Desktop owner for Personal; authorized member of `remotemic-users` for System |
| Access | Verified host key and configured SSH authentication |
| Input | Sender’s microphone, with permission granted |
| Audio | Raw `s16le` PCM, 48 kHz, mono, no header or compression |
| Channel | SSH exec, PTY off, audio written to `stdin` |

**Standalone Personal, named:**

```sh
exec "$HOME/.local/bin/remote-mic-receive" --name "MacBook Air M1"
```

**Standalone Personal, automatic number:**

```sh
exec "$HOME/.local/bin/remote-mic-receive"
```

**System:** omit the option and its value for automatic numbering.

```sh
exec /usr/local/bin/remote-mic-receive --name "Laptop"
```

Do not quote the entire command in an app field. Close the path quotes after `receive`, add a space, then two ASCII hyphens before `name`. Quote labels containing spaces separately. For dynamic names see the last section.

Start streaming and look for `RemoteMic`. Stop the sender. Its channel should disappear; the mix remains while another sender is connected.

## macOS terminal · Personal

Run the [readiness check](system.md) and replace `linux-box` first. Use the default mic without video:

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive" --name "MacBook Air M1"'
```

Here the outer single quotes pass one command to SSH. Linux expands `$HOME`, not the Mac. Without a label:

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive"'
```

To select another microphone, list devices:

```sh
ffmpeg -hide_banner -f avfoundation -list_devices true -i ""
```

For audio index `1`, replace `none:default` with `none:1`. Keep the list private: it can include serial numbers. Stop with Ctrl+C.

## macOS terminal · System

Replace `sender@linux-box` with an authorized account and host.

```sh
ffmpeg -nostdin -v error -f avfoundation -i 'none:default' \
  -ac 1 -ar 48000 -f s16le - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes sender@linux-box \
  'exec /usr/local/bin/remote-mic-receive --name "MacBook Air M1"'
```

## Linux terminal · Personal

On a different little-endian Linux machine with PipeWire, select a physical mic, check `READY` and run:

```sh
pw-record --raw --rate 48000 --channels 1 --format s16 - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes linux-box \
  'exec "$HOME/.local/bin/remote-mic-receive" --name "Linux Laptop"'
```

## Linux terminal · System

```sh
pw-record --raw --rate 48000 --channels 1 --format s16 - | \
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes sender@linux-box \
  'exec /usr/local/bin/remote-mic-receive --name "Linux Laptop"'
```

Use `wpctl status -n` on the sender and add `--target` followed by the exact source name to `pw-record` if needed. Never feed `RemoteMic` back into itself. Stop with Ctrl+C.

## Custom clients, Windows and mobile devices

A physical Mac sender has been tested. Linux, Windows and mobile hardware have not had the same end-to-end check.

1. Get consent to capture audio. Send signed little-endian 16-bit mono PCM at 48,000 samples/s (96,000 bytes/s before SSH overhead). Do not mix in headers, Opus, Base64, JSON or logs.
2. Verify the server key, open a new SSH channel without a PTY and run one of the commands above. Use `-T`, not `-n` (which disables stdin). `BatchMode=yes` prevents interactive prompts. `StrictHostKeyChecking=yes` requires a known host key.
3. Pace writes to capture time, handle short writes and read `stderr` separately. Expect no greeting, channel number or list on `stdout`. Stop capture on failure and report the error.
4. Close `stdin` to signal EOF, then wait for exit. A new connection gets a new channel. Never stop other senders.

### Labels from a form

`--name "Laptop"` and `--name="Laptop"` are equivalent. Up to 64 printable characters after trimming outer spaces; no tabs or newlines. Missing or blank labels use automatic numbering. Names can repeat and may appear in process lists. Never put secrets in labels.

OpenSSH sends a command **string** to the remote shell. Receiver validation comes too late to protect the shell. Never concatenate unquoted input or use `eval`. For a POSIX remote shell and standalone paths:

```python
import shlex

def remote_command(label: str = "", *, system: bool = False) -> str:
    if label and not label.isprintable():
        raise ValueError("Invalid characters")
    label = label.strip()
    if len(label) > 64:
        raise ValueError("Label too long")
    cmd = 'exec "$HOME/.local/bin/remote-mic-receive"'
    if system:
        cmd = 'exec /usr/local/bin/remote-mic-receive'
    return cmd + (" --name " + shlex.quote(label) if label else "")
```

Pass the result to SSH as one argument without a local shell. Choose hosts from trusted profiles independently of the label. For other remote shells use their quoting rules or disable arbitrary names.

[Diagnostics](checks.md) · [Architecture](architecture.md)

References: [FFmpeg](https://ffmpeg.org/ffmpeg-devices.html) · [pw-record](https://docs.pipewire.org/page_man_pw-cat_1.html) · [OpenSSH](https://man.openbsd.org/ssh.1) · [SSH options](https://man.openbsd.org/ssh_config.5).
