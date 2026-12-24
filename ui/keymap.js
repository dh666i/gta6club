/* Keyboard and mouse diagram using the virtual keys accepted by the game runtime. */
(() => {
  "use strict";

  const encode = value => String(value ?? "").replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[ch]);
  const gestures = { "": "默认", tap: "点按", hold: "按住", long_press: "长按", double_tap: "双击", tap_hold: "短按或长按", toggle: "切换" };
  const keys = new Map();
  const names = new Map();

  function register(code, cap, token, vk, label = cap, aliases = []) {
    const spec = {code, cap, token, vk, label};
    keys.set(code, spec);
    [token, ...aliases].forEach(alias => names.set(alias.toLowerCase(), vk));
    return code;
  }

  for (let i = 0; i < 26; i++) {
    const letter = String.fromCharCode(65 + i);
    register("Key" + letter, letter, letter, 65 + i);
  }
  for (let i = 0; i < 10; i++) {
    register("Digit" + i, String(i), String(i), 48 + i);
    register("Numpad" + i, String(i), "Num" + i, 96 + i, "小键盘 " + i, ["Numpad" + i]);
  }
  for (let i = 1; i <= 12; i++) register("F" + i, "F" + i, "F" + i, 111 + i);
  [
    ["Escape","Esc","Esc",27,"Esc",["Escape"]], ["Backspace","Back","Backspace",8,"退格",["Back"]],
    ["Tab","Tab","Tab",9], ["CapsLock","Caps","CapsLock",20,"大写锁定",["Caps"]],
    ["Enter","Enter","Enter",13,"回车",["Return"]], ["NumpadEnter","Enter","Enter",13,"小键盘回车"],
    ["Space","Space","Space",32,"空格",["Spacebar"]],
    ["ShiftLeft","Shift","LShift",160,"左 Shift",["LeftShift","Left_Shift"]], ["ShiftRight","Shift","RShift",161,"右 Shift",["RightShift","Right_Shift"]],
    ["ControlLeft","Ctrl","LCtrl",162,"左 Ctrl",["LControl","LeftCtrl","Left_Ctrl"]], ["ControlRight","Ctrl","RCtrl",163,"右 Ctrl",["RControl","RightCtrl","Right_Ctrl"]],
    ["AltLeft","Alt","LAlt",164,"左 Alt",["LMenu","LeftAlt","Left_Alt"]], ["AltRight","Alt","RAlt",165,"右 Alt",["RMenu","RightAlt","Right_Alt"]],
    ["MetaLeft","Win","0x5B",91,"左 Windows"], ["MetaRight","Win","0x5C",92,"右 Windows"], ["ContextMenu","☰","0x5D",93,"应用菜单"],
    ["Backquote","~","Grave",192,"反引号",["Tilde","`"]], ["Minus","−","Minus",189,"减号",["-"]],
    ["Equal","=","Equals",187,"等号",["Plus","="]], ["BracketLeft","[","LBracket",219,"左方括号",["["]],
    ["BracketRight","]","RBracket",221,"右方括号",["]"]], ["Backslash","\\","Backslash",220,"反斜杠",["\\"]],
    ["Semicolon",";","Semicolon",186,"分号",[";"]], ["Quote","'","Quote",222,"引号",["'"]],
    ["Comma",",","Comma",188,"逗号",[","]], ["Period",".","Period",190,"句号",["Dot","."]], ["Slash","/","Slash",191,"斜杠",["/"]],
    ["PrintScreen","PrtSc","0x2C",44,"截屏"], ["ScrollLock","ScrLk","0x91",145,"滚动锁定"], ["Pause","Pause","0x13",19,"暂停 / Break"],
    ["Insert","Ins","Insert",45,"插入",["Ins"]], ["Home","Home","Home",36], ["PageUp","PgUp","PageUp",33,"向上翻页",["PgUp"]],
    ["Delete","Del","Delete",46,"删除",["Del"]], ["End","End","End",35],
    ["PageDown","PgDn","PageDown",34,"向下翻页",["PgDn"]],
    ["ArrowUp","↑","Up",38,"上方向键",["Arrow_Up"]], ["ArrowDown","↓","Down",40,"下方向键",["Arrow_Down"]],
    ["ArrowLeft","←","Left",37,"左方向键",["Arrow_Left"]], ["ArrowRight","→","Right",39,"右方向键",["Arrow_Right"]],
    ["NumLock","Num","0x90",144,"数字锁定"], ["NumpadMultiply","×","NumMultiply",106,"小键盘乘",["NumpadMultiply","Num*"]],
    ["NumpadAdd","+","NumAdd",107,"小键盘加",["NumpadAdd","NumPlus","Num+"]],
    ["NumpadSubtract","−","NumSubtract",109,"小键盘减",["NumpadSubtract","NumMinus","Num-"]],
    ["NumpadDecimal",".","NumDecimal",110,"小键盘小数点",["NumpadDecimal","Num."]],
    ["NumpadDivide","/","NumDivide",111,"小键盘除",["NumpadDivide","Num/"]],
    ["Mouse1","L","Mouse1",1,"鼠标左键",["LMB","LeftMouse"]], ["Mouse2","R","Mouse2",2,"鼠标右键",["RMB","RightMouse"]],
    ["Mouse3","●","Mouse3",4,"滚轮按下",["MMB"]], ["Mouse4","4","Mouse4",5,"鼠标侧键 4",["XButton1"]],
    ["Mouse5","5","Mouse5",6,"鼠标侧键 5",["XButton2"]], ["WheelUp","▴","WheelUp",14,"滚轮向上"], ["WheelDown","▾","WheelDown",15,"滚轮向下"]
  ].forEach(args => register(...args));
  Object.entries({shift:16, ctrl:17, control:17, alt:18, menu:18}).forEach(([name, vk]) => names.set(name, vk));
  const genericModifier = {160:16,161:16,162:17,163:17,164:18,165:18};
  const fixed = {F9:"性能面板", F10:"内核设置"};
  const shortNames = {
    MoveUp:"向前", MoveDown:"后退", MoveLeft:"向左", MoveRight:"向右", LookUp:"抬头", LookDown:"低头", LookLeft:"左看", LookRight:"右看",
    RT:"开火", LT:"瞄准", A:"跳跃", B:"躲避", X:"换弹", Y:"互动", LB:"武器", RB:"掩体", LS:"冲刺", RS:"回看", Menu:"暂停", View:"地图",
    DpadUp:"手机", DpadDown:"切换", DpadLeft:"向左", DpadRight:"向右", "LS+RS":"专注", "LT+DpadLeft":"换肩",
    DriverHorn:"鸣笛", DriverHeadlights:"车灯", DriverDuck:"躲藏",
    FlightPitchDown:"俯冲", FlightPitchUp:"爬升", FlightRollLeft:"左倾", FlightRollRight:"右倾", FlightYawLeft:"左转", FlightYawRight:"右转",
    FlightThrottleUp:"加速", FlightThrottleDown:"减速", FlightFire:"开火", FlightGear:"起落架",
    LeftStickUp:"向上", LeftStickDown:"向下", RightStickUp:"向上", RightStickDown:"向下",
    left_stick_drag:"拖左杆",right_stick_drag:"拖右杆",
  };
  const sceneNames = {
    on_foot:{LS:"奔跑",B:"蹲下",X:"换弹",LB:"收枪",RS:"机瞄",DpadDown:"小地图",DpadRight:"引爆"},
    car:{MoveUp:"油门",MoveDown:"刹车",MoveLeft:"左转",MoveRight:"右转",A:"手刹",RT:"开枪",LS:"氮气",Y:"下车",X:"近战",
      LeftStickUp:"作业车左摇杆向上",LeftStickDown:"作业车左摇杆向下",
      DriverHorn:"鸣笛",DriverHeadlights:"车灯",DriverDuck:"低头",LB:"收枪",DpadLeft:"左灯",DpadRight:"右灯",DpadDown:"小地图"},
    motorcycle:{MoveUp:"油门",MoveDown:"刹车",MoveLeft:"左转",MoveRight:"右转",LeftStickUp:"前压",LeftStickDown:"抬头",A:"手刹",RT:"开枪",Y:"下车",LB:"收枪"},
    bicycle:{MoveUp:"蹬车",MoveDown:"刹车",MoveLeft:"左转",MoveRight:"右转",A:"冲刺",B:"跳跃",LeftStickUp:"前倾",LeftStickDown:"后仰",Y:"下车"},
    flight:{FlightPitchDown:"前进",FlightPitchUp:"后退",FlightYawLeft:"左偏航",FlightYawRight:"右偏航",FlightRollLeft:"左滚转",FlightRollRight:"右滚转",
      FlightThrottleUp:"上升",FlightThrottleDown:"下降",FlightFire:"开火",FlightGear:"起落架",Y:"离开",DpadLeft:"电台",DpadDown:"小地图"},
    car_quick_select:{LB:"上一电台",RB:"下一电台",RightStickUp:"上选",RightStickDown:"下选"},
    menu:{A:"确认",B:"返回",LB:"上页",RB:"下页",DpadUp:"上",DpadDown:"下"}, phone:{B:"返回",RightStickUp:"上滑",RightStickDown:"下滑"}
  };
  function labelFor(scene,row) {
    return row.shortLabel ? (row.label||row.shortLabel) : sceneNames[scene]?.[row.key] || row.label;
  }

  function vkOf(name) {
    const n = name.toLowerCase();
    if (/^0x[\da-f]{1,2}$/.test(n)) return parseInt(n, 16);
    return names.get(n);
  }
  function tokens(text) {
    return String(text || "").split(",").map(s => s.trim()).filter(s => s && s.toLowerCase() !== "none").map(raw => {
      const [key, gesture = ""] = raw.split(":").map(s => s.trim());
      return {raw, key, vk:vkOf(key), gesture:gesture.toLowerCase()};
    });
  }
  function eventToken(e) {
    const spec = keys.get(e.code);
    if (spec) return spec.token;
    if (typeof e.key === "string" && vkOf(e.key) !== undefined) return e.key.length === 1 ? e.key.toUpperCase() : e.key;
    return null;
  }
  // Replace the primary or append an alternate without dropping another key's gesture.
  function assignValue(value, token, mode, gesture) {
    const old = tokens(value);
    const vk = vkOf(token);
    const found = old.find(t => t.vk === vk);
    const suffix = gesture === "keep" ? (found || old[0])?.gesture || "" : gesture;
    const next = token + (suffix ? ":" + suffix : "");
    if (mode === "primary") return [next, ...old.slice(1).filter(t => t.vk !== vk).map(t => t.raw)].join(", ");
    if (found) return old.map(t => t === found ? next : t.raw).join(", ");
    return [...old.map(t => t.raw), next].join(", ");
  }
  function overlaps(a,b) {
    return a.vk!==undefined && b.vk!==undefined && a.gesture===b.gesture &&
      (a.vk===b.vk || genericModifier[a.vk]===b.vk || genericModifier[b.vk]===a.vk);
  }

  // Keep intentional shared bindings from existing schemes. Validate changes before priority filtering.
  const opposing = new Map([["moveup","movedown"],["moveleft","moveright"]]);
  function conflicts(rows, before, includeOpposites=false) {
    const originals=new Map(before.map(row=>[row.key,tokens(row.value)]));
    const bindings=rows.flatMap(row=>tokens(row.value).map(token=>({row,token})));
    const result=[];
    for(const {row,token} of bindings){
      const unchanged=originals.get(row.key)?.some(old=>overlaps(old,token));
      const opposite=includeOpposites&&opposing.get(row.key.toLowerCase().replaceAll("_",""));
      if(unchanged&&!opposite)continue;
      for(const other of bindings){
        if(unchanged&&opposite!==other.row.key.toLowerCase().replaceAll("_",""))continue;
        if(row.key===other.row.key || !overlaps(token,other.token))continue;
        if(result.some(c=>c.row===other.row && c.other===row && overlaps(c.token,token)))continue;
        result.push({row,token,other:other.row});
      }
    }
    return result;
  }

  function resolve(rows, scene, warnings) {
    const byKey = new Map();
    for (const row of rows) {
      // Input precedence: a scene action beats an inherited
      // one; dedicated vehicle/aircraft actions supersede ordinary ones at equal scope.
      const priority = scene === "global" ? 1 : 1 + (/^(Driver|Flight)/.test(row.key) ? 1 : 0) + (row.inherited ? 0 : 2);
      for (const t of tokens(row.value)) {
        if (t.vk === undefined) continue;
        if (!byKey.has(t.vk)) byKey.set(t.vk, []);
        byKey.get(t.vk).push({...t, row, priority});
      }
    }
    for (const [vk, hits] of byKey) {
      const best = Math.max(...hits.map(h => h.priority));
      byKey.set(vk, hits.filter(h => h.priority === best || warnings.has(vk)));
    }
    return byKey;
  }

  const typing = [
    ["Escape",0.9,"F1","F2","F3","F4",0.45,"F5","F6","F7","F8",0.45,"F9","F10","F11","F12"],
    ["Backquote", ...Array.from("1234567890", n=>"Digit"+n), "Minus", "Equal", ["Backspace",2]],
    [["Tab",1.5], ...Array.from("QWERTYUIOP", n=>"Key"+n), "BracketLeft","BracketRight",["Backslash",1.5]],
    [["CapsLock",1.75], ...Array.from("ASDFGHJKL", n=>"Key"+n), "Semicolon","Quote",["Enter",2.25]],
    [["ShiftLeft",2.25], ...Array.from("ZXCVBNM", n=>"Key"+n), "Comma","Period","Slash",["ShiftRight",2.75]],
    [["ControlLeft",1.25],["MetaLeft",1.25],["AltLeft",1.25],["Space",6.25],["AltRight",1.25],["MetaRight",1.25],["ContextMenu",1.25],["ControlRight",1.25]]
  ];
  const navigation = [
    ["PrintScreen","ScrollLock","Pause"], ["Insert","Home","PageUp"], ["Delete","End","PageDown"],
    [], [1,"ArrowUp",1], ["ArrowLeft","ArrowDown","ArrowRight"]
  ];
  const pad = [
    "NumLock","NumpadDivide","NumpadMultiply","NumpadSubtract","Numpad7","Numpad8","Numpad9","NumpadAdd",
    "Numpad4","Numpad5","Numpad6","Numpad1","Numpad2","Numpad3","NumpadEnter","Numpad0","NumpadDecimal"
  ];
  const mouseKeys = ["Mouse1","Mouse2","WheelUp","Mouse3","WheelDown","Mouse5","Mouse4"];

  // Prefer a meaningful short name to clipping an action at an arbitrary character.
  const compactNames = {
    "暂停菜单":"暂停", "暂停备用键":"暂停", "菜单返回":"返回", "菜单确认":"确认", "菜单备用键":"菜单",
    "GHST 菜单":"GHST", "Menyoo 菜单":"修改", "成就记录":"成就", "性能面板":"性能", "性能统计":"性能",
    "内核设置":"设置", "巡警电台":"巡警", "Worldsmith 菜单":"布景", "Worldsmith 快捷操作":"操作",
    "Worldsmith 第一人称":"视角", "重新加载脚本扩展":"重载", "工程车自动切换使用":"作业",
    "锁定或释放光标":"光标", "第一人称视角":"视角", "切换载具视角回正":"回正", "脚本控制台":"脚本",
    "前进 / 压低机头":"前进","后退 / 抬高机头":"后退","上升 / 加大油门":"上升","下降 / 减小油门":"下降",
    "增加推力":"加速", "减小油门":"减速", "加大油门":"加速", "机头左转":"左转", "机头右转":"右转",
    "向左倾斜":"左倾", "向右倾斜":"右倾", "压低机头":"俯冲", "抬高机头":"爬升", "机载武器":"开火",
    "向左转向":"左转", "向右转向":"右转", "抬起支臂":"抬臂", "放下支臂":"降臂", "控制绳索":"绳索",
    "武器轮盘":"武器", "特殊能力":"能力", "射击辅助键":"射击", "瞄准辅助键":"瞄准", "按住慢走":"慢走",
    "按住拖动左摇杆":"左杆", "按住拖动右摇杆":"右杆", "拖左杆":"左杆", "拖右杆":"右杆",
    "鼠标模拟右摇杆":"右杆", "按住用鼠标转动右摇杆":"右杆", "按住并用鼠标转动右摇杆":"右杆",
    "按住用鼠标转动摇杆":"转杆", "按下左摇杆":"按左杆", "按下右摇杆":"按右杆"
  };
  const compactCaps = {PrtSc:"Prt",ScrLk:"Scr",Pause:"Pau",Home:"Hm",PgUp:"Pg↑",PgDn:"Pg↓",Enter:"↵",Back:"⌫",Shift:"⇧",Caps:"⇪"};
  function hintChoices(text) {
    const name = text.split(/、| · |[（(]| *\/ */)[0];
    const short = compactNames[name] || name.replace(/^(右摇杆|鱼竿|方向键?)向?([上下左右])$/, "向$2");
    const brief = short === "GHST" ? "GH" : short === "起落架" ? "起落" : short.slice(0,2);
    return [...new Set([name, short, brief, "…"])];
  }

  function fitKeys(board) {
    const context = document.createElement("canvas").getContext("2d");
    const cells = Array.from(board.querySelectorAll(".km-key"), button => ({
      button, symbol:button.querySelector(".km-symbol"), hint:button.querySelector(".km-key-hint")
    }));
    function fit() {
      if (!board.isConnected) return;
      // Read sizes first, then update all captions together, including after a bank switch.
      const labels = [];
      for (const {button, symbol, hint} of cells) {
        const width = button.clientWidth;
        if (!width) continue;
        const cap = keys.get(button.dataset.physical).cap;
        context.font = getComputedStyle(symbol).font;
        const key = context.measureText(cap).width <= width - 1 ? cap : compactCaps[cap] || cap;
        context.font = getComputedStyle(hint).font;
        const name = hintChoices(hint.dataset.name || "").find(value => context.measureText(value).width <= width - 3);
        labels.push([symbol, key], [hint, name || ""]);
      }
      for (const [label, text] of labels) if (label.textContent !== text) label.textContent = text;
    }
    const observer = new ResizeObserver(() => {
      if (!board.isConnected) observer.disconnect();
      else fit();
    });
    observer.observe(board);
    document.fonts.ready.then(fit);
    return fit;
  }

  function cap(code, units = 1) {
    const spec = keys.get(code);
    return '<button type="button" class="km-key" data-physical="' + code + '" style="--u:' + units +
      '" tabindex="-1"><span class="km-symbol">' + encode(spec.cap) +
      '</span><small class="km-key-hint" aria-hidden="true"></small></button>';
  }
  function bank(rows) {
    return rows.map(row => '<div class="km-row">' + row.map(key => {
      if (typeof key === "number") return '<span class="km-spacer" aria-hidden="true" style="--u:' + key + '"></span>';
      return Array.isArray(key) ? cap(...key) : cap(key);
    }).join("") + "</div>").join("");
  }

  function hardware() {
    return '<div class="km-stage" role="group" aria-label="可交互的键盘和鼠标；方向键移动，回车选择">' +
      '<div class="km-keyboard" role="group" aria-label="全尺寸键盘"><div class="km-bank km-mainbank">' + bank(typing) + '</div>' +
      '<div class="km-bank km-navbank">' + bank(navigation) + '</div>' +
      '<div class="km-bank km-numberbank"><div class="km-pad-title">数字键区</div><div class="km-numberpad">' + pad.map(key=>cap(key)).join("") +
      '</div></div></div><div class="km-mouse-bay"><div class="km-mouse" role="group" aria-label="鼠标">' +
      '<div class="km-mouse-body" aria-hidden="true"></div>' + mouseKeys.map(key=>cap(key)).join("") +
      '<div class="km-mouse-groove" aria-hidden="true"></div></div></div></div>';
  }
  const legend = '<div class="km-legend" aria-label="图例"><span class="km-l-direct">已设置</span><span class="km-l-inherited">沿用通用按键</span><span class="km-l-system">快捷键</span><span class="km-l-none">未分配</span></div>';

  function mount(root, opts) {
    let chosen = opts.chosen && keys.has(opts.chosen) ? opts.chosen : "KeyW";
    let actionTarget = null;
    let byKey;
    root.innerHTML = '<div class="km-compact-tabs" role="group" aria-label="键盘分区"><button type="button" data-bank="main">主键区</button><button type="button" data-bank="extra">导航与数字区</button></div><div class="km-scroll">' + hardware() + '</div>' + legend +
      '<div class="km-inspector" aria-label="所选键位详情" aria-live="polite"></div>';
    const details = root.querySelector(".km-inspector");
    const buttons = Array.from(root.querySelectorAll("[data-physical]"));
    const stage = root.querySelector(".km-stage");
    const fit = fitKeys(stage.querySelector(".km-keyboard"));
    const preview = document.createElement("span");
    preview.className = "km-preview";
    preview.setAttribute("aria-hidden","true");
    root.querySelector(".km-legend").append(preview);
    function showPreview(event) {
      const key = event.target.closest("[data-physical], [data-mouse-name]");
      preview.textContent = key?.title || "";
    }
    stage.addEventListener("pointerover",showPreview);
    stage.addEventListener("focusin",showPreview);
    stage.addEventListener("pointerleave",()=>{preview.textContent=""});
    stage.addEventListener("focusout",()=>{preview.textContent=""});
    function showBank(bank) {
      stage.dataset.bank = bank;
      fit();
      for (const b of root.querySelectorAll("button[data-bank]")) b.setAttribute("aria-pressed",String(b.dataset.bank===bank));
    }
    const initial=buttons.find(b=>b.dataset.physical===chosen);
    showBank(initial.closest(".km-navbank,.km-numberbank")?"extra":"main");
    const hitsFor = code => {
      const vk = keys.get(code).vk;
      return [...(byKey.get(vk)||[]), ...(byKey.get(genericModifier[vk])||[])];
    };
    const shortcuts={...fixed};
    if(opts.engine==="vodka")Object.assign(shortcuts,{F5:"工程车自动切换使用",F6:"锁定或释放光标",F7:"第一人称视角",
      F8:"切换载具视角回正",Insert:"重新加载脚本扩展",Backquote:"脚本控制台",BracketLeft:"降低瞄准灵敏度",BracketRight:"提高瞄准灵敏度"});
    for(const [key,label] of Object.entries(opts.extensionHotkeys||{})){
      if(key==="Ctrl+F5"){shortcuts.F5=[shortcuts.F5,"Ctrl+F5 "+label].filter(Boolean).join(" · ");continue}
      const spec=keys.has(key)?key:[...keys.values()].find(k=>k.token.toLowerCase()===key.toLowerCase()||k.code===key.replace(/\s+/g,""))?.code;
      if(spec)shortcuts[spec]=shortcuts[spec]?shortcuts[spec]+" · "+label:label;
    }
    const wheelLocked=code=>opts.wheel===false&&keys.get(code).code.startsWith("Wheel");
    function special(code, hits) {
      if (shortcuts[code]) return shortcuts[code];
      if (opts.wheel===false && (code==="WheelUp"||code==="WheelDown"))return "滚轮切换";
      if (!hits.length && opts.scene !== "global" && opts.scene !== "phone" && (code === "WheelUp" || code === "WheelDown"))
        return code === "WheelUp" ? "默认滚轮向左" : "默认滚轮向右";
      return "";
    }
    function update() {
      const rows=opts.rows();
      const warnings=new Set((opts.warnings?.()||[]).map(c=>c.token.vk));
      byKey = resolve(rows, opts.scene, warnings);
      const linked=new Set(hitsFor(chosen).map(hit=>hit.row.key));
      for (const btn of buttons) {
        const code = btn.dataset.physical, spec = keys.get(code), hits = hitsFor(code);
        const builtIn = special(code, hits);
        const signature=JSON.stringify([code===chosen,builtIn,warnings.has(spec.vk),warnings.has(genericModifier[spec.vk]),
          hits.map(h=>[h.row.key,h.row.label,h.row.shortLabel,h.gesture,h.row.inherited])]);
        btn.classList.toggle("km-related",code!==chosen&&hits.some(hit=>linked.has(hit.row.key)));
        if(btn.clubBinding===signature)continue;
        if(btn.clubBinding&&btn.clubActions!==hits.map(h=>h.row.key).join("|")&&window.ClubSurface&&!ClubSurface.quiet())
          btn.animate([{boxShadow:"inset 0 0 0 2px #adfff6",translate:"0 -2px"},{boxShadow:"inset 0 0 0 0 transparent",translate:"0 0"}],{duration:ClubSurface.times.page});
        btn.clubActions=hits.map(h=>h.row.key).join("|");btn.clubBinding=signature;
        const first = hits[0];
        btn.dataset.state = first ? (hits.every(h=>h.row.inherited) ? "inherited" : "direct") : (builtIn ? "system" : "none");
        btn.classList.toggle("km-conflict", warnings.has(spec.vk) || warnings.has(genericModifier[spec.vk]));
        const selected = code === chosen;
        btn.classList.toggle("km-selected", selected);
        btn.tabIndex = selected ? 0 : -1;
        btn.setAttribute("aria-pressed", String(selected));
        const text = first && (first.row.shortLabel || sceneNames[opts.scene]?.[first.row.key] || shortNames[first.row.key] || first.row.label.split(/[ /（(]/)[0]);
        btn.querySelector(".km-key-hint").dataset.name = text || builtIn;
        btn.classList.toggle("km-multiple", new Set(hits.map(h=>h.row.key)).size > 1);
        const actions = hits.map(h => labelFor(opts.scene,h.row)+(h.gesture?" · "+(gestures[h.gesture]||h.gesture):""));
        if (builtIn) actions.push(builtIn);
        btn.title = spec.label + " · " + (actions.length ? actions.join("、") : "未绑定");
        btn.setAttribute("aria-label", btn.title);
      }
      fit();
      const mouse=root.querySelector(".km-mouse-bay");
      let labels=mouse.querySelector(".km-mouse-labels");
      if(!labels){
        labels=document.createElement("div");labels.className="km-mouse-labels";
        mouse.append(labels);
      }
      labels.innerHTML=["Mouse1","Mouse2","Mouse3","Mouse4","Mouse5"].map((code,i)=>{
        const key=buttons.find(b=>b.dataset.physical===code);
        const name=key.title.split(" · ").slice(1).join(" · ").split("、")[0]
          .replace("开火 / 机载武器","开火")
          .replace("按住拖动左摇杆（钓鱼等操作）","拖左摇杆").replace("按住拖动右摇杆（钓鱼等操作）","拖右摇杆");
        return '<button type="button" data-mouse-name="'+code+'" title="'+encode(key.title)+'"><b>'+["左","右","中","4","5"][i]+'</b><span>'+encode(name)+'</span></button>';
      }).join("");
      const selected = keys.get(chosen), hits = hitsFor(chosen), builtIn = special(chosen, hits);
      const bindings = hits.map(h=>'<button type="button" class="km-binding" data-km-jump="'+encode(h.row.key)+'" title="查看该操作的全部键位">' +
        encode(labelFor(opts.scene,h.row)) + (h.gesture ? '<small>'+encode(gestures[h.gesture]||h.gesture)+'</small>' : '') + '</button>').join("");
      if (actionTarget) {
        const row=opts.rows().find(r=>r.key===actionTarget), name=row?labelFor(opts.scene,row):actionTarget;
        details.innerHTML='<div class="km-detail-label">图上改键</div><div class="km-detail-values"><strong>'+encode(name)+'</strong><small>选择键盘或鼠标上的一个按键。</small></div><button class="button" type="button" data-km-cancel>取消</button>';
      } else {
        details.innerHTML='<div class="km-detail-label"><kbd>'+encode(selected.cap)+'</kbd><span>'+encode(selected.label===selected.cap?"所选键位":selected.label)+'</span></div><div class="km-detail-values">' +
          (bindings || (builtIn ? "" : '<span class="km-free">未绑定操作</span>')) +
          (builtIn?'<span class="km-system-hint">'+encode(builtIn)+'</span>':'')+
          '</div><button type="button" class="button km-bind-button" data-km-assign'+(wheelLocked(chosen)?' disabled title="此内核使用滚轮切换"':'')+'>绑定操作</button>';
      }
    }
    root.testKey=code=>select(code,false);
    function select(code, openEditor) {
      const tile=buttons.find(b=>b.dataset.physical===code);
      if(tile.closest(".km-mainbank")) showBank("main");
      else if(tile.closest(".km-navbank,.km-numberbank")) showBank("extra");
      chosen=code; opts.remember(code); update();
      if (openEditor) edit(actionTarget);
    }
    function edit(preselect) {
      const rows = opts.rows(), spec = keys.get(chosen);
      if (!rows.length) return;
      if(wheelLocked(chosen))return;
      const wanted = preselect || hitsFor(chosen)[0]?.row.key || rows[0].key;
      const modal = document.querySelector("#modal"), body=modal.querySelector("#modal-body");
      const validKeys=Array.from(keys.values()).filter((s,index,all)=>all.findIndex(k=>k.vk===s.vk)===index&&(opts.wheel!==false||!s.code.startsWith("Wheel")));
      body.innerHTML = '<h2>编辑键位</h2><div class="km-edit-fields">' +
        '<label>目标操作<select class="select" id="km-action" aria-label="目标操作">'+rows.map(r=>'<option value="'+encode(r.key)+'"'+(r.key===wanted?" selected":"")+'>'+encode(labelFor(opts.scene,r))+'</option>').join("")+'</select></label>'+
        '<label>按键<select class="select" id="km-key" aria-label="绑定按键">'+validKeys.map(k=>'<option value="'+encode(k.token)+'"'+(k.vk===spec.vk?' selected':'')+'>'+encode(k.label)+'</option>').join("")+'</select></label>'+
        '<div class="km-capture-row"><button type="button" class="button" data-km-record>录入新按键</button><span role="status" data-km-record-status></span></div>'+
        (opts.alternates?'<label>设置方式<select class="select" id="km-mode" aria-label="设置方式"><option value="matched">更换所选按键</option><option value="primary">替换首个按键</option><option value="alternate">添加备用键</option></select></label>':'')+
        (opts.gestures?'<label>触发方式<select class="select" id="km-gesture" aria-label="触发方式"><option value="keep">沿用原触发方式</option>'+Object.entries(gestures).map(([v,t])=>'<option value="'+v+'">'+t+'</option>').join("")+'</select></label>':'')+'</div>' +
        '<div class="km-edit-summary"><span>修改后</span><kbd></kbd><button type="button" class="text-button" data-km-unbind>清除绑定</button></div><p class="km-warning" role="alert" hidden></p><div class="row-actions"><button class="button" type="button" data-km-dismiss>取消</button><button class="primary" type="button" data-km-swap hidden>交换按键</button><button class="primary" type="button" data-km-apply>应用</button></div>';
      const field = id=>body.querySelector("#km-"+id);
      let remove=false, recording=false;
      const row=()=>rows.find(r=>r.key===field("action").value);
      const allowsAlternates=()=>opts.alternates&&row().supportsAlternates!==false;
      const allowsWheel=()=>opts.wheel!==false&&row().supportsWheel!==false;
      const mode=field("mode");
      const matchVk=()=>hitsFor(chosen).find(hit=>hit.row.key===row().key)?.vk;
      function syncMode(){
        if(!mode)return;
        const hasMatch=matchVk()!==undefined;
        mode.options[0].disabled=!hasMatch;
        mode.value=hasMatch?"matched":preselect?"primary":"alternate";
        mode.dispatchEvent(new Event("input",{bubbles:true}));
      }
      function proposed(){
        const old=tokens(row().value), matched=matchVk(), next=field("key").value;
        const gesture=row().supportsGestures===false?"":field("gesture")?.value??"", vk=vkOf(next);
        if(remove)return old.filter(item=>matched!==undefined&&item.vk!==matched).map(item=>item.raw).join(", ")||"none";
        if(!allowsAlternates())return assignValue(old[0]?.raw,next,"primary",gesture);
        if(mode.value!=="matched")return assignValue(row().value,next,mode.value,gesture);
        return old.filter(item=>item.vk===matched||item.vk!==vk).map(item=>{
          if(item.vk!==matched)return item.raw;
          const suffix=gesture==="keep"?item.gesture:gesture;
          // A physical left/right modifier may stand for both sides in the file.
          const key=vk===spec.vk?item.key:next;
          return key+(suffix?":"+suffix:"");
        }).join(", ");
      }
      const swap=body.querySelector("[data-km-swap]");
      const apply=body.querySelector("[data-km-apply]");
      const warning=body.querySelector(".km-warning");
      let exchange;
      const preview=()=>{
        if(mode){mode.closest("label").hidden=!allowsAlternates()}
        if(field("gesture"))field("gesture").closest("label").hidden=row().supportsGestures===false;
        const keyField=field("key");
        for(const option of keyField.options)if(option.value.startsWith("Wheel"))option.disabled=!allowsWheel();
        if(keyField.selectedOptions[0]?.disabled){
          const current=tokens(row().value)[0]?.vk;
          keyField.value=validKeys.find(k=>k.vk===current&&!k.code.startsWith("Wheel"))?.token||"Space";
        }
        const value=proposed();
        const next=rows.map(r=>r===row()?{...r,value}:r);
        const problems=conflicts(next,rows);
        const kept=tokens(value);
        const removed=tokens(row().value).filter(old=>!kept.some(t=>overlaps(old,t)));
        exchange=null;
        if(problems.length===1&&removed.length===1){
          const {other,token}=problems[0];
          const replacement=tokens(other.value).map(t=>overlaps(t,token)?removed[0].raw:t.raw).join(", ");
          const swapped=next.map(r=>r===other?{...r,value:replacement}:r);
          if(!conflicts(swapped,rows).length&&!other.editValue&&!row().editValue)
            exchange={key:other.key,value:replacement};
        }
        warning.textContent=problems.map(p=>p.token.raw+" 已用于「"+labelFor(opts.scene,p.other)+"」").join("、");
        warning.hidden=!problems.length;
        swap.hidden=!exchange;
        apply.textContent=problems.length?"保留共用":"应用";
        apply.className=exchange?"button":"primary";
        body.querySelector(".km-edit-summary kbd").textContent=value==="none"?"未绑定":value;
        body.querySelector("[data-km-unbind]").textContent=matchVk()===undefined?"清空此操作":"移除所选键";
      };
      const capture=body.querySelector("[data-km-record]"),status=body.querySelector("[data-km-record-status]");
      function recorded(token,event){
        if(!token){status.textContent="请选择图中支持的按键。";return}
        event.preventDefault();event.stopPropagation();recording=false;remove=false;
        const select=field("key");select.value=token;select.dispatchEvent(new Event("input",{bubbles:true}));
        capture.textContent="重新录入";status.textContent="已录入 "+token;preview();
      }
      capture.onclick=()=>{recording=true;capture.focus();capture.textContent="等待输入…";status.textContent="在此按键或点击鼠标。"};
      capture.onkeydown=e=>{if(!e.repeat&&(recording||!["Tab","Escape","Enter"," "].includes(e.key)))recorded(eventToken(e),e)};
      capture.onpointerdown=e=>{
        if(recording){const token=["Mouse1","Mouse3","Mouse2","Mouse4","Mouse5"][e.button];recorded(token,e);
          if(e.button===0)capture.addEventListener("click",e=>{e.preventDefault();e.stopImmediatePropagation()},{once:true,capture:true})}
      };
      capture.oncontextmenu=e=>e.preventDefault();
      capture.onwheel=e=>{if(recording && allowsWheel() && e.deltaY)recorded(e.deltaY<0?"WheelUp":"WheelDown",e)};
      body.querySelector("[data-km-unbind]").onclick=()=>{remove=true;preview()};
      body.querySelector(".km-edit-fields").addEventListener("change",e=>{remove=false;if(e.target===field("action"))syncMode();preview()});
      body.querySelector("[data-km-dismiss]").onclick=()=>modal.close();
      swap.onclick=()=>{
        if(!exchange)return;
        opts.set(exchange.key,exchange.value);
        apply.click();
      };
      apply.onclick=()=>{
        const action=field("action").value, v=proposed();
        actionTarget=null;
        if (v!==rows.find(r=>r.key===action).value) opts.set(action,v);
        update(); modal.close();
      };
      syncMode();preview();modal.showModal();capture.focus({preventScroll:true});
    }
    root.addEventListener("click", e=>{
      const btn=e.target.closest("button");if(!btn)return;
      if(btn.dataset.mouseName)select(btn.dataset.mouseName,true);
      else if(btn.dataset.physical) select(btn.dataset.physical,true);
      else if(btn.dataset.bank) {
        window.ClubTools.switchTab(root,btn,()=>{
          showBank(btn.dataset.bank);
          const current=buttons.find(b=>b.dataset.physical===chosen);
          if (!current.getClientRects().length) select(btn.dataset.bank==="main"?"KeyW":"ArrowUp",false);
        },".km-scroll");
      }
      else if(btn.dataset.kmJump) opts.jump(btn.dataset.kmJump);
      else if(btn.hasAttribute("data-km-assign")) edit(null);
      else if(btn.hasAttribute("data-km-cancel")) { actionTarget=null; update(); }
    });
    root.addEventListener("keydown",e=>{
      const from=e.target.closest("[data-physical]");
      const vec={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[e.key];
      if(!from||!vec)return;
      e.preventDefault();
      const center=b=>{const r=b.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]};
      const [x,y]=center(from);let best,score=Infinity;
      for(const b of buttons) {
        if(!b.getClientRects().length)continue;
        const [bx,by]=center(b), dx=bx-x,dy=by-y;
        const forward=dx*vec[0]+dy*vec[1], sideways=Math.abs(dy*vec[0]-dx*vec[1]);
        if(forward<=3 || sideways>forward*1.5)continue;
        const rank=forward+sideways*3;
        if(rank<score){best=b;score=rank}
      }
      if(best){select(best.dataset.physical,false);best.focus()}
    });
    update();
    return {
      update,
      target(action) {
        actionTarget=action;update();
        root.scrollIntoView({block:"center"});
        const btn=buttons.find(b=>b.dataset.physical===chosen);if(btn)btn.focus({preventScroll:true});
      }
    };
  }
  window.ClubKeymap = {mount, eventToken, assignValue, labelFor, vkOf, conflicts};
})();

