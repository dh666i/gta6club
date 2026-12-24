"""Build a localized GPL VI:MP v0.2.8 release (upstream 3234fe6c1500d02143409774cb9ea2f7e01a7034).

Run with the source, a CMake build directory configured per client/CMakeLists.txt,
the release ZIP, and output folder. This edits only the disposable source checkout.
"""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


def digest(data):
    return hashlib.sha256(data).hexdigest()


WORDS = """Caps Lock|左 Alt|麦克风与扬声器|系统默认|默认设备 |未连接|麦克风|选择语音输入设备，默认跟随系统。|扬声器或耳机|选择播放设备，默认跟随系统。
麦克风电平|说话时观察音量条，刻度线表示开启麦克风的门限。|监听自己|仅自己听得到，关闭菜单后停止监听。|测试扬声器|播放两声音效来检查输出设备。|播放|从不|无|玩家与世界
玩家标记|在地图上显示其他玩家。|仅玩家|隐藏路人和交通。|空白世界|仅玩家模式下隐藏所有路人和车辆。|移动插值|选择曲线或直线过渡。|曲线|直线
自适应延迟|根据每位玩家的动作调整显示延迟。|战斗|伤害判定|选择本地伤害的判定方式。|默认|记录或命中|仅记录|伤害同步|玩家之间同步生命值变化。
近战同步|显示其他玩家的近战动作。|近战判定|根据角色间距离判断近战伤害。|受击反馈|角色受击时播放声音和动作。|伤害处理|选择游戏原生处理或直接同步生命值。|游戏原生|同步生命值
避免重复伤害|避免对同一次受击重复扣血。|射击同步|显示其他玩家的射击效果。|车内射击|同步车内射击效果。|瞄准同步|同步角色的瞄准动作。|射击动作|同步射击动画与闪光。
死亡同步|显示其他玩家的死亡状态。|武器|装备同步|同步角色手中的装备。|备用同步|首次同步失败时尝试备用方式。|掉落同步|所有玩家都能看到掉落物。|死亡掉落
角色死亡时掉落手中装备。|丢弃键|丢弃当前装备。|拾取键|拾取附近的掉落物。|车辆|乘车键|坐上附近车辆的空座。|警笛|同步警笛与警用配件。
车辆损伤|同步车门、轮胎、车窗、车身与发动机状态。|烧胎|同步车辆的烧胎效果。|穿搭|穿搭模式|更改后重新应用穿搭。|默认|MetaPed|自动切换
穿搭同步|其他玩家可以看到你的穿搭。|角色体型|优先使用原角色体型。|允许的体型|支持服装对应的体型。|连接|断线提示|超过这段时间未收到回应时显示提示。|倒计时
连接中断后等待重连的时间。|关闭游戏|倒计时结束后退出游戏。|日志|提示记录|记录游戏提示的显示情况。|自由模式|关闭警察，在房间指定位置出生。|界面|调试面板
显示连接和同步情况。|玩家名牌|显示其他玩家的名字、生命值和状态。|名牌距离|超过这个距离后隐藏名牌。|名牌跟随|转动镜头时，名牌落后就调高，过快则调低。|玩家列表|按快捷键显示或隐藏右上角列表。|通知
显示连接变化和掉落物等消息。|文字聊天|关闭后隐藏聊天，回车键不再开启聊天。|禁用手机|开启后不再打开游戏手机。|界面大小|调整联机界面的显示大小。|语音|语音聊天|关闭后无法收听或发送语音。
通话模式|按住说话键 |，或选择麦克风常开。|语音音量|调整其他玩家的音量。|麦克风增益|调整其他玩家听到的你的音量。"""


def translated(src):
    text = {n:(src/'client'/n).read_text(encoding='utf-8') for n in ('settings.h','ui_kit.h','ui.h','voice_ui.h','ui_preview.cpp')}
    settings = text['settings.h']
    if digest((src/'client/settings.h').read_bytes()) != '997e6085e978999b0b53b4a382864769f2941165d08acc3979dd735d7d64e5ab':
        raise ValueError("Translation requires the upstream v0.2.8 source with LF newlines")
    keys = list(dict.fromkeys(s for s in re.findall(r'"([^"\n]+)"', settings)
                              if len(s)>3 and (s[0].isupper() or s.endswith('.') or ': ' in s) and 'VK' not in s))
    zh = WORDS.replace('\n','|').split('|')
    assert len(zh)==137 and keys[136]=='How loud you are to the others.'
    pairs = dict(zip(keys, zh))
    pairs.update({'SETTINGS':'联机设置','DEBUG · TESTS':'高级设置','Playing':'正在播放','Saved':'已保存',
                  'Saved: restart the game':'已保存，重启生效','Updated from vimp.ini':'已同步设置',
                  ' (restart)':'（需重启）','Push to talk':'按键说话','Open microphone':'麦克风常开',
                  'SETTINGS ':'联机设置 ','TAB SETTINGS':'Tab 联机设置','TAB DEBUG · TESTS':'Tab 高级设置',
                  'ON':'开','OFF':'关','↑ MORE':'↑ 更多','↓ MORE':'↓ 更多','Nobody near yet':'附近还没有玩家',
                  '↑↓ CHOOSE · ←→ CHANGE · ESC CLOSE':'↑↓ 选择 · ←→ 调整 · Esc 关闭','AND %zu MORE':'还有 %zu 人',
                  'SESSION LOG':'连接记录','PROGRESS':'进度','STATUS':'状态','NETWORK':'网络','QUEUE':'排队',
                  'SAY':'聊天','ENTER SEND · ESC CLOSE':'回车发送 · Esc 关闭','SPAWN':'出生','RESOURCES':'资源',
                  'Waiting…':'等待中…','Waiting for the server…':'等待房主回应…','REFUSED':'无法加入','CONNECTING':'正在连接',
                  'NO MICROPHONE':'未连接麦克风','TALKING':'正在说话','NOT CONNECTED':'未连接','THE SERVER MUTED YOU':'已被禁言',
                  'HEARD BY ':'收听人数 ',' PLAYER':' 人',' PLAYERS':' 人','NOBODY IN RANGE HEARS YOU':'附近无人收听',
                  'SENDING':'发送中','NO REPLY FROM THE SERVER':'房间暂无回应','SENDING TO THE SERVER':'正在发送语音',
                  'OPEN MIC':'麦克风常开','PUSH ':'按住 ',' TO TALK':' 说话','THE MICROPHONE HEARS NOTHING':'没有检测到声音',
                  'MUTED BY A SCRIPT':'麦克风已静音','YOU HEAR YOURSELF (SETTINGS)':'正在监听自己',
                  'DISCONNECTED':'连接已断开','CONNECTION LOST':'连接中断','CONNECTION REFUSED':'无法加入房间',
                  'FETCHING SERVER':'查找房间','Contacting the server and waiting for a slot...':'正在等待房间回应…',
                  'DOWNLOADING RESOURCES':'下载资源','LOADING RESOURCES':'载入资源','STARTING RESOURCES':'准备资源',
                  'Requesting resources...':'正在获取资源…','ENTERING WORLD':'进入游戏','Almost there...':'马上就好…',
                  'Loading map and assets...':'正在载入地图…','Handshake complete':'连接成功',
                  'Lost the connection to the server':'连接中断','The server refused the connection':'无法加入房间',
                  'Disconnected: the server stopped answering':'房间未回应，连接已断开','PLAYERS':'玩家列表',
                  '%zu online · %zu near':'在线 %zu 人 · 附近 %zu 人','%zu near':'附近 %zu 人','0 near':'附近 0 人',
                  'you':'我','down':'倒地','shooting':'射击','aiming':'瞄准','driving':'驾驶','passenger':'乘车',
                  'armed':'已装备','far':'远处','Refused: ':'无法加入 '})
    for name,s in text.items():
        if name=='ui_kit.h':
            s=s.replace('inline float layout(','''inline bool clubCjk(const std::wstring& text) {
    return std::any_of(text.begin(),text.end(),[](wchar_t ch){return ch >= 0x3000 && ch <= 0x9fff;});
}
inline Gdiplus::FontFamily* clubFamily(const std::wstring& text, Font f) {
    if (clubCjk(text)) {
        static auto* zh = new Gdiplus::FontFamily(L"Microsoft YaHei UI");
        if(zh->IsAvailable()) return zh;
    }
    return g_family[f];
}
inline float layout(''')
            s=s.replace('font(g_family[f], static_cast<Gdiplus::REAL>(px), g_style[f]', 'font(clubFamily(w,f), static_cast<Gdiplus::REAL>(px), clubCjk(w) ? 0 : g_style[f]')
            s=s.replace('g_family[f], g_style[f], em','clubFamily(w,f), clubCjk(w) ? 0 : g_style[f], em')
            s=re.sub(r'const std::string line = v\.dropped.*?comes back\.";', '''const std::string line = v.dropped
        ? "请回到 Club 重新加入房间。"
        : std::string("正在等待重连，") + std::to_string(v.left) + (v.quitting ? " 秒后退出游戏。" : " 秒后断开。");''',s,flags=re.S)
            for a,b in [('Connecting to ','正在加入房间'),('Disconnected from ','连接已断开'),('No answer from ','正在等待房间回应')]:
                s=s.replace('"'+a+'" + v.server','"'+b+'"')
        if name=='ui.h':
            s=s.replace('"Connected to " + g_cfg.server','"已加入房间"').replace('" files from "', '" 个文件，"').replace('" resources"', '" 组资源"')
        for old,new in pairs.items():
            s=s.replace('"'+old+'"','"'+new+'"')
        (src/'client'/name).write_text(s,encoding='utf-8')


def main(src, build, archive, out):
    if digest(archive.read_bytes())!='6cda25cd9446c5cd06d0c3a520908361d3e956a0392af890fe2176358e822f74':
        raise ValueError("Expected the v0.2.8 release")
    translated(src)
    subprocess.run(['cmake','--build',str(build),'--target','vimp','ui_preview','-j','6'],check=True)
    out.mkdir(parents=True,exist_ok=True)
    result=out/'VI-MP-v0.2.8-zh-r1.zip'
    with ZipFile(archive) as z, ZipFile(result,'w') as dest:
        root=z.namelist()[0].partition('/')[0]+'/'
        client=(build/'vimp.asi').read_bytes()
        files={'vimp.asi':client, 'ViceHook.dll':z.read(root+'ViceHook.dll'),'loader/xinput1_4.dll':z.read(root+'loader/xinput1_4.dll')}
        lines=['# VI:MP v0.2.8 Club zh-r1']+[digest(b)+'\t'+n for n,b in files.items()]
        files['client.sha256']=('\r\n'.join(lines)+'\r\n').encode()
        for n in z.namelist():
            name=n[len(root):]
            content=files.get(name,z.read(n))
            if name in ('client.sha256','vimp.asi'):
                print(name,len(content),digest(content))
            dest.writestr(ZipInfo(n),content,compress_type=ZIP_DEFLATED)
    print(result.name,result.stat().st_size,digest(result.read_bytes()))


if __name__=='__main__':
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
