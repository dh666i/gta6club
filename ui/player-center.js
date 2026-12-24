window.ClubCenter=(()=>{
"use strict";
const $=s=>document.querySelector(s), get=(key,d)=>{try{return JSON.parse(localStorage.getItem(key))??d}catch{return d}};
const save=(key,v)=>localStorage.setItem(key,JSON.stringify(v));
const offline=()=>get("club-offline",false)||navigator.onLine===false;
const aliases={wj:"挖掘机",wjj:"挖掘机",wajueji:"挖掘机",挖机:"挖掘机",挖决机:"挖掘机",dy:"钓鱼",diaoyu:"钓鱼",钓渔:"钓鱼",xc:"显存",xiancun:"显存",xgq:"修改",xiugaiqi:"修改",hc:"缓存",huancun:"缓存",hz:"画质",huazhi:"画质",jp:"键鼠",js:"键鼠",aj:"按键",cd:"存档",cundang:"存档",kz:"扩展",kjj:"快捷键",dt:"地图",ditu:"地图",连机:"联机",lj:"联机",fz:"帧生成",cs:"插帧",gx:"更新",xk:"显卡",dlss:"dlss"};
const alphabet="abcdefghjklmnopqrstwxyz";
const pinyinOrder=new Intl.Collator("zh-CN-u-co-pinyin");
const breaks=Array.from("阿八擦搭蛾发噶哈击喀拉妈拿哦趴七然撒他挖西压匝");
const initialsCache=new Map();
function initials(text){
 if(initialsCache.has(text))return initialsCache.get(text);
 const result=text.replace(/[\u3400-\u9fff]/g,c=>{
   let i=breaks.length-1;
   while(i>0&&pinyinOrder.compare(c,breaks[i])<0)i--;
   return alphabet[i]||""
 });
 if(initialsCache.size>=1200)initialsCache.clear();
 initialsCache.set(text,result);
 return result
}
function match(text,q){
 if(Object.hasOwn(aliases,q))return text.includes(aliases[q]);
 if(text.includes(q))return true;
 if(/^[a-z]{2,}$/.test(q)&&initials(text).includes(q))return true;
 if(/^[a-z0-9]{4,}$/.test(q)){
   return (text.match(/[a-z0-9]+/g)||[]).some(w=>w.length===q.length&&[...q].filter((x,i)=>w[i]!==x).length===1)
 }
 return false
}
let onPage=()=>{},endGame=()=>{},showLobby,openTool,searchTools=[];
function init({api,esc,main,modal,notify,render,confirmBox,icon,requestClose,current,blocked}){
 const body=$("#modal-body"), rpc=(op,args={},file)=>api("playerCenter",{...args,op},file);
 let locked=false, timer,active="",prev="",now=current(),history=[],forward=[],jump=false;
 const nav={home:"游戏面板",graphics:"画质与性能",trainer:"游戏扩展",keys:"键鼠映射",saves:"本地存档",lan:"联机模式",map:"互动地图",career:"我的生涯",performance:"实测帧率",cache:"编译缓存",settings:"检测与诊断",verify:"文件校验",about:"关于与更新"};
 const extras={performance:"pulse",career:"user-circle",settings:"pulse",map:"map-trifold",lan:"broadcast",about:"info",home:"squares-four"};
 const base=["verify","saves","cache","graphics","keys","trainer"];
 const btn=(id,title,hot=false)=>'<button type="button" class="'+(hot?'primary':'button')+'" data-cmd="'+esc(id)+'">'+esc(title)+'</button>';
 const chk=(id,txt,on)=>'<label class="pc-check"><input type="checkbox" value="'+esc(id)+'" '+(on?'checked':'')+'>'+esc(txt)+'</label>';
 const row=(a,b)=>'<div class="pc-row"><span>'+esc(a)+'</span><strong>'+esc(b)+'</strong></div>';
 const help=s=>'<p class="help">'+esc(s)+'</p>';
 const items=()=>[...body.querySelectorAll(".pc-check input:checked")].map(n=>n.value);
 const dispatch=async f=>{
   if(locked)return;
   locked=true;
   let n=setTimeout(()=>{if(active&&modal.open)modal.classList.add("pc-working")},380);
   try{await f()}catch(e){
     if(modal.open&&active){
       const error=$("#pc-msg");if(error)error.textContent=e.message;
     }else notify(e.message,true)
   }finally{clearTimeout(n);locked=false;modal.classList.remove("pc-working")}
 };
 function panel(title,html,actions={},foot="",back=true){
   clearInterval(timer);active=title;
   body.innerHTML='<section class="pc"><header>'+(back?btn("back","返回"):"")+'<h2>'+esc(title)+'</h2>'+btn("close","关闭")+'</header><div class="pc-scroll">'+html+'</div><div role="status" id="pc-msg"></div><footer>'+foot+'</footer></section>';
   modal.classList.add("pc-dialog");
   if(!modal.open)modal.showModal();
   const page=body.querySelector(".pc");
   page.onclick=e=>{
     const key=e.target.closest("[data-cmd]")?.dataset.cmd;
     if(!key)return;
     if(key==="close"&&!locked)return modal.close();
     dispatch(()=>key==="back"?hub():actions[key]?.());
   };
   if(!ClubSurface.quiet())page.animate([{opacity:.5,translate:"0 5px"},{opacity:1,translate:"0 0"}],{duration:150});
 }
 modal.addEventListener("close",()=>{if(!modal.open){active="";clearInterval(timer);modal.classList.remove("pc-dialog")}});
 modal.addEventListener("cancel",e=>{if(active&&locked)e.preventDefault()});
 async function done(text,reload=true){
   modal.close();if(reload&&!blocked())await render(current(),true);
   notify(text)
 }
 const tools=[
  ["library","存档保护","退游备份 · 分支","archive-box",library],
  ["profiles","换机与迁移","转移个人资料","folder-open",profiles],
  ["group","扩展组合","开关 · 依赖 · 文件","puzzle-piece",groups],
  ["cards","操作卡","按键反查 · 教学图","keyboard",cards],
  ["compare","键位对照","差异 · 分场景应用","sliders-horizontal",compare],
  ["report","运行分析","显存 · 插帧 · 缓存","pulse",report],
  ["daily","每日探索","生成今日路线","map-trifold",daily],
  ["lobby","好友大厅","准备 · 共享目标","broadcast",lobby],
  ["pins","版本锁定","保留稳定版本","stack",pins],
  ["network","启动与下载","离线 · 限速 · 快捷方式","download-simple",network],
  ["custom","首页布局","拖动排序 · 固定入口","squares-four",custom],
  ["tips","快捷操作","窗口 · 键鼠操作","info",tips]
 ];
 const pinyin=["cundangbaohu","huanjiyuqianyi","kuozhanzuhe","caozuoka","jianweiduizhao","yunxingfenxi","meiritansuo","haoyoudating","banbensuoding","qidongyuxiazai","shouyebuju","kuaijiecaozuo"];
 searchTools=tools.map(([id,name,note],i)=>({name,page:"tool/"+id,kind:"玩家工具",keywords:note+" "+pinyin[i]}));
 openTool=id=>{
   const tool=tools.find(v=>v[0]===id);
   if(tool&&!blocked())return dispatch(tool[4])
 };
 function hub(){
   panel("玩家工具",'<div class="pc-grid">'+tools.map(([key,title,note,ic])=>'<button class="pc-tile" data-cmd="'+key+'">'+icon(ic)+'<span>'+title+'<small>'+note+'</small></span></button>').join("")+'</div>',Object.fromEntries(tools.map(([k,,,,fn])=>[k,fn])),"",false)
 }
 $("#tools-shortcut").onclick=()=>{if(!modal.open&&!blocked())hub();else notify("请先完成当前操作。")};
 function tips(){
   panel("快捷操作",row("全局搜索 · 支持 wj、dy、xc、xgq","Ctrl + K")+row("搜索本页","Ctrl + F")+row("返回和前进","鼠标侧键")+row("显示比例","Ctrl + 滚轮")+row("恢复默认比例","Ctrl + 0")+row("快捷菜单","右键卡片或侧栏")+row("退出当前窗口或返回","Esc")+row("创建游戏快捷方式","工具 → 启动与下载")+help("游戏目录、游戏主程序和换机包都可以直接拖到窗口。"));
 }
 async function network(){
   const o=await rpc("prefs"),rules=await rpc("rules");
   panel("启动与下载",chk("offline","离线启动，暂停自动检查更新",!!o.offline)+chk("priority","游戏优先，游玩时限制组件下载速度",o.priority!==false)+chk("exit","正常退出游戏后关闭 Club",o.exit)+
     '<div class="pc-row">组件下载限速<select id="pc-speed">'+[0,1,2,5,10,20,50].map(n=>'<option value="'+n+'" '+(n===(o.speed||0)?"selected":"")+'>'+(n?n+" MiB/s":"不限速")+'</option>').join("")+'</select></div>'+
     help("离线游玩需要已经安装内核和所需组件。主动下载、联机和在线地图仍需要网络。")+
     (o.suggest?help("系统盘空间较少，建议迁至 "+o.suggest):"")+
     Object.entries(rules.issues||{}).map(([k,v])=>row(k,v)).join(""),
     {shortcut:async()=>{await api("window.playShortcut");$("#pc-msg").textContent="已创建开始游戏的桌面快捷方式。"},
      apply:async()=>{
       const v=items();
       let opts={priority:v.includes("priority"),offline:v.includes("offline"),exit:v.includes("exit"),speed:+$("#pc-speed").value};
       await rpc("options",opts);save("club-offline",opts.offline);save("club-after",opts.exit);await done("偏好已保存",false)
      }},btn("shortcut","创建桌面快捷方式")+btn("apply","保存",true))
 }
 async function library(){
   const o=await rpc("storage");
   const actions={
    after:async()=>{await rpc("options",{after:!o.after});await library()},
    mirror:async()=>{const mirror=await rpc("folder");if(mirror){await rpc("options",{mirror});await library()}},
    retry:async()=>{await rpc("mirror");await library()},
    remove:async()=>{await rpc("options",{mirror:""});await library()},
    accept:async()=>{await rpc("accept");await library()},
    restore:async()=>{const id=o.last;panel("恢复正常备份",help("还原前会备份当前进度。"),{yes:async()=>{await api("restore",{id});await done("已恢复存档")}},btn("yes","确认恢复",true))},
    create:async()=>{let name=$("#pc-branch").value.trim();if(!name)throw Error("请先为新分支取名。");await rpc("branch",{name,create:true});await library()}
   };
   let rows="";
   Object.entries(o.branches).forEach(([name,id],i)=>{
     if(name===o.current)return;
     actions["s"+i]=()=>panel("切换到 "+name,help("当前进度会先保存到「"+o.current+"」，然后读入选中分支。"),{go:async()=>{await rpc("branch",{name});await done("已切换至 "+name)}},btn("go","保存并切换",true));
     rows+='<div class="pc-row">'+esc(name)+btn("s"+i,"切换")+"</div>"
   });
   panel("存档保护",btn("after",o.after?"退游备份已开启":"开启退游备份",!o.after)+help("仅在正常退出且进度有变化时备份。异盘副本写入失败会保留本地备份。")+
     (o.warning?'<div class="pc-warn">'+esc(o.warning)+'</div>'+(o.warning.includes("副本")?btn("retry","重新写入副本"):btn("accept","确认当前进度并另存"))+(o.last?btn("restore","恢复正常备份"):""):"")+
     row("第二份备份",o.mirror||"未设置")+btn("mirror","选择备份盘")+(o.mirror?btn("remove","停止复制"):"")+
     row("当前分支",o.current)+rows+'<div class="pc-row"><input id="pc-branch" maxlength="20" placeholder="新分支名称">'+btn("create","从当前进度创建")+"</div>",actions)
 }
 const parts={saves:"游戏存档",graphics:"画质设置",keyboard:"当前键鼠映射",mods:"扩展开关、组合和帧生成偏好",map:"地图收藏与进度",career:"生涯记录"};
 async function profiles(){
   const o=await rpc("storage");
   panel("换机与迁移",row("本机资料",o.folder)+help("迁移到本机另一块磁盘时，保留原件。请先关闭游戏，确保有足够的可用空间。")+btn("move","迁移本机资料")+
     '<h3>导出换机包</h3><div class="pc-cols">'+Object.entries(parts).map(([k,t])=>chk(k,t,true)).join("")+'</div>'+help("迁移包不包含游戏文件、扩展程序或登录凭据。新电脑的内核和显卡需要与设置兼容。"),
     {move:async()=>{
       const path=await rpc("folder");if(!path)return;
       panel("确认迁移",help("当前玩家的本地资料将复制到 "+path+"。完成后保留原目录，迁移期间请勿关闭程序。"),{go:async()=>{const folder=await rpc("move",{path});await done("迁移完成 · "+folder);location.reload()}},btn("go","开始复制与校验",true))
      },load:()=>loadPack(),save:async()=>{
         const result=await rpc("save",{parts:items(),folders:get("club-map-view",{}).folders||{}});
         if(result)await done("已导出换机包",false)
      }},btn("load","导入换机包")+btn("save","导出所选",true))
 }
 async function loadPack(file){
   const p=await rpc("load",{},file);if(!p)return;
   panel("导入换机包",help("选择需要恢复的内容。已有存档会先备份，再还原所选进度。请仅使用自己的换机包。")+p.parts.map(k=>chk(k,parts[k],true)).join(""),
    {go:async()=>{
       const result=await rpc("load",{apply:true,path:p.path,parts:items()});
       if(result.folders){
         const old=get("club-map-view",{});save("club-map-view",{...old,folders:{...old.folders,...result.folders}})
       }
       await done(result.messages.join(" · "))
    }},btn("go","确认导入",true))
 }
 async function pins(){
   const [rows,prefs,rules]=await Promise.all([rpc("locks"),rpc("prefs"),rpc("rules")]);
   panel("锁定已安装版本",help("选中后暂停常规更新。已知兼容性提醒仍会显示。")+rows.filter(r=>r.ready||r.installed||prefs.pins?.includes(r.id)).map(r=>chk(r.id,r.name+"  "+(r.version||""),prefs.pins?.includes(r.id))+help(r.advisory||rules.notes?.[r.id]||r.changeNote||"")).join(""),
    {save:async()=>{await rpc("options",{pins:items()});await done("已保存锁定状态")}},btn("save","保存",true))
 }
 async function groups(){
   const o=await rpc("catalog");
   const actions={
    add:async()=>{await rpc("options",{group:$("#pc-name").value,enabled:items()});await groups()},
    apply:async()=>{
      const enabled=items(),p=await rpc("checkCombo",{enabled});
      if(!p.enable.length&&!p.disable.length){$("#pc-msg").textContent="已经在使用这组扩展。";return}
      const names=list=>list.map(x=>p.names[x]).join("、")||"无";
      panel("确认切换组合",row("开启",names(p.enable))+row("关闭",names(p.disable))+
        (p.download.length?row("需要下载",names(p.download))+help(p.bytes?"已知下载大小约 "+Math.ceil(p.bytes/1048576)+" MB。":"部分组件未报告大小。"):"")+
        help("先准备所需文件，再切换开关。已下载的组件会保留。"),{yes:async()=>{
          await rpc("combo",{enabled,download:p.download});await done("组合已应用，下次启动生效")
        }},btn("yes",p.download.length?"下载并切换":"确认切换",true))
    },
    files:()=>panel("文件与依赖",help("未登记的文件只做提示。共用文件会显示所有已知使用者。")+Object.entries(o.owners).map(([k,v])=>row(k,v.join("、"))).join("")),
    cleanup:async()=>{await rpc("combo",{enabled:o.enabled.filter(x=>!o.unused.includes(x)&&o.items[x])});await done("已关闭闲置依赖，文件保留。")}
   };
   let chips="";
   Object.entries(o.groups).forEach(([name,ids],i)=>{
     chips+=btn("g"+i,name);
     actions["g"+i]=()=>{for(const e of body.querySelectorAll("input[type=checkbox]"))e.checked=ids.includes(e.value);$("#pc-name").value=name}
   });
   actions.remove=async()=>{await rpc("options",{group:$("#pc-name").value,remove:true});await groups()};
   panel("扩展组合",help("选择组合预览开关，再点应用。未勾选的受管扩展会关闭，已登记的依赖会自动联动。")+
     chips+'<div class="pc-cols">'+Object.entries(o.items).map(([id,title])=>chk(id,title,o.enabled.includes(id))).join("")+'</div>'+
     '<div class="pc-row"><input maxlength="28" placeholder="保存为新的组合" id="pc-name">'+btn("add","保存组合")+btn("remove","移除")+"</div>"+
     (o.unused.length?help("闲置依赖 · "+o.unused.join("、"))+btn("cleanup","关闭闲置依赖"):""),
     actions,btn("files","查看文件与依赖")+btn("apply","应用开关",true))
 }


 async function report(){
   const r=await rpc("report"),m=r.metrics,rules=await rpc("rules"),actions={};
   const presets=(rules.graphics||[]).map((plan,i)=>{
     actions["v"+i]=()=>panel(plan.name,help("会修改列出的画质项，下次启动生效。")+Object.entries(plan.graphics).map(([k,v])=>row(k,String(v))).join(""),{go:async()=>{await rpc("picture",{plan});await done("画质已应用")}},btn("go","确认应用",true));
     return btn("v"+i,plan.name)
   }).join("");
   panel("运行分析",r.warnings.map(x=>'<p class="pc-warn">'+esc(x)+'</p>').join("")+
     row("显卡",r.context.显卡||"尚未识别")+row("供电",r.context.供电||"未记录")+
     (m.pairs?row("原始帧 → 显示帧",m.raw+" → "+m.display+" FPS")+row("同一时间段的显示帧倍率",m.multiplier+"×")+row("实际生成帧占比",m.share+"%")+help("倍率按同时包含原始帧和生成帧的有效样本计算。原始帧较低时，操作延迟仍可能明显。"):help("暂无完整的帧生成采样。"))+
     '<h3>显存趋势</h3>'+((m.growth||[]).map(v=>row(v.minute+" 分钟",v.used+" MiB")).join("")||help("需至少 5 分钟显存记录。"))+
     (m.delta!=null?row("本局变化",(m.delta>0?"+":"")+m.delta+" MiB"):"")+
     '<h3>重新编译线索</h3>'+help(!r.baseline?"正常退出游戏后建立对照记录。":r.changes.length?"与上次退出相比有变化的项目包括 "+r.changes.join("、")+"。是否重编译由内核决定。":"未发现内核、驱动、显示模式或已记录缓存的明显变化。")+
     r.history.map(h=>row(h.build[0]+" · "+(h.mods.join("、")||"无扩展"),h.fps?Math.round(h.fps)+" FPS":"未采样")).join(""),
     {...actions,perf:()=>{modal.close();return render("performance")}},presets+btn("perf","查看实测曲线"))
 }
 const tokens=v=>String(v||"").split(",").map(x=>x.trim()).filter(x=>x&&!/^(none|unbound|off)$/i.test(x));
 const pretty=v=>tokens(v).map(k=>({Mouse1:"鼠标左键",Mouse2:"鼠标右键",Mouse3:"鼠标中键",Mouse4:"鼠标侧键 1",Mouse5:"鼠标侧键 2",Up:"↑",Down:"↓",Left:"←",Right:"→",Space:"空格",Enter:"回车",WheelUp:"滚轮上",WheelDown:"滚轮下"})[k]||k).join(" / ");
 async function cards(){
   const [keys,rules]=await Promise.all([rpc("keyCards"),rpc("rules")]);
   const scenes=keys.scenes.filter(s=>s.bindings.length);
   let print=[];
   panel("操作卡",'<div class="pc-row"><select aria-label="操作场景" id="pc-scene">'+scenes.map((s,i)=>'<option value="'+i+'">'+esc(s.label)+'</option>').join("")+'</select><input id="pc-filter" type="search" placeholder="Xbox 按钮或动作"></div>'+help(keys.status)+'<div id="pc-card"></div>',
   {picture:async()=>{
      if(!print.length)throw Error("没有匹配的操作。");
      const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");
      const rows=print.slice(0,80);canvas.width=1280;canvas.height=390+rows.length*96;
      const gradient=ctx.createLinearGradient(0,0,canvas.width,canvas.height);
      gradient.addColorStop(0,"#392038");gradient.addColorStop(1,"#0d2138");ctx.fillStyle=gradient;ctx.fillRect(0,0,1280,canvas.height);
      ctx.fillStyle="#ffb28e";ctx.font="bold 32px Microsoft YaHei";ctx.fillText("GTA 6 Club     /     键鼠操作卡",68,80);
      ctx.fillStyle="#ffffff";ctx.font="bold 62px Microsoft YaHei";ctx.fillText(scenes[+$("#pc-scene").value].label,64,174);
      ctx.font="34px Microsoft YaHei";ctx.fillStyle="#ded5f0";ctx.fillText($("#pc-card .help")?.textContent||"",64,246,1150);
      rows.forEach(([n,v],i)=>{
        const y=290+96*i;
        ctx.fillStyle=i%2?"#ffffff08":"#ffffff10";ctx.fillRect(54,y,1172,92);
        ctx.font="38px Microsoft YaHei";ctx.fillStyle="#f4f2ff";ctx.fillText(n,86,y+60,660);
        ctx.font="bold 40px Microsoft YaHei";ctx.fillStyle="#93e9dd";ctx.textAlign="right";ctx.fillText(v,1192,y+60,410);ctx.textAlign="left"
      });
      ctx.font="30px Microsoft YaHei";ctx.fillStyle="#efbbad";ctx.fillText("迟迟制作     ·     本图使用当前玩家的按键设置",68,canvas.height-38);
      if(await api("savePoster",{card:true,jpeg:canvas.toDataURL("image/jpeg",.9).split(",")[1]}))notify("操作卡已保存")
    },compact:()=>compare("compact")},btn("compact","无小键盘适配")+btn("picture","保存图片",true));
   const repaint=()=>{
     const section=scenes[+$("#pc-scene").value],q=$("#pc-filter").value.toLowerCase().trim();
     const binds=section.bindings, norm=s=>s.toLowerCase().replaceAll("_","");
     const buttons={DpadUp:"十字键 ↑",DpadDown:"十字键 ↓",DpadLeft:"十字键 ←",DpadRight:"十字键 →",MoveUp:"左摇杆 ↑",MoveDown:"左摇杆 ↓",MoveLeft:"左摇杆 ←",MoveRight:"左摇杆 →",LookUp:"右摇杆 ↑",LookDown:"右摇杆 ↓",LookLeft:"右摇杆 ←",LookRight:"右摇杆 →",LS:"LS",RS:"RS",Menu:"菜单",View:"视图"};
     const assigned=new Set();
     const rows=binds.map(b=>{
       const key=Object.keys(keys.pad).find(k=>[norm(keys.native?keys.aliases[k]||k:k),norm(k)].includes(norm(b.key)));
       if(key)assigned.add(key);
       const pad=buttons[key]||key;
       return [b.label+(pad&&!pad.includes("摇杆")?" · "+pad:""),pretty(b.value),key]
     });
     if(q){
       for(const [k,value] of Object.entries(keys.pad)){
         if(!assigned.has(k))rows.push([(buttons[k]||k)+" · 基础映射",pretty(value),k])
       }
     }
     if(q||section.id==="global")for(const [key,name] of Object.entries(keys.hotkeys||{}))rows.push([name,key,key]);
     const exact=rows.filter(([n,v,k])=>v&&q&&k?.toLowerCase()===q);
     print=exact.length?exact:rows.filter(([n,v,k])=>v&&(!q||[n,v,k,buttons[k]].join(" ").toLowerCase().includes(q)));
     const lesson=rules.lessons?.[section.id]||({work:"先进入驾驶座。用油门和刹车移动车辆，再用支臂操作键。",fishing:"需要转动摇杆时，按住对应的拖动键，再移动鼠标。",flight:"直升机先升空，再压低机头前进或抬高机头后退。前倾时配合上升保持高度。",car:"先查看油门和刹车，工程车的支臂请切换到工程车场景。",menu:"选择和返回按当前菜单绑定显示。",on_foot:"在水中可对照本场景的游泳与移动按键。"})[section.id]||"优先使用场景中的专用动作。";
     $("#pc-card").innerHTML=help(lesson)+(print.map(([n,v])=>row(n,v)).join("")||help("未找到按键，试试 A、B 或 RT。"))
   };
   $("#pc-scene").onchange=$("#pc-filter").oninput=repaint;repaint()
 }
 async function compare(mode){
   const keys=await api("keyboard"),rules=await rpc("rules");
   const bindings=[...keys.scenes,{id:"mouse",label:"鼠标",bindings:keys.mouse||[]}].flatMap(s=>s.bindings.map(b=>({...b,scene:b.bindingScene||s.id,section:s.label})));
   const incoming=async plan=>{
     const p=await rpc("keyPreview",plan?{plan}:{});if(p)preview(p.changes)
   };
   const preview=changes=>{
     const mapped=changes.map(change=>[change,bindings.find(b=>b.key===change.key&&b.scene===change.scene)]);
     if(!mapped.length)return panel("键位对照",help("没有需要调整的键位。"));
     let draw;
     panel("键位对照",help("绿色为新增，橙色为更改，红色为同场景重复键。取消勾选可保留当前设置。")+
      '<select id="pc-section"><option value="">全部场景</option>'+[...new Set(changes.map(c=>c.scene))].map(id=>'<option value="'+esc(id)+'">'+esc(mapped.find(([c])=>c.scene===id)?.[1]?.section||id)+'</option>').join("")+'</select><div id="pc-keyboard" aria-label="键盘差异预览"></div><div id="pc-diff"></div>',
      {apply:async()=>{
        const selected=items().map(i=>changes[+i]);
        if(!selected.length)throw Error("请先勾选修改项。");
        await api("saveKeys",{changes:selected,engine:keys.engine,variant:keys.variant,stickLayout:keys.stickLayout});await done("键位已保存")
      }},btn("apply","应用勾选项",true));
     draw=()=>{
      const chosen=$("#pc-section").value,colors=new Map();
      const id=x=>x.trim().toLowerCase().replace(/^control$/,"ctrl").replace(/^escape$/,"esc");
      const chosenKeys=changes.filter(c=>!chosen||chosen===c.scene);
      const paint=(v,state)=>tokens(v).map(id).forEach(x=>colors.set(x,Math.max(colors.get(x)||0,state)));
      $("#pc-diff").innerHTML=mapped.map(([c,b],i)=>{
        if(chosen&&chosen!==c.scene)return "";
        const future=bindings.filter(other=>other.scene===c.scene&&other.key!==c.key).map(other=>chosenKeys.find(x=>x.key===other.key&&x.scene===other.scene)||other);
        const conflict=future.some(other=>tokens(c.value).some(v=>tokens(other.value).map(id).includes(id(v))));
        const active=conflict?3:tokens(b?.value).length?2:1;
        paint(b?.value,2);paint(c.value,active);
        return '<div class="pc-key '+(conflict?"bad":tokens(b?.value).length?"changed":"new")+'">'+chk(i,(b?.label||c.key)+"   "+(b?.value||"无")+" → "+c.value+(conflict?" · 重复":""),!conflict)+'</div>'
      }).join("")
      const rows=["Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12","1 2 3 4 5 6 7 8 9 0 Backspace","Tab Q W E R T Y U I O P","CapsLock A S D F G H J K L Enter","Shift Z X C V B N M Up","Ctrl Alt Space Left Down Right Mouse1 Mouse2 Mouse3"];
      const names=new Set(rows.join(" ").split(" ").map(id));
      const spare=[...colors.keys()].filter(x=>!names.has(x));
      if(spare.length)rows.push(spare.join(" "));
      $("#pc-keyboard").innerHTML=rows.map(r=>"<div>"+r.split(" ").map(k=>'<kbd class="pc-key '+(["","new","changed","bad"][colors.get(id(k))||0])+'">'+esc(pretty(k))+'</kbd>').join("")+"</div>").join("")
     };$("#pc-section").onchange=draw;draw()
   };
   const compact=async()=>{
     const mods=await rpc("compactKeys");
     const pool=["U","O","I","J","K","L","P","M","B","N","7","8","9","0","Y","H","V","X","Z","C","G","R","T"];
     const changes=[],used=new Set([...bindings.flatMap(b=>tokens(b.value)),...Object.keys(keys.extensionHotkeys||{})].map(k=>k.toUpperCase()));
     for(const b of bindings){
       if(b.readonly||b.disabled||b.inherited||!/(?:num(?:pad)?_?(?:[0-9.+*/-]|multiply|divide|add|subtract|plus|minus|decimal))/i.test(b.value))continue;
       const local=new Set(bindings.filter(c=>c.scene===b.scene||c.scene==="global").flatMap(c=>tokens(c.value)).map(x=>x.toUpperCase()).concat(changes.filter(c=>c.scene===b.scene).map(c=>c.value),Object.keys(keys.extensionHotkeys||{})));
       const free=pool.find(k=>!used.has(k))||pool.find(k=>!local.has(k));if(!free)continue;
       used.add(free);changes.push({key:b.key,scene:b.scene,value:[...tokens(b.value).filter(x=>!/^num/i.test(x)),free].join(", "),inherit:false})
     }
     const pref=await rpc("prefs");
     panel("无小键盘适配",help("可调整的扩展菜单会避开数字小键盘。游戏键位可单独检查后应用。")+
       row("菜单调整",mods.join("、")||"当前无需调整")+row("游戏键位候选",changes.length+" 项"),{
       enable:async()=>{if(pref.compact)await rpc("options",{compact:false});else await rpc("compactKeys",{apply:true});await done(pref.compact?"已取消避让，保留已改键位":"已为支持的菜单避开数字小键盘")},
       keys:()=>preview(changes)},btn("enable",pref.compact?"取消菜单避让":"菜单避开小键盘")+(changes.length?btn("keys","对照游戏键位",true):""))
   };
   if(mode==="compact")return compact();
   const actions={compact,load:()=>incoming(),save:async()=>{if(await rpc("exportKeys"))notify("键位方案已导出")}};
   const presets=(rules.bindings||[]).map((plan,i)=>{actions["p"+i]=()=>incoming(plan);return btn("p"+i,plan.name)}).join("");
   panel("键位对照",help("导入含键鼠设置的 .club 文件后，按场景选择要保留的改动。")+btn("compact","无小键盘适配")+presets,actions,btn("save","导出当前键位")+btn("load","选择方案",true))
 }
 async function daily(){
   const d=await rpc("daily"),m=await api("mapCatalog");
   const rows=d.ids.map(k=>m.places.find(p=>p.id===k)).filter(Boolean);
   panel((d.title||"今日探索")+" · "+d.day,help("按北京时间每日更新。相同地点库生成相同挑战，沿途可以在地图里记录完成情况。")+
     rows.map(p=>row(p.name,m.state.done.includes(p.id)?"已探索":p.area||"待探索")).join(""),
    {route:async()=>{await api("mapRoute",{points:d.ids,previous:m.state.route});modal.close();await render("map")}},btn("route","替换当前路线并查看",true))
 }
 let entry;
 async function lobby(){
   if(!entry||current()!=="lan"){
     modal.close();await render("lan");entry=window.clubJoinPanel;
   }
   entry=window.clubJoinPanel;
   if(!entry)throw Error("请先打开联机模式。");
   let state=await rpc("room",{name:entry.name()});
   if(!state.me){
     return panel("好友准备大厅",help("先在联机模式创建好友房间，或粘贴朋友发来的完整邀请。双方均需支持准备大厅。")+'<input id="pc-invite" placeholder="粘贴 Club6 邀请" maxlength="512">',
       {connect:async()=>{
         const code=$("#pc-invite").value.trim(),[invite,kernel,version,protocol]=code.split("~");
         const own=await api("lanStatus");
         if(protocol&&protocol!==own.version)throw Error("联机组件不一致，请双方先更新 Club。");
         if(!invite.startsWith("Club6-"))throw Error("请粘贴完整邀请。");
         await rpc("room",{name:entry.name(),invite,code});
         entry.code=code;save("club-room-last",0);
         await lobby()
       }},btn("connect","进入大厅",true))
   }
   let last=state.start,seen=false,refreshing=false;
   const room=args=>rpc("room",args);
   const paint=v=>{
     if(!v.me||!$("#pc-team"))return;
     state=v;
     const rows=v.rows.filter(r=>r.name);
     const mismatch=rows.some(r=>r.core!==v.me.core||r.protocol!==v.me.protocol||r.core.includes("未安装"));
     $("#pc-team").innerHTML=row("房间状态",v.host?"房主 · "+rows.length+" 人":v.connected?"已连接"+(v.rtt!=null?" · 回应 "+v.rtt+" ms":""):"等待房主回应")+
       rows.map((r,i)=>row(r.name+(i===0?" · 房主":""),(r.core||"未检查")+" · "+(r.ready?"已准备":"未准备"))+
       (r.proposal?btn("adopt"+i,"采用 "+r.name+" 的地图目标"):"")).join("")+
       row("内核与联机组件",!v.connected||!rows.length?"连接后核对":mismatch?"版本不同或缺少内核":"已连接成员版本一致")+
       row("地图共享",Object.keys(v.shared||{}).length?"已收到共享内容":"尚未分享");
     $("#pc-team").querySelectorAll("button").forEach(b=>b.onclick=async e=>{e.stopPropagation();await room({share:rows[+b.dataset.cmd.slice(5)].proposal})});
     const r=body.querySelector("[data-cmd=ready]");r.textContent=v.me.ready?"取消准备":"我已准备";
     const go=body.querySelector("[data-cmd=go]");if(go)go.disabled=!v.connected;
   };
   const launch=async()=>{
     const guest=state.code||entry.code;
     if(!state.host&&!guest)throw Error("请退出大厅，重新粘贴邀请。");
     if(!state.host&&!state.connected)throw Error("正在等待房主回应。");
     if(state.host)await room({start:true});
     modal.close();await entry.play(state.host?null:guest)
   };
   panel("好友准备大厅",'<div id="pc-team"></div>'+help("准备后，房主可以通知大家进入游戏。仅分享所选路线、目标和相关完成标记。")+
     btn("share","分享当前路线")+btn("meet","分享手动集合点")+btn("load","接收共享目标"),{
       ready:async()=>{paint(await room({ready:!state.me.ready}))},
       leave:async()=>{await room({leave:true});modal.close()},
       meet:async()=>{
         const point=get("club-map-view",{}).manual;
         if(!point)throw Error("先在互动地图上右键标记一个集合点。");
         paint(await room({share:{point}}));$("#pc-msg").textContent="已发送手动标记，未共享实时位置。"
       },
       share:async()=>{const m=await api("mapProgress"),route=m.route.slice(0,8);if(!route.length)throw Error("请先在地图上设置路线。");
         const done=route.filter(id=>m.done.includes(id)),folders=get("club-map-view",{}).folders||{};
         paint(await room({share:{route,done,target:route.filter(id=>!done.includes(id)).slice(0,1),markers:route.filter(id=>folders[id])}}));$("#pc-msg").textContent="已发送前 8 个途经点内的共享信息。"},
       load:async()=>{const shared=state.shared;
         if(shared?.point){
           return panel("好友集合点",help("接受后会将地图定位到好友手动分享的地点，保留现有路线。"),{accept:async()=>{
             save("club-map-view",{...get("club-map-view",{}),center:shared.point,manual:shared.point,selected:null,follow:false,zoom:4});modal.close();await render("map")
           }},btn("accept","在地图查看",true))
         }
         if(!shared?.route?.length)throw Error("还没有可接收的路线。");
         const map=await api("mapCatalog");
         const names=keys=>(keys||[]).map(id=>map.places.find(p=>p.id===id)?.name||id).join("、");
         panel("共同探索",row("下一站",names(shared.target))+row("好友标记",names(shared.markers))+row("已完成",names(shared.done))+help(names(shared.route)),{
           accept:async()=>{await api("mapRoute",{points:shared.route,previous:map.state.route});await done("已接收路线，保留个人探索进度。")}
         },btn("accept","替换当前路线",true))},
       go:launch},(!state.host?btn("leave","离开大厅"):"")+btn("ready","我已准备")+btn("go",state.host?"通知并开始":"独立加入",true));
   paint(state);
   timer=setInterval(async()=>{
     if(refreshing||locked||active!=="好友准备大厅")return;
     refreshing=true;
     try{
       const v=await room({});
       if(!v.me||active!=="好友准备大厅")return;
       paint(v);
       if(!v.host&&v.connected&&v.start>last&&v.me.ready&&!seen){
         seen=true;last=v.start;
         panel("房主已开始",help("内核与组件将在加入前再次核对。"),{play:launch},btn("play","准备并加入",true))
       }
     }catch(e){if($("#pc-msg"))$("#pc-msg").textContent=e.message}
     finally{refreshing=false}
   },1200)
 }


 function custom(){
   const list=[...new Set([...order(),...base,...Object.keys(extras).filter(k=>k!=="home")])];
   const paint=()=>{
     panel("首页布局",help("拖动排序，前六项显示在游戏面板。也可以点击置顶。")+
       '<div class="pc-layout">'+list.map((k,i)=>'<div class="pc-row" data-position="'+i+'" draggable="true"><span>'+(i+1)+'　'+nav[k]+'</span>'+btn("pin"+i,i===0?"首位":"置顶")+'</div>').join("")+'</div>',
       {...Object.fromEntries(list.map((k,i)=>["pin"+i,()=>move(i,0)])),reset:()=>{save("club-grid",base);return done("已恢复默认布局")},apply:()=>{save("club-grid",list.slice(0,6));return done("已保存首页布局")}},btn("reset","恢复默认")+btn("apply","保存",true));
     let index;
     for(const r of body.querySelectorAll("[data-position]")){
       r.ondragstart=e=>{index=+r.dataset.position;e.dataTransfer.setData("text/plain",index)};
       r.ondragover=e=>e.preventDefault();
       r.ondrop=e=>{e.preventDefault();e.stopPropagation();if(Number.isInteger(index))move(index,+r.dataset.position)}
     }
   };
   function move(i,j){list.splice(j,0,list.splice(i,1)[0]);paint()}
   paint()
 }
 function order(){
   const value=get("club-grid",base);
   return Array.isArray(value)&&value.length===6&&new Set(value).size===6&&value.every(k=>base.includes(k)||Object.hasOwn(extras,k)&&k!=="home")?value:base
 }
 function decorate(){
   const grid=main.querySelector(".dashboard-tools");
   if(!grid||grid.dataset.arranged)return;
   grid.dataset.arranged="1";
   const nodes=order().map(k=>{
     const el=grid.querySelector('[data-page="'+k+'"]');
     if(el)return el;
     const fresh=grid.querySelector(".dashboard-tool").cloneNode(true);
     fresh.dataset.page=k;
     fresh.querySelector("b").textContent=nav[k];
     fresh.querySelector("small").textContent="打开"+nav[k];
     const image=fresh.querySelector(".ic");if(image)image.className="ic i-"+extras[k];
     return fresh
   });
   grid.replaceChildren(...nodes)
 }
 new MutationObserver(decorate).observe(main,{childList:true,subtree:true});
 const quick={saves:library,keys:cards,trainer:groups,graphics:report,performance:report,lan:lobby,map:daily,home:custom,about:pins,cache:report};
 function pop(e){
   const b=e.target.closest(".dashboard-tool,.nav-item");
   if(!b||blocked()||modal.open)return;
   e.preventDefault();dispatch(quick[b.dataset.page]||hub)
 }
 document.addEventListener("contextmenu",pop);
 onPage=p=>{
   if(p===now)return;
   if(!jump){history.push(now);forward=[];if(history.length>36)history.shift()}
   prev=now;now=p;jump=false
 };
 const go=async back=>{
   if(blocked()||modal.open)return;
   const key=(back?history:forward).pop();if(!key)return;
   (back?forward:history).push(now);jump=true;await render(key)
 };
 window.addEventListener("mouseup",e=>{if(e.button===3||e.button===4){e.preventDefault();void go(e.button===3)}});
 // A full-screen handoff can temporarily shrink the WebView. Only explicit
 // user input should change the scale we return to when the window grows.
 const savedZoom=get("club-zoom",1);
 let preferredZoom=Number.isFinite(savedZoom)&&savedZoom>0?Math.max(.8,Math.min(1.6,savedZoom)):1;
 const zoomLimit=()=>Math.max(.8,Math.min(1.6,innerWidth/740,innerHeight/520));
 function fitZoom(event){
   if(document.hidden||!innerWidth||!innerHeight)return;
   const next=Math.min(preferredZoom,zoomLimit());
   if(next===ClubSurface.zoom())return;
   document.body.style.zoom=next;
   document.body.style.setProperty("--club-zoom",next);
   if(event?.type!=="resize")window.dispatchEvent(new Event("clubzoomchange"));
 }
 function zoom(change){
   const current=ClubSurface.zoom();
   if(change>0&&current>=zoomLimit())return;
   preferredZoom=change?Math.max(.8,Math.min(1.6,Math.round(current*10+change)/10)):1;
   fitZoom();
   save("club-zoom",preferredZoom)
 }
 window.addEventListener("wheel",e=>{if(e.ctrlKey&&!modal.open){e.preventDefault();zoom(e.deltaY<0?1:-1)}},{passive:false});
 window.addEventListener("keydown",e=>{
   if(e.ctrlKey&&e.code==="Digit0"){e.preventDefault();zoom(0)}
   if(e.ctrlKey&&e.code==="KeyF"){
     e.preventDefault();
     const field=(modal.open?modal:main).querySelector("input[type=search]");
     if(field){field.focus();field.select()}else if(!modal.open)$('[data-studio="search"]').click()
   }
   if(e.key==="Escape"&&modal.open&&modal.classList.contains("pc-dialog")&&!locked&&active!=="玩家工具"&&!$("[aria-expanded=true],#club-options:popover-open")){
     e.preventDefault();hub();return
   }
   if(e.key==="Escape"&&!e.defaultPrevented&&!modal.open&&!$(".club-starting,.is-pressed,[aria-expanded=true],#club-options:popover-open")&&!e.target.closest("input,textarea,select,[role=slider],#keymap-display"))void go(true)
 });
 window.addEventListener("clubDrop",e=>dispatch(async()=>{
   const file=e.detail;if(blocked()||modal.open)return;
   if(/\.clubmove$/i.test(file.name))return loadPack(file);
   const list=await rpc("detect",{},file);
   if(!list.length)throw Error("未找到可用的游戏，请拖入游戏主程序。");
   const actions={};
   panel("选择游戏目录",list.map((dir,i)=>{
     actions["d"+i]=async()=>{await api("chooseGame",{directory:dir});await done("已选择游戏目录")};
     return btn("d"+i,dir)
   }).join(""),actions)
 }));
 endGame=()=>{
   fitZoom();
   if(get("club-after",false))setTimeout(async()=>{if(!blocked()&&!modal.open&&!(await api("runtime")).running&&(await api("sessionStatus")).last?.status==="completed")await requestClose()},3500)
 };
 showLobby=()=>dispatch(lobby);
 // Run before resize handlers measure lists and open menus.
 window.addEventListener("resize",fitZoom,true);
 document.addEventListener("visibilitychange",fitZoom);
 window.addEventListener("pageshow",fitZoom);
 fitZoom();
 void rpc("prefs").then(p=>{if(!p)return;save("club-offline",!!p.offline);save("club-after",!!p.exit);if(p.suggest||p.warning){
     const tool=$("#tools-shortcut");
     tool.classList.add("pc-attention");tool.title=p.warning||"空间较少，建议迁移至 "+p.suggest;
     if(!sessionStorage.getItem(tool.title)){sessionStorage.setItem(tool.title,"1");notify(tool.title+" · 点击玩家工具查看。",!!p.warning)}
   }}).catch(()=>{})
}
return {init,match,offline,tools:()=>searchTools,open:id=>openTool?.(id),page:p=>onPage(p),exitGame:()=>endGame(),lobby:()=>showLobby?.()}
})();

