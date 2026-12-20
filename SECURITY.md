# Who can send audio

**English** · [Русский](SECURITY.ru.md)

**Treat every authorized sender as a participant in the call.** They can inject arbitrary audio into dictation or a meeting. A device label is not proof of identity. SSH keys authenticate the connection, not the voice.

The service runs inside Omarchy without a sandbox. It returns only state, counts and the default input category. Review code before enabling it. Disabling diagnostics does not restrict receiver execution.

## Two access boundaries

- **Personal:** the SSH account owns the PipeWire session. Never share its password or private key. The receiver does not restrict normal shell access.
- **System:** any local process with write access to the socket can connect, including members of `remotemic-users`, even without SSH. The kernel enforces permissions. The broker reads the sender UID and checks the bridge UID. The bridge verifies the broker UID. Senders do not need the desktop PipeWire socket. This does not protect against an administrator or a compromised desktop owner.
- Never add senders to the `remotemic` service group, relax `/run/user` permissions or disable host key verification.
- For appliances, consider an OpenSSH `restrict` key with a fixed command. Client arguments will not pass through automatically. Never `eval` a remote command. The installer does not change SSH, PAM or keys.

## While streaming

Audio continues even when dictation stops. The receiver does not save PCM. Local apps with capture permission can hear the mix. Labels can appear in process lists; service logs include UIDs and session events. Keep personal information out of labels.

Authorized senders share the System connection limit and can occupy all slots. Continuous streams have no duration limit. For an emergency stop of all System streams, the desktop owner can run `systemctl --user stop remotemic-bridge.service`. This does not stop Personal. For permanent revocation follow the [access instructions](docs/system.md). Existing processes retain groups, and SSH access is separate.

## Before updates

Review scripts in a protected checkout. Do not edit them during installation. Removal checksums verify integrity, not authorship. The installer refuses changed files. Failed system operations do not automatically roll back accounts or systemd state. Check both before retrying. Never post keys, recordings or raw logs in public issues.
