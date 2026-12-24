(() => {
"use strict";
const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const icon = name => '<i class="ic i-'+name+'" aria-hidden="true"></i>';
const size = n => !Number.isFinite(n) ? "—" : n >= 1073741824 ? (n/1073741824).toFixed(1)+" GB" : n >= 1048576 ? (n/1048576).toFixed(1)+" MB" : n >= 1024 ? Math.round(n/1024)+" KB" : n+" B";
const time = t => {const date=t&&new Date(t);return date&&!isNaN(date)?date.toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}):""};
const btn = (id,label,ico,primary=false,attrs="") => '<button type="button" class="'+(primary?"primary":"button")+'" data-tool="'+id+'" '+attrs+'>'+(ico?icon(ico):"")+esc(label)+'</button>';
const route = (id,label) => '<button type="button" class="text-button" data-page="'+esc(id)+'">'+esc(label)+icon("arrow-up-right")+'</button>';
const panel = (title,content,action="") => '<section class="glass panel local-panel"><div class="panel-head"><h2>'+esc(title)+'</h2>'+action+'</div>'+content+'</section>';
const head = (title,action="") => '<header class="page-head" aria-label="'+esc(title)+'操作"><button type="button" class="text-button" data-page="settings">'+icon("arrow-left")+'检测与诊断</button><div class="row-actions">'+action+'</div></header>';
const row = (label,value) => '<div class="light-row"><span>'+esc(label)+'</span><strong>'+esc(value || "未读取到")+'</strong></div>';
const note = msg => '<p class="help">'+esc(msg)+'</p>';
const listPositions = new Map();
const activeLists = new WeakMap();

// Remember a focused control before replacing a fragment, including an enhanced native select.
function keepFocus(root) {
 const active = document.activeElement;
 if (!active || !root.contains(active)) return () => {};
 const field = active.matches(".choice-button") ? active.parentElement.querySelector("select") : active;
 const attrs = [...field.attributes].filter(a => a.name === "id" || a.name === "name" || a.name.startsWith("data-"));
 if (!attrs.length) return () => {};
 const selector = field.tagName + attrs.map(a => "["+a.name+'="'+CSS.escape(a.value)+'"]').join("");
 return () => queueMicrotask(() => {
   if (!root.isConnected || active.isConnected || (document.activeElement !== document.body && document.activeElement !== root)) return;
   let next = root.querySelector(selector);
   if(next?.tagName === "SELECT") next = next.parentElement.querySelector(".choice-button") || next;
   if(next && !next.disabled) next.focus({preventScroll:true});
 });
}
function tabs(key, values, selected) {
 return '<div class="local-tabs" data-view-group="'+key+'" role="group" aria-label="切换视图">'+values.map(([id,label]) =>
   '<button type="button" class="seg'+(id===selected?" active":"")+'" data-local-tab="'+esc(id)+'" aria-pressed="'+(id===selected)+'">'+esc(label)+'</button>').join("")+'</div>';
}
function watchSize(root,fn) {
 root.dataset.pagedList="";
 activeLists.set(root,fn);
}
const reducedMotion=()=>document.body.classList.contains("reduce-motion")||matchMedia("(prefers-reduced-motion: reduce)").matches;
const glide={duration:ClubSurface.times.menu,easing:"cubic-bezier(.18,.84,.26,1)"};
function slideContent(root,direction,axis="X") {
 if(!root||!direction||reducedMotion())return;
 root.getAnimations().forEach(animation=>animation.cancel());
 root.animate([{opacity:.55,transform:"translate"+axis+"("+Math.sign(direction)*12+"px)"},
               {opacity:1,transform:"translate"+axis+"(0)"}],glide);
}
function switchTab(root,button,paint,contentSelector) {
 const tabs=[...button.parentElement.querySelectorAll("button[aria-pressed]")];
 const previous=tabs.find(tab=>tab.getAttribute("aria-pressed")==="true");
 if(previous===button)return;
 const before=previous&&ClubSurface.layoutRect(previous), key=[...button.attributes].find(a=>a.name.startsWith("data-"));
 paint();
 const selected=key&&root.querySelector("["+key.name+'="'+CSS.escape(key.value)+'"]');
 selected?.focus({preventScroll:true});
 if(reducedMotion())return;
 slideContent(root.querySelector(contentSelector),tabs.indexOf(button)-tabs.indexOf(previous));
 if(!before||!selected)return;
 const after=ClubSurface.layoutRect(selected);
 if(!after.width)return;
 selected.classList.add("tab-arrival");
 const animation=selected.animate([
   {transform:"translate("+(before.x-after.x)+"px,"+(before.y-after.y)+"px) scaleX("+before.width/after.width+")",opacity:.9},
   {transform:"none",opacity:0}
 ],{...glide,pseudoElement:"::after"});
 animation.onfinish=animation.oncancel=()=>selected.classList.remove("tab-arrival");
}
function paged(root,key,items,show,{empty="暂无记录。",rows=52,table="",revealIndex=-1,emptyAction=""}={}) {
 if (!root) return;
 let page = 0;
 let anchor = revealIndex>=0?revealIndex:listPositions.get(key)||0;
 let capacity = 0;
 function visibleRows() {
   const main=root.closest("main"),panel=root.closest(".panel");
   const bottom=main?ClubSurface.layoutRect(main).bottom-parseFloat(getComputedStyle(main).paddingBottom):innerHeight/ClubSurface.zoom()-12;
   const inset=panel?parseFloat(getComputedStyle(panel).paddingBottom)+parseFloat(getComputedStyle(panel).marginBottom)+5:8;
   const space=bottom-ClubSurface.layoutRect(root).top-(main?.scrollTop||0)-inset;
   const rowHeight=root.id==="saveRows"?Math.max(60,rows):typeof rows==="function"?rows():rows;
   const reserve=table?40:0;
   const allFit=items.length*rowHeight+reserve<=space;
   const columns=root.id==="saveRows"&&matchMedia("(min-width:1520px) and (min-aspect-ratio:2/1)").matches?2:1;
   return columns*Math.max(1,Math.floor((space-reserve-(allFit?0:46))/rowHeight));
 }
 function paint() {
   capacity = visibleRows();
   anchor=Math.max(0,Math.min(items.length-1,anchor));
   page=Math.floor(anchor/capacity);
   const count=Math.max(1,Math.ceil(items.length/capacity));
   page=Math.min(count-1,Math.max(0,page));
   listPositions.set(key,anchor);
   const start=page*capacity, list=items.slice(start,start+capacity);
   const content=list.map((item,i)=>show(item,start+i)).join("");
   const restore=keepFocus(root);
   const body=!list.length?ClubSurface.empty(esc(empty),emptyAction):table?
     '<div class="local-table"><table>'+table+'<tbody>'+content+'</tbody></table></div>':'<div class="local-list">'+content+'</div>';
   const bar=count>1?'<nav class="local-pager" aria-label="列表分页"><button class="button" type="button" data-step="-1"'+(!page?" disabled":"")+' aria-label="上一页">'+icon("caret-left")+'</button><span role="status">第 '+(page+1)+' / '+count+' 页</span><button class="button" type="button" data-step="1"'+(page+1>=count?" disabled":"")+' aria-label="下一页">'+icon("caret-right")+'</button></nav>':"";
   root.innerHTML=body+bar;
   restore();
 }
 root.onclick = e => {
   const b=e.target.closest("button[data-step]");
   if(!b||b.disabled)return;
   const step=Number(b.dataset.step);
   anchor=(page+step)*capacity; paint();
   slideContent(root.firstElementChild,step);
   const next=root.querySelector('[data-step="'+b.dataset.step+'"]:not(:disabled)')||root.querySelector("[data-step]:not(:disabled)");
   next?.focus({preventScroll:true});
 };
 paint();
 watchSize(root,()=>{if(capacity!==visibleRows())paint()});
}
let sizeFrame=0;
ClubSurface.onLayout(()=>{
 if(!sizeFrame)sizeFrame=requestAnimationFrame(()=>{
   sizeFrame=0;
   for(const root of document.querySelectorAll("[data-paged-list]"))activeLists.get(root)?.();
 });
});
let componentGroup="engine";
const hasUpdate=item=>item.versionState==="update"&&!!item.candidate&&!item.sourceIssue;
function components(root,initial,ops,initialGroup=componentGroup) {
 let data=initial||{}, group=initialGroup, working=false, timer=0;
 componentGroup=group;
 const groups=[["engine","内核"],["extensions","扩展"],["graphics","图形组件"]];
 const section=id=>["vodka","larp","larp-amd"].includes(id)?"engine":["dlss","fsr","streamline"].includes(id)?"graphics":"extensions";
 const inProgress=()=>["waiting","downloading","verifying","applying"].includes(data.job?.state);
 const phase={waiting:"准备中",downloading:"下载中",verifying:"正在校验",applying:"正在切换",done:"组件已就绪",error:"更新失败"};
 const button=(op,label,item,primary=false)=>btn(op,label,null,primary,'data-id="'+esc(item.id)+'"'+(working||inProgress()?' disabled':''));
 function versionHint(item){
   if(item.advisory)return "已暂停问题版本 · "+item.advisory;
   if(item.repairFiles)return item.changeNote;
   if(item.changeNote&&item.candidate)return item.candidate.version+" · "+item.changeNote;
   if(item.downloadIssue)return item.downloadIssue;
   if(item.localOnly)return "已安装";
   const c=item.candidate;
   if(item.sourceIssue)return c?"本地记录 "+c.version+" · 在线版本未核实":"在线版本未核实";
   switch(item.versionState){
     case "install":return c.version;
     case "update":return "新版 "+c.version;
     case "replace":return "可选择 "+c.version;
     case "switch":return "可换用简体中文版";
   }
   if(item.versionState==="current")return "已是最新版";
   if(item.versionState==="ahead")return "本地版本较新";
   if(item.versionState==="authorNewer")return "作者发行版 "+item.official;
   return "";
 }
 function render() {
   const restore=keepFocus(root);
   const updates=(data.items||[]).filter(hasUpdate);
   const sections=updates.length?[["updates","可更新 · "+updates.length],...groups]:groups;
   if(!sections.some(([id])=>group===id))group=componentGroup="engine";
   const job=data.job||{};
   const task=job.state?[(data.items||[]).find(r=>r.id===job.id)?.name,job.paused?"已暂停":job.message||phase[job.state],
     job.state==="downloading"&&job.size?size(job.received)+" / "+size(job.size):""].filter(Boolean).join(" · "):"";
   const issue=job.state==="error"?task:data.checkError;
   const feedback=inProgress()?task:data.checking?"正在检查更新…":issue||task||
     (data.checkedAt?"上次检查 "+time(data.checkedAt*1000):"尚未检查更新");
   root.innerHTML=panel("组件更新",tabs("versions",sections,group)+'<div data-components-list></div><div class="component-feedback"><span class="help" role="status">'+esc(feedback)+'</span>'+
     (issue&&issue===feedback?'<button class="text-button" data-action="copyIssue" data-issue="组件下载或更新" data-detail="'+esc(issue)+'">复制反馈</button>':'')+'</div>',
     '<div class="row-actions">'+btn("versions",data.checking?"正在检查…":"检查更新","arrow-clockwise",false,data.checking||working?"disabled":"")+'</div>');
   const items=group==="updates"?updates:(data.items||[]).filter(item=>section(item.id)===group);
   if(group==="graphics")items.push(...(data.libraries||[]));
   paged(root.querySelector("[data-components-list]"),"updates-"+group,items,item=>{
     if(!item.id)return '<div class="list-line component-line"><span><b>'+esc(item.name)+'</b><small>'+esc(item.version||"未就绪")+'</small></span><small>'+ (item.name.startsWith("Direct3D")?"随内核更新":"随启动器更新")+'</small></div>';
     const c=item.candidate;
     const detail=[item.ready?item.version:"尚未安装",versionHint(item)].filter(Boolean).join(" · ");
     const label=!item.ready?"下载":item.versionState==="update"?"更新":item.repairFiles?"补齐文件":item.versionState==="switch"?"切换版本":"使用此版";
     let actions=(!item.ready||hasUpdate(item)||item.repairFiles||["switch","replace"].includes(item.versionState))&&c?button("install",label,item,true):"";
     if(item.ready&&item.rollback)actions+=button("rollback","回退",item);
     if(item.ready&&item.restore&&item.rollbackToBase===false)actions+=button("restore","恢复默认",item);
     return '<div class="list-line component-line"><span><b>'+esc(item.name)+'</b><small title="'+esc(detail)+'">'+esc(detail)+'</small></span><div class="row-actions">'+actions+'</div></div>';
   },{rows:72});
   restore();
   clearTimeout(timer);
   if(data.checking||inProgress())timer=setTimeout(refresh,850);
 }
 let request=0;
 async function refresh(){
   if(!root.isConnected||working)return;
   const ticket=++request;
   try{
     const next=await ops.api("componentStatus");
     if(root.isConnected&&ticket===request&&!working){data=next;render()}
   }catch(e){if(root.isConnected&&ticket===request)ops.notify(e.message,true)}
 }
 root.onclick=async e=>{
   const tab=e.target.closest("[data-local-tab]");
   if(tab){switchTab(root,tab,()=>{componentGroup=group=tab.dataset.localTab;render()},"[data-components-list]");return}
   if(working)return;
   const b=e.target.closest("[data-tool]");
   if(!b)return;
   working=true;request++;clearTimeout(timer);
   try{
     if(b.dataset.tool==="versions"){data=await ops.api("componentCheck",{manual:true})}
     else{
       const row=data.items.find(r=>r.id===b.dataset.id),op=b.dataset.tool;
       if(!row)return;
       const c=row.candidate;
       let title,details,accept;
       if(op==="install"){
         if(!c)return;
         if(row.versionState==="switch")title="将"+row.name+"切换至 "+c.version+"？";
         else if(row.versionState==="update")title="将"+row.name+"更新到 "+c.version+"？";
         else title="安装"+row.name+" "+c.version+"？";
         accept="下载并使用";
         details="本次下载 "+size(c.size)+"。校验完成后下次启动生效。";
         if(["larp","larp-amd","vodka"].includes(row.id)&&row.ready){
           const list=await ops.api("playerCenter",{op:"updateImpact",id:row.id}).catch(()=>[]);
           if(!row.changeNote?.includes("编译")&&!row.repairFiles)details+=" 更新后可能需要重新编译。";
           if(list?.length)details+=" 当前有 "+list.length+" 个已开启扩展需核对兼容性，包括 "+list.slice(0,3).join("、")+"。"
         }
         if(row.changeNote)details+=" "+row.changeNote;
         if(row.sourceIssue)details="暂时无法核实线上版本，将使用本地记录的版本。"+details;
         if(c.channel==="official"&&row.enhanced)details+=" 作者版的界面语言取决于作者。";
         if(row.id==="larp"&&row.ready&&row.channel==="enhanced")details+=" 作者版使用原生键鼠映射，原有场景方案保留供回退时使用。";
       }else{
         title=op==="rollback"?"回到"+row.name+"的上一版？":"恢复"+row.name+"的默认版本？";accept="确认切换";
         details="下次启动将使用所选版本。存档、键位和扩展开关继续沿用。";
       }
       if(["dlss","streamline","fsr"].includes(row.id)&&op==="install"&&!await ops.terms())return;
       if(!await ops.confirm(title,details,accept))return;
       const result=await ops.api("componentAction",{id:row.id,action:op,token:c?.token,allowOfficial:!!row.fallback});
       if(result)data=result;
     }
   }catch(err){ops.notify(err.message,true)}
   finally{working=false;if(root.isConnected)render()}
 };
 root.addEventListener("catalogchange",e=>{if(!working&&!inProgress()){request++;data=e.detail;render()}});
 render();
 if(!initial?.items||!data.checking&&!inProgress())void refresh();
}
function mount(target,page,initial,ops) {
 let data=initial,scanned=null,plan=null,mode="balanced",query="",results=null,working=false,searchVersion=0;
 let view = page==="verify" ? (!(data.rows||[]).length?"folder":(data.rows||[]).some(x=>!x.ok)?"issues":"files") : page==="device"?"hardware":"guide";
 const cfgNames={performance:"流畅优先",balanced:"均衡",quality:"画质优先"};
 let after;
 function list(key,items,show,opts) {
   after=()=>paged(target.querySelector("[data-tool-list]"),key,items,show,opts);
   return '<div data-tool-list></div>';
 }
 function verification(d) {
   const rows=d.rows||[], failed=rows.filter(x=>!x.ok);
   const summary=!rows.length?"请选择游戏目录":failed.length?failed.length+" 项需要处理":d.referenceMatch?"游戏文件检查通过":"基本检查完成";
   const choices=[["issues","需要处理"],["files","全部文件"],["folder","游戏位置"]];
   if(d.graphicsDll)choices.push(["plugin","图形插件"]);
   if(view==="plugin"&&!d.graphicsDll)view="files";
   const bar=tabs("verify",choices,view);
   let content="";
   if(view==="folder") {
     content='<p class="path" title="'+esc(d.path)+'">'+esc(d.path||"尚未选择游戏目录")+'</p><div class="row-actions">'+btn("pickGame","选择文件夹","folder-open",true)+btn("scan","自动查找","magnifying-glass")+'</div>';
     if(scanned)content+=list("folder-search",scanned.directories||[],(path,i)=>'<div class="list-line"><span class="path">'+esc(path)+'</span>'+(path===d.path?'<small>已选择</small>':btn("chooseFound","使用此目录",null,false,'data-i="'+i+'"'))+'</div>',{empty:"常用位置未找到游戏，请手动选择。"});
   }else if(view==="plugin") {
     const g=d.graphicsDll;
     content=note("排查图形问题时可以暂时停用这个文件。")+'<p class="path">'+esc(g.path)+'</p>'+btn(g.active?"disableDll":"restoreDll",g.active?"暂时停用":"恢复插件",null,false,g.active&&g.parked?"disabled":"");
   }else {
     const items=view==="issues"?failed:rows;
     const table='<thead><tr><th>文件</th><th>大小</th><th>检查结果</th></tr></thead>';
     const warnings=(d.warnings||[]).map(note).join("");
     content=warnings+(view==="issues"&&failed.length?note("请从原安装来源补回对应文件，再点「重新检查」。"):"")+
       list("verify-"+view,items,item=>'<tr><td title="'+esc(item.name)+'">'+esc(item.name)+'</td><td>'+size(item.bytes)+'</td><td class="'+(item.ok?"tool-good":"tool-warn")+'">'+esc(item.result)+'</td></tr>',
         {rows:43,table,empty:rows.length?"检查完成，所有项目均已通过。":"选择游戏目录后即可检查文件。"});
   }
   return head("游戏校验",btn("verify","重新检查","arrow-clockwise"))+panel(summary,bar+'<div data-tab-content>'+content+'</div>',d.total?'<span class="local-subtle">'+esc(d.passed)+' / '+esc(d.total)+' 项通过</span>':"");
 }
 function device(d) {
   const h=d.hardware||{}, diagnoses=d.diagnosis||{}, cards=h.gpus||[];
   const gpu=cards.find(g=>g.preferred)||cards.slice().sort((a,b)=>(b.vram||0)-(a.vram||0))[0];
   const choices=[["hardware","电脑配置"],["findings","故障诊断"],["settings","系统设置"],["preset","画质建议"]];
   let content="";
   if(view==="hardware") {
     const capacity=gpu?.vram>=1073741824?Math.round(gpu.vram/1073741824)+" GB":size(gpu?.vram);
     const info=[["显卡",gpu?.name],["显存",capacity],["处理器",h.cpu?.trim()],["核心 / 线程",(h.cores??"—")+" / "+(h.threads??"—")],["内存",size(h.memory?.total)],["游戏盘可用",size(h.gameDisk?.free)],["系统",h.os],["显示器",h.display?h.display.width+" × "+h.display.height+(h.display.hz?" · "+h.display.hz+" Hz":""):""],["供电状态",h.power],["硬件加速 GPU 调度",h.hags],["VC++ x64 运行库",h.vcpp],...cards.map(g=>[g.name+" 驱动",g.driver])];
     content=list("device-facts",info.map((item,i,all)=>i%2===0?all.slice(i,i+2):null).filter(Boolean),pair=>'<div class="local-pair">'+pair.map(([k,v])=>row(k,v)).join("")+'</div>',{rows:46});
   }else if(view==="settings") {
     content='<div class="local-system-links">'+btn("sysGraphics","Windows 图形设置","monitor")+btn("sysMemory","虚拟内存","cpu")+(cards.some(g=>g.name?.includes("NVIDIA"))?btn("sysNvidia","NVIDIA 控制面板","sliders-horizontal"):"")+'</div>';
   }else if(view==="findings") {
     content='<div class="row-actions">'+btn("report","导出诊断报告","download-simple")+btn("reportsFolder","打开报告文件夹","folder-open")+route("logs","查看运行日志")+'</div>'+
       list("device-findings",diagnoses.findings||[],f=>'<div class="player-finding"><div class="finding-heading"><h3>'+esc(f.title)+'</h3><button class="text-button" data-action="copyIssue" data-issue="'+esc(f.title)+'" data-detail="'+esc(f.detail)+'">复制反馈</button></div>'+note(f.detail)+'</div>',{rows:88,empty:diagnoses.logPath?"最近的运行记录中没有已知故障提示。":"第一次游玩后，这里会显示诊断结果。"});
   }else {
     const chooser='<select id="recommendMode" aria-label="画面方案">'+Object.entries(cfgNames).map(([id,t])=>'<option value="'+id+'"'+(mode===id?' selected':'')+'>'+t+'</option>').join("")+'</select>';
     content='<div class="row-actions">'+chooser+btn("preset","查看建议","sliders-horizontal")+'</div>';
     if(plan)content+=row("分辨率",plan.resolution?.replace("x"," × "))+row("帧率上限",plan.frame_rate+" FPS")+row("帧生成",plan.frame_generation==="off"?"关闭":String(plan.frame_generation||"—").replace("x","×"))+btn("presetApply","应用这个方案","check",true);
   }
   return head("电脑检测",btn("refreshDevice","重新检测","arrow-clockwise"))+panel(choices.find(v=>v[0]===view)[1],tabs("device",choices,view)+'<div data-tab-content>'+content+'</div>');
 }
 function help(d) {
   const items=(results||d).items||[];
   let content="";
   if(view==="guide"){
     content='<form data-search role="search"><input class="search" name="query" maxlength="160" placeholder="搜索存档、卡顿或改键" aria-label="搜索帮助" value="'+esc(query)+'"><button class="button" type="submit">搜索</button>'+(query?btn("clearSearch","清除",null):"")+'</form>'+
       list("guide-"+(results?"search":"all"),items,v=>'<article class="local-answer"><h3>'+esc(v.question)+'</h3><p>'+esc(v.answer)+'</p>'+(v.page&&v.linkLabel?route(v.page,v.linkLabel):"")+'</article>',{rows:135,empty:"没有找到相关问题。"});
   }else{
     const config=d.connection?.text||JSON.stringify(d.connection?.config||{},null,2);
     content=note("可在支持 MCP 的桌面客户端中使用此配置查询 Club 的本地状态。")+'<pre class="local-config" tabindex="0">'+esc(config)+'</pre>'+btn("copyMcp","复制连接配置","clipboard-text");
   }
   return head("玩家指南")+panel(view==="guide"?"常见问题":"本地连接",tabs("help",[["guide","常见问题"],["client","本地客户端连接"]],view)+'<div data-tab-content>'+content+'</div>');
 }
 function paint(){
   if(!target.isConnected)return;
   const restore=keepFocus(target);
   after=null;
   target.innerHTML='<div class="page player-tools local-page">'+(page==="verify"?verification(data):page==="device"?device(data):help(data))+'</div>';
   after?.();restore();
 }

 async function perform(op,b) {
   switch(op) {
    case "verify":data=await ops.api("verifyGame");view=(data.rows||[]).some(x=>!x.ok)?"issues":"files";break;
    case "scan":scanned=await ops.api("scanGames");view="folder";break;
    case "pickGame":if(!await ops.api("pickGame"))return;data=await ops.api("verifyGame");view=(data.rows||[]).some(x=>!x.ok)?"issues":"files";break;
    case "chooseFound":await ops.api("chooseGame",{directory:scanned.directories[+b.dataset.i]});data=await ops.api("verifyGame");view="files";break;
    case "disableDll":case "restoreDll": {
      const restore=op==="restoreDll";
      if(!await ops.confirm(restore?"恢复这个图形插件？":"暂时停用这个图形插件？",restore?"下次启动时会载入这个文件。":"Club 将暂时停用游戏目录中的 d3d12.dll。可能依赖它的图形增强也会停用。",restore?"恢复":"停用"))return;
      data=await ops.api(restore?"restoreLooseD3d":"disableLooseD3d");break;
    }
    case "sysGraphics":case "sysMemory":case "sysNvidia":await ops.api("systemPanel",{name:{sysGraphics:"graphics",sysMemory:"memory",sysNvidia:"nvidia"}[op]});return;
    case "refreshDevice":data=await ops.api("rescanDevice");view="hardware";plan=null;break;
    case "preset":mode=target.querySelector("#recommendMode").value;plan=await ops.api("graphicsPreset",{preset:mode});break;
    case "presetApply":
      if(!plan||!await ops.confirm("应用「"+cfgNames[mode]+"」方案？","下次启动游戏时会使用这套画面设置。","应用"))return;
      await ops.api("saveGraphics",{changes:plan});ops.notify("画面设置已保存");plan=null;view="hardware";break;
    case "report":{const r=await ops.api("createReport");ops.notify("已导出 "+r.name);break}
    case "reportsFolder":await ops.api("openFolder",{kind:"reports"});return;
    case "copyMcp":await ops.api("copyText",{text:data.connection.text});ops.notify("已复制连接配置");return;
    case "clearSearch":searchVersion++;query="";results=null;view="guide";break;
    default:return;
   }
   paint();
 }
 target.onclick=async e=>{
   const tab=e.target.closest("[data-local-tab]");
   if(tab){switchTab(target,tab,()=>{view=tab.dataset.localTab;paint()},"[data-tab-content]");return}
   const b=e.target.closest("[data-tool]");if(!b||b.disabled||working)return;
   working=true;b.disabled=true;b.setAttribute("aria-busy","true");
   const previous=b.innerHTML;const labels={verify:"正在检查…",scan:"正在查找…",refreshDevice:"正在读取…",report:"正在生成…"};
   if(labels[b.dataset.tool])b.textContent=labels[b.dataset.tool];
   try{await perform(b.dataset.tool,b)}catch(err){ops.notify(err.message,true)}
   finally{working=false;if(b.isConnected){b.disabled=false;b.removeAttribute("aria-busy");b.innerHTML=previous}}
 };
 target.onchange=e=>{
   if(e.target.id==="recommendMode"){mode=e.target.value;plan=null;paint()}
 };
 target.onsubmit=async e=>{
   if(!e.target.matches("[data-search]"))return;
   e.preventDefault();const token=++searchVersion;query=String(new FormData(e.target).get("query")||"").trim();
   try{const result=query?await ops.api("searchFaq",{query}):null;if(token===searchVersion){results=result;paint()}}catch(err){if(token===searchVersion)ops.notify(err.message,true)}
 };
 paint();
}
window.ClubTools=Object.freeze({mount,components,hasUpdate,paged,tabs,keepFocus,watchSize,slideContent,switchTab});
})();
