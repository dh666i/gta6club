"""Build the Club key-aware NetEase Radio ASI with an x64 MSVC developer shell."""
import hashlib
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/VideoStarVox/gtavi-netease-radio/tree/v0.1.0"
MENU = r"""
// Checked once per launch. ViceHook can deliver keyboard messages on another thread.
static std::atomic<DWORD> clubMenu{VK_F5};
static std::string clubLabel("F5");
static void clubMenuKey() {
    char data[16] = {};
    DWORD size = GetEnvironmentVariableA("GTA6CLUB_RADIO_KEY", data, sizeof data);
    if (size == 0 || size >= sizeof data) return;
    const int key = atoi(data);
    switch (key) {
        case VK_PRIOR: clubLabel="PageUp"; break;
        case VK_NEXT: clubLabel="PageDown"; break;
        case VK_END: clubLabel="End"; break;
        case VK_SCROLL: clubLabel="Scroll Lock"; break;
        case VK_PAUSE: clubLabel="Pause"; break;
        case VK_DELETE: clubLabel="Delete"; break;
        default:
            if(key < VK_F1 || key > VK_F12) return;
            clubLabel="F" + std::to_string(key - VK_F1 + 1);
    }
    clubMenu.store(key);
}
"""


def main(folder, destination):
    src = folder / "src"
    text = (src / "standalone_asi.cpp").read_text(encoding="utf8")
    edits = [
        ("HMODULE g_hModule = nullptr;", "HMODULE g_hModule = nullptr;\n" + MENU),
        ("key == VK_F5", "key == clubMenu.load()"),
        ("void scriptMain() {", "void scriptMain() {\n    clubMenuKey();"),
        ('"按 F5 打开网页扫码登录"', '("按 " + clubLabel + " 打开网页扫码登录")'),
        ('textPx("F5 关闭",', 'textPx((clubLabel + " 关闭").c_str(),'),
        ('按 F5 打开菜单，网页控制台 http://127.0.0.1:%d）", port);',
         '按 %s 打开菜单，网页控制台 http://127.0.0.1:%d）", clubLabel.c_str(), port);'),
    ]
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError("Unsupported source at " + old)
        text = text.replace(old, new)
    build = folder / "club-build"
    build.mkdir(exist_ok=True)
    (build / "radio_club.cpp").write_text(text, encoding="utf8")
    sdk = folder / "sdk/vicehook"
    subprocess.run(["lib", "/nologo", "/machine:x64", "/def:" + str(sdk / "ViceHook.def"),
                    "/out:ViceHook.lib"], cwd=build, check=True)
    # MSVC 19.44 limits individual string literals. Adjacent literals are concatenated by C++.
    header = (src / "web_ui.h").read_text(encoding="utf8")
    left, html = header.split('R"HTML(', 1)
    html, right = html.split(')HTML"', 1)
    split = ' '.join('R"HTML(' + html[i:i+3600] + ')HTML"' for i in range(0, len(html), 3600))
    (build / "web_ui.h").write_text(left + split + right, encoding="utf8")
    (build / "web_server.cpp").write_bytes((src / "web_server.cpp").read_bytes())
    sources = [str(src / (n + ".cpp")) for n in ("netease_api", "audio_player", "radio_engine", "qrcodegen")]
    sources.append("web_server.cpp")
    subprocess.run(["cl", "/nologo", "/utf-8", "/O2", "/EHsc", "/std:c++17", "/MT", "/LD", "/MP",
                    "/I" + str(src), "/I" + str(sdk / "inc"), "/I" + str(folder / "sdk/include"),
                    "radio_club.cpp", *sources, "/link", "/Brepro", "/out:NetEaseRadio.asi", "ViceHook.lib",
                    "user32.lib", "shell32.lib", "ole32.lib", "oleaut32.lib", "uuid.lib", "winhttp.lib",
                    "ws2_32.lib", "mfplay.lib", "windowscodecs.lib"], cwd=build, check=True)
    original = ROOT / "releases/cnb/components/NetEaseRadio-v0.1.0-Windows-x64.zip"
    assert hashlib.sha256(original.read_bytes()).hexdigest() == "6bcc60929f5af338a585fba3a3819d9dbcd7c74513fc2f2f2bd4bf3d6377ad65"
    changed = (build / "NetEaseRadio.asi").read_bytes()
    with ZipFile(original) as base, ZipFile(destination, "w") as archive:
        for item in base.infolist():
            if item.is_dir():
                continue
            data = changed if item.filename.endswith("/NetEaseRadio.asi") else base.read(item)
            archive.writestr(ZipInfo(item.filename), data, ZIP_DEFLATED, 9)
            print(item.filename, len(data), hashlib.sha256(data).hexdigest())
    print(destination.name, destination.stat().st_size, hashlib.sha256(destination.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
