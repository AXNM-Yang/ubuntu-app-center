#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# 安装“应用中心”到当前用户的应用程序菜单，并把 .deb 文件关联到应用中心。
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"

cat > "$APPS/org.kos.appcenter.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=应用中心
Name[zh_CN]=应用中心
GenericName=软件管理器
GenericName[zh_CN]=软件管理器
Comment=安装本地 deb，统一管理 APT / Snap / Flatpak / AppImage 应用
Comment[zh_CN]=安装本地 deb，统一管理 APT / Snap / Flatpak / AppImage 应用
Exec=/bin/python3 "$DIR/appcenter.py" %U
Icon=$DIR/assets/appcenter.svg
Terminal=false
Categories=System;PackageManager;
MimeType=application/vnd.debian.binary-package;
Keywords=软件;应用;安装;卸载;包;包名;deb;app;install;uninstall;package;manager;
StartupNotify=true
StartupWMClass=org.kos.appcenter
EOF

update-desktop-database "$APPS" 2>/dev/null || true
echo "已安装：$APPS/org.kos.appcenter.desktop"

if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default org.kos.appcenter.desktop application/vnd.debian.binary-package 2>/dev/null || true
    echo "已将 .deb 文件的默认打开方式设为“应用中心”。"
    echo "如需还原为 GNOME 软件：xdg-mime default gnome-software-local-file-packagekit.desktop application/vnd.debian.binary-package"
fi
echo "现在可以从应用程序菜单打开“应用中心”，或直接双击 .deb 文件安装。"
