"""Presentation-only patches for pinned source archives. Keep IDs and ledger data intact."""
import json
import re


def _pairs(lines):
    return dict(line.split("|", 1) for line in lines.splitlines() if line)


GARAGE = _pairs("""
Open|打开
Open the lot|查看车场
Paperwork|登记手续
Read the letter|查看来信
Slot placed.|车位已设置。
Slots reset.|车位已重置。
View the listings|查看在售车场
Registered. Tie it up in a free slip to keep it there.|已登记。把船停在空泊位即可保存。
Paperwork's filed. Sunshine Storage & Registry is in business.|登记完成，阳光车库正式营业。
The driver's gone; Marv will offer again.|司机已离职，马文会再为你介绍人选。
Sunshine|阳光车库
Storage &amp; Registry|保管与登记
We're closed|暂未营业
TOLLIVER &amp; ASSOCIATES|托利弗律师事务所
Attorneys at Law · Business Formation · Discretion|法律咨询 · 公司注册 · 保密服务
Marv|马文
Marv Tolliver, Esq.|马文·托利弗律师
FILED|已登记
Form the LLC · |注册公司 · 
My Vehicles |我的载具 
No vehicles on file|暂无登记载具
Drive one to your lot and register it.|把车开到自己的车位上登记。
My Lots|我的车场
You don't own a lot yet|你还没有车场
Browse the listings below.|浏览下方在售车场。
Lots for Sale|在售车场
Marv Tolliver|马文·托利弗
Tolliver &amp; Associates|托利弗律师事务所
Hire a driver|雇佣司机
Spending|支出
About|关于
Activity, version|动态与版本
Owned|已拥有
Buy|购买
Set GPS|导航
Spaces|车位
Status|状态
Kept at|存放地点
Distance|距离
Condition|车况
Spent on it|累计支出
Deliver to me|送到我身边
Cancel registration|取消登记
Spent with Sunshine|车库总支出
Recent|最近记录
Nothing yet|暂无记录
Fees and deliveries show up here.|这里会显示费用与配送记录。
Tolliver &amp; Associates · Attorney at Law|托利弗律师事务所
Marv's messages stay in this app, not in your phone's Messages.|马文的消息仅保存在该应用中。
Activity|动态
Field Tools|位置工具
Mark this spot (new lot)|标记此处为新车场
Place slot here|在此处添加车位
Reset slots|重置车位
Let the driver go|解雇司机
Cancel|取消
Register this vehicle|登记这辆车
Register with Sunshine|登记到阳光车库
Boats|船只
Planes|飞机
Helicopters|直升机
Slip |泊位 
Boat Slip|船只泊位
Stand |机位 
Aircraft Stand|停机位
Pad |停机坪 
Helipad|直升机坪
Space |车位 
Parking Space|停车位
Parked|已停放
With you|在你身边
Out|使用中
Going home|返回中
Delivered|已送达
On its way|配送中
Arriving any moment|即将到达
Delivered near you|已送至附近
Out with you|已取出
Out · last seen with you|已取出 · 上次在你身边
Our script is not running.|车库脚本尚未运行。
Tolliver & Associates|托利弗律师事务所
Messages|消息
My Vehicle|我的载具
My Lot|我的车场
On file|已登记
This vehicle is registered with Sunshine.|该载具已登记在阳光车库。
Not registered|未登记
Off the books|未入册
Registration|登记
Advanced tracker|高级追踪器
Tracker|追踪器
Buy a lot first, then register vehicles there.|先购买车场，再去那里登记载具。
You own every lot on the market|已买下全部车场
Sold|已售
For Sale|出售中
Buy · |购买 · 
Empty|空闲
Vehicle|载具
Left|剩余
Wrecked|损毁
Like new|崭新
Deliver to me · |送到身边 · 
free run|免费配送
Set GPS to it|导航到载具
Waiting for you nearby, marked on your map.|正在附近等待，已在地图标记。
Waiting on its space. Get in and drive it away whenever you like.|车辆已停在车位上，随时可以开走。
Sunshine is bringing it back to its space.|车辆正在送回车位。
About & Field Tools|关于与位置工具
Activity, version, lot setup|动态、版本与车场设置
Fees, deliveries and repairs|费用、配送与维修
Delivery|配送
Repairs|维修
Lot|车场
Staff|员工
LLC|公司
Sunshine Registry|阳光车库登记处
Registered.|登记成功。
Buy property|购买地产
Bring a boat there|将船开到这里
Bring a plane or helicopter there|将飞机或直升机开到这里
Land a helicopter there|将直升机降落在这里
Drive a vehicle there|将载具开到这里
Property bought.|购置成功。
Form Sunshine Storage & Registry LLC?|注册阳光车库有限公司？
A one-time fee for the paperwork.|一次性收取注册费。
Pay Marv|支付注册费
Sunshine is in business.|公司注册成功。
Destination set.|已设置目的地。
Sunshine Delivery|阳光车库配送
Pay & Deliver|付款并配送
Delivery on its way.|正在配送。
Cancel it|取消登记
Registration cancelled.|已取消登记。
Load a story save to open Sunshine.|请先载入剧情存档。
""")

REGISTRY = _pairs("""
Wing It|私人飞机
Just file it and fly.|登记后即可起飞
PILOT|飞行员
Berth Control|船艇管理
No slip-ups.|泊位与船艇
CAPTAIN|船长
Yachts Baby!|豪华游艇
Because you're worth it.|私人海上会所
TYCOON|船主
Chilling the champagne...|正在准备香槟…
Opening your registry...|正在打开登记簿…
Loading registry...|正在读取资产…
BANK|银行
CASH|现金
Cash unavailable|无法读取现金
Leonida Registry is not responding.|资产登记服务未响应。
Superyachts for sale|在售超级游艇
The lifestyle|游艇生活
None yet. Tragically empty.|暂未购买游艇
Crew, champagne and an NDA included.|含船员、香槟和保密协议。
None registered yet.|尚未登记
Owned hangars grant airport access.|购买机库后可进入机场。
Acquire a superyacht|购买超级游艇
Wire the money|转账购买
Cancel|取消
Confirm purchase|确认购买
Set GPS waypoint|地图导航
Back|返回
Confirm registration|确认登记
Broker buyback|经纪人回购
Visit|前往
Status: destroyed - recovery needed|已损毁，需要修复
Recover vehicle|找回载具
Call the captain|呼叫船长
Retrieve|取出
Shipyard refit|船厂改装
Customize|自定义
Customs|改装
Workshop|工坊
Sell (50%)|出售（半价）
Respray|重新喷漆
Body kit & livery|外观与涂装
Browse liveries|浏览涂装
Body parts|外观部件
Performance|性能
Order|订购
Apply refit|应用改装
No charge|免费
Previous page|上一页
Next page|下一页
Back 10 pages|前十页
Forward 10 pages|后十页
Random livery|随机涂装
Preview|预览
Save livery|保存涂装
Cancel preview|取消预览
Save body parts|保存外观部件
Reset preview|重置预览
Restore|恢复
Accept buyback|接受回购
Confirm sale|确认出售
Recover it before selling.|出售前请先找回。
Done|完成
Purchase receipt|购置凭证
Registration receipt|登记凭证
Order receipt|订购凭证
Superyacht acquisition|游艇购置
Recovery receipt|找回凭证
Customs receipt|改装凭证
Ready for boarding|可以登船
Ready for pickup|可以领取
Already registered.|已登记。
Already in your fleet.|已经拥有该载具。
Purchase approved|购买成功
Aircraft|飞机
Helicopter|直升机
Plane|飞机
Boat|船只
Hangar|机库
Berth|泊位
Superyacht|超级游艇
Yacht|游艇
""")
PREFIX = _pairs("""
My superyachts (|我的超级游艇 (
My aircraft|我的飞机
My boats|我的船只
My hangars|我的机库
My berths|我的泊位
Buy aircraft|购买飞机
Buy boats|购买船只
Buy Hangar|购买机库
Buy Berth|购买泊位
Register AIRCRAFT|登记飞机
Register BOAT|登记船只
Register |登记 
Current: |当前 
Buy |购买 
Sell |出售 
Price |售价 
Mooring: |泊位 
Moored: |停泊位置 
Order |订购 
Stored at |存放在 
Stored: |存放地点 
Home base: |所属基地 
Fee |费用 
Anchored: |锚地 
Livery: |涂装 
Tuning: |调校 
Finish: |漆面 
Body parts: |外观部件 
Refit total: |改装总计 
Fitting fee |安装费 
Refund |退款 
Owned |已拥有 
Page |页码 
""")

RV = _pairs("""
My RV|我的房车
THAT RV LIFE|房车生活
Lakeland RV Sales|湖区房车行
LAKELAND  RV  SALES|湖区房车行
Quality RVs. Fair prices. Lakeland's own.|湖区本地车行，精选实惠房车。
RV stored in the lot (removed from the world)|房车已存入车场
Change outfit|更换穿搭
Open the fridge|打开冰箱
Exit RV interior|离开房车
Enter RV interior|进入房车
Customize my RV: colours in a 3D view|房车配色与立体预览
Bike rack: move the bike on the rack|调整车架上的自行车
Fix RV: set it upright|扶正房车
RV set upright|房车已扶正
Open Furniture & Decorator|家具与装修
Put the basketball back|放回篮球
Close|关闭
Shop: buy furniture >|购买家具 >
Edit / move placed furniture >|编辑或移动家具 >
Sell placed furniture >|出售已摆放的家具 >
Add a prop by name (to the shop)|按名称添加摆件到商店
Furniture  |家具  
Shop  |商店  
Move which piece?|移动哪件家具？
Sell which piece?|出售哪件家具？
(nothing placed yet)|还没有摆放家具
(nothing to sell)|暂无可出售的家具
Garage: bring out my |取出房车 
Garage: my |我的房车 
 is missing - bring it out| 不在附近，点击取出
Garage: store my |存入房车 
 in the lot| 到车场
Sell my RV + all furniture (start from scratch)|出售房车及全部家具（重新开始）
Sleep until |睡到
Sleep|睡觉
Never mind|算了
Fridge - what do you want?|冰箱 · 吃点什么？
Delete: |删除 
Outfit |套装 
Back|返回
Wear: |穿上 
Saved outfits last until you close the game|套装保留至退出游戏
Save what I'm wearing now as an outfit|保存当前穿搭
Delete an outfit >|删除套装 >
Delete which outfit?|删除哪套衣服？
Wardrobe - your own saved outfits|衣柜 · 已存穿搭
Done - keep this look|保存这套外观
saved: your RV keeps this look, also in the garage|已保存房车外观
Showroom - your RV|展厅 · 我的房车
Which category?|选择分类
Showroom|展厅
Turn view|旋转视角
Zoom|缩放
Change|更换
CASH|现金
Select|选择
Interact key|互动键
Any vehicle can be a safehouse|允许把其他车辆设为安全屋
Arrow keys follow the camera|方向键跟随镜头
Furniture is solid while the RV is parked (stand on it, build on the roof)|停车时启用家具碰撞
Furniture is solid while riding the RV (can tip the RV over)|行驶中启用家具碰撞（可能翻车）
Pay with game cash (needs RVSafehouseMoney.asi), else the mod's own budget|使用游戏现金付款，否则使用房车预算
RV menu: stand beside your RV and use the prompt|站到房车旁，按提示打开菜单
BIKE RACK|自行车架
LOCKED ON HOOP|已锁定篮筐
AIMING|瞄准中
Exit RV|离开房车
Pick up the basketball|捡起篮球
Sit|坐下
Enter your RV|进入房车
Lakeland RV Sales: browse RVs|湖区房车行 · 看车
NAME IT|命名
Type a name|输入名称
Set up this RV's interior here (stand on the floor)|站在车内地板上设置内饰
RV menu|房车菜单
Beds|床铺
TVs / Electronics|电视与电器
Kitchen / Fridge / Food|厨房、冰箱与食物
Wardrobes / Dressers|衣柜与梳妆台
Seating|座椅
Tables & Desks|餐桌与书桌
PC & Desk Electronics (set on a desk)|电脑与桌面设备
Game Room & Big Gear|娱乐室与大型设备
Lighting|灯具
Decor|装饰
Wall Decor & Art|墙饰与艺术品
Outdoor & Camping|户外与露营
Window Barricades & Coverings|窗户防护与遮挡
FOOD IN HAND|手持食物
MOVING|移动中
PLACING|摆放中
FRONT|正面
""")

RENT = _pairs("""
Properties|房产
Mine|我的
Here|附近
For Sale|在售
Bank |银行 
%d of %d|%d / %d
%d of %d here (Up / Down)|附近 %d / %d（上下选择）
You own %d %s|持有 %d %s
property|处物业
properties|处物业
a game day|每日租金
Paid you so far: |累计收入 
You don't own any property yet.|你还没有物业
Find one on the For Sale page,|先在“在售”页面寻找物业
then buy it on the Here page.|再到现场打开“附近”购买
PAST DUE|欠租
a day|每天
Address|地址
No street nearby|附近没有街道
Bought for|购入价格
Rent a game day|每日租金
Rent collected|累计收租
Sell value (50%)|出售价格（半价）
Distance|距离
PAST DUE: a gang has taken it over|租金拖欠，物业已被帮派占领
Press X again to sell|再次按回车或 X 出售
X: Sell for |回车或 X 出售 
No property here|附近没有物业
Stand within %d m of one to see it.|走到物业 %d 米内查看
Nearest for sale|最近在售
Purchase price|购买价格
Pays for itself in|预计回本
%d game days|%d 天
You own this one|已拥有这处物业
Press X again to buy|再次按回车或 X 购买
X: Buy for |回车或 X 购买 
X: buy (twice, bank only)    B: close|回车两次购买（银行扣款） 退格关闭
Everything is yours!|已买下全部物业
Nearest first. X puts a waypoint on your map.|按距离排序，回车设置导航
WAYPOINT  |已导航 
Left / Right: pages    B: close|左右翻页  退格关闭
Up / Down: pick    X: open    B: close|上下选择  回车打开  退格关闭
X: sell (twice)    B: back|回车两次出售  退格返回
Up / Down: pick    X: waypoint    B: close|上下选择  回车导航  退格关闭
""")


def _once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("扩展界面版本发生变化，请先更新 Club。")
    return text.replace(old, new)


def _phone_js(words, prefixes=None):
    data = json.dumps(words, ensure_ascii=False)
    starts = json.dumps(list((prefixes or {}).items()), ensure_ascii=False)
    return """
const clubWords = new Map(Object.entries(%s));
const clubStarts = %s;
function clubZh(value) {
  const text = String(value);
  if (clubWords.has(text)) return clubWords.get(text);
  for (const [en,zh] of clubStarts) if (text.startsWith(en)) return zh + text.slice(en.length);
  return text;
}
""" % (data, starts)


def _garage(text):
    text = re.sub(r"<p>Word is you've got more cars.*?</p>", "<p>听说你的车比车位多。小心罚单、拖车，还有扣车场。</p>", text, count=1, flags=re.S)
    text = re.sub(r"<p>Here's my idea.*?</p>", "<p>咱们办一家<b>阳光车库有限公司</b>。用公司名义买车场、登记载具，手续交给我。</p>", text, count=1, flags=re.S)
    text = text.replace("My fee for the paperwork is a one-time ", "一次性注册费为 ").replace(". After that, you're in business.", "，办好就能营业。")
    text = text.replace("li.textContent = n; notes.appendChild(li);", "li.textContent = clubZh(n); notes.appendChild(li);")
    for en, zh in GARAGE.items():
        text = text.replace(">" + en + "<", ">" + zh + "<")
    text = _once(text, "const setText = (el, t) =>", _phone_js(GARAGE) + "const setText = (el, t) =>")
    for original, localized in (
        ("You own ${l.name}. ${bring} to register it.", "已购入 ${l.name}，把载具开到这里即可登记。"),
        ("${l.name} is set as your destination.", "导航目的地已设为 ${l.name}。"),
        ("Your ${c.title} is set as your destination.", "已导航至你的 ${c.title}。"),
        ("${dr.name} is bringing your ${c.title}.", "${dr.name} 正在送来你的 ${c.title}。"),
        ("Your ${c.title} is on its way.", "你的 ${c.title} 已在送来的路上。"),
        ("${c.title} is off the books.", "已注销 ${c.title}。"),
        ("${dr.name} is on the payroll.", "已雇用 ${dr.name}。"),
    ):
        text = text.replace(original, localized)
    return _once(text, "t == null ? '' : String(t)", "t == null ? '' : clubZh(t)")


def _registry(text):
    text = _once(text, "const ART = {", _phone_js(REGISTRY, PREFIX) + "const ART = {")
    for attribute in ("title", "tagline", "badge", "splash"):
        text = text.replace(".textContent = ART." + attribute + ";", ".textContent = clubZh(ART." + attribute + ");")
    text = text.replace("document.title = ART.title;", "document.title = clubZh(ART.title);")
    return _once(text, "n.textContent = String(text);", "n.textContent = clubZh(text);")


def _rv(text):
    # Change complete UI literals, never model names, template keys or stored outfits.
    for en, zh in RV.items():
        text = text.replace('"' + en + '"', '"' + zh + '"')
    return text


def _rent_phone(text):
    from .estate_atlas import CHARS
    # Keep the original English text until VISE has accepted the additional texture.
    glyphs = ",".join("[%d]=%d" % (ord(char), i) for i, char in enumerate(CHARS))
    code = """
local clubGlyph = {%s}
local clubAtlas = nil
local clubHash = i32(vise.joaat("club_rent_zh"))
local clubRetry = 0
local function clubLoad()
    if clubAtlas or C.S.t < clubRetry then return end
    clubRetry = C.S.t + 4
    local ok, key = pcall(vise.gameui.picture_load, "rent/club_zh.png", "club_rent_zh")
    if ok and type(key) == "string" then clubAtlas = key end
end
""" % glyphs
    text = _once(text, "local function tw(t)", code + "\nlocal function tw(t)")
    text = _once(text, "    loadAtlas()\n    if not (open", "    loadAtlas()\n    if open and atlas then clubLoad() end\n    if not (open")
    start = text.index("local function tw(t)")
    end = text.index("local function textR(", start)
    region = text[start:end]
    region = _once(region, "for i = 1, #t do\n        local gl = fg.g[string.byte(t, i)]",
                   "for _, b in utf8.codes(t) do\n        local gl = fg.g[b]\n        if clubGlyph[b] then w += fpx continue end")
    region = _once(region, "for i = 1, #t do\n        local b = string.byte(t, i)", """for _, b in utf8.codes(t) do
        local cell = clubGlyph[b]
        if cell and clubAtlas then
            local u, v = (cell % 16) / 16, math.floor(cell / 16) / 16
            spr(clubAtlas, clubHash, x, y, fpx, fpx, c, a, u, v, u + 1/16, v + 1/16)
            x += fpx
            continue
        end""")
    region = region.replace("string.sub(t, 1, #t - 1)", "string.sub(t, 1, (utf8.offset(t,-1) or 1) - 1)")
    text = text[:start] + region + text[end:]
    # M.TABS is declared above the renderer. Translate it only when drawing it.
    text = _once(text, "textC(x, tabW, 66, name,", 'textC(x, tabW, 66, clubAtlas and ({"我的","附近","在售"})[i] or name,')
    start = text.index("local function header()")
    head, body = text[:start], text[start:]
    for en, zh in RENT.items():
        old = '"' + en + '"'
        body = body.replace(old, '(clubAtlas and "' + zh + '" or ' + old + ')')
    return head + body


def _rent(text):
    text = re.sub(r"\bF8\b", "F3", text)
    for en, zh in {
        "PROPERTY EDITOR   (Shift+F3: close)": "地产编辑器   Shift+F3 关闭",
        "F3: mark a property where you stand (at the front door)": "F3 在脚下标记物业（请站在店门口）",
        "F3 at a marked one: change its type      Backspace twice: remove it": "F3 更换类型，双击退格键删除",
        "Ctrl+F3: scan ": "Ctrl+F3 搜索周围 ",
        " m around you for shops and businesses": " 米内的商铺",
        "Ctrl+Backspace twice: take back what the last scan added": "按两次 Ctrl+退格键撤销上次扫描",
    }.items():
        text = text.replace('"' + en + '"', '"' + zh + '"')
    return _once(text, 'g.phone.app_add, "rentmod", "Properties"', 'g.phone.app_add, "rentmod", "房产"')


def translate(key, files):
    def change(path, patch):
        text = files[path].decode("utf-8-sig").replace("\r\n", "\n")
        files[path] = patch(text).encode("utf8")

    if key in ("real-garages", "leonida-registry"):
        for name in files:
            if name.endswith("/app.json"):
                data = json.loads(files[name])
                data["label"] = {**GARAGE, **REGISTRY}[data["label"]]
                files[name] = json.dumps(data, ensure_ascii=False, indent=2).encode("utf8")
            if name.endswith("/index.html"):
                change(name, lambda s: s.replace('lang="en"', 'lang="zh-CN"').replace(
                    ">Select</span>", ">选择</span>").replace(">Back</span>", ">返回</span>").replace(
                    "</head>", "<style>body{font-family:'Microsoft YaHei UI',sans-serif}</style></head>"))
        if key == "real-garages":
            change("scripts/real_garages_phone/apps/sunshine/index.html", _garage)
        else:
            change("scripts/phone_kit/leonida_registry/app.js", _registry)
    elif key == "that-rv-life":
        change("jobs/scripts/rv-safehouse/main.lua", _rv)
    elif key == "rent-mod":
        from .estate_atlas import PNG
        change("scripts/rent_mod.luau", _rent)
        change("scripts/lib/rent_phone.luau", _rent_phone)
        files["scripts/rent/club_zh.png"] = PNG
    return files
