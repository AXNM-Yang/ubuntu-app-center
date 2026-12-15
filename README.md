# 应用中心 · KOS App Center

[English](README.en.md) | 简体中文

> 只知道中文名，也能找到软件的真实包名和安装来源，并完成卸载。

![应用中心截图](docs/screenshot.png)

![License](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)
![Qt](https://img.shields.io/badge/Qt-PyQt6-41cd52.svg)

---

## 为什么做这个

在 Ubuntu / KDE 上，用 `.deb`、Snap、Flatpak、AppImage、tar.gz 安装的软件越来越多，但系统里没有一个统一的界面能做到：

- 输入应用菜单里的**中文名**（例如「微信」「QQ」）就能搜到；
- 自动反查出它到底是 **deb 包 / Snap / Flatpak / AppImage / 本地安装**；
- 显示**真实包名 / 应用 ID**；
- 按正确的包管理器方式卸载，并清理残留菜单项。

Synaptic 能查 deb 包，但不能按中文菜单名反查；GNOME Software / Discover 依赖 AppStream 元数据，仓库外的本地 deb（微信、QQ 等）根本不会出现。

这个工具用 `.desktop` 菜单文件作为入口，反向解析安装来源，因此不需要给任何软件打 AppStream 补丁。

## 功能

- **安装本地 `.deb`**：选择、拖入或直接双击 `.deb` 文件，先展示包名 / 版本 / 架构 / 简介，并用 `apt-get -s` 只读模拟依赖；确认后才通过 `pkexec` 安装，缺失依赖自动从已配置的软件源补齐。安装成功后会检查包内 `.desktop` 的 `Icon=` 能否直接命中当前主题图标；如果主题按桌面入口 ID / 包名命名，会自动在用户目录生成只改 `Icon=` 的覆盖入口，让系统 Dock 与启动器也直接显示主题图标。
- **中文名搜索**：输入「微信」「QQ」即可，无需知道包名。
- **真实包名反查**：显示包名 / 应用 ID、版本、占用空间。
- **跨包管理器卸载**：
  - APT / deb → `apt purge`（不自动 `autoremove`）
  - Snap → `snap remove`（可选 `--purge` 删除快照）
  - Flatpak → `flatpak uninstall`（区分系统级 / 用户级；可选 `--delete-data` 删除 `~/.var/app` 数据）
  - AppImage → 程序文件 + 符号链接 + 菜单项一起移入回收站
  - 本地安装 / 手动解压 → 移除菜单入口（明确提示不会删除程序文件）
- **清理用户级菜单覆盖**：卸载微信 / QQ 这类软件后，自动移除 `~/.local/share/applications` 下的同名覆盖文件，避免留下打不开的图标。
- 危险操作前展示**将执行的完整命令**，并输出执行日志。
- 需要 root 时通过 `pkexec` 调起系统 polkit 授权窗口。
- 纯 PyQt6 单文件，无额外 Python 依赖。

## 支持的来源与识别方式

| 来源 | 识别依据 |
|---|---|
| APT / deb | `.desktop` 文件或 Exec 目标属于某个 dpkg 包（`dpkg-query -S`） |
| Snap | `/var/lib/snapd/desktop/applications`、`/snap/bin/…`、`snap run` |
| Flatpak | Flatpak 导出的 desktop 文件、`flatpak run <app-id>` |
| AppImage | Exec 指向的文件（含符号链接的真实路径）以 `.AppImage` 结尾 |
| 本地 / 其他 | 以上都不匹配；例如手动解压、tar.gz 安装、Waydroid 应用 |

关键点：像微信、QQ 这类**仓库外的本地 deb**没有 AppStream 元数据，但只要它们安装了 `.desktop` 文件，仍能通过 `dpkg-query -S` 正确反查到 `wechat` / `linuxqq` 并卸载。

## 环境要求

- Linux（开发与测试环境：Ubuntu 26.04 + KDE Plasma 6 + KOS）
- Python 3.9+（实测 Python 3.14）
- PyQt6 6.2+
- 可选：`pkexec` 与 polkit 认证代理（卸载 deb / 安装本地 deb / 系统级 Flatpak / Snap 时需要）
- 可选：`snapd`、`flatpak`、`gio`（`gio` 通常由 glib2 提供）
- 安装本地 `.deb` 需要系统自带的 `dpkg-deb` 与 `apt-get`（Debian / Ubuntu 默认已有）；注册 `.deb` 默认打开方式需要 `xdg-mime`

Ubuntu / Debian 安装 PyQt6：

```bash
sudo apt install python3-pyqt6
```

或者使用 pip：

```bash
python3 -m pip install -r requirements.txt
```

## 运行

```bash
git clone <your-repo-url> kos-app-center
cd kos-app-center
python3 appcenter.py
```

安装到应用菜单（只写入当前用户的 `~/.local/share/applications`，不需要 root）：

```bash
./install.sh
```

之后在菜单里搜索「应用中心」即可。

### 构建并发布 `.deb`

仓库提供 Debian 打包配置，可在 Debian / Ubuntu 系统上构建架构无关的 `.deb`：

```bash
sudo apt install build-essential debhelper dpkg-dev
dpkg-buildpackage -b -us -uc
```

成功后，`.deb` 会生成在项目目录的上一级，例如
`../kos-app-center_1.1.2-1_all.deb`。可将此文件作为 GitHub Release 附件上传。
用户下载后可通过 `sudo apt install ./kos-app-center_1.1.2-1_all.deb` 安装，
APT 会从已配置的软件源安装依赖。GitHub Release 是文件下载，不会自动提供
APT 软件源或后续更新。

每次发布新版本前，请同步更新 `appcenter.py` 中的应用版本和
`debian/changelog` 中的 Debian 包版本，并在目标 Ubuntu / Debian 版本上
构建、安装和启动验证。

## 使用

1. 在搜索框输入中文名、英文名或包名，例如：`微信`、`wechat`、`linuxqq`、`org.nextks`。
2. 左侧选择应用，右侧查看包名、版本、来源、启动命令和桌面文件。
3. **安装本地 deb**：点击右上角「安装本地包…」选择 `.deb`，或把 `.deb` 拖进窗口，或直接双击 `.deb` 文件（安装脚本会把默认打开方式设为应用中心）。确认窗口会显示软件包信息、依赖模拟结果（将新增 / 升级 / 移除哪些包）和将执行的完整命令；依赖不满足时无法点击「开始安装」。
4. 点击「卸载」：确认窗口会列出完整命令；输入密码或取消授权都不会影响系统。
5. 本地安装 / AppImage 应用会在按钮和提示中明确区分「删除程序」与「只移除菜单项」。

## 安全设计

- 扫描与安装前的元数据读取、依赖模拟都是**只读**的，不会修改系统。
- 卸载 / 安装前一定展示完整命令，必须手动确认；依赖模拟不通过时禁止安装。
- 本地 deb 使用 `apt-get install -y <绝对路径.deb>` 安装（自动补齐已配置源里的依赖），不会退化为 `dpkg -i`；并以 `--force-confdef --force-confold` 保留已修改的旧配置文件。
- APT 使用 `apt-get purge -y <包名>`，**不会**自动执行 `autoremove`，避免连带删除你没有预期的包。
- 包名 / Snap 名称 / Flatpak 应用 ID 在拼接命令前做格式校验，命令通过参数数组传给 `QProcess`，不经过 shell。
- 家目录中的文件用 `gio trash` 移入回收站；系统目录中的文件才会用 `pkexec rm`。
- 系统文件先处理、家目录文件后处理；授权被取消时不会出现「家目录已删、系统文件还在」的半完成状态。
- 本地安装应用的「移除菜单项」只删除 `.desktop` 入口，不会删除程序文件。
- 注意：本地 deb 自带安装脚本，会以 root 身份执行，请只安装来源可信的包；界面会在确认前提示这一点。

## 已知边界

- 只列出**有 `.desktop` 菜单入口**的应用。纯命令行工具、没有菜单项的服务不会出现；通过本工具安装的这类包会在完成后提示已安装但不出现在列表中。
- 没有 `.desktop` 的仓库外 deb 无法从菜单反查；可先用 `dpkg -S` / Synaptic 找到包名。
- 本地安装应用（tar.gz、手动解压）没有统一的卸载协议，本工具只负责清理菜单入口。
- 卸载 Flatpak 系统级应用需要 polkit 授权；用户级不需要。
- 这不是应用商店，不能搜索仓库并安装新软件，只管理**已安装**应用和**本地 `.deb` 文件**；安装时依赖必须能从已配置的软件源获得。
- 安装时如果同名包已安装更高版本，或 deb 架构不匹配，`apt-get` 会拒绝并展示日志，本工具不做强制降级。
- 界面是 Qt/Fusion 风格，不是 Kirigami QML 原生。

## 项目结构

```
kos-app-center/
├── appcenter.py          # 主程序（扫描器 + GUI）
├── assets/appcenter.svg  # 图标
├── docs/screenshot.png   # 截图
├── install.sh            # 安装菜单入口
├── README.md             # 中文说明
├── README.en.md          # English README
├── requirements.txt      # PyQt6
├── CHANGELOG.md
├── LICENSE               # GPL-3.0
└── .gitignore
```

## 开发与调试

只输出扫描结果（JSON），不启动界面、不修改系统：

```bash
python3 appcenter.py --scan-json
```

只读检查一个本地 `.deb`（元数据 + 依赖模拟 + 将执行的命令，输出 JSON；依赖不满足时退出码为 2）：

```bash
python3 appcenter.py --check-deb ~/Downloads/example.deb
```

打印搜索/过滤调试信息：

```bash
APPCENTER_DEBUG=1 python3 appcenter.py
```

语法检查：

```bash
python3 -m py_compile appcenter.py
```

## 许可证

本项目以 **GPL-3.0-or-later** 发布，见 [LICENSE](LICENSE)。

采用 GPL 的原因是程序使用 **PyQt6**，而 PyQt6 本身采用 GPL v3 / 商业双许可。如果你希望在非 GPL 项目中使用，需要改用 PySide6（LGPL）或购买 PyQt 商业许可。

本项目是独立开发的工具，与 KOS / NextKDE / KDE 项目没有官方隶属关系。
