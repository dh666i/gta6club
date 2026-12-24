(()=>{
"use strict";
const $=q=>document.querySelector(q);
const main=$("#main"),modal=$("#modal"),toast=$("#toast");
const nav=[
 ["home","游戏面板","squares-four"],["lan","联机模式","broadcast","测试"],["map","互动地图","map-trifold"],["graphics","画质与性能","sliders-horizontal"],
 ["keys","键鼠映射","keyboard"],["saves","本地存档","archive-box"],
 ["trainer","游戏扩展","puzzle-piece"],["cache","编译缓存","stack"],
 ["career","我的生涯","user-circle"],["settings","检测与诊断","pulse"]
];
const names=Object.fromEntries([...nav,["about","关于与更新"],["tune","智能调校"],["assistant","玩家指南"],["verify","检查游戏文件"],["device","电脑检测"],["performance","实测帧率"],["logs","运行日志"]].map(a=>[a[0],a[1]]));
const diagnosticPages=new Set(["verify","device","performance","logs","assistant"]);
const advanced={verify:"verifyGame",device:"systemInfo",assistant:"assistantInfo"};
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const icon=n=>`<i class="ic i-${n}" aria-hidden="true"></i>`;
const act=(id,label,ico=null,cls="button",attrs="")=>`<button type="button" class="${cls}" data-action="${id}" ${attrs}>${ico?icon(ico):""}<span>${esc(label)}</span></button>`;
const navButton=(id,label,ico=null,cls="button")=>`<button type="button" class="${cls}" data-page="${id}">${ico?icon(ico):""}<span>${esc(label)}</span></button>`;
const tile=(n,c="")=>`<span class="tile-icon ${c}">${icon(n)}</span>`;
function title(label,aside="",leading=""){
 if(!leading&&diagnosticPages.has(page))leading=navButton("settings","检测与诊断","arrow-left","text-button");
 if(!leading&&page==="tune")leading=navButton("graphics","画质与性能","arrow-left","text-button");
 if(!aside&&!leading)return "";
 return `<header class="page-head" aria-label="${esc(label)}操作">${leading}${aside?`<div class="row-actions">${aside}</div>`:""}</header>`;
}
const panel=(label,content,buttons="")=>`<section class="glass panel"><div class="panel-head"><h2>${esc(label)}</h2>${buttons}</div>${content}</section>`;
const empty=message=>`<p class="empty">${esc(message)}</p>`;
const badge=(txt,ico)=>`<span class="chip">${ico?icon(ico):""}${esc(txt)}</span>`;
const folderButton=(kind,label="打开文件夹")=>act("folder",label,"folder-open","button",`data-kind="${kind}"`);
const backdropBtn=()=>act("dismiss","取消");
const date=t=>{const v=t&&new Date(t);return v&&!isNaN(v)?v.toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}):"还没有记录"};
const size=b=>{if(b==null||!Number.isFinite(+b))return "—";let n=+b,i=0;while(n>=1024&&i<4){n/=1024;i++}return `${n.toLocaleString("zh-CN",{maximumFractionDigits:i?1:0})} ${["B","KB","MB","GB","TB"][i]}`};
const data={}, changes={graphics:{},keys:new Map()};let scene="global",keySearch="",page="home",routeId=0,busy=false, toastTimer=0, lastActivity="idle",presetId="";
let customization={motion:"system"};
const mapOnly=location.hash==="#map";
const host=mapOnly?null:window.chrome?.webview,waiting=new Map();let nextId=0,unavailable=false;
function api(method,params={},file){
 if(!host||(unavailable&&!["copyText","openGroupInvite"].includes(method)))return Promise.reject(new Error("无法连接到本机服务，请重新打开 GTA 6 Club。"));
 const id=++nextId;return new Promise((resolve,reject)=>{
   const takesTime=["setShaderHeap","installGraphicsSdk","installFsrSdk","installMod","updateMenyoo","setMod","pickVisualMod","selectKernel","prepareKernel"].includes(method);
   // Replacing the EXE and downloading large optional packages can outlast a UI timer.
   const waitForReply=["coopRoom","frameCapture","playerCenter","openSwapper","restoreSession","savePlanAs","pickPlan","pickCrash","applyPlan","savePoster","installUpdate","pickMod","offlineComponents","saveOfflinePack","pickOfflinePack","dropOfflinePack","installOfflinePack","prepareVisualExtension","lanCreate","lanJoin","previewCompiledCache","clearCompiledCache"].includes(method)||(["menyoo","dlss5-swapper","leonida-undead","dlss5","xess-cuda","netease-radio","fishsub"].includes(params.id)&&takesTime);
   const listRead=method==="mods";
   const timeout=waitForReply?null:setTimeout(()=>{
     waiting.delete(id);
     reject(new Error(listRead?"读取扩展列表超时，请重试。":"等待时间较长，请稍后再试。"));
   },listRead?15000:takesTime?420000:120000);
   waiting.set(id,{resolve,reject,timeout,method});
   try{const message=JSON.stringify({id,method,params});
     if(file)host.postMessageWithAdditionalObjects(message,[file]);else host.postMessage(message)
   }catch(error){waiting.delete(id);clearTimeout(timeout);reject(error)}
 });
}
const frameHost=window.chrome?.webview;
function helpKey(){const key=localStorage.getItem("club-help-key");return /^[KJHLQTYUVWXZ]$/.test(key||"")?key:"K"}
function windowCommand(op,params={}){if(op==="watchGame")params={...params,helpKey:helpKey()};frameHost?.postMessage(JSON.stringify({id:0,method:"window."+op,params}))}
const edges=$(".window-edges");
if(frameHost)edges.addEventListener("pointerdown",event=>{
 if(event.button!==0||!event.isPrimary||!event.target.dataset.hit)return;
 event.preventDefault();
 windowCommand("resize",{hit:Number(event.target.dataset.hit)});
});
if(frameHost)frameHost.addEventListener("message",e=>{
 const m=e.data;if(!m)return;
 if(mapOnly&&m.event!=="windowState")return;
 if(m.event==="hintConflict"){notify("游戏内快捷键已被占用，可在扩展快捷键中更换速查键。",true);return}
 if(m.event==="playHint"){
   api("playHint",{pid:m.pid,details:m.mode===1,mark:m.mode===2}).then(r=>{
     if(r.text)windowCommand("hint",{text:r.text,pid:m.pid,help:m.mode===1})
   }).catch(()=>{});
   return
 }
 if(m.event==="gameVisible"){document.body.classList.add("club-running");void experience.visible(m.pid);return}
 if(m.event==="gameClosed"){ClubCenter.exitGame?.();document.body.classList.remove("club-running");void experience.onExit(m.pid);return}
 if(m.event==="requestClose"){void requestClose();return}
 if(m.event==="quickAction"){void studio.quick(m.action).catch(err=>notify(err.message,true));return}
 if(m.event==="windowState"){
   edges.hidden=m.maximized;
   const changed=b=>b.classList.contains("restored")!==m.maximized;
   if(changed($("#maximize")))ClubSurface.motion("resize",main,[{opacity:.78,transform:"translateY(3px)"},{opacity:1,transform:"none"}],"menu");
   const b=$("#maximize");
   b.classList.toggle("restored",m.maximized);
   b.title=m.maximized?"还原":"最大化";
   b.setAttribute("aria-label",b.title);
   return;
 }
 if(m.event==="backendExit"){unavailable=true;for(const [id,r] of waiting){clearTimeout(r.timeout);r.reject(new Error("本机服务已退出，请重新打开 GTA 6 Club。"));waiting.delete(id)}notify("本机服务已退出，请重新打开 GTA 6 Club。",true);return}
 const promise=waiting.get(m.id);if(!promise)return;clearTimeout(promise.timeout);waiting.delete(m.id);
 if(!m.ok){promise.reject(new Error(m.error||"操作未完成，请重试。"));return}
 promise.resolve(m.result);
 if(["componentStatus","componentAction","componentCheck","componentMode","pickComponent"].includes(promise.method)){
   showComponentUpdates(m.result);
 }
});
function feedbackButton(issue,detail="",id=""){
 return act("copyIssue","复制反馈",null,"text-button copy-issue",'data-issue="'+esc(issue)+'" data-detail="'+esc(detail)+'" data-id="'+esc(id)+'"');
}
function feedbackText(value){
 return String(value??"").replace(/\b(?:https?|file):\/\/[^\s，。；]+/gi,"[链接]")
   .replace(/(?:[a-z]:[\\/]|\\\\)[^\r\n，。；：<>"|]*/gi,"[本地路径]")
   .replace(/\b(?:bearer\s+\S+|(?:token|password|access_token|api_key)\s*[=:]\s*\S+|gh[pousr]_[A-Za-z0-9_]+|github_pat_\w+)\b/gi,"[已隐藏]")
   .slice(0,3500);
}
async function copyIssue(el){
 const issue=el.dataset.issue, detail=el.dataset.detail, id=el.dataset.id;
 // A blocked list read must not block copying its own diagnostic.
 const runtime=el.closest("[data-read-issue]")?null:api("runtime").catch(()=>null), keys=data.keys;
 const version=versionLabel(data.home?.version||$("#version").textContent);
 const lines=["问题："+issue,detail];
 if(el.closest(".scene-guide")){
   lines.push("键位方案："+(keys.profiles?.find(p=>p.id===keys.active)?.name||keys.active||"当前方案")+(dirty()?"（含未保存修改）":""));
   for(const row of el.closest(".scene-guide").querySelectorAll(".scene-line")){
     lines.push(row.firstElementChild.textContent+"："+row.lastElementChild.textContent.trim());
   }
   const used=new Set([...el.closest(".scene-guide").querySelectorAll(".scene-key,kbd")].flatMap(k=>k.textContent.toLowerCase().split("、")));
   const matches=Object.entries(keys.extensionHotkeys||{}).filter(([key])=>used.has(key.toLowerCase()));
   if(matches.length)lines.push("同键扩展："+matches.map(([k,v])=>k+" "+v).join("、"));
 }
 if(id&&data.trainer){
   const mod=[...(data.trainer.items||[]),...(data.trainer.unavailableItems||[])].find(m=>m?.id===id);
   if(mod)lines.push("扩展："+[mod.name,mod.version,mod.enabled?"已开启":"已关闭",mod.hotkey&&"热键 "+mod.hotkey].filter(Boolean).join(" · "));
 }
 const live=await runtime, r=live||data.home?.runtime||{};
 if(r.session?.renderer==="xess-cuda"&&(id==="xess-cuda"||r.xessIssue)){
   lines.push(["XeSS-CUDA",r.session.xessVersion,r.session.xessReduced?"低负载":"常规",r.xessIssue].filter(Boolean).join(" · "));
 }
 const kernel=[r.engineName||(r.engine&&kernelName(r.engine)),r.coreVersion,r.variant].filter(Boolean).join(" · ");
 lines.unshift("GTA 6 Club "+version,"内核："+(kernel?kernel+(live?"":"（上次读取）"):"暂未读取"));
 try{await api("copyText",{text:lines.filter(Boolean).map(feedbackText).join("\n")});notify("已复制这项问题的反馈")}
 catch(e){notify(e.message,true)}
}
function notify(message,bad=false,undo=null){
 clearTimeout(toastTimer);toast.innerHTML=icon(bad?"warning-circle":"check-circle")+'<span>'+esc(message)+'</span>'+(bad?feedbackButton(names[page],message):"")+'<button aria-label="关闭提示" data-action="clearToast">'+icon("x")+'</button>';
 toast.classList.toggle("transfer-done",!bad&&/已安装|已就绪|下载完成|已下载|准备完毕|已准备好|已添加/.test(message));
 toast.classList.toggle("bad",bad);toast.hidden=false;toast.getAnimations().forEach(a=>a.cancel());
 if(!lessMotion())toast.animate([{opacity:0,transform:"translate(0,10px)"},{opacity:1,transform:"translate(0,0)"}],{duration:180,easing:"ease-out"});
 if(undo){
   const restore=document.createElement("button");restore.type="button";restore.textContent="撤销";
   restore.className="toast-undo";restore.onclick=()=>{if(!busy&&!modal.open){hideToast();undo()}};
   toast.lastElementChild.before(restore);
 }
 toastTimer=setTimeout(hideToast,bad?8500:undo?6200:3600);
}
function hideToast(){
 clearTimeout(toastTimer);toast.getAnimations().forEach(a=>a.cancel());
 if(lessMotion()||toast.hidden){toast.hidden=true;return}
 const animation=toast.animate([{opacity:1,transform:"translate(0,0)"},{opacity:0,transform:"translate(0,6px)"}],
                               {duration:135,easing:"ease-in"});
 animation.onfinish=()=>{toast.hidden=true};
}
function lessMotion(){return customization.motion==="reduced"||matchMedia("(prefers-reduced-motion: reduce)").matches}
function confirmBox(heading,text,accept="确认",cancel="取消"){
 if(modal.open)return Promise.resolve(false);
 return new Promise(resolve=>{
   $("#modal-body").innerHTML=`<h2>${esc(heading)}</h2><p class="help">${esc(text)}</p><div class="row-actions"><button data-choice="no" class="button">${esc(cancel)}</button><button data-choice="yes" class="primary">${esc(accept)}</button></div>`;
   // A close event from the preceding dialog may still be queued.
   let ok=false;modal.onclose=()=>{if(modal.open)return;modal.onclose=null;resolve(ok)};
   $("[data-choice=no]").onclick=()=>modal.close();$("[data-choice=yes]").onclick=()=>{ok=true;modal.close()};
   modal.showModal();$("[data-choice=no]").focus();
 });
}
function disableXessOnSave(){return ["vram8","gpuSafe"].includes(presetId)&&!!data.graphics?.externalGeneration}
function dirty(){
 if(page==="graphics")return Object.keys(changes.graphics).length>0||disableXessOnSave();
 return page==="keys"&&(changes.keys.size>0||Object.keys(controllerEdits).length>0);
}
const saveSelector="[data-action=saveKeys],[data-action=saveGraphics]";
async function finishEdits(next){
 if(!dirty())return true;
 if(modal.open||busy)return false;
 const choice=await new Promise(resolve=>{
   let result="cancel";
   const body=$("#modal-body");
   body.innerHTML=`<h2>保存${esc(names[page])}的修改？</h2>
     <p class="help">保存后将${esc(next)}，也可以返回继续编辑。</p>
     <div class="row-actions">
      <button class="button" data-edit-choice="cancel">继续编辑</button>
      <button class="button" data-edit-choice="discard">放弃修改</button>
      <button class="primary" data-edit-choice="save">保存并继续</button>
     </div>`;
   for(const button of body.querySelectorAll("[data-edit-choice]")){
     button.onclick=()=>{result=button.dataset.editChoice;modal.close()};
   }
   modal.onclose=()=>{
     if(modal.open)return;
     modal.onclose=null;
     resolve(result);
   };
   modal.showModal();
 });
 if(choice!=="save")return choice==="discard";
 const save=main.querySelector(saveSelector);
 if(!save||save.disabled)return false;
 await perform(save);
 return !dirty();
}
let signaledDirty=false;
async function requestClose(){
 if(!await finishEdits("关闭 Club")){windowCommand("cancelClose");return}
 windowCommand("close",{discard:dirty()});
}
function reportDirty(){const v=dirty();if(signaledDirty!==v){signaledDirty=v;windowCommand("dirty",{value:v})}}
function resetEdits(){changes.graphics={};changes.keys.clear();controllerEdits={};presetId="";reportDirty()}
function syncSaveButton(){
 const pending=dirty(), b=main.querySelector(saveSelector);
 if(b){
   b.disabled=busy||!pending;
   b.title="保存设置 (Ctrl + S)";
   b.setAttribute("aria-keyshortcuts","Control+S");
 }
 const status=main.querySelector("[data-edit-status]");
 if(status){status.textContent=pending?"待保存":"已保存";status.classList.toggle("pending",!!pending)}
 if(page==="graphics"&&data.graphics){
   const d=data.graphics,patch=changes.graphics;
   for(const field of main.querySelectorAll(".field [data-edit=graphics]"))
     field.closest(".field").classList.toggle("field-edited",field.dataset.field in patch);
   const items=ClubSurface.changeList(d,patch,disableXessOnSave());
   if(status&&items.length){
     const review=document.createElement("button");
     review.type="button";review.className="diff-trigger";review.textContent="已修改 "+items.length+" 项";
     review.title="查看修改或撤销";review.setAttribute("aria-haspopup","dialog");
     review.onclick=()=>ClubSurface.review(modal,items,()=>{resetEdits();graphicsView(d,true)},()=>b?.click());
     status.replaceChildren(review);
   }
   ClubSurface.memory(d,patch);
 }
 reportDirty();
}
function navigation(){
 $("#navigation").innerHTML=nav.map(([id,t,g,tag])=>
   `<button type="button" class="nav-item" data-page="${id}">${icon(g)}<span class="nav-label">${esc(t)}${tag?`<small class="nav-tag">${esc(tag)}</small>`:""}</span></button>`).join("");
 activeNav();
 const observer=new ResizeObserver(positionNavSelection);
 observer.observe($(".sidebar"));
 observer.observe($("#navigation"));
 observer.observe($(".sidebar-footer"));
 // A hidden WebView can resume at its last reported size, without a new
 // ResizeObserver record. Measure again once the visible layout is ready.
 ClubSurface.onLayout(positionNavSelection);
 document.addEventListener("visibilitychange",()=>{
   if(!document.hidden)requestAnimationFrame(positionNavSelection);
 });
}
let markedNav=null;
function positionNavSelection(){
 const selected=$(".sidebar [aria-current]"),marker=$(".nav-selection");
 if(!selected||document.hidden||!selected.offsetHeight)return;
 // Both the main buttons and the footer are positioned relative to the rail.
 // Layout offsets exclude body zoom and the pressed button's transform.
 const height=selected.offsetHeight+"px",move="translateY("+selected.offsetTop+"px)";
 if(markedNav===selected&&marker.style.transform===move&&marker.style.height===height)return;
 marker.style.transition=markedNav&&markedNav!==selected?"":"none";
 markedNav=selected;
 marker.style.height=height;
 marker.style.transform=move;
 marker.hidden=false;
 window.ClubLiquid?.refresh();
}
function activeNav(){
 ClubCenter.page?.(page);
 main.dataset.page=page;
 document.body.dataset.zone=({graphics:"sea",keys:"sea",map:"sea",trainer:"neon",lan:"neon",career:"dusk",saves:"dusk"})[page]||"coast";
 main.setAttribute("aria-label",names[page]);
 const current=diagnosticPages.has(page)?"settings":page==="tune"?"graphics":page;
 for(const b of document.querySelectorAll(".sidebar [data-page]")){
   const on=b.dataset.page===current;
   b.classList.toggle("active",on);
   if(on)b.setAttribute("aria-current",current===page?"page":"location");
   else b.removeAttribute("aria-current");
 }
 positionNavSelection();
}
function setBody(s){
 main.innerHTML=`<div class="page">${s}</div>`;
 if(page==="home"||page==="about")paintComponentUpdates();
}
function switchTab(button,paint,panelSelector){
 window.ClubTools.switchTab(main,button,paint,panelSelector);
}
function markLoading(state){$("#loading-line").classList.toggle("moving",state);main.setAttribute("aria-busy",String(state))}
function sceneActivity(r){return r.activity||(r.running?"game":"idle")}
function applyAppearance(v){
 customization={...customization,...v};
 document.body.classList.toggle("reduce-motion",lessMotion());
}
function updateLabel(u){
 if(u.state==="checking")return "正在检查更新…";
 if(u.state==="available")return `发现新版 ${u.candidate?.version||""}`;
 if(u.state==="current")return `已是最新版 ${u.currentVersion||""}`;
 if(u.state==="ahead")return "当前已是新版本。";
 if(u.state==="error"||u.state==="unconfigured"||u.state==="applying")return u.message||"暂时无法检查更新。";
 return "可以检查更新。";
}
function updateButton(u){
 if(u?.state==="checking")return act("checkUpdate","正在检查…","arrow-clockwise","button","disabled");
 const has=u?.state==="available" && u?.candidate && u?.canInstall;
 return act(has?"installUpdate":"checkUpdate",has?"更新到 "+u.candidate.version:"检查更新",has?"download-simple":"arrow-clockwise",has?"primary":"button");
}

let launcherUpdate=null, updateCheckStarted=false, checkingUpdate=false, readingUpdate=false, askingUpdate=false, applyingUpdate=false;
let requestedCheck=false, nextUpdateCheck=0, nextPromptAttempt=0;
const updateInterval=6*60*60*1000;
const dismissedUpdates=new Set();

function receiveUpdate(status){
 if(!status)return;
 launcherUpdate=status;
 for(const view of [data.home,data.about])if(view)view.updates=status;
 const action=main.querySelector("[data-launcher-update]");
 if(action)action.innerHTML=page==="home"&&status.state!=="available"?"":updateButton(status);
 $(".sidebar-about")?.classList.toggle("update-ready",status.state==="available"&&!!status.canInstall);
 if(status.state==="checking")return;
 if(status.state==="error")nextUpdateCheck=Date.now()+15*60*1000;
 if(requestedCheck&&!(status.state==="available"&&status.canInstall))notify(updateLabel(status),status.state==="error");
 requestedCheck=false;
}
async function checkForUpdate(manual=false){
 if(!manual&&ClubCenter.offline())return;
 if(!host||unavailable||applyingUpdate||askingUpdate)return;
 if(manual){requestedCheck=true;nextPromptAttempt=0;dismissedUpdates.delete(launcherUpdate?.candidate?.version)}
 if(checkingUpdate||launcherUpdate?.state==="checking")return;
 updateCheckStarted=true;checkingUpdate=true;nextUpdateCheck=Date.now()+updateInterval;
 try{receiveUpdate(await api("startUpdateCheck"))}
 catch(e){receiveUpdate({state:"error",message:e.message})}
 finally{checkingUpdate=false}
}
function updateDialogReady(){
 return !document.hidden&&!dirty()&&!busy&&!players?.active()&&!players?.batchBusy?.()&&!experience.staging()&&!activeExtensionDownload&&!modal.open&&!main.inert&&main.getAttribute("aria-busy")!=="true"&&
   !sdkRequest&&!document.querySelector('[role="combobox"][aria-expanded="true"]');
}
async function offerUpdate(manual=false){
 const status=launcherUpdate,candidate=status?.candidate;
 if(askingUpdate||applyingUpdate||status?.state!=="available"||!candidate||!status.canInstall||!updateDialogReady())return;
 if(!manual&&(Date.now()<nextPromptAttempt||dismissedUpdates.has(candidate.version)))return;
 const ticket=routeId;
 askingUpdate=true;nextPromptAttempt=Date.now()+4000;
 try{
   const blocker=await api("updatePromptBlocker");
   if(blocker){if(manual)notify(blocker);return}
   if(ticket!==routeId||!updateDialogReady()||candidate.token!==launcherUpdate?.candidate?.token)return;
   const yes=await confirmBox(`发现新版本 ${candidate.version}`,`更新包 ${size(candidate.size)}，完成后会自动重启 Club。`,"更新并重启","稍后");
   dismissedUpdates.add(candidate.version);
   if(!yes)return;
   await applyUpdate(candidate);
 }catch(e){if(manual)notify(e.message,true)}finally{askingUpdate=false}
}
async function applyUpdate(candidate){
 busy=true;applyingUpdate=true;markLoading(true);main.inert=true;
 const body=$("#modal-body");
 body.innerHTML=`<h2>正在更新 GTA 6 Club</h2><p class="help" role="status"><span class="spinner mini" aria-hidden="true"></span> 正在下载并校验 ${esc(candidate.version)}（${esc(size(candidate.size))}）</p>`;
 const keepOpen=e=>e.preventDefault();
 modal.addEventListener("cancel",keepOpen);modal.showModal();
 try{
   const result=await api("installUpdate",{token:candidate.token});
   if(result?.state!=="applying")throw new Error(result?.message||"更新尚未安装，请重新检查。");
   body.querySelector("[role=status]").textContent="新版本已就绪，正在重新打开…";
   windowCommand("close");
 }catch(e){
   modal.close();notify(e.message.replace("（SHA-256 校验失败）",""),true);
   busy=false;applyingUpdate=false;main.inert=false;markLoading(false);syncSaveButton();
 }finally{modal.removeEventListener("cancel",keepOpen)}
}
async function refreshUpdate(){
 if(document.hidden||!host||unavailable||readingUpdate||checkingUpdate||askingUpdate||applyingUpdate)return;
 if(!updateCheckStarted||Date.now()>=nextUpdateCheck){await checkForUpdate();return}
 if(launcherUpdate?.state==="checking"){
   readingUpdate=true;
   try{receiveUpdate(await api("updateStatus"))}
   catch(e){receiveUpdate({state:"error",message:e.message})}finally{readingUpdate=false}
 }
 await offerUpdate();
}
function kernelName(id){
 return {vodka:"VODKA",larp:"LARP"}[id]||id;
}
function kernelVariant(item){
 return item?.variant==="amd"?"AMD":item?.variant==="nvidia"?"NVIDIA":"";
}
function versionLabel(value){
 return value?String(value).replace(/^v?(?=\d)/,"v"):"";
}
function kernelVersionLabel(value){
 const version=versionLabel(value);
 return /-rc\.\d+$/i.test(version)?`${version}（候选版）`:version;
}
function kernelPending(status){
 return !!status?.task&&["queued","starting","downloading","verifying","extracting","installing","switching","running","preparing"].includes(status.task.state);
}
function transferText(job){
 const state=job.paused?"已暂停":({waiting:"准备中",downloading:"下载中",verifying:"正在校验",applying:"正在安装",done:"已完成",needsEngine:"待补齐原版内核",error:"失败"})[job.state];
 const text=[state,job.size?size(job.received||0)+" / "+size(job.size):""];
 if(job.speed>0&&!job.paused&&job.state==="downloading"){
   const left=Math.ceil((job.size-job.received)/job.speed);
   text.push(size(job.speed)+"/秒");
   if(left>0)text.push(left<60?"剩余约 "+left+" 秒":"剩余约 "+Math.ceil(left/60)+" 分钟");
 }
 if(["error","needsEngine"].includes(job.state))text.push(job.message);
 return text.filter(Boolean).join(" · ");
}
let availableComponents=[];
function showComponentUpdates(status){
 if(!status?.items||status.checking)return;
 availableComponents=status.items.filter(window.ClubTools.hasUpdate);
 if(data.about)data.about.components=status;
 paintComponentUpdates();
}
function paintComponentUpdates(){
 const summary=availableComponents.map(row=>row.name+" "+row.candidate.version).join("、");
 const total=availableComponents.length;
 for(const entry of document.querySelectorAll(".page-head [data-action=componentCenter],.download-entry,[data-about-tab=components]")){
   entry.classList.toggle("has-updates",total>0);
   if(total)entry.title=total+" 项组件可以更新 · "+summary;
   else entry.removeAttribute("title");
 }
 const link=modal.querySelector("[data-download-updates]");
 if(link){
   link.hidden=!total;
   link.textContent=total+" 项组件可以更新";
   link.title=summary;
 }
}
function updateDownloadBadge({current,sdk,engines=[]}){
 const pending=[current,sdk,...engines].some(j=>!j?.paused&&["waiting","searching","verifying","downloading","importing","extracting","installing","applying"].includes(j?.state));
 document.querySelector(".download-entry")?.classList.toggle("active-download",pending);
 ClubSurface.transfer("background",pending?[current,sdk,...engines].find(j=>!j?.paused&&["waiting","searching","verifying","downloading","importing","extracting","installing","applying"].includes(j?.state)):null);
}
async function showDownloads(){
 if(modal.open)return;
 const body=$("#modal-body");
 body.innerHTML='<h2>下载中心</h2><div class="transfer-summary" role="status"></div><div class="transfer-list"></div><div class="row-actions">'+
   '<button class="button" data-download-updates hidden></button>'+act("dismiss","关闭")+'</div>';
 const list=body.querySelector(".transfer-list");
 const updates=body.querySelector("[data-download-updates]");
 updates.onclick=async()=>{
   modal.close();
   await openComponentCenter(true);
 };
 updates.disabled=busy;
 paintComponentUpdates();
 modal.showModal();
 let timer,reading=false,controlling=false;
 const labels={larp:"LARP","larp-amd":"LARP AMD",vodka:"VODKA",dlss:"DLSS",fsr:"FSR",streamline:"Streamline"};
 async function refresh(){
   if(reading||controlling||!list.isConnected||!modal.open)return;
   reading=true;
   try{
     const transfers=await api("downloadStatus");
     const {current,history,sdk,engines=[]}=transfers;
     if(!list.isConnected||!modal.open||controlling)return;
     const jobs=[current,...engines,...history].filter(j=>j?.id);
     if(sdk?.state&&sdk.state!=="idle"){
       jobs.unshift({id:sdk.complete?"streamline":"dlss",attempt:-1,source:sdk.source,
         state:sdk.state==="ready"?"done":sdk.state==="error"?"error":"downloading",
         received:sdk.receivedBytes,size:sdk.totalBytes,message:sdk.error});
     }
     const summary=body.querySelector(".transfer-summary");
     const pending=jobs.filter(j=>["waiting","verifying","downloading","applying"].includes(j.state));
     const paused=pending.filter(j=>j.paused).length;
     const failed=jobs.filter(j=>j.state==="error").length;
     const waitingForEngine=jobs.filter(j=>j.state==="needsEngine").length;
     const counts=["进行中 "+(pending.length-paused),paused&&"已暂停 "+paused,
       "已完成 "+jobs.filter(j=>j.state==="done").length,waitingForEngine&&"待补齐内核 "+waitingForEngine,failed&&"失败 "+failed].filter(Boolean).join("　·　");
     if(summary.textContent!==counts)summary.textContent=counts;
     updateDownloadBadge(transfers);
     const structure=JSON.stringify(jobs.map(j=>[j.id,j.attempt,j.state,j.paused,j.action]));
     const rebuild=structure!==list.dataset.structure;
     if(rebuild){
       const focused=list.contains(document.activeElement)?document.activeElement.dataset.transfer:null;
       list.dataset.structure=structure;
       list.innerHTML=jobs.length?jobs.map(job=>{
         const title=extensionTitles[job.id]||labels[job.id]||job.id;
         const active=job===current&&job.state==="downloading";
         const retry=job.state==="error"&&["install","visual"].includes(job.action)&&!pending.length&&
           !jobs.some(newer=>newer.id===job.id&&newer.attempt>job.attempt);
         const control=active||retry?'<button class="button" data-transfer="'+Number(job.attempt)+'">'+(retry?"重试":job.paused?"继续":"暂停")+'</button>':"";
         return '<section class="transfer-item"><div><b>'+esc(title)+'</b>'+control+'</div><small></small>'+
           (job.state==="downloading"?'<progress max="100" aria-label="'+esc(title)+'下载进度"></progress>':"")+'</section>';
       }).join(""):empty("本次打开启动器后还没有下载任务。");
       if(focused)list.querySelector('[data-transfer="'+focused+'"]')?.focus({preventScroll:true});
     }
     jobs.forEach((job,index)=>{
       const row=list.children[index],label=row.querySelector("small"),progress=row.querySelector("progress");
       const note=transferText(job);
       if(label.textContent!==note)label.textContent=note;
       if(!progress)return;
       if(job.size>0)progress.value=Math.min(100,100*(job.received||0)/job.size);
       else progress.removeAttribute("value");
     });
     list.onclick=async e=>{
       const button=e.target.closest("[data-transfer]");
       if(!button||controlling)return;
       const job=jobs.find(j=>j.attempt===Number(button.dataset.transfer));
       if(!job)return;
       controlling=true;
       button.disabled=true;
       try{
         if(job.state==="error"){
           modal.close();
           if(job.action==="visual"){
             if(!await confirmBox("重新下载？",extensionTitles[job.id],"重试"))return;
             const current=await api("runtime");
             if(!await api("prepareVisualExtension",{id:job.id,engine:current.engine}))return;
             notify("扩展下载完成");
           }else if(!await prepareComponent(job.id,true))return;
           for(const [key,value] of extensionJobs){
             if(key.endsWith("/"+job.id)&&value.state==="error")extensionJobs.delete(key);
           }
           if(!dirty()&&!modal.open&&!busy)await render(page,true);
         }else{
           await api("controlDownload",{attempt:job.attempt,paused:!job.paused});
         }
       }catch(e){
         if(list.isConnected&&modal.open)summary.textContent=e.message;
         else notify(e.message,true);
       }finally{
         controlling=false;button.disabled=false;
         if(list.isConnected&&modal.open)void refresh();
       }
     };
   }catch(e){if(list.isConnected&&modal.open){delete list.dataset.structure;list.textContent=e.message}}
   finally{reading=false}
 }
 timer=setInterval(refresh,800);
 const stop=()=>{
   if(list.isConnected&&modal.open)return;
   clearInterval(timer);
   modal.removeEventListener("close",stop);
 };
 modal.addEventListener("close",stop);
 await refresh();
}
async function prepareComponent(id,retry=false){
 const offer=await api("componentOffer",{id});
 if(offer.ready&&(!retry||!offer.candidate))return true;
 const c=offer.candidate;
 if(!c)throw Error(offer.downloadIssue||"暂时没有可下载的版本，请稍后重试。");
 if(!["larp","larp-amd","vodka"].includes(id)||offer.ready){
   let text=(c.channel==="enhanced"?"Club 增强版 ":"作者版 ")+c.version+"，大小 "+size(c.size)+"。安装后可离线使用。";
   if(offer.fallback)text+=" 这项扩展的作者版使用作者提供的界面语言。";
   if(!await confirmBox("安装"+offer.name+"？",text,offer.fallback?"使用作者版":"确认安装","稍后"))return false;
 }
 let status=await api("componentAction",{id,action:"install",token:c.token,allowOfficial:!!offer.fallback});
 const attempt=status.job?.attempt;
 if(modal.open){
   void followComponent(id,offer.name,attempt);
   return false;
 }
 const body=$("#modal-body");
 body.innerHTML='<h2></h2><p class="help" role="status"></p><progress style="width:100%" max="100"></progress><div class="row-actions"><button class="button" data-pause hidden>暂停</button><button class="button" data-background>仅在后台安装</button></div>';
 body.querySelector("h2").textContent="正在准备 "+offer.name;
 const panel=body.querySelector("[data-background]");
 panel.onclick=()=>modal.close();
 modal.showModal();
 try{
   while(modal.open&&panel.isConnected){
     const job=status.job||{};
     if(job.id!==id||job.attempt!==attempt)return !!(await api("componentOffer",{id})).ready;
     if(job.state==="needsEngine"){notify(job.message);return false}
     if(job.state==="error")throw Error(job.message||"组件安装失败。");
     if(job.state==="done"){void api("componentStatus").catch(()=>{});return true}
     const progress=body.querySelector("progress");
     if(job.size)progress.value=100*(job.received||0)/job.size;else progress.removeAttribute("value");
     body.querySelector("p").textContent=transferText(job);
     const pause=body.querySelector("[data-pause]");
     pause.hidden=job.state!=="downloading";
     pause.textContent=job.paused?"继续":"暂停";
     pause.onclick=async()=>{
       try{await api("controlDownload",{attempt:job.attempt,paused:!job.paused})}
       catch(e){notify(e.message,true)}
     };
     await new Promise(done=>setTimeout(done,450));
     if(modal.open&&panel.isConnected)status={job:await api("componentProgress")};
   }
   notify("正在后台安装，准备好后会提醒你。");
   void followComponent(id,offer.name,attempt);
   return false;
 }finally{if(modal.open&&panel.isConnected)modal.close()}
}
async function followComponent(id,name,attempt){
 try{
   for(;;){
     await new Promise(done=>setTimeout(done,1200));
     const job=await api("componentProgress");
     if(job?.id!==id||job.attempt!==attempt)return;
     if(job.state==="needsEngine"){notify(job.message);return}
     if(job.state==="error")throw Error(job.message);
     if(job.state==="done")break;
   }
   void api("componentStatus").catch(()=>{});
   if(!busy&&!dirty()&&!modal.open)await render(page,true);
   notify(name+" 已安装，可以切换或开启。");
 }catch(e){notify(e.message||"组件安装失败，请重试。",true)}
}
function canAcquire(item){
 return !!item&&!item.bundled&&item.available!==false&&!["unsupported","unavailable"].includes(item.state);
}
function kernelStatusLine(status){
 const task=status.task||status.items?.find(item=>item.error);
 if(!task)return "";
 if(kernelPending(status)){
   const percent=Number.isFinite(task.progress)?Math.round(Math.max(0,Math.min(100,task.progress))):null;
   return `<div class="kernel-job" role="status"><span class="spinner mini"></span><span>${esc(task.message||"正在准备 "+kernelName(task.engine))}</span>${percent===null?"":`<span class="job-percent">${percent}%</span>`}</div>`;
 }
 if(task.state==="error"||task.state==="failed"){
   const message=esc(task.message||task.error||"内核准备失败，请重试。");
   return `<p class="kernel-error" role="status">${icon("warning-circle")}<span title="${message}">${message}</span></p>`;
 }
 return "";
}
function kernelSelection(status,r){
 if(!status?.items?.length)return `<span class="kernel-version">${esc(kernelName(r.engine))} ${esc(versionLabel(r.coreVersion))}</span>`;
 const locked=kernelPending(status)||status.busy||sceneActivity(r)!=="idle";
 const buttons=status.items.map(item=>{
   const selected=item.id===status.selected;
   const job=kernelPending(status)&&status.task.engine===item.id;
   const op=selected&&!item.ready?"prepareKernel":"selectKernel";
   const detail=job?"准备中":selected&&item.ready?"正在使用":item.ready?"点击切换":selected?"点击下载":"下载并切换";
   const available=item.ready||canAcquire(item);
   const downloadSize=!status.onDemand&&!item.ready&&canAcquire(item)&&Number.isFinite(item.downloadBytes)&&item.downloadBytes>0?" · "+size(item.downloadBytes):"";
   const description=available?detail+downloadSize:(item.message||"此设备暂不可用");
   const attrs=`data-action="${op}" data-engine="${esc(item.id)}" aria-pressed="${selected}" aria-label="${esc(item.name)}，${esc(description)}" title="${esc(description)}"`;
   return `<button type="button" class="kernel-choice ${selected?"selected":""}" ${attrs} ${locked||(selected&&item.ready)||!available?"disabled":""}><span>${esc(item.name||kernelName(item.id))}</span>${selected&&item.ready?icon("check"):!item.ready?icon("download-simple"):""}</button>`;
 });
 return `<div class="kernel-choices" role="group" aria-label="运行内核">${buttons.join("")}</div>`;
}
function compileLabel(r){
 const p=r.precompile||{},detail=p.detail||{};
 const phase=p.phase||detail.phase;
 const compiling=p.running||sceneActivity(r)==="precompile"||(sceneActivity(r)==="game"&&phase);
 if(compiling){
   const label=phase||"正在编译缓存";
   const percent=Number.isFinite(p.progress)?p.progress:detail.percent;
   if(Number.isFinite(percent))return label+" · "+Math.round(Math.max(0,Math.min(100,percent)))+"%";
   return label;
 }
 return sceneActivity(r)==="game"?"游玩中自动编译":"游玩时自动编译";
}
const importInProgress=status=>status?.playerReady===false&&["idle","checking","importing"].includes(status.state);
const importInterrupted=status=>status?.playerReady===false&&["paused","failed"].includes(status.state);
function saveImportNotice(status){
 if(!importInterrupted(status))return "";
 return '<div class="home-notice" role="status">'+icon("warning-circle")+
   '<span title="'+esc(status.message||"")+'">旧存档未能全部导入</span><div class="home-remedies">'+
   act("retryLegacyImport","重试",null,"text-button")+act("skipLegacyImport","跳过导入",null,"text-button")+'</div></div>';
}
async function savesBeforeLaunch(){
 if(data.home?.legacyImport?.playerReady!==false)return true;
 const state=await api("waitForSaves");
 if(state.playerReady)return true;
 const skip=await confirmBox(importInterrupted(state)?"旧存档未能全部导入":"仍在导入旧存档",
   "跳过后会用 Club 现有的进度开始游戏。原存档会保留。","跳过并启动","返回");
 if(!skip)return false;
 return (await api("skipLegacyImport")).playerReady;
}
function receiveHome(d){
 const previous=data.home?.legacyImport,current=d.legacyImport;
 data.home=d;
 if(!previous&&d.runtime.session?.kind==="game"&&d.runtime.session.status==="running"){
   experience.watch(d.runtime.session.pid,d.runtime.session.engine);
 }
 if(!previous||!current||previous.state===current.state)return;
 if(current.skippedByUser)notify("已跳过导入，原存档已保留。");
 else if(current.state==="completed"&&current.importedFiles>0)notify("已导入本地存档。");
}
function homeNoticeAction(r,download){
 const missing=r.missingGraphics||[];
 if(!r.coreReady){
   return download?"":act("componentCenter","管理运行内核",null,"text-button");
 }
 if(r.trainerEnabled&&!r.trainerReady)return navButton("trainer","安装或关闭 GHST",null,"text-button");
 if(!r.nativeReady)return navButton("verify","检查游戏文件",null,"text-button");
 const extension=missing.find(id=>id==="xess-cuda"||id==="dlss5");
 if(extension)return act("repairHomeExtension","修复 "+(extension==="dlss5"?"DLSS 5":"XeSS-CUDA"),null,"text-button",'data-id="'+extension+'"');
 const names={dlss:"DLSS",streamline:"Streamline",fsr:"FSR"};
 return [...new Set(missing)].filter(id=>names[id]).map(id=>{
   const component=id==="dlss"&&r.engine==="vodka"?"streamline":id;
   if(component!==id&&missing.includes(component))return "";
   return act("downloadHomeGraphics","下载 "+names[component]+" 组件","download-simple","text-button",
     'data-id="'+component+'" data-engine="'+esc(r.engine)+'"');
 }).join("");
}
function played(seconds){
 const minutes=Math.floor(seconds/60);
 if(!minutes)return seconds?"不足 1 分钟":"0 分钟";
 return (minutes>=60?Math.floor(minutes/60)+" 小时 ":"")+minutes%60+" 分钟";
}
async function fillDashboard(d){
 const root=main.querySelector(".dashboard-tools");
 if(!root)return;
 try{
   const x=await api("dashboardDetails",{engine:d.runtime.engine});
   if(!root.isConnected||x.engine!==d.runtime.engine)return;
   const hint=(page,text)=>{
     const line=root.querySelector('[data-page="'+page+'"] small');
     if(line){line.textContent=text;line.title=text}
   };
   if(x.total&&d.game.found){
     const issues=x.total-x.passed;
     hint("verify",issues?"有 "+issues+" 项待检查":"已通过 "+x.total+" 项 · "+date(x.checkedAt));
     if(issues){
       root.querySelector('[data-page="verify"]').classList.add("attention");
       const status=main.querySelector(".game-status.ready");
       if(status){
         status.classList.remove("ready");
         const line=status.querySelector("span");
         status.dataset.coverStatus="建议检查游戏文件";
         line.title=line.textContent="建议检查游戏文件"+(d.activePlan?.name?" · "+d.activePlan.name:"");
         experience.syncCover();
       }
     }
   }
   if(!d.runtime.running)hint("cache",x.cacheCount?size(x.cacheSize)+(x.incomplete?" · 部分可读":" · 已检测到缓存"):"暂无编译缓存");
   hint("trainer","已开启 "+x.active+" 个"+(x.updates?" · "+x.updates+" 个可更新":""));
   hint("keys",(d.profile||"当前键位")+(x.conflicts.length?" · "+x.conflicts.join("、")+" 键位重叠":" · 方向键与热键正常"));
   const rollback=main.querySelector("[data-action=rollbackCore]");
   if(rollback&&x.rollback&&!d.runtime.running){rollback.dataset.id=x.rollback;rollback.hidden=false}
 }catch(e){console.warn("面板详情",e.message)}
}
let suggestions,detecting=false;
async function detectLocalGame(){
 if(suggestions||detecting)return;
 detecting=true;
 try{
   suggestions=await api("scanGames");
   if(suggestions.directories?.length&&page==="home"&&!data.home.game.found&&!busy&&!modal.open)homeView(data.home);
 }catch(_){ /* Manual selection stays available. */ }
 finally{detecting=false}
}
function homeView(d){
 const restoreFocus=window.ClubTools.keepFocus?.(main);
 const r=d.runtime,mode=sceneActivity(r),found=d.game.found,s=d.saves,gr=d.graphics.values||{};
 const transfer=d.legacyImport;
 const kernels=d.kernels,selected=kernels?.selected||r.engine||"larp";
 const current=kernels?.items?.find(item=>item.id===selected);
 const runtimeVersion=[kernelVariant(current),current&&!current.ready?"待安装":kernelVersionLabel(current?.version||r.coreVersion),
   mode==="game"&&r.session?.renderer==="xess-cuda"?"XeSS-CUDA":"",mode==="game"&&r.session?.neuralRendering?"DLSS 5":""].filter(Boolean).join(" · ");
 const installing=kernelPending(kernels),active=mode!=="idle";
 const ready=r.coreReady&&r.ready;
 const native=found&&!active&&r.nativeReady&&!ready&&!!r.missingGraphics?.length;
 const download=found&&!active&&!r.coreReady&&!current?.ready&&canAcquire(current);
 const headline=active?(mode==="precompile"?"正在编译缓存":"游戏运行中"):!found?"未选择游戏":installing?"正在准备内核":ready?"可以启动":download?"内核待准备":native?"可用原画启动":"需要检查";
 const session=d.sessions||{};
 const failed=!active&&(session.crash||(!r.session?.sessionTag&&r.session?.kind==="game"&&r.session.status==="failed"&&r.session.engine===selected));
 const stalled=failed&&(session.crashDetail?.watchdog??r.session?.watchdog);
 const suggested=!found&&suggestions?.directories?.length;
 const changes=session.changes?.length||0;
 const plan=d.activePlan?.engine===selected?d.activePlan.name:null;
 const recentPlan=plan||session.last?.engine===selected&&session.last.plan;
 const needsInstall=kernels?.onDemand&&download&&!installing;
 const needsExtras=kernels?.onDemand&&found&&r.coreReady&&!ready&&!active&&!installing&&
   !r.missingGraphics?.includes("dlss5")&&(r.trainerEnabled&&!r.trainerReady||native);
 let desc=headline;
 if(active&&mode==="game"&&r.session?.mapRecovery)desc="地图兼容生效中 · 帧生成已暂停";
 else if(active&&(mode==="precompile"||r.precompile?.phase||r.precompile?.detail?.phase))desc=compileLabel(r);
 else if(!active&&!installing){
   if(session.recoveryError)desc="原设置待恢复";
   else if(suggested)desc="找到 "+suggested+" 个游戏目录";
   else if(needsInstall)desc="首次启动需要安装内核";
   else if(needsExtras)desc="启动前需要补齐组件";
   else if(ready&&r.mapRecovery)desc="下次启动启用地图兼容 · 暂停帧生成";
   else if(ready&&r.gpuRecovery)desc="上次显卡异常 · 本次暂停帧生成";
   else if(ready&&failed)desc=changes?"上次异常退出 · "+changes+" 项设置有变化":stalled?"上次长时间无响应后退出":"上次异常退出";
   else if(ready)desc="游戏已就绪";
 }
 const panelStatus=desc==="游戏已就绪"&&recentPlan?"上次方案 · "+recentPlan:desc;
 const start=session.recoveryError?act("recoverSession","恢复设置","arrow-clockwise","play"):
   suggested?act("detectedGame","确认目录","folder-open","play"):
   needsInstall?act("installAndPlay","安装并启动","download-simple","play",'data-engine="'+esc(selected)+'"'):
   needsExtras?act("launch","开始游戏","play","play",'data-engine="'+esc(selected)+'" data-prepare-extras'):
   found?act(download?"prepareKernel":native?"launchNative":"launch",active?headline:installing?"正在准备内核":download?"准备内核":"开始游戏",download?"download-simple":"play","play",`data-engine="${esc(selected)}" ${!installing&&!active&&(download||ready||native)?"":"disabled"}`):act("pickGame","选择游戏目录","folder-open","play");
 const blocked=found&&!active&&!ready&&!download&&!installing&&!needsExtras;
 const graphicsNotice=r.xessIssue?"XeSS-CUDA "+r.xessIssue+"。回到游戏后按 F10 关闭帧生成，再选回倍率。":
   found&&!active&&r.coreReady&&!installing?r.graphicsNotice:"";
 const notice=session.recoveryError||session.externalChanges||(blocked?(native?"当前画质需要额外组件，可先用原画游玩。":r.problems?.[0]||"请检查运行环境。"):graphicsNotice);
 const alert=notice?`<div class="home-notice">${icon(blocked?"warning-circle":"info")}<span>${esc(notice)}</span><div class="home-remedies">${homeNoticeAction(r,download)}${feedbackButton("启动游戏",notice)}</div></div>`:"";
 const update=launcherUpdate||d.updates;
 const actions=navButton("tune",r.session?.kind==="game"&&!active?"游玩报告":"智能调校","magic-wand")+act("repairEnvironment","一键修复","wrench","button",active||installing?"disabled":"")+act("componentCenter","组件更新","download-simple")+`<span data-launcher-update>${update?.state==="available"?updateButton(update):""}</span>`;
 const report=failed&&(session.crashDetail?.report||r.session?.crashReport)?act("openCrash","崩溃日志","folder-open","text-button"):"";
 const inspect=failed?act("investigate","排查闪退","pulse","button attention"):"";
 const quickNative=native&&needsExtras?act("launchNative","原画启动",null,"text-button",'data-engine="'+esc(selected)+'"'):"";
 const safe=found&&!active&&!installing&&r.coreReady?
    act("launchSafe","安全启动","shield-check",failed&&!stalled?"button safe-emphasis":"text-button",'data-engine="'+esc(selected)+'" title="本次以原画启动并临时停用扩展"'):"";
 const compatible=safe&&selected==="larp"&&r.variant==="nvidia"?
    act("launchCompatible","兼容启动",null,stalled?"button safe-emphasis":"text-button",'data-engine="larp" title="地图、手机或剧情卡住时使用。本次保留超分，暂停帧生成和 Reflex。"'):"";
 const rollback=act("rollbackCore","回退内核","clock-counter-clockwise","text-button","hidden");
 const time=d.playtime||{};
 const route=d.route?.length?navButton("map","路线 "+(d.routeDone||0)+" / "+d.route.length,"path","text-button route-jump"):"";
 const history='<div class="session-strip"><span>'+icon("clock")+' 累计 '+esc(played(time.seconds||0))+'</span>'+
    (time.recent&&!failed&&!route?'<span class="last-played">最近游玩 '+esc(date(time.recent))+'</span>':'')+
    route+'<div class="row-actions">'+inspect+rollback+report+quickNative+compatible+safe+'</div></div>';
 const hero=`<section class="dashboard-hero">
   <div class="cover-frame"><img id="game-art" src="assets/brand.png" alt="Grand Theft Auto VI 封面"></div>
   <div class="dashboard-game"><h2 lang="en">Grand Theft Auto <em>VI</em></h2><p class="game-status ${ready&&found&&!failed&&!active&&!installing&&!session.recoveryError?"ready":""}" data-cover-status="${esc(desc)}"><i aria-hidden="true"></i><span title="${esc(panelStatus)}">${esc(panelStatus)}</span></p></div>
   <div class="dashboard-start">${act("openCover","封面模式","arrows-out","button cover-entry",'title="进入封面模式" aria-label="封面模式"')}${start}</div>
   <div class="engine-strip"><span>${icon("cpu")}运行内核 <b>${esc(runtimeVersion)}</b></span>${kernelSelection(kernels,r)}</div>
   ${kernels?kernelStatusLine(kernels):""}${history}
 </section>`;
 const directory=found?d.game.directory:suggested===1?suggestions.directories[0]:d.game.directory;
 const folder=`<section class="dashboard-folder">${tile("folder-open","peach")}<div class="folder-location"><h2>${suggested===1?"找到游戏目录":"游戏目录"}</h2><p title="${esc(directory)}">${directory?'<button type="button" class="path-copy" aria-label="复制游戏目录">'+esc(directory)+'</button>':"尚未选择游戏文件夹"}</p></div><div class="row-actions">${found?folderButton("game","打开"):""}${act(found||suggested?"pickGame":"findGame",found?"更换":suggested?"手动选择":"自动查找",null,"button")}</div></section>`;
 const tool=(id,name,ic,value,tone="")=>`<button class="dashboard-tool ${tone}" data-page="${id}">${tile(ic,tone)}<span><b>${esc(name)}</b><small>${esc(value)}</small></span>${icon("caret-right")}</button>`;
 const frames=r.framePause?(r.framePause.current?" · 本局暂停帧生成":" · 启动时暂停帧生成"):
   d.xessCuda?.enabled?" · XeSS-CUDA "+d.xessCuda.multiplier.replace("x","×"):
   gr.frame_generation&&gr.frame_generation!=="off"?" · "+String(gr.frame_generation).replace(/x$/i,"×"):"";
 const renderer=r.framePause||d.xessCuda?.enabled?"":gr.frame_generation&&gr.frame_generation!=="off"?gr.frame_generator:gr.upscaler;
 const technology=renderer&&renderer!=="off"?" · "+renderer.toUpperCase():"";
 const resolution=gr.resolution?String(gr.resolution).replace(/x/i," × "):"按电脑配置";
 const slotCount=s.slots?.length||0;
 const last=s.latest?date(s.latest):null;
 const saveHint=importInProgress(transfer)?"正在导入旧存档…":s.readError?"暂时无法读取，点击重试":slotCount?slotCount+" 个存档"+(last?" · "+last:""):"查看进度与备份";
 const caching=tool("cache","编译缓存","stack",compileLabel(r),"aqua");
 const trainerHint=r.capabilities?.trainer===false?"查看内核支持情况":r.trainerEnabled?(r.trainerReady?"GHST · F4 呼出":"GHST 待安装"):"管理本地扩展";
 const grid=`<div class="dashboard-tools">${tool("verify","文件校验","shield-check","检查游戏完整性","peach")}${tool("saves","本地存档","floppy-disk",saveHint,"lilac")}${caching}${tool("graphics","画质与性能","sliders-horizontal",resolution+technology+frames,"peach")}${tool("keys","键鼠映射","keyboard",d.profile||"查看键位与鼠标","lilac")}${tool("trainer","游戏扩展","puzzle-piece",trainerHint,"aqua")}</div>`;
 const hotkeys=(d.hotkeys||[]).map(h=>`<span class="dashboard-shortcut"><kbd>${esc(h.key)}</kbd>${esc(h.label)}</span>`).join("");
 const shortcutRow=hotkeys?`<section class="dashboard-hotkeys" aria-label="游戏内快捷键"><strong>游戏内快捷键</strong><span title="Ctrl + Alt + B 标记问题">Ctrl + Alt + ${helpKey()} 速查</span>${hotkeys}</section>`:"";
 setBody(hero+saveImportNotice(transfer)+alert+folder+grid+title("游戏面板",actions,shortcutRow));
 for(const button of main.querySelectorAll(".dashboard-start > :is(.play,.cover-entry)")){
   const lens=document.createElement("club-lens");
   lens.setAttribute("aria-hidden","true");
   button.prepend(lens);
 }
 const path=main.querySelector(".path-copy");
 if(path){
   ClubSurface.pathText(path,directory);
   path.onclick=async()=>{try{await api("copyText",{text:directory});notify("已复制游戏目录")}catch(e){notify(e.message,true)}};
 }
 $(".sidebar [data-page=settings]")?.classList.toggle("needs-help",!!failed);
 if(!active)void fillDashboard(d);
 if(!found&&!active)void detectLocalGame();
 $("#version").textContent=versionLabel(d.version);
 applyAppearance(d.appearance);lastActivity=mode;restoreFocus?.();
 experience.dashboardReady();
}
function fieldHtml(f,v,kind){
 const impact=kind==="graphics"?players.cost(f.key):"";
 const attrs=`data-field="${esc(f.key)}" data-edit="${kind}" aria-label="${esc(f.label)}"`;
 let ctl;
 if(f.type==="bool"){ctl=`<input class="toggle" type="checkbox" ${attrs} ${v?"checked":""}>`}
 else if(f.type==="select"){
   const opts=(f.options||[]).map(o=>typeof o==="object"?o:{value:o,label:o});
   if(v!==undefined&&!opts.some(o=>String(o.value)===String(v)))opts.push({value:v,label:`${v}（当前值）`});
   ctl=`<select ${attrs}>${opts.map(o=>`<option value="${esc(o.value)}" ${o.disabled?"disabled":""} ${String(o.value)===String(v)?"selected":""}>${esc(o.label)}</option>`).join("")}</select>`;
 }else ctl=`<input type="${f.type==="number"?"number":"text"}" ${attrs} value="${esc(v)}" ${f.min!==undefined?`min="${esc(f.min)}"`:""} ${f.max!==undefined?`max="${esc(f.max)}"`:""} ${f.step!==undefined?`step="${esc(f.step)}"`:""}>`;
 return `<label class="field" title="${esc(impact)}"><span>${esc(f.label)}${impact?'<small class="impact">'+esc(impact)+'</small>':""}</span>${ctl}</label>`;
}



let keyboardDiagram, selectedPhysical="KeyW", keyTab="diagram", keyPage=0, graphicsTab="common", controllerEdits={};
const editStatus='<span class="edit-status" data-edit-status role="status"></span>';
function workspaceTabs(label,items,active,attr){
 return '<div class="workspace-tabs" role="group" aria-label="'+esc(label)+'">'+items.map(([id,name])=>
   '<button type="button" class="workspace-tab" '+attr+'="'+esc(id)+'" aria-pressed="'+(id===active)+'">'+esc(name)+'</button>').join("")+'</div>';
}
function keyChange(s,k){return changes.keys.get(s+"\x1f"+k)}
function setKey(s,k,value,inherit=false){
 const shared=data.keys.scenes.find(item=>item.id===s)?.bindings.find(item=>item.key===k)?.bindingScene;
 if(shared)s=shared;
 const id=s+"\x1f"+k, original=s==="car"&&k==="work_vehicle"?{value:data.keys.workVehicle?"1":"0"}:s==="mouse"?data.keys.mouse?.find(f=>f.key===k):
   data.keys.scenes.find(item=>item.id===s)?.bindings.find(item=>item.key===k);
 if(original && (inherit?original.inherited:!original.inherited && String(original.value)===String(value)))changes.keys.delete(id);
 else changes.keys.set(id,inherit?{scene:s,key:k,inherit:true}:{scene:s,key:k,value});
 syncSaveButton();
 if(s!=="mouse" && page==="keys"){
   if($("#keymap-display"))keyboardDiagram?.update();
   highlightConflicts();
   const guide=main.querySelector(".scene-guide");
   if(guide)guide.outerHTML=sceneGuide(data.keys,scene);
   const row=main.querySelector('#keyRows [data-key="'+CSS.escape(k)+'"]')?.closest(".key-row");
   const note=row?.querySelector(".key-name small"),undo=row?.querySelector("[data-action=inherit]");
   if(note) note.hidden=!inherit;
   if(undo) undo.hidden=inherit;
 }
}
function effectiveKeys(d,scope){
 const list = d.scenes.find(s=>s.id===scope);
 if(!list) return [];
 function valueFor(s,b){
   const change=keyChange(b.bindingScene||s,b.key);
   if (change && !change.inherit) return change.value;
   if (s==="global" || !(change?.inherit||b.inherited)) return b.value;
   // In the adapter a phone's Back action follows the menu's B before the global B.
   const parent = s==="phone" && b.key==="B" ? "menu" : "global";
   const base=d.scenes.find(item=>item.id===parent)?.bindings.find(row=>row.key===b.key);
   return base?valueFor(parent,base):"none";
 }
 return list.bindings.map(b=>{
   const c=keyChange(b.bindingScene||scope,b.key);
   const row={...b,value:valueFor(scope,b),inherited:c?!!c.inherit:b.inherited};
   if(scope==="work"&&d.stickLayout==="native"&&["shoot_key","aim_key"].includes(b.key)){
     const source=d.scenes.find(s=>s.id===b.bindingScene)?.bindings.find(r=>r.key===b.key);
     row.editValue=c?.value??source?.value??"none";
     if(c){
       const defaultButton=b.key==="shoot_key"?"Mouse1":"Mouse2";
       const vk=window.ClubKeymap.vkOf(row.editValue.trim());
       row.value=[1,2,4,5,6].includes(vk)?row.editValue:vk?defaultButton+", "+row.editValue:defaultButton;
     }
   }
   return row;
 });
}
function keyConflicts(scope,includeOpposites=true){
 const d=data.keys;
 const initial=d.scenes.find(s=>s.id===scope)?.bindings||[];
 const rows=effectiveKeys(d,scope);
 // Dedicated flight actions override the inherited ground controls.
 const relevant=scope==="flight"&&d.stickLayout==="club"?rows.filter(b=>/^Flight/.test(b.key)):rows;
 return window.ClubKeymap.conflicts(relevant,initial,includeOpposites);
}
function highlightConflicts(){
 if(!$("#keyRows"))return;
 const warnings=keyConflicts(scene);
 for(const input of main.querySelectorAll(".key-input")){
   const issue=warnings.find(c=>[c.row.key,c.other.key].includes(input.dataset.key));
   input.closest(".key-row").classList.toggle("key-warning",!!issue);
   input.title=issue?issue.token.raw+" 同时用于 "+issue.row.label+"、"+issue.other.label:"";
 }
}
async function confirmKeyConflicts(){
 const descriptions=[];
 for(const scope of data.keys.scenes){
   for(const {row,other,token} of keyConflicts(scope.id,false)){
     const label=b=>window.ClubKeymap.labelFor(scope.id,b);
     descriptions.push(scope.label+" · "+token.raw+" 同时用于「"+label(row)+"」和「"+label(other)+"」");
   }
 }
 if(!descriptions.length)return true;
 return confirmBox("有 "+descriptions.length+" 处按键共用",descriptions.slice(0,4).join("。")+"。同一按键可能只执行优先级更高的操作。","仍然保存","返回调整");
}
function flightControls(layout){
 const ids=layout==="vodka"
   ?["AircraftPitchForward","AircraftPitchBack","AircraftThrottleUp","AircraftThrottleDown","AircraftFire"]
   :layout==="native"
   ?["flight_pitch_down","flight_pitch_up","flight_throttle_up","flight_throttle_down","flight_fire"]
   :["FlightPitchDown","FlightPitchUp","FlightThrottleUp","FlightThrottleDown","FlightFire"];
 return ids.map((key,i)=>({key,value:["W","S","Shift","Ctrl","Mouse1, Space"][i]}));
}
function sceneGuide(d,scope){
 const native=d.stickLayout==="native",club=d.stickLayout==="club";
 const summaryRows=new Map();
 const movement=club?"on_foot":"global";
 function binding(from,key,locked){
   if(locked)return '<kbd class="scene-fixed" title="内核固定键位">'+esc(locked)+'</kbd>';
   if(!summaryRows.has(from))summaryRows.set(from,new Map(effectiveKeys(d,from).map(b=>[b.key,b])));
   const row=summaryRows.get(from).get(key);
   if(!row)return "—";
   const tokens=(row.value??"").split(",").map(t=>t.trim()).filter(t=>t&&!/^(none|off|unbound)$/i.test(t));
   const mouse={Mouse1:"鼠标左键",Mouse2:"鼠标右键",Mouse3:"鼠标中键",Mouse4:"鼠标侧键 4",Mouse5:"鼠标侧键 5"};
   const text=tokens.map(t=>mouse[t]||t).join("、")||"未绑定";
   return '<button type="button" class="scene-key" data-stick-scene="'+esc(from)+'" data-stick-key="'+esc(key)+'" aria-label="更改'+esc(row.label)+'，'+esc(text)+'">'+esc(text)+'</button>';
 }
 const line=(name,value)=>'<div class="scene-line"><span>'+name+'</span><div>'+value+'</div></div>';
 const pair=(a,b)=>a+' <span class="scene-divider">/</span> '+b;
 const rightScope=club?"on_foot":"global";
 const directions=(name,a,b,x,y)=>line(name,pair(binding(rightScope,a,native?x:null),binding(rightScope,b,native?y:null)));
 const rightAxes=()=>directions("右摇杆 上 / 下","LookUp","LookDown","I","K")+directions("右摇杆 左 / 右","LookLeft","LookRight","J","L");
 const move=dir=>binding(movement,native?"move_"+dir.toLowerCase():"Move"+dir);
 let help,rows="",mode="",reset="";
 if(scope==="flight"){
   const defaults=flightControls(d.stickLayout);
   const [front,back,up,down,fire]=defaults.map(b=>binding("flight",b.key));
   rows=line("前进 / 后退",pair(front,back))+line("上升 / 下降",pair(up,down))+line("开火",fire);
   const current=summaryRows.get("flight");
   const pilot=defaults.map(b=>current.get(b.key)).filter(Boolean);
   const actions=[...current.values()].filter(b=>!club||/^Flight/.test(b.key));
   const conflict=ClubKeymap.conflicts(actions,[]).some(c=>pilot.includes(c.row)||pilot.includes(c.other));
   const missing=pilot.some(b=>!b.value||/^(none|off|unbound)$/i.test(b.value));
   const pending=[...changes.keys.values()].some(b=>b.scene==="flight");
   help=conflict?"飞行按键有重复，请把不同动作分开。":missing?"有飞行动作未绑定，点击下方按键即可设置。":
     pending?"保存后重新进入游戏，按新键位飞行。":"先升空再前后倾。配合上升保持高度，武装直升机可开火。";
   if(pilot.length===defaults.length&&defaults.some(b=>current.get(b.key).value!==b.value))
     reset='<button type="button" class="text-button" data-reset-flight title="恢复 W / S、Shift / Ctrl 和鼠标左键、空格">恢复推荐键位</button>';
 }else if(scope==="fishing"){
   help="按画面提示控竿或收线。需要转圈时，按住右摇杆拖动键并用鼠标画圈，或依次按方向键。";
   if(d.autoWorkVehicle)rows+=line("控竿 上 / 下",pair(move("Up"),move("Down")))+line("控竿 左 / 右",pair(move("Left"),move("Right")));
   rows+=rightAxes();
   if(d.stickLayout==="vodka")rows+=line("按住并用鼠标转动",binding("global","RightStickMouse"));
   else{
     rows+=line("拖动左摇杆",binding("global","left_stick_drag"))+line("拖动右摇杆",binding("global","right_stick_drag"));
     if(native)rows+=line("鼠标模拟右摇杆",binding("global","right_stick_mouse"));
   }
 }else if(d.autoWorkVehicle){
   help="支持的工程车会自动切换。伸缩或收放绳索时，按住组合键，再按提示控制支臂。";
   const work=(nativeKey,padKey)=>binding("work",native?nativeKey:padKey);
   rows=line("油门 / 刹车",pair(work("move_up","MoveUp"),work("move_down","MoveDown")))+
     line("抬臂 / 降臂",pair(work("shoot_key","RT"),work("aim_key","LT")))+line("伸缩 / 绳索组合键",work("cover","RB"))+rightAxes();
 }else if(native){
   const active=(keyChange("car","work_vehicle")?.value??(d.workVehicle?"1":"0"))==="1";
   mode='<div class="row-actions" role="group" aria-label="驾驶方式">'+[["0","普通驾驶"],["1","作业模式"]].map(([v,name])=>
     '<button type="button" class="seg'+((v==="1")===active?' active':'')+'" aria-pressed="'+((v==="1")===active)+'" data-work-vehicle="'+v+'">'+name+'</button>').join("")+'</div>';
   help="此内核需手动选择作业模式，保存并重启游戏后生效。作业时用扳机控制油门和刹车，绳索键可配合支臂方向使用。";
   rows=line("作业支臂 上 / 下",pair(move("Up"),move("Down")))+line("伸缩 / 绳索组合键",binding("global","cover"))+rightAxes();
 }else{
   help="按画面提示控制左、右摇杆。左摇杆纵轴用于车辆的作业动作。";
   rows=line("左摇杆 上 / 下",pair(binding("car","LeftStickUp",null),binding("car","LeftStickDown",null)))+
     (club?line("右摇杆 上 / 下",pair(binding("car","LookUp"),binding("car","LookDown")))+line("右摇杆 左 / 右",pair(binding("car","LookLeft"),binding("car","LookRight"))):rightAxes());
   if(String(keyChange("mouse","keyboard_driving")?.value??d.mouse?.find(f=>f.key==="keyboard_driving")?.value)==="0")
     mode='<button type="button" class="text-button" data-key-tab="mouse">键盘驾驶已关闭 · 打开鼠标设置</button>';
 }
 const label=scope==="flight"?"直升机":scope==="work"?"工程车":"钓鱼";
 return '<section class="scene-guide" aria-label="'+label+'操作"><div class="scene-help"><p>'+help+'</p>'+reset+feedbackButton(label+"键位")+'</div>'+mode+'<div class="scene-bindings">'+rows+'</div></section>';
}
function keyRows(focusAction){
 const wrap=$("#keyRows");if(!wrap)return;
 const current=document.activeElement;
 const editing=!focusAction&&wrap.contains(current)&&current.matches(".key-input");
 const caret=editing?[current.selectionStart,current.selectionEnd,current.selectionDirection]:null;
 if(editing)focusAction=current.dataset.key;
 const all=effectiveKeys(data.keys,scene);
 const q=keySearch.trim().toLowerCase(), rows=all.filter(b=>(b.key+" "+b.label+" "+window.ClubKeymap.labelFor(scene,b)+" "+b.value).toLowerCase().includes(q));
 const rowHeight=parseFloat(getComputedStyle(wrap).getPropertyValue("--binding-row-height"))||38;
 const footer=$("#keyPager"),panel=wrap.closest(".input-workspace");
 const available=ClubSurface.layoutRect(main).bottom-ClubSurface.layoutRect(wrap).top;
 const reserved=footer.offsetHeight+parseFloat(getComputedStyle(footer).marginTop)+
   parseFloat(getComputedStyle(panel).paddingBottom)+parseFloat(getComputedStyle(main).paddingBottom)+8;
 const count=Math.max(1,Math.min(10,Math.floor((available-reserved)/rowHeight)));
 const last=Math.max(0,Math.ceil(rows.length/count)-1);
 if(focusAction){const index=rows.findIndex(b=>b.key===focusAction);if(index>=0)keyPage=Math.floor(index/count)}
 keyPage=Math.max(0,Math.min(last,keyPage));
 const first=keyPage*count;
 wrap.innerHTML=rows.length?rows.slice(first,first+count).map(b=>
   `<div class="key-row"><div class="key-name" title="${esc(b.label)}">${esc(window.ClubKeymap.labelFor(scene,b))}<small ${b.inherited?"":"hidden"}>继承</small></div><input data-key="${esc(b.key)}" aria-label="${esc(window.ClubKeymap.labelFor(scene,b))}的按键" class="key-input" spellcheck="false" value="${esc(b.editValue??b.value)}"><div class="row-actions">`+
   `<button type="button" class="icon-button" data-map-for="${esc(b.key)}" title="在图上选择按键" aria-label="在图上更改${esc(b.label)}">${icon("crosshair")}</button>`+
   `<button type="button" class="icon-button" data-action="record" data-key-id="${esc(b.key)}" title="录入实际按键" aria-label="录入${esc(b.label)}">${icon("keyboard")}</button>`+
   (scene!=="global"&&data.keys.supportsInherit!==false?`<button class="icon-button" data-action="inherit" data-key-id="${esc(b.key)}" title="恢复继承" aria-label="恢复继承" ${b.inherited?"hidden":""}>${icon("arrow-clockwise")}</button>`:"")+
   `</div></div>`).join(""):empty("没有匹配的操作。");
 highlightConflicts();
 footer.querySelector("[data-key-page=prev]").disabled=keyPage===0;
 footer.querySelector("[data-key-page=next]").disabled=keyPage===last;
 footer.querySelector("output").textContent=rows.length?`${first+1}–${Math.min(first+count,rows.length)} / ${rows.length} 项`:"0 项";
 if(focusAction){
   const input=wrap.querySelector('[data-key="'+CSS.escape(focusAction)+'"]');
   if(input){
     input.focus({preventScroll:true});
     if(caret)input.setSelectionRange(...caret);
     else input.select();
   }
 }
}
function keysView(d,focusAction){
 keyboardDiagram=null;
 if(d.available===false||!d.scenes?.length){setBody(title("键鼠映射")+panel(kernelName(d.engine)+" 键鼠设置",`<p class="help">${esc(d.message||"该内核在游戏内管理键位。")}</p>`));return}
 const choices=d.scenes.map(s=>[s.id,s.label]);
 if(d.stickLayout)for(const [id,label] of [["work","工程车"],["fishing","钓鱼"]]){
   if(!choices.some(([name])=>name===id))choices.push([id,label]);
 }
 if(!choices.some(([id])=>id===scene))scene=d.scenes[0].id;
 const special=d.stickLayout&&["work","fishing","flight"].includes(scene);
 const hasRows=d.scenes.some(s=>s.id===scene&&s.bindings.length);
 const native=d.variant==="amd";
 const showProfiles=d.profileToolsAvailable??d.supportsProfiles??!native;
 const showController=d.controllerToolsAvailable??d.supportsInputTools??!native;
 const tabs=[["diagram","键鼠图"],["list","动作列表"]];
 if(d.mouse?.length)tabs.push(["mouse","鼠标"]);
 if(showProfiles)tabs.push(["profiles","键位方案"]);
 if(showController)tabs.push(["controller","手柄"]);
 if(!tabs.some(([id])=>id===keyTab))keyTab="diagram";
 const profiles=d.profiles||[];
 const profile=showProfiles&&profiles.length?`<select class="select" id="profile" aria-label="当前键鼠方案">${profiles.map(p=>`<option value="${esc(p.id)}" ${p.id===d.active?"selected":""}>${esc(p.name)}</option>`).join("")}</select>`:"";
 const tabsBar=workspaceTabs("键鼠设置",tabs,keyTab,"data-key-tab");
 const scenes=choices.length>1?`<div class="scene-tabs" role="group" aria-label="映射场景">${choices.map(([id,label])=>`<button type="button" class="seg ${id===scene?"active":""}" aria-pressed="${id===scene}" data-scene="${esc(id)}">${esc(label)}</button>`).join("")}</div>`:"";
 const guide=special?sceneGuide(d,scene):"";
 let content;
 if(keyTab==="diagram"){content=scenes+guide+(hasRows?'<div id="keymap-display"></div>':"")}
 else if(keyTab==="list"){
   content=scenes+(!hasRows?guide:`<input type="search" id="keySearch" class="search binding-search" aria-label="搜索操作或按键" placeholder="搜索当前场景的操作或按键" value="${esc(keySearch)}">`+
    '<div id="keyRows"></div><div id="keyPager" class="binding-pager"><output aria-live="polite"></output><button type="button" class="button" data-key-page="prev">上一页</button><button type="button" class="button" data-key-page="next">下一页</button></div>');
 }
 else if(keyTab==="mouse"){
   content='<div class="form-grid">'+d.mouse.map(f=>fieldHtml(f,keyChange("mouse",f.key)?.value??f.value,"mouse")).join("")+'</div>';
 }else content='<div id="inputExtras" aria-busy="true">正在读取…</div>';
 setBody(title("键鼠映射",(keyTab==="diagram"&&hasRows?players.btn("auditKeys","核对")+players.btn("testKeys","测试按键"):"")+profile+editStatus+act("saveKeys","保存","check","primary"),tabsBar)+
   `<section class="glass panel input-workspace ${keyTab==="diagram"?"keymap-panel":keyTab==="list"?"key-list-panel":""}" data-input-view="${keyTab}">${content}</section>`);
 const container=main.querySelector(".page");
 container.onclick=e=>{
   const tab=e.target.closest("[data-key-tab]"),pager=e.target.closest("[data-key-page]"),map=e.target.closest("[data-map-for]"),stick=e.target.closest("[data-stick-key]");
   const work=e.target.closest("[data-work-vehicle]");
   if(e.target.closest("[data-reset-flight]")){
     for(const {key,value} of flightControls(d.stickLayout))setKey("flight",key,value);
     keysView(d);
     notify("已恢复推荐飞行键位。"+(changes.keys.size?"请保存后重新进入游戏。":""));
   }
   else if(work){
     setKey("car","work_vehicle",work.dataset.workVehicle);
     keysView(d);
   }
   else if(tab)switchTab(tab,()=>{keyTab=tab.dataset.keyTab;keysView(d)},"[data-input-view]");
   else if(stick)recordKey(stick.dataset.stickKey,stick.dataset.stickScene);
   else if(pager&&!pager.disabled){const step=pager.dataset.keyPage==="next"?1:-1;keyPage+=step;keyRows();window.ClubTools.slideContent($("#keyRows"),step)}
   else if(map){keyTab="diagram";keysView(d);keyboardDiagram.target(map.dataset.mapFor)}
 };
 if(keyTab==="diagram"&&hasRows){
   keyboardDiagram=window.ClubKeymap.mount($("#keymap-display"),{
     scene,engine:d.engine||"larp",variant:d.variant,extensionHotkeys:{...d.extensionHotkeys,...d.auxiliaryHotkeys},chosen:selectedPhysical,gestures:d.supportsGestures!==false,alternates:d.supportsAlternates!==false,wheel:d.supportsWheel!==false,
     rows:()=>effectiveKeys(d,scene),warnings:()=>keyConflicts(scene),remember:code=>{selectedPhysical=code},
     set:(id,v)=>setKey(scene,id,v),jump:id=>{keyTab="list";keySearch="";keysView(d,id)}
   });
 }else if(keyTab==="list"){
   keyRows(focusAction);
   requestAnimationFrame(()=>{if(container.isConnected&&keyTab==="list")keyRows(focusAction)});
 }
 else if($("#inputExtras")){
   const extras=$("#inputExtras");
   window.ClubInputTools.mount(extras,{api:(name,args)=>api(name,{...args,engine:d.engine||"larp"}),view:keyTab,drafts:controllerEdits,changed:syncSaveButton,
     refresh:()=>render("keys",true),notify,confirm:confirmBox}).catch(e=>{if(extras.isConnected)extras.textContent=e.message});
 }
 syncSaveButton();
}
let resizeKeys=0;
ClubSurface.onLayout(()=>{
 if(page!=="keys"||keyTab!=="list"||modal.open)return;
 cancelAnimationFrame(resizeKeys);
 resizeKeys=requestAnimationFrame(()=>{if(page==="keys"&&keyTab==="list")keyRows()});
});
function recordKey(id,scope=scene){
 const row=effectiveKeys(data.keys,scope).find(item=>item.key===id);
 if(!row)return;
 $("#modal-body").innerHTML=`<h2>录入按键</h2><p class="help">在下方区域按键、点击鼠标或滚动滚轮，替换「${esc(row.label)}」的首个按键。</p><button id="recordTarget" class="button" style="height:78px;width:100%;margin-top:15px">等待输入…</button><div class="row-actions">${backdropBtn()}</div>`;
 modal.showModal();const target=$("#recordTarget");target.focus();
 const commit=v=>{
   if(!v)return;
   if((data.keys.supportsWheel===false||row.supportsWheel===false)&&/^Wheel/.test(v)){notify("此操作需要键盘键或鼠标按钮。",true);return}
   const saved=row.editValue??row.value;
   const previous=row.supportsAlternates===false||data.keys.supportsAlternates===false?String(saved).split(",")[0]:saved;
   const next=window.ClubKeymap.assignValue(previous,v,"primary",data.keys.supportsGestures===false||row.supportsGestures===false?"":"keep");
   setKey(scope,id,next);modal.close();
   if(keyTab==="diagram"||!$("#keyRows")){
     keysView(data.keys);
     main.querySelector('[data-stick-scene="'+CSS.escape(scope)+'"][data-stick-key="'+CSS.escape(id)+'"]')?.focus({preventScroll:true});
   }else keyRows();
 };
 target.onkeydown=e=>{e.preventDefault();if(!e.repeat)commit(window.ClubKeymap.eventToken(e))};
 target.onpointerdown=e=>{e.preventDefault();commit(["Mouse1","Mouse3","Mouse2","Mouse4","Mouse5"][e.button])};
 target.oncontextmenu=e=>e.preventDefault();
 target.onwheel=e=>{e.preventDefault();if(e.deltaY)commit(e.deltaY<0?"WheelUp":"WheelDown")};
}

const planNames={performance:"高帧率",balanced:"均衡",quality:"高画质",stable:"稳定"};
let experimentalGroup="";
const graphicsGroups=[
 ["display","显示",["console","resolution","resolution_s","resolution_x","res_s","res_x","display_mode","upscaler","upscaler_mode","upscaler_sharpening","upscaler_sharpener","texture_sharpness","anisotropic_filtering","ray_reconstruction","hdr","stretch"]],
 ["visuals","视角与特效",["fov_third_on_foot","fov_third_vehicle","fov_first_on_foot","fov_first_vehicle","motion_blur","depth_of_field","vignette","aim_vignette","dark_edges","heat_haze","color_filter","rain_fix","full_reflections","film_grain","lens_flares","hdr_paper_white","hdr_peak_nits"]],
 ["frames","帧率",["frame_generator","frame_generation","frame_rate","frame_pacing","reflex","antilag2","fg_backend","sync_interval","perf_overlay"]],
 ["memory","显存",["texture_detail","card_budget_mb","stream_budget_mb","nvapi_cvv","vram_reserve"]],
 ["game","游戏",["map_compat","tv_compat","first_person","first_person_fov","skip_intro","draw_scale","crowd_density","traffic_density","skip_bink","advisor","language","weather_fix","hud_placement","hud_scale"]],
 ["overlay","监控",["perf_overlay","panel_small_detail","panel_corner","panel_position","panel_scale","menu_scale","panel_color","panel_opacity","overlay_opacity","perf_alerts"]],
 ["advanced","实验",[]]
];
function graphicsGroup(field){
 if(field.experimental)return "advanced";
 if(field.group==="性能面板")return "overlay";
 if(field.group==="光色"||field.group==="视角与特效")return "visuals";
 const known=graphicsGroups.find(([, , keys])=>keys.includes(field.key));
 if(known)return known[0];
 if(/budget|memory|vram|texture/i.test(field.key)||field.group==="显存")return "memory";
 if(/frame|fps|vsync|reflex/i.test(field.key)||field.group==="帧率")return "frames";
 if(/resol|^res_|hdr|upscal/i.test(field.key)||field.group==="显示")return "display";
 return "game";
}
let sdkTimer=0, sdkPolling=false, sdkRequest=false, sdkAttempt=0;
let sdkProblem="", observedSource="", switchedSource=false;
const sdkLabels={searching:"正在准备下载",downloading:"正在下载",importing:"正在导入",verifying:"正在校验",installing:"正在安装"};
function sdkProgress(t,compact){
 const received=Math.max(0,Number(t.receivedBytes)||0),total=Math.max(0,Number(t.totalBytes)||0);
 const measured=total>0&&["downloading","importing","verifying","installing"].includes(t.phase);
 const percent=measured?Math.min(100,Math.floor(received*100/total)):null;
 const count=measured?size(received)+" / "+size(total)+(compact?"":" · "+percent+"%"):received?size(received):"";
 const state=sdkLabels[t.phase]||"正在准备";
 return '<div class="sdk-transfer"><span class="sdk-description">'+
   (compact?'DLSS · ':'')+esc(state)+'</span>'+
   '<span class="sdk-count">'+esc(count)+(compact&&measured?' · '+percent+'%':'')+'</span>'+
   '<progress aria-label="DLSS 获取进度" max="100" '+(measured?'value="'+percent+'"':'')+'></progress></div>';
}
function sdkPanelContents(status,scope,compact,streamline=false){
 const complete=scope==="vodka"||streamline,t=status.transfer||{},receiving=t.state==="downloading";
 const ready=complete?status.streamlineReady:status.ready;
 if(ready&&!sdkRequest&&!sdkProblem)return compact?"":badge("已就绪","check-circle");
 const relevant=t.state==="error"&&(complete||!t.complete||!ready);
 const error=sdkProblem||(relevant?(t.error||"下载中断。"):"");
 const label=error?"重试下载":complete?"获取完整 DLSS":"获取 DLSS";
 const start=receiving||sdkRequest||ready?"":act("installSdk",label,"download-simple",compact?"text-button":"button");
 const fullError=String(error).trim(),summary=fullError.startsWith("获取失败，请重试或导入离线组件包。")?"下载未完成，请重试。":
   fullError.length>85?fullError.slice(0,82)+"…":fullError;
 const statusText=sdkRequest?'<span class="sdk-description" role="status">正在准备…</span>':
   error?'<span class="sdk-error" role="status" title="'+esc(fullError)+'">'+esc(summary)+'</span>':receiving?sdkProgress(t,compact):"";
 return statusText+'<div class="sdk-actions">'+start+'</div>';
}
function sdkView(status,active,compact){
 const engine=active?.engine||"larp";
 const streamline=engine==="larp"&&active?.native14&&({...active.values,...changes.graphics}).fg_backend==="streamline";
 if(status.transfer?.state==="downloading")watchSdk();
 return `<div class="sdk-widget ${compact?"compact":""}" data-sdk-view="${compact?"compact":"full"}" data-sdk-engine="${esc(engine)}" data-streamline="${!!streamline}">${sdkPanelContents(status,engine,compact,streamline)}</div>`;
}
function updateSdkMeter(area,html){
 const current=area.querySelector(".sdk-transfer");
 if(!current)return false;
 const template=document.createElement("template");template.innerHTML=html;
 const next=template.content.querySelector(".sdk-transfer");
 if(!next)return false;
 for(const name of [".sdk-description",".sdk-count"]){
   const old=current.querySelector(name),value=next.querySelector(name).textContent;
   if(old.textContent!==value)old.textContent=value;
 }
 const bar=current.querySelector("progress"),amount=next.querySelector("progress").getAttribute("value");
 if(amount===null)bar.removeAttribute("value");else bar.setAttribute("value",amount);
 return true;
}
function showSdk(status,allowSourceChange=true){
 const transfer=status.transfer||{};
 if(allowSourceChange&&transfer.state==="downloading"&&transfer.phase==="downloading"&&transfer.source){
   if(observedSource&&observedSource!==transfer.source)switchedSource=true;
   observedSource=transfer.source;
 }
 for(const route of ["about","graphics"]){if(data[route])data[route].graphicsSdk=status}
 for(const area of main.querySelectorAll("[data-sdk-view]")){
   const content=sdkPanelContents(status,area.dataset.sdkEngine,area.dataset.sdkView==="compact",area.dataset.streamline==="true");
   if(area.sdkHtml===content)continue;
   if(updateSdkMeter(area,content)){area.sdkHtml=content;continue}
   const focused=document.activeElement?.closest("[data-action]"),op=focused&&area.contains(focused)?focused.dataset.action:null;
   area.innerHTML=content;area.sdkHtml=content;
   if(op){const back=area.querySelector('[data-action="'+CSS.escape(op)+'"]')||area.querySelector("button:not(:disabled)");back?.focus({preventScroll:true})}
 }
 if(transfer.state==="downloading")watchSdk();
}
function watchSdk(delay=480){
 if(!sdkTimer)sdkTimer=setTimeout(pollSdk,delay);
}
async function pollSdk(){
 sdkTimer=0;
 if(sdkPolling||sdkRequest){watchSdk();return}
 sdkPolling=true;const attempt=sdkAttempt;
 try{
   const status=await api("graphicsSdk");
   if(attempt!==sdkAttempt||sdkRequest)return;
   if(!status?.transfer)return;
   sdkProblem="";showSdk(status);
   if(status.transfer.state==="ready"){
     if(page==="graphics")pictureNotice();
     notify(status.transfer.complete?"DLSS 和 Streamline 已就绪":"DLSS 已就绪");
   }else if(status.transfer.state==="error"&&!main.querySelector("[data-sdk-view]"))notify("DLSS 获取中断，可在图形组件中重试。",true);
 }catch(e){
   if(attempt===sdkAttempt){
     sdkProblem=e.message||"暂时无法读取下载进度。";
     const last=data.graphics?.graphicsSdk||data.about?.graphicsSdk;
     if(last)showSdk({...last,transfer:{...last.transfer,state:"error"}},false);
     if(!unavailable)watchSdk(1800);
   }
 }finally{sdkPolling=false}
}
async function startSdk(op,el){
 if(sdkRequest)return;
 const view=data[page],scope=el.closest("[data-sdk-engine]")?.dataset.sdkEngine||view?.engine||view?.kernels?.selected||view?.kernelStatus?.selected||"larp";
 const previous=view?.graphicsSdk||{},params={engine:scope,complete:scope==="vodka"||!!el.closest('[data-streamline="true"]')};
 const method=op==="installSdk"?"installGraphicsSdk":op==="sdkImportZip"?"pickGraphicsArchive":"pickGraphicsSdk";
 ++sdkAttempt;sdkRequest=true;sdkProblem="";observedSource="";switchedSource=false;showSdk(previous,false);
 try{
   if(!await termsDialog(await api("usageTerms")))return;
   let status;
   if(op==="installSdk"&&(view?.onDemand||view?.kernels?.onDemand)){
     if(!await prepareComponent(params.complete?"streamline":"dlss"))return;
     status=await api("graphicsSdk");
   }else status=await api(method,params);
   if(!status)return;
   sdkRequest=false;showSdk(status);
   if(status.transfer?.state==="ready"||(params.complete?status.streamlineReady:status.ready)){
     if(page==="graphics")pictureNotice();
     notify("DLSS 已就绪");
   }
 }catch(e){sdkProblem=e.message||"暂时无法准备组件。";if(!main.querySelector("[data-sdk-view]"))notify("暂时无法准备 DLSS，请在图形组件中查看。",true)}
 finally{
   sdkRequest=false;const current=data.graphics?.graphicsSdk||data.about?.graphicsSdk||previous;
   showSdk(current,false);
 }
}
function graphicsAddons(nvidia,amd,active){
 if(active?.variant==="amd"){
   const ready=active.runtimeGraphics?.fsrAvailable&&active.runtimeGraphics?.fsrFrameGenerationAvailable;
   return '<div class="module-row"><div class="module-main"><h3>AMD FSR</h3><p>超分辨率与帧生成。优先使用内核附带的组件，也可在组件更新里选择其他版本。</p></div>'+
     (ready||amd.ready?badge("已就绪","check-circle"):act("installFsr","获取 FSR","download-simple"))+'</div>';
 }
 if(active?.engine==="vodka"){
   const usable=active.runtimeGraphics||{},complete=usable.dlssAvailable||nvidia.streamlineReady;
   const amdReady=(usable.fsrAvailable||amd.upscalerReady)&&(usable.fsrFrameGenerationAvailable||amd.frameGenerationReady);
   return `<div class="module-row sdk-module"><div class="module-main"><h3>NVIDIA® DLSS</h3><p>${nvidia.ready&&!complete?"还需要 Streamline。":"含 Streamline 帧生成组件。"}</p></div>${sdkView(nvidia,active,false)}</div>`+
     `<div class="module-row"><div class="module-main"><h3>AMD FSR</h3><p>超分辨率与 AMD 帧生成。</p></div>${amdReady?badge("已就绪","check-circle"):act("installFsr","获取 FSR","download-simple")}</div>`;
 }
 const item=(name,note,status,action)=>`<div class="module-row"><div class="module-main"><h3>${esc(name)}</h3><p>${esc(note)}</p></div>${status.ready?badge("已就绪","check-circle"):act(action,"获取 "+name,"download-simple")}</div>`;
 return `<div class="module-row sdk-module"><div class="module-main"><h3>NVIDIA® DLSS</h3><p>超分辨率与帧生成。</p></div>${sdkView(nvidia,active,false)}</div>`+
   item("AMD FSR","可选的画面增强，兼容多种显卡。",amd,"installFsr");
}
function pauseReason(pause){
 return pause.reason==="map"?"地图兼容":"显卡兼容";
}
function pausedField(d,field,value){
 const pause=d.framePause,key=field.key;
 if(!pause||d.editOriginal)return "";
 const option=v=>field.options?.find(o=>o.value===v)?.label;
 const limit=pause.limits?.[key];
 const shown=limit?option(limit):{
   frame_generation:pause.current?"本局关闭":"启动时关闭",
   frame_generator:"未使用",fg_backend:"未使用",mfg_unlocker:"关闭",reflex:"关闭"
 }[key];
 if(!shown)return "";
 const pending=key in changes.graphics;
 const external=key==="frame_generation"&&d.externalGeneration&&d.externalMultiplier&&!disableXessOnSave();
 const original=external?"XeSS-CUDA "+d.externalMultiplier.replace("x","×"):
   option(value)?.replace("（启动参数）","")??(typeof value==="boolean"?(value?"开启":"关闭"):value);
 const saved=(pending&&!external?"待保存 ":"原设置 ")+original;
 return '<div class="field frame-override" title="'+esc(saved)+'"><span>'+esc(field.label)+
   (original===shown&&!pending?"":'<small class="impact">'+esc(saved)+'</small>')+'</span><span class="frame-value" data-field="'+esc(key)+'">'+esc(shown)+'</span></div>';
}
function pauseNotice(d){
 const p=d.framePause;
 const text=(d.editOriginal?"正在编辑原设置":pauseReason(p))+(p.current?" · 本局帧生成已关闭":" · 下次启动将关闭帧生成");
 return '<div class="frame-notice"><span role="status">'+esc(text)+'</span>'+
   '<button type="button" data-edit-original class="text-button">'+(d.editOriginal?"查看生效值":"编辑原设置")+'</button>'+
   (p.reason==="map"?'<button type="button" data-map-settings class="text-button">地图兼容设置'+icon("caret-right")+'</button>':"")+'</div>';
}
const heapScope={engine:"larp",variant:"nvidia"};
function heapField(d){
 const info=d.heap;
 const value=info?.current?info.current+" MiB":info?.error?"查看原因":"读取中…";
 const hint=info?.current===info?.recommended&&info?.current?"已用推荐值":info?.recommended?"建议 "+info.recommended+" MiB":"驱动设置";
 return `<div class="field heap-field"><span>NVIDIA 着色器堆<small class="impact">${hint}</small></span>
   <button type="button" class="button" data-field="shader_heap" data-action="shaderHeap" aria-label="NVIDIA 着色器堆，${esc(value)}" aria-haspopup="dialog" ${info?"":"disabled"}>${esc(value)}${icon("caret-right")}</button></div>`;
}
function showHeapValue(d,value){
 d.heap=value;
 if(page==="graphics"&&d===data.graphics&&graphicsTab==="memory"){
   const field=main.querySelector(".heap-field");
   if(field)field.outerHTML=heapField(d);
 }
}
async function loadHeap(d){
 if(d.readingHeap)return;
 d.readingHeap=true;
 try{showHeapValue(d,await api("shaderHeap",heapScope))}
 catch(error){showHeapValue(d,{error:error.message})}
 finally{d.readingHeap=false}
}
async function heapDialog(fromCrash){
 const d=fromCrash?null:data.graphics,body=$("#modal-body");
 if(busy||(!fromCrash&&modal.open))return;
 const back=()=>{
   modal.close();
   if(fromCrash)experience.diagnose(data.home.sessions||{},data.home.runtime.session);
   else main.querySelector(".heap-field button")?.focus({preventScroll:true});
 };
 body.innerHTML='<h2>NVIDIA 着色器堆</h2><div class="heap-dialog"><p role="status">正在读取显卡设置…</p></div>';
 const pane=body.querySelector(".heap-dialog");
 if(!modal.open)modal.showModal();
 const here=()=>modal.open&&pane.isConnected;
 const cancel='<button class="button" type="button" data-heap-back>'+(fromCrash?"返回排查":"取消")+'</button>';
 function failed(message){
   if(!here())return;
   pane.innerHTML='<p class="help" role="alert">'+esc(message)+'</p><div class="row-actions">'+cancel+'<button type="button" class="primary" data-heap-reload>重新读取</button></div>';
   pane.querySelector("[data-heap-back]").onclick=back;
   pane.querySelector("[data-heap-reload]").onclick=read;
   pane.querySelector("[data-heap-back]").focus();
 }
 async function read(){
   pane.innerHTML='<p class="help" role="status">正在读取显卡设置…</p>';
   let info;
   try{info=await api("shaderHeap",heapScope)}
   catch(error){if(d)showHeapValue(d,{error:error.message});failed(error.message);return}
   if(d)showHeapValue(d,info);
   if(!here())return;
   const {current,recommended}=info;
   const sizes=[1024,2048];
   const selected=sizes.includes(current)?current:recommended;
   pane.innerHTML=`<p class="help">当前为 <strong>${current} MiB</strong>。${current<1024?"适当调高可减少部分游戏闪退。":current===recommended?"已使用这张显卡的推荐值。":"可以按需调整。"}</p>
     <div class="heap-options" role="radiogroup" aria-label="着色器堆容量">${sizes.map(size=>
       `<label><input type="radio" name="shader-heap" value="${size}" ${size===selected?"checked":""}><span>${size} MiB</span>${size===recommended?"<small>推荐</small>":""}</label>`).join("")}</div>
     <p class="help" role="status">仅调整 LARP 和游戏的驱动配置。<br>确认 Windows 授权后，下次启动游戏生效。</p>
     <div class="row-actions">${cancel}<button type="button" class="primary" data-heap-apply>应用设置</button></div>`;
   const apply=pane.querySelector("[data-heap-apply]"),undo=pane.querySelector("[data-heap-back]");
   const choice=()=>Number(pane.querySelector("input:checked").value);
   const changed=()=>{apply.disabled=choice()===current};
   pane.querySelector(".heap-options").onchange=changed;changed();
   undo.onclick=back;
   pane.querySelector("input:checked").focus();
   apply.onclick=async()=>{
     if(busy||apply.disabled||!here())return;
     const size=choice();
     busy=true;markLoading(true);main.inert=true;
     const pending=e=>e.preventDefault();
     modal.addEventListener("cancel",pending);
     for(const control of pane.querySelectorAll("button,input"))control.disabled=true;
     pane.querySelector('[role=status]').textContent="请在 Windows 中确认授权，随后 Club 会核对设置。";
     try{
       const saved=await api("setShaderHeap",{...heapScope,size,previous:current});
       if(saved.current!==size)throw new Error("未能确认更改，请重新读取。");
       if(d)showHeapValue(d,saved);
       modal.close();
       notify("着色器堆已设为 "+size+" MiB，下次启动游戏生效");
     }catch(error){
       if(d)void loadHeap(d);
       failed(error.message);
     }finally{
       modal.removeEventListener("cancel",pending);
       main.inert=false;busy=false;markLoading(false);
       if(!modal.open)main.querySelector(".heap-field button")?.focus({preventScroll:true});
     }
   };
 }
 await read();
}
function graphicsView(d,partial=false){
 const engine=d.engine||"larp", fields=d.fields||[], effective={...d.values,...changes.graphics};
 const measurement='<div id="frameMeasurement" aria-live="polite">'+measurementView(d)+'</div>';
 if(!fields.length){setBody(title("画质与性能")+panel(kernelName(engine),`<p class="help">${esc(d.message||"该内核在游戏内管理画质。")}</p>`+measurement));return}
 const groups=graphicsGroups.filter(([id])=>fields.some(f=>graphicsGroup(f)===id)).map(([id,name])=>[id,name]);
 const common=["resolution","console","frame_generator","frame_generation","frame_rate",effective.upscaler==="off"?"upscaler":"upscaler_mode","display_mode","card_budget_mb"];
 if(fields.some(f=>common.includes(f.key)))groups.unshift(["common","常用"]);
 const components=d.externalGraphicsComponents??(engine==="larp"&&d.variant!=="amd");
 if(components)groups.push(["components","图形组件"]);
 if(!groups.some(([id])=>id===graphicsTab))graphicsTab=groups[0][0];
 const selected=presetId||(!Object.keys(changes.graphics).length&&d.preference);
 const presets=(d.presetsAvailable??engine==="larp")?
   '<div class="picture-presets" role="group" aria-label="画质预设"><span>画质预设</span>'+Object.entries(engine==="larp"?{...planNames,vram8:"8 GB 显存优化",...(d.variant==="nvidia"?{gpuSafe:"显卡兼容"}:{})}:planNames).map(([id,label])=>
     `<button type="button" class="preset-button ${id===selected?"selected":""}" data-action="previewPreset" data-scheme="${id}" aria-pressed="${id===selected}">${label}</button>`).join("")+'</div>':"";
 const caption={resolution:"输出分辨率",frame_rate:"帧率上限",display_mode:"窗口模式",frame_generator:"帧生成方式",frame_generation:"帧生成倍率",reflex:"NVIDIA® Reflex"};
 const order=graphicsTab==="common"?common:graphicsGroups.find(([id])=>id===graphicsTab)?.[2]||[];
 const rank=f=>{const index=order.indexOf(f.key);return index===-1?order.length:index};
 const sections=[...new Set(fields.filter(f=>f.experimental).map(f=>f.group))];
 if(!sections.includes(experimentalGroup))experimentalGroup=sections[0]||"";
 const advanced=graphicsTab==="advanced";
 const visible=fields.filter(f=>graphicsTab==="common"?common.includes(f.key):
   graphicsGroup(f)===graphicsTab&&(!advanced||f.group===experimentalGroup)).sort((a,b)=>rank(a)-rank(b));
 const subnav=advanced?'<div class="picture-experiments"><select aria-label="实验选项分类" id="experimentGroup">'+
   sections.map(g=>'<option '+(g===experimentalGroup?'selected':'')+'>'+esc(g)+'</option>').join("")+
   '</select><span>内核尚未验证效果，默认跟随游戏。</span><button class="text-button" type="button" data-reset-experiment>重置本组</button></div>':"";
 const modes=d.frameGenerationModes?.[effective.frame_generator]||(effective.frame_generator==="fsr"?["off","2x"]:null);
 const heap=graphicsTab==="memory"&&engine==="larp"&&d.variant==="nvidia"&&d.native14;
 const form=graphicsTab==="components"?graphicsAddons(d.graphicsSdk||{},d.fsrSdk||{},d):
   subnav+'<div class="form-grid">'+visible.map(f=>{
     const field={...f,label:caption[f.key]||f.label};
     if(d.dittoPresent===false&&["upscaler","frame_generator"].includes(f.key))
       field.options=f.options.map(o=>["dittosr","ditto"].includes(o.value)?{...o,disabled:true}:o);
     if(f.key==="frame_generation"&&modes)field.options=f.options.map(o=>({...o,disabled:!modes.includes(o.value)}));
     if(f.key==="upscaler_mode"&&d.engine==="vodka"&&effective.console==="series-s")
       field.options=f.options.map(o=>({...o,disabled:o.value==="native"}));
     if(["upscaler_sharpening","upscaler_sharpener","texture_sharpness"].includes(f.key)&&["off","dittosr"].includes(effective.upscaler))return "";
     if(f.key==="upscaler_sharpener"&&d.engine==="vodka"){
       if(effective.upscaler_sharpening==="off")return "";
       if(effective.upscaler!=="dlss")field.options=f.options.filter(o=>o.value!=="cas");
     }
     if(f.key==="ray_reconstruction"&&effective.upscaler!=="dlss")return "";
     if(d.native14&&["scaling_mode","taa"].includes(f.key)&&effective.upscaler!=="off")return "";
     if(f.key==="upscaler_mode"&&effective.upscaler==="off")return "";
     return pausedField(d,field,effective[f.key])||fieldHtml(field,effective[f.key],"graphics");
   }).join("")+(heap?heapField(d):"")+'</div>';
 const engineLabel=kernelName(engine)+(d.variant==="amd"?" · AMD":"");
 const share=players.btn("review","分析上一局")+'<button class="button" data-studio="import">导入配置</button><button class="button" data-studio="export">导出配置</button>';
 if(partial&&ClubSurface.syncFields(main.querySelector(".picture-panel .form-grid"),form)){
   for(const button of main.querySelectorAll(".preset-button")){
     const on=button.dataset.scheme===selected;
     button.classList.toggle("selected",on);button.setAttribute("aria-pressed",on);
   }
   pictureNotice();syncSaveButton();return;
 }
 setBody(title("画质与性能",editStatus+share+navButton("tune","智能调校","magic-wand")+act("saveGraphics","保存","check","primary"),
   `<span class="settings-engine">${icon("cpu")}${esc(engineLabel)}</span>`)+
   '<div id="graphics-memory" aria-label="显存参考"></div>'+
   (presets?'<div class="picture-strip">'+presets+'</div>':"")+
   workspaceTabs("画质分类",groups,graphicsTab,"data-graphics-tab")+
   `<section class="glass panel picture-panel" data-graphics-view="${graphicsTab}">${form}<div id="graphicsNotice"></div>${["common","frames"].includes(graphicsTab)?measurement:""}</section>`);
 main.querySelector(".page").onclick=e=>{
   const tab=e.target.closest("[data-graphics-tab]");
   if(tab)switchTab(tab,()=>{d.editOriginal=false;graphicsTab=tab.dataset.graphicsTab;graphicsView(d)},"[data-graphics-view]");
   if(e.target.closest("[data-map-settings]"))main.querySelector('[data-graphics-tab="game"]')?.click();
   if(e.target.closest("[data-edit-original]")){
     d.editOriginal=!d.editOriginal;
     graphicsView(d,true);
     main.querySelector("[data-edit-original]")?.focus({preventScroll:true});
   }
   if(e.target.closest("[data-reset-experiment]")){
     for(const f of visible){
       if(d.values[f.key]===f.default)delete changes.graphics[f.key];
       else changes.graphics[f.key]=f.default;
     }
     presetId="";
     graphicsView(d);
   }
 };
 if(advanced)$("#experimentGroup").onchange=e=>{experimentalGroup=e.target.value;graphicsView(d)};
 if(heap)void loadHeap(d);
 pictureNotice();syncSaveButton();
}
function measurementView(d){
 if(d.measurementError)return '<p class="help">暂时无法读取实测记录。</p>';
 if(d.measurement===undefined)return '<p class="help">正在读取最近游玩的帧率…</p>';
 return window.ClubPerformance.recent(d.measurement,kernelName(d.engine));
}
async function loadMeasurement(d){
 void api("graphicsAdapter").then(card=>{
   d.card=card;if(page==="graphics"&&data.graphics===d)ClubSurface.memory(d,changes.graphics);
 }).catch(()=>{});
 try{d.measurement=await api("latestPerformance",{engine:d.engine})}
 catch{d.measurementError=true}
 const target=$("#frameMeasurement");
 if(page==="graphics"&&data.graphics===d){
   if(target)target.innerHTML=measurementView(d);
   ClubSurface.memory(d,changes.graphics);
   if(graphicsTab==="memory")pictureNotice();
 }
}
async function saveMapMode(field,value){
 const d=data.graphics, previous=d.values.map_compat;
 if(value===previous)return;
 if(busy){field.value=previous;field.dispatchEvent(new Event("change"));return}
 busy=true;main.inert=true;markLoading(true);
 try{
   const saved=await api("saveGraphics",{engine:d.engine,variant:d.variant,changes:{map_compat:value}});
   if(saved.values?.map_compat!==value)throw new Error("地图兼容未保存，请重新选择。");
   d.values.map_compat=value;
   delete changes.graphics.map_compat;
   if(data.home?.graphics?.values&&data.home.runtime?.engine===d.engine&&data.home.runtime?.variant===d.variant)
     data.home.graphics.values.map_compat=value;
   d.framePause=saved.framePause;
   d.frameStatusUnknown=saved.frameStatusUnknown;
   d.editOriginal=false;
   notify(d.frameStatusUnknown?"偏好已保存 · 暂未读到启动状态":d.framePause?.current?"已保存 · 本局帧生成仍关闭":d.framePause?.reason==="map"?"已保存 · 下次启动将暂停帧生成":value==="off"?"已关闭地图兼容":"地图兼容已设为"+(value==="on"?"开启":"自动"));
 }catch(err){
   field.value=previous;field.dispatchEvent(new Event("change"));
   notify(err.message,true);
 }finally{
   busy=false;main.inert=false;markLoading(false);
   if(page==="graphics"&&data.graphics===d){pictureNotice();syncSaveButton()}
 }
}
function pictureNotice(){
 const note=$("#graphicsNotice"), d=data.graphics;
 if(!note||!d)return;
 const values={...d.values,...changes.graphics};
 const pause=d.framePause;
 if(d.frameStatusUnknown&&["common","frames","game"].includes(graphicsTab)){
   note.innerHTML='<p class="help picture-hint">暂时无法确认启动状态，当前显示保存的设置。</p>';
   return;
 }
 if(pause&&(["common","frames"].includes(graphicsTab)||graphicsTab==="memory"&&pause.limits?.texture_detail)){
   note.innerHTML=pauseNotice(d);
   return;
 }
 if(d.native14){
   const hint={
     display:values.upscaler==="dittosr"?"DittoSR 需另装，锐化由它自己的配置控制。":"原生渲染比例和 TAA 在关闭超分辨率时生效。",
     frames:values.frame_generator==="ditto"?"DittoSR 需另装并开启 frame_gen，仅支持 2×。":values.antilag2==="on"&&values.frame_generation!=="off"?"内核开启帧生成后，会自动停用 Anti-Lag 2。":["120","240"].includes(values.frame_rate)?"高帧率使用启动参数，游戏内无法改上限。遇到卡死建议先改为 60 FPS。":"垂直同步间隔仅在内核没有帧率上限时生效。",
     memory:values.vram_reserve?"显存预留只对不足 10 GB 的独立显卡生效，重启游戏后应用。若其他程序变卡，请关闭。":"native_16bit" in values?"切换 16 位着色器会重新编译。启动异常时请关闭。管线常驻建议至少 64 GB 内存。":values.keep_graphics_pipelines==="on"?"管线常驻占用系统内存。内核作者建议至少 64 GB 内存并预留充足可用空间。":"编译线程越多，处理器负载越高。管线常驻建议在 64 GB 以上系统内存时使用。",
     overlay:"按 F9 切换性能面板。位置、配色和大小也可在游戏内按 F10 调整。",
     visuals:"视角调整仅适配游戏 1.0.2.1。纸白和峰值亮度需要先在「显示」中打开 HDR。"
   }[graphicsTab];
   note.innerHTML=hint?'<p class="help picture-hint">'+esc(hint)+'</p>':"";
   if(d.dittoPresent===false&&["display","frames","common"].includes(graphicsTab)&&
      (values.upscaler==="dittosr"||values.frame_generator==="ditto")){
     note.innerHTML='<p class="help picture-hint">未找到内核 bin/dittosr 目录中的 DittoSR 组件。请先安装组件或改选其他方式。</p>';
     return;
   }
 }
 if(graphicsTab==="game"&&"tv_compat" in values){
   const enabled=values.tv_compat===true||values.tv_compat==="on";
   if("map_compat" in values){
     const map=pause?.current&&pause.reason==="map"?"本局已关闭帧生成。更改将在下次启动生效。":
       values.map_compat==="on"||pause?.reason==="map"?"下次启动会暂停帧生成，减轻纹理负担。":values.map_compat==="off"?"地图兼容已关闭。":"开地图灰屏或闪退时可选「开启」，选择后自动保存。";
     note.innerHTML='<p class="help picture-hint">'+map+(enabled?"电视兼容会播放游戏视频。":"电视画面发绿时可开启电视兼容。")+'</p>';
     return;
   }
   note.innerHTML='<p class="help">'+(enabled?"兼容模式会播放游戏视频，可能增加显存占用。保存后重启游戏生效。":"电视画面发绿时可开启兼容模式，可能增加显存占用。")+'</p>';
   return;
 }
 if(graphicsTab==="memory"){
   const m=d.measurement?.metrics;
   if(m?.budgetMiB>0){
     const gb=n=>(n/1024).toFixed(1)+" GB";
     const high=m.usedMiB>=m.budgetMiB*.95;
     note.innerHTML=(d.native14?note.innerHTML:"")+'<div class="picture-notice"><span>近期显存占用 '+gb(m.usedMiB)+' / 系统预算 '+gb(m.budgetMiB)+'</span>'+
       (high?navButton("tune","查看调校建议","magic-wand","text-button"):"")+'</div>';
   }
   return;
 }
 if(d.variant==="amd"||d.externalGraphicsComponents===false||!["common","frames","display"].includes(graphicsTab))return;
 if(pause){
   note.innerHTML='<p class="help picture-hint">'+pauseReason(pause)+(pause.current?"已生效，本局帧生成已关闭。":"将在下次启动时关闭帧生成。")+'</p>';
   return;
 }
 const v=values,fg=v.frame_generation!=="off",local=d.runtimeGraphics||{};
 const autoMissing=d.engine==="larp"&&fg&&!v.upscaler&&!d.fsrSdk?.upscalerReady&&!local.fsrAvailable;
 const nvidiaRequest=(autoMissing||v.upscaler==="dlss"||v.frame_generator==="dlss"&&fg);
 const needsNvidia=nvidiaRequest&&!d.graphicsSdk?.ready;
 const needsAmd=v.upscaler==="fsr"&&!(local.fsrAvailable||d.fsrSdk?.upscalerReady)||
   fg&&["fsr","fsr4"].includes(v.frame_generator)&&!(local.fsrFrameGenerationAvailable||d.fsrSdk?.frameGenerationReady);
 const needsStreamline=(d.engine==="vodka"||v.fg_backend==="streamline")&&fg&&["dlss",""].includes(v.frame_generator)&&!d.graphicsSdk?.streamlineReady;
 const names=[needsStreamline?"Streamline":needsNvidia?"DLSS":"",needsAmd?"FSR":""].filter(Boolean);
 if(!d.native14||names.length)note.innerHTML=names.length?`<div class="picture-notice"><span>${names.join("、")} 组件待准备</span>${needsNvidia||needsStreamline?sdkView(d.graphicsSdk||{},d,true):""}${needsAmd?act("installFsr","获取 FSR",null,"text-button"):""}${act("fallbackGraphics","改用原画",null,"text-button")}${feedbackButton("画质组件待准备",names.join("、"))}</div>`:"";
 if(disableXessOnSave()){
   note.insertAdjacentHTML("beforeend",'<div class="picture-notice"><span>保存此预设时会同时关闭 XeSS-CUDA 帧生成。</span></div>');
 }else if(d.externalGeneration&&(!fg||d.externalMultiplier&&v.frame_generation!==d.externalMultiplier)){
   const rate=d.externalMultiplier?" "+d.externalMultiplier.replace("x","×"):"";
   note.insertAdjacentHTML("beforeend",'<div class="picture-notice"><span>帧生成倍率由 XeSS-CUDA 控制'+esc(rate?("，扩展设置为"+rate):"")+'。</span>'+navButton("trainer","游戏扩展","puzzle-piece","text-button")+'</div>');
 }
}
let previewTimer;
function previewAction(state,context){
 if(state?.state==="preparing")return `<span role="status">${esc(state.message||"正在准备预览图…")}</span>`;
 if(state?.state==="error")return `<span role="status">预览图暂未就绪</span> ${act("retryTrainerPreviews","重试预览图",null,"text-button",context)}`;
 return "";
}
function pollTrainerPreviews(view){
 clearTimeout(previewTimer);
 const trainer=view.items?.find(item=>item.id==="ghst");
 if(!trainer?.enabled||trainer.previews?.state!=="preparing")return;
 previewTimer=setTimeout(async()=>{
   if(page!=="trainer"||data.trainer!==view)return;
   try{
     trainer.previews=await api("trainerPreviewStatus");
     const note=main.querySelector("[data-trainer-previews]");
     if(page==="trainer"&&data.trainer===view&&note)note.innerHTML=previewAction(trainer.previews,`data-engine="${esc(view.engine)}"`);
   }catch(_){return}
   pollTrainerPreviews(view);
 },1200);
}
function extensionSwitch(m, label, context, running){
 const shared=m.id==="worldsmith"&&m.canApplySharedKeys;
 const locked=running||(m.available===false&&!(m.enabled&&m.canToggle))||(!m.canToggle&&!shared);
 const state=m.enabled&&m.framePause?(m.framePause.current?"本局暂停":"启动时暂停"):
   m.id==="fishsub"?(m.enabled?"随游戏启动":"手动启动"):m.available===false&&!m.enabled?(["xess-cuda","dlss5"].includes(m.id)?"当前不可用":"待适配"):(m.enabled?"已开启":"已关闭");
 return '<label class="mod-switch"><span role="status">'+state+'</span><input type="checkbox" role="switch" class="toggle" data-mod="'+esc(m.id)+'" '+context+
   ' aria-label="'+esc(label)+'"'+(m.enabled?' checked':'')+(locked?' disabled':'')+(shared?' data-key-plan="true"':'')+'></label>';
}
function installExtensionButton(m,context,running){
 const disabled=running;
 const retry=extensionJobs.get(rowJobKey(data.trainer.engine,m.id))?.state==="error";
 const label=retry?"重试":m.needsSubtitles?"补齐字幕":m.hasUpdate?"更新":"下载";
 return act("prepareExtension",label,"download-simple","button",context+' data-id="'+esc(m.id)+'"'+(disabled?' disabled':''));
}
const extensionTitles={"netease-radio":"网易云电台 · 车载歌单",fishsub:"FishSub · 电台与警情字幕",
 ghst:"GHST · 游戏内修改菜单",worldsmith:"Worldsmith · 换装与载具管理",
 "mandy-love":"Mandy Love · 露西亚 → 曼迪",florinida:"Florinida FR · 巡警执勤",
 "leonida-patrol":"Leonida Patrol · 莱奥尼达巡警","fishnet-tights":"VISE · 丝袜与紧身裤",minigun:"Minigun · 加特林（测试）",
 vicetrack:"ViceTrack · 成就记录","button-icons":"游戏内键鼠图标",
 menyoo:"Menyoo · 游戏内修改菜单","xess-cuda":"XeSS-CUDA · 多帧生成",
 "dlss5-swapper":"DLSS5 Swapper 简体中文版","leonida-undead":"Leonida Undead · 丧尸生存",vicenet:"ViceNet · AI 路人"};
const extensionJobs=new Map();
let activeExtensionDownload=null,refreshExtensionRow=null,syncExtensionView=null;
const rowJobKey=(engine,id)=>engine+"/"+id;
function downloadControls(m,controls,engine){
 const job=extensionJobs.get(rowJobKey(engine,m.id));
 if(!job)return controls;
 if(job.state==="error")return controls+feedbackButton("扩展下载失败",job.message,m.id);
 const label=job.paused?"已暂停":{waiting:"准备下载",downloading:"正在下载",verifying:"正在校验",applying:"正在安装",done:"正在读取开关"}[job.state]||"准备中";
 const bytes=job.state==="downloading"&&job.size?Math.min(100,Math.floor(100*(job.received||0)/job.size))+"%":"";
 const stage=job.paused?label:bytes|| (job.state==="done"?"已完成":label);
 return '<div class="extension-progress" tabindex="-1"><span role="status">'+esc(stage)+'</span><small>'+esc(bytes?size(job.received||0)+" / "+size(job.size):"")+'</small><progress aria-label="'+esc(label)+'" '+
    (bytes?'max="'+Number(job.size)+'" value="'+Number(job.received||0)+'"':'')+'></progress></div>';
}
async function downloadExtension(el){
 const {id,engine}=el.dataset,key=rowJobKey(engine,id);
 if(activeExtensionDownload){notify("另一个扩展正在准备，完成后即可继续。");return}
 activeExtensionDownload=key;
 const item=[...(data.trainer.items||[])].find(m=>m?.id===id);
 const update=item?.hasUpdate;
 const visual=item?.pinnedDownload||["menyoo","dlss5","dlss5-swapper","netease-radio","fishsub"].includes(id);
 const show=job=>{extensionJobs.set(key,job);ClubSurface.transfer("extension",job.state==="error"?null:job);if(page==="trainer"&&data.trainer.engine===engine)refreshExtensionRow?.(id)};
 let pollTimer;
 try{
   show({state:"waiting"});
   const offer=visual?{name:item.name,candidate:{size:item.downloadBytes,version:update?item.latest:item.version}}:await api("componentOffer",{id});
   if(!offer.ready||update){
     const c=offer.candidate;
     if(!c)throw Error(offer.downloadIssue||"暂时无法下载，请稍后重试。");
     const tip=id==="dlss5-swapper"?"解压后约 523 MiB。可在这里打开中文管理工具。":
       id==="fishsub"?(item.needsSubtitles?"会补齐原目录中缺少的字幕，请先退出 FishSub。":"包含电台、歌词、路人和警情字幕，安装时请预留 11 GB。"):
       ["vicenet","vicenet-next"].includes(id)?"支持本地模型。选用在线服务时，对话和游戏情境会发给服务商，可能收费。":
       id==="netease-radio"?"开启后点「扫码登录」。上车后关闭游戏原电台。":"下载后可在这里开启。";
     if(!await confirmBox((update?"更新":"下载")+offer.name+"？",(c.version?c.version+" · ":"")+size(c.size)+"。"+tip+(offer.fallback?" 此版本采用作者提供的界面语言。":""),id==="fishsub"&&!item.needsSubtitles?"选择目录":update?"更新":"下载","取消"))return;
     if(visual){
       let stopped=false;
       const poll=async()=>{try{
         const job=await api("componentProgress");
         if(!stopped&&job.id===id&&["waiting","downloading","verifying","applying"].includes(job.state))show(job);
       }catch(_){}finally{if(!stopped)pollTimer=setTimeout(poll,420)}};
       const task=api(update&&id==="menyoo"?"updateMenyoo":update&&item.storyPack?"installMod":"prepareVisualExtension",{id,engine,keepFolder:!!item.needsSubtitles});
       pollTimer=setTimeout(poll,100);
       try{if(!await task)return}finally{stopped=true;clearTimeout(pollTimer)}
     }else{
       const result=await api("componentAction",{id,action:"install",token:c.token,allowOfficial:!!offer.fallback});
       let job=result.job||{};
       const attempt=job.attempt;
       while(job.id===id&&job.attempt===attempt&&job.state!=="done"){
         if(job.state==="error"||job.state==="needsEngine")throw Error(job.message||"组件尚未就绪，请到组件更新查看。");
         show(job);await new Promise(done=>setTimeout(done,350));
         job=await api("componentProgress");
       }
       if((job.id!==id||job.attempt!==attempt)&&!(await api("componentOffer",{id})).ready)throw Error("组件任务已变化，请重试。");
     }
   }
   show({state:"done"});
   if(!visual)void api("componentStatus").catch(()=>{});
   const view=await api("mods");
   extensionJobs.delete(key);
   if(page==="trainer"&&data.trainer.engine===engine&&view.engine===engine){
     data.trainer=view;
     syncExtensionView(view,id);
     main.querySelector('[data-extension="'+CSS.escape(id)+'"]')?.classList.add("just-imported");
   }
   notify(id==="fishsub"?"四套中文字幕已就绪，可开启随游戏启动。":offer.name+" 已就绪");
 }catch(e){show({state:"error",message:e.message});notify(e.message,true)}
 finally{
   clearTimeout(pollTimer);activeExtensionDownload=null;ClubSurface.transfer("extension",null);
   if(extensionJobs.get(key)?.state!=="error"){extensionJobs.delete(key);if(page==="trainer"&&data.trainer.engine===engine)refreshExtensionRow?.(id)}
 }
}
const modTypes={
 "emote-wheel":["game","magic-wand"],"web-shooters":["game","lightning"],"web-powers":["game","sparkle"],
 "real-garages":["game","gauge"],"homestead":["game","key"],"rent-mod":["game","chart-line"],
 "leonida-registry":["game","compass"],"that-rv-life":["game","path"],
 "fight-club":["game","lightning"],"vice-wars":["game","map-pin"],"companion-pets":["game","user-circle"],"sorry-officer":["game","shield-check"],
 "netease-radio":["utility","broadcast"],fishsub:["utility","translate"],
 ghst:["game","game-controller"],menyoo:["game","command"],worldsmith:["game","cube"],
 florinida:["game","broadcast"],
 "street-scene":["game","gauge"],"taxi-leonida":["game","path"],"help-me":["game","broadcast"],"vice-jobs":["game","game-controller"],
 "club-gps":["game","map-pin"],"pool-plus":["game","game-controller"],"garage-lens":["game","eye"],"patrol-next":["game","broadcast"],"vicenet-next":["game","broadcast"],
 "leonida-patrol":["game","broadcast"],"fishnet-tights":["game","swatches"],minigun:["game","game-controller"],"mandy-love":["game","swatches"],
 "xess-cuda":["visual","lightning"],"dlss5-swapper":["visual","sparkle"],"leonida-undead":["game","crosshair"],vicenet:["game","broadcast"],
 vicetrack:["utility","certificate"],"button-icons":["utility","keyboard"]
};
const modFavorites=new Set();
try{
 const saved=JSON.parse(localStorage.getItem("favorite-mods")||"[]");
 if(Array.isArray(saved))saved.forEach(id=>modFavorites.add(id));
}catch(e){console.warn(e.message)}
function modConflicts(mod,d){
 if((d.engine==="vodka"||d.engine==="larp"&&d.variant==="nvidia")&&["menyoo","leonida-undead","worldsmith","vicenet"].includes(mod.id))return [];
 const occupied=new Map();
 const add=(key,name)=>occupied.set(key.toLowerCase(),name);
 const core=d.engine==="vodka"?["F5","F6","F7","F8","F9","F10","Insert"]:["F9","F10"];
 core.forEach(k=>add(k,kernelName(d.engine)));
 if(mod.sharedF5)add("F5","LARP 的步行模式切换");
 for(const other of [...d.items].filter(m=>m?.enabled&&m.id!==mod.id&&!((d.engine==="vodka"||d.engine==="larp"&&d.variant==="nvidia")&&["menyoo","leonida-undead","worldsmith"].includes(m.id))))
   for(const key of other.shortcuts||[]){
     if(key==="Home"&&mod.sharedMenu&&mod.sharedMenu===other.sharedMenu)continue;
     add(key,other.name);
   }
 return (mod.shortcuts||[]).filter(k=>occupied.has(k.toLowerCase())).map(k=>k+" 与 "+occupied.get(k.toLowerCase())+" 共用");
}
// Keep the two web add-ons together and retain catalog order for unranked items.
const extensionPriority=new Map([
 "ghst","real-garages","homestead","rent-mod","leonida-registry","that-rv-life",
 "companion-pets","web-shooters","web-powers","leonida-undead","vice-wars","emote-wheel",
 "menyoo","patrol-next","fight-club","street-scene","sorry-officer","vice-jobs","pool-plus","taxi-leonida","help-me"
].map((id,index)=>[id,index]));
function orderedExtensions(view){
 const rank=m=>extensionPriority.get(m.id)??extensionPriority.size;
 return [...(view.items||[]),...(view.unavailableItems||[])].sort((a,b)=>
   Number(a.available===false)-Number(b.available===false)||rank(a)-rank(b));
}
function extensionsView(d){
 let list=orderedExtensions(d);
 const context='data-engine="'+esc(d.engine||"larp")+'"';
 const target=data.repairMod||data.importedMod;
 if(target)data.modQuery="";
 function row(m){
   const label=extensionTitles[m.id]||[m.name,m.kind].filter(Boolean).join(" · ");
   const favorite=modFavorites.has(m.id);
   const shortcuts=m.enabled?(m.shortcuts||[]).join(" / "):"";
   const conflicts=modConflicts(m,d);
   const target=["menyoo","xess-cuda","dlss5-swapper","leonida-undead","mandy-love","florinida","button-icons","netease-radio"].includes(m.id)?"larp":"";
   const switchable=target&&target!==d.engine&&!(target==="larp"&&d.larpVariant==="amd"&&m.id!=="button-icons");
   const meta=[m.available===false?switchable?kernelName(target)+" 限定":"暂不可用":m.id==="fishsub"?"独立工具":kernelName(d.engine),
     m.enabled&&m.framePause?"":m.live||m.residue||"",m.hasUpdate?"可更新":"",shortcuts,!m.enabled&&!m.installed&&!m.bundled&&m.downloadBytes?size(m.downloadBytes):""].filter(Boolean);
   const attrs=context+' data-id="'+esc(m.id)+'"'+(d.running?' disabled':'');
   let detail=m.message||m.description||"", controls="";
   if(m.id==="ghst"){
     detail=(d.capabilities?.ghstExperimental?"实验性支持 · ":"")+"F4 打开菜单，开启后自动准备载具与武器预览图。";
   }else if(m.id==="worldsmith"){
     if(m.keyConflict)detail=m.canApplySharedKeys?"当前热键有冲突，开启时可选择共用键位。":m.keyConflict;
     else if(m.hotkey)detail="菜单 "+m.hotkey+" · 快捷操作 "+m.actionHotkey+" · 第一人称 "+m.firstPersonHotkey;
     if(m.author)detail+=" · "+m.author;
   }
   const installed=m.installed||m.bundled||m.enabled;
   if(m.available===false){
     controls=extensionSwitch(m,label,context,d.running);
   }else if(!installed){
     controls=installExtensionButton(m,context,d.running);
     if(m.downloadIssue)detail=m.downloadIssue;
   }else{
     if(m.hasUpdate||m.needsSubtitles)controls+=installExtensionButton(m,context,d.running);
     if(m.id==="dlss5-swapper"&&m.installed){
       controls+=act("openSwapper",m.legacyActive?"切换并打开":"打开中文版","arrow-up-right","button",attrs);
       if(m.legacyActive)detail="切换时会停用旧版并保留配置。";
     }else{
       if(m.id==="vicenet"&&m.enabled)controls+=act("openViceNet","对话设置",null,"text-button",context);
       if(m.id==="fishsub"||m.id==="netease-radio"&&m.enabled){
         const subtitles=m.id==="fishsub";
         controls+=act("openRadioTool",subtitles?"字幕设置":"扫码登录",null,"text-button",
           context+' data-id="'+m.id+'"'+(!subtitles&&d.running?" disabled":""));
         if(m.enabled)detail=subtitles?"Ctrl+F1 调布局，Ctrl+F2 管理。可从托盘退出。":"上车后关闭原电台，按 "+(m.shortcuts?.[0]||"PageUp")+" 选歌单，Alt+P 暂停。";
       }
       if(m.id==="xess-cuda"&&m.enabled&&m.installed){
         const choices=["2x","3x","4x"].map(v=>'<option value="'+v+'"'+(v===m.multiplier?' selected':'')+'>'+v.replace("x","×")+'</option>').join("");
         const profile=m.profile==="stable"?"低负载":m.profile==="quality"?"画质优先":m.reduced?"自动 · 低负载":"自动";
         detail=m.reason?m.reason+"，已启用低负载。":m.reduced?"降低光流开销，快速移动时可能有重影。":"卡顿后失效？点「"+profile+"」调整负载。";
         controls+=act("xessOptions",profile,"sliders","text-button",context)+'<select data-xess-multiplier '+context+' aria-label="XeSS-CUDA 帧生成倍率"'+(d.running?' disabled':'')+'>'+choices+'</select>';
       }
       if(m.storyPack&&m.canRevert)controls+=act("storyRollback","回退","arrow-clockwise","text-button",attrs);
       if(m.canRestoreSharedKeys)controls+=act("restoreWorldsmithKeys","还原键位",null,"text-button",attrs);
       if(m.enabled&&!m.installed&&!m.bundled&&!m.hasUpdate)controls+=installExtensionButton(m,context,d.running);
       controls+=extensionSwitch(m,label,context,d.running);
       if(m.id==="xess-cuda"&&!m.bundled&&m.installed&&!m.enabled)controls+=act("removeVisualMod","卸载",null,"text-button",attrs);
     }
   }
   if(installed&&m.id==="mandy-love"&&m.canRestore)
     controls=act("restoreLucia",m.restoring?"修复步骤":"修复透明",null,"text-button",attrs)+controls;
   if(m.available===false&&switchable)controls=act("selectKernel","切换至 "+kernelName(target),"cpu","button",'data-engine="'+target+'"'+(d.running?" disabled":""));
   if(m.id==="xess-cuda"&&m.enabled&&m.framePause&&!m.downloadIssue)
     detail=pauseReason(m.framePause)+(m.framePause.current?" · 本局暂停帧生成":" · 下次启动暂停帧生成")+"，保留 "+m.multiplier.replace("x","×")+"。";
   if(conflicts.length)detail=conflicts.join("、")+"。"+detail;
   const job=extensionJobs.get(rowJobKey(d.engine,m.id));
   if(job?.state==="error")detail=job.message;
   const issue=job?.state==="error"?job.message:null;
   const infoVersion=m.displayVersion||m.version||"";
   const stateText=m.bundled?"内置":m.installed?"已安装":"";
   const info=[infoVersion,stateText,...meta].filter(Boolean).join("  ·  ");
   if((m.available===false||installed&&(m.downloadIssue||m.keyConflict))&&!job)controls+=feedbackButton("扩展兼容性",detail,m.id);
   const preview=m.id==="ghst"&&m.enabled?'<div class="mod-preview-state" data-trainer-previews>'+previewAction(m.previews,context)+'</div>':"";
   return '<div role="listitem" class="module-row'+(issue?" mod-error":"")+'" data-extension="'+esc(m.id)+'">'+
     '<button type="button" class="mod-favorite" data-favorite="'+esc(m.id)+'" aria-label="'+(favorite?"取消收藏":"收藏")+esc(m.name)+'" aria-pressed="'+favorite+'" title="'+(favorite?"取消收藏":"收藏")+'">'+
       tile(modTypes[m.id]?.[1]||"puzzle-piece",modTypes[m.id]?.[0]==="game"?"peach":"aqua")+'<span>'+(favorite?"★":"☆")+'</span></button>'+
     '<div class="module-main"><h3><button class="mod-heading" data-studio="mod-details" title="'+esc(label+" · 查看用途和兼容信息")+'">'+esc(label)+'</button></h3><p title="'+esc([m.changeNote,...(m.issues||[]),detail].filter(Boolean).join(' · '))+'">'+esc(issue||m.issues?.[0]||detail||m.changeNote)+'</p><small class="mod-meta" title="'+esc(info)+'">'+esc(info)+'</small>'+preview+
     '</div><div class="row-actions" data-acquire>'+downloadControls(m,controls,d.engine)+'</div></div>';
 }
 refreshExtensionRow=(id,force=false)=>{
   const item=list.find(m=>m.id===id);if(!item)return;
   const current=main.querySelector('[data-extension="'+CSS.escape(id)+'"]');if(!current)return;
   const focused=current.contains(document.activeElement),progress=current.querySelector(".extension-progress");
   const temp=document.createElement("template");
   temp.innerHTML=row(item);
   const next=temp.content.querySelector("[data-extension]");
   const nextProgress=next.querySelector(".extension-progress");
   if(nextProgress&&progress){
     for(const name of ["span","small"]){const before=progress.querySelector(name),after=nextProgress.querySelector(name);if(before.textContent!==after.textContent)before.textContent=after.textContent}
     const before=progress.querySelector("progress"),after=nextProgress.querySelector("progress");
     before.max=after.max;if(after.hasAttribute("value"))before.value=after.value;else before.removeAttribute("value");
     before.setAttribute("aria-label",after.getAttribute("aria-label"));return;
   }
   if(!force&&!progress&&!nextProgress&&!extensionJobs.has(rowJobKey(d.engine,id)))return;
   next.hidden=current.hidden;
   current.replaceWith(next);
   if(focused)(next.querySelector(".extension-progress")||next.querySelector("[data-mod]:not(:disabled)")||next.querySelector("[data-action=prepareExtension]:not(:disabled)")||next.querySelector("button:not(:disabled)"))?.focus({preventScroll:true});
 };
 const restore=window.ClubTools.keepFocus(main);
 const previous=main.querySelector("#modRows");
 const scrollTop=previous?.dataset.engine===d.engine?previous.scrollTop:0;
 const search='<div class="mod-filters"><label>'+icon("magnifying-glass")+
   '<input id="modSearch" type="search" aria-label="搜索扩展" aria-controls="modRows" placeholder="搜索名称、用途或快捷键" value="'+esc(data.modQuery||"")+'"></label>'+
   '<span id="modCount" role="status"></span><span id="modHint" aria-hidden="true">向下滚动查看更多'+icon("caret-down")+'</span></div>';
 const actions=players.btn("batch","批量管理")+act("showExtensionKeys","快捷键","keyboard");
 setBody('<section class="glass panel local-panel extension-options">'+title("游戏扩展",actions,search)+
   (d.running?'<p class="help">退出游戏后可以更改扩展。</p>':"")+
   '<div id="modRows" '+context+' tabindex="0" role="region" aria-label="扩展列表">'+
   '<div class="local-list" role="list">'+list.map(row).join("")+'</div>'+
   ClubSurface.empty("没有匹配的扩展。",'<button type="button" class="text-button" data-reset-filter>清空搜索</button>',"puzzle-piece")+
   '</div></section>');
 const host=$("#modRows"),rows=host.querySelector(".local-list"),input=$("#modSearch"),hint=$("#modHint");
 // Preserve progress when a wide window changes between one and two columns.
 let width=0,height=0,progress=0;
 function trackScroll(){
   if(width!==host.clientWidth||height!==host.clientHeight)return;
   const range=host.scrollHeight-height;
   progress=range>0?Math.min(1,host.scrollTop/range):0;
   hint.classList.toggle("visible",host.scrollTop<2&&range>2);
 }
 host.addEventListener("scroll",trackScroll,{passive:true});
 const resize=new ResizeObserver(()=>{
   if(!host.isConnected){resize.disconnect();return}
   if(width&&(width!==host.clientWidth||height!==host.clientHeight))
     host.scrollTop=progress*(host.scrollHeight-host.clientHeight);
   width=host.clientWidth;height=host.clientHeight;
   trackScroll();
 });
 resize.observe(host);resize.observe(rows);
 function filter(){
   const query=(data.modQuery||"").trim().toLowerCase();
   let count=0,enabled=0;
   list.forEach((m,i)=>{
     const match=query==="收藏"?modFavorites.has(m.id):query==="已开启"?m.enabled:
       !query||[m.id,extensionTitles[m.id],m.name,m.kind,m.description,...(m.shortcuts||[])].join(" ").toLowerCase().includes(query);
     rows.children[i].hidden=!match;
     if(match){count++;if(m.enabled)enabled++}
   });
   $("#modCount").textContent=(query?"找到 ":"共 ")+count+" 项 · 已开启 "+enabled;
   const empty=host.querySelector(".surface-empty");
   empty.hidden=count>0;
   if(!count){
     empty.querySelector("span").textContent=query?"没有匹配的扩展。":"暂无扩展。";
     empty.querySelector("button").hidden=!query;
   }
 }
 function searchFor(value){
   data.modQuery=value;
   filter();
   host.scrollTop=0;
 }
 input.oninput=()=>searchFor(input.value);
 syncExtensionView=(view,changed)=>{
   if(!host.isConnected||view.engine!==d.engine||view.running!==d.running)return extensionsView(view);
   const incoming=orderedExtensions(view);
   if(incoming.length!==list.length||list.some((m,i)=>m.id!==incoming[i].id))return extensionsView(view);
   const prior=list.map(row);
   d=view;
   list=incoming;
   list.forEach((m,i)=>{
     if(changed===m.id||prior[i]!==row(m))refreshExtensionRow(m.id,true);
   });
   filter();
   pollTrainerPreviews(view);
 };
 function setFavorite(id,on,allowUndo=true){
   if(on)modFavorites.add(id);else modFavorites.delete(id);
   const button=host.querySelector('[data-favorite="'+CSS.escape(id)+'"]');
   if(button){
     button.setAttribute("aria-pressed",String(on));button.title=on?"取消收藏":"收藏";
     button.setAttribute("aria-label",button.title+(list.find(m=>m.id===id)?.name||""));
     button.lastElementChild.textContent=on?"★":"☆";
   }
   if(data.modQuery)filter();
   try{localStorage.setItem("favorite-mods",JSON.stringify([...modFavorites]))}catch(e){notify("收藏仅在本次运行有效。",true);return}
   if(allowUndo)notify(on?"已收藏，搜索「收藏」可查看":"已取消收藏",false,()=>{if(host.isConnected)setFavorite(id,!on,false)});
   (button?.closest("[hidden]")?input:button)?.focus({preventScroll:true});
 }
 host.addEventListener("click",e=>{
   if(e.target.closest("[data-reset-filter]")){
     input.value="";searchFor("");input.focus();return;
   }
   const b=e.target.closest("[data-favorite]");
   if(b)setFavorite(b.dataset.favorite,!modFavorites.has(b.dataset.favorite));
 });
 filter();
 if(target){
   const item=host.querySelector('[data-extension="'+CSS.escape(target)+'"]');
   item?.classList.add("just-imported");
   item?.scrollIntoView({block:"center",behavior:"instant"});
   delete data.importedMod;delete data.repairMod;
 }else host.scrollTop=scrollTop;
 restore();
 pollTrainerPreviews(d);
}
function progressDate(value){
 const time=value&&new Date(value);
 return time&&!isNaN(time)?time.toLocaleString("zh-CN",{year:"numeric",month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}):"时间未知";
}
const backupSearch=value=>value.normalize("NFKC").toLowerCase()
 .replace(/(\d)[年.\/-]0?(?=\d)/g,"$1/").replace(/(\d)月0?(?=\d)/g,"$1/").replace(/(\d)日/g,"$1");
function backupRow(item){
 const attrs='data-id="'+esc(item.id)+'"';
 const meta=(item.imported?"导入于 ":"备份于 ")+progressDate(item.created)+" · "+size(item.bytes);
 const description=item.progressAt?"进度 "+progressDate(item.progressAt)+(item.note?" · "+item.note:""):"无法读取进度，请检查备份文件";
 const pin=item.pinned?'<small class="backup-pin">置顶</small>':"";
 const actions=item.progressAt?
   act("renameBackup","编辑",null,"text-button",attrs)+
   act("pinBackup",item.pinned?"取消置顶":"置顶",null,"text-button",'aria-pressed="'+!!item.pinned+'" '+attrs)+
   act("exportSave","导出",null,"button",attrs)+act("restore","还原",null,"button",attrs):
   folderButton("backups","备份目录")+feedbackButton("备份无法读取",item.id+".zip");
 return `<div class="list-line backup-row"><span><b title="${esc(item.name+' '+(item.note||''))}">${pin}${esc(item.name)}</b>
   <small title="${esc(meta)}">${esc(description)}</small></span><div class="row-actions">${actions}</div></div>`;
}
function savesView(s){
 data.saves=s;
 const {paged,tabs,keepFocus}=window.ClubTools;
 const backups=s.backups||[],slots=s.slots||[];
 let tab=data.saveTab||"saves";
 const auto=s.autoDamaged?act("repairAutoBackup","重新设置自动备份",null,"button"):
   '<label class="local-auto"><span>开始游戏前自动备份</span><input type="checkbox" id="autoBackup" class="toggle" '+(s.autoBackup?"checked":"")+'></label>';
 if(data.focusBackup)data.backupQuery="";
 function paint(){
   const restore=keepFocus(main);
   setBody(saveImportNotice(data.home?.legacyImport)+'<section class="glass progress-summary local-save-summary">'+tile("archive-box","peach")+'<div><h2>'+slots.length+' 个游戏存档</h2><p>'+
     esc(s.latest?"最近保存于 "+date(s.latest):"在游戏内保存后，这里会显示进度。")+'</p></div><div class="row-actions">'+(s.count?folderButton("saves","存档目录"):"")+
     (backups.length?players.btn("timeline","时间线"):"")+act("importSave","导入备份","folder-open")+act("backup","备份进度","plus","primary",s.count?"":"disabled")+'</div></section>'+
     '<section class="glass panel local-panel"><div class="local-panel-bar">'+tabs("saves",[["saves","游戏存档"],["backups","我的备份 · "+backups.length]],tab)+auto+'</div><div id="saveRows"></div></section>');
   if(tab==="saves")paged($("#saveRows"),"save-slots",slots,(x,i)=>'<div class="list-line"><span><b>'+esc(x.name)+'</b><small>'+(i===0?"最近保存":size(x.bytes))+'</small></span><span>'+esc(progressDate(x.modified))+'</span></div>',
     {rows:55,empty:"还没有存档。游戏内保存一次后，进度就会出现在这里。",emptyAction:navButton("home","前往游戏面板","arrow-right","text-button")});
   else{
     const host=$("#saveRows");
     if(s.labelsDamaged)host.insertAdjacentHTML("beforebegin",'<p class="help">备份名称文件损坏，暂时显示默认名称。下次编辑时会保留原文件。</p>');
     const index=backups.map(row=>backupSearch([row.name,row.note,progressDate(row.progressAt),progressDate(row.created),row.pinned?"置顶":""].join(" ")));
     if(backups.length){
       host.insertAdjacentHTML("beforebegin",`<div class="backup-tools">
         <input type="search" aria-label="搜索备份" placeholder="搜索备份名称、备注或日期" value="${esc(data.backupQuery||"")}">
         ${folderButton("backups","备份目录")}</div>`);
       main.querySelector(".backup-tools input").oninput=event=>{
         data.backupQuery=event.target.value;
         filter(true);
       };
     }
     function filter(reset=false){
       const terms=backupSearch(data.backupQuery||"").trim().split(/\s+/).filter(Boolean);
       const items=terms.length?backups.filter((row,i)=>terms.every(term=>index[i].includes(term))):backups;
       paged(host,terms.length?"backup-search":"save-backups",items,backupRow,{
         rows:55,empty:terms.length?"没有匹配的备份。":"点击「备份进度」可以保存当前进度的副本。",
         revealIndex:reset?0:items.findIndex(item=>item.id===data.focusBackup)
       });
     }
     filter();
   }
   delete data.focusBackup;
   main.querySelector("[data-view-group=saves]").onclick=e=>{
     const b=e.target.closest("[data-local-tab]");
     if(b)switchTab(b,()=>{tab=data.saveTab=b.dataset.localTab;paint()},"#saveRows");
   };
   restore();
 }
 paint();
}
function settingsView(){
 const checks=[
  ["verify","shield-check","文件完整性","检查游戏目录与文件","peach"],
  ["device","desktop-tower","电脑与运行环境","查看系统、显卡和运行库","aqua"],
  ["performance","chart-line","实测帧率","查看真实帧率和显示帧率","lilac"],
  ["logs","pulse","运行日志","查找报错、分析崩溃包","peach"],
  ["assistant","book-open","玩家指南","查找本地常见问题","aqua"]
 ];
 const shortcuts=checks.map(([id,ic,name,sub,tone])=>`<button type="button" class="diagnostic-route" data-page="${id}">${tile(ic,tone)}<span><b>${name}</b><small>${sub}</small></span>${icon("caret-right")}</button>`).join("");
 setBody(title("检测与诊断")+`<div class="diagnostic-grid">${shortcuts}</div>`);
}
function supportAuthor(){
 const body=$("#modal-body"),url="https://github.com/dh666i/gta6club";
 body.innerHTML='<section class="support-sheet" aria-labelledby="support-title"><h2 id="support-title">GTA 6 Club · 社区源码</h2>'+
   '<p class="help">原作者 迟迟 · GPL-3.0</p><p>'+url+'</p>'+
   '<button type="button" class="button" data-copy-repo>复制仓库地址</button>'+
   act("dismiss","关闭",null,"button")+'</section>';
 const copy=body.querySelector("[data-copy-repo]");
 copy.onclick=async()=>{try{await api("copyText",{text:url});copy.textContent="已复制"}catch(e){notify(e.message,true)}};
 modal.setAttribute("aria-labelledby","support-title");
 modal.addEventListener("close",()=>modal.removeAttribute("aria-labelledby"),{once:true});
 modal.showModal();
 copy.focus();
}
let aboutPage="versions", historyVersion="";
function historyView(heading,version){
 const releases=window.ClubReleaseNotes,current=versionLabel(version);
 if(!historyVersion)historyVersion=releases.find(r=>r.version===current)?.version||releases[0].version;
 const choices=releases.map(r=>'<option value="'+esc(r.version)+'"'+(r.version===historyVersion?' selected':'')+'>'+
   esc(r.version)+(r.version===current?' · 当前版本':'')+'</option>').join("");
 const selector='<select id="historyVersion" aria-label="查看版本">'+choices+'</select>';
 setBody(heading+panel("迟迟的更新手记",'<div id="releaseEntries" aria-live="polite"></div>',selector));
 const entries=$("#releaseEntries"),select=$("#historyVersion");
 function show(){
   const release=releases.find(r=>r.version===select.value);
   historyVersion=release.version;
   window.ClubTools.paged(entries,"release-"+release.version,release.notes,([label,detail,link])=>
     '<button type="button" class="route-row" data-note-link="'+esc(link)+'"><span class="route-copy"><b>'+
     esc(label)+'</b><small>'+esc(detail)+'</small></span>'+icon("caret-right")+'</button>',{rows:()=>entries.clientWidth<680?83:66});
 }
 select.onchange=show;
 show();
}
async function openReleaseNote(link){
 const [to,section]=link.split("/");
 if(to==="offlinePack"){await playerActions.open();return}
 if(to==="components"||to==="about"){
   aboutPage=to==="components"?"components":section;
   aboutView(data.about,to==="components"?section:undefined);
   main.querySelector('[data-about-tab="'+aboutPage+'"]')?.focus({preventScroll:true});
   return;
 }
 let focus="main";
 if(to==="saves"){
   data.saveTab=section;
   focus='[data-local-tab="'+section+'"]';
 }else if(to==="trainer"&&section){
   data.repairMod=section;
   focus='[data-extension="'+section+'"] h3';
 }else if(to==="keys"){
   scene=section||"global";keyTab="diagram";keySearch="";keyPage=0;
   focus='[data-scene="'+scene+'"]';
 }else if(to==="graphics"){
   graphicsTab="common";
 }
 await render(to);
 if(page!==to)return;
 const target=main.querySelector(focus)||main;
 if(target.matches("h3"))target.tabIndex=-1;
 target.focus({preventScroll:true});
}
function aboutView(d,componentGroup){
 showComponentUpdates(d.components);
 const updates=launcherUpdate||d.updates||{},kernels=d.kernels||d.kernelStatus||{};
 const tabs=`<div class="section-tabs" aria-label="关于与更新视图">${[["versions","版本与更新"],["components","组件更新"],["enhancements","图形增强"],["history","更新记录"]].map(([key,label])=>`<button type="button" data-about-tab="${key}" aria-pressed="${key===aboutPage}">${label}</button>`).join("")}</div>`;
 const heading=title("关于与更新")+tabs;
 if(aboutPage==="history"){historyView(heading,d.version);return}
 if(aboutPage==="enhancements"){
  const active={engine:kernels.selected||d.engine,variant:kernels.variant||d.kernelPlatform,runtimeGraphics:d.runtimeGraphics};
  setBody(heading+panel("图形增强",graphicsAddons(d.graphicsSdk||{},d.fsrSdk||{},active)));
  return;
 }
 if(aboutPage==="components"){
  setBody(heading+`<div id="componentTable"></div>`);
  window.ClubTools.components($("#componentTable"),d.components||{}, {api,notify,confirm:confirmBox,terms:async()=>termsDialog(await api("usageTerms"))},componentGroup);
  return;
 }
 const items=kernels.items||[];
 const versions=items.length?items.map(item=>{
  const active=kernels.selected===item.id;
  const state=active&&item.ready?"正在使用":item.ready?"已就绪":item.bundled?"内置":"按需下载";
  const label=[item.name||kernelName(item.id),kernelVariant(item)].filter(Boolean).join(" · ");
  return `<div class="version-row"><span>${esc(label)}</span><strong>${esc(item.ready?kernelVersionLabel(item.version):"未安装")}</strong><small>${state}</small></div>`;
 }).join(""):`<div class="version-row"><span>${esc(kernelName(d.engine))}</span><strong>${esc(versionLabel(d.kernelVersion)||"待获取")}</strong></div>`;
 const creator='<section class="glass panel creator-card"><div><h2>'+esc(d.author)+' <small>启动器作者</small></h2>'+
   '<p>原作者已停止主动维护。欢迎在 GitHub 上查看源码，创建并维护自己的分支。</p></div>'+
   act("supportAuthor","项目源码",null,"button",'aria-haspopup="dialog"')+'</section>';
 const tracker=`<div class="version-row"><span>GTA 6 Club</span><strong>${esc(versionLabel(d.version))}</strong><small>启动器</small></div>${versions}<div class="version-row"><span>GHST</span><strong>${esc(versionLabel(d.trainerVersion)||"未安装")}</strong><small>修改器</small></div>`;
 setBody(heading+creator+panel("当前版本",tracker+kernelStatusLine(kernels),`<span data-launcher-update>${updateButton(updates)}</span>`));
}
async function chooseCacheLocation(preview,state){
 if(!preview||modal.open)return null;
 const {path,source,free,canRelease}=preview;
 const note=state.customPipeline?"已单独指定的管线目录继续使用原路径。":"";
 const release=canRelease?'<label class="cache-release"><input type="checkbox" data-release-old>校验通过后清理原位置的编译缓存，释放磁盘空间</label>':"";
 const choice=await new Promise(resolve=>{
   $("#modal-body").innerHTML='<h2>更改编译缓存目录</h2><p class="cache-destination">'+esc(path)+'</p>'+
     '<p class="help">目标盘可用 '+size(free)+'。所有内核共用这个根目录，各自保存缓存。'+
     (canRelease?"已有缓存会先复制并校验，再切换目录。":"")+esc(note)+'</p>'+release+
     '<div class="row-actions"><button class="button" data-choice="no">取消</button><button class="primary" data-choice="yes">确认更改</button></div>';
   let result=null;
   modal.onclose=()=>{modal.onclose=null;resolve(result)};
   $("[data-choice=no]").onclick=()=>modal.close();
   $("[data-choice=yes]").onclick=()=>{result={path,source,release:!!$("[data-release-old]")?.checked};modal.close()};
   modal.showModal();$("[data-choice=no]").focus();
 });
 return choice?api("moveCache",choice):null;
}
function cacheView(c,r){
 setBody('<section class="glass progress-summary local-save-summary">'+tile("hard-drives","aqua")+
   '<div class="cache-total"><h2>着色器与管线 <span data-cache-size>'+size(c.compiledBytes)+'</span></h2><p><b>'+esc(r.engineName||"LARP")+'</b> · <span data-cache-count>'+esc(c.compiledCount||0)+'</span> 个文件<span data-cache-free></span></p>'+
   '<p class="cache-path" data-cache-root title="'+esc(c.path)+'">'+esc(c.path)+'</p></div>'+
   '<div class="row-actions"><span data-cache-open'+(c.count?'':' hidden')+'>'+folderButton("cache","打开目录")+'</span><button class="button" data-cache-change>更改目录</button><button class="button" data-cache-clear>清理编译缓存</button></div></section><div id="cacheAdvanced"></div>');
 const tools=$("#cacheAdvanced");
 tools.cacheSummary=c;
 tools.runtimeInfo=r;
}
function logsView(l){
 const filename=String(l.logPath||"").split(/[\\/]/).pop();
 setBody(title("运行日志",act("retry","刷新","arrow-clockwise")+(filename?folderButton("logs","打开日志目录"):""))+
   panel("崩溃日志",'<p class="help">'+(l.crashReport?'最近一份 · '+esc(l.crashReport)+'<br>把这个 ZIP 发给作者，或拖进 Club 查看分析结果。':'异常退出后，Club 会保留最近 10 份记录。也可以把收到的崩溃包 ZIP 拖进来分析。')+'</p>',
     '<div class="row-actions">'+(l.crashReport?act("openCrash","打开报告目录","folder-open"):"")+act("pickCrash","分析崩溃包","pulse")+'</div>')+
   panel("最近一次游戏",'<p class="help">'+esc(l.updated?date(l.updated)+" · 新记录在前":"运行游戏后会自动记录。")+'</p><div id="logRows"></div>'));
 const host=$("#logRows");
 if(!filename){host.innerHTML=empty("还没有游玩日志。");return}
 let page=0,cursors=[null],loading=false,older=null,resizePending=false;
 const pageSize=()=>Math.max(1,Math.min(24,Math.floor((innerHeight/ClubSurface.zoom()-ClubSurface.layoutRect(host).top-100)/44)));
 let limit=pageSize();
 const entry=line=>'<div class="log-entry"><i class="ic i-caret-right" aria-hidden="true"></i><code tabindex="0">'+esc(line)+'</code></div>';
 async function show(next,focusStep){
   if(loading||!host.isConnected)return;
   loading=true;host.setAttribute("aria-busy","true");
   try{
     const part=await api("logPage",{file:filename,before:cursors[next],limit});
     if(!host.isConnected)return;
     if(!Array.isArray(part?.rows))throw new Error("日志暂时无法读取。");
     page=next;older=part.older;
     const bar=(page>0||older!=null)?'<nav class="local-pager" aria-label="日志分页"><button class="button" type="button" data-log-step="-1" '+(page===0?"disabled":"")+' aria-label="上一页">'+icon("caret-left")+'</button>'+
       '<span role="status">第 '+(page+1)+' 页</span><button class="button" type="button" data-log-step="1" '+(older==null?"disabled":"")+' aria-label="下一页">'+icon("caret-right")+'</button></nav>':"";
     host.innerHTML=(part.rows.length?part.rows.map(entry).join(""):empty("这份日志里还没有运行记录。"))+bar;
     if(focusStep)(host.querySelector('[data-log-step="'+focusStep+'"]:not(:disabled)')||host.querySelector("[data-log-step]:not(:disabled)"))?.focus({preventScroll:true});
   }catch(err){if(host.isConnected)notify(err.message,true)}
   finally{
     if(host.isConnected)host.removeAttribute("aria-busy");
     loading=false;
     if(resizePending){resizePending=false;resize()}
   }
 }
 function resize(){
   if(!host.isConnected)return;
   const size=pageSize();
   if(size===limit)return;
   if(loading){resizePending=true;return}
   limit=size;cursors=[null];
   show(0);
 }
 window.ClubTools.watchSize(host,resize);
 host.onclick=e=>{
   const b=e.target.closest("button[data-log-step]");if(!b||b.disabled||loading)return;
   const delta=Number(b.dataset.logStep),next=page+delta;
   if(delta===1){if(older==null)return;cursors[next]=older}
   if(next>=0)show(next,delta);
 };
 host.innerHTML=(l.tail||[]).slice(-limit).reverse().map(entry).join("")||empty("正在读取日志…");
 show(0);
}
function termsDialog(terms){
 if(!terms.available){notify("运行组件不完整，请关闭后重新打开 GTA 6 Club。",true);return Promise.resolve(false)}
 if(terms.accepted)return Promise.resolve(true);
 return new Promise(resolve=>{
    $("#modal-body").innerHTML=`<h2>首次使用运行组件</h2><p class="help">游戏使用 Direct3D、FidelityFX 等第三方软件。开始使用前，请阅读这些组件的许可条款。</p><div class="row-actions">${act("viewLicense","查看许可文件","book-open")}<button class="button" data-consent="no">稍后</button><button class="primary" data-consent="yes">同意并继续</button></div>`;
    let yes=false;modal.onclose=()=>{if(modal.open)return;modal.onclose=null;resolve(yes)};
    $("[data-consent=no]").onclick=()=>modal.close();
    $("[data-consent=yes]").onclick=async()=>{try{await api("acceptUsage",{revision:terms.revision});yes=true;modal.close()}catch(e){notify(e.message,true)}};
    $("[data-action=viewLicense]").onclick=()=>api("openFolder",{kind:"licenses"}).catch(e=>notify(e.message,true));
    modal.showModal();$("[data-consent=no]").focus();
 });
}
const ops={api,notify,confirm:confirmBox};
const playerActions=window.ClubPlayerActions({modal,body:$("#modal-body"),api,esc,act,size,notify,
 terms:async()=>termsDialog(await api("usageTerms")),canOpen:()=>!mapOnly&&!modal.open&&!busy&&!experience?.staging(),
 showReport:info=>experience.diagnose({external:true,crashDetail:info},null),
 refresh:async()=>{if(!dirty())await render(page,true)}});
let goalChoice=null;
async function openTarget(item){
 const [to,section]=item.page.split("/");
 const targetPage=to==="components"?"about":to;
 const withinEditor=to===page&&["graphics","keys"].includes(to)&&data[page];
 if(!withinEditor&&!await finishEdits("打开搜索结果"))return;
 if(to==="trainer"){
   data.modQuery="";data.repairMod=section;
 }
 if(to==="keys"){scene=item.scene||section||"global";keySearch=item.query||"";keyTab=item.query?"list":"diagram";keyPage=0}
 if(to==="graphics")graphicsTab=item.field?graphicsGroup(item.field):"common";
 if(item.field?.experimental)experimentalGroup=item.field.group;
 if(to==="saves"){data.saveTab=section||"saves";data.backupQuery=""}
 if(to==="about"){aboutPage=section||"versions";if(section==="history")historyVersion=""}
 if(to==="components")aboutPage="components";
 if(withinEditor){
   main.scrollTop=0;
   if(to==="keys")keysView(data.keys,item.action);
   else graphicsView(data.graphics);
 }else{
   if(to==="home")experience.closeScreen();
   await render(targetPage,true);
   if(page!==targetPage)return;
   if(to==="components"&&section)main.querySelector('[data-local-tab="'+section+'"]')?.click();
   if(item.action)keyRows(item.action);
 }
 if(item.field||item.preset){
   const target=item.preset?main.querySelector('[data-scheme="'+CSS.escape(item.preset)+'"]'):
     main.querySelector('[data-field="'+CSS.escape(item.field.key)+'"]')?.closest(".field,label");
   if(target){
     target.scrollIntoView({block:"nearest"});
     target.classList.add("search-found","player-focus");
     if(item.preset)target.focus({preventScroll:true});
   }
 }
}
async function launchTask(action){
 await render("home",true);
 const button=main.querySelector('[data-action="'+action+'"]');
 if(button&&!button.disabled)return perform(button);
 notify("请先在游戏面板完成启动准备。",true);
}
const experience=mapOnly?null:window.ClubExperience({
 main,modal,api,esc,icon,act,lessMotion,windowCommand,render,notify,feedbackText,names:extensionTitles,home:()=>data.home,
  available:()=>!dirty()&&!busy&&!main.inert&&main.getAttribute("aria-busy")!=="true",
  remember:state=>{if(data.home)data.home.sessions=state}
});
const studio=mapOnly?null:window.ClubStudio({
 api,main,modal,esc,icon,title,notify,render,played,date,engineName:kernelName,names,extensions:extensionTitles,
 hotkeys:()=>data.home?.hotkeys||[],
 graphics:()=>({engine:data.graphics.engine,variant:data.graphics.variant,changes:{...changes.graphics}}),
 disabled:()=>busy||experience.staging(),dirty,finishEdits,confirm:confirmBox,openTarget,launch:launchTask,downloads:showDownloads,support:supportAuthor,
 setBusy:value=>{busy=value;main.inert=value;markLoading(value)},
 tuning:()=>data.tune,goal:id=>{goalChoice=id;return render("tune",true)},
 mod:id=>[...(data.trainer?.items||[]),...(data.trainer?.unavailableItems||[])].find(m=>m?.id===id)
});
const players=mapOnly?null:window.ClubPlayers({api,main,modal,esc,notify,render,confirmBox,size,finishEdits,current:()=>page,dirty,data,windowCommand,
 blocked:()=>busy||experience.staging(),backup:id=>{data.focusBackup=id;data.saveTab="backups";savesView(data.saves)},
 chooseScene:id=>{scene=id;keyTab="diagram";keysView(data.keys)},scene:()=>scene,
 prepareComponent,terms:async()=>termsDialog(await api("usageTerms")),graphicsView,changes,clearPreset:()=>{presetId=""}
});
function readIssue(heading,detail){
 const actions=act("retry","再试一次","arrow-clockwise")+feedbackButton(names[page],detail);
 setBody('<div data-read-issue role="status">'+panel(heading,'<p class="help">'+esc(detail)+'</p>',actions)+'</div>');
}
async function render(next=page,force=false,source=null){
 if(!(next in names))return;
 if(dirty()&&!force&&!await finishEdits("前往「"+names[next]+"」"))return;
 const switched=next!==page,ticket=++routeId,order=Object.keys(names);
 const interrupted=switched&&main.getAttribute("aria-busy")==="true";
 // Only retain a successfully rendered page. Skeletons and failed retries are not content.
 const retain=!switched&&main.dataset.loadedPage===next&&main.querySelector(".page:not(.warm-start)");
 if(switched){
   delete main.dataset.loadedPage;
   players.remember(page);
   experience.closeScreen();
   if(!toast.classList.contains("bad"))hideToast();
 }
 const direction=order.indexOf(next)-order.indexOf(page);
 const from=switched?experience.origin(page,next,source):null;
 window.ClubWorldMap.unmount();
 resetEdits();page=next;activeNav();markLoading(true);
 const revealExtension=page==="trainer"&&(data.repairMod||data.importedMod);
 const mine=()=>ticket===routeId;
 const openingMods=page==="trainer"&&!retain;
 const loadingTimer=switched||openingMods?setTimeout(()=>{
   if(!mine())return;
   main.scrollTop=0;setBody(ClubSurface.loading(page));
 },180):null;
 if(switched||openingMods){main.scrollTop=0;main.inert=true}
 // Keep listening for a slow disk. A retry or navigation owns a new ticket.
 const slowTimer=openingMods?setTimeout(()=>{
   if(!mine())return;
   readIssue("读取扩展用时较长","读完后会自动显示。你也可以重试，或先查看其他页面。");
   main.inert=busy;markLoading(false);
 },4000):null;
 try{
   if(switched&&!document.hidden){
     // During rapid navigation, allow the next click to supersede an interrupted read.
     await new Promise(resolve=>requestAnimationFrame(resolve));
     if(interrupted&&mine())await new Promise(resolve=>requestAnimationFrame(resolve));
     if(!mine())return;
   }
   if(page==="home"){const d=await api("home");if(mine()){receiveHome(d);homeView(d)}else if(!data.home)receiveHome(d)}
   else if(page==="career"||page==="tune"){
     const route=page;
     if(route==="tune"&&switched)goalChoice=null;
     const response=await api(route,route==="tune"?{goal:goalChoice}:{});
     if(mine()){
       data[route]=response;
       if(route==="career")studio.careerView(response);
       else studio.tuning(response);
     }
   }
   else if(page==="map")window.ClubWorldMap.mount(main,{esc,icon,modal,notify});
   else if(page==="lan"){
     const state=await api("lanStatus");
     if(mine())window.ClubLan.mount(main,state,{api,esc,icon,notify,players,confirm:confirmBox,feedbackButton,
       modal,terms:async()=>termsDialog(await api("usageTerms")),active:()=>mine()&&page==="lan",
       hosting:value=>windowCommand("hosting",{value})});
   }
   else if(page==="about"||page==="graphics"){const route=page;const [d,s,a]=await Promise.all([api(route),api("graphicsSdk"),api("fsrSdk")]);if(mine()){d.graphicsSdk=s;d.fsrSdk=a;data[route]=d;(route==="about"?aboutView:graphicsView)(d);if(route==="graphics")void loadMeasurement(d)}}
   else if(page==="settings")settingsView();
   else if(page==="cache"){
    const [c,r,k]=await Promise.all([api("cache"),api("runtime"),api("cacheTools")]);
    if(mine()){cacheView(c,r);window.ClubCacheTools.mount($("#cacheAdvanced"),k,{
      refresh:()=>api("cacheTools"),summary:()=>api("cache",{refresh:true}),
      previewClear:()=>api("previewCompiledCache",{engine:r.engine}),clearCompiled:proof=>api("clearCompiledCache",{engine:r.engine,proof}),
      runtime:()=>api("runtime"),
      copy:text=>api("copyText",{text}),clean:()=>api("cleanDriverCache"),cleanShaders:()=>api("cleanShaderCache"),
      previewPurge:id=>api("previewPurgeCache",{id}),purge:(id,proof)=>api("purgeDriverCache",{id,proof}),
      restore:id=>api("restoreDriverCache",{id}),pick:async(state,reset)=>chooseCacheLocation(reset?await api("previewCacheMove",{path:state.defaultRoot}):await api("pickCache"),state),
      cancel:()=>api("cancelCacheMove"),confirm:confirmBox,notify})}
   }else if(page==="performance"){const d=await api("performance");if(mine())window.ClubPerformance.mount(main,d,{refresh:(source,seconds)=>api("performance",{source,seconds}),capture:(source,seconds)=>api("capturePerformance",{source,seconds})})}
   else if(advanced[page]){
     const d=await api(advanced[page]);if(mine()){const wrapper=document.createElement("div");main.replaceChildren(wrapper);window.ClubTools.mount(wrapper,page,d,ops)}
   }else{const map={graphics:["graphics",graphicsView],keys:["keyboard",keysView],trainer:["mods",extensionsView],saves:["saves",savesView],logs:["diagnostics",logsView]};const [method,paint]=map[page];const d=await api(method);if(mine()){data[page]=d;paint(d)}}
   if(mine())main.dataset.loadedPage=next;
   if(switched&&mine()){
     if(!revealExtension)players.restore(page);
     experience.reveal(from,direction);
   }
 }catch(err){if(mine()){
   if(retain?.isConnected){notify("刷新失败，保留上次内容。"+err.message,true);return}
   delete main.dataset.loadedPage;
   experience.closeScreen();
   readIssue("暂时无法读取",err.message);
 }}
 finally{
   clearTimeout(loadingTimer);clearTimeout(slowTimer);
   if(mine()){markLoading(false);main.inert=busy;void experience.refresh()}
 }
}
async function findGame(suggestions){
 const {directories}=suggestions||await api("scanGames");
 if(!directories?.length){notify("在常用位置没有找到游戏。请点击「选择游戏文件夹」。");return false}
 $("#modal-body").innerHTML=`<h2>选择找到的游戏</h2><div class="found-games">${directories.map((d,i)=>`<button class="route-row" data-found="${i}">${tile("game-controller","aqua")}<span class="path">${esc(d)}</span>${icon("caret-right")}</button>`).join("")}</div><div class="row-actions">${backdropBtn()}</div>`;
 return new Promise(resolve=>{let selected=false;modal.onclose=()=>{modal.onclose=null;resolve(selected)};
  $("#modal-body").querySelectorAll("[data-found]").forEach(b=>b.onclick=async()=>{try{await api("chooseGame",{directory:directories[+b.dataset.found]});selected=true;modal.close()}catch(e){notify(e.message,true)}});
  modal.showModal();
 });
}
async function installAndPlay(engine,extrasOnly=false){
 if(!await termsDialog(await api("usageTerms")))return false;
 return players.install(engine,async()=>{
   if(await savesBeforeLaunch())await experience.start("launch",{engine});
 });
}
function luciaInstructions(canFinish){
 const body=$("#modal-body");
 body.innerHTML='<h2>恢复露西亚的原貌</h2><p class="help">替换已关闭。曼迪的服装可能还留在存档中，Club 暂时保留修复功能，不会直接修改存档。</p>'+
   '<ol class="help"><li>正常启动单机游戏，读取受影响的存档。</li><li>另存到新槽位，再读取刚保存的进度。</li><li>分别操作露西亚和杰森一次，确认外观正常后再保存并退出游戏。</li></ol>'+
   '<p class="help">如果暂时不能切换角色，或还有别的存档需要处理，请保留修复。完成后回到此处结束修复。</p>'+
   '<div class="row-actions">'+(canFinish?act("finishLucia","已恢复，结束修复",null,"text-button"):"")+act("dismiss",canFinish?"保留修复":"知道了",null,"primary")+'</div>';
 modal.showModal();
 body.querySelector('[data-action=dismiss]').focus();
}
async function perform(el){
 const op=el.dataset.action;
 if(op==="openCover"){experience.openCover();return}
 if(op==="viewLicense")return;
 if(op==="dismiss"){modal.close();return}
 if(op==="copyIssue"){await copyIssue(el);return}
 if(op==="offlinePack"){await playerActions.open();return}
 if(op==="prepareExtension"){await downloadExtension(el);return}
 if(op==="restoreLucia"||op==="finishLucia"){
   if(busy||page!=="trainer")return;
   const view=data.trainer,finish=op==="finishLucia";
   if(finish)modal.close();
   else if(view.items.find(m=>m.id==="mandy-love")?.restoring){luciaInstructions(true);return}
   busy=true;
   try{
     const result=await api("restoreLucia",{engine:view.engine,active:!finish});
     if(page==="trainer"){
       data.trainer=result;extensionsView(result);
       if(!finish)luciaInstructions(false);
     }
     if(finish)notify("已结束修复，角色替换保持关闭。");
   }catch(e){notify(e.message,true)}
   finally{busy=false}
   return;
 }
 if(op==="supportAuthor"){supportAuthor();return}
 if(op==="joinGroup"){try{await api("openGroupInvite")}catch(e){notify(e.message,true)}return}
 if(op==="showExtensionKeys"){
   const view=data.trainer, rows=[],table=new Map();
   for(const mod of view.items.filter(m=>m.enabled)){
     const name=mod.sharedMenu==="vise"?"VISE 扩展菜单":mod.name.split(" · ")[0];
     for(const key of mod.shortcuts||[]){
       if(!table.has(key))table.set(key,new Set());
       table.get(key).add(mod.shortcutLabels?.[key]||name);
       if(key==="F5"&&mod.sharedF5)table.get(key).add("LARP 步行模式");
     }
   }
   for(const [key,label] of Object.entries(view.auxiliaryHotkeys||{})){
     if(!table.has(key))table.set(key,new Set());
     table.get(key).add(label);
   }
   for(const [key,labels] of table){
     if(["F9","F10"].includes(key))labels.add("内核");
     const conflict=labels.size>1;
     rows.push('<div class="key-assignment'+(conflict?' shared':'')+'"><kbd>'+esc(key)+'</kbd><span>'+esc([...labels].join(" · "))+'</span>'+(conflict?'<b>共用键</b>':'')+'</div>');
   }
   $("#modal-body").innerHTML='<h2>扩展快捷键</h2><p class="help">开启扩展和启动游戏时自动避让。共用键可能同时触发，手动导入且没有声明热键的扩展无法自动识别。</p>'+
     '<label>游戏内速查　Ctrl + Alt + <select id="club-help-key">'+[..."KJHLQTYUVWXZ"].map(k=>'<option '+(k===helpKey()?"selected":"")+'>'+k+'</option>').join("")+'</select></label><p class="help">轻按速查键短暂显示，按住查看，松开收起。Ctrl + Alt + B 标记问题。下次启动游戏生效。</p>'+
     '<div class="key-assignments">'+(rows.join("")||'<p class="help">暂无已开启的扩展快捷键。</p>')+'</div><div class="row-actions">'+act("dismiss","完成",null,"button")+'</div>';
   $("#club-help-key").onchange=e=>localStorage.setItem("club-help-key",e.target.value);
   modal.showModal();return;
 }
 if(op==="xessOptions"){
   const view=data.trainer, item=view.items.find(row=>row.id==="xess-cuda");
   const options=[["auto","自动","4K 时降低光流开销。检测到持续无插帧或输出超时后，下一局改用低负载。"],
     ["stable","低负载","降低光流精度与显存开销，保留当前倍率。快速移动时可能有重影。"],
     ["quality","画质优先","使用标准光流精度，优先保留运动细节。"]];
   const body=$("#modal-body");
   const help=item.framePause?pauseReason(item.framePause)+(item.framePause.current?"已关闭本局帧生成。":"将在下次启动时关闭帧生成。")+"你的倍率和画质偏好会保留。":
     "卡顿后若插帧停止，可在游戏内按 F10，关闭帧生成后重新选择倍率。频繁出现时可尝试低负载或 2×。";
   body.innerHTML='<h2>XeSS-CUDA 帧生成</h2><p class="help">'+esc(help)+'</p>'+
     '<div class="xess-choices">'+options.map(([key,label,detail])=>
       '<button type="button" class="button" data-xess-mode="'+key+'" aria-pressed="'+((item.profile||"auto")===key)+'"'+(view.running?' disabled':'')+'><b>'+label+'</b><span>'+detail+'</span></button>').join("")+'</div>'+
     '<p class="help" role="status">'+(view.running?"退出游戏后可更改。":item.framePause?"帧生成恢复后使用所选偏好。":"下次启动生效。")+'</p>'+
     '<div class="row-actions">'+feedbackButton("XeSS-CUDA 帧生成",item.reason||item.profile,"xess-cuda")+act("dismiss","关闭",null,"button")+'</div>';
   for(const b of body.querySelectorAll("[data-xess-mode]"))b.onclick=async()=>{
     if(busy)return;
     busy=true;
     try{
       const result=await api("setXeSSCudaMultiplier",{engine:view.engine,profile:b.dataset.xessMode});
       if(page==="trainer"){data.trainer=result;extensionsView(result)}
       const pause=result.items.find(m=>m.id==="xess-cuda")?.framePause;
       modal.close();notify(pause?"已保存 · "+pauseReason(pause)+"将暂停帧生成":"已设置，下次启动游戏时生效");
     }catch(e){body.querySelector("[role=status]").textContent=e.message}
     finally{busy=false}
   };
   modal.showModal();return;
 }
 if(op==="clearToast"){hideToast();return}
 if(op==="retry"){render(page,true);return}
 if(op==="inherit"){setKey(scene,el.dataset.keyId,"",true);keyRows();return}
 if(op==="record"){recordKey(el.dataset.keyId);return}
 if(busy)return;
 if(op==="investigate")return experience.diagnose(data.home.sessions||{},data.home.runtime.session);
 if(op==="shaderHeap")return heapDialog(el.hasAttribute("data-from-crash"));
 if(op==="pickCrash")return playerActions.inspectCrash();
 if(op==="applyGpuRecovery"){
   const home=data.home;
   const extra=home.graphics?.externalGeneration?"同时关闭 XeSS-CUDA。":"";
   modal.close();
   if(!await confirmBox("应用显卡兼容设置？","保留分辨率、超分和纹理设置，将原始帧率上限改为 60，关闭帧生成与 Reflex。"+(home.graphics.native14?"帧生成接口切回 NGX，关闭多帧生成兼容开关。":"")+extra+"下次启动生效。","应用设置","返回排查")){
     experience.diagnose(home.sessions||{},home.runtime.session);return;
   }
 }
 if(op==="applyVram8"){
   const home=data.home;
   const extra=home.graphics?.externalGeneration?"同时关闭 XeSS-CUDA。":"";
   modal.close();
   if(!await confirmBox("应用 8 GB 显存优化？","将使用 Series S、1080p 和 60 FPS 上限，调低纹理，恢复自动显存预算并关闭帧生成。"+extra+"下次启动游戏生效。","应用优化","返回排查")){
     experience.diagnose(home.sessions||{},home.runtime.session);
     return;
   }
 }
 if(op==="saveGraphics"&&disableXessOnSave()&&!await confirmBox(presetId==="gpuSafe"?"保存显卡兼容设置？":"保存显存优化？","会一并关闭 XeSS-CUDA 帧生成，之后可以在游戏扩展中重新开启。","保存并关闭"))return;
 if(op==="restoreStable"||op==="restoreChange"){
   const all=op==="restoreStable";
   const row=data.home.sessions.changes.find(item=>item.key===el.dataset.key);
   if(!all&&!row)return;
   const label=all?"上次正常游玩的配置":"「"+(extensionTitles[row.label]||row.label)+"」";
   const detail=all?"将恢复当时的内核、画质、键位和扩展开关。":"将此项恢复为上次正常游玩时的设置。";
   modal.close();
   if(!await confirmBox("还原"+label+"？",detail,"确认还原")){
     experience.diagnose(data.home.sessions,data.home.runtime.session);
     return;
   }
 }
 if(["installSdk","sdkImportZip","localSdk"].includes(op)){await startSdk(op,el);return}
 if(op==="selectKernel"&&page==="trainer"&&!await confirmBox("切换运行内核？","将切换至 "+kernelName(el.dataset.engine)+"，同时读取该内核的画质与扩展设置。","继续"))return;
 if(op==="launchSafe"&&!await confirmBox("安全启动？","本次使用原画，暂时关闭扩展。下次正常启动时继续使用原设置。","安全启动"))return;
 if(op==="launchCompatible"&&!await confirmBox("兼容启动？","打开地图、手机或进入剧情时卡住，可以用这个模式。本次播放过场视频，暂时关闭帧生成和 Reflex。下次正常启动会沿用你的画质设置。","兼容启动"))return;
 if(op==="rollbackCore"&&!await confirmBox("回退当前内核？","将切换到本机保留的上一版内核。","回退"))return;
 if(op==="saveKeys"&&changes.keys.size&&!await confirmKeyConflicts())return;
 let autoBackup;
 if(op==="repairAutoBackup"){
   autoBackup=await playerActions.repairAutoBackup();
   if(autoBackup===null)return;
 }
 if(op==="componentCenter"){await openComponentCenter();return}
 if(op==="repairHomeExtension"){data.repairMod=el.dataset.id;await render("trainer");return}
 if(op==="checkUpdate"){await checkForUpdate(true);await offerUpdate(true);return}
 if(op==="installUpdate"){if(!launcherUpdate)receiveUpdate(data[page]?.updates);await offerUpdate(true);return}
 const backup=["restore","renameBackup","pinBackup"].includes(op)?data.saves?.backups.find(b=>b.id===el.dataset.id):null;
 let backupName;
 if(op==="backup"||op==="renameBackup"){
   backupName=await playerActions.nameBackup(backup?.customName||"",op==="renameBackup",backup?.note||"");
   if(backupName===null)return;
 }
 if(op==="restore"){
   if(!backup){notify("找不到这份备份，请刷新。",true);return}
   const current=data.saves.latest, previous=backup.progressAt;
   const warning=previous&&current&&previous<current?"所选进度早于当前进度。":"";
   let diff;
   try{diff=await api("restorePreview",{id:backup.id})}catch(e){notify(e.message,true);return}
   const summary=warning+"校验通过。将替换 "+diff.changed+" 个文件，新增 "+diff.added+" 个，移出 "+diff.removed+" 个。当前进度 "+(current?progressDate(current):"暂无")+"，所选进度 "+progressDate(previous)+"。"+
     (backup.note?backup.note+"。":"")+(current?"还原前会自动备份当前进度。":"");
   if(!await confirmBox("还原「"+backup.name+"」？",summary,"还原"))return;
 }
 if(op==="installAndPlay"||op==="launch"&&el.hasAttribute("data-prepare-extras")){
   try{await installAndPlay(el.dataset.engine,op==="launch")}catch(e){notify(e.message,true)}
   return
 }
 busy=true;
  const original=el.innerHTML,feedback={launch:"正在启动…",launchNative:"正在启动…",launchCompatible:"正在启动…",launchSafe:"正在启动…",findGame:"正在查找…",previewPreset:"正在分析…",applyVram8:"正在应用显存优化…",backup:"正在备份…",restore:"正在还原…",checkUpdate:"正在检查…",installUpdate:"正在下载更新…",installSdk:"正在下载…",installFsr:"正在下载…",installMod:"正在添加…",saveGraphics:"正在保存…",saveKeys:"正在保存…"};
 el.disabled=true;if(feedback[op])el.innerHTML=`<span class="spinner mini"></span><span>${feedback[op]}</span>`;
 main.inert=true;main.setAttribute("aria-busy","true");markLoading(true);
 try{
  switch(op){
   case "skipLegacyImport":case "retryLegacyImport":{
     const next=await api(op);
     if(page!=="home"&&data.home)data.home.legacyImport=next;
     if(importInterrupted(next))notify("暂时无法导入旧存档。",true);
     break;
   }
   case "folder":await api("openFolder",{kind:el.dataset.kind});return;
   case "openCrash":notify("请把这份文件发给作者 · "+await api("openCrash"));return;
   case "findGame":case "detectedGame":{
     if(op==="detectedGame"&&suggestions?.directories?.length===1){
       await api("chooseGame",{directory:suggestions.directories[0]});
     }else if(!await findGame(op==="detectedGame"?suggestions:null))return;
     suggestions=null;
     notify("已添加游戏");break;
   }

   case "recoverSession":{
     const status=await api("recoverSession");
     if(status.recoveryError)throw Error(status.recoveryError);
     notify("已完成设置恢复");break;
   }
   case "restoreStable":case "restoreChange":{
     const key=op==="restoreStable"?"all":el.dataset.key;
     const state=await api("restoreSession",{id:data.home.sessions.crash,key});
     if(state.crash){
       data.home.sessions=state;
       experience.diagnose(state,data.home.runtime.session);
     }else notify("已恢复上次正常设置");
     break;
   }
   case "applyGpuRecovery":{
     await api("applyGpuRecovery",{engine:data.home.runtime.engine,id:data.home.sessions?.crash,disableXess:!!data.home.graphics?.externalGeneration});
     notify("显卡兼容设置已保存，下次启动游戏生效");break;
   }
   case "applyVram8":{
     await api("applyVram8",{engine:data.home.runtime.engine,id:data.home.sessions?.crash,disableXess:!!data.home.graphics?.externalGeneration});
     notify("已应用 8 GB 显存优化，下次启动游戏生效");
     break;
   }
   case "pickGame":{const d=await api("pickGame");if(!d)return;notify("已添加游戏");break}
   case "rollbackCore":{
     const id=el.dataset.id;
     const status=await api("componentAction",{id,action:"rollback"});
     await followComponent(id,"上一版内核",status.job?.attempt);break;
   }
   case "repairEnvironment":{
     const engine=data.home.runtime.engine;
     const result=await api("repairEnvironment",{engine});
     const report=[...result.repaired,...result.pending];
     if(result.needed.length){
       const terms=await api("usageTerms");
       if(await termsDialog(terms)){
         for(const id of result.needed){
           if(!await prepareComponent(id)){report.push("待完成组件 "+id.toUpperCase());break}
           report.push(id.toUpperCase()+" 已就绪");
         }
       }else report.push("待补齐运行组件");
     }
     const after=await api("runtime");
     const messages=[...new Set([...report,...after.problems])];
     $("#modal-body").innerHTML="<h2>环境检查完成</h2>"+(messages.length?messages:["游戏文件、画质配置、组件和缓存路径检查通过。"]).map(v=>'<p class="help">'+esc(v)+'</p>').join("")+
       '<div class="row-actions">'+act("dismiss","完成",null,"primary")+'</div>';
     modal.showModal();
     break;
   }
   case "launchCompatible":case "launchSafe":case "launch":case "launchNative":{

     if(!await termsDialog(await api("usageTerms")))return;
     if(!await savesBeforeLaunch())return;
     const session=await experience.start(op,{engine:el.dataset.engine});
     notify((session?.mapRecovery?"地图兼容已生效 · 帧生成已暂停":"游戏已启动")+(session?.extensionNotice?"。"+session.extensionNotice:""));
     break;
   }
   case "downloadHomeGraphics":{
     const {engine,id}=el.dataset;
     if(!await termsDialog(await api("usageTerms")))return;
     if(data.home.kernels?.onDemand){
       if(!await prepareComponent(id))return;
     }else if(id==="fsr"){
       await api("installFsrSdk",{engine});
     }else{
       const status=await api("installGraphicsSdk",{engine,complete:id==="streamline"});
       if(status.transfer?.state==="downloading"){watchSdk();notify("正在下载图形组件");break}
       if(status.transfer?.state==="error")throw Error(status.transfer.message||"图形组件下载失败。");
     }
     notify("图形组件已准备好");break;
   }
   case "selectKernel":case "prepareKernel":{
     const engine=el.dataset.engine,kernels=await api("kernelStatus");
     const wanted=kernels.items.find(item=>item.id===engine);
     if(!wanted)throw Error("内核列表已变化，请刷新游戏面板。");
     if(op==="selectKernel"&&engine!==kernels.selected){
       const p=await api("switchPreview",{engine});
       let warning=engine==="vodka"&&wanted.variant==="amd"?"AMD 支持仍在测试，建议先用 FSR 并关闭帧生成。":"";
       if(p.changed&&engine==="vodka"&&wanted.variant==="nvidia"){
         const card=await api("graphicsAdapter").catch(()=>null);
         if(card?.vram>0&&Math.round(card.vram/1024**3)<8)warning="这张显卡的显存低于 VODKA 要求的 8 GB，可能卡顿或闪退。建议继续使用 LARP。";
       }
       if(p.changed&&!await confirmBox("切换至 "+kernelName(engine)+"？",[warning,"将使用该内核独立保存的画质与键位。",p.pause.length?"暂停 "+p.pause.join("、"):"",p.check.length?"需要确认兼容性 "+p.check.join("、"):""].filter(Boolean).join(" "),"切换"))return
     }
     if(kernels.onDemand&&!wanted.ready&&!await prepareComponent(wanted.packageId||"larp"))return;
     const status=await api(op,{engine});
     const row=status.items?.find(item=>item.id===engine);
     if(status.task?.state==="error")throw new Error(status.task.message||"内核准备失败。");
     if(op!=="prepareKernel"&&status.selected===engine)notify("已切换到 "+kernelName(engine));
     else if(row?.ready&&op==="prepareKernel")notify(kernelName(engine)+" 已就绪");
     else notify("正在准备 "+kernelName(engine));
     break;
   }
   case "previewPreset":{
      const d=data.graphics,values=await api("graphicsPreset",{preset:el.dataset.scheme,engine:d.engine||"larp"});
      for(const f of d.fields){if(f.key in values){if(values[f.key]===d.values[f.key])delete changes.graphics[f.key];else changes.graphics[f.key]=values[f.key]}}
      presetId=el.dataset.scheme;
      if(d.framePause)d.editOriginal=true;
      if(presetId==="gpuSafe"){
        graphicsTab="frames";
        notify("原始帧率上限 60 · 关闭帧生成和 Reflex · 保留分辨率与超分");
      }
      if(presetId==="vram8"){
        const texture=values.texture_detail==="2 levels down"?"纹理降低两级":"纹理降低一级";
        notify("Series S · 1080p · "+texture+" · 自动预算 · 关闭内核帧生成");
      }
      graphicsView(data.graphics);syncSaveButton();return;
   }
   case "fallbackGraphics":{
     const d=data.graphics,safe=
       {upscaler:"off",frame_generation:"off",frame_generator:d.engine==="vodka"?(d.variant==="amd"?"fsr":"dlss"):"",reflex:"off"};
     if(d.engine==="vodka"&&({...d.values,...changes.graphics}).upscaler_sharpener==="cas")safe.upscaler_sharpener="rcas";
     for(const f of d.fields)if(f.key in safe){if(safe[f.key]===d.values[f.key])delete changes.graphics[f.key];else changes.graphics[f.key]=safe[f.key]}
     presetId="";graphicsView(d);return;
   }
   case "saveGraphics":{
     const saved=await api("saveGraphics",{changes:changes.graphics,preference:presetId,engine:data.graphics.engine||"larp",
       variant:data.graphics.variant,disableXess:disableXessOnSave()});
     notify(saved.framePause?"原设置已保存 · "+(saved.framePause.current?"本局帧生成仍关闭":"启动时将按兼容设置运行"):"画质设置已保存");break;
   }
   case "saveKeys":{
     const engine=data.keys.engine||"larp";
     await api("saveKeys",{changes:[...changes.keys.values()],engine,variant:data.keys.variant,
       stickLayout:data.keys.stickLayout,options:controllerEdits});
     const check=await api("playerCenter",{op:"keyCards"}).catch(()=>null);
     notify("输入设置已保存"+(check&&/不同|未找到/.test(check.status)?" · "+check.status:""));break;
   }
   case "repairAutoBackup":await api("setAutoBackup",{enabled:autoBackup});notify(autoBackup?"已开启启动前自动备份":"已关闭启动前自动备份");break;
   case "backup":{const result=await api("backup",backupName);data.focusBackup=result.backupId;data.saveTab="backups";notify("已备份游戏进度");break}
   case "renameBackup":case "pinBackup":{
     if(!backup)throw Error("这份备份已变更，请刷新列表。");
     await api("editBackup",{id:backup.id,...(op==="pinBackup"?{pinned:!backup.pinned}:backupName)});
     data.focusBackup=backup.id;notify(op==="renameBackup"?"备份信息已保存":backup.pinned?"已取消置顶":"已置顶备份");break;
   }
   case "restore":{
     const result=await api("restore",{id:el.dataset.id});
     data.focusBackup=result.rollbackId||result.restoredId;
     notify(result.rollbackId?"已还原。可用「还原前备份」找回原进度。":"已还原所选备份");break;
   }
   case "exportSave":{const result=await api("pickSaveExport",{id:el.dataset.id});if(result)notify("已导出 "+result.name);return}
   case "importSave":{
     const result=await api("pickSave");
     if(!result)return;
     data.focusBackup=result.backupId;data.saveTab="backups";notify("备份已加入列表");break;
   }
   case "storyRollback":{
     if(await confirmBox("回退这组玩法？","同时恢复共享组件与已启用玩法的上一组版本。","回退")){
       await api("storyRollback",{id:el.dataset.id,engine:el.dataset.engine});
       await render("trainer")
     }
     return
   }
   case "installMod":
     if(el.dataset.id==="menyoo"&&data.trainer?.items?.some(m=>m.id==="menyoo"&&m.update)){
       await api("updateMenyoo",{id:"menyoo",engine:el.dataset.engine});notify("Menyoo 已更新");
     }else{
       await api("installMod",{id:el.dataset.id,engine:el.dataset.engine});notify("扩展已添加")
     }
     break;
   case "stopLegacyDlss":
     await api("setMod",{id:"dlss5",engine:el.dataset.engine,enabled:false});
     notify("旧版 DLSS 5 已停用，原有设置已保留。");break;
   case "openSwapper":{
     const item=data.trainer.items.find(m=>m.id==="dlss5-swapper");
     if(item?.legacyActive&&!await confirmBox("切换到 Swapper？","停用 Club 旧版 DLSS 5，保留原有设置。后续由 Swapper 管理游戏里的效果。","切换并打开"))return;
     await api("openSwapper",{engine:el.dataset.engine,replace:!!item?.legacyActive});
     notify("正在打开 DLSS5 Swapper 简体中文版。");break;
   }
   case "openViceNet":notify(await api(op));return;
   case "openRadioTool":notify(await api(op,{id:el.dataset.id,engine:el.dataset.engine}));return;
   case "removeVisualMod":await api(op,{id:el.dataset.id,engine:el.dataset.engine});notify("扩展已卸载");break;
   case "retryTrainerPreviews":await api(op,{engine:el.dataset.engine});break;
   case "applyWorldsmithKeys":case "restoreWorldsmithKeys":{
      const restore=op==="restoreWorldsmithKeys";
      const item=data.trainer?.items?.find(row=>row.id==="worldsmith");
      if(!item)return;
      const mappings=(item.sharedKeyChanges||[]).map(row=>`${row.action} ${row.from} → ${row.to}`).join("；");
      const message=restore?"将恢复共用前的 GHST 键位。如果恢复会导致冲突，Worldsmith 将暂停。":`两套修改器已占用功能键。启用这个方案会调整以下 GHST 辅助键，原设置可还原。${mappings}`;
      if(!await confirmBox(restore?"还原 GHST 键位？":"确认使用共用键位？",message,restore?"还原":"应用并启用"))return;
      await api(op,{engine:el.dataset.engine});notify(restore?"已还原键位":"共用键位已生效");break;
   }
   case "sourceAccess":await api("sourceAccess");return;
   case "installFsr":if(!await termsDialog(await api("usageTerms")))return;
      {const d=data[page],scope=d?.engine||d?.kernels?.selected||d?.kernelStatus?.selected;
       const onDemand=d?.onDemand||d?.kernels?.onDemand;
       if(onDemand&&!await prepareComponent("fsr"))return;
       const info=onDemand?await api("fsrSdk"):await api("installFsrSdk",scope?{engine:scope}:{});
       if(info){d.fsrSdk=info;(page==="graphics"?graphicsView:aboutView)(d);notify("FSR 已就绪")}
      }return;
   default:return;
  }
  resetEdits();await render(page,true);
 }catch(e){notify(e.message,true)}
 finally{busy=false;main.inert=false;markLoading(false);if(el.isConnected){el.innerHTML=original;el.disabled=false}syncSaveButton();void experience.refresh()}
}
document.addEventListener("keydown",event=>{
 if(!event.ctrlKey||event.altKey||event.shiftKey||event.metaKey||event.code!=="KeyS"||event.isComposing)return;
 if(modal.open||mapOnly||!["graphics","keys"].includes(page))return;
 event.preventDefault();
 if(event.repeat||busy||main.inert||!dirty())return;
 main.querySelector(saveSelector)?.click();
});
document.addEventListener("click",async e=>{
 const b=e.target.closest("button");if(!b||b.disabled)return;
 if(b.dataset.window){
   if(b.dataset.window==="close"&&!mapOnly){await requestClose();return}
   windowCommand(b.dataset.window);return;
 }
 if(experience?.staging())return;
 if(b.dataset.action==="downloads"){await showDownloads();return}
 if(["dismiss","clearToast","joinGroup"].includes(b.dataset.action)){perform(b);return}
 if(busy)return;
 if(b.dataset.noteLink){await openReleaseNote(b.dataset.noteLink);return}
 if(b.dataset.aboutTab&&page==="about"&&b.dataset.aboutTab!==aboutPage){
   switchTab(b,()=>{aboutPage=b.dataset.aboutTab;aboutView(data.about)},"#componentTable,.panel");return
 }
 if(b.dataset.page&&b.dataset.page!==page)render(b.dataset.page,false,b);
 else if(b.dataset.scene)switchTab(b,()=>{scene=b.dataset.scene;keySearch="";keyPage=0;keysView(data.keys)},"#keyRows,#keymap-display");
 else if(b.dataset.action)perform(b);
});
document.addEventListener("input",e=>{
 const t=e.target;if(t.id==="keySearch"){keySearch=t.value;keyPage=0;keyRows();return}
 if(t.dataset.key){setKey(scene,t.dataset.key,t.value);return}
 if(t.dataset.edit==="graphics"){
   const k=t.dataset.field,v=t.type==="checkbox"?t.checked:t.value;
   if(k==="map_compat"){void saveMapMode(t,v);return}
   const saved=data.graphics.values;
   const set=(key,value)=>{if(value===saved[key])delete changes.graphics[key];else changes.graphics[key]=value};
   set(k,v);
   const effective={...saved,...changes.graphics},vodka=data.graphics.engine==="vodka";
   if(k==="upscaler"&&v!=="dlss"&&effective.ray_reconstruction)set("ray_reconstruction",false);
   if(vodka&&k==="upscaler"&&v!=="dlss"&&effective.upscaler_sharpener==="cas")set("upscaler_sharpener","rcas");
   presetId="";main.querySelectorAll(".preset-button.selected").forEach(b=>{b.classList.remove("selected");b.setAttribute("aria-pressed","false")});
   if(k==="frame_generator"){
     const allowed=data.graphics.frameGenerationModes?.[v]||(v==="fsr"?["off","2x"]:null);
     const current=effective.frame_generation;
     if(allowed&&current&&!allowed.includes(current)){
       const next=allowed.find(n=>n!=="off")||"off";
       set("frame_generation",next);
       notify("这个帧生成方式支持 "+next.replace("x","×")+"，已调整待保存的倍率。");
     }
     graphicsView(data.graphics,true);
   }else if(k==="upscaler"&&v==="off"&&effective.frame_generation!=="off"){
     set("frame_generation","off");notify("关闭超分辨率后，帧生成也将关闭。");graphicsView(data.graphics,true);
   }else if(k==="frame_generation"&&v!=="off"&&effective.upscaler==="off"){
     const generator=effective.frame_generator;
     const next=["dlss","fsr"].includes(generator)?generator:data.graphics.variant==="amd"?"fsr":"";
     set("upscaler",next);
     notify("已为帧生成启用"+(next?next.toUpperCase():"自动")+"超分辨率。");graphicsView(data.graphics,true);
   }else if(k==="upscaler"||vodka&&k==="upscaler_sharpening"){
     graphicsView(data.graphics,true);
   }else if(vodka&&k==="console"&&v==="series-s"&&effective.upscaler_mode==="native"){
     set("upscaler_mode","quality");notify("Series S 将使用「质量」超分档位。");graphicsView(data.graphics,true);
   }else if(vodka&&k==="console"){
     graphicsView(data.graphics,true);
   }else{pictureNotice();syncSaveButton()}
 }
 if(t.dataset.edit==="mouse")setKey("mouse",t.dataset.field,t.value);
});
function confirmSharedKeys(mod){
 const keys=(mod?.sharedKeyChanges||[]).map(row=>row.action+" "+row.from+" → "+row.to).join("，");
 return confirmBox("启用 Worldsmith 并调整共用键位？","以下 GHST 辅助键可随时还原。"+keys,"应用并启用");
}
document.addEventListener("change",async e=>{
 const t=e.target;
 if(t.hasAttribute("data-xess-multiplier")){
   if(busy)return;
   busy=true;t.disabled=true;main.inert=true;markLoading(true);
   try{const result=await api("setXeSSCudaMultiplier",{engine:t.dataset.engine,multiplier:t.value});
     if(page==="trainer"){data.trainer=result;syncExtensionView(result,"xess-cuda")}
   }catch(ex){if(page==="trainer")syncExtensionView(data.trainer,"xess-cuda");notify(ex.message,true)}
   finally{busy=false;t.disabled=false;main.inert=false;markLoading(false)}
   return;
 }
 if(t.id==="autoBackup"||t.dataset.mod){
   if(busy)return;
   const switchLabel=t.closest(".mod-switch"),caption=switchLabel?.querySelector("[role=status]");
   const original=caption?.textContent,focused=document.activeElement===t;
   const name=t.getAttribute("aria-label")||"自动备份";
   if(caption){caption.textContent=t.checked?"正在开启…":"正在关闭…";switchLabel.setAttribute("aria-busy","true")}
   busy=true;t.disabled=true;main.inert=true;markLoading(true);
   try{if(t.id==="autoBackup"){const result=await api("setAutoBackup",{enabled:t.checked});if(page==="saves")savesView(result)}
   else{
     let result;
     const mod=[...data.trainer.items].find(m=>m?.id===t.dataset.mod);
     const conflicts=t.checked&&mod?modConflicts(mod,data.trainer):[];
     if(conflicts.length&&!t.dataset.keyPlan&&!await confirmBox("快捷键有重叠",conflicts.join("。")+"，可能同时触发。","仍然开启","取消")){
       t.checked=false;return;
     }
     if(t.checked&&t.dataset.keyPlan){
       const mod=data.trainer.items.find(item=>item.id==="worldsmith");
       if(!await confirmSharedKeys(mod)){t.checked=false;return}
       result=await api("applyWorldsmithKeys",{engine:t.dataset.engine});
     }else{
       if(t.checked&&mod?.requires?.some(id=>!data.trainer.items.some(v=>v.id===id&&v.enabled))){
         const c=await api("playerCenter",{op:"catalog"});
         const enabled=[...c.enabled.filter(k=>c.items[k]),mod.id];
         const info=await api("playerCenter",{op:"checkCombo",enabled});
         if(!await confirmBox("一起开启配套扩展",info.enable.map(k=>info.names[k]).join("、")+(info.download.length?"。会下载缺少的组件。":""),"继续","取消")){t.checked=false;return}
         await api("playerCenter",{op:"combo",enabled,download:info.download});
         result=await api("mods");
       }else result=await api("setMod",{id:t.dataset.mod,enabled:t.checked,engine:t.dataset.engine});
     }
     if(page==="trainer"){
       data.trainer=result;syncExtensionView(result,t.dataset.mod);
       if(result.keyChanges?.length){
         const text=result.keyChanges.length<=2?result.keyChanges.join("，"):"已调整 "+result.keyChanges.length+" 项，点「快捷键」查看。";
         notify("已自动分配快捷键 · "+text);return;
       }
       if(t.dataset.mod==="mandy-love"&&result.items.find(m=>m.id==="mandy-love")?.restoring){
         luciaInstructions(false);return;
       }
     }
   }
   if(t.dataset.mod==="fishsub")notify(t.checked?"FishSub 将随游戏启动。":"已改为手动启动。正在运行的 FishSub 可从托盘退出。");
   else if(t.dataset.mod==="netease-radio"&&t.checked)notify("点「扫码登录」连接网易云，上车后关闭原电台。");
   else {
     // Replay normal validation on undo. Never turn a file deletion into a one-click action.
     const engine=t.dataset.engine,id=t.dataset.mod,was=t.checked;
     const undo=id&&!was&&!["mandy-love","fishnet-tights","worldsmith"].includes(id)?()=>{
       const control=main.querySelector('[data-mod="'+CSS.escape(id)+'"]');
       if(page==="trainer"&&control&&!control.disabled&&control.dataset.engine===engine&&control.checked===was)control.click();
       else notify("请回到对应扩展重新开启。");
     }:null;
     const pause=was&&id==="xess-cuda"&&data.trainer?.items?.find(m=>m.id===id)?.framePause;
     notify(pause?"已保存 · "+pauseReason(pause)+"将暂停帧生成":name+(was?"已开启":"已关闭")+" · 下次启动生效",false,undo);
   }}
   catch(ex){
     t.checked=!t.checked;
     const row=t.closest("[data-extension]");
     if(row){
       row.classList.add("mod-error");
       const reason=row.querySelector(".module-main p");reason.textContent=ex.message;reason.title=ex.message;
       row.querySelector("[data-retry-mod]")?.remove();
       const retry=document.createElement("button");retry.className="text-button";retry.dataset.retryMod="";retry.textContent="重试";
       retry.onclick=()=>{if(!busy)t.click()};row.querySelector("[data-acquire]").prepend(retry);
     }
     notify(ex.message,true)
   }finally{
     if(caption){caption.textContent=original;switchLabel.removeAttribute("aria-busy")}
     t.disabled=false;busy=false;main.inert=false;markLoading(false);
     if(focused){
       const next=t.isConnected?t:main.querySelector(t.dataset.mod?'[data-mod="'+CSS.escape(t.dataset.mod)+'"]':"#autoBackup");
       (next||main.querySelector("[data-local-tab][aria-pressed=true]"))?.focus({preventScroll:true});
     }
   }
 }
 if(t.id==="profile"){
   const next=t.value;
   t.value=data.keys.active;
   t.dispatchEvent(new Event("input",{bubbles:true}));
   if(busy||!await finishEdits("切换按键方案"))return;
   busy=true;main.inert=true;markLoading(true);
   try{
     await api("selectProfile",{id:next,engine:data.keys.engine||"larp"});
     await render("keys",true);notify("已切换按键方案");
   }catch(err){notify(err.message,true)}
   finally{busy=false;main.inert=false;markLoading(false);syncSaveButton()}
 }
});
const motionPref=matchMedia("(prefers-reduced-motion: reduce)");motionPref.addEventListener("change",()=>applyAppearance(customization));
window.ClubWorldMap.connect(api,mapOnly);
if(mapOnly){
 document.body.classList.add("map-only");
 document.title="互动地图 · GTA 6 Club";
 $(".titlebar").insertAdjacentHTML("afterbegin",'<span class="map-brand"><img src="assets/brand.png" alt="">GTA 6 Club <span>互动地图</span></span>');
 main.dataset.page="map";
 main.setAttribute("aria-label","互动地图");
 window.ClubWorldMap.mount(main,{esc,icon,modal,notify});
 return;
}
navigation();
ClubCenter.init({api,esc,notify,modal,main,render,confirmBox,requestClose,dirty,current:()=>page,icon,blocked:()=>busy||dirty()||players.active()||players.batchBusy?.()||experience.staging()});
render("home",true).then(async()=>{await studio.start();if(host)void players.boot();if(!updateCheckStarted)void checkForUpdate()});
setInterval(refreshUpdate,1200);
let componentCheckAt=0, componentPolling=false, componentPending=false;
async function openComponentCenter(showUpdates=false){
 if(dirty()&&!await finishEdits("查看组件更新"))return;
 aboutPage="components";
 await render("about",true);
 if(showUpdates&&page==="about")main.querySelector('[data-local-tab="updates"]')?.click();
}
async function componentNews(){
 if(ClubCenter.offline())return;
 if(document.body.classList.contains("club-running")||!host||unavailable||document.hidden||componentPolling||applyingUpdate||!updateDialogReady())return;
 if(!componentPending&&Date.now()<componentCheckAt)return;
 componentPolling=true;
 try{
   const result=await api(componentPending?"componentStatus":"componentCheck");
   componentPending=result.checking;
   if(page==="about"&&aboutPage==="components")$("#componentTable")?.dispatchEvent(new CustomEvent("catalogchange",{detail:result}));
   if(!componentPending){
     componentCheckAt=Date.now()+updateInterval;
   }
 }catch(_){componentPending=false;componentCheckAt=Date.now()+15*60*1000}
 finally{componentPolling=false}
}
setTimeout(componentNews,4000);
setInterval(componentNews,5000);
let lastStatusCheck=0,polling=false;
async function refreshStatus(){
 if(document.hidden||polling||busy||dirty()||modal.open||main.getAttribute("aria-busy")==="true")return;
 void experience.refresh();
 const route=page,ticket=routeId;
 const here=route==="home"||route==="about"||route==="cache";
 const old=route==="about"?(data.about?.kernels||data.about?.kernelStatus):data.home?.kernels;
 const pending=kernelPending(old);
 const interval=pending?800:lastActivity!=="idle"&&here?2000:6500;
 if(!here&&!pending||Date.now()-lastStatusCheck<interval)return;
 polling=true;lastStatusCheck=Date.now();
 try{
   const [status,r]=await Promise.all([api("kernelStatus"),(route==="home"||route==="cache")&&!pending?api("runtime"):null]);
   if(ticket!==routeId||busy||dirty()||modal.open)return;
   const finished=pending&&!kernelPending(status),different=!!old&&status.selected!==old.selected;
   if(finished||different){
     if(data.home)data.home.kernels=status;
     if(data.about)data.about.kernels=status;
     await render(route,true);
     if(status.task?.state==="error"||status.task?.state==="failed")notify(status.task.message||"内核准备失败。",true);
     else if(different)notify("已切换到 "+kernelName(status.selected));
     else if(finished)notify("内核已就绪");
     return;
   }
   const changed=JSON.stringify(status)!==JSON.stringify(old);
   const current=r||data.home?.runtime;
   if(route==="home"&&data.home&&current&&(changed||sceneActivity(current)!==lastActivity||compileLabel(current)!==compileLabel(data.home.runtime)||current.ready!==data.home.runtime.ready||current.xessIssue!==data.home.runtime.xessIssue)){
     if(sceneActivity(current)!==lastActivity){await render("home",true);return}
     data.home.kernels=status;data.home.runtime=current;homeView(data.home);
   }else if(route==="about"&&changed&&data.about){
     data.about.kernels=status;
     if(aboutPage==="versions"||aboutPage==="enhancements")aboutView(data.about);
   }
   else if(route==="cache"&&r){
     if(sceneActivity(r)!==lastActivity){lastActivity=sceneActivity(r);await render(route,true)}
     else window.ClubCacheTools.updateRuntime?.(main.querySelector("#cacheAdvanced"),r);
   }
 }catch(_){/* Opening the page or retrying an operation reports service errors. */}
 finally{polling=false}
}
setInterval(refreshStatus,950);
let checkingTransfers=false;
setInterval(async()=>{
 if(document.body.classList.contains("club-running")||!host||unavailable||document.hidden||checkingTransfers||modal.open)return;
 checkingTransfers=true;
 try{updateDownloadBadge(await api("downloadStatus"))}
 catch(_){/* The service can be restarting after an update. */}
 finally{checkingTransfers=false}
},2200);
let readingImport=false;
async function refreshSaveImport(){
 const previous=data.home?.legacyImport;
 if(!importInProgress(previous)||readingImport||document.hidden||busy||modal.open)return;
 const route=page,ticket=routeId;
 readingImport=true;
 try{
   const current=await api("legacyImportStatus");
   if(!current||importInProgress(current)||data.home?.legacyImport!==previous)return;
   const home=await api("home");
   if(data.home?.legacyImport!==previous||busy||modal.open)return;
   receiveHome(home);
   if(route!==page||ticket!==routeId||main.getAttribute("aria-busy")==="true")return;
   if(route==="home")homeView(home);
   else if(route==="saves")await render(route,true);
 }catch(_){/* Retry only while an import is in progress. */}
 finally{readingImport=false}
}
setInterval(refreshSaveImport,850);
})();
