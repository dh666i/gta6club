"use strict";
window.ClubPlayers=function(ctx){
 const {api,main,modal,esc,notify,render,confirmBox,size,finishEdits,current,dirty}=ctx;
 const positions=new Map(),body=document.querySelector("#modal-body");
 let installing=false;
 const btn=(id,name)=>'<button type="button" class="button" data-player="'+esc(id)+'">'+esc(name)+'</button>';
 function show(name,markup){
   if(modal.open)return false;
   body.innerHTML='<h2>'+esc(name)+'</h2>'+markup+'<div class="row-actions">'+btn("close","关闭")+'</div>';
   modal.showModal();return true
 }
 async function players(){
   if(installing||tools.batchBusy?.()||ctx.blocked())return notify("当前任务完成后可以切换玩家。");
   if(dirty()&&!await finishEdits("切换玩家"))return;
   const s=await api("players");
   show("本机玩家",'<p class="help">各自保留进度、画质、键位和扩展。新玩家沿用游戏目录，需单独准备内核。</p><div class="player-rows">'+
     Object.entries(s.names).map(([id,n])=>'<div><strong>'+esc(n)+'</strong>'+(id===s.active?"当前":btn("use-"+id,"切换"))+'</div>').join("")+
     '<div><input maxlength="20" id="new-name" placeholder="新玩家名称" aria-label="新玩家名称">'+btn("use-new","创建并切换")+'</div></div>');
 }
 async function change(id){
   const label=body.querySelector("#new-name")?.value.trim();
   if(id==="new"&&!label)throw Error("请填写玩家名称。");
   body.inert=true;
   try{await api("switchPlayer",{id,label});location.reload()}finally{body.inert=false}
 }
 const pause=ms=>new Promise(r=>setTimeout(r,ms));
 async function install(engine,launch){
   if(installing||tools.batchBusy?.())return notify("正在准备组件，请稍候。");
   installing=true;
   const box=document.createElement("section");
   box.className="club-progress glass";box.setAttribute("role","status");
   box.innerHTML='<div><strong>正在计算下载大小…</strong><small></small></div><progress max="100"></progress><button class="text-button">后台安装</button>';
   document.body.append(box);
   const progress=box.querySelector("progress"),status=box.querySelector("strong"),detail=box.querySelector("small");
   box.querySelector("button").onclick=()=>{launch=null;box.classList.add("compact");notify("完成后会提醒你手动开始游戏。")};
   if(!launch)box.classList.add("compact");
   try{
     const plan=await api("installPlan",{engine});
     const short=plan.drives.filter(d=>d.short>0);
     if(short.length){
       box.remove();
       const canMove=short.some(d=>d.labels.includes("组件与解压"))&&plan.items.some(m=>["larp","larp-amd","vodka"].includes(m.id));
       if(await confirmBox("磁盘空间不足",short.map(d=>d.drive+" 预计还差 "+size(d.short)+"（"+d.labels.join("、")+"）").join("。")+"。可清理空间后继续。",canMove?"更换组件盘":"查看空间","稍后")){
         if(!canMove)await render("cache");
         else if(await api("pickComponentFolder"))notify("已更换组件盘，请重新点击安装。")
       }
       return
     }
     if(plan.items.some(i=>i.fallback)&&!await confirmBox("准备游戏组件",plan.items.map(i=>i.name).join("、")+"，共 "+size(plan.size)+"。包含作者原版，菜单语言可能不同。","继续安装"))return;
     if(!plan.ready&&!plan.items.length)throw Error(plan.problems[0]||"请检查游戏文件。");
     await api("installJournal",{engine});
     let done=0;
     for(const [i,item] of plan.items.entries()){
       const c=item.candidate;
       status.textContent=(i+1)+" / "+plan.items.length+"　"+item.name;
       const started=await api("componentAction",{id:item.id,action:"install",token:c.token,allowOfficial:!!item.fallback});
       let job=started.job;
       for(;;){
         if(!job||job.attempt!==started.job?.attempt||job.id!==item.id)throw Error("下载任务已变化，请检查组件。");
         if(job.state==="done")break;
         if(["error","needsEngine"].includes(job.state))throw Error(job.message||"安装中断，请重试。");
         progress.value=Math.min(99,100*(done+Math.min(c.size,job.received||0))/Math.max(1,plan.size));
         ClubSurface.transfer("install",{received:progress.value,size:100});
         detail.textContent=Math.floor(progress.value)+"% · 共 "+size(plan.size)+(job.paused?" · 已暂停":"");
         await pause(400);job=await api("componentProgress");
       }
       done+=c.size;
       if(["larp","larp-amd","vodka"].includes(item.id))await api("prepareKernel",{engine});
     }
     const r=await api("runtime");
     if(r.engine!==engine||!r.ready)throw Error(r.problems?.[0]||"配置已改变，请重新检查。");
     await api("installJournal",{clear:true});
     progress.value=100;status.textContent="准备就绪";detail.textContent="";
     await pause(220);
     if(launch&&current()==="home"&&!dirty()&&!modal.open&&!ctx.blocked())await launch();
     else notify("组件已就绪，可以开始游戏。");
   }finally{
     ClubSurface.transfer("install",null);box.remove();installing=false;
     if(!dirty()&&!modal.open&&!ctx.blocked()&&current()==="home")await render("home",true)
   }
 }
 async function boot(){
   try{
     const s=await api("players");
     document.querySelector(".player-name").textContent=s.names[s.active];
     const j=await api("installJournal");
     if(j.engine&&!installing){
       const r=await api("runtime");
       if(r.engine!==j.engine||r.running||r.ready){await api("installJournal",{clear:true});return}
       const now=[r.coreReady?null:r.packageId||"larp",r.trainerEnabled&&!r.trainerReady?"ghst":null,...(r.missingGraphics||[])].filter(Boolean);
       if(now.some(id=>!j.ids?.includes(id)&&!(id==="dlss"&&j.ids?.includes("streamline")))){
         await api("installJournal",{clear:true});notify("启动配置已变化，请再次确认安装。");return
       }
       if(!ctx.blocked()&&!modal.open&&!dirty()&&(await api("usageTerms")).accepted)await install(j.engine,null);
     }
   }catch(e){notify(e.message,true)}
 }
 function timeline(){
   const backups=ctx.data.saves.backups.slice().sort((a,b)=>b.created.localeCompare(a.created));
   show("备份时间线",'<div class="player-timeline">'+backups.map(b=>'<article><small>'+esc(new Date(b.created).toLocaleString())+'</small><strong>'+esc(b.name)+'</strong><span>'+esc([b.context?.engine?.toUpperCase(),...(b.context?.mods||[]),b.note].filter(Boolean).join(" · ")||"没有额外记录")+'</span>'+btn("backup-"+b.id,"查看备份")+'</article>').join("")+'</div>');
 }
 const actions={players,close:()=>modal.close(),timeline};
 document.addEventListener("click",async e=>{
   const b=e.target.closest("[data-player]");if(!b||b.disabled)return;
   const id=b.dataset.player;
   try{
     if(id.startsWith("use-"))return await change(id.slice(4));
     if(id.startsWith("backup-")){modal.close();ctx.backup(id.slice(7));return}
     await actions[id]?.(b)
   }catch(e){if(modal.open){let p=body.querySelector(".player-error");if(!p){p=document.createElement("p");p.className="player-error";body.prepend(p)}p.textContent=e.message}else notify(e.message,true)}
 });
 function remember(page){
   positions.set(page,[main.scrollTop,...[...main.querySelectorAll("*")].filter(n=>n.scrollTop>0).map(n=>[n.id,n.classList[0],n.scrollTop])])
 }
 function restore(page){
   const saved=positions.get(page);
   if(saved){main.scrollTop=saved[0];for(const [id,c,pos] of saved.slice(1)){
     const node=id?document.getElementById(id):c&&main.querySelector("."+CSS.escape(c));
     if(node)node.scrollTop=pos
   }}
 }
 const tools={actions,show,btn,body,install,boot,remember,restore,active:()=>installing};
 for(const mount of window.ClubExtras||[])mount(ctx,tools);
 return tools
};

(window.ClubExtras ||= []).push((ctx,tools)=>{
 const {data,api,esc,modal,notify,confirmBox,render,current}=ctx;
 const {btn,show,actions,body}=tools;
 actions.batch=()=>{
   const d=data.trainer;
   if(d.running)throw Error("请先退出游戏。");
   const choices=d.items.filter(m=>m.available!==false&&!m.id.startsWith("manual-"));
   show("批量管理",'<div class="player-rows">'+choices.map(m=>'<label><input type="checkbox" value="'+esc(m.id)+'"><b>'+esc(m.name)+'</b><small>'+esc(m.issues?.[0]||m.residue||m.changeNote||m.live||(m.installed?"已安装":"待下载"))+'</small></label>').join("")+'</div><div class="row-actions">'+["下载","更新","开启","关闭","卸载"].map((a,i)=>btn("batch"+i,a)).join("")+'</div><p class="help">卸载只移除可独立卸载的组件。共用文件和手动安装项会保留。</p>');
 };
 let batchBusy=false;tools.batchBusy=()=>batchBusy;
 ["下载","更新","开启","关闭","卸载"].forEach((label,i)=>actions["batch"+i]=async()=>{
   if(batchBusy||tools.active())return notify("请等待当前任务完成。");
   const ids=Array.from(body.querySelectorAll("input:checked"),n=>n.value);
   if(!ids.length)throw Error("请先选择扩展。");
   const engine=data.trainer.engine;
   modal.close();
   if(!await confirmBox(label+" "+ids.length+" 项扩展？",ids.includes("vicenet")?"在线对话可能发送游戏情境给服务商并产生费用。":"未满足条件的项目将保留原状。",label))return;
   batchBusy=true;
   const skipped=[];
   try{
    for(const id of ids){
     try{
       const d=await api("mods"),m=d.items.find(x=>x.id===id);
       if(d.engine!==engine||d.running)throw Error("游戏状态已改变");
       if(!m)throw Error("不可用");
       notify(label+" · "+m.name);
       if(i===2||i===3){
         if(m.canToggle===false)throw Error("请单独检查状态或依赖");
         if(!!m.enabled===(i===2))continue;
         if(!m.canToggle&&!m.installed)throw Error("请先下载");
         await api("setMod",{engine,id,enabled:i===2});
       }else if(i===4){
         if(m.enabled||m.bundled||!["dlss5","xess-cuda","dlss5-swapper","leonida-undead","menyoo"].includes(id))throw Error("仅可卸载已关闭的独立组件，共用文件会保留");
         await api("removeVisualMod",{id,engine});
       }else{
         if(i===0&&(m.installed||m.bundled)||i===1&&!m.hasUpdate)continue;
         if(i===1&&m.storyPack){await api("installMod",{id,engine});continue}
         if(i===1&&id==="menyoo"){
           if(!m.update)throw Error("当前已是最新版");
           await api("updateMenyoo",{engine,id});
         }else if(m.pinnedDownload||["menyoo","dlss5","netease-radio","fishsub"].includes(id)){
           if(!await api("prepareVisualExtension",{id,engine}))throw Error("已取消");
         }else{
           const offer=await api("componentOffer",{id});
           if(!offer.candidate||offer.fallback)throw Error("需要单独确认版本");
           const {job}=await api("componentAction",{id,action:"install",token:offer.candidate.token});
           let state=job;
           while(state.attempt===job.attempt&&state.id===id&&state.state!=="done"){
             if(["error","needsEngine"].includes(state.state))throw Error(state.message);
             await new Promise(r=>setTimeout(r,450));state=await api("componentProgress")
           }
           if(state.attempt!==job.attempt||state.id!==id)throw Error("任务已变化")
         }
       }
     }catch(e){skipped.push((data.trainer.items.find(x=>x.id===id)?.name||id)+" · "+e.message)}
    }
   }finally{batchBusy=false}
   if(current()==="trainer")await render("trainer",true);
   if(skipped.length&&!modal.open)show("以下项目未完成",skipped.map(s=>'<p class="help">'+esc(s)+'</p>').join(""));
   else notify(skipped.length?"部分扩展未完成":"批量"+label+"完成")
 });
});

window.ClubExtras.push((ctx,tools)=>{
 const {data,api,esc,modal,main,notify,changes,graphicsView,current}=ctx;
 const {btn,show,actions,body}=tools;
 tools.cost=key=>({
   resolution:"影响显存和帧率",console:"影响细节和显存",upscaler_mode:"影响清晰度和帧率",upscaler:"影响渲染负载",frame_rate:"影响功耗",texture_detail:"主要占用显存",
   frame_generation:"额外占用显存",frame_generator:"影响延迟和显存",card_budget_mb:"显存使用上限",reflex:"影响操作延迟",draw_distance:"远景增加负载",
   motion_blur:"主要影响观感",display_mode:"影响窗口切换"
 })[key]||(/shadow|distance|reflection/.test(key)?"增加渲染负载":"");
 let undo;
 actions.review=async()=>{
   const r=await api("review");
   if(current()!=="graphics")return;
   const m=r.analysis||{}, info=[];
   if(m.targetFps)info.push("目标 "+m.targetFps+" FPS · "+(m.onTarget?"达到目标":"未达目标"));
   if(m.generationStatus)info.push(m.generationStatus);
   if(m.bookends){
     info.push(m.phaseKnown?"首尾各 5 分钟 · 已排除菜单和加载":"首尾各 5 分钟 · 日志可能包含菜单或加载");
     if(m.trend)info.push(m.trend);
     m.bookends.forEach((v,i)=>info.push((i?"结束":"开始")+" · 原始 "+v.fps+" / 显示 "+(v.display??"—")+" FPS · "+v.frame+" ms · 峰值 "+(v.peak??"—")+" MiB"));
   }
   if(m.stalls?.length)info.push("明显卡顿时段　"+m.stalls.map(s=>s.at+(s.pressure?"（显存紧张）":"")).join("　"));
   const one=r.adjustment&&data.graphics.values.texture_detail===r.previous&&!Object.keys(changes.graphics).length;
   const preset=r.preset&&main.querySelector('[data-scheme="'+r.preset+'"]');
   show("分析上一局",'<p>'+esc(r.score!=null?"稳定性 "+r.score+" 分 · 原始 "+Number(m.playFps??m.gameFps).toFixed(1)+" FPS":"最近五局 · 本机分析")+'</p>'+info.map(t=>'<p class="help">'+esc(t)+'</p>').join("")+'<p>'+esc(r.message)+'</p><p class="help">'+esc(r.comparison||r.reason||"")+'</p><div class="row-actions">'+(one||preset?btn("adjust",one?"预览降低一档纹理":"预览建议"):"")+(undo&&undo.engine===data.graphics.engine?btn("undo","撤回建议"):"")+btn("perf","实测帧率")+'</div>');
   actions.adjust=()=>{
     undo={engine:data.graphics.engine,values:{...data.graphics.values,...changes.graphics}};
     modal.close();
     if(one){ctx.clearPreset();Object.assign(changes.graphics,r.adjustment);graphicsView(data.graphics)}
     else preset?.click()
   };
 };
 actions.perf=()=>{modal.close();return ctx.render("performance")};
 actions.undo=()=>{
   modal.close();
   const d=data.graphics;
   changes.graphics=Object.fromEntries(Object.entries(undo.values).filter(([k,v])=>d.values[k]!==v));
   ctx.clearPreset();undo=null;graphicsView(d);notify("已恢复之前的画质，保存后生效。")
 };
 actions.auditKeys=async()=>{
   const d=await api("auditKeys");
   const rows=d.rows.map(b=>'<p><small>'+esc(b.scene)+'</small>　'+esc(b.action)+'　<b>'+esc(b.before==null?"—":b.before||"未绑定")+' → '+esc(b.current||"未绑定")+'</b>'+(b.icon?'　<small>键帽 '+esc(b.icon)+'</small>':"")+'</p>').join("");
   show("键位核对",'<p class="help">启动时 → 当前内核保存值。横线表示没有启动记录。</p><p>'+esc(d.message)+'</p><div style="max-height:240px;overflow:auto">'+(rows||"暂无对应场景键位")+'</div>')
 };
 actions.testKeys=b=>{
   const board=main.querySelector("#keymap-display");
   if(!board)return;
   if(board.stopTest){board.stopTest();return}
   const controller=new AbortController();
   const on=(where,event,fn)=>where.addEventListener(event,fn,{signal:controller.signal,capture:true,passive:false});
   function press(code,down){
     const key=board.querySelector('[data-physical="'+CSS.escape(code)+'"]');
     if(!key)return;
     key.classList.toggle("is-pressed",down);
     if(down)board.testKey?.(code)
   }
   b.textContent="结束测试 · Esc";b.setAttribute("aria-pressed","true");
   const stop=()=>{
     controller.abort();b.textContent="测试按键";b.setAttribute("aria-pressed","false");
     board.querySelectorAll(".is-pressed").forEach(k=>k.classList.remove("is-pressed"));
     board.stopTest=null;observer.disconnect()
   };
   const observer=new MutationObserver(()=>{if(!board.isConnected||!b.isConnected)stop()});
   observer.observe(main,{childList:true,subtree:true});
   board.stopTest=stop;
   for(const name of ["keydown","keyup"])on(window,name,e=>{
     if(!board.isConnected||modal.open)return stop();
     e.preventDefault();e.stopImmediatePropagation();
     if(e.code==="Escape")return stop();
     if(!e.repeat)press(e.code,name==="keydown")
   });
   for(const name of ["mousedown","mouseup"])on(board,name,e=>{
     e.preventDefault();e.stopImmediatePropagation();
     press(["Mouse1","Mouse3","Mouse2","Mouse4","Mouse5"][e.button]||"",name==="mousedown")
   });
   for(const name of ["click","auxclick","contextmenu"])on(board,name,e=>{e.preventDefault();e.stopImmediatePropagation()});
   on(board,"wheel",e=>{e.preventDefault();const c=e.deltaY>0?"WheelDown":"WheelUp";press(c,true);setTimeout(()=>press(c,false),150)});
   on(window,"blur",stop);
   notify("请按键或在键鼠图内点击鼠标。按 Esc 结束。")
 };
});

window.ClubExtras.push(({esc,api},{actions,show,body})=>{
 actions.frames=()=>{
   show("逐帧分析",'<p class="help">选择单一游戏进程的 PresentMon CSV，仅在本机计算。内核日志只记录时段平均值，无法推算逐帧低点。</p><div class="row-actions"><button class="button" id="takeFrames">测量游戏 60 秒</button><input id="frameFile" type="file" accept=".csv"></div><p class="help" role="status" id="frameResult"></p>');
   const result=body.querySelector("#frameResult");
   const capture=body.querySelector("#takeFrames");
   capture.onclick=async()=>{
     capture.disabled=true;
     result.textContent="仅测当前游戏。请切回游戏游玩一分钟，结束后返回查看。";
     try{
       const r=await api("frameCapture");
       result.textContent="1% Low "+r.low+" FPS · 平均 "+r.average+" FPS · 卡顿 "+r.hitches+" 次 · "+r.frames;
     }catch(e){result.textContent=e.message}finally{capture.disabled=false}
   };
   body.querySelector("#frameFile").onchange=async e=>{
     const file=e.target.files[0];if(!file)return;
     result.textContent="正在读取…";
     try{
       if(file.size>64*1024*1024)throw Error("文件较大，请选择 64 MB 以内的片段。");
       const summary=window.ClubFrames(await file.text());
       result.textContent="1% Low　"+summary.low+" FPS　·　平均 "+summary.average+" FPS　·　超过 50 毫秒的卡顿 "+summary.hitches+" 次　·　共 "+summary.count+" 帧。连续慢帧计为一次。";
     }catch(err){result.textContent=err.message}
   }
 };
});
window.ClubFrames=text=>{
 const lines=text.trim().split(/\r?\n/);
 const cells=line=>line.split(",").map(v=>v.trim().replace(/^"|"$/g,"").toLowerCase());
 const columns=cells(lines.shift());
 const key=columns.findIndex(v=>["msbetweenpresents","frametime","frametimems","frametime (ms)"].includes(v));
 if(key<0)throw Error("未找到 FrameTime 或 MsBetweenPresents 列。");
 const pid=columns.indexOf("processid"),chain=columns.indexOf("swapchainaddress"),owners=new Set(),times=[];
 let hitches=0,slow=false,total=0;
 for(const row of lines){
   const fields=cells(row),ms=Number(fields[key]);
   if(fields.length!==columns.length||!Number.isFinite(ms)||ms<=0)continue;
   owners.add([fields[pid],fields[chain]].join("/"));
   if(owners.size>1)throw Error("文件混有多个进程或画面，请选择单一画面的记录。");
   if(ms>50&&!slow)hitches++;
   slow=ms>50;times.push(ms);total+=ms
 }
 if(times.length<100)throw Error("至少需要 100 帧才能计算 1% Low。");
 const n=Math.ceil(times.length/100);
 const tail=times.sort((a,b)=>b-a).slice(0,n).reduce((a,b)=>a+b,0);
 return {low:(1000*n/tail).toFixed(1),average:(1000*times.length/total).toFixed(1),count:times.length,hitches}
};
