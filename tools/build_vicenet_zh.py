"""Build the MIT ViceNet v2.1.20 companion and game UI. Requires Go, Zig, MSVC, Luau and fontTools."""
from pathlib import Path
from hashlib import sha256
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

DIGEST = '2bea9d1e5931114f11fa31143e5eae02f6e039dfc7465010525ff033f3239068'


def localize(src):
    dictionary = {}
    def add(k, v):
        if '#' not in v:
            dictionary[k] = v
        dictionary[re.sub(r'\d+(?:[.,:]\d+)*', '#', k)] = v
    for pair in Path(__file__).with_name("vicenet_zh.txt").read_text(encoding="utf-8").splitlines():
        if pair:
            add(*pair.split('|'))
    for text in ['Welcome', 'Language models', 'Voices', 'Keybinds']:
        add('#. '+text, '#. '+dictionary[text])
    for provider in ('OpenRouter', 'NanoGPT', 'OpenAI', 'DeepSeek', 'Groq', 'NVIDIA NIM', 'Custom'):
        add('API key for '+provider, provider+' 服务密钥')
    for provider in ('Piper', 'Qwen3-TTS', 'Ollama', 'LM Studio', 'KoboldCpp', 'llama.cpp server'):
        add(provider+' (local)', provider.replace('3','#')+'（本地）')
    (src/'club_zh.json').write_text(json.dumps(dictionary, ensure_ascii=False, sort_keys=True),encoding='utf-8')
    (src/'club.go').write_text('''package main

import (
    _ "embed"
    "encoding/json"
    "fmt"
    "os"
    "strings"
)

//go:embed club_zh.json
var clubJSON []byte
var clubZh map[string]string
var clubKeys [4]int

func init() {
    if err := json.Unmarshal(clubJSON,&clubZh); err != nil { panic(err) }
    var k [4]int
    if n,e:=fmt.Sscanf(os.Getenv("GTA6CLUB_VICENET_KEYS"),"%d,%d,%d,%d",&k[0],&k[1],&k[2],&k[3]); n==4 && e==nil {
        for _,v:=range k { if v<=0 || v>=255 {return} }
        clubKeys=k
    }
}

func clubLabel(s string) string {
    whole:=strings.TrimSpace(s)
    if t,ok:=clubZh[whole]; ok {return strings.Replace(s,whole,t,1)}
    if strings.HasPrefix(s,"< ") && strings.HasSuffix(s," >") {
        if t,ok:=clubZh[s[2:len(s)-2]]; ok {return "< "+t+" >"}
    }
    if strings.HasPrefix(s,"ViceNet ") && strings.HasSuffix(s," -  Settings"){return "ViceNet 设置"}
    for _,pair:=range [][2]string{
        {"Dashboard: ", "控制台  "},{"DASHBOARD  ", "控制台  "},{"Say: ","输入  "},
        {"Pace: ","步速  "},{"Formation: ","队形  "},{"Voices: ","语音  "},
        {"ViceNet Messages: ","手机短信  "},{"Radio: ","电台  "},{"Text message","发送短信"},
    } {if strings.HasPrefix(s,pair[0]) { return pair[1]+strings.TrimPrefix(s,pair[0]) }}
    return s
}

func clubConfig(c Config) Config {
    if clubKeys[0]>0 {
        c.KeyMenu,c.KeyPhone,c.KeyGameMenu,c.KeyPTT=clubKeys[0],clubKeys[1],clubKeys[2],clubKeys[3]
    }
    return c
}
''',encoding='utf-8')
    def edit(name, *patches):
        p = src/name
        text = p.read_text(encoding='utf-8')
        for old,new in patches:
            if old not in text and name == "config.go" and ": " in old:
                m = re.search(re.escape(old.split(":")[0]) + r": +"+re.escape(old.split(":")[-1].strip()), text)
                if m:
                    old = m[0]
            if old not in text:
                raise ValueError((name,old))
            text = text.replace(old,new)
        p.write_text(text,encoding='utf-8')
    edit('config.go', ('Language:                 "en"', 'Language: "zh"'),
         ('Qwen3TTSLanguage:         "English"', 'Qwen3TTSLanguage: "Chinese"'),
         ('STTLanguage:              "en"', 'STTLanguage: "zh"'),
         ('return cloneConfig(cfg)', 'return clubConfig(cloneConfig(cfg))'))
    edit('i18n.go', ('i18nLoaded[code] = true\n\t\td := map[string]string{}',
                     'i18nLoaded[code] = true\n\t\td := map[string]string{}\n\t\tif code=="zh" {for k,v:=range clubZh { d[k]=v }}'),
         ('if !ok {\n\t\ti18nQueue', 'if !ok && l.Code!="zh" {\n\t\ti18nQueue'),
         ('if l.Code == "en" {\n\t\t\twriteJSON(w, map[string]any{"dict"', 'if l.Code == "en" || l.Code=="zh" {\n\t\t\twriteJSON(w, map[string]any{"dict"'),
         ('func translateBatch(l Lang, list []string) map[string]string {','func translateBatch(l Lang, list []string) map[string]string {\n if l.Code=="zh" {return nil}'))
    edit('web/index.html', ('function i18nQ(k){', "function i18nQ(k){if(I18N.lang==='zh')return;"),
         ('<title>ViceNet Dashboard</title>', '<title>ViceNet 对话设置</title>'),
         ("let n=names[k]||", """Object.assign(names,{19:'Pause',145:'Scroll Lock',106:'小键盘 *',107:'小键盘 +',109:'小键盘 -',110:'小键盘 .',111:'小键盘 /',186:'分号',220:'反斜杠',222:'单引号'});
 let n=names[k]||"""),
         ("function keybindBtn(field,val){", """function keybindBtn(field,val){
 if(['key_menu','key_game_menu','key_ptt','key_phone'].includes(field))return '<b>'+esc(keyLabel(val))+'</b>';
 """),
         ("· the framework, live. Modelled on SkyrimNet's web UI.", "· 实时状态"),
         ("'Waiting for the game…'", "'等待游戏启动…'"),
         ('<html lang="en">','<html lang="zh-CN">') if '<html lang="en">' in (src/'web/index.html').read_text(encoding='utf8') else ('<nav>','<nav>'))
    edit('gamesettings.go', ('b, _ := json.Marshal(C())', 'c:=C(); b, _ := json.Marshal(c)'),
         ('for i := range f {', '''if c.Language=="zh" {
            f[1],f[3],f[10]=clubLabel(r.Tab),clubLabel(r.Label),clubLabel(r.Desc)
            opts:=make([]string,len(r.OptLabels))
            for j,opt:=range r.OptLabels {opts[j]=clubLabel(opt)}
            f[6]=strings.Join(opts,"\\x1E")
        }
        for i := range f {'''))
    edit('phoneapp.go', ('"f", d, "Phone number"', '"f", d, tr("Phone number")'),
         ('" - " + c.Level','" - " + tr(c.Level)'),
         ('" - " + relationLevel(getRelation(phoneKey, "player"))','" - " + tr(relationLevel(getRelation(phoneKey, "player")))'),
         ('sub = "You, " +', 'sub = tr("You") + ", " +'),
         ('sub = "Died " + n.DiedAt.Format("Jan 2") + " - archived"', 'if C().Language=="zh" { sub = n.DiedAt.Format("1月2日")+" 离世，已归档" } else { sub = "Died " + n.DiedAt.Format("Jan 2") + " - archived" }'),
         ('string(phoneTyped), "Text message"','string(phoneTyped), tr("Text message")'),
         ('name = "(type a name)"','name = tr("(type a name)")'),
         ('"Name: "+name','tr("Name")+": "+name'), ('s = "typing..."','s = tr("typing...")'))
    edit('overlay_windows.go', ('"Segoe UI Semibold"', '"Microsoft YaHei UI"'))
    edit('nativeui.go', ('return rows, cursor[pgSettings]', '''if c.Language=="zh" {
        for i,r:=range rows {
            if i>=len(menuActions) {
                sr:=settingRows[i-len(menuActions)]
                rows[i]=clubLabel(sr.label)+"  "+clubLabel(sr.get(&c))
            } else { rows[i]=clubLabel(r) }
        }
    }
    return rows, cursor[pgSettings]'''))
    edit('ui.go', ('type frame struct{ b strings.Builder }','type frame struct{ b strings.Builder; zh bool }'),
         ('if pickOn {\n\t\t\thint = "Left/Right:', '''if f.zh {hint=fmt.Sprintf("对 %s 说    附近 %d 人    回车发送    左右选人    ↑ 设置    Esc 关闭",clubLabel(to),near)}
        if pickOn {
            hint = "Left/Right:'''),
         ('label := "Say: "', 'label := "Say: "; if f.zh { label="输入  " }'),
         ('var f frame','var f frame\n f.zh=c.Language=="zh"'),
         ('align int, s string) {\n\ts = strings.NewReplacer','align int, s string) {\n if f.zh { s=clubLabel(s) }\n\ts = strings.NewReplacer'),
         ('func keyName1(vk int) string {','''func keyName1(vk int) string {
            switch vk {
            case 35:return "End"
            case 145:return "Scroll Lock"
            case 19:return "Pause"
            case 106:return "小键盘 *"
            case 109:return "小键盘 -"
            case 107:return "小键盘 +"
            case 111:return "小键盘 /"
            case 189:return "-"
            case 187:return "="
            case 186:return "分号"
            case 222:return "单引号"
            case 220:return "反斜杠"
            case 110:return "小键盘 ."
            }'''),
         ('func helpLines(c Config) []infoLine {','''func helpLines(c Config) []infoLine {
          if c.Language=="zh" {return []infoLine{
            {"操作说明",colAccent},
            {keyName(c.KeyMenu)+"  打开对话框，回车发送",colText},
            {keyName(c.KeyPTT)+"  按住说话，松开发送",colText},
            {"↑ 打开菜单，左右选择交谈对象，退格返回",colText},
            {keyName(c.KeyPhone)+"  查看短信和联系人",colText},
            {keyName(c.KeyGameMenu)+"  打开设置",colText},
            {"首次使用",colAccent},
            {"在 Club 里点「对话设置」，选择模型和语音。",colText},
            {"在线服务可能收费。暂停游戏时会暂停对话。",colDim},
          }}'''))
    edit('web.go', ('portInUse.Store(int64(p))', '''portInUse.Store(int64(p))
        mux.HandleFunc("/api/club-version",func(w http.ResponseWriter,r *http.Request){fmt.Fprint(w,"ViceNet-Club-2.1.20")})'''))
    (src/'club_test.go').write_text(r'''package main
import ("testing"; "strings")
func TestClubChinese(t *testing.T){
  cfg=defaultConfig()
  if cfg.Language!="zh" || tr("Messages")!="短信" || tr("unlisted word")!="unlisted word" || len(i18nQueue)!=0 {t.Fatal("i18n")}
  for _,s:=range settingRows { if clubLabel(s.label)==s.label {t.Error(s.label)} }
  rows:=strings.Split(gsModel(),"\x1D")
  if len(rows)!=len(gsRows) {t.Fatal("settings")}
  for i,s:=range gsRows {
    f:=strings.Split(rows[i],"\x1F")
    if len(f)!=11 || f[0]!=s.Key || f[1]==s.Tab || f[3]==s.Label || f[10]==s.Desc ||
       f[5]!=strings.Join(s.Options,"\x1E") {t.Error(s.Key)}
    for _,v:=range s.OptLabels { if clubLabel(v)==v {t.Error(v)} }
  }
  clubKeys=[4]int{114,113,34,78}
  if C().KeyGameMenu!=34 || keyName(C().KeyPhone)!="F2" || cfg.KeyGameMenu!=116 {t.Fatal("keys")}
  if keyName(189)!="-" || keyName(186)!="分号" || keyName(110)!="小键盘 ." {t.Fatal("fallback keys")}
  var f frame; f.zh=true; f.text(0,0,0,0,0,"Settings")
  if f.b.String()=="" {t.Fatal("frame")}
}
''',encoding='utf8')
    print('dictionary',len(dictionary))


def build(source, archive, output, zig, msvc, luau):
    from vicenet_phone import font_data, build_plugin
    if sha256(archive.read_bytes()).hexdigest()!=DIGEST:
        raise ValueError("Not the reviewed upstream archive")
    font = (Path(os.environ['WINDIR'])/'Fonts/NotoSansSC-VF.ttf').read_bytes()
    if sha256(font).hexdigest() != '763146584cf0710223441356b4395e279021b0806c196614377a7a0174ae074a':
        raise ValueError("Expected the reviewed OFL Noto Sans SC font")
    with ZipFile(Path(__file__).resolve().parents[1]/'runtime/Extensions/vise/source.zip') as licenses:
        ofl = licenses.read('licenses/NotoSansSC-OFL.txt')
    with tempfile.TemporaryDirectory() as tmp, ZipFile(archive) as z:
        plugin=build_plugin(source.parent/'plugin',Path(tmp),zig,msvc,luau)
        font=font_data(font)
        src=Path(tmp)/'companion'
        shutil.copytree(source,src)
        localize(src)
        for cmd in (['go','test','-run','^TestClubChinese$','-vet=off','.'],
                    ['go','build','-trimpath','-buildvcs=false','-ldflags','-s -w -H windowsgui','-o','ViceNet.exe','.']):
            subprocess.run(cmd,cwd=src,check=True)
        inventory={}
        with ZipFile(output,'w') as dest:
            for entry in z.namelist():
                name=entry.split('/',1)[1]
                if name.startswith('bin/plugins/'):
                    name=name[4:]
                elif name.startswith('licenses/'):
                    name="plugins/ViceNet/"+name
                else:
                    continue
                data=(src/'ViceNet.exe').read_bytes() if name.endswith('/ViceNet.exe') else z.read(entry)
                if name=='plugins/ViceNet.asi':
                    data=plugin
                dest.writestr(ZipInfo(name),data,compress_type=ZIP_DEFLATED)
                inventory[name]=sha256(data).hexdigest()
            if inventory.get('plugins/ViceNet.asi') != sha256(plugin).hexdigest():
                raise ValueError('missing phone client')
            for name, data in [('scripts/vicenet_fonts/vicenet.ttf',font),
                               ('plugins/ViceNet/licenses/NotoSansSC-OFL.txt',ofl)]:
                if name in inventory:
                    raise ValueError(name)
                dest.writestr(ZipInfo(name),data,compress_type=ZIP_DEFLATED)
                inventory[name]=sha256(data).hexdigest()
        print(output.name,output.stat().st_size,sha256(output.read_bytes()).hexdigest())
        print(len(inventory),sha256(json.dumps(inventory,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf8')).hexdigest())


if __name__ == '__main__':
    build(*(Path(arg).resolve() for arg in sys.argv[1:]))
