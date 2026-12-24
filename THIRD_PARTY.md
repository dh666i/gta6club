# 第三方内容与署名

[GPL-3.0-only](LICENSE) 适用于迟迟发布的 GTA 6 Club 自有代码。第三方内容按各自的许可使用，仓库同时保留了旧版的[组件声明](licenses/INDEX.txt)。其中记载的版本和路径反映当时的发行包，不能据此推断社区构建包含哪些二进制文件。

## 随源码保留的内容

| 内容 | 来源及许可 |
| --- | --- |
| 海岸照片和社区封面底图 | Joe deSousa 的 Miami Sunset，[CC0 1.0](ui/assets/coast.LICENSE.txt)。工具会调色生成封面 |
| Geist 字体、Phosphor 图标 | [SIL OFL](ui/assets/geist.LICENSE.txt)、[MIT](ui/assets/icons.LICENSE.txt) |
| Liquid Glass 渲染器 | [Amir Mushich 的可导出组件](https://amirmushich.com/lab/liquid-glass/)，适配说明见[源码头部](ui/liquid-glass.js)和[署名](licenses/INDEX.txt)。保留原作者权利 |
| iroh 的 Python 绑定 | [n0 及贡献者，MIT](vendor/iroh/LICENSE-MIT)。运行库从 PyPI 的 iroh 1.2.0 Windows x64 wheel 提取 |
| ViceTrack 中文补丁 | [署名](runtime/Larp/licenses/ViceTrack/CREDITS.md)、[许可](runtime/Larp/licenses/ViceTrack/LICENSE)、[字体许可](runtime/Larp/licenses/ViceTrack/FONT-LICENSE.txt) |
| 世界编辑器、图形适配和旧版组件 | [Worldsmith](runtime/Extensions/worldsmith/NOTICE.md)、[各组件许可和声明](licenses)。适配补丁涉及的上游文件沿用原许可 |
| 旧版 LARP、GHST 配置与兼容信息 | [LARP](licenses/LARP-GPL-3.0.txt)、[GHST](licenses/GHST-NOTICE.md)、[中文适配](licenses/GHST-localization-NOTICE.md)。保留配置示例、清单与对应声明 |

## 构建时取得的内容

- [Microsoft WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4370.26) 使用[微软再发行许可](licenses/Microsoft-WebView2.txt)及[第三方声明](licenses/Microsoft-WebView2-NOTICE.txt)。
- [ViceHook 0.3.2](https://github.com/0x000NULL/vicehook/releases/tag/v0.3.2) 的[MIT 许可](licenses/ViceHook-MIT.txt)、[署名](licenses/ViceHook-NOTICE.md)、[NativeDB 的 CC BY 4.0 许可](licenses/ViceHook-NativeDB-CC-BY-4.0.txt)和 [MinHook 声明](licenses/MinHook-BSD.txt)随附。
- [iroh 1.2.0](https://pypi.org/project/iroh/1.2.0/) 的动态库与仓库内的绑定配套。三个外部依赖的来源、提取范围和校验值见 [build-assets.json](build-assets.json)。
- Python 构建环境见 [requirements-build.txt](requirements-build.txt)。仓库保留 [CPython](licenses/Python-LICENSE.txt)、[PyInstaller](licenses/PyInstaller-COPYING.txt)、[PyNaCl](licenses/PyNaCl.txt)、[libsodium](licenses/libsodium.txt)、[CFFI](licenses/CFFI.txt) 和[二维码生成器](licenses/QR-Code-generator-MIT.txt)等声明。

## 另行分发时

游戏、内核、联机包、图形运行库及可选扩展不因启动器开源而自动获得再分发许可。自行打包时请核对所选版本和依赖的许可、署名及源码交付要求。对自己分发的 GPL 组件提供对应源码。第三方服务器、社区链接和历史下载地址随时可能变动。
