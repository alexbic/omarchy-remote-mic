# Troubleshooting and checks

**English** · [Русский](checks.ru.md)

## Plugin status

```sh
omarchy-shell alexbic.remote-mic status
```

`channels` counts individual sources and `mixers` counts shared inputs. `selected` is the desktop default: `mix` for the mix, `channel` for one sender, `other` for a different source and `none` when there is no available default. This does not measure loudness or SSH health.

| `state` | Meaning |
|---|---|
| `unavailable` | PipeWire is not ready. Check the desktop session. |
| `idle` | No mixer or channels. Start a sender. |
| `ready` | One mixer and at least one channel. Check the app input. |
| `partial` | Missing mixer or channel. Retry after the connection settles. |
| `conflict` | Multiple mixers. Identify the owners of the nodes. |

If the IPC target is missing, check `omarchy plugin list --json` and enable the installed plugin with `omarchy plugin enable alexbic.remote-mic`.

## Check with two devices

1. Run the [readiness check](system.md) on the sender. It does not open the mic. If it fails, check the executable path, permissions, SSH user and desktop session.
2. Start **one** sender and run these commands on the receiver:

```sh
wpctl status
wpctl status -n
wpctl inspect @DEFAULT_AUDIO_SOURCE@
```

Compare descriptions, system names and the default input. Expect `RemoteMic` plus one channel. Visible nodes alone do not prove audio is flowing.

3. Select `RemoteMic` in the app. Outside a call, speak briefly and watch the input meter. For Voxtype with push-to-talk on `F9`, focus a test field, hold the key, speak and release. Check the inserted text. Use your own shortcut if different.
4. Give a second sender another label. Speak in turn without changing the app input. Stop the first sender and confirm the second is still audible. After stopping both, check which mic the app uses.

## System connection failures

On the receiving desktop check the socket and bridge:

```sh
systemctl status remotemic.socket --no-pager
systemctl --user status remotemic-bridge.service --no-pager
journalctl --user -u remotemic-bridge.service -n 20 --no-pager
```

Check `id -nG` in a fresh SSH session. You need `remotemic-users`, not `remotemic`. Exit 1 without output may mean denied access, a missing bridge or a receiver failure. Logs may include UIDs and system information. Redact before sharing.

## Common symptoms

| Symptom | What to check |
|---|---|
| `Host key verification failed` | Verify the address and fingerprint with the administrator. Never bypass verification. |
| `Permission denied` | Check the Linux login and authorized key. `BatchMode=yes` does not prompt. |
| `not found`, `usage` or exit 2 | Copy the [correct command](clients.md). Close the path quotes before `--name` or try without the option and value. |
| `pw-dump failed` or runtime directory error | Run `wpctl status` as the desktop owner. Do not use root or relax permissions. |
| `private mixer exited` or timeout | Check `libpipewire-module-combine-stream` and session access. |
| `old mixer`, `migration required` or `managed mixer is unavailable` | Coordinate shutdown, wait for the old mixer to disappear and reconnect. Identify foreign sources before acting. Never delete locks manually. |
| Sources appear but are silent | Check permissions, selected mic, mute and SSH stdin. Compare an individual channel with the mix. |
| Wrong speed or distortion | Verify mono `s16le` at 48 kHz without a header, PTY or logs. Keep stderr separate. |
| Voice but no text | Check Voxtype input, shortcut, mode and focus. RemoteMic does not type text. |
| Mix persists | Check for other senders and wait for SSH disconnect detection. Do not kill all `pw-cat` processes. |

## Automated tests from the project root

In addition to [receiver dependencies](../README.md), install `dbus-run-session`, `wpctl` and WirePlumber with the `policy` profile. Keep the executable bit and run sequentially without `python -O`:

```sh
export TMPDIR="${TMPDIR:-$XDG_RUNTIME_DIR}"
python3 -B -m unittest -q
dbus-run-session -- python3 -B accept_pipewire.py ./remote-mic-receive
dbus-run-session -- python3 -B accept_pipewire.py ./remote-mic-receive names
dbus-run-session -- python3 -B accept_pipewire.py ./remote-mic-receive stress
```

Unit tests check arguments, locks and mixer lifetime. The base case measures 440, 660 and 880 Hz tones in the mix and an individual channel through disconnect, reuse, EOF and reconnect. `names` covers identical, Cyrillic, quoted and empty labels. `stress` starts eight synthetic clients concurrently and checks cleanup after forced disconnects. This is not a capacity claim.

Tests isolate D-Bus, PipeWire and WirePlumber, not real SSH, hardware or transcription. Collect a full 96,000-byte window with separate five-second startup and collection deadlines. Analyze the final half second. For short reads note the stage, byte count and delay.
