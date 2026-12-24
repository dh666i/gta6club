"""Localize the pinned MIT v1.3.0 source with MSVC x64. No game install required."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import re
import sys

import pefile

UI = """兽群|野狗与郊狼|狂奔突袭|猛兽|猛虎
已复制位置 |无法复制，位置已记入日志 |无法生成丧尸，请查看游戏日志。|第 %d 波 · %s|第 %d 波|%s！|未能发放初始装备，请查看日志。|活下去
尽量生存下去，按菜单键打开商店。|挑战结束。坚持到第 %d 波，击败 %d 只丧尸，已恢复原有装备。
先开始丧尸生存才能购买。|生命上限已升满。|已拥有肾上腺素。|余额不足，需要 %s。|已补充 %s|已购买 %s|已补满弹药|生命已恢复|生命上限 %d|肾上腺素生效，奔跑加速|购买 %s 失败，已退款。
神秘箱将在第 %d 波重新开放。|还差 %s 才能开箱。|开始丧尸生存|准备中…|正在结束…|商店|我的增益|结束挑战|神秘箱|第 %d 波|语言|复制当前位置|关闭|立即生效|暂时没有增益|返回|未找到可用区域|返回|（补充弹药）|已拥有|返回
丧尸生存|商店|选择区域|管理区域|我的增益|价格|输入名称    回车确定    Esc 取消|← → 调整    ↑ ↓ 选择|↑ ↓ 选择    回车确定    退格返回
波次|剩余 %d 只猛兽%.0s|下一波倒计时 %d|准备迎战|现金|获得增益|菜单键  ›  我的增益（%d）|波次|第 %d 波完成|奖励 +|挑战结束|坚持到了第 %d 波|击败 %d 个目标    ·    %s|请立即返回区域|离开太久将结束挑战|正在返回|正在加载区域|无法领取 %s，请查看日志。|已离开区域"""
SHOP = """砍刀|战斗刀|Klose K17 手枪|Girardi ES9 手枪|Scorpio Akulus 自动手枪|Wortham WCR1 左轮|Vom Feuer VF5 冲锋枪|Girardi AZ1200 霰弹枪|Duke 556 突击步枪|Kozlov KZ-59 突击步枪|Hillinger M306 狙击步枪|AdB M350 机枪|Hauners H-AT 火箭筒|燃烧瓶|手榴弹|补满全部弹药|恢复全部生命|生命上限 +50（最多三次）|肾上腺素（速度 +15%）"""


def localized(src):
    if sha256(src).hexdigest() != "28a48896865c18d63f36d54f44a3114fa26dcbccf1c2c93e15599fb579c8801d":
        raise ValueError("Recheck translations for this upstream commit")
    text = src.decode("utf-8-sig")
    def translate(match):
        en = match[1]
        zh = next(strings)
        if re.findall(r'%[ds]', en) != re.findall(r'%[ds]', zh.replace('%.0s', '%s')):
            raise ValueError((en, zh))
        return match[0][:match.start(1)-match.start()] + zh + '"'
    strings = iter(UI.replace('\n', '|').split('|'))
    text = re.sub(r'\bT\((?:"[^"]*"\s*)+,\s*"([^"]*)"', translate, text)
    assert next(strings, None) is None
    for head, words in [('g_shop = {', SHOP), ('kBonus[B_COUNT] = {', '一击必杀|双倍现金|弹药补满|全场清除')]:
        start = text.index(head)
        end = text.index('};', start)
        strings = iter(words.split('|'))
        text = text[:start] + re.sub(r'\{(?:"[^"]*"\s*)+,\s*"([^"]*)"', translate, text[start:end]) + text[end:]
        assert next(strings, None) is None
    for en, zh in zip('COMMON|RARE|CURSED|DEMONIC|MENU|ZONE|Pistol|Revolver|Machine Pistol|Submachine Gun|Shotgun|Assault Rifle|Sniper Rifle|Machine Gun|Rocket Launcher|English|Mystery box: the real weapon models are ready|      take the weapon|%d ZOMBIE%s'.split('|'),
                      '普通|稀有|诅咒|恶魔|菜单|区域|手枪|左轮|自动手枪|冲锋枪|霰弹枪|突击步枪|狙击步枪|机枪|火箭筒|简体中文|神秘箱已就绪|      领取装备|剩余 %d 只丧尸%.0s'.split('|')):
        text = text.replace('"'+en+'"', '"'+zh+'"')
    signature = 'std::string spacedUpper(const std::string& s) {'
    return (text.replace(signature, signature+'\n    for (unsigned char c : s) if (c >= 128) return s;')
                .replace('L"en"', 'L"zh"').replace('language=en', 'language=zh'))


def build(source, original, output):
    if sha256(original.read_bytes()).hexdigest() != "0a16bcb95893c87fa66596ce6c3f8daf5ba305b67e84b5a2acf98efae6a77b31":
        raise ValueError("Wrong release")
    with ZipFile(original) as z, TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d/'zombie.cpp').write_text(localized((source/'src/zombie.cpp').read_bytes()), encoding='utf-8')
        host = pefile.PE(data=z.read('LeonidaUndead-v1.3.0/mods/ViceHook.dll'))
        exports = [s.name.decode('ascii') for s in host.DIRECTORY_ENTRY_EXPORT.symbols if s.name]
        (d/'ViceHook.def').write_text('LIBRARY ViceHook.dll\nEXPORTS\n'+'\n'.join(exports)+'\n', encoding="ascii")
        run('lib /nologo /machine:x64 /def:ViceHook.def /out:ViceHook.lib'.split(), cwd=d, check=True)
        run(['cl','/nologo','/O2','/MT','/DNOMINMAX','/DWIN32_LEAN_AND_MEAN','/utf-8','/std:c++17','/EHsc','/LD',
             '/I'+str(source/'src'),'/I'+str(source/'third_party/vicehook/sdk/inc'),'/Fe:ZombieMode.asi','zombie.cpp',
             '/link','/Brepro','ViceHook.lib','user32.lib','winmm.lib','ole32.lib','xaudio2.lib'],cwd=d,check=True)
        with ZipFile(output,'w') as dest:
            for item in z.namelist():
                name = item.split('/',1)[1]
                if '/outils/' in name:
                    continue
                data = z.read(item)
                if name.endswith('ZombieMode.asi'):
                    data = (d/'ZombieMode.asi').read_bytes()
                if name.endswith('ZombieMode.ini'):
                    data = re.sub(rb'(?m)^;[^\n]*\n',b'',data).replace(b'language=en',b'language=zh').replace(b'real_models=1',b'real_models=0')
                if name.endswith('zones.txt'):
                    data = data.replace(b'Prison |','监狱 |'.encode()).replace(b'Junkyard |','废车场 |'.encode())
                if data != z.read(item):
                    print(name, len(data),sha256(data).hexdigest())
                dest.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    print(output.name, output.stat().st_size, sha256(output.read_bytes()).hexdigest())


if __name__ == '__main__':
    build(*(Path(arg).resolve() for arg in sys.argv[1:]))
