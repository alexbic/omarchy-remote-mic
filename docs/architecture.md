# How RemoteMic works

**English** · [Русский](architecture.ru.md)

The sender opens its physical microphone. On the receiving computer the app sees a regular PipeWire source. `remote-mic-receive` does not open a physical mic, save speech or transcribe it.

`Service.qml` answers `omarchy-shell alexbic.remote-mic status` on demand. It counts sources by system name without reading labels or opening a recording stream.

## Two routes to one mixer

**Personal.** SSH runs the receiver as the desktop owner. No background receiver is needed before the first sender connects.

**System.** SSH invokes a local socket client. The desktop owner enables a user bridge in advance. The absolute path selects the route even if both are installed.

![Sender permissions, system broker and desktop bridge](access.svg)

- `/run/remotemic.sock` is `0660 root:remotemic-users`. systemd activates one `remotemic@.service` per connection. SSH accounts need no access to another user's PipeWire directory.
- The broker runs as `remotemic`, obtains the sender UID via `SO_PEERCRED` and checks the bridge owner's UID. `in.sock` lives under `/run/remotemic-bridge` (directory mode `2710`). The bridge only accepts the service UID. Labels are not credentials.
- The client builds a header locally. Send **only PCM** over SSH. The bridge validates the label and invokes the receiver with separate arguments, without a shell. It sends no desktop or other channel audio back.
- System allows 32 connections. Deadlines: five seconds for the header, 30 seconds without progress and ten seconds to finish after EOF. Silence still sends samples. Close the stream rather than pausing writes indefinitely.

## From capture to application

![Two independent senders feeding the same mix](flow.svg)

1. The client sends mono `s16le` at 48 kHz over SSH without a terminal. The receiver reads `stdin`. SSH handles transport and authentication. The receiver opens no network listener. See [sender format](clients.md).
2. Each connection launches a receiver directly or via the bridge. It validates the label, finds or starts the shared mixer, reserves the first free number and replaces itself with `pw-cat`. This creates a virtual `Audio/Source` such as `RemoteMic-01`.
3. PipeWire's `libpipewire-module-combine-stream` in `source` mode mixes audio sources matching `^RemoteMic-[0-9]+$` into `RemoteMic`. Reserve those names: unrelated matching sources may enter the mix too.
4. A browser, call app or Voxtype reads the mix or an individual channel. Reverse playback is independent.

## Why more than one microphone appears

| Description | `node.name` | Audio |
|---|---|---|
| `RemoteMic` | `RemoteMic` | Both streams |
| `RemoteMic · MacBook` | `RemoteMic-01` | First sender with `--name "MacBook"` |
| `RemoteMic-02` | `RemoteMic-02` | Second sender without a label |

Some apps show system names rather than `node.description`. Duplicate labels are allowed. Labels affect neither routing nor identity.

The mix has `priority.session = 2450` and channels have `1`. A saved input or app setting can override this preference. The receiver does not write a persistent default. Check the actual input before and after disconnecting: an app may switch to a physical mic.

## Disconnects

![Channel 01 is reused while 02 and the shared mix continue](lifetime.svg)

Linux assigns numbers. When the first sender leaves, the second keeps its number. A new sender may reuse `01`. The mix disappears after the last connection ends. SSH can take time to detect a network failure. Silence is not a disconnect.

### Maintainer notes

- `remote-mic-receive` lives under `$XDG_RUNTIME_DIR` (fallback `/run/user/<uid>` for runtime data). Both directories must belong to the current user with mode `0700`. Locks use `0600`.
- `start.lock` serializes startup. `manager.lock` protects the supervisor. It starts `pipewire -c` with a temporary mixer configuration without restarting desktop audio.
- `pw-cat` inherits `channel-N.lock` and shared `lease.lock`. The kernel releases locks on exit. Once no shared lease remains the supervisor stops its own mixer and removes the configuration. Lock file existence alone does not mean a slot is in use.
- This mixes sound, not text. There is no speaker arbitration, voice separation or echo cancellation. For echo or clipping reduce capture gain or stop a redundant sender.

## Trust and access

Use trusted devices only. Ordinary SSH keys may grant full account access. Do not share private keys. Apps with recording access can hear the mix or individual channels. Get consent before connecting during a private call.

[Quick start](../README.md) · [Diagnostics](checks.md) · [PipeWire Combine Stream](https://docs.pipewire.org/page_module_combine_stream.html)
