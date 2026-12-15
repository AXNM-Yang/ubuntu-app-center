#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 KOS App Center contributors
"""应用中心 — KOS 统一软件管理界面

用一个界面管理 APT / deb、Snap、Flatpak、AppImage 和本地 .desktop 应用：
  * 支持中文名、英文名、真实包名搜索
  * 自动反查应用来自哪种安装方式、真实包名 / 应用 ID
  * 提供卸载、彻底清理、移除菜单项等操作（危险操作前展示将执行的命令）

只依赖系统自带的 PyQt6，无额外 Python 依赖。
"""

from __future__ import annotations

import configparser
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

HOME = Path.home()
APP_ID = "org.kos.appcenter"
APP_TITLE = "应用中心"
__version__ = "1.1.2"

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------

# 优先级从高到低（与桌面环境实际显示的 .desktop 覆盖顺序一致）
DESKTOP_DIRS: list[tuple[Path, int]] = [
    (HOME / ".local/share/applications", 0),
    (HOME / ".local/share/flatpak/exports/share/applications", 1),
    (Path("/usr/local/share/applications"), 2),
    (Path("/var/lib/flatpak/exports/share/applications"), 3),
    (Path("/var/lib/snapd/desktop/applications"), 4),
    (Path("/usr/share/applications"), 5),
]

SOURCE_LABELS = {
    "APT": "APT / deb",
    "Snap": "Snap",
    "Flatpak": "Flatpak",
    "AppImage": "AppImage",
    "Local": "本地 / 其他",
}
SOURCE_SHORT = {
    "APT": "APT",
    "Snap": "Snap",
    "Flatpak": "Flatpak",
    "AppImage": "AppImage",
    "Local": "本地",
}
SOURCE_COLORS = {
    "APT": "#4a9eff",
    "Snap": "#f5a623",
    "Flatpak": "#a98bfa",
    "AppImage": "#4cd97b",
    "Local": "#9a9aa2",
}

APPIMAGE_DIRS = [
    HOME / "Applications",
    HOME / "AppImages",
    HOME / "bin",
    HOME / ".local/bin",
    HOME / ".local/lib",
    HOME / "Downloads",
    HOME / "Desktop",
    Path("/opt"),
    Path("/usr/local/bin"),
]

EXEC_WRAPPERS = {
    "env", "exec", "sh", "bash", "dash", "nice", "nohup",
    "dbus-launch", "gamemoderun", "gtk-launch", "setsid",
}

ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.\-]*(:[a-z0-9\-]+)?$")


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------

@dataclass
class Entry:
    key: str
    name: str
    comment: str
    icon: str
    exec_line: str
    desktop_id: str
    desktop_file: str
    all_desktop_files: list[str] = field(default_factory=list)
    source: str = "Local"
    package: str = ""
    version: str = ""
    size: str = ""
    origin: str = ""
    installation: str = ""
    appimage: str = ""
    launch_path: str = ""
    search_text: str = ""
    launchable: bool = True

    def display_package(self) -> str:
        if self.source == "APT":
            return self.package
        if self.source == "Snap":
            return self.package
        if self.source == "Flatpak":
            return self.package
        if self.source == "AppImage":
            return Path(self.appimage).name if self.appimage else ""
        return ""

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "comment": self.comment,
            "icon": self.icon,
            "exec": self.exec_line,
            "desktop_id": self.desktop_id,
            "desktop_file": self.desktop_file,
            "desktop_files": self.all_desktop_files,
            "source": self.source,
            "package": self.package,
            "version": self.version,
            "size": self.size,
            "origin": self.origin,
            "installation": self.installation,
            "appimage": self.appimage,
        }


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def run(cmd: list[str], timeout: int = 60) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def read_desktop(path: Path) -> dict | None:
    """解析 .desktop 文件，返回所有需要的字段。"""
    cp = configparser.RawConfigParser(
        interpolation=None, strict=False, delimiters=("=",)
    )
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            cp.read_file(f)
    except (OSError, configparser.Error):
        return None
    if not cp.has_section("Desktop Entry"):
        return None

    sec = cp["Desktop Entry"]

    def raw(key: str) -> str:
        for k, v in sec.items():
            if k.strip().lower() == key:
                return str(v).strip()
        return ""

    def flag(key: str) -> bool:
        return raw(key).lower() in {"true", "1", "yes"}

    entry_type = raw("type") or "Application"
    if entry_type.lower() != "application":
        return None

    names: dict[str, str] = {}
    comments: dict[str, str] = {}
    for k, v in sec.items():
        kl = k.strip().lower()
        if kl == "name" or kl.startswith("name["):
            names[kl] = str(v).strip()
        elif kl == "comment" or kl.startswith("comment["):
            comments[kl] = str(v).strip()

    def localized(table: dict[str, str]) -> str:
        for key in ("name[zh_cn]", "name[zh]", "name[zh_hans]",
                    "name[zh_hk]", "name[zh_tw]"):
            if table.get(key):
                return table[key]
        return table.get("name", "")

    comment = ""
    for key in ("comment[zh_cn]", "comment[zh]", "comment[zh_hans]", "comment"):
        if comments.get(key):
            comment = comments[key]
            break

    return {
        "name": localized(names),
        "names": [v for v in names.values() if v],
        "comment": comment,
        "icon": raw("icon"),
        "exec": raw("exec"),
        "tryexec": raw("tryexec"),
        "categories": raw("categories"),
        "hidden": flag("hidden"),
        "nodisplay": flag("nodisplay"),
    }


def analyze_exec(exec_line: str) -> dict:
    """拆解 Exec，识别 flatpak / snap / AppImage / 可执行文件路径。"""
    result = {
        "command": "",
        "tokens": [],
        "paths": [],
        "snap": "",
        "flatpak": "",
        "appimage": "",
    }
    if not exec_line:
        return result
    try:
        tokens = shlex.split(exec_line)
    except ValueError:
        tokens = exec_line.split()

    clean: list[str] = []
    for tok in tokens:
        if not tok or tok.startswith("%") or ENV_ASSIGN_RE.match(tok):
            continue
        clean.append(tok)
    result["tokens"] = clean
    if not clean:
        return result

    # 去掉 env / nice 之类的包装器
    idx = 0
    while idx < len(clean) and Path(clean[idx]).name in EXEC_WRAPPERS:
        idx += 1
    if idx >= len(clean):
        idx = 0
    cmd = clean[idx]
    result["command"] = cmd

    base = Path(cmd).name.lower()
    if base == "flatpak":
        for i, tok in enumerate(clean):
            if tok == "run":
                for nxt in clean[i + 1:]:
                    if not nxt.startswith("-"):
                        result["flatpak"] = nxt
                        break
                break
    elif base == "snap":
        for i, tok in enumerate(clean):
            if tok == "run":
                for nxt in clean[i + 1:]:
                    if not nxt.startswith("-"):
                        result["snap"] = nxt
                        break
                break
    elif cmd.startswith("/snap/bin/"):
        result["snap"] = Path(cmd).name

    for tok in clean:
        real = os.path.realpath(tok) if os.path.exists(tok) else tok
        if tok.lower().endswith(".appimage") or real.lower().endswith(".appimage"):
            result["appimage"] = real
            break

    # APT 反查候选：命令本身 + 所有绝对路径参数。
    # Snap / Flatpak 的启动器（/usr/bin/flatpak、/snap/bin/xxx）本身属于
    # flatpak / snapd 包，不能拿来当应用包名，因此这里直接跳过。
    seen: set[str] = set()
    cands: list[str] = []
    if not result["flatpak"] and not result["snap"] and not result["appimage"]:
        def add(p: str) -> None:
            if not p:
                return
            for c in (p, os.path.realpath(p) if os.path.exists(p) else p):
                if c and c not in seen:
                    seen.add(c)
                    cands.append(c)

        if os.path.isabs(cmd):
            add(cmd)
        else:
            w = shutil.which(cmd)
            if w:
                add(w)
        for tok in clean:
            if tok.startswith("/"):
                add(tok)
    result["paths"] = cands
    return result


def dpkg_owners(paths: list[str]) -> dict[str, str]:
    """批量反查路径属于哪个 deb 包。"""
    paths = [p for p in dict.fromkeys(paths) if p]
    owners: dict[str, str] = {}
    for i in range(0, len(paths), 200):
        chunk = paths[i:i + 200]
        r = run(["dpkg-query", "-S", "--", *chunk])
        if not r or r.returncode not in (0, 1):
            continue
        for line in r.stdout.splitlines():
            pkg, sep, path = line.rpartition(":")
            path = path.strip()
            if not sep or not path.startswith("/"):
                continue
            pkg = pkg.split(",")[0].strip()
            if pkg and not pkg.startswith("diversion"):
                owners.setdefault(path, pkg)
    return owners


def human_size(text: str) -> str:
    text = (text or "").replace("\u00a0", " ").strip()
    if not text:
        return ""
    if text.isdigit():
        kb = int(text)
        if kb >= 1024:
            return f"{kb / 1024:.1f} MB"
        return f"{kb} KB"
    return text


def find_theme_icon(name: str, theme_name: str) -> Path | None:
    """在当前图标主题自身的目录里查找应用图标（不查继承的 hicolor）。

    用于解决 .desktop 的 Icon= 名称与主题内的图标名不一致的情况：
    例如 Icon=localsend_app，而主题里只有 org.localsend.localsend_app.svg。
    """
    if (not name or not theme_name or "/" in name or "/" in theme_name
            or theme_name in (".", "..")):
        return None
    bases = (
        HOME / ".local/share/icons",
        HOME / ".icons",
        Path("/usr/local/share/icons"),
        Path("/usr/share/icons"),
    )
    exts = ("svg", "png", "xpm")

    def subdirs(directory: Path) -> list[Path]:
        try:
            return [p for p in directory.iterdir() if p.is_dir()]
        except OSError:
            return []

    for base in bases:
        root = base / theme_name
        if not root.is_dir():
            continue
        # 形式一：<主题>/apps/name.ext 及 <主题>/apps/<尺寸>/name.ext
        apps_dir = root / "apps"
        if apps_dir.is_dir():
            for ext in exts:
                hit = apps_dir / f"{name}.{ext}"
                if hit.is_file():
                    return hit
            for sub in subdirs(apps_dir):
                for ext in exts:
                    hit = sub / f"{name}.{ext}"
                    if hit.is_file():
                        return hit
        # 形式二：<主题>/<尺寸>/apps/name.ext
        for sub in subdirs(root):
            if sub.name == "apps" or sub.name.startswith("apps@"):
                continue
            app_sub = sub / "apps"
            if not app_sub.is_dir():
                continue
            for ext in exts:
                hit = app_sub / f"{name}.{ext}"
                if hit.is_file():
                    return hit
    return None


def active_icon_theme() -> str:
    """读取当前桌面壳层使用的图标主题名（KDE/Quickshell 读 kdeglobals）。"""
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(HOME / ".config")
    cfg = Path(config_home) / "kdeglobals"
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line
        elif section == "[Icons]" and line.startswith("Theme="):
            return line.split("=", 1)[1].strip()
    return ""


def _theme_icon_candidates(name: str, package: str = "",
                           desktop_id: str = "") -> list[str]:
    """按主题常见命名列出可尝试的图标名：桌面入口 ID → 包名 → 原图标名。"""
    names: list[str] = []

    def add(value: str) -> None:
        value = (value or "").strip()
        if (value and value not in names
                and re.match(r"^[A-Za-z0-9_.+@\-]+$", value)):
            names.append(value)

    if desktop_id:
        add(desktop_id[:-8] if desktop_id.lower().endswith(".desktop")
            else desktop_id)
    if package:
        add(package.split(":")[0])
    if name:
        add(re.sub(r"\.(s?xml|svgz|png|xpm)$", "", name, flags=re.I))
    return names


def _replace_desktop_icon(text: str, new_icon: str) -> str:
    """只替换 [Desktop Entry] 里的 Icon= 行，保留文件其余内容。"""
    lines = text.splitlines(keepends=True)
    section = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped
            continue
        if section == "[Desktop Entry]" and re.match(
                r"^\s*Icon\s*=", line, flags=re.IGNORECASE):
            if line.endswith("\r\n"):
                eol = "\r\n"
            elif line.endswith("\n"):
                eol = "\n"
            else:
                eol = ""
            lines[index] = f"Icon={new_icon}{eol}"
            return "".join(lines)
    return ""


def reconcile_desktop_theme_icon(
    src: Path,
    theme_name: str,
    package: str = "",
    user_apps_dir: Path | None = None,
) -> str:
    """让一个系统 .desktop 的 Icon= 能被当前主题直接命中。

    系统 Dock / 启动器只拿 .desktop 里那一个 Icon= 名字去主题里查，
    不像本应用中心会回退到桌面入口 ID / 包名。因此当 Icon= 在主题里
    查不到、但主题里有以桌面入口 ID 或包名命名的图标时，在用户目录
    生成同名覆盖文件，只把 Icon= 换成主题里真正存在的名字。

    返回给人看的说明；无需修改或无法自动匹配时返回空串。
    """
    if not theme_name:
        return ""
    info = read_desktop(src)
    if info is None or info.get("hidden") or info.get("nodisplay"):
        return ""
    icon = info.get("icon", "")
    if not icon:
        return ""
    # 相对图标名已经能直接命中当前主题：Dock 本来就能显示主题图标。
    if not os.path.isabs(icon) and find_theme_icon(icon, theme_name):
        return ""

    desired = ""
    for candidate in _theme_icon_candidates(icon, package, src.name):
        if find_theme_icon(candidate, theme_name):
            desired = candidate
            break
    if not desired:
        return ""

    user_apps = user_apps_dir or (HOME / ".local/share/applications")
    dst = user_apps / src.name
    if dst.exists():
        # 用户已有同名覆盖：已经能命中主题就不动；否则不覆盖用户自定义内容。
        existing = read_desktop(dst)
        if existing is not None:
            existing_icon = existing.get("icon", "")
            if existing_icon and (
                (not os.path.isabs(existing_icon)
                 and find_theme_icon(existing_icon, theme_name))
                or any(find_theme_icon(c, theme_name)
                       for c in _theme_icon_candidates(
                           existing_icon, package, dst.name))
            ):
                return ""
        return ""

    try:
        with open(src, "r", encoding="utf-8", errors="replace", newline="") as f:
            text = f.read()
    except OSError:
        return ""
    patched = _replace_desktop_icon(text, desired)
    if not patched:
        return ""
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        temp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
        temp.write_text(patched, encoding="utf-8")
        os.chmod(temp, 0o644)
        os.replace(temp, dst)
    except OSError:
        return ""
    return f"已为 {src.name} 匹配主题图标（Icon={desired}）"


SYSTEM_DESKTOP_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
)


def reconcile_package_theme_icons(
    package: str,
    theme_name: str | None = None,
    user_apps_dir: Path | None = None,
) -> list[str]:
    """安装完成后，让包内桌面入口在 Dock / 启动器里直接命中主题图标。"""
    if not package or not PKG_RE.match(package):
        return []
    theme = theme_name or active_icon_theme()
    if not theme:
        return []
    r = run(["dpkg-query", "-L", package])
    if not r or r.returncode != 0:
        base = package.split(":")[0]
        if base == package:
            return []
        r = run(["dpkg-query", "-L", base])
        if not r or r.returncode != 0:
            return []
    notes: list[str] = []
    written = False
    seen: set[str] = set()
    for raw_line in r.stdout.splitlines():
        path = Path(raw_line.strip())
        if path.suffix != ".desktop" or path.parent not in SYSTEM_DESKTOP_DIRS:
            continue
        if path.name in seen or not path.is_file():
            continue
        seen.add(path.name)
        note = reconcile_desktop_theme_icon(
            path, theme, package, user_apps_dir)
        if note:
            notes.append(note)
            written = True
    if written:
        updater = shutil.which("update-desktop-database")
        if updater:
            target = user_apps_dir or (HOME / ".local/share/applications")
            run([updater, str(target)], timeout=15)
    return notes


# ---------------------------------------------------------------------------
# 扫描器
# ---------------------------------------------------------------------------

def scan_apps() -> list[Entry]:
    # 1. 收集所有 .desktop 文件及其解析结果
    all_files: list[Path] = []
    for directory, _rank in DESKTOP_DIRS:
        if not directory.is_dir():
            continue
        try:
            all_files.extend(sorted(directory.glob("*.desktop"),
                                    key=lambda p: p.name.lower()))
        except OSError:
            continue

    parsed: dict[str, dict] = {}
    for f in all_files:
        info = read_desktop(f)
        if info is not None:
            parsed[str(f)] = info

    # 2. 按桌面文件名去重；高优先级文件决定“是否显示/显示什么”
    groups: dict[str, list[Path]] = {}
    for f in all_files:
        groups.setdefault(f.name.lower(), []).append(f)

    rank_by_str: dict[str, int] = {}
    for directory, rank in DESKTOP_DIRS:
        prefix = str(directory) + "/"
        for f in all_files:
            if str(f).startswith(prefix):
                rank_by_str.setdefault(str(f), rank)

    visible: list[tuple[Path, dict]] = []
    for _key, files in groups.items():
        files.sort(key=lambda p: rank_by_str.get(str(p), 99))
        chosen: Path | None = None
        chosen_info: dict | None = None
        hidden = False
        for f in files:
            info = parsed.get(str(f))
            if info is None:
                continue
            if info["hidden"] or info["nodisplay"]:
                hidden = True
                break
            chosen, chosen_info = f, info
            break
        if hidden or chosen is None or chosen_info is None:
            continue
        visible.append((chosen, chosen_info))

    # 3. 批量反查 deb 包（desktop 文件 + Exec 目标）
    lookup_paths: list[str] = []
    exec_infos: dict[str, dict] = {}
    for f, info in visible:
        lookup_paths.append(str(f))
        ai = analyze_exec(info["exec"])
        exec_infos[str(f)] = ai
        lookup_paths.extend(ai["paths"])
    # 同一组里的其它文件也参与归属判断（例如用户级覆盖文件遮蔽系统文件）
    for files in groups.values():
        lookup_paths.extend(str(f) for f in files)

    owners = dpkg_owners(lookup_paths)

    # 4. dpkg 版本 / 体积
    dpkg_info: dict[str, dict[str, str]] = {}
    r = run(["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Installed-Size}\n"])
    if r and r.returncode == 0:
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2:
                dpkg_info[parts[0]] = {
                    "version": parts[1],
                    "size": parts[2] if len(parts) > 2 else "",
                }

    # 5. snap 列表
    snap_info: dict[str, dict[str, str]] = {}
    r = run(["snap", "list"])
    if r and r.returncode == 0:
        lines = r.stdout.splitlines()
        if lines:
            header = re.split(r"\s{2,}|\t", lines[0].strip())
            lower = [h.lower() for h in header]
            for line in lines[1:]:
                parts = re.split(r"\s{2,}|\t", line.strip())
                if not parts or len(parts) < 2:
                    continue
                name = parts[0]
                version = parts[1] if len(parts) > 1 else ""
                snap_info[name] = {"version": version}

    # 6. flatpak 列表
    flatpak_info: dict[str, dict[str, str]] = {}
    r = run(["flatpak", "list", "--app",
             "--columns=application,name,version,origin,installation,size"])
    if r and r.returncode == 0:
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 5:
                flatpak_info[parts[0]] = {
                    "name": parts[1],
                    "version": parts[2],
                    "origin": parts[3],
                    "installation": parts[4],
                    "size": parts[5] if len(parts) > 5 else "",
                }

    # 7. 建立应用条目
    entries: list[Entry] = []
    referenced_appimages: set[str] = set()

    for f, info in visible:
        ai = exec_infos.get(str(f), analyze_exec(info["exec"]))
        group_files = groups.get(f.name.lower(), [f])

        # 包归属：本组任意 .desktop 文件被 dpkg 拥有即可
        pkg = ""
        for gf in group_files:
            if str(gf) in owners:
                pkg = owners[str(gf)]
                break
        if not pkg:
            for cand in ai["paths"]:
                if cand in owners:
                    pkg = owners[cand]
                    break

        source = ""
        package = ""
        version = ""
        size = ""
        origin = ""
        installation = ""
        appimage = ai["appimage"]

        if pkg:
            source = "APT"
            package = pkg
            info_pkg = dpkg_info.get(pkg) or dpkg_info.get(pkg.split(":")[0], {})
            version = info_pkg.get("version", "")
            size = human_size(info_pkg.get("size", ""))
        elif ai["snap"] or str(f).startswith("/var/lib/snapd/"):
            source = "Snap"
            name = ai["snap"]
            if not name and "_" in f.name:
                name = f.name.split("_", 1)[0]
            package = name
            version = snap_info.get(name, {}).get("version", "")
        elif ai["flatpak"] or "flatpak" in str(f):
            source = "Flatpak"
            appid = ai["flatpak"]
            if not appid or appid not in flatpak_info:
                stem = f.stem
                if stem in flatpak_info:
                    appid = stem
            package = appid
            fp = flatpak_info.get(appid, {})
            version = fp.get("version", "")
            size = human_size(fp.get("size", ""))
            origin = fp.get("origin", "")
            installation = fp.get("installation", "")
        elif appimage:
            source = "AppImage"
            package = Path(appimage).name
            referenced_appimages.add(os.path.realpath(appimage))
        else:
            source = "Local"
            package = ""

        launch_path = ai.get("command", "")
        if not (launch_path and os.path.isabs(launch_path)):
            launch_path = ""

        names = [info["name"]] + info.get("names", [])
        search_text = " ".join([
            info["name"], *names, info.get("comment", ""),
            package, ai.get("flatpak", ""), ai.get("snap", ""),
            ai.get("appimage", ""), launch_path, info.get("exec", ""),
            f.name, f.stem,
        ]).casefold()

        entries.append(Entry(
            key=f.name.lower(),
            name=info["name"] or f.stem,
            comment=info.get("comment", ""),
            icon=info.get("icon", ""),
            exec_line=info.get("exec", ""),
            desktop_id=f.name,
            desktop_file=str(f),
            all_desktop_files=[str(x) for x in group_files],
            source=source,
            package=package,
            version=version,
            size=size,
            origin=origin,
            installation=installation,
            appimage=appimage,
            launch_path=launch_path,
            search_text=search_text,
            launchable=bool(info.get("exec")),
        ))

    # 8. 补充：没有 .desktop 的 AppImage 文件
    for directory in APPIMAGE_DIRS:
        if not directory.is_dir():
            continue
        try:
            if directory == Path("/opt"):
                found = list(directory.glob("*.AppImage")) + \
                        list(directory.glob("*/*.AppImage"))
            else:
                found = list(directory.glob("*.AppImage")) + \
                        list(directory.glob("*.appimage")) + \
                        list(directory.glob("*/*.AppImage"))
        except OSError:
            continue
        for item in found:
            real = os.path.realpath(item)
            if real in referenced_appimages:
                continue
            referenced_appimages.add(real)
            name = item.stem
            entries.append(Entry(
                key=f"appimage:{real}",
                name=name,
                comment="AppImage 可执行文件（未安装菜单项）",
                icon="",
                exec_line=str(item),
                desktop_id="",
                desktop_file="",
                all_desktop_files=[],
                source="AppImage",
                package=item.name,
                appimage=str(item),
                search_text=f"{name} {item.name} {real} appimage".casefold(),
                launchable=False,
            ))

    # 9. 去重 / 排序
    unique: dict[str, Entry] = {}
    for e in entries:
        unique.setdefault(e.key, e)
    result = list(unique.values())
    result.sort(key=lambda e: (e.name.casefold(), e.key))
    return result


# ---------------------------------------------------------------------------
# 卸载方案
# ---------------------------------------------------------------------------

@dataclass
class UninstallPlan:
    commands: list[list[str]]
    warning: str
    files: list[str] = field(default_factory=list)

    def command_text(self) -> str:
        return "\n".join(
            " ".join(shlex.quote(x) for x in cmd) for cmd in self.commands
        )


def build_uninstall_plan(entry: Entry) -> UninstallPlan:
    user_apps = HOME / ".local/share/applications"

    def overrides() -> list[str]:
        """用户目录下遮蔽软件包自带 .desktop 的覆盖文件。"""
        return [
            p for p in entry.all_desktop_files
            if Path(p).parent == user_apps and os.path.exists(p)
        ]

    if entry.source == "APT":
        pkg = entry.package
        if not PKG_RE.match(pkg):
            return UninstallPlan([], f"包名“{pkg}”不合法，已阻止操作。")
        commands = [["pkexec", "/usr/bin/apt-get", "purge", "-y", pkg]]
        shadow = overrides()
        if shadow:
            commands.append(["/usr/bin/gio", "trash", *shadow])
        warning = ("将彻底删除该软件及其配置文件（apt purge）。"
                   "不会再自动删除其它依赖包。")
        if shadow:
            warning += ("\n同时清理用户目录下的同名菜单覆盖文件，"
                        "避免卸载后留下打不开的图标。")
        return UninstallPlan(commands, warning, shadow)

    if entry.source == "Snap":
        name = entry.package
        if not re.match(r"^[a-z0-9][a-z0-9\-]*$", name or ""):
            return UninstallPlan([], f"Snap 名称“{name}”不合法，已阻止操作。")
        commands = [["pkexec", "/usr/bin/snap", "remove", name]]
        shadow = overrides()
        if shadow:
            commands.append(["/usr/bin/gio", "trash", *shadow])
        return UninstallPlan(
            commands,
            "将删除该 Snap 应用（默认保留用户数据快照，可用下方选项彻底清除）。"
            + ("\n同时清理用户目录下的同名菜单覆盖文件。" if shadow else ""),
            shadow,
        )

    if entry.source == "Flatpak":
        appid = entry.package
        if not re.match(r"^[A-Za-z0-9_.\-]+$", appid or ""):
            return UninstallPlan([], f"Flatpak 应用 ID“{appid}”不合法，已阻止操作。")
        if entry.installation == "system":
            command = ["pkexec", "/usr/bin/flatpak", "uninstall", "-y",
                       "--system", appid]
            warning = "将删除系统级安装的 Flatpak 应用。"
        else:
            command = ["/usr/bin/flatpak", "uninstall", "-y", appid]
            warning = "将删除当前用户安装的 Flatpak 应用。"
        commands = [command]
        shadow = overrides()
        if shadow:
            commands.append(["/usr/bin/gio", "trash", *shadow])
            warning += "\n同时清理用户目录下的同名菜单覆盖文件。"
        return UninstallPlan(commands, warning, shadow)

    # AppImage / 本地：文件级操作
    files: list[str] = []
    if entry.source == "AppImage" and entry.appimage:
        files.append(entry.appimage)
    if (entry.source == "AppImage" and entry.launch_path
            and os.path.isabs(entry.launch_path)
            and os.path.realpath(entry.launch_path) ==
            os.path.realpath(entry.appimage or "")):
        files.append(entry.launch_path)
    files.extend(entry.all_desktop_files)
    files = [p for p in dict.fromkeys(files) if p and os.path.exists(p)]

    if not files:
        return UninstallPlan([], "没有找到可删除的文件。")

    home_files = [p for p in files if str(p).startswith(str(HOME) + os.sep)]
    root_files = [p for p in files if p not in home_files]

    # 先处理需要授权的系统文件，授权被取消时不会造成“删了一半”的状态。
    commands: list[list[str]] = []
    if root_files:
        commands.append(["pkexec", "/usr/bin/rm", "-f", *root_files])
    if home_files:
        commands.append(["/usr/bin/gio", "trash", *home_files])

    warning = "将把以下文件移入回收站（家目录）或直接删除（系统目录）：\n"
    warning += "\n".join(files)
    if root_files and home_files:
        warning += "\n\n会先删除系统目录中的文件；若授权被取消，家目录文件不会被改动。"
    if entry.source == "AppImage":
        warning += "\n\n注意：程序文件本身也会被移除。"
    else:
        warning += "\n\n注意：这里只移除菜单入口，不会删除程序自身文件。"
    return UninstallPlan(commands, warning, files)


# ---------------------------------------------------------------------------
# 本地 deb 安装
# ---------------------------------------------------------------------------

DEB_FIELDS = (
    "Package", "Version", "Architecture", "Installed-Size", "Maintainer",
    "Depends", "Pre-Depends", "Conflicts", "Recommends", "Description",
)
FIELD_SEP = "\x1f"


@dataclass
class DebInfo:
    path: str
    package: str = ""
    version: str = ""
    architecture: str = ""
    installed_kb: int = 0
    maintainer: str = ""
    depends: str = ""
    pre_depends: str = ""
    conflicts: str = ""
    recommends: str = ""
    description: str = ""
    error: str = ""

    def summary(self) -> str:
        for line in self.description.splitlines():
            if line.strip():
                return line.strip()
        return ""

    def size_text(self) -> str:
        if self.installed_kb <= 0:
            return "—"
        return human_size(str(self.installed_kb))


@dataclass
class SimResult:
    ok: bool
    installs: list[str] = field(default_factory=list)
    upgrades: list[str] = field(default_factory=list)
    removals: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)

    def error_text(self) -> str:
        parts: list[str] = []
        if self.details:
            parts.append("未满足的依赖：")
            parts.extend(f"  {d}" for d in self.details)
        parts.extend(self.errors)
        return "\n".join(parts) or "依赖检查未通过。"


def format_command(cmd: list[str]) -> str:
    return " ".join(shlex.quote(x) for x in cmd)


def format_package_list(packages: list[str], limit: int = 16) -> str:
    if not packages:
        return ""
    shown = "、".join(packages[:limit])
    if len(packages) > limit:
        shown += f" 等共 {len(packages)} 个"
    return shown


def collect_deb_arguments(args: list[str]) -> list[str]:
    """从命令行参数中提取本地 .deb 路径（支持 file:// URI）。"""
    paths: list[str] = []
    for arg in args:
        if not arg or arg.startswith("-"):
            continue
        if arg.startswith("file://"):
            candidate = unquote(urlparse(arg).path)
        else:
            candidate = arg
        if candidate.lower().endswith(".deb"):
            paths.append(os.path.abspath(os.path.expanduser(candidate)))
    return list(dict.fromkeys(paths))


def inspect_deb(path: str) -> DebInfo:
    """只读读取 .deb 的控制信息；失败时在 error 字段说明原因。"""
    abspath = os.path.abspath(os.path.expanduser(path))

    def fail(msg: str) -> DebInfo:
        return DebInfo(path=abspath, error=msg)

    if not os.path.isfile(abspath):
        return fail(f"文件不存在：{abspath}")
    if not abspath.lower().endswith(".deb"):
        return fail("不是 .deb 文件。")
    if not os.access(abspath, os.R_OK):
        return fail("没有读取该文件的权限。")
    fmt = FIELD_SEP.join("${%s}" % name for name in DEB_FIELDS)
    r = run(["dpkg-deb", "-W", f"--showformat={fmt}", abspath], timeout=30)
    if r is None:
        return fail("无法执行 dpkg-deb。")
    if r.returncode != 0:
        detail = [ln for ln in (r.stderr or "").strip().splitlines() if ln]
        msg = "无法解析该 .deb 文件，可能已损坏或不是有效的 Debian 软件包。"
        if detail:
            msg += f"\n{detail[-1]}"
        return fail(msg)
    parts = r.stdout.split(FIELD_SEP)
    if len(parts) != len(DEB_FIELDS):
        return fail("无法解析该 .deb 文件的元数据。")
    vals = dict(zip(DEB_FIELDS, parts))
    try:
        installed_kb = int(vals["Installed-Size"].strip() or "0")
    except ValueError:
        installed_kb = 0
    info = DebInfo(
        path=abspath,
        package=vals["Package"].strip(),
        version=vals["Version"].strip(),
        architecture=vals["Architecture"].strip(),
        installed_kb=installed_kb,
        maintainer=vals["Maintainer"].strip(),
        depends=vals["Depends"].strip(),
        pre_depends=vals["Pre-Depends"].strip(),
        conflicts=vals["Conflicts"].strip(),
        recommends=vals["Recommends"].strip(),
        description=vals["Description"].strip(),
    )
    if not info.package or not info.version:
        return fail("软件包缺少包名或版本信息。")
    return info


def simulate_install_command(path: str) -> list[str]:
    return [
        "/usr/bin/env", "LC_ALL=C", "DEBIAN_FRONTEND=noninteractive",
        "/usr/bin/apt-get", "-s", "install",
        os.path.abspath(os.path.expanduser(path)),
    ]


def parse_simulation(output: str, returncode: int) -> SimResult:
    """解析 apt-get -s install 的输出，得到增/升/删包列表和错误信息。"""
    installs: list[str] = []
    upgrades: list[str] = []
    removals: list[str] = []
    errors: list[str] = []
    details: list[str] = []
    in_unmet = False
    error_cont = False
    for raw in output.replace("\r", "\n").splitlines():
        line = raw.strip()
        if not line:
            in_unmet = False
            error_cont = False
            continue
        if line.startswith("Inst "):
            in_unmet = error_cont = False
            m = re.match(r"^Inst\s+(\S+)(?:\s+\[([^\]]*)\])?\s+\(", line)
            if m:
                (upgrades if m.group(2) else installs).append(m.group(1))
            continue
        if line.startswith("Remv "):
            in_unmet = error_cont = False
            tokens = line.split()
            if len(tokens) >= 2:
                removals.append(tokens[1])
            continue
        if line.startswith("Conf "):
            in_unmet = error_cont = False
            continue
        if line.startswith("E:"):
            in_unmet = False
            errors.append(line)
            error_cont = True
            continue
        if error_cont and raw[:1].isspace():
            errors[-1] += "\n" + raw.rstrip()
            continue
        if line.startswith("The following packages have unmet dependencies"):
            in_unmet = True
            error_cont = False
            continue
        if in_unmet and raw[:1].isspace():
            details.append(line)
            continue
        in_unmet = error_cont = False
    if returncode != 0 and not errors and not details:
        errors.append(f"依赖检查失败（apt-get 退出码 {returncode}）。")
    return SimResult(
        ok=returncode == 0 and not errors and not details,
        installs=list(dict.fromkeys(installs)),
        upgrades=list(dict.fromkeys(upgrades)),
        removals=list(dict.fromkeys(removals)),
        errors=errors,
        details=details,
    )


def simulate_install(path: str, timeout: int = 120) -> SimResult:
    r = run(simulate_install_command(path), timeout=timeout)
    if r is None:
        return SimResult(ok=False, errors=["无法运行 apt-get 进行依赖检查。"])
    output = (r.stdout or "") + "\n" + (r.stderr or "")
    return parse_simulation(output, r.returncode)


def build_install_command(path: str) -> list[str]:
    abspath = os.path.abspath(os.path.expanduser(path))
    return [
        "pkexec", "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
        "/usr/bin/apt-get",
        "-o", "Dpkg::Options::=--force-confdef",
        "-o", "Dpkg::Options::=--force-confold",
        "install", "-y", abspath,
    ]


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------

def main() -> int:
    from PyQt6.QtCore import QSize, Qt, QTimer, QProcess
    from PyQt6.QtGui import (
        QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter,
        QPalette, QPixmap, QShortcut,
    )
    from PyQt6.QtWidgets import (
        QApplication, QComboBox, QCheckBox, QDialog, QDialogButtonBox,
        QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
        QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
        QPlainTextEdit, QPushButton, QSizePolicy, QSplitter,
        QStackedWidget, QStyledItemDelegate, QStyle, QVBoxLayout, QWidget,
    )

    class AppDelegate(QStyledItemDelegate):
        def sizeHint(self, option, index):
            return QSize(0, 62)

        def paint(self, painter: QPainter, option, index):
            entry: Entry | None = index.data(Qt.ItemDataRole.UserRole)
            if entry is None:
                super().paint(painter, option, index)
                return
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            rect = option.rect.adjusted(6, 3, -6, -3)
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
            if selected:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#2b4b66"))
                painter.drawRoundedRect(rect, 9, 9)
            elif hover:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#2a2a30"))
                painter.drawRoundedRect(rect, 9, 9)

            icon = index.data(Qt.ItemDataRole.DecorationRole)
            icon_rect = option.rect.adjusted(14, 13, 0, 0)
            icon_rect.setSize(QSize(36, 36))
            if isinstance(icon, QIcon):
                icon.paint(painter, icon_rect)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#3a3a42"))
                painter.drawRoundedRect(icon_rect, 8, 8)

            right_pad = 14
            badge = SOURCE_SHORT.get(entry.source, entry.source)
            painter.setFont(QFont(option.font.family(), 8))
            badge_w = QFontMetrics(painter.font()).horizontalAdvance(badge) + 16
            color = QColor(SOURCE_COLORS.get(entry.source, "#9a9aa2"))
            badge_rect = rect.adjusted(rect.width() - badge_w - 8, 10,
                                       -8, -rect.height() + 30)
            bg = QColor(color)
            bg.setAlpha(38)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(badge_rect, 7, 7)
            painter.setPen(color)
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)
            right_pad += badge_w + 8

            text_left = option.rect.left() + 62
            text_width = max(40, option.rect.right() - right_pad - text_left)

            painter.setPen(QColor("#f1f1f3"))
            f = QFont(option.font)
            f.setPointSizeF(10.5)
            f.setWeight(QFont.Weight.DemiBold)
            painter.setFont(f)
            name = QFontMetrics(f).elidedText(
                entry.name, Qt.TextElideMode.ElideRight, text_width)
            painter.drawText(text_left, option.rect.top() + 16, text_width, 20,
                             Qt.AlignmentFlag.AlignLeft |
                             Qt.AlignmentFlag.AlignVCenter, name)

            painter.setPen(QColor("#9a9aa2"))
            f2 = QFont(option.font)
            f2.setPointSizeF(9)
            painter.setFont(f2)
            sub = entry.display_package() or entry.desktop_id or "未关联软件包"
            sub = QFontMetrics(f2).elidedText(
                sub, Qt.TextElideMode.ElideRight, text_width)
            painter.drawText(text_left, option.rect.top() + 36, text_width, 18,
                             Qt.AlignmentFlag.AlignLeft |
                             Qt.AlignmentFlag.AlignVCenter, sub)
            painter.restore()

    class UninstallDialog(QDialog):
        def __init__(self, entry: Entry, parent=None):
            super().__init__(parent)
            self.entry = entry
            self.plan = build_uninstall_plan(entry)
            self.proc: QProcess | None = None
            self.cmd_index = 0
            self.failed = False
            self.setWindowTitle(f"卸载 {entry.name}")
            self.setMinimumWidth(640)

            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 20, 22, 18)
            layout.setSpacing(12)

            title = QLabel(f"<b style='font-size:15px'>卸载 {entry.name}</b>")
            layout.addWidget(title)

            info = QLabel(
                f"来源：{SOURCE_LABELS.get(entry.source, entry.source)}"
                f"　包名 / ID：<code>{entry.package or '—'}</code>"
            )
            info.setTextFormat(Qt.TextFormat.RichText)
            info.setWordWrap(True)
            layout.addWidget(info)

            layout.addWidget(QLabel("将执行以下命令："))
            self.cmd_view = QPlainTextEdit()
            self.cmd_view.setReadOnly(True)
            self.cmd_view.setPlainText(self.plan.command_text() or "（无）")
            self.cmd_view.setMaximumHeight(96)
            self.cmd_view.setFont(QFont("monospace", 9))
            layout.addWidget(self.cmd_view)

            warn = QLabel(self.plan.warning)
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#e0a94a;")
            layout.addWidget(warn)

            self.deep = None
            if entry.source in ("Snap", "Flatpak"):
                self.deep = QCheckBox(
                    "同时删除应用数据（Snap 快照 / Flatpak ~/.var/app，不可恢复）")
                layout.addWidget(self.deep)

            self.log = QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setVisible(False)
            self.log.setMinimumHeight(130)
            self.log.setFont(QFont("monospace", 9))
            layout.addWidget(self.log)

            self.buttons = QDialogButtonBox()
            self.cancel_btn = self.buttons.addButton(
                "取消", QDialogButtonBox.ButtonRole.RejectRole)
            self.ok_btn = self.buttons.addButton(
                "开始卸载", QDialogButtonBox.ButtonRole.DestructiveRole)
            self.ok_btn.setEnabled(bool(self.plan.commands))
            self.cancel_btn.clicked.connect(self.reject)
            self.ok_btn.clicked.connect(self.start)
            layout.addWidget(self.buttons)

        def start(self):
            if not self.plan.commands:
                return
            self.apply_deep_cleanup()
            self.ok_btn.setEnabled(False)
            self.cancel_btn.setEnabled(False)
            self.ok_btn.setText("正在卸载…")
            self.log.setVisible(True)
            self.resize(self.width(), max(self.height(), 520))
            self.run_next()

        def run_next(self):
            if self.cmd_index >= len(self.plan.commands):
                self.finish()
                return
            cmd = self.plan.commands[self.cmd_index]
            self.append(f"$ {' '.join(shlex.quote(x) for x in cmd)}\n")
            self.proc = QProcess(self)
            self.proc.setProcessChannelMode(
                QProcess.ProcessChannelMode.MergedChannels)
            self.proc.readyReadStandardOutput.connect(self.read_output)
            self.proc.finished.connect(self.cmd_finished)
            self.proc.errorOccurred.connect(self.proc_error)
            self.proc.start(cmd[0], cmd[1:])

        def read_output(self):
            if not self.proc:
                return
            data = bytes(self.proc.readAllStandardOutput()).decode(
                "utf-8", "replace")
            if data:
                self.append(data)

        def apply_deep_cleanup(self):
            if not self.deep or not self.deep.isChecked():
                return
            if self.entry.source == "Snap":
                self.plan.commands[0] = [
                    "pkexec", "/usr/bin/snap", "remove", "--purge",
                    self.entry.package,
                ]
            elif self.entry.source == "Flatpak":
                cmd = self.plan.commands[0]
                if "--delete-data" not in cmd:
                    cmd.insert(len(cmd) - 1, "--delete-data")
            self.cmd_view.setPlainText(self.plan.command_text())

        def cmd_finished(self, code: int, _status):
            self.append(f"\n[退出码 {code}]\n\n")
            if code != 0:
                self.failed = True
                self.finish()
                return
            self.cmd_index += 1
            QTimer.singleShot(50, self.run_next)

        def proc_error(self, _err):
            self.append("\n无法启动命令。\n")
            self.failed = True
            self.finish()

        def append(self, text: str):
            self.log.moveCursor(self.log.textCursor().MoveOperation.End)
            self.log.insertPlainText(text)
            self.log.moveCursor(self.log.textCursor().MoveOperation.End)

        def finish(self):
            self.ok_btn.setText("关闭")
            self.ok_btn.setEnabled(True)
            self.ok_btn.clicked.disconnect()
            self.ok_btn.clicked.connect(self.accept)
            self.cancel_btn.setEnabled(True)
            if self.failed:
                self.append("\n操作未完成。若刚出现授权窗口，需要输入密码；"
                            "取消授权不会改动系统。\n")
            else:
                self.append("\n✅ 操作完成。\n")
            self.log.ensureCursorVisible()

    class InstallDialog(QDialog):
        def __init__(self, deb_path: str, parent=None):
            super().__init__(parent)
            self.deb_path = os.path.abspath(os.path.expanduser(deb_path))
            self.info = inspect_deb(self.deb_path)
            self.command = build_install_command(self.deb_path)
            self.sim: SimResult | None = None
            self.sim_proc: QProcess | None = None
            self.proc: QProcess | None = None
            self.failed = False
            self.success = False
            self.started = False
            self.setWindowTitle(
                f"安装 {self.info.package or '本地软件包'}")
            self.setMinimumWidth(660)

            layout = QVBoxLayout(self)
            layout.setContentsMargins(22, 20, 22, 18)
            layout.setSpacing(12)

            title = QLabel(
                "<b style='font-size:15px'>安装本地 deb 软件包"
                + (f"：{self.info.package}" if self.info.package else "")
                + "</b>")
            layout.addWidget(title)

            if self.info.error:
                err = QLabel(self.info.error)
                err.setWordWrap(True)
                err.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse)
                err.setStyleSheet("color:#ff9b9b;")
                layout.addWidget(err)
                path_lbl = QLabel(self.deb_path)
                path_lbl.setWordWrap(True)
                path_lbl.setStyleSheet(
                    "color:#8e8e96; font-family:monospace;")
                layout.addWidget(path_lbl)
                self.sim_label = None
                self.cmd_view = None
                self.log = None
                btn_row = QHBoxLayout()
                btn_row.addStretch(1)
                self.ok_btn = QPushButton("关闭")
                self.ok_btn.clicked.connect(self.reject)
                self.cancel_btn = None
                btn_row.addWidget(self.ok_btn)
                layout.addLayout(btn_row)
                return

            card = QFrame()
            card.setObjectName("card")
            form = QFormLayout(card)
            form.setContentsMargins(16, 12, 16, 12)
            form.setHorizontalSpacing(18)
            form.setVerticalSpacing(8)

            def add_row(label: str, value: str, mono: bool = False):
                val = QLabel(value)
                val.setWordWrap(True)
                val.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse)
                if mono:
                    val.setStyleSheet("font-family:monospace;")
                form.addRow(QLabel(label), val)

            add_row("文件", self.deb_path, mono=True)
            add_row("包名", self.info.package)
            add_row("版本", self.info.version)
            add_row("架构", self.info.architecture)
            add_row("安装后占用", self.info.size_text())
            if self.info.summary():
                add_row("简介", self.info.summary())
            layout.addWidget(card)

            self.sim_label = QLabel("正在检查依赖关系…")
            self.sim_label.setWordWrap(True)
            self.sim_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            self.sim_label.setStyleSheet("color:#b6b6be;")
            layout.addWidget(self.sim_label)

            layout.addWidget(QLabel("将执行以下命令："))
            self.cmd_view = QPlainTextEdit()
            self.cmd_view.setReadOnly(True)
            self.cmd_view.setPlainText(format_command(self.command))
            self.cmd_view.setMaximumHeight(88)
            self.cmd_view.setFont(QFont("monospace", 9))
            layout.addWidget(self.cmd_view)

            warn = QLabel(
                "将从已配置的软件源安装缺失的依赖。本地 deb 的安装脚本会以 "
                "root 身份执行，请仅安装来源可信的软件包。")
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#e0a94a;")
            layout.addWidget(warn)

            self.log = QPlainTextEdit()
            self.log.setReadOnly(True)
            self.log.setVisible(False)
            self.log.setMinimumHeight(140)
            self.log.setFont(QFont("monospace", 9))
            layout.addWidget(self.log)

            btn_row = QHBoxLayout()
            btn_row.addStretch(1)
            self.cancel_btn = QPushButton("取消")
            self.cancel_btn.clicked.connect(self.reject)
            self.ok_btn = QPushButton("开始安装")
            self.ok_btn.setObjectName("primary")
            self.ok_btn.setEnabled(False)
            self.ok_btn.clicked.connect(self.start)
            btn_row.addWidget(self.cancel_btn)
            btn_row.addWidget(self.ok_btn)
            layout.addLayout(btn_row)

            self.start_simulation()

        # ---------------- 依赖预检 ----------------
        def start_simulation(self):
            self.sim_proc = QProcess(self)
            self.sim_proc.setProcessChannelMode(
                QProcess.ProcessChannelMode.MergedChannels)
            self.sim_proc.finished.connect(self.sim_finished)
            self.sim_proc.errorOccurred.connect(self.sim_error)
            cmd = simulate_install_command(self.deb_path)
            self.sim_proc.start(cmd[0], cmd[1:])

        def sim_finished(self, code: int, _status):
            proc = self.sim_proc
            if proc is None:
                return
            out = bytes(proc.readAllStandardOutput()).decode(
                "utf-8", "replace")
            self.sim = parse_simulation(out, code)
            self.show_simulation()

        def sim_error(self, _err):
            if self.sim is not None:
                return
            self.sim = SimResult(
                ok=False, errors=["无法启动 apt-get 进行依赖检查。"])
            self.show_simulation()

        def show_simulation(self):
            sim = self.sim
            if sim is None or self.sim_label is None:
                return
            if not sim.ok:
                self.sim_label.setStyleSheet("color:#ff9b9b;")
                self.sim_label.setText(
                    "依赖检查未通过，无法安装：\n" + sim.error_text())
                self.ok_btn.setEnabled(False)
                return
            lines: list[str] = []
            if sim.installs:
                lines.append(
                    f"将新增安装 {len(sim.installs)} 个软件包："
                    + format_package_list(sim.installs))
            if sim.upgrades:
                lines.append(
                    f"将升级 {len(sim.upgrades)} 个已安装软件包："
                    + format_package_list(sim.upgrades))
            if sim.removals:
                lines.append(
                    f"注意：为满足依赖，将移除 {len(sim.removals)} 个软件包："
                    + format_package_list(sim.removals))
            if not lines:
                lines.append("依赖检查通过。")
            self.sim_label.setStyleSheet(
                "color:#ff9b9b;" if sim.removals else "color:#8fce9b;")
            self.sim_label.setText("\n".join(lines))
            self.ok_btn.setEnabled(True)

        # ---------------- 安装执行 ----------------
        def start(self):
            if self.info.error or not self.sim or not self.sim.ok:
                return
            self.started = True
            self.ok_btn.setEnabled(False)
            self.cancel_btn.setEnabled(False)
            self.ok_btn.setText("正在安装…")
            self.log.setVisible(True)
            self.resize(self.width(), max(self.height(), 560))
            self.append(f"$ {format_command(self.command)}\n")
            self.proc = QProcess(self)
            self.proc.setProcessChannelMode(
                QProcess.ProcessChannelMode.MergedChannels)
            self.proc.readyReadStandardOutput.connect(self.read_output)
            self.proc.finished.connect(self.proc_finished)
            self.proc.errorOccurred.connect(self.proc_error)
            self.proc.start(self.command[0], self.command[1:])

        def read_output(self):
            if not self.proc:
                return
            data = bytes(self.proc.readAllStandardOutput()).decode(
                "utf-8", "replace")
            data = data.replace("\r\n", "\n").replace("\r", "\n")
            if data:
                self.append(data)

        def proc_finished(self, code: int, _status):
            self.append(f"\n[退出码 {code}]\n\n")
            if code == 0:
                self.success = True
                self.append("✅ 安装完成。\n")
                try:
                    theme = active_icon_theme() or QIcon.themeName()
                    notes = reconcile_package_theme_icons(
                        self.info.package, theme)
                    for note in notes:
                        self.append(f"主题图标：{note}\n")
                except Exception as exc:  # 图标匹配失败不影响安装结果
                    self.append(f"主题图标自动匹配跳过：{exc}\n")
            else:
                self.failed = True
                if code == 126:
                    self.append("已取消授权，系统未做改动。\n")
                elif code == 127:
                    self.append("授权失败或未找到 apt-get，安装未执行。\n")
                else:
                    self.append("安装未完成，请查看上方日志定位原因。\n")
            self.finish()

        def proc_error(self, _err):
            if self.success or self.failed:
                return
            self.append("\n无法启动命令。\n")
            self.failed = True
            self.finish()

        def append(self, text: str):
            if self.log is None:
                return
            self.log.moveCursor(self.log.textCursor().MoveOperation.End)
            self.log.insertPlainText(text)
            self.log.moveCursor(self.log.textCursor().MoveOperation.End)

        def finish(self):
            self.ok_btn.setText("关闭")
            self.ok_btn.setEnabled(True)
            self.ok_btn.clicked.disconnect()
            self.ok_btn.clicked.connect(self.close)
            self.cancel_btn.setEnabled(False)
            self.log.ensureCursorVisible()

        def _running(self) -> bool:
            return (self.proc is not None and
                    self.proc.state() != QProcess.ProcessState.NotRunning)

        def reject(self):
            if self._running():
                return
            super().reject()

        def closeEvent(self, event):
            if self._running():
                event.ignore()
                return
            if self.success:
                self.accept()
            else:
                self.reject()
            event.accept()

    class MainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.entries: list[Entry] = []
            self.icon_cache: dict[str, QIcon] = {}
            self.current: Entry | None = None
            self.search_timer = QTimer(self)
            self.search_timer.setSingleShot(True)
            self.search_timer.setInterval(120)
            self.search_timer.timeout.connect(self.apply_filter)

            self.setWindowTitle(APP_TITLE)
            self.setMinimumSize(940, 600)
            self.resize(1180, 740)
            self.setAcceptDrops(True)
            self.build_ui()
            self.refresh()

        # ---------------- UI ----------------
        def build_ui(self):
            icon = load_app_icon(96)
            self.setWindowIcon(icon)

            central = QWidget()
            self.setCentralWidget(central)
            root = QVBoxLayout(central)
            root.setContentsMargins(16, 14, 16, 12)
            root.setSpacing(10)

            header = QHBoxLayout()
            logo = QLabel()
            logo.setPixmap(icon.pixmap(30, 30))
            header.addWidget(logo)
            title = QLabel(APP_TITLE)
            title.setStyleSheet("font-size:16px; font-weight:700;")
            header.addWidget(title)
            subtitle = QLabel("安装本地 deb · 统一管理 APT / Snap / Flatpak / AppImage")
            subtitle.setStyleSheet("color:#8e8e96; margin-left:6px;")
            header.addWidget(subtitle)
            header.addStretch(1)
            self.install_btn = QPushButton("安装本地包…")
            self.install_btn.setObjectName("primary")
            self.install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.install_btn.setToolTip("选择本地 .deb 文件并安装（自动补齐依赖）")
            self.install_btn.clicked.connect(self.choose_deb)
            header.addWidget(self.install_btn)
            refresh_btn = QPushButton("刷新")
            refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            refresh_btn.clicked.connect(self.refresh)
            header.addWidget(refresh_btn)
            root.addLayout(header)

            search_row = QHBoxLayout()
            self.search = QLineEdit()
            self.search.setPlaceholderText(
                "搜索中文名 / 英文名 / 真实包名，例如：微信、wechat、linuxqq、org.nextks")
            self.search.setClearButtonEnabled(True)
            self.search.setMinimumHeight(36)
            self.search.textChanged.connect(
                lambda _t: self.search_timer.start())
            search_row.addWidget(self.search, 1)
            self.source_filter = QComboBox()
            self.source_filter.setMinimumHeight(36)
            self.source_filter.addItem("全部来源", "")
            for key in ("APT", "Snap", "Flatpak", "AppImage", "Local"):
                self.source_filter.addItem(SOURCE_LABELS[key], key)
            self.source_filter.currentIndexChanged.connect(self.apply_filter)
            search_row.addWidget(self.source_filter)
            root.addLayout(search_row)

            splitter = QSplitter(Qt.Orientation.Horizontal)

            left = QWidget()
            left_layout = QVBoxLayout(left)
            left_layout.setContentsMargins(0, 0, 0, 0)
            left_layout.setSpacing(6)
            self.listw = QListWidget()
            self.listw.setItemDelegate(AppDelegate(self.listw))
            self.listw.setSelectionMode(
                QListWidget.SelectionMode.SingleSelection)
            self.listw.setVerticalScrollMode(
                QListWidget.ScrollMode.ScrollPerPixel)
            self.listw.setMouseTracking(True)
            self.listw.setUniformItemSizes(True)
            self.listw.setSpacing(0)
            self.listw.currentItemChanged.connect(self.on_select)
            left_layout.addWidget(self.listw, 1)
            self.count_label = QLabel()
            self.count_label.setStyleSheet("color:#8e8e96; padding:2px 4px;")
            left_layout.addWidget(self.count_label)
            splitter.addWidget(left)

            right = QWidget()
            right_layout = QVBoxLayout(right)
            right_layout.setContentsMargins(0, 0, 0, 0)
            self.stack = QStackedWidget()
            right_layout.addWidget(self.stack)

            empty = QWidget()
            ev = QVBoxLayout(empty)
            ev.addStretch(1)
            hint = QLabel("在左侧选择一个应用查看详情")
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint.setStyleSheet("color:#7e7e88; font-size:14px;")
            ev.addWidget(hint)
            ev.addStretch(1)
            self.stack.addWidget(empty)

            detail = QWidget()
            dv = QVBoxLayout(detail)
            dv.setContentsMargins(20, 8, 8, 8)
            dv.setSpacing(14)

            top = QHBoxLayout()
            self.detail_icon = QLabel()
            self.detail_icon.setFixedSize(76, 76)
            self.detail_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            top.addWidget(self.detail_icon)
            name_box = QVBoxLayout()
            name_box.setSpacing(4)
            self.detail_name = QLabel()
            self.detail_name.setStyleSheet(
                "font-size:20px; font-weight:700;")
            self.detail_name.setWordWrap(True)
            name_box.addWidget(self.detail_name)
            self.detail_badge = QLabel()
            self.detail_badge.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            name_box.addWidget(self.detail_badge)
            top.addLayout(name_box, 1)
            dv.addLayout(top)

            self.detail_comment = QLabel()
            self.detail_comment.setWordWrap(True)
            self.detail_comment.setStyleSheet("color:#b6b6be;")
            dv.addWidget(self.detail_comment)

            form_box = QFrame()
            form_box.setObjectName("card")
            form = QFormLayout(form_box)
            form.setContentsMargins(16, 14, 16, 14)
            form.setHorizontalSpacing(18)
            form.setVerticalSpacing(10)
            self.vals: dict[str, QLabel] = {}
            for key, label in (
                ("package", "包名 / 应用 ID"),
                ("version", "版本"),
                ("size", "占用空间"),
                ("source", "安装来源"),
                ("command", "启动命令"),
                ("desktop", "桌面文件"),
                ("uninstall", "卸载命令"),
            ):
                value = QLabel("—")
                value.setWordWrap(True)
                value.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse)
                if key in ("command", "desktop", "uninstall"):
                    value.setStyleSheet(
                        "font-family:monospace; color:#cdcdd4;")
                self.vals[key] = value
                form.addRow(QLabel(label), value)
            dv.addWidget(form_box)

            self.local_note = QLabel()
            self.local_note.setWordWrap(True)
            self.local_note.setStyleSheet("color:#e0a94a;")
            dv.addWidget(self.local_note)
            dv.addStretch(1)

            actions = QHBoxLayout()
            self.open_btn = QPushButton("打开应用")
            self.open_btn.clicked.connect(self.open_app)
            self.copy_btn = QPushButton("复制包名")
            self.copy_btn.clicked.connect(self.copy_package)
            self.uninstall_btn = QPushButton("卸载")
            self.uninstall_btn.setObjectName("danger")
            self.uninstall_btn.clicked.connect(self.uninstall)
            actions.addWidget(self.open_btn)
            actions.addWidget(self.copy_btn)
            actions.addStretch(1)
            actions.addWidget(self.uninstall_btn)
            dv.addLayout(actions)
            self.stack.addWidget(detail)
            splitter.addWidget(right)

            splitter.setStretchFactor(0, 0)
            splitter.setStretchFactor(1, 1)
            splitter.setSizes([430, 730])
            root.addWidget(splitter, 1)

            find_sc = QShortcut(QKeySequence.StandardKey.Find, self)
            find_sc.activated.connect(self.search.setFocus)
            refresh_sc = QShortcut(QKeySequence("F5"), self)
            refresh_sc.activated.connect(self.refresh)
            clear_sc = QShortcut(QKeySequence("Escape"), self.search)
            clear_sc.activated.connect(self.search.clear)

        # ---------------- 数据 ----------------
        def refresh(self):
            # 重新扫描时清空图标缓存：新安装 / 更新 / 卸载后图标可能才出现或变化，
            # 旧缓存会让列表一直停留在灰色占位图标或旧图标上。
            self.icon_cache.clear()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.entries = scan_apps()
            except Exception as exc:  # noqa: BLE001
                QApplication.restoreOverrideCursor()
                QMessageBox.critical(self, "扫描失败", str(exc))
                return
            finally:
                QApplication.restoreOverrideCursor()
            self.apply_filter(select_first=True)

        def matches(self, entry: Entry, terms: list[str]) -> bool:
            if not terms:
                return True
            blob = entry.search_text
            return all(t in blob for t in terms)

        def apply_filter(self, *_args, select_first: bool = True):
            q = self.search.text().strip().casefold()
            terms = [t for t in q.split() if t]
            source = self.source_filter.currentData() or ""
            current_key = self.current.key if self.current else None

            shown = [
                e for e in self.entries
                if (not source or e.source == source) and self.matches(e, terms)
            ]

            if q:
                def score(e: Entry) -> tuple:
                    name = e.name.casefold()
                    pkg = e.package.casefold()
                    if name == q or pkg == q:
                        rank = 0
                    elif name.startswith(q) or pkg.startswith(q):
                        rank = 1
                    elif q in name or q in pkg:
                        rank = 2
                    elif q in f"{e.comment} {e.desktop_id}".casefold():
                        rank = 3
                    else:
                        rank = 4
                    return (rank, name)
                shown.sort(key=score)
            self.listw.blockSignals(True)
            self.listw.clear()
            for e in shown:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, e)
                item.setIcon(self.icon_for(e))
                item.setToolTip(f"{e.name}\n{e.display_package()}")
                self.listw.addItem(item)
            self.listw.blockSignals(False)

            total = len(self.entries)
            if len(shown) == total:
                self.count_label.setText(f"共 {total} 个应用")
            else:
                self.count_label.setText(f"显示 {len(shown)} / 共 {total} 个应用")

            target_row = -1
            for i, e in enumerate(shown):
                if e.key == current_key:
                    target_row = i
                    break
            if target_row < 0 and shown and (select_first or self.current):
                target_row = 0
            if target_row >= 0:
                self.listw.setCurrentRow(target_row)
            else:
                self.current = None
                self.stack.setCurrentIndex(0)
            if os.environ.get("APPCENTER_DEBUG"):
                cur = self.listw.currentItem()
                cur_data = cur.data(Qt.ItemDataRole.UserRole) if cur else None
                print(f"[debug] shown={len(shown)} target={target_row} "
                      f"current={getattr(cur_data, 'name', None)} "
                      f"scroll={self.listw.verticalScrollBar().value()}",
                      flush=True)

        def on_select(self, item: QListWidgetItem | None, _prev=None):
            if item is None:
                self.current = None
                self.stack.setCurrentIndex(0)
                return
            entry: Entry = item.data(Qt.ItemDataRole.UserRole)
            self.current = entry
            self.stack.setCurrentIndex(1)
            self.show_entry(entry)

        def show_entry(self, e: Entry):
            self.detail_icon.setPixmap(self.icon_for(e).pixmap(72, 72))
            self.detail_name.setText(e.name)
            color = SOURCE_COLORS.get(e.source, "#9a9aa2")
            self.detail_badge.setText(SOURCE_LABELS.get(e.source, e.source))
            self.detail_badge.setStyleSheet(
                f"color:{color}; background:rgba(255,255,255,0.06);"
                "border:1px solid rgba(255,255,255,0.08);"
                "border-radius:7px; padding:2px 10px; font-size:11px;")
            self.detail_comment.setText(e.comment or "")
            self.detail_comment.setVisible(bool(e.comment))

            self.vals["package"].setText(e.package or "—")
            self.vals["version"].setText(e.version or "—")
            self.vals["size"].setText(e.size or "—")
            source_text = SOURCE_LABELS.get(e.source, e.source)
            if e.source == "Flatpak" and e.installation:
                source_text += f"（{'系统' if e.installation == 'system' else '用户'}安装）"
            if e.origin:
                source_text += f" · 来源 {e.origin}"
            self.vals["source"].setText(source_text)
            self.vals["command"].setText(e.exec_line or "—")
            self.vals["desktop"].setText(e.desktop_file or "（无）")
            plan = build_uninstall_plan(e)
            self.vals["uninstall"].setText(plan.command_text() or "—")

            if e.source == "Local":
                note = ("这是手动安装 / 其它来源的应用，系统没有它的包记录。"
                        "“移除菜单项”只会删除 .desktop 启动文件，不会删除程序本身。")
            elif e.source == "AppImage":
                note = ("AppImage 是免安装的单文件程序，卸载会删除该文件"
                        "及对应的菜单项（移入回收站）。")
            else:
                note = ""
            self.local_note.setText(note)
            self.local_note.setVisible(bool(note))

            self.open_btn.setEnabled(e.launchable)
            self.copy_btn.setEnabled(bool(e.package))
            if e.source == "Local":
                self.uninstall_btn.setText("移除菜单项")
            elif e.source == "AppImage":
                self.uninstall_btn.setText("删除 AppImage")
            else:
                self.uninstall_btn.setText("卸载")

        # ---------------- 图标 ----------------
        def icon_names(self, e: Entry) -> list[str]:
            """按优先级列出可用于主题图标查找的名称。"""
            names: list[str] = []

            def add(name: str):
                name = (name or "").strip()
                if name and "/" not in name and name not in names:
                    names.append(name)

            add(e.icon)
            if e.desktop_id:
                desktop_base = e.desktop_id[:-8] if e.desktop_id.lower().endswith(
                    ".desktop") else e.desktop_id
                add(desktop_base)
            if e.package and e.source in ("APT", "Snap", "Flatpak", "Local"):
                add(e.package.split(":")[0])
            return names

        def icon_for(self, e: Entry) -> QIcon:
            key = f"{e.icon}|{e.source}|{e.package}|{e.desktop_id}"
            if key in self.icon_cache:
                return self.icon_cache[key]
            icon = QIcon()
            names = self.icon_names(e)
            # 1) 优先从当前图标主题里找（按 Icon= → 桌面文件 ID → 包名 依次尝试），
            #    这样主题里按应用 ID 命名的图标能覆盖 hicolor 里的原始图标。
            theme_name = QIcon.themeName()
            if theme_name and not (e.icon and os.path.isabs(e.icon)):
                for name in names:
                    path = find_theme_icon(name, theme_name)
                    if path is None:
                        continue
                    themed = QIcon(str(path))
                    if not themed.isNull():
                        icon = themed
                        break
            # 2) 再走 Qt 主题查找与通用文件回退（含 hicolor / pixmaps）。
            if icon.isNull():
                for name in names:
                    icon = resolve_icon(name)
                    if not icon.isNull():
                        break
            if icon.isNull() and e.source == "Flatpak" and e.package:
                icon = resolve_icon(e.package)
            if icon.isNull():
                icon = QIcon.fromTheme("application-x-executable")
            if icon.isNull():
                pm = QPixmap(48, 48)
                pm.fill(QColor("#3a3a42"))
                icon = QIcon(pm)
            self.icon_cache[key] = icon
            return icon

        # ---------------- 操作 ----------------
        def open_app(self):
            if not self.current:
                return
            e = self.current
            ok = False
            if e.desktop_id:
                ok = QProcess.startDetached("/usr/bin/gtk-launch",
                                            [e.desktop_id])
            if not ok and e.desktop_file:
                ok = QProcess.startDetached("/usr/bin/gio",
                                            ["launch", e.desktop_file])
            if not ok:
                QMessageBox.warning(self, "无法启动",
                                    "找不到可用的启动方式。")

        def copy_package(self):
            if self.current and self.current.package:
                QApplication.clipboard().setText(self.current.package)
                self.copy_btn.setText("已复制")
                QTimer.singleShot(1200,
                                  lambda: self.copy_btn.setText("复制包名"))

        def uninstall(self):
            if not self.current:
                return
            entry = self.current
            dialog = UninstallDialog(entry, self)
            accepted = dialog.exec()
            if accepted:
                self.refresh()

        # ---------------- 本地 deb 安装 ----------------
        def choose_deb(self):
            start_dir = HOME / "Downloads"
            if not start_dir.is_dir():
                start_dir = HOME
            paths, _ = QFileDialog.getOpenFileNames(
                self, "选择本地 .deb 软件包", str(start_dir),
                "Debian 软件包 (*.deb);;所有文件 (*)")
            if paths:
                self.install_deb_paths(paths)

        def dragEnterEvent(self, event):
            mime = event.mimeData()
            if mime.hasUrls() and any(
                    u.isLocalFile() and u.toLocalFile().lower().endswith(".deb")
                    for u in mime.urls()):
                event.acceptProposedAction()
            else:
                event.ignore()

        def dropEvent(self, event):
            paths = [
                u.toLocalFile() for u in event.mimeData().urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".deb")
            ]
            if paths:
                event.acceptProposedAction()
                QTimer.singleShot(
                    0, lambda files=paths: self.install_deb_paths(files))

        def install_deb_paths(self, paths):
            queue = [os.path.abspath(os.path.expanduser(p))
                     for p in paths if p]
            if not queue:
                return
            path, rest = queue[0], queue[1:]
            if not os.path.isfile(path):
                QMessageBox.warning(
                    self, "找不到文件", f"文件不存在：\n{path}")
            else:
                dialog = InstallDialog(path, self)
                if dialog.exec() and dialog.success:
                    self.refresh()
                    self.focus_package(dialog.info.package)
            if rest:
                QTimer.singleShot(
                    0, lambda remaining=rest: self.install_deb_paths(remaining))

        def focus_package(self, package: str):
            if not package:
                return
            base = package.split(":")[0]
            target = next(
                (e for e in self.entries
                 if e.package and (e.package == package
                                   or e.package.split(":")[0] == base)),
                None,
            )
            if target is None:
                QMessageBox.information(
                    self, "安装完成",
                    f"软件包 {package} 已安装。\n"
                    "它没有桌面菜单入口（可能是命令行工具或服务），"
                    "因此不会显示在应用列表中。")
                return
            if self.search.text():
                self.search.clear()
            if self.source_filter.currentIndex() != 0:
                self.source_filter.setCurrentIndex(0)
            self.apply_filter(select_first=False)
            for i in range(self.listw.count()):
                item = self.listw.item(i)
                entry = item.data(Qt.ItemDataRole.UserRole)
                if entry is not None and entry.key == target.key:
                    self.listw.setCurrentRow(i)
                    self.listw.scrollToItem(item)
                    break

    def resolve_icon(name: str) -> QIcon:
        if not name:
            return QIcon()
        if os.path.isabs(name):
            icon = QIcon(name)
            return icon if not icon.isNull() else QIcon()
        icon = QIcon.fromTheme(name)
        if not icon.isNull():
            return icon
        if "/" in name:
            return QIcon()
        roots = [
            HOME / ".local/share/icons",
            Path("/usr/share/icons"),
            Path("/usr/local/share/icons"),
            Path("/var/lib/flatpak/exports/share/icons"),
            HOME / ".local/share/flatpak/exports/share/icons",
            Path("/var/lib/snapd/desktop/icons"),
            Path("/usr/share/pixmaps"),
        ]
        patterns = (
            f"*/apps/{name}.png", f"*/apps/{name}.svg", f"*/apps/{name}.xpm",
            f"*/*/apps/{name}.png", f"*/*/apps/{name}.svg",
            f"*/*/*/apps/{name}.png", f"*/*/*/apps/{name}.svg",
            f"{name}.png", f"{name}.svg", f"{name}.xpm",
        )
        for root in roots:
            if not root.is_dir():
                continue
            for pat in patterns:
                try:
                    for hit in root.glob(pat):
                        icon = QIcon(str(hit))
                        if not icon.isNull():
                            return icon
                except OSError:
                    continue
        return QIcon()

    def load_app_icon(size: int) -> QIcon:
        candidates = [
            Path(__file__).resolve().parent / "assets" / "appcenter.svg",
            Path(__file__).resolve().parent / "assets" / "appcenter.png",
        ]
        for c in candidates:
            if c.exists():
                icon = QIcon(str(c))
                if not icon.isNull():
                    return icon
        return QIcon.fromTheme("system-software-install")

    # ---------------- 应用初始化 ----------------
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_TITLE)
    app.setDesktopFileName(APP_ID)
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#1e1e22"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f0f0f2"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#26262c"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#2a2a31"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f0f0f2"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#2c2c33"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f0f0f2"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#3daee9"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#2c2c33"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f0f0f2"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7e7e88"))
    app.setPalette(palette)

    app.setStyleSheet("""
        QWidget { font-size: 13px; }
        QMainWindow, QDialog { background: #1e1e22; }
        QLineEdit, QComboBox, QPlainTextEdit {
            background: #2a2a31; border: 1px solid #3a3a43;
            border-radius: 8px; padding: 6px 10px;
            selection-background-color: #3daee9;
        }
        QLineEdit:focus, QComboBox:focus { border: 1px solid #3daee9; }
        QComboBox::drop-down { border: none; width: 22px; }
        QComboBox QAbstractItemView {
            background: #2a2a31; border: 1px solid #3a3a43;
            selection-background-color: #2b4b66; outline: 0;
        }
        QPushButton {
            background: #2c2c33; border: 1px solid #3a3a43;
            border-radius: 8px; padding: 7px 16px;
        }
        QPushButton:hover { background: #35353e; }
        QPushButton:disabled { color: #6c6c75; }
        QPushButton#primary {
            background: #1f4e79; border-color: #2b6cb0; color: #e6f2ff;
        }
        QPushButton#primary:hover { background: #255d90; }
        QPushButton#danger {
            background: #5a2b2b; border-color: #7a3a3a; color: #ffb3b3;
        }
        QPushButton#danger:hover { background: #6d3434; }
        QListWidget {
            background: #232328; border: 1px solid #303038;
            border-radius: 10px; outline: 0;
        }
        QFrame#card {
            background: #26262c; border: 1px solid #303038;
            border-radius: 10px;
        }
        QScrollBar:vertical { background: transparent; width: 10px; }
        QScrollBar::handle:vertical {
            background: #44444e; border-radius: 5px; min-height: 28px;
        }
        QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
        QToolTip {
            background: #2c2c33; color: #f0f0f2;
            border: 1px solid #3a3a43; padding: 4px;
        }
    """)

    window = MainWindow()
    window.show()
    deb_args = collect_deb_arguments(sys.argv[1:])
    if deb_args:
        QTimer.singleShot(0, lambda: window.install_deb_paths(deb_args))
    return app.exec()


if __name__ == "__main__":
    if "--version" in sys.argv:
        print(f"KOS App Center {__version__}")
        sys.exit(0)
    if "--scan-json" in sys.argv:
        data = [e.to_dict() for e in scan_apps()]
        print(json.dumps(data, ensure_ascii=False, indent=1))
        sys.exit(0)
    if "--check-deb" in sys.argv:
        idx = sys.argv.index("--check-deb")
        if idx + 1 >= len(sys.argv):
            print("用法：appcenter.py --check-deb <文件.deb>", file=sys.stderr)
            sys.exit(64)
        info = inspect_deb(sys.argv[idx + 1])
        if info.error:
            print(json.dumps({"ok": False, "error": info.error},
                             ensure_ascii=False, indent=1))
            sys.exit(2)
        sim = simulate_install(info.path)
        payload = {
            "ok": sim.ok,
            "package": {
                "path": info.path,
                "name": info.package,
                "version": info.version,
                "architecture": info.architecture,
                "installed_kb": info.installed_kb,
                "summary": info.summary(),
                "depends": info.depends,
            },
            "simulation": {
                "ok": sim.ok,
                "to_install": sim.installs,
                "to_upgrade": sim.upgrades,
                "to_remove": sim.removals,
                "errors": sim.errors,
                "details": sim.details,
            },
            "command": format_command(build_install_command(info.path)),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        sys.exit(0 if sim.ok else 2)
    sys.exit(main())
