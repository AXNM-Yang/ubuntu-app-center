# KOS App Center — Changelog

## 1.1.2 — 2026-12-15

- After a local `.deb` installs successfully, reconcile its `.desktop` `Icon=` with the active icon theme (read from `kdeglobals`): if the icon name is not directly in the theme but the theme provides an icon named after the desktop entry ID / package / icon basename, write a user-level `.desktop` override that only changes `Icon=` to the themed name. System Dock / launchers then resolve the theme icon directly, without manual patches; existing user overrides are left untouched and uninstall still cleans up the override.
- Add user-level `.desktop` theme icon reconciliation after local deb install.

## 1.1.1 — 2026-12-15

- Prefer icons from the active icon theme itself, trying the `.desktop` `Icon=` name, then the desktop file ID and package name, before falling back to inherited themes (e.g. hicolor). Fixes newly installed debs showing the upstream icon instead of the system theme's themed icon (such as LocalSend, whose desktop entry uses `Icon=localsend_app` while the theme provides `org.localsend.localsend_app.svg` / `localsend.svg`).
- Clear the in-memory icon cache on every rescan, so icons installed or updated by a package show up immediately after install/refresh instead of staying on the cached placeholder.

## 1.1.0 — 2026-12-15

- Install local `.deb` packages from the "安装本地包…" button, drag & drop, or by opening a `.deb` file directly (command-line / desktop file association).
- Read package metadata with `dpkg-deb` and run a read-only dependency simulation with `apt-get -s` before installing; show packages to be installed / upgraded / removed, and block installation when dependencies cannot be satisfied.
- Install with `pkexec apt-get install -y <absolute .deb path>` (dependencies resolved from configured APT sources, existing modified config files kept via `--force-confdef --force-confold`), streaming output to the dialog log and reporting cancelled authorization.
- Refresh and locate the newly installed application after a successful install; show a notice when the package has no `.desktop` entry.
- `install.sh` registers the `.deb` MIME type, passes `%U`, and sets App Center as the default handler for `.deb` files via `xdg-mime`.
- New `--check-deb <file.deb>` command for read-only metadata / dependency inspection (JSON output).

## 1.0.0 — 2026-12-11

Initial public release.

- Unified application list from `.desktop` entries (APT, Snap, Flatpak, AppImage, local installs).
- Localized (Chinese / English) name search plus real package name / application ID lookup.
- Reverse lookup via `dpkg-query -S` on desktop files and Exec targets; Snap/Flatpak launcher binaries are excluded from APT detection.
- Uninstall plans for APT (`apt purge`), Snap (`snap remove`), Flatpak (`flatpak uninstall`), AppImage and local menu entries.
- Optional deep cleanup: Snap `--purge`, Flatpak `--delete-data`.
- Removes user-level `.desktop` overrides after package removal to avoid broken menu icons.
- Confirmation dialog shows the exact commands; execution log is streamed in the UI.
- Polkit integration through `pkexec`; user files are moved to the trash with `gio trash`.
