# KOS App Center

English | [简体中文](README.md)

> Find an installed application by its **localized (Chinese) menu name**, discover its real package name / installation source, and uninstall it with the correct package manager.

![KOS App Center](docs/screenshot.png)

![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Qt](https://img.shields.io/badge/Qt-PyQt6-41cd52.svg)

## Why

On Ubuntu / KDE, applications can come from APT, Snap, Flatpak, AppImage or a manual tarball. There is no built-in unified UI that can:

- search by the **localized name shown in the application menu** (e.g. `微信` / WeChat);
- reverse-lookup the real installation source and package name;
- uninstall it the correct way, including leftover menu entries.

Synaptic can inspect deb packages but cannot search by localized menu names. GNOME Software / Discover rely on AppStream metadata, so locally installed third-party debs (WeChat, QQ, …) never show up.

This tool uses `.desktop` files as the entry point and reverse-engineers the installation source. No AppStream patching required.

## Features

- **Install local `.deb` packages**: pick, drop, or double-click a `.deb` file. The dialog shows package metadata, runs a read-only dependency simulation (`apt-get -s`), and only then installs via `pkexec` — missing dependencies are resolved from configured APT sources. After a successful install, the app reconciles the package's `.desktop` `Icon=` with the active icon theme and creates a user-level override when needed, so the system Dock and launcher display the themed icon directly.
- Search by Chinese name, English name, package name or application ID.
- Show real package name / Flatpak ID, version and installed size.
- Uninstall across package managers:
  - APT / deb: `apt purge` (no automatic `autoremove`)
  - Snap: `snap remove` (optional `--purge`)
  - Flatpak: `flatpak uninstall` (system/user aware, optional `--delete-data`)
  - AppImage: move the binary, symlink and menu entry to the trash
  - Local/manual installs: remove the menu entry only, with an explicit warning
- Cleans up user-level `.desktop` overrides after removing a package, preventing broken menu icons.
- Shows the exact command before doing anything, and streams the command output.
- Uses `pkexec` / polkit for operations that require root.

## How identification works

| Source | Detection |
|---|---|
| APT / deb | `.desktop` file or Exec target is owned by a dpkg package (`dpkg-query -S`) |
| Snap | Snap desktop exports, `/snap/bin/…`, `snap run` |
| Flatpak | Flatpak desktop exports, `flatpak run <app-id>` |
| AppImage | Exec target (including symlink target) ends with `.AppImage` |
| Local | None of the above |

Locally installed debs such as WeChat and QQ have no AppStream metadata, but their `.desktop` files are still owned by `wechat` / `linuxqq`, so they can be identified and removed correctly.

## Requirements

- Linux (tested on Ubuntu 26.04 + KDE Plasma 6 + KOS)
- Python 3.9+ (tested with 3.14)
- PyQt6 6.2+
- Optional: `pkexec` + a polkit authentication agent, `snapd`, `flatpak`, `gio`

Ubuntu / Debian:

```bash
sudo apt install python3-pyqt6
```

Or with pip:

```bash
python3 -m pip install -r requirements.txt
```

## Run

```bash
git clone <your-repo-url> kos-app-center
cd kos-app-center
python3 appcenter.py
```

Install a menu entry for the current user and make App Center the default handler for `.deb` files (no root required):

```bash
./install.sh
```

### Build and publish a `.deb`

The repository includes Debian packaging metadata for building an architecture-independent package on Debian / Ubuntu:

```bash
sudo apt install build-essential debhelper dpkg-dev
dpkg-buildpackage -b -us -uc
```

The `.deb` is created in the parent directory, for example
`../kos-app-center_1.1.2-1_all.deb`. Upload it as a GitHub Release asset.
Users can install the downloaded package with
`sudo apt install ./kos-app-center_1.1.2-1_all.deb`; APT resolves dependencies
from their configured repositories. A GitHub Release is a file download, not an
APT repository, and does not provide automatic updates.

For each release, keep the application version in `appcenter.py` and the Debian
package version in `debian/changelog` in sync, then build, install and launch
test on the target Ubuntu / Debian versions.

## Safety

- Scanning, metadata reading and dependency simulation are read-only.
- The exact command is always shown and must be confirmed; installation stays disabled when dependency checks fail.
- Local debs are installed with `apt-get install -y /abs/path/pkg.deb` (never a bare `dpkg -i`), keeping existing modified config files via `--force-confdef --force-confold`.
- APT uses `apt-get purge -y <pkg>` and never runs `autoremove`.
- Package names / Snap names / Flatpak IDs are validated before use; commands are passed as argument vectors, not through a shell.
- User files go to the trash with `gio trash`; only system paths use `pkexec rm`.
- System files are handled before user files, so cancelling authorization cannot leave a half-removed state.

## Limitations

- Only applications with a `.desktop` entry are listed; CLI-only packages are not.
- A local deb without a `.desktop` file cannot be reverse-looked-up from the menu.
- Manual installs (tarball, extracted archive) have no standard uninstall protocol; only the menu entry is removed.
- This is an installed-application manager plus a local `.deb` installer, not a software store. Dependencies of a local deb must be available from configured APT sources.
- Downgrades and architecture mismatches are not forced; `apt-get` refuses them and the log is shown.

## Development

```bash
python3 appcenter.py --scan-json                 # dump the scan result as JSON
python3 appcenter.py --check-deb ./example.deb   # read-only metadata + dependency simulation
APPCENTER_DEBUG=1 python3 appcenter.py
python3 -m py_compile appcenter.py
```

## License

**GPL-3.0-or-later**, see [LICENSE](LICENSE).

The project uses PyQt6, which is dual-licensed under GPL v3 and a commercial license. If you need to use this code in a non-GPL project, switch to PySide6 (LGPL) or obtain a commercial PyQt license.

This is an independent project and is not affiliated with KOS / NextKDE / KDE.
