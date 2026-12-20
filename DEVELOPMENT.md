# Pre-release checks

**English** · [Русский](DEVELOPMENT.ru.md)

## Omarchy plugin

`manifest.json` declares one `Service.qml` service. `Status.js` evaluates a snapshot on request. Test with Omarchy, Qt 6 and Node.js:

```sh
omarchy plugin validate .
/usr/lib/qt6/bin/qmllint -I /usr/share/omarchy/shell Service.qml
node --test test_status.mjs
```

In an isolated session install a reviewed checkout. Check `omarchy-shell alexbic.remote-mic status` with zero, one and two senders. Disable and re-enable while streaming. Verify removal after stopping senders.

## Source layout

- `remote-mic-receive` manages channels and the mixer. Personal can use the bundled or standalone executable. The System bridge runs `/usr/local/lib/remotemic/receiver`.
- `system/remotemic.py` implements the client, broker and bridge. The System executable at `/usr/local/bin/remote-mic-receive` is a copy of this transport, not the receiver.
- Run `install.sh` as an executable, not through `sh`. It uses isolated system Python. `configs` generates systemd units.

## Regression tests

Run [tests and diagnostics](docs/checks.md) as a regular user from the project root. Use Linux with systemd, sysusers, tmpfiles, Python, D-Bus and PipeWire tools. Stage System files without modifying the host using an empty private directory and a test UID:

```sh
stage=$(mktemp -d) || exit 1
./install.sh --mode system --desktop 2201 --destdir "$stage"
./install.sh --mode system --desktop 2201 --destdir "$stage" --uninstall
```

This creates no users, changes no ownership and starts no services. Do not copy the tree onto the system. In a disposable environment with systemd, test [installation](docs/system.md), denial for an unauthorized account, two authorized senders, interrupted streams, revocation after login, bridge restart and removal. Never change production SSH or desktop audio for tests.

## Offline guides

Keep `*.md` and `*.ru.md` paired with reciprocal links. Edit the Markdown, SVG diagrams and `tools/guide.html`. Build with Python-Markdown (tested with 3.11.2); readers only need a browser. Commit both generated files together.

```sh
python3 tools/build_guide.py
python3 tools/build_guide.py --check
python3 -B -m unittest -q test_guide
```

Open `docs/index.html` and `docs/index.ru.html` offline. Test language links, both cards, diagrams and commands on narrow and wide screens. The generator does not publish anything.

## GitHub Pages

Review redistribution rights and all files under `docs` before publication. Under **Settings → Pages → Deploy from a branch**, use the reviewed branch and `/docs` with `index.html` and `.nojekyll`. Verify deployment via **Visit site** and check the website link in About.

[Publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [Static files](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site)
