// Studio features share the launcher's modal, navigation and serialized local service.
window.ClubStudio = function (ops) {
  "use strict";
  const {api, main, modal, esc, icon, title, notify, render, played, date, engineName,
    names, extensions, disabled, confirm, setBusy, openTarget, launch} = ops;
  const body = modal.querySelector("#modal-body");
  const parts = {graphics:"画质设置", keyboard:"键鼠映射", mods:"扩展组合", route:"地图路线"};
  const close = '<button class="button" data-action="dismiss">关闭</button>';
  let profile, careerTab = "summary";
  const pick = (label, action, kind="button", glyph="", attrs="") =>
    `<button type="button" class="${kind}" data-studio="${action}" ${attrs}>${glyph?icon(glyph):""}<span>${esc(label)}</span></button>`;
  const heading = (text, actions="") => `<header class="studio-head"><h2>${esc(text)}</h2><div class="row-actions">${actions}</div></header>`;
  const format = n => n==null ? "—" : Number(n).toFixed(1);
  const chip = text => `<span class="studio-chip">${esc(text)}</span>`;
  const text = (selector, message) => {const target=body.querySelector(selector); if (target) target.textContent=message};
  const report = error => notify(error.message || "操作中断，请重试。", true);
  const labelMod = id => (extensions[id] || id).split(" · ")[0];
  const localKey = d => [d.getFullYear(), String(d.getMonth()+1).padStart(2,"0"), String(d.getDate()).padStart(2,"0")].join("-");
  const active = () => main.dataset.page;

  function popup(html, kind="") {
    if (modal.open) return false;
    body.innerHTML = `<section class="studio-modal ${kind}">${html}</section>`;
    modal.showModal();
    return true;
  }

  async function guarded(job) {
    if (disabled()) return;
    setBusy(true);
    try {return await job()}
    finally {setBusy(false)}
  }

  function daylight() {
    const hour = new Date().getHours();
    document.body.dataset.sun = hour<6 || hour>=20 ? "night" : hour<10 ? "morning" : hour<17 ? "day" : "sunset";
  }
  daylight();
  setInterval(()=>{if(!document.hidden)daylight()},60000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)daylight()});

  async function search() {
    if (disabled() || !popup(`<label class="query-line">${icon("magnifying-glass")}
      <input autofocus type="search" autocomplete="off" role="combobox" aria-controls="clubMatches" aria-expanded="true"
       aria-autocomplete="list" aria-label="全局搜索" placeholder="搜功能、画质设置、键位或扩展…"><kbd>Esc</kbd></label>
      <div class="query-results" id="clubMatches" role="listbox" aria-label="搜索结果"></div>`,"search-popup")) return;
    const input=body.querySelector("input"), results=body.querySelector(".query-results");
    const items=Object.entries(names).map(([page,name])=>({name,page,kind:"前往",keywords:page}));
    items.push({name:"下载中心",page:"downloads",kind:"打开",keywords:"速度 暂停 继续 重试"},
      {name:"组件更新",page:"components/engine",kind:"管理",keywords:"更新内核 LARP VODKA"},
      {name:"更新记录",page:"about/history",kind:"关于与更新",keywords:"更新日志 改动 新版本 更新手记"},
      {name:"我的备份",page:"saves/backups",kind:"本地存档",keywords:"自动备份 进度 还原 找回 恢复 置顶 导入存档 导出存档"},
      {name:"崩溃日志",page:"logs",kind:"检测与诊断",keywords:"闪退 卡死 黑屏 无响应 崩溃报告 分析崩溃包 ZIP 分析日志 crash 反馈"},
      {name:"工程车",page:"keys/work",kind:"键鼠图",keywords:"挖掘机 挖机 作业车 伸缩 绳索 支臂 吊臂 抬臂 降臂 起重机"},
      {name:"钓鱼",page:"keys/fishing",kind:"键鼠图",keywords:"鱼竿 鱼杆 收线 抛竿 转圈 摇杆"},
      {name:"导入和导出画质配置",page:"graphics",kind:"画质与性能",keywords:"配置分享 导出配置 导入配置 显卡"},
      {name:"实测帧率与插帧统计",page:"performance",kind:"检测与诊断",keywords:"fps 原始帧 生成帧 卡顿 性能曲线"},
      {name:"清理编译缓存",page:"cache",kind:"前往",keywords:"自定义目录 迁移 缓存"},
      {name:"项目源码",page:"support",kind:"打开",keywords:"迟迟 开源 GitHub GPL"});
    for (const h of ops.hotkeys()) items.push({name:h.label+" · "+h.key,page:"home",kind:"游戏内快捷键",keywords:"热键 "+h.key});
    for (const [id,name] of Object.entries(extensions))
      items.push({name,page:"trainer/"+id,kind:"扩展",keywords:id});
    items.push(...window.ClubCenter.tools());
    let matches=[], index=0;
    const normalize=value=>String(value??"").normalize("NFKC").toLowerCase().replace(/[-_·\s]+/g,"");
    function paint(keepSelection=false) {
      const previous=keepSelection?matches[index]:null;
      const q=input.value.trim().split(/\s+/).map(normalize).filter(Boolean);
      for(const item of items){
        if(!item.searchText){
          item.title=normalize(item.name);
          item.searchText=[item.title,normalize(item.keywords),normalize(item.kind)].join(" ");
        }
      }
      const rank=item=>item.title===q[0]?3:q[0]&&window.ClubCenter.match(item.title,q[0])?2:item.title.includes(q[0])?1:0;
      matches=(q.length?items.filter(item=>q.every(t=>window.ClubCenter.match(item.searchText,t))).sort((a,b)=>rank(b)-rank(a)):items).slice(0,40);
      index=Math.max(0,matches.indexOf(previous));
      results.innerHTML=matches.map((item,i)=>`<button tabindex="-1" role="option" id="match-${i}" data-match="${i}" aria-selected="${i===index}">
        <span>${esc(item.name)}</span><small>${esc(item.kind)}</small></button>`).join("") || '<p class="empty">没有找到，试试其他关键词</p>';
      if(matches.length)input.setAttribute("aria-activedescendant","match-"+index);
      else input.removeAttribute("aria-activedescendant");
      if(index)results.children[index].scrollIntoView({block:"nearest"});
      else results.scrollTop=0;
    }
    async function choose(i) {
      const item=matches[i];
      if (!item) return;
      modal.close();
      if(item.page.startsWith("tool/")) return window.ClubCenter.open(item.page.slice(5));
      if(item.page==="downloads") return ops.downloads();
      if(item.page==="support") return ops.support();
      await openTarget(item);
    }
    input.oninput=()=>paint();
    input.onkeydown=e=>{
      if(e.isComposing || !matches.length)return;
      if(e.key==="Enter"){e.preventDefault();void choose(index).catch(report);return}
      if(!["ArrowDown","ArrowUp"].includes(e.key))return;
      e.preventDefault();
      results.children[index].setAttribute("aria-selected",false);
      index=(index+(e.key==="ArrowDown"?1:-1)+matches.length)%matches.length;
      results.children[index].setAttribute("aria-selected",true);
      input.setAttribute("aria-activedescendant","match-"+index);
      results.children[index].scrollIntoView({block:"nearest"});
    };
    results.onclick=e=>{const b=e.target.closest("[data-match]");if(b)void choose(+b.dataset.match).catch(report)};
    paint();input.focus();
    const [graphics,keyboard,mods]=await Promise.allSettled([api("graphics"),api("keyboard"),api("mods")]);
    if(graphics.value?.native14&&graphics.value.engine==="larp"&&graphics.value.variant==="nvidia")
      items.push({name:"NVIDIA 着色器堆",page:"graphics",field:{key:"shader_heap",group:"显存"},kind:"驱动设置",keywords:"Shader Heap 显卡闪退 512 1024 2048 0x887A0005"});
    if(graphics.value?.engine==="larp"&&graphics.value.variant==="nvidia")
      items.push({name:"显卡兼容",page:"graphics",preset:"gpuSafe",kind:"画质预设",keywords:"卡死 无响应 显卡队列等待超时 卡住 关闭插帧 Streamline"});
    if(!input.isConnected||!modal.open)return;
    if(graphics.value?.engine==="larp"&&graphics.value.presetsAvailable!==false)
      items.push({name:"8 GB 显存优化",page:"graphics",preset:"vram8",kind:"画质预设",keywords:"8G 爆显存 显存不足 显存超预算 低显存 4060"});
    for(const field of graphics.value?.fields||[])
      items.push({name:field.label,page:"graphics",field,kind:field.group||"画质",keywords:[field.key,field.key==="tv_compat"?"电视绿屏":"",...(field.options||[]).map(o=>o.label)].join(" ")});
    for(const s of keyboard.value?.scenes||[]){
      for(const b of s.bindings){
        const label=window.ClubKeymap.labelFor(s.id,b);
        items.push({name:label+" · "+(b.value||"未绑定"),page:"keys",scene:s.id,query:label,action:b.key,kind:s.label+"键位",keywords:b.key+" "+b.label});
      }
    }
    for(const m of [...(mods.value?.items||[]),...(mods.value?.unavailableItems||[])]){
      const item=items.find(v=>v.page==="trainer/"+m.id);
      if(item){
        item.keywords+=" "+[m.name,m.description,...(m.shortcuts||[])].join(" ");
        delete item.searchText;
      }
      else items.push({name:m.name,page:"trainer/"+m.id,kind:"扩展",keywords:m.id});
    }
    paint(index>0);
  }

  function options(keys, selected=keys) {
    return keys.map(key=>`<label class="plan-check"><input type="checkbox" value="${key}" ${selected.includes(key)?"checked":""}>${parts[key]}</label>`).join("");
  }
  const checked = () => [...body.querySelectorAll(".plan-check input:checked")].map(e=>e.value);

  async function tasks(state) {
    const recent=Object.fromEntries(state.saved.filter(p=>p.parts.some(k=>k!=="route")).slice(0,3).map(p=>[p.id,p.name]));
    const action=await api("window.tasks",recent);
    if(action) await quick(action);
  }

  async function quick(action) {
    if (modal.open||disabled()||ops.dirty()) {notify("请先完成当前操作。");return}
    if (action==="map") {await api("window.map");return}
    if (["play","safe","compat"].includes(action)) {
      await launch({play:"launch",safe:"launchSafe",compat:"launchCompatible"}[action]);
      return;
    }
    const state=await api("plans");
    const entry=state.saved.find(p=>p.id===action);
    if(!entry)return notify("该方案已移除。");
    const result=await guarded(()=>api("applyPlan",{engine:state.engine,id:entry.id,parts:entry.parts}));
    if(result)await launch("launch");
  }

  function inspect(plan, current) {
    const graphicsOnly=plan.parts.length===1&&plan.parts[0]==="graphics";
    const {settings,enabled,disabled:off}=plan;
    const lines=[
      settings.resolution && "分辨率 "+settings.resolution,
      settings.frame_rate && "帧率上限 "+settings.frame_rate,
      settings.frame_generation && "帧生成 "+(settings.frame_generation==="off"?"关闭":settings.frame_generation)
    ].filter(Boolean);
    const different=plan.engine!==current.engine||plan.variant!==current.variant;
    popup(`<div data-plan="${plan.id}" data-engine-id="${esc(current.engine)}"><h2>${esc(plan.name)}</h2>
      <p class="help" data-engine>${different?"应用时需切换至 ":""}${esc(engineName(plan.engine)+(plan.versions?.engine?" "+plan.versions.engine:""))} · ${esc(plan.variant.toUpperCase())}</p>
      <div class="plan-checks" ${graphicsOnly?"hidden":""}>${options(plan.parts)}</div>
      <div class="plan-details"></div>
      <div class="plan-diffs"></div>
      <div data-plan-mods>
      ${enabled.length?`<p class="help">开启　${esc(enabled.map(k=>labelMod(k)+(plan.versions?.[k]?" "+plan.versions[k]:"")).join("、"))}</p>`:""}
      ${off.length?`<p class="help">关闭　${esc(off.map(labelMod).join("、"))}</p>`:""}<div data-missing></div></div>
      <p role="alert"></p><div class="row-actions">${close}${pick(graphicsOnly?"应用画质配置":"应用选中项","apply","primary","check")}</div></div>`);
    const diff=body.querySelector(".plan-diffs");
    function updatePreview() {
      const selected=checked();
      body.querySelector("[data-engine]").hidden=!selected.some(key=>key!=="route");
      diff.hidden=!selected.includes("graphics");
      body.querySelector("[data-plan-mods]").hidden=!selected.includes("mods");
      const details=selected.includes("graphics")?[...lines]:[];
      if (selected.includes("mods")&&plan.xess) {
        const profile={auto:"自动",stable:"低负载",quality:"画质优先"}[plan.xess.profile];
        details.push("XeSS-CUDA "+plan.xess.multiplier+" · "+profile);
      }
      if (selected.includes("keyboard")) details.push(plan.keys+" 项键鼠配置");
      if (selected.includes("route")) details.push(plan.route+" 站地图路线");
      body.querySelector(".plan-details").innerHTML=details.map(chip).join("");
      body.querySelector("[data-studio=apply]").disabled=!selected.length;
    }
    body.querySelector(".plan-checks").addEventListener("change",updatePreview);
    updatePreview();
    if(!different&&enabled.length)void api("mods").then(view=>{
      if(!diff.isConnected)return;
      const items=view.items.filter(Boolean);
      const missing=enabled.filter(id=>{
        const item=items.find(row=>row.id===id);
        return !item||(!item.enabled&&(!item.installed&&!item.bundled&&!item.ready||item.canToggle===false));
      });
      if(!missing.length)return;
      body.querySelector("[data-missing]").innerHTML='<p class="help">先准备以下扩展，或取消勾选「扩展组合」。</p>'+
        missing.map(id=>pick("查看 "+labelMod(id),"prepare-mod","text-button","",`data-required="${esc(id)}"`)).join("");
    }).catch(report);
    if(plan.parts.includes("graphics")){
      if(!diff.isConnected)return;
      const changes=Object.entries(settings).filter(([k,v])=>different||current.values[k]!==v);
      diff.innerHTML=diffTable(changes,current,different)||'<p class="help">与当前画质配置一致。</p>';
    }
  }

  function diffTable(changes, view, different=false) {
    return changes.map(([key,value])=>{
      const f=view.fields.find(x=>x.key===key);
      const label=v=>f?.options?.find(o=>o.value===v)?.label??(v===true?"开启":v===false?"关闭":v||"自动");
      return `<div class="diff-row"><span>${esc(f?.label||key)}</span>
        <span>${different?"":esc(label(view.values[key]))+" → "}<strong>${esc(label(value))}</strong></span></div>`;
    }).join("");
  }
  async function exportGraphics() {
    const values=ops.graphics();
    const name=await api("graphicsFilename");
    if(await api("savePlanAs",{...values,name,graphicsOnly:true}))
      notify("已导出画质配置，可发给朋友导入。");
  }

  async function importPlan(file) {
    if(modal.open||disabled())return;
    const drop=file&&window.chrome?.webview?.postMessageWithAdditionalObjects;
    const plan=await api(drop?"dropPlan":"pickPlan",{},drop?file:undefined);
    if(!plan||modal.open||!await ops.finishEdits("预览导入的配置"))return;
    const current=await api("graphics");
    if(!modal.open)inspect(plan,current);
  }

  async function applyPlan(button) {
    const {plan:id,engineId:engine}=button.closest("[data-plan]").dataset;
    const selected=checked();
    text("[role=alert]","正在核对设置…");
    const applied=await guarded(()=>api("applyPlan",{id,parts:selected,engine}));
    if(!applied)return;
    modal.close();
    const destination=selected.length===1?{graphics:"graphics",route:"map",keyboard:"keys",mods:"trainer"}[selected[0]]:"home";
    await render(destination,true);
    notify("已应用「"+applied.name+"」");
  }

  function metric(label,value,unit="") {
    return `<div><small>${esc(label)}</small><strong>${esc(value)} <em>${esc(unit)}</em></strong></div>`;
  }

  function tuning(view) {
    const m=view.sample?.metrics||{};
    const gpu=[view.hardware,view.capacity?(view.capacity<1024?view.capacity+" MB":Math.round(view.capacity/1024)+" GB"):""].filter(Boolean).join(" · ");
    const tabs=Object.entries(view.goals).map(([id,label])=>
      pick(label,"goal","seg","",`data-goal="${id}" aria-pressed="${id===view.target}"`)).join("");
    const changes=Object.entries(view.changes);
    const interval=m.slowWindows==null?"":` · 慢帧区间 ${m.slowWindows} / ${m.timedWindows}（P95 超过 50 ms 且高于均值两倍）`;
    const when=view.sample?date(view.sample.end)+" · "+(view.sample.count??"—")+" 个采样"+(m.smoothness!=null?" · 流畅度 "+m.smoothness+" 分":"")+interval:"暂无该内核的帧率采样";
    main.innerHTML=`<div class="page studio-page tuning">
      ${title("智能调校",pick("实测帧率","history","button","chart-line")+pick("应用优化建议","optimize","primary","check"))}
      <div class="studio-pills goals">${tabs}</div>
      <section class="glass panel lab-block">${heading("最近游玩实测",`<small>${esc(engineName(view.engine))} · ${esc(gpu||"硬件信息待获取")}</small>`)}
        <div class="metrics">${metric("原始帧率",format(m.gameFps),"FPS")}
          ${metric("显示帧率",format(m.presentFps),"FPS")}
          ${metric("显存峰值",m.peakMiB==null?"—":format(m.peakMiB/1024),"GB")}
          ${metric("建议渲染上限",view.cap==="1000"?"不限":view.cap||"—",view.cap==="1000"?"":"FPS")}</div>
        <small>${esc(when)}</small>
      </section>
      <section class="glass panel lab-block adjustments">
        <div>${heading("调校建议")}${view.reasons.map(reason=>`<p>${esc(reason)}</p>`).join("")}
          <small>按原始帧率评估，下次启动生效。</small></div>
        <div class="plan-diffs">${((view.disableXess?'<div class="diff-row"><span>XeSS-CUDA</span><span>开启 → <strong>关闭</strong></span></div>':"")+diffTable(changes,{fields:view.fields,values:view.current}))||'<p>当前已是建议设置。</p>'}</div>
      </section></div>`;
  }

  async function optimize() {
    const d=ops.tuning();
    if(d.disableXess&&!await confirm("同时关闭 XeSS-CUDA？","这次调校将降低显存占用，并关闭扩展提供的帧生成。以后可在游戏扩展中重新开启。","应用并关闭","返回调校"))return;
    const saved=await guarded(()=>api("tuneApply",{goal:d.target,changes:d.changes,engine:d.engine,variant:d.variant,disableXess:d.disableXess}));
    if(saved){await render("graphics",true);notify("已保存「"+d.goals[d.target]+"」的画质设置")}
  }

  function heatmap(days) {
    const last=new Date(), start=new Date(last);
    start.setDate(last.getDate()-((last.getDay()+6)%7)-7*18);
    const cells=[];
    for (const d=new Date(start);d<=last;d.setDate(d.getDate()+1)) {
      const day=localKey(d), seconds=days[day]||0;
      const level=seconds>7200?4:seconds>=3600?3:seconds>=1200?2:seconds>0?1:0;
      cells.push(`<span data-level="${level}" title="${day} · ${played(seconds)}"></span>`);
    }
    return `<div class="heat-scroll"><div class="heat-days"><small>一</small><small>四</small><small>日</small></div>
      <div class="heatmap">${cells.join("")}</div></div>`;
  }

  function careerView(data) {
    profile=data;
    const tabs=[["summary","生涯概览"],["records","性能变化"],["album","截图相册"]];
    main.innerHTML=`<div class="page studio-page career">
      ${title("我的生涯",pick("生成海报","poster","primary","share-network"),
        '<div class="studio-pills">'+tabs.map(([id,label])=>pick(label,id,"seg","",`aria-pressed="${careerTab===id}"`)).join("")+'</div>')}
      <div class="career-content"></div></div>`;
    const win=main.querySelector(".career-content");
    if(careerTab==="records"){performanceHistory(win,data.trend);return}
    if(careerTab==="album"){void gallery(win).catch(report);return}
    const total=data.time.seconds;
    const achievements=data.achievements==null?"—":data.achievements;
    const map=data.collection;
    const most=data.modes[0]?.[1]||1;
    win.innerHTML=`<section class="glass career-banner">
        ${metric("累计游玩",Math.floor(total/3600)+" 小时 "+Math.floor(total%3600/60),"分钟")}
        ${metric("活跃天数",Object.keys(data.days).length,"天")}
        ${metric("成就解锁",achievements,"/ 55")}
        ${metric("地图收藏品",map.total?map.found:"—",map.total?"/ "+map.total:"")}</section>
      <div class="life-grid"><section class="glass panel">
        ${heading("游玩日历",'<small>近 19 周</small>')}
        ${heatmap(data.days)}
        <p class="help">累计时长沿用旧版，按天统计从可读取的游玩记录开始。</p>
      </section><section class="glass panel">
        ${heading("常用玩法",`<small>${data.sessions} 局</small>`)}
        <div class="modes">${data.modes.slice(0,4).map(([name,seconds])=>`<div><span>${esc(name)}</span><small>${played(seconds)}</small>
          <i style="--amount:${(seconds/most*100).toFixed(1)}%"></i></div>`).join("")||'<p class="help">开始游戏后，记录方案和游玩时长。</p>'}</div>
      </section></div>
      <div class="studio-footer"><span>${data.time.recent?"最近游玩 "+date(data.time.recent):"暂无游玩记录"}</span>
        <div class="row-actions">${data.achievements==null?pick("查看成就扩展","tracker","text-button"):""}${pick("打开地图","map","text-button","map-pin")}</div>
      </div>`;
  }

  function performanceHistory(win,rows) {
    const max=Math.max(1,...rows.flatMap(r=>[r.gameFps||0,r.presentFps||0]));
    win.innerHTML=`<section class="glass panel record-panel">
      ${heading("近期性能 · 日志取末 60 秒",pick("详细记录","history","text-button"))}
      <div class="career-trend"></div>
      <div class="performance-rows"><div><b>时间 / 内核</b><b>原始 FPS</b><b>插帧后 FPS</b><b>额外生成 FPS</b><b>显存峰值</b></div>
        ${rows.map(r=>`<div><span>${date(r.end)} · ${esc(r.engine)}</span>
          <span class="bar-value" style="--amount:${Math.round((r.gameFps||0)*100/max)}%">${format(r.gameFps)}</span>
          <span class="bar-value output-fps" style="--amount:${Math.round((r.presentFps||0)*100/max)}%">${format(r.presentFps)}</span>
          <span>${r.generatedFps>0?"+":""}${format(r.generatedFps)}</span>
          <span>${r.peakMiB==null?"—":format(r.peakMiB/1024)+" GB"}</span></div>`).join("")||
          ClubSurface.empty("还没有游玩记录。完成一次游戏并产生采样后，这里会显示性能变化。",'<button type="button" class="text-button" data-page="home">前往游戏面板</button>',"chart-line")}
      </div></section>`;
    if(rows.length)ClubPerformance.trend(win.querySelector(".career-trend"),rows);
  }

  // A local IndexedDB album survives versioned EXE upgrades in the same WebView profile.
  let database, albumPage=0;
  function albumStore() {
    if(!database)database=new Promise((resolve,reject)=>{
      const req=indexedDB.open("club-screens",1);
      req.onupgradeneeded=()=>req.result.createObjectStore("photos",{keyPath:"id",autoIncrement:true});
      req.onsuccess=()=>resolve(req.result);
      req.onerror=()=>reject(req.error);
    });
    return database;
  }
  async function photoOp(action,parameter) {
    const db=await albumStore();
    return new Promise((resolve,reject)=>{
      const tx=db.transaction("photos",["add","delete"].includes(action)?"readwrite":"readonly");
      const store=tx.objectStore("photos");
      const req=parameter===undefined?store[action]():store[action](parameter);
      tx.oncomplete=()=>resolve(req.result);
      tx.onabort=()=>reject(tx.error||new Error("无法读写本机相册。"));
    });
  }
  async function addScreens(files) {
    for (const file of files) {
      if(!["image/png","image/jpeg","image/webp"].includes(file.type))throw Error("请选择 PNG、JPG 或 WebP 截图。");
      const image=await createImageBitmap(file);
      const scale=Math.min(1,2560/Math.max(image.width,image.height));
      const canvas=document.createElement("canvas");
      canvas.width=Math.max(1,Math.round(image.width*scale));canvas.height=Math.max(1,Math.round(image.height*scale));
      canvas.getContext("2d").drawImage(image,0,0,canvas.width,canvas.height);
      image.close();
      const data=canvas.toDataURL("image/jpeg",.92);
      if(data==="data:,")throw Error("图片尺寸过大，请先缩小截图。");
      await photoOp("add",{data,name:file.name,created:file.lastModified});
    }
    albumPage=0;
  }
  function chooseScreens() {
    const input=document.createElement("input");
    input.type="file";input.accept="image/jpeg,image/webp,image/png";input.multiple=true;
    input.onchange=async()=>{
      try{
        if(!input.files.length)return;
        await addScreens(input.files);
        if(active()==="career")careerView(profile);
        notify("已添加到本机相册");
      }catch(e){report(e)}
    };
    input.click();
  }
  const wallpaperKey="club-wallpaper";
  let wallpaperRequest=0;
  async function wallpaper(id) {
    const revision=++wallpaperRequest;
    const photo=id?await photoOp("get",id):null;
    const style=document.body.style;
    if(revision!==wallpaperRequest)return;
    if(!photo){
      localStorage.removeItem(wallpaperKey);
      document.body.classList.remove("photo-background");
      for(const name of ["--club-background","--photo-hue","--photo-light"])style.removeProperty(name);
      window.ClubLiquid?.wallpaper(null);
      return;
    }
    const image=new Image();
    image.src=photo.data;
    await image.decode();
    if(revision!==wallpaperRequest)return;
    const canvas=document.createElement("canvas");
    canvas.width=32;canvas.height=22;
    const context=canvas.getContext("2d");
    context.drawImage(image,0,0,32,22);
    const pixels=context.getImageData(0,0,32,22).data;
    let horizontal=0,vertical=0,light=0;
    for(let i=0;i<pixels.length;i+=4){
      const r=pixels[i],g=pixels[i+1],b=pixels[i+2];
      horizontal+=2*r-g-b;
      vertical+=Math.sqrt(3)*(g-b);
      light+=(r*.21+g*.72+b*.07)/704;
    }
    const hue=Math.hypot(horizontal,vertical)<4500?332:Math.atan2(vertical,horizontal)*180/Math.PI;
    localStorage.setItem(wallpaperKey,String(id));
    style.setProperty("--club-background",'url("'+image.src+'")');
    style.setProperty("--photo-hue",Math.round(hue)+"deg");
    style.setProperty("--photo-light",light>157?".64":".42");
    document.body.classList.add("photo-background");
    window.ClubLiquid?.wallpaper(image);
  }
  const savedWallpaper=Number(localStorage.getItem(wallpaperKey));
  if(savedWallpaper)void wallpaper(savedWallpaper).catch(()=>wallpaper(0));
  async function gallery(win) {
    const ids=(await photoOp("getAllKeys")).reverse();
    const count=innerHeight<610?3:6, pages=Math.max(1,Math.ceil(ids.length/count));
    albumPage=Math.max(0,Math.min(pages-1,albumPage));
    const photos=await Promise.all(ids.slice(albumPage*count,(albumPage+1)*count).map(id=>photoOp("get",id)));
    win.innerHTML=`<section class="glass panel">
      ${heading("本机截图 · "+ids.length,'<div class="row-actions">'+(localStorage.getItem(wallpaperKey)?pick("恢复城市背景","reset-wallpaper","text-button"):"")+pick("添加截图","add-photo","button","plus")+'</div>')}
      <div class="album-grid">${photos.filter(Boolean).map(p=>`<button data-studio="photo" data-photo="${p.id}">
        <img src="${p.data}" alt="${esc(p.name)}"><span>${esc(p.name)}</span></button>`).join("")}</div>
      ${ids.length?"":'<p class="surface-empty empty"><i class="ic i-archive-box" aria-hidden="true"></i>添加截图后，点击图片可设为首页背景或生涯海报封面。</p>'}
      ${pages>1?`<div class="row-actions">${pick("上页","photo-prev","button","",albumPage?"":"disabled")}<small>${albumPage+1} / ${pages}</small>${pick("下页","photo-next","button","",albumPage+1>=pages?"disabled":"")}</div>`:""}</section>`;
  }

  async function viewPhoto(id) {
    const photo=await photoOp("get",id);
    if(!photo)return;
    popup(`<h2>${esc(photo.name)}</h2><img class="photo-large" src="${photo.data}" alt="游戏截图">
      <div class="row-actions" data-photo="${id}">${pick("从相册移除","remove-photo","text-button")}${close}${pick("用作海报","photo-poster")}${pick("设为首页背景","wallpaper","primary","swatches")}</div>`);
  }

  async function poster(photoId) {
    const p=profile, cover=photoId?await photoOp("get",photoId):null;
    const img=new Image();
    img.src=cover?.data||"assets/club-coast.webp";
    await img.decode();
    const canvas=document.createElement("canvas");
    canvas.width=1440;canvas.height=1800;
    const ctx=canvas.getContext("2d");
    ctx.fillStyle="#191831";ctx.fillRect(0,0,1440,1800);
    const scale=Math.max(1440/img.width,1050/img.height);
    ctx.drawImage(img,(1440-img.width*scale)/2,(1050-img.height*scale)/2,img.width*scale,img.height*scale);
    const grad=ctx.createLinearGradient(0,0,0,1060);
    grad.addColorStop(0,"#17142b77");grad.addColorStop(.48,"#29153b00");grad.addColorStop(.99,"#191831");
    ctx.fillStyle=grad;ctx.fillRect(0,0,1440,1060);
    const write=(value,x,y,size,color="#fff",weight=600,width=1250)=>{
      ctx.font=weight+" "+size+"px Geist, Microsoft YaHei, sans-serif";
      ctx.fillStyle=color;ctx.fillText(String(value),x,y,width);
    };
    write("GTA 6 Club",84,134,68);write(localKey(new Date()),1080,129,35);
    write("我的游戏生涯",84,875,100);
    write("累计游玩",90,1008,44,"#ffc49e");
    write(played(p.time.seconds),86,1152,114);
    const blocks=[["活跃天数",Object.keys(p.days).length+" 天"],["成就解锁",p.achievements==null?"—":p.achievements+" / 55"],
      ["地图收藏品",p.collection.total?p.collection.found+" / "+p.collection.total:"—"]];
    blocks.forEach(([k,v],i)=>{write(k,90+i*432,1330,39,"#d3c7e5");write(v,90+i*432,1428,72,"#ffb197")});
    ctx.fillStyle="#ffffff33";ctx.fillRect(90,1530,1260,2);
    write("GTA 6 Club   /   迟迟制作",90,1668,44,"#9cf4e5");
    let quality=.91;
    let jpg=canvas.toDataURL("image/jpeg",quality);
    while(jpg.length>2100000&&quality>.55){
      quality-=.08;
      jpg=canvas.toDataURL("image/jpeg",quality);
    }
    if(jpg.length>2100000)throw Error("海报文件过大，请换一张截图。");
    popup(`<h2>生涯海报</h2><img class="photo-large" alt="生涯海报预览" src="${jpg}">
      <div class="row-actions">${close}${pick("保存图片","save-poster","primary","floppy-disk")}</div>`);
  }

  function modDetails(id) {
    const item=ops.mod(id);
    if(!item)return;
    popup(`<h2>${esc(extensions[id]||item.name)}</h2>
      <p class="help">${esc(item.description)}</p>
      ${item.guide?'<p class="help">'+esc(item.guide)+'</p>':""}
      <div class="plan-details">${chip(item.available===false?"暂不兼容":"适配当前内核")}${(item.shortcuts||[]).map(chip).join("")}</div>
      <div class="row-actions">${close}</div>`);
  }

  async function event(button) {
    const action=button.dataset.studio;
    const mod=button.closest("[data-extension]")?.dataset.extension;
    const photo=Number(button.closest("[data-photo]")?.dataset.photo);
    switch(action){
      case "search":return search();
      case "history":return render("performance");
      case "prepare-mod":
        modal.close();
        return openTarget({page:"trainer/"+button.dataset.required});
      case "goal":return ops.goal(button.dataset.goal);
      case "optimize":return optimize();
      case "summary":case "records":case "album":
        careerTab=action;return careerView(profile);
      case "tracker":return openTarget({page:"trainer/vicetrack"});
      case "map":return render("map");
      case "poster":return poster();
      case "photo":return viewPhoto(photo);
      case "photo-poster":modal.close();return poster(photo);
      case "add-photo":return chooseScreens();
      case "wallpaper":
        await wallpaper(photo);
        modal.close();
        await render("home",true);
        notify("已根据截图调整首页配色");
        return;
      case "reset-wallpaper":
        await wallpaper(0);
        return careerView(profile);
      case "photo-prev":case "photo-next":
        albumPage+=action==="photo-next"?1:-1;return careerView(profile);
      case "remove-photo":
        modal.close();
        if(await confirm("从相册移除这张截图？","仅移除 Club 保存的副本。","移除")){
          await photoOp("delete",photo);
          if(Number(localStorage.getItem(wallpaperKey))===photo)await wallpaper(0);
          if(active()==="career")careerView(profile);
        }
        return;
      case "save-poster":{
        const jpeg=body.querySelector("img").src.split(",")[1];
        if(await api("savePoster",{jpeg})){modal.close();notify("生涯海报已保存")}
        return;
      }
      case "mod-details":return modDetails(mod);
      case "export":return guarded(exportGraphics);
      case "import":return importPlan();
      case "apply":return applyPlan(button);
    }
  }
  document.addEventListener("click",async e=>{
    const b=e.target.closest("button[data-studio]");
    if(!b||b.disabled||disabled())return;
    b.disabled=true;
    try{await event(b)}
    catch(err){
      if(modal.open&&body.querySelector("[role=alert]"))text("[role=alert]",err.message);
      else report(err);
    }finally{
      b.disabled=false;
    }
  });
  document.addEventListener("keydown",e=>{
    if(e.ctrlKey&&!e.altKey&&!e.isComposing&&!modal.open&&e.code==="KeyK"){
      e.preventDefault();
      if(!e.repeat)void search().catch(report);
    }
  },true);
  window.addEventListener("importClubPlan",e=>void importPlan(e.detail).catch(report));
  return {careerView,tuning,quick,
    start:()=>api("plans").then(tasks).catch(report)};
};
