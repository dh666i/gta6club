"""Build the ViceNet 2.1.20 phone UI with UTF-8 safe layout and a compact OFL font."""
from pathlib import Path
from hashlib import sha256
import io
import subprocess

WRAP = r'''local function wrap0(s, maxw)
  local out, line = {}, ""
  for word in string.gmatch(s, "%S+") do
    local t = line == "" and word or (line .. " " .. word)
    if tw(t) <= maxw then line = t
    elseif tw(word) <= maxw then table.insert(out, line); line = word
    else
      if line ~= "" then table.insert(out, line); line = "" end
      local w = 0
      for ch in string.gmatch(word, "[%z\1-\127\194-\244][\128-\191]*") do
        local cw = tw(ch)
        if line ~= "" and w + cw > maxw then table.insert(out, line); line = ""; w = 0 end
        line ..= ch
        w += cw
      end
    end
  end
  if line ~= "" then table.insert(out, line) end
  if #out == 0 then out[1] = "" end
  return out
end
'''
FIT = r'''local function fit(s, maxw)
  if tw(s) <= maxw then return s end
  local rest, last = maxw - tw("..."), 0
  if rest < 0 then return "" end
  for ch in string.gmatch(s, "[%z\1-\127\194-\244][\128-\191]*") do
    rest -= tw(ch)
    if rest < 0 then break end
    last += #ch
  end
  return string.sub(s, 1, last) .. "..."
end
local function tail(s, maxw)
  if tw(s) <= maxw then return s end
  local p = #s + 1
  while p > 1 do
    local q = p - 1
    while q > 1 and string.byte(s, q) < 192 and string.byte(s, q) >= 128 do q -= 1 end
    maxw -= tw(string.sub(s, q, p - 1))
    if maxw < 0 then break end
    p = q
  end
  return string.sub(s, p)
end
'''


def font_data(font):
    from fontTools.ttLib import TTFont
    from fontTools import subset
    from fontTools.varLib.instancer import instantiateVariableFont
    f=TTFont(io.BytesIO(font),recalcTimestamp=False)
    keep=set(range(32,256)) | set(range(0x2000,0x2070)) | set(range(0x2190,0x2200))
    keep.update(range(0x3000,0x3040))
    keep.update(range(0xff01,0xfff0))
    # GB2312 plus all fixed UI terms. Keep the glyph atlas small even when
    # the HUD uses many different text sizes at once.
    for i in range(0xb0,0xf8):
        for j in range(0xa1,0xff):
            keep.update(map(ord,bytes((i,j)).decode("gb2312","ignore")))
    for name in ('build_vicenet_zh.py','vicenet_zh.txt','vicenet_phone.py'):
        keep.update(ord(c) for c in Path(__file__).with_name(name).read_text('utf8') if ord(c)>=0x3000)
    sub=subset.Subsetter()
    sub.populate(unicodes=keep)
    sub.subset(f)
    instantiateVariableFont(f,{'wght':450},inplace=True)
    for rec in f['name'].names:
        if rec.nameID in (1,3,4,6,16):
            rec.string=('ClubSansSC-Regular' if rec.nameID==6 else 'Club Sans SC').encode(rec.getEncoding())
    out=io.BytesIO()
    f.save(out)
    print('phone glyphs',len(f.getBestCmap()))
    return out.getvalue()


def build_plugin(src,tmp,zig,msvc,luau):
    raw=(src/'src/vicenet.cpp').read_bytes()
    if sha256(raw).hexdigest()!='2936a418e4095e72c6621e887773d4f0a19ac60422ab49fb637c4643323feab5':
        raise ValueError('Expected ViceNet 2.1.20')
    code=raw.decode('utf8')
    code=code[:code.index('local function wrap0(')]+WRAP+code[code.index('local function wrap(s, maxw)'):]
    code=code[:code.index('local function fit(s, maxw)')]+FIT+code[code.index('local function noteCol'):]
    for a,b in [
        ('"not connected yet"','"尚未连接"'),('"Start the game with ViceNet.exe running."','"请稍候，路人对话正在启动。"'),
        ('title = "Messages"','title = "短信"'),('"Text message"','"输入短信"'),
        ('it.b == "typing..."','(it.b == "typing..." or it.b == "正在输入…")'),
        ('"No free seat in there"','"没有空位了"'),
        ('"ViceNet is still connecting... try again in a moment"','"路人对话正在连接，请稍后重试"'),
        ('"ViceNet is starting..."','"正在准备路人对话…"'),
        ('  return vise.ui.push_font(FONT)','  return FONT ~= nil'),
        ('vise.ui.draw_text(x, y, s, c[1], c[2], c[3], c[4])','vise.ui.draw_text(x, y, s, c[1], c[2], c[3], c[4], FONT)'),
        ('local w = vise.ui.measure_text(s); v = tonumber(w) or (#s * 7)',
         'local w = vise.ui.measure_text(s, FONT); v = tonumber(w) or 0; if v <= 0 then return #s * 7 end'),
        ('local _, h = vise.ui.measure_text("Ag")','local _, h = vise.ui.measure_text("Ag", FONT)'),
        ('    if pushed then vise.ui.pop_font() end',''),
        ('local pushed = useFont()', 'local pushed = useFont() and (tonumber((vise.ui.measure_text("Ag", FONT))) or 0) > 0\n    if not pushed then return end'),
        ('if pushed ~= lastPushed then lastPushed = pushed;', 'if FONTPX ~= lastPushed then lastPushed = FONTPX;'),
    ]:
        if a not in code:
            raise ValueError(a)
        code=code.replace(a,b)
    script=code.split('void appWriteScript() {',1)[1].split('R"LUA(',1)[1].split(')LUA"',1)[0]
    if len(script.encode()) > 46500:
        raise ValueError("Generated script too large")
    (tmp/'phone.luau').write_text(script,encoding='utf8')
    (tmp/'test.luau').write_text('local function tw(s) return utf8.len(s) end\n'+WRAP+FIT+'''
local msg="今天下午四点在海边见，记得带相机！"
local lines=wrap0(msg,5)
assert(table.concat(lines)==msg)
for _,line in ipairs(lines) do assert(utf8.len(line)<=5) end
assert(fit(msg,7)=="今天下午...")
assert(tail("A😊中文",3)=="😊中文")
assert(fit("ABC测试",4)=="A...")
assert(tail(msg,0)=="")
assert(table.concat(wrap0("ab cd ef",5),"/")=="ab cd/ef")
print("Chinese SMS wrapping passed")
''',encoding='utf8')
    subprocess.run([luau/'luau-compile.exe','--null','phone.luau'],cwd=tmp,check=True)
    subprocess.run([luau/'luau.exe','test.luau'],cwd=tmp,check=True)
    (tmp/'phone.cpp').write_text(code,encoding='utf8')
    libs=[]
    for name in ['kernel32','user32','ntdll']:
        libs.append(name+'.lib')
        subprocess.run([msvc/'lib.exe','/nologo','/machine:x64','/def:'+str(src/'defs'/(name+'.def')),
                        '/out:'+libs[-1]],cwd=tmp,check=True)
    subprocess.run([zig,'c++','-target','x86_64-windows-msvc','-std=c++17','-O2','-g0',
                    '-ffreestanding','-fno-exceptions','-fno-rtti','-fno-stack-protector',
                    '-mno-stack-arg-probe','-fno-threadsafe-statics','-fno-math-errno',
                    '-I'+str(src/'shim'),'-I'+str(src/'third_party'),'-I'+str(src/'third_party/vicehook'),
                    '-c','phone.cpp','-o','phone.obj'],cwd=tmp,check=True)
    subprocess.run([msvc/'link.exe','/nologo','/dll','/nodefaultlib','/entry:DllMain','/machine:x64',
                    '/subsystem:windows','/dynamicbase','/nxcompat','/brepro','/out:ViceNet.asi',
                    'phone.obj',*libs],cwd=tmp,check=True)
    return (tmp/'ViceNet.asi').read_bytes()
