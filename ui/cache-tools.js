(() => {
  "use strict";
  const sessions=new WeakMap();
  const esc=n=>String(n??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const size=n=>{let v=Number(n)||0,i=0;while(v>=1024&&i<4){v/=1024;i++}return v.toLocaleString("zh-CN",{maximumFractionDigits:1})+" "+["B","KB","MB","GB","TB"][i]};
  const labels={queued:"等待开始",scanning:"扫描",copying:"复制并校验",verifying:"校验副本",switching:"切换目录",completed:"已完成",failed:"失败",cancelled:"已取消",interrupted:"上次迁移中断"};
  const icon=n=>'<i class="ic i-'+n+'" aria-hidden="true"></i>';
  const button=(action,label,glyph,disabled=false,attr="")=>'<button type="button" class="button" data-ct="'+action+'" '+attr+(disabled?" disabled":"")+'>'+icon(glyph)+' '+esc(label)+'</button>';
  const when=v=>{const d=new Date(v);return Number.isFinite(+d)?d.toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hour12:false}):""};
  const pathLine=(label,path)=>path?'<div><dt>'+esc(label)+'</dt><dd class="cache-path" title="'+esc(path)+'">'+esc(path)+'</dd></div>':"";
  function measured(use){
    if(!use)return ["下一次运行后，可查看内核记录的缓存使用情况。"];
    const lines=[];
    const pipeline=[["pipelinesLoaded","从缓存载入"],["pipelinesSkipped","跳过构建"],["pipelinesNew","新建"]]
      .filter(([key])=>Number.isFinite(use[key])).map(([key,label])=>label+" "+use[key].toLocaleString("zh-CN"));
    if(pipeline.length)lines.push("管线 · "+pipeline.join("，"));
    if(Number.isFinite(use.shaderHits)&&Number.isFinite(use.shaderNew))
      lines.push("着色器 · 命中 "+use.shaderHits.toLocaleString("zh-CN")+"，新编 "+use.shaderNew.toLocaleString("zh-CN"));
    if(Number.isFinite(use.libraryBytes))lines.push("内核已载入 "+size(use.libraryBytes)+" 管线库。");
    if(!pipeline.length&&Number.isFinite(use.indexEntries))lines.push("内核已读入 "+use.indexEntries.toLocaleString("zh-CN")+" 条管线索引。");
    if(!lines.length)lines.push("这份日志没有记录缓存命中数。");
    return lines;
  }
  function mount(container,initial,ops){
    sessions.get(container)?.();
    const host=document.createElement("div");host.className="cache-tools";container.replaceChildren(host);
    let state=initial, waiting=false, polling=false,timer,notice="";
    function dispose(){clearInterval(timer)}
    sessions.set(container,dispose);
    const head=container.previousElementSibling;
    const change=head.querySelector("[data-cache-change]");
    const clear=head.querySelector("[data-cache-clear]");
    change.onclick=()=>run("move");
    clear.onclick=()=>run("clear");
    let summary=container.cacheSummary||{};
    let runtime=container.runtimeInfo||{};
    let tab=state.running?"location":mount.lastTab||"overview";
    function paint(){
      const {tabs,paged,keepFocus}=window.ClubTools,restore=keepFocus(host);
      const locked=waiting||state.gameRunning||state.running||runtime.precompile?.running===true;
      const backups=state.backups||[], migration=state.migration||{};
      const choices=[["overview","编译状态"],["usage","占用明细"],["location","位置与诊断"]];
      if(state.canRebuild!==false)choices.push(["repair","修复缓存"]);
      choices.push(["backups","备份 · "+backups.length]);
      if(!choices.some(([id])=>id===tab))tab="overview";
      change.disabled=clear.disabled=locked;
      change.textContent=state.running?"正在迁移":"更改目录";
      head.querySelector("[data-cache-free]").textContent=state.disk?" · 所在盘可用 "+size(state.disk.free):"";
      container.parentElement.querySelector("[data-cache-open]").hidden=!summary.count;
      let content="";
      if(tab==="overview"){
        const last=state.lastUse,stamp=last?.modified?when(last.modified):"";
        const detail=last&&last.kind!=="precompile"?measured(last):[];
        content='<div class="cache-section"><h3>游玩时自动编译</h3><p>首次进入游戏或更新后，准备画面可能需要一点时间。下次会自动沿用已有缓存。</p></div>'+
          (detail.length?'<div class="cache-section"><h3>上次游玩'+(stamp?' <small>'+esc(stamp)+'</small>':"")+'</h3>'+detail.map(line=>'<p>'+esc(line)+'</p>').join("")+'</div>':"");
      }else if(tab==="location"){
        const total=migration.totalBytes||0,work=(migration.copiedBytes||0)+(migration.verifiedBytes||0);
        const progress=total>0?Math.min(100,Math.max(0,work/(2*total)*100)):null;
        const stats=[];
        if(total){
          if(state.running)stats.push("已复制 "+size(migration.copiedBytes));
          stats.push("已校验 "+size(migration.verifiedBytes)+" / "+size(total));
        }
        if(migration.releasedBytes)stats.push("已清理原缓存 "+size(migration.releasedBytes));
        const outcome=!migration.state||migration.state==="idle"?"":'<div class="badge-note cache-result" role="status">'+
          '<div><b>'+esc(labels[migration.state]||migration.state)+'</b>　'+esc(migration.detail||"")+'</div>'+
          (stats.length?'<div>'+esc(stats.join(" · "))+'</div>':'')+
          (state.running?'<progress aria-label="迁移进度" max="100" '+(progress==null?'':'value="'+progress+'"')+'></progress>':'')+
          (state.running&&migration.target?'<div class="cache-path" title="'+esc(migration.target)+'">'+esc(migration.target)+'</div>':'')+'</div>';
        content='<dl class="cache-paths">'+pathLine("缓存根目录",state.source)+pathLine("当前内核缓存",summary.path||state.activeRoot)+pathLine("实际管线目录",state.pipeline||summary.pipeline||runtime.precompile?.path)+'</dl>'+
          '<div class="row-actions cache-actions">'+(state.running?button("cancel","取消迁移","x",waiting||migration.state==="switching"):
            state.defaultRoot&&state.source!==state.defaultRoot?button("reset","恢复默认目录","arrow-clockwise",locked):"")+
          button("copy","复制诊断","copy")+'</div>'+outcome;
      }else if(tab==="repair"){
        content='<p class="help">更新驱动后遇到画面异常，可备份并重建相应缓存。下次游玩会重新编译。</p>'+
          '<div class="list-line"><span><b>显卡驱动缓存</b><small>'+esc(state.driverGroups??0)+' 组</small></span>'+button("clean","备份并重建","archive-box",locked||(!state.driverGroups&&!state.quarantinePending))+'</div>'+
          '<div class="list-line"><span><b>游戏图形缓存</b><small>'+esc(state.shaderGroups??0)+' 组</small></span>'+button("cleanShaders","备份并重建","archive-box",locked||(!state.shaderGroups&&!state.quarantinePending))+'</div>';
      }else content='<div data-cache-rows></div>';
      host.innerHTML='<section class="glass panel local-panel">'+tabs("cache",choices,tab)+'<div data-tab-content>'+content+'</div>'+
        (notice?'<p class="help" role="status">'+esc(notice)+'</p>':'')+'</section>';
      if(tab==="usage")paged(host.querySelector("[data-cache-rows]"),"cache-details-"+(runtime.engine||"larp"),(summary.categories||[]).filter(x=>x.count),x=>
        '<div class="list-line"><span><b>'+esc(x.name)+'</b><small>'+esc(x.count)+' 个文件</small></span><b>'+size(x.bytes)+'</b></div>',{rows:55,empty:"当前还没有编译缓存。"});
      if(tab==="backups")paged(host.querySelector("[data-cache-rows]"),"cache-backs-"+(runtime.engine||"larp"),backups,q=>
        '<div class="list-line"><span><b>'+esc(when(q.created))+' · '+(q.kind==="shaders"?"游戏图形缓存":"显卡驱动缓存")+'</b><small>'+size(q.bytes)+'</small></span><div class="row-actions">'+
        button("restore","还原","clock-counter-clockwise",locked||!q.current||q.state==="purging",'data-id="'+esc(q.id)+'" title="'+esc(q.current?"还原这份缓存":"这份备份属于其他缓存位置")+'"')+
        button("purge","永久删除","minus",locked||!q.purgeable,'data-id="'+esc(q.id)+'"')+'</div></div>',{rows:56,empty:"重建缓存后，备份会出现在这里。"});
      restore();
    }
    container.updateCompileProgress=next=>{
      const changed=JSON.stringify(next?.precompile)!==JSON.stringify(runtime.precompile)||next?.running!==state.gameRunning;
      runtime=next||{};
      state.gameRunning=!!runtime.running;
      if(changed&&host.isConnected)paint();
    };
    async function refreshTotals(updated){
      const info=updated||await ops.summary();
      if(!host.isConnected)return;
      summary=container.cacheSummary=info;
      head.querySelector("[data-cache-size]").textContent=size(info.compiledBytes);
      head.querySelector("[data-cache-count]").textContent=String(info.compiledCount);
      const root=head.querySelector("[data-cache-root]");root.textContent=info.path||"";root.title=info.path||"";
    }
    async function clearCompiled(){
      clear.textContent="正在统计…";
      const detail=await ops.previewClear();
      if(!host.isConnected)return;
      if(!detail.files){
        notice="当前内核没有可清理的编译缓存。";
        return;
      }
      const prompt=[
        "将永久删除 "+detail.files.toLocaleString("zh-CN")+" 个着色器和管线文件，预计释放 "+size(detail.bytes)+"。",
        "缓存目录  "+detail.path,
        "管线目录  "+detail.pipeline,
        "下次游玩会重新编译，进入新场景时可能卡顿。存档和缓存备份会保留。"
      ].join("\n");
      clear.textContent="等待确认";
      if(!await ops.confirm("清理 "+(runtime.engineName||detail.engine)+" 编译缓存？",prompt,"确认清理"))return;
      clear.textContent="正在清理…";
      const result=await ops.clearCompiled(detail.proof);
      notice="已清理 "+result.removed.toLocaleString("zh-CN")+" 个文件，释放约 "+size(result.released)+"。";
      if(result.skipped)notice+="另有 "+result.skipped+" 个文件已变化或被占用，已跳过。";
      if(!host.isConnected)ops.notify(notice);
      await refreshTotals(result.summary);
      [state,runtime]=await Promise.all([ops.refresh(),ops.runtime()]);
    }
    function diagnosticText(){
      const last=state.lastUse;
      return [String(runtime.engineName||"LARP")+" "+(runtime.coreVersion||""),"当前缓存 "+(summary.path||state.activeRoot||""),
        "实际管线目录 "+(state.pipeline||summary.pipeline||runtime.precompile?.path||""),"已发现 "+size(summary.bytes)+"（"+(summary.count||0)+" 个文件）",
        last?"内核记录 "+last.log:"内核记录",...measured(last)].join("\n");
    }
    async function run(action,id){
      if(waiting)return;
      if(action==="clean"&&!await ops.confirm("重建显卡驱动缓存？","Club 会先把当前缓存移至同一磁盘备份。下次游戏会重新生成所需文件。","备份并重建"))return;
      if(action==="cleanShaders"&&!await ops.confirm("重建游戏图形缓存？","将先备份已有缓存。下次游戏会重新生成所需文件，进入新场景时可能暂时卡顿。","备份并重建"))return;
      if(action==="restore"&&!await ops.confirm("还原缓存？","将所选备份移回原缓存目录。","还原"))return;
      waiting=true;notice="";paint();
      try{
        let result;
        if(action==="clear"){await clearCompiled();return}
        if(action==="copy"){await ops.copy(diagnosticText());notice="诊断信息已复制。";return}
        if(action==="purge"){
          const detail=await ops.previewPurge(id);
          if(!await ops.confirm("永久删除这份缓存备份？","将永久移除 "+detail.files+" 个文件，释放约 "+size(detail.bytes)+"。此操作无法撤销。","永久删除"))return;
          result=await ops.purge(id,detail.proof);
        }else if(action==="move"||action==="reset"){
          result=await ops.pick(state,action==="reset");
          if(result)tab=mount.lastTab="location";
        }else result=action==="restore"?await ops.restore(id):await ops[action]();
        if(result)state={...state,...result};
        if(result&&!state.running)await refreshTotals();
        if(result&&action==="clean")notice="已备份驱动缓存。下次游戏会重新生成所需文件。";
        if(result&&action==="restore")notice="所选缓存已还原。";
        if(result&&action==="cleanShaders")notice="已备份图形缓存。下次游戏会重新生成所需文件。";
        if(result&&action==="purge")notice="缓存备份已永久删除。";
      }catch(e){notice=e?.message||"操作未完成。";ops.notify(notice,true)}
      finally{
        if(action==="clear")clear.textContent="清理编译缓存";
        waiting=false;
        if(host.isConnected)paint();
      }
    }
    host.addEventListener("click",e=>{
      const tabButton=e.target.closest("[data-local-tab]");
      if(tabButton){window.ClubTools.switchTab(host,tabButton,()=>{tab=mount.lastTab=tabButton.dataset.localTab;paint()},"[data-tab-content]");return}
      const b=e.target.closest("button[data-ct]");if(b&&!b.disabled)run(b.dataset.ct,b.dataset.id);
    });
    paint();
    timer=setInterval(async()=>{
      if(!host.isConnected){dispose();return}
      if(waiting||polling||!state.running||document.hidden)return;
      polling=true;
      try{
        const next=await ops.refresh();
        if(!host.isConnected||waiting)return;
        state=next;
        if(!state.running)await refreshTotals();
        if(host.isConnected)paint();
      }catch(e){notice=e?.message||"无法读取缓存进度。";if(host.isConnected)paint()}finally{polling=false}
    },850);
  }
  window.ClubCacheTools=Object.freeze({mount,updateRuntime:(container,runtime)=>container?.updateCompileProgress?.(runtime)});
})();

