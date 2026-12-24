# Asset credits / Créditos dos assets

## Club 简体中文构建

ViceTrack v1.0.1 由 Cristian Schmidt 开发，源码使用 MIT 许可。Club 的中文构建为菜单、通知和成就目录提供简体中文，默认显示自绘的等级标记。Club 默认按 F8，可在菜单左下角改键。玩家可继续使用自己的缩略图。下方保留作者关于原发行版图像的声明。[原项目](https://github.com/alonesch/ViceTrack)

内置中文字体子集使用 SIL Open Font License v1.1，字体署名与许可原文见 `FONT-LICENSE.txt`。

Club 中文修订 r2 为 F8 面板和解锁通知增加逐显示器 DPI 支持，并在实际输出像素上绘制文字与等级标记。构建时在上游提交 `c79149fbb959d1212f31f3174377c96bdf6b1c00` 应用同目录的 `ViceTrack-zh-CN.patch`。发布构建使用 Rust 1.98.1 的 Windows x64 MSVC 工具链，在 PowerShell 中执行以下命令。

```powershell
$env:RUSTFLAGS = '-C link-arg=/Brepro -C debuginfo=0 -C link-arg=/DEBUG:NONE'
cargo build --release --locked
```

- **ViceTrack logo / Logo do ViceTrack** — artwork supplied by the project creator / arte fornecida pelo criador do projeto.
- **Achievement thumbnails / Miniaturas das conquistas** — the 55 images used by the catalog are sourced from the [GTABase achievement guide](https://www.gtabase.com/pt/artigos/gta-6/lista-de-conquistas-e-trofeus-do-gta-6-para-ps5-e-xbox-series-xs). The maintainer confirmed they can be included in the project / as 55 imagens vêm do guia do GTABase, e o mantenedor confirmou que podem ser incluídas no projeto.
- **Screenshots / Prévia do programa** — rendered by ViceTrack with simulated progress / imagens geradas pelo ViceTrack com progresso simulado.
- **Catalog references / Referências do catálogo** — [GTABase](https://www.gtabase.com/pt/artigos/gta-6/lista-de-conquistas-e-trofeus-do-gta-6-para-ps5-e-xbox-series-xs) and [GamesRadar+](https://www.gamesradar.com/games/grand-theft-auto/gta-6-trophy-achievement-list/).

The project's MIT license applies to its original software. Third-party images and trademarks retain their respective rights. / A licença MIT do projeto abrange o software original. Imagens e marcas de terceiros conservam seus respectivos direitos.
