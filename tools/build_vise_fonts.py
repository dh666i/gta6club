"""VISE 0.5.0 font support for ViceNet. Apply to the matching unpacked VISE source."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED
import difflib
import json
import sys


ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'runtime/Extensions/vise'
TAG='VISE-64e08a19a3322dfa526a4c59d3ff502d7c775131'
CPP='core/src/dx12_imgui_overlay.cpp'
HEADER='core/include/vise/dx12_imgui_overlay.hpp'
TEST='hosts/test-host/dx12_imgui_overlay_tests.cpp'


def change(path,s):
    def replace(before,after,count=1):
        nonlocal s
        if s.count(before)!=count:
            raise ValueError((path,before,s.count(before)))
        s=s.replace(before,after)
    if path==HEADER:
        replace('void* find_custom_font(uint32_t font_id);','void* find_custom_font(uint32_t font_id, float* render_size = nullptr);')
        replace('struct FontEntry {','struct FontEntry {\n        bool club_cjk = false;')
    if path==CPP:
        replace('    fonts_.push_back(std::move(entry));\n    fonts_dirty_ = true;', '''    entry.club_cjk = relative_path == "vicenet_fonts/vicenet.ttf";
    // Allocate the Chinese glyphs once. Additional HUD sizes use the same atlas.
    if (entry.club_cjk) {
        for (const auto& prev : fonts_) {
            if (prev.club_cjk && prev.canonical_utf8 == key && prev.loaded) {
                entry.font_ptr = prev.font_ptr;
                entry.loaded = true;
                break;
            }
        }
    }
    if (!entry.loaded) fonts_dirty_ = true;
    fonts_.push_back(std::move(entry));''')
        replace('void* Dx12ImGuiOverlay::find_custom_font(uint32_t font_id)',
                'void* Dx12ImGuiOverlay::find_custom_font(uint32_t font_id, float* render_size)')
        replace('        if (entry.handle == font_id)\n            return entry.font_ptr;', '''        if (entry.handle == font_id) {
            if (render_size) *render_size = entry.size_px;
            return entry.font_ptr;
        }''')
        replace('        ImFont* font = static_cast<ImFont*>(find_custom_font(font_id));',
                '        float render_size = 0.0f;\n        ImFont* font = static_cast<ImFont*>(find_custom_font(font_id, &render_size));',2)
        replace('size = font->CalcTextSizeA(font->FontSize, FLT_MAX, 0.0f, text);',
                'size = font->CalcTextSizeA(render_size, FLT_MAX, 0.0f, text);')
        replace('draw_list->AddText(font, font->FontSize, ImVec2(x, y), color, text);',
                'draw_list->AddText(font, render_size, ImVec2(x, y), color, text);')
        replace('            std::ifstream file(std::filesystem::path(', '''            if (entry.club_cjk) {
                for (const auto& prev : fonts_) {
                    if (&prev == &entry) break;
                    if (prev.club_cjk && prev.canonical_utf8 == entry.canonical_utf8 && prev.loaded) {
                        entry.font_ptr = prev.font_ptr;
                        entry.loaded = true;
                        entry.failed = false;
                        break;
                    }
                }
                if (entry.loaded) continue;
            }
            std::ifstream file(std::filesystem::path(''')
        replace('io.Fonts->AddFontFromMemoryTTF(owned, font_bytes, entry.size_px, &font_config);',
                'io.Fonts->AddFontFromMemoryTTF(owned, font_bytes, entry.club_cjk ? 30.0f : entry.size_px, &font_config);')
        replace('            font_config.RasterizerDensity = entry.rasterizer_density;', '''            font_config.RasterizerDensity = entry.rasterizer_density;
            if (entry.club_cjk) {
                static const ImWchar chinese[] = { 0x20,0xff,0x2000,0x206f,0x2190,0x21ff,
                    0x3000,0x303f,0x4e00,0x9fff,0xff01,0xffef,0 };
                font_config.OversampleH = font_config.OversampleV = 1;
                font_config.RasterizerDensity = 1.0f;
                font_config.GlyphRanges = chinese;
            }''')
    if path==TEST:
        replace('    bool font_available = false;','    bool font_available = false;\n    bool club_cjk_ready = false;')
        replace('    overlay.set_asset_root(asset_root);','''    std::filesystem::create_directories(asset_root / "vicenet_fonts");
    std::filesystem::copy_file("club-font-fixture.ttf", asset_root / "vicenet_fonts" / "vicenet.ttf");
    overlay.set_asset_root(asset_root);''')
        replace('        if (state.font_available) {','''        const auto zh = overlay.load_font("vicenet_fonts/vicenet.ttf", 16);
        const auto big = overlay.load_font("vicenet_fonts/vicenet.ttf", 32);
        if (state.cpp_render_callbacks >= 2u && overlay.push_font(zh)) {
            auto* f = ImGui::GetFont();
            float small_w=0, big_w=0, h=0;
            overlay.measure_text("你好，朋友", zh, &small_w, &h);
            overlay.measure_text("你好，朋友", big, &big_w, &h);
            overlay.draw_text_ex(10,115,"你好，朋友",1,1,1,1,big);
            const auto late = overlay.load_font("vicenet_fonts/vicenet.ttf", 20);
            float late_w=0;
            overlay.measure_text("你好，朋友", late, &late_w, &h);
            bool glyphs=true;
            for (wchar_t c : std::wstring(L"你好，朋友发送短信对话设置"))
                glyphs = glyphs && f->FindGlyphNoFallback(static_cast<ImWchar>(c)) != nullptr;
            state.club_cjk_ready = glyphs && big_w > late_w && late_w > small_w && small_w > 0;
            std::printf("Chinese glyphs %d sizes %.1f %.1f %.1f atlas %d x %d\\n", glyphs, small_w,late_w,big_w,
                        ImGui::GetIO().Fonts->TexWidth, ImGui::GetIO().Fonts->TexHeight);
            overlay.pop_font();
        }
        if (state.font_available) {''')
        replace('        if (state.font_available &&\n            (state.font_push_frame2', '''        if (!state.club_cjk_ready) return fail("Chinese font is not ready");
        if (state.font_available &&
            (state.font_push_frame2''')
    return s


def prepare(folder):
    archive=folder/'vise-src.zip'
    if sha256(archive.read_bytes()).hexdigest()!='cc5b2456e87771fde37e78a92ffc5c9d6b092ef6fb034a3ff18c9d09e138f662':
        raise ValueError('Unexpected VISE version')
    patch=''
    with ZipFile(archive) as z:
        for path in (CPP,HEADER,TEST):
            original=z.read(TAG+'/'+path).decode('utf8')
            data=change(path,original)
            target=folder/TAG/path
            if target.read_text('utf8') not in (original,data):
                raise ValueError('Unexpected modifications to '+path)
            target.write_bytes(data.encode())
            if path!=TEST:
                patch += ''.join(difflib.unified_diff(original.splitlines(True),data.splitlines(True),'a/'+path,'b/'+path))
    (folder/'overlay.patch').write_bytes(patch.encode())


def pack(folder):
    orig=ROOT/'releases/cnb/components/VISE-v0.5.0-club-r2.zip'
    if sha256(orig.read_bytes()).hexdigest()!='f9856368754dd17ef57900c3e7cb37105654899f3d740a7fd4acad7ff2027a58':
        raise ValueError('Unexpected base archive')
    for package,name in [(orig,'shared.zip'),(BASE/'source.zip','source.zip')]:
        with ZipFile(package) as z:
            files={key:z.read(key) for key in z.namelist()}
        if name=='shared.zip':
            files['vise_core.dll']=(folder/'build/core/vise_core.dll').read_bytes()
        else:
            before=files['vise/club.patch'].split(b'--- a/core/src/dx12_imgui_overlay.cpp\n')[0]
            files['vise/club.patch']=before.rstrip(b'\n')+b'\n'+(folder/'overlay.patch').read_bytes()
            note=b'Club r3: shared Chinese glyphs for ViceNet phone and HUD. Build vise_core_dll as well as vise_menu_asi.\n'
            if note not in files['NOTICE.txt']:
                files['NOTICE.txt']+=note
        buf=BytesIO()
        with ZipFile(buf,'w') as z:
            for key,data in files.items():
                z.writestr(ZipInfo(key),data,ZIP_DEFLATED,9)
        data=buf.getvalue()
        (BASE/name).write_bytes(data)
        print(name,len(data),sha256(data).hexdigest())
        if name=='shared.zip':
            inventory={k:sha256(v).hexdigest() for k,v in files.items()}
            print('inventory',sha256(json.dumps(inventory,sort_keys=True,separators=(',',':')).encode()).hexdigest())


if __name__ == '__main__':
    {'prepare':prepare,'pack':pack}[sys.argv[1]](Path(sys.argv[2]))
