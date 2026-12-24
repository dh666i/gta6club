# 维护自己的 GTA 6 Club 分支

[项目首页](../README.md) · [第三方内容](../THIRD_PARTY.md)

## 1. 取得副本

在 GitHub 点 **Fork**，然后克隆自己的仓库。若只想本机修改，直接克隆原仓库即可。建议先保持原版本号跑通一次构建。使用临时 Windows 账户验证程序可以隔离原来的玩家资料。

```powershell
.\build-community.ps1
$py = ".\.venv\Scripts\python.exe"
& $py tools/fork_catalog.py
& $py tools/run_tests.py
```

入口脚本会先生成封面，编译 C++ 键鼠适配器并运行原生测试，再构建键帽库、运行 Python 测试，最后打包。若刚克隆就单独运行测试，所需的图标、适配器和运行库还没有生成。

### 依赖与离线构建

- [requirements-build.txt](../requirements-build.txt) 固定了主要 Python 构建工具。用 `.\build-community.ps1 -Python 'C:\Python39\python.exe'` 指定用于创建虚拟环境的解释器。若已自行安装依赖，可加 `-UseCurrentPython`。
- [build-assets.json](../build-assets.json) 给出外部包的文件名、下载地址、字节数、SHA-256 和实际取用的成员。下载失败时，可从相应上游取得相同文件，按清单中的包名放入 `.cache\club`，或用 `-Cache` 指定目录。脚本会重新核对它们。若本地已有改动会停止，请先备份并移走相应文件。
- 在已准备好 Python 环境和缓存的机器上，执行 `.\build-community.ps1 -Offline`。跨电脑构建还需另行准备 Python 依赖及系统工具链。请勿复制另一台电脑的 `.venv`。
- 生成的 `launcher/_native_hashes.py` 只记录刚编译出的适配器哈希，按构建生成。图标及海岸背景由 [community_art.py](../tools/community_art.py) 生成。定制时请修改生成器，备份并移走旧生成文件后再构建。
- 依赖旧扩展实物的测试会在文件缺失时明确跳过。包括历史 VI:MP 联机包、Mandy Love、Florinida、ViceTrack、VISE、Patrol 及 ViceNet 的安装和迁移测试。可用已有的匹配版本在本地补测，不要向仓库提交这些文件。运行 `& $py -m unittest discover -v -s tests` 可以逐项查看跳过原因。

## 2. 调整代码和版本号

- [bridge.py](../bridge.py) 连接前端与本地服务，[launcher](../launcher) 负责设置、启动、下载和诊断。新页面脚本和样式需要登记在 [UI_FILES](../tools/make_distribution.py) 并从 [index.html](../ui/index.html) 引用。静态资源还要检查 [PackedInterface.cs](../desktop/PackedInterface.cs) 的路径与类型。
- 每次发版同步修改 [launcher/__init__.py](../launcher/__init__.py)、[Host.cs](../desktop/Host.cs)、[app.manifest](../desktop/app.manifest)、[index.html](../ui/index.html)，在 [release-notes.js](../ui/release-notes.js) 顶部补上变更。应用版本用三段数字，Windows 文件版本再加一段 `.0`。
- 旧版 [make_single.py](../tools/make_single.py)、[stage_release.py](../tools/stage_release.py) 和各平台上传工具保留供参考，原版完整分发依赖额外的旧资源。GitHub 社区构建入口是 [build-community.ps1](../build-community.ps1) 与 [pack_community.py](../tools/pack_community.py)。

## 3. 独立维护组件

本地开发可以一直使用仓库内已有的公开验签信息。只有要自己签发清单时才需要独立的 Ed25519 密钥。先确保工作区干净并备份。下面的第二条命令会修改分支的公钥、四份清单及两份内置副本。新密钥应保存在仓库外，限制访问，另做安全备份。

```powershell
$key = Join-Path $HOME '.gta6club-fork\components-ed25519.key'
& $py tools/fork_catalog.py --fork-key $key
& $py tools/fork_catalog.py
```

首次运行时会创建密钥文件。如果指定了已有的密钥，会使用该文件。后续更新清单继续使用同一把私钥。只提交变更后的公钥和已签名文件，切勿提交密钥或发布令牌。新的客户端会验证分支自己的签名，原版玩家不会自动转到你的更新源。

| 本地文件 | 修改方式 |
| --- | --- |
| `catalog/components-v2.json` | 用 `tools/make_component_catalog.py` 增加内核或运行库，复制到 `launcher/components.json`，核对 `launcher/component-defaults.json` 中的新装默认项 |
| `catalog/club-extensions.json` | 同一工具按输出文件名处理 GHST、Worldsmith、XeSS-CUDA，完成后同步到 `launcher/club-extensions.json` |
| `catalog/club-story-v2.json` | 用 `tools/check_story_catalog.py` 加载准备好的附件目录，传入 `--document` 和 `--key`。每次增加序号，变更的包使用新文件名与新版本 |
| `catalog/club-picks.json` | 用 `tools/make_picks.py --output catalog/club-picks.json --key $key` 生成精选配置 |

例如，已准备并验证过一个新的 LARP 官方包后，可在仓库根目录运行以下命令。将示例路径和版本改成实际值。通过签名校验只代表清单和附件匹配，仍需验证游戏兼容性。

```powershell
& $py tools/make_component_catalog.py larp v1.4.0 'D:\packages\larp-windows.zip' --channel official --revision 0 --output catalog/components-v2.json --key $key
if ($LASTEXITCODE) { throw 'Catalog update failed' }
Copy-Item -LiteralPath catalog/components-v2.json -Destination launcher/components.json
& $py tools/fork_catalog.py
```

[组件来源](../launcher/component_sources.py) 支持上游查询及本地 `components` 目录。正式分发前需核对每个包的来源、名称、哈希和许可。旧 CNB 站点的支持不能直接移植成 GitHub 附件链接。例如 GitHub 的内核清单由 `components` 发布标签下的 `components.json` 读取，扩展清单从仓库根目录的 `club-extensions.json` 读取。部分精选、联机与固定资源仍需要维护者另行适配来源。检查 [optional_assets.py](../launcher/optional_assets.py)、[visual_packages.py](../launcher/visual_packages.py)、[lan.py](../launcher/lan.py) 以及各模块的 `sole_cnb` 条件。未准备好依赖时不要承诺这些功能可下载。

## 4. 发布自己的启动器更新

默认构建不绑定仓库。需要给自己分支的用户提供 GitHub 更新时，使用自己的 `owner/repo` 重新构建。下面的命令仅在本机准备文件。先确认改动都已提交，当前提交正是编译使用的源码。示例按 v0.8.9 写，发新版时替换实际版本号。

```powershell
$repo = 'your-account/your-fork'
.\build-community.ps1 -GitHub $repo
$dir = 'releases\v0.8.9'
git archive --format=zip --output="$dir\Club-v0.8.9-source.zip" HEAD
& $py tools/make_release_feed.py "$dir\GTA 6 Club v0.8.9.exe" --github $repo --source "$dir\Club-v0.8.9-source.zip" --copy-local
```

在自己的 GitHub Releases 中建立与版本一致的 `v0.8.9` 标签。手动下载的文件名用 `GTA 6 Club v0.8.9.exe`，同时附上相同内容的 `GTA6Club.exe` 更新别名、`release.json` 和完整对应源码。确认所有附件均可匿名下载、校验值与清单一致，再设置为稳定版。若包含修改过的 GPL 组件，也需提供相应源码。只打一个 Git 标签不会产生应用更新。

发布前建议验证首次启动、从上一版升级、保存和还原配置、组件不可用时的错误处理，以及使用自己的游戏和存档副本进行实际测试。请在修改版中注明维护者、变更及日期，保留迟迟和相关贡献者的署名。
