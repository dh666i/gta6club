# GTA 6 Club 

**Windows x64 游戏启动器 · 原作者 迟迟 · 基于 v0.8.9 · [GPL-3.0-only](LICENSE)**

GTA 6 Club 把游戏启动、键鼠映射、画质设置、存档备份、缓存管理和故障诊断集中在一个桌面窗口。这个仓库公开了启动器源码，欢迎有需要的朋友 **Fork 后自行维护和发布**。原作者已停止主动维护，不再提供持续更新、组件托管或技术支持。

> **给玩家**　这里提供源码。GitHub 的「Download ZIP」下载的是开发文件，解压后无法直接启动游戏。旧版用到的 CNB 下载服务可能停止，届时新装内核、缺失组件和在线更新可能不可用。请先备份存档，保留可用的旧程序和已安装组件。详见[玩家说明](docs/PLAYER-GUIDE.md)。

## 在 Windows 上从源码编译

准备 64 位 Python、Visual Studio 2022 Build Tools 的「使用 C++ 的桌面开发」及 Windows SDK、.NET Framework 4.8。运行桌面窗口还需要 Microsoft Edge WebView2 Runtime 和 Visual C++ x64 运行库。验证环境为 Windows x64、CPython 3.9.12 和 MSVC 14.44。

在 PowerShell 中运行以下命令。也可以先[下载源码 ZIP](https://github.com/dh666i/gta6club/archive/refs/heads/main.zip)，解压后在含有 `build-community.ps1` 的目录里运行最后一行。

```powershell
git clone https://github.com/dh666i/gta6club.git
Set-Location gta6club
.\build-community.ps1
```

成功后打开 `releases\v0.8.9\GTA 6 Club v0.8.9.exe`。修改项目版本后，目录和文件名会跟随版本号变化。

脚本会创建 `.venv`、安装 Python 依赖，按[构建清单](build-assets.json)获取 WebView2、ViceHook 和 iroh，核对文件大小及 SHA-256，编译键鼠适配器和桌面程序，执行测试并打包。首次构建这三个外部包合计约 15.8 MiB，Python 依赖另计。**正常构建无需旧版 EXE、CNB 仓库、发布账号或签名私钥**。第一次成功后可用 `.\build-community.ps1 -Offline` 复用本机缓存。

## 想接着开发

| 想做什么 | 从哪里开始 |
| --- | --- |
| 修改窗口、页面和快捷键 | [桌面宿主](desktop/Host.cs)、[页面入口](ui/index.html)、[前端逻辑](ui/app.js) |
| 调整游戏启动、画质和键鼠 | [桌面接口](bridge.py)、[启动器模块](launcher)、[键鼠原生代码](desktop/work-input) |
| 更新内核、扩展和玩法清单 | [签名清单](catalog)、[组件来源](launcher/component_sources.py)、[维护指南](docs/MAINTAINING.md) |
| 运行测试和打包 | [测试](tests)、[构建入口](build-community.ps1)、[单文件打包](tools/pack_community.py) |

社区构建默认不绑定启动器更新仓库。内核、联机包和第三方扩展需另行准备，部分功能需要分支维护者提供兼容的下载源。原版封面、个人收款码和发行凭据不在仓库中。社区构建使用独立图标和 CC0 海岸照片生成封面。查看[复用资源和许可证](THIRD_PARTY.md)。

## 开源许可

Copyright © 2026 迟迟。GTA 6 Club 自有代码使用 [GNU GPL 第 3 版](LICENSE)（`GPL-3.0-only`）。

可以自行修改和使用。分发修改版时须保留版权和许可声明，注明修改及日期，继续使用 GPL 第 3 版。分发二进制时须按该许可向接收者提供完整对应源码，包括构建所需的脚本。只在自己电脑上修改使用无需对外发布。

本项目是独立的社区工具，与 Rockstar Games、Take-Two 及各组件作者没有官方隶属关系。仓库不提供游戏本体或游戏资产。第三方组件、字体、图片和商标保留各自的许可及权利归属。
