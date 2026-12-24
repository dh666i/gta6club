"""Rebuild the reviewed Leonida Patrol distribution with Simplified Chinese text and matching source."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / 'releases/cnb/components'
OUTPUT = ROOT / 'runtime/Extensions/vise'
TABLE = json.loads(Path(__file__).with_name('patrol_zh.json').read_text('utf-8'))
QUOTED = re.compile(r'"((?:[^"\\\r\n]|\\.)*)"')
FORMAT = re.compile(r'%(?:%|[-+0-9.]*[a-zA-Z])')
RECORD = {'License':'驾照', 'Warrant':'通缉令', 'Priors':'前科', 'Registration':'登记',
          'Insurance':'保险', 'Vehicle':'车辆', 'Frisk':'搜身', 'BAC':'酒精浓度',
          'none':'无', 'NONE':'无', 'nothing':'无'}
STATUS = '({Valid="有效", None="无", Expired="已过期", Suspended="已暂扣"})[r.%s] or r.%s'


def read(name, expected):
    raw = (INPUT / name).read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError('Unexpected input ' + name)
    with ZipFile(BytesIO(raw)) as z:
        return {k:z.read(k) for k in z.namelist()}


def write(name, contents):
    buf = BytesIO()
    with ZipFile(buf, 'w') as archive:
        for key, data in contents.items():
            archive.writestr(ZipInfo(key), data, ZIP_DEFLATED, 9)
    data = buf.getvalue()
    (OUTPUT / name).write_bytes(data)
    print(name, len(data), sha256(data).hexdigest())


def translate(name, data, used):
    code = data.decode('utf-8')
    def label(m):
        key = m[1]
        text = TABLE.get(key)
        if text is None:
            return m[0]
        if FORMAT.findall(text) != FORMAT.findall(key) or re.search(r'["\\\r\n]', text):
            raise ValueError(key)
        used.add(key)
        return '"' + text + '"'
    code = QUOTED.sub(label, code)
    if name.endswith('/leonida_patrol.luau'):
        i = code.index('function V.card_lines(')
        j = code.index('\nend',i)
        code = code[:i] + QUOTED.sub(lambda m:'"'+RECORD.get(m[1],m[1])+'"',code[i:j]) + code[j:]
        code = code.replace('string.sub(line, 1, 8) == "PURSUIT:" or string.sub(line, 1, 9) == "DISPATCH:"',
                            'string.sub(line, 1, #"追捕 · ") == "追捕 · " or string.sub(line, 1, #"调度 · ") == "调度 · "')
    if name.endswith('_checks.luau'):
        code = code.replace('"valid"', '"有效"')
    if name.endswith('_checks.luau') or name.endswith('/leonida_patrol.luau'):
        for field in ('license','registration'):
            code = code.replace('string.upper(r.'+field+')','('+ (STATUS % (field,field)) +')')
    if name.endswith('_hud.luau'):
        # The UI kit has no utf8 library. Keep code points intact and cache the
        # wrapped result once per notification, rather than measuring every frame.
        before = '''                if line == "" then
                    line, width = word, w'''
        after = r'''                if w > room and string.find(word, "[\128-\255]") then
                    for ch in string.gmatch(word, "[%z\1-\127\194-\244][\128-\191]*") do
                        local cw = if #ch >= 3 then size * 0.87 else Draw.measure(ch, size, "plain")
                        if line ~= "" and width + cw > room then
                            table.insert(out, line)
                            line, width = "", 0
                        end
                        line ..= ch
                        width += cw
                    end
                elseif line == "" then
                    line, width = word, w'''
        if code.count(before) != 1:
            raise ValueError('unexpected HUD layout')
        code = code.replace(before,after)
    return code.encode('utf8')


def atlas(files):
    folder = 'scripts/lib/'
    script = folder + 'ui_kit_draw.luau'
    image = folder + 'ui_kit_atlas.png'
    code = files[script].decode()
    first = code.index('\n',code.index('local patrol_glyphs:'))
    last = code.index('\n}',first)
    chars = {int(n) for n in re.findall(r'\[(\d+)\]',code[first:last])}
    extra = [path.read_text('utf8') for path in (ROOT/'tools/vicenet_zh.txt',ROOT/'tools/build_vicenet_zh.py')]
    all_text = '\n'.join([data.decode() for path,data in files.items() if path.endswith('.luau') and 'leonida_patrol' in path]+extra)
    chars.update(ord(ch) for ch in re.findall(r'[\u2010-\u2026\u3000-\u9fff\uff01-\uff60]',all_text))
    side,cols=40,51
    if len(chars) > cols * (1024//side):
        raise ValueError('UI kit glyph atlas is full')
    png = Image.open(BytesIO(files[image])).convert('RGBA')
    if png.size != (2048,2048):
        raise ValueError('atlas size')
    png.paste((0,0,0,0),(0,1024,2048,2048))
    fontfile = Path(os.environ['WINDIR']) / 'Fonts/NotoSansSC-VF.ttf'
    if sha256(fontfile.read_bytes()).hexdigest() != '763146584cf0710223441356b4395e279021b0806c196614377a7a0174ae074a':
        raise ValueError('unexpected Noto Sans SC version')
    font = ImageFont.truetype(str(fontfile),36)
    font.set_variation_by_axes([500])
    glyphs = []
    for slot, cp in enumerate(sorted(chars)):
        cell = Image.new('RGBA',(side,side))
        ImageDraw.Draw(cell).text((20,33),chr(cp),fill='white',font=font,anchor='ms')
        if not cell.getbbox() and not chr(cp).isspace():
            raise ValueError(cp)
        png.paste(cell,(side*(slot%cols),1024+side*(slot//cols)))
        glyphs.append('    [%d] = %d' % (cp,slot))
    out=BytesIO()
    png.save(out,'PNG')
    files[image]=out.getvalue()
    code=code[:first]+'\n'+',\n'.join(glyphs)+code[last:]
    code=code.replace('48 * (slot % 42), 1024 + 48 * math.floor(slot / 42)',
                      '40 * (slot % 51), 1024 + 40 * math.floor(slot / 51)')
    code=code.replace('(u + 48) / AW, (v + 48) / AH','(u + 40) / AW, (v + 40) / AH')
    if 'slot % 51' not in code or '(u + 40) / AW' not in code:
        raise ValueError('glyph coordinates')
    files[script]=code.encode()
    print('Noto Sans SC glyphs',len(chars))


def build(compiler):
    files = read('Leonida-Patrol-v1.0.0-zh-r1.zip','cd82763bc8fff289033cf784d38281d33fda100f4bd17742d629fca1a808ae02')
    source = read('VISE-Patrol-zh-r2-source.zip','38f5f86a423d2377a37eab853039f0b643b0b5c2df1b264380feb948f57a01ec')
    used = set()
    for name,data in files.items():
        if name.endswith('.luau') and 'leonida_patrol' in name:
            files[name] = source['leonida-patrol/'+name] = translate(name,data,used)
    print('translated',len(used),'unused',sorted(TABLE.keys()-used))
    atlas(files)
    for name in ('scripts/lib/ui_kit_draw.luau','scripts/lib/ui_kit_atlas.png'):
        source['vise/'+name] = files[name]
    source['NOTICE.txt'] += b'\nClub r3: localized patrol conversations, dispatch, records, shops, HUD and wrapping. Expanded Noto Sans SC glyph atlas in vise/scripts/lib. No changes to recorded speech.\n'
    with tempfile.TemporaryDirectory() as tmp:
        scripts=[]
        for name,data in files.items():
            if name.endswith('.luau'):
                script = Path(tmp)/Path(name).name
                script.write_bytes(data)
                scripts.append(str(script))
        subprocess.run([compiler,'--null',*scripts],check=True)
    write('patrol.zip',files)
    write('source.zip',source)
    inventory={key:sha256(data).hexdigest() for key,data in files.items()}
    print('inventory',sha256(json.dumps(inventory,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest())


if __name__ == '__main__':
    build(sys.argv[1])
