(() => {
"use strict";
window.ClubPlayerActions = ({modal,body,api,esc,act,size,notify,terms,refresh,canOpen,showReport}) => {
 let working=false;
 function choose(html, bind) {
   if(modal.open)return Promise.resolve(null);
   return new Promise(resolve=>{
     let value=null;
     body.innerHTML=html;
     modal.onclose=()=>{if(modal.open)return;modal.onclose=null;resolve(value)};
     modal.showModal();
     bind(v=>{value=v;modal.close()});
   });
 }
 function repairAutoBackup(){
   return choose('<h2>重新设置自动备份</h2><p class="help">自动备份设置文件损坏。Club 会保留原文件，现有存档和备份不受影响。开启后，每次启动游戏前会备份有变化的进度。</p>'+
      '<div class="row-actions">'+act("dismiss","取消")+'<button class="button" data-choice="no">保持关闭</button><button class="primary" data-choice="yes">开启自动备份</button></div>',finish=>{
     body.querySelector('[data-choice="no"]').onclick=()=>finish(false);
     body.querySelector('[data-choice="yes"]').onclick=()=>finish(true);
   });
 }
 function nameBackup(value="",editing=false,note=""){
   return choose('<form class="backup-form"><h2>'+(editing?"编辑备份":"备份游戏进度")+'</h2>'+
     '<label for="backupName">备份名称</label><input id="backupName" type="text" maxlength="48" placeholder="例如：钓鱼任务前" value="'+esc(value)+'">'+
     '<p class="help">留空使用默认名称。</p><label for="backupNote">备注</label><input id="backupNote" maxlength="120" value="'+esc(note)+'" placeholder="可选，记录任务或地点"><div class="row-actions">'+act("dismiss","取消")+
     '<button class="primary" type="submit">'+(editing?"保存修改":"创建备份")+'</button></div></form>',finish=>{
       const input=body.querySelector("input");
       input.focus();input.select();
       body.querySelector("form").onsubmit=e=>{e.preventDefault();finish({name:input.value.trim(),note:body.querySelector("#backupNote").value.trim()})};
     });
 }
 function pickItems(rows, importing, filename){
   const action=importing?"校验并安装":"导出组件包";
   const title=importing?"安装离线组件":"分享已安装组件";
   const explain=importing?filename:"勾选要分享的组件，保存为一个 .clubpack 文件。";
   return choose('<h2>'+title+'</h2><p class="help pack-source">'+esc(explain)+'</p><div class="pack-items">'+
     (rows.length?rows.map(item=>'<label class="pack-item"><input type="checkbox" value="'+esc(item.id)+'" '+
       (item.reason?'disabled':importing?'checked':'')+'><span><strong>'+esc(item.name)+'</strong><small>'+esc(item.version)+
       (item.reason?' · '+esc(item.reason):'')+'</small></span><span>'+size(item.bytes)+'</span></label>').join(""):
       '<p class="empty">本机还没有可分享的组件。安装内核或扩展后即可导出。</p>')+'</div><div class="row-actions">'+
       act("dismiss","取消")+'<button class="primary" type="button" data-accept>'+action+'</button></div>',finish=>{
         const button=body.querySelector("[data-accept]");
         const selected=()=>[...body.querySelectorAll("input:checked:not(:disabled)")].map(i=>i.value);
         const update=()=>{button.disabled=selected().length===0};
         body.querySelector(".pack-items").onchange=update;
         update();button.onclick=()=>finish(selected());
       });
 }
 async function during(label, task){
   body.innerHTML='<h2>'+esc(label)+'</h2><progress class="pack-meter" aria-label="'+esc(label)+'"></progress>';
   modal.oncancel=e=>e.preventDefault();
   modal.showModal();
   try{return await task()}finally{
     modal.oncancel=null;
     await new Promise(resolve=>{modal.onclose=()=>{modal.onclose=null;resolve()};modal.close()});
   }
 }
 async function open(file){
   if(working||!canOpen())return;
   working=true;
   try{
     const mode=file?"import":await choose('<h2>离线组件包</h2><p class="help">朋友发来的 .clubpack 可以直接拖进 Club。</p>'+
       '<div class="pack-actions"><button type="button" class="primary" data-pick="import">打开组件包</button>'+
       '<button type="button" class="button" data-pick="export">分享已安装组件</button>'+act("dismiss","关闭")+'</div>',
       finish=>body.querySelectorAll("[data-pick]").forEach(b=>b.onclick=()=>finish(b.dataset.pick)));
     if(!mode)return;
     if(mode==="export"){
       const rows=await during("读取本机组件",()=>api("offlineComponents"));
       const ids=await pickItems(rows,false);
       if(ids){
         const partSize=await choose('<h2>离线包大小</h2><p class="help">分享分卷时，请把清单和所有分卷一起发给好友。</p><div class="row-actions">'+[0,16,64,100,500,1024,1900].map(s=>'<button class="button" data-part="'+s+'">'+(s?s+" MB":"单文件")+'</button>').join("")+'</div>',finish=>body.querySelectorAll("[data-part]").forEach(b=>b.onclick=()=>finish(Number(b.dataset.part))));
         if(partSize===null)return;
         const result=await during("正在生成离线包",()=>api("saveOfflinePack",{ids,partSize}));
         if(result?.volumes?.length){notify("已保留完整包。另生成清单和 "+(result.volumes.length-1)+" 个分卷。");return}
         if(result)notify("已导出 "+result.count+" 个组件 · "+result.name+" · "+size(result.bytes))}
     }else{
       const preview=await during("读取组件包",()=>file?api("dropOfflinePack",{},file):api("pickOfflinePack"));
       if(!preview)return;
       const ids=await pickItems(preview.items,true,preview.name);
       if(!ids)return;
       if(ids.some(i=>["fsr","dlss","streamline"].includes(i))&&!await terms())return;
       const result=await during("正在离线校验并安装",()=>api("installOfflinePack",{ids,ticket:preview.ticket}));
       await refresh();
       notify("已安装 "+result.installed.join("、"));
     }
   }catch(e){notify(e.message,true)}finally{working=false}
 }
 async function inspectCrash(file){
   if(working||!canOpen())return;
   working=true;
   try{
     const drop=file&&window.chrome?.webview?.postMessageWithAdditionalObjects;
     const info=await during("正在本机分析崩溃包",()=>drop?api("dropCrash",{},file):api("pickCrash"));
     if(info)showReport(info);
   }catch(error){notify(error.message,true)}finally{working=false}
 }
 const hasFiles=e=>[...(e.dataTransfer?.types||[])].includes("Files");
 window.addEventListener("dragover",e=>{if(hasFiles(e)){e.preventDefault();e.dataTransfer.dropEffect=canOpen()?"copy":"none"}});
 window.addEventListener("drop",e=>{
   if(!hasFiles(e))return;
   e.preventDefault();
   if(!canOpen()||working)return;
   const files=e.dataTransfer.files;
   if(files.length===1&&files[0].name.toLowerCase().endsWith(".club")){
     window.dispatchEvent(new CustomEvent("importClubPlan",{detail:files[0]}));return;
   }
   if(files.length===1&&/\.zip$/i.test(files[0].name)&&
     (/^GTA6Club-crash-/i.test(files[0].name)||document.querySelector('main[data-page="logs"]'))){
     void inspectCrash(files[0]);return;
   }
   if(files.length===1&&!/\.(clubpack|clubparts|clubpart\d{3})$/i.test(files[0].name)){
     window.dispatchEvent(new CustomEvent("clubDrop",{detail:files[0]}));return;
   }
   if(files.length!==1){notify("请拖入一份 .club 配置、.clubpack 离线组件包或 Club 崩溃包 ZIP。");return}
   if(!window.chrome?.webview?.postMessageWithAdditionalObjects){void open();return}
   void open(files[0]);
 });
 return {open,inspectCrash,nameBackup,repairAutoBackup};
};
})();
