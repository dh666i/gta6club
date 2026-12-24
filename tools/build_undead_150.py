"""Localize the pinned MIT v1.5.0 source with MSVC x64. No game install required."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import re
import sys

import pefile

import json
from tools.build_undead_zh import SHOP


def localized(src):
    if sha256(src).hexdigest()!="26916f34780ed7a2f23cb1aa2e7524df9498f5993874574b93c57362be5c9cef":
        raise ValueError("Check the source and Chinese translations")
    text=src.decode("utf-8-sig")
    def translate(match):
        en = match[1]
        zh = next(strings)
        if re.findall(r'%[ds]', en) != re.findall(r'%[ds]', zh.replace('%.0s', '%s')):
            raise ValueError((en, zh))
        return match[0][:match.start(1)-match.start()] + zh + '"'
    strings = iter(json.loads(Path(__file__).with_name("undead_150.json").read_text("utf-8")))
    text = re.sub(r'\bT\((?:"[^"]*"\s*)+,\s*"([^"]*)"', translate, text)
    assert next(strings, None) is None
    for head, words in [('g_shop = {', SHOP), ('kBonus[B_COUNT] = {', '一击必杀|双倍现金|弹药补满|全场清除')]:
        start = text.index(head)
        end = text.index('};', start)
        strings = iter(words.split('|'))
        text = text[:start] + re.sub(r'\{(?:"[^"]*"\s*)+,\s*"([^"]*)"', translate, text[start:end]) + text[end:]
        assert next(strings, None) is None
    for en, zh in zip('Zoo|Port Area|COMMON|RARE|CURSED|DEMONIC|MENU|ZONE|Pistol|Revolver|Machine Pistol|Submachine Gun|Shotgun|Assault Rifle|Sniper Rifle|Machine Gun|Rocket Launcher|English|Mystery box: the real weapon models are ready|      take the weapon|%d ZOMBIE%s'.split('|'),
                      '动物园|港区|普通|稀有|诅咒|恶魔|菜单|区域|手枪|左轮|自动手枪|冲锋枪|霰弹枪|突击步枪|狙击步枪|机枪|火箭筒|简体中文|神秘箱已就绪|      领取装备|剩余 %d 只丧尸%.0s'.split('|')):
        text = text.replace('"'+en+'"', '"'+zh+'"')
    signature = 'std::string spacedUpper(const std::string& s) {'
    text=text.replace("    g_upnp.start(uint16_t(C.port));", '    if (!GetEnvironmentVariableA("GTA6CLUB_COOP", nullptr, 0)) g_upnp.start(uint16_t(C.port));')
    text=text.replace("    if (!S.host(uint16_t(C.port)", '    if (GetEnvironmentVariableA("GTA6CLUB_COOP", nullptr, 0)) C.port=27420;\\n    if (!S.host(uint16_t(C.port)'.replace("\\n","\n"))
    text=text.replace("    if (!net::decodeInvite(code, &inv))", '    char clubAddress[64]{};\\n    DWORD clubLen = GetEnvironmentVariableA("GTA6CLUB_COOP", clubAddress, sizeof(clubAddress));\\n    if (!net::decodeInvite(clubLen && clubLen < sizeof(clubAddress) ? std::string(clubAddress) : code, &inv))'.replace("\\n","\n"))
    return (text.replace(signature, signature+'\n    for (unsigned char c : s) if (c >= 128) return s;')
                .replace('L"en"', 'L"zh"').replace('language=en', 'language=zh'))


def build(source, original, output):
    if sha256(original.read_bytes()).hexdigest() != "e7f5161694869f3a25c426cc1cbcaf2612899eb60742784b54b0aff80032c562":
        raise ValueError("Wrong release")
    with ZipFile(original) as z, TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d/'zombie.cpp').write_text(localized((source/'src/zombie.cpp').read_bytes()), encoding='utf-8')
        (d/"net.cpp").write_text((source/"src/net.cpp").read_text("utf-8-sig").replace("htonl(INADDR_ANY)",'htonl(GetEnvironmentVariableA("GTA6CLUB_COOP", nullptr, 0) ? INADDR_LOOPBACK : INADDR_ANY)'),encoding="utf-8")
        host = pefile.PE(data=z.read('LeonidaUndead-v1.5.0/mods/ViceHook.dll'))
        exports = [s.name.decode('ascii') for s in host.DIRECTORY_ENTRY_EXPORT.symbols if s.name]
        (d/'ViceHook.def').write_text('LIBRARY ViceHook.dll\nEXPORTS\n'+'\n'.join(exports)+'\n', encoding="ascii")
        run('lib /nologo /machine:x64 /def:ViceHook.def /out:ViceHook.lib'.split(), cwd=d, check=True)
        run(['cl','/nologo','/O2','/MT','/DNOMINMAX','/DWIN32_LEAN_AND_MEAN','/utf-8','/std:c++17','/EHsc','/LD',
             '/I'+str(source/'src'),'/I'+str(source/'third_party/vicehook/sdk/inc'),'/Fe:ZombieMode.asi','zombie.cpp','net.cpp',
             '/link','/Brepro','ViceHook.lib','user32.lib','winmm.lib','ole32.lib','xaudio2.lib','ws2_32.lib','winhttp.lib'],cwd=d,check=True)
        with ZipFile(output,'w') as dest:
            for item in z.namelist():
                name = item.split('/',1)[1]
                if item.endswith('/') or '/outils/' in name:
                    continue
                data = z.read(item)
                if name.endswith('ZombieMode.asi'):
                    data = (d/'ZombieMode.asi').read_bytes()
                if name.endswith('ZombieMode.ini'):
                    data = re.sub(rb'(?m)^;[^\n]*\n',b'',data).replace(b'language=en',b'language=zh').replace(b'real_models=1',b'real_models=0')
                if name.endswith('zones.txt'):
                    data = data.replace(b'Zoo |','动物园 |'.encode()).replace(b'Port Area |','港区 |'.encode()).replace(b'Prison |','监狱 |'.encode()).replace(b'Junkyard |','废车场 |'.encode())
                if data != z.read(item):
                    print(name, len(data),sha256(data).hexdigest())
                dest.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    print(output.name, output.stat().st_size, sha256(output.read_bytes()).hexdigest())


if __name__ == '__main__':
    build(*(Path(arg).resolve() for arg in sys.argv[1:]))
