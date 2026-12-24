// View transitions and the handoff between Club and the native game window.
window.ClubExperience = function (ops) {
  "use strict";
  const {main, modal, api, esc, icon, act, lessMotion, windowCommand, render, notify, names} = ops;
  const body = modal.querySelector("#modal-body");
  const ease = "cubic-bezier(.18,.81,.22,1)";
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  let lit, frame, x, y, returnCard, pendingExit;
  let screen, launch, gallery;
  const coverPreference = "cover-home";
  // The horizontal crop is chosen for the title area on narrower windows.
  const posters = [
    ["vi-beach.jpg",   "海滩", 50],
    ["vi-rooftop.jpg", "天台", 50],
    ["vi-sunset.jpg",  "夕阳", 18],
    ["vi-dusk.jpg",    "暮色", 44],
    ["vi-dock.jpg",    "码头",  6],
    ["vi-neon.jpg",    "霓虹", 41],
    ["vi-bay.jpg",     "海湾", 20],
    ["vi-mural.jpg",   "街头", 33]
  ];
  const posterInterval = 5000;
  let finishedPid, gamePid, deferredRefresh = false, refreshing = false;

  function clearLight() {
    if (!lit) return;
    lit.querySelector(":scope > club-lens")?.light?.();
    lit.classList.remove("glass-lit");
    lit.style.removeProperty("--light-x");
    lit.style.removeProperty("--light-y");
    lit = null;
  }
  document.addEventListener("pointermove", event => {
    if (document.hidden || document.body.classList.contains("club-running") || lessMotion() || event.pointerType === "touch") return;
    x = event.clientX;
    y = event.clientY;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const nearest = document.elementFromPoint(x, y)?.closest(
        ".dashboard-tool,.nav-item,.glass,.primary,.button,.play,.module-row,.diagnostic-route,.plan-card,.seg,.glass-options button");
      if (lit !== nearest) clearLight();
      if (!nearest || nearest.disabled || document.hidden) return;
      lit = nearest;
      const bounds = lit.getBoundingClientRect();
      const dx=(x-bounds.left)*lit.offsetWidth/bounds.width,dy=(y-bounds.top)*lit.offsetHeight/bounds.height;
      lit.querySelector(":scope > club-lens")?.light?.(dx,dy);
      lit.style.setProperty("--light-x", Math.round(dx) + "px");
      lit.style.setProperty("--light-y", Math.round(dy) + "px");
      lit.classList.add("glass-lit");
    });
  }, {passive:true});
  document.documentElement.addEventListener("pointerleave", clearLight);

  let trigger;
  document.addEventListener("click",e=>{
    const control=e.target.closest("button,label,[role=button]");
    trigger=control?{box:control.getBoundingClientRect(),time:performance.now()}:null;
  },true);
  new MutationObserver(()=>{
    if(!modal.open)return;
    modal.style.transformOrigin="";
    if(!trigger||performance.now()-trigger.time>800||lessMotion())return;
    const {box}=trigger,rect=modal.getBoundingClientRect();
    const x=Math.min(rect.width,Math.max(0,box.left+box.width/2-rect.left));
    const y=Math.min(rect.height,Math.max(0,box.top+box.height/2-rect.top));
    const z=ClubSurface.zoom();
    modal.style.transformOrigin=x/z+"px "+y/z+"px";
  }).observe(modal,{attributes:true,attributeFilter:["open"]});

  function origin(page, next, source) {
    ClubSurface.interrupt();
    clearLight();
    if (lessMotion()) return null;
    if (source?.matches(".dashboard-tool,.diagnostic-route")) {
      returnCard = {page, next, rect:source.getBoundingClientRect()};
      return {rect:returnCard.rect};
    }
    const reverse = returnCard?.page === next && returnCard.next === page;
    const from = reverse ? {rect:returnCard.rect, reverse:true, previous:page} : null;
    returnCard = null;
    return from;
  }
  const reveal=ClubSurface.reveal.bind(null,main);
  function shortcuts(keys) {
    const list = screen?.querySelector(".launch-keys");
    if (!list) return;
    list.innerHTML = keys.map(k => `<span><kbd>${esc(k.key)}</kbd>${esc(k.label)}</span>`).join("");
  }
  function stage(step) {
    if (!launch) return;
    const progress = screen.querySelector("progress");
    const percent = Number.isFinite(step.percent) ? Math.min(100, Math.max(0,step.percent)) : null;
    if (percent === null) progress.removeAttribute("value");
    else progress.value = percent;
    const meter = percent === null ? "" : " · " + Math.round(percent) + "%";
    screen.querySelector(".launch-progress p").textContent = (step.phase || "正在准备本局设置") + meter;
    const count = step.total ? step.completed + " / " + step.total + " " + step.unit : "";
    const mark=[step.phase,step.completed,percent].join("|");
    if(launch.mark!==mark){launch.mark=mark;launch.progressAt=Date.now()}
    const stalled=Date.now()-launch.progressAt>45000;
    screen.querySelector(".launch-count").textContent = step.hint || count || (stalled?"还在等待响应，可以查看排查建议。":"");
    screen.querySelector(".launch-help").hidden=!stalled||launch.visible;
  }
  function rememberCover(active) {
    try {
      if (active) localStorage.setItem(coverPreference,"1");
      else localStorage.removeItem(coverPreference);
    } catch (_) {
      notify("无法记住当前界面，请检查本地存储。",true);
    }
  }
  function mountPosters(node) {
    const sky = node.querySelector(".launch-sky");
    const controls = document.createElement("div");
    controls.className = "poster-controls";
    controls.hidden = true;
    controls.setAttribute("role","group");
    controls.setAttribute("aria-label","封面切换");
    const dots = posters.map(([,name],i)=>{
      const dot = document.createElement("button");
      dot.type = "button";
      dot.className = "poster-dot";
      dot.title = name;
      dot.setAttribute("aria-label","显示封面 · "+name);
      dot.onclick = ()=>select(i);
      controls.append(dot);
      return dot;
    });
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "poster-toggle";
    controls.append(toggle);
    node.append(controls);

    let index = 0, held = false, current, pending, fade, timer;
    const failed = new Set();
    try {
      const saved = JSON.parse(localStorage.getItem("cover-art"));
      index = Math.max(0,posters.findIndex(([file])=>file===saved?.file));
      held = saved?.held===true;
    } catch (_) { /* Storage may be unavailable. */ }
    const custom = ()=>document.body.classList.contains("photo-background");
    const playing = ()=>!held && !launch && !custom() && !ClubSurface.quiet();
    function remember(){
      // On a short visit the next opening still shows a different poster.
      const next = held || lessMotion() ? index : (index+1)%posters.length;
      try { localStorage.setItem("cover-art",JSON.stringify({file:posters[next][0],held})); }
      catch (_) { /* The in-memory choice still works. */ }
    }
    function schedule(){
      clearTimeout(timer);
      if(current && !pending && playing() && failed.size<posters.length-1){
        timer = setTimeout(()=>{if(playing())void select(index+1)},posterInterval);
      }
    }
    function stopLoading(){
      if(!pending)return;
      pending.removeAttribute("src");
      pending = null;
    }
    function endFade(){
      if(!fade)return;
      fade.cancel();
      fade = null;
      sky.querySelector(".launch-art:not([data-current])")?.remove();
    }
    function sync(){
      const photo = custom();
      controls.hidden = photo || !current || !!launch;
      toggle.hidden = lessMotion();
      toggle.title = held ? "继续轮播" : "暂停轮播";
      toggle.setAttribute("aria-label",toggle.title);
      toggle.classList.toggle("held",held);
      node.classList.toggle("poster-held",held);
      if(!playing()){
        if(current || photo)stopLoading();
        endFade();
      }
      if(photo){
        current?.remove();
        current = null;
        node.classList.remove("art-ready");
      }else if(!current && !pending && failed.size<posters.length){
        void select(index);
      }
      schedule();
    }
    async function select(i,step=1){
      clearTimeout(timer);
      if(custom() || screen!==node || failed.size===posters.length)return;
      i = (i+posters.length)%posters.length;
      while(failed.has(i))i = (i+step+posters.length)%posters.length;
      stopLoading();
      if(current && i===index){schedule();return}
      const [file,,x] = posters[i];
      const art = new Image();
      pending = art;
      art.alt = "";
      art.className = "launch-art";
      if(i%2 && playing())art.classList.add("pull-back");
      art.style.objectPosition = x+"% 5%";
      art.src = "assets/"+file;
      try { await art.decode(); }
      catch (_) {
        if(pending!==art)return;
        pending = null;
        failed.add(i);
        dots[i].hidden = true;
        return select(i+step,step);
      }
      if(screen!==node || pending!==art || custom())return;
      pending = null;
      endFade();
      const previous = current;
      previous?.removeAttribute("data-current");
      current = art;
      index = i;
      art.dataset.current = "";
      sky.append(art);
      node.classList.add("art-ready");
      dots.forEach((dot,n)=>{
        dot.setAttribute("aria-current",String(i===n));
        dot.tabIndex = i===n ? 0 : -1;
      });
      if(dots.includes(document.activeElement))dots[index].focus({preventScroll:true});
      if(previous && !ClubSurface.quiet() && !launch){
        // Leave the previous image opaque below the incoming image to avoid a dark flash.
        const transition = fade = art.animate([{opacity:0},{opacity:1}],{duration:1100,easing:"ease-in-out"});
        transition.onfinish = ()=>{
          previous.remove();
          if(fade===transition)fade = null;
        };
      }else previous?.remove();
      window.ClubLiquid?.refresh();
      remember();
      controls.hidden = !!launch;
      schedule();
    }
    toggle.onclick = ()=>{held=!held;remember();sync()};
    node.addEventListener("keydown",event=>{
      if(controls.hidden || modal.open || event.altKey || event.ctrlKey || event.metaKey ||
         event.defaultPrevented || event.isComposing || event.repeat)return;
      const step = event.key==="ArrowRight" ? 1 : event.key==="ArrowLeft" ? -1 : 0;
      if(step){event.preventDefault();void select(index+step,step)}
    });
    const observer = new MutationObserver(sync);
    observer.observe(document.body,{attributes:true,attributeFilter:["class"]});
    return {sync,close(){
      observer.disconnect();
      clearTimeout(timer);
      stopLoading();
      endFade();
    }};
  }
  function createScreen() {
    const node = document.createElement("section");
    node.className = "club-starting";
    node.tabIndex = -1;
    node.innerHTML = `<div class="launch-sky" aria-hidden="true"></div><div class="launch-content">
      <span class="launch-brand">GTA 6 <em>Club</em></span>
      <h2><span>Grand</span> Theft <span>Auto <em>VI</em></span></h2>
      <div class="cover-actions"><div class="cover-start"></div>
        <p class="game-status" role="status"><i></i><span></span></p></div>
      <div class="launch-progress" hidden><club-lens aria-hidden="true"></club-lens><p role="status"></p><progress max="100" aria-label="游戏启动进度"></progress>
      <span class="launch-count"></span><button type="button" hidden class="button launch-help">查看排查建议</button></div>
      <div class="launch-keys"></div></div>
      <button class="text-button launch-back" title="返回游戏面板 (Esc)">游戏面板 ${icon("arrow-right")}</button>`;
    node.querySelector(".launch-back").onclick = closeScreen;
    node.querySelector(".launch-help").onclick=()=>{
      const hint=node.querySelector(".launch-count").textContent;
      const text=/编译/.test(hint)?"初次编译可能需要几分钟，保留缓存，等待任务完成。":
        /显卡/.test(hint)?"确认供电正常。如果本次无法进入，下次可用兼容启动。":
        /扩展/.test(hint)?"先等本次启动结束。下次用安全启动，确认能否进入原版场景。":
        /读取/.test(hint)?"确认游戏所在磁盘可用。退出后在游戏面板选择文件校验。":
        "请先用 Alt + Tab 查看游戏窗口。若长时间无进度，等本次结束后进入检测与诊断查看日志。";
      notify(text)
    };
    screen = node;
    clearLight();
    document.querySelector(".sidebar").inert = true;
    if(main.firstElementChild)main.firstElementChild.inert = true;
    document.body.classList.add("immersive");
    document.body.append(node);
    gallery = mountPosters(node);
  }
  function closeScreen() {
    if (!screen) return;
    rememberCover(false);
    const node = screen;
    gallery.close();
    gallery = null;
    screen = launch = null;
    node.inert = true;
    node.classList.add("surface-exit");
    document.body.classList.remove("immersive");
    document.querySelector(".sidebar").inert = false;
    if(main.firstElementChild)main.firstElementChild.inert = false;
    main.querySelector("[data-action=openCover]")?.focus({preventScroll:true});
    ClubSurface.cover(node,true);
  }
  function syncCover() {
    if (!screen || launch) return;
    // Exclude hidden dashboard controls from focus without blocking session refresh.
    if(main.firstElementChild)main.firstElementChild.inert = true;
    // Mirror the current dashboard action, including setup, recovery and disabled states.
    const button = main.querySelector(".dashboard-start .play");
    const status = main.querySelector(".dashboard-game .game-status");
    if (!status) return;
    const target = screen.querySelector(".cover-start");
    if (button && !button.isEqualNode(target.firstElementChild)) {
      const focused = target.contains(document.activeElement);
      target.replaceChildren(button.cloneNode(true));
      if (focused) target.firstElementChild.focus({preventScroll:true});
    }
    const line = screen.querySelector(".game-status");
    line.classList.toggle("ready",status.classList.contains("ready"));
    line.querySelector("span").textContent = status.dataset.coverStatus || status.textContent;
    shortcuts(ops.home()?.hotkeys || []);
  }
  function showMode() {
    gallery.sync();
    screen.setAttribute("aria-label",launch ? "游戏启动进度" : "封面模式");
    screen.querySelector(".cover-actions").hidden = !!launch;
    screen.querySelector(".launch-progress").hidden = !launch;
    screen.querySelector(".launch-back").hidden = !!launch;
    screen.focus({preventScroll:true});
  }
  function openCover(restore = false) {
    if (screen) return;
    createScreen();
    showMode();
    syncCover();
    if (screen && !restore) {rememberCover(true);ClubSurface.cover(screen)}
  }
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !screen || modal.open || event.defaultPrevented || event.isComposing) return;
    if (screen.querySelector(".launch-back").hidden) return;
    event.preventDefault();
    closeScreen();
  });
  function finish(run) {
    if (!run || launch !== run) return;
    if (!run.pid && !run.fromCover) return closeScreen();
    launch = null;
    screen.classList.remove("launch-live");
    showMode();
    syncCover();
  }
  async function reportProgress(run) {
    while (run === launch) {
      await delay(run.pid ? 510 : 230);
      if (run !== launch || document.hidden) continue;
      try {
        const step = await api("launchProgress", {pid:run.pid});
        if (run !== launch || run.visible) return;
        if (step.ended) return finish(run);
        if (step.phase) stage(step);
      } catch (_) {
        // The launch request itself reports errors.
        return;
      }
    }
  }
  async function start(method, params) {
    const run = {fromCover:!!screen, pid:0, visible:false};
    const play = screen?.querySelector(".cover-start .play");
    const button = play && ClubSurface.layoutRect(play);
    if (!screen) createScreen();
    launch = run;
    showMode();
    stage({phase:"正在检查启动环境"});
    shortcuts(ops.home()?.hotkeys || []);
    screen.classList.add("launch-live");
    if(!run.fromCover)ClubSurface.cover(screen,false,true);
    if (button && !ClubSurface.quiet()) {
      const progress = screen.querySelector(".launch-progress");
      const dest = ClubSurface.layoutRect(progress);
      progress.animate([
        {transformOrigin:"left center",transform:`translate(${button.x-dest.x}px,${button.y+button.height/2-dest.y-dest.height/2}px) scaleX(${button.width/dest.width})`,borderRadius:"50px",opacity:.52},
        {transformOrigin:"left center",transform:"none",borderRadius:"21px",opacity:1}
      ], {duration:360,easing:ease});
      progress.querySelector("p").animate([{opacity:0},{opacity:1}],{duration:200,delay:110,fill:"backwards"});
    }
    void reportProgress(run);
    try {
      const record = await api(method,params);
      if (!record?.pid) throw Error("未收到游戏进程信息，请检查运行日志。");
      watch(record.pid,record.engine);
      if (run !== launch) return record;
      run.pid = record.pid;
      rememberCover(true);
      if (record.hotkeys) shortcuts(record.hotkeys);
      stage({phase:"正在等待游戏窗口"});
      screen.querySelector(".launch-back").hidden = false;
      return record;
    } catch (error) {
      finish(run);
      throw error;
    }
  }
  function watch(pid,engine) {
    if (!pid || gamePid === pid) return;
    finishedPid = null;
    gamePid = pid;
    windowCommand("watchGame",{pid,engine});
  }
  async function visible(pid) {
    const run = launch;
    if (!run?.pid || run.visible || (pid && run.pid !== pid)) return;
    run.visible = true;
    stage({phase:"游戏窗口已就绪",percent:100});
    if (!lessMotion()) await delay(210);
    if (launch !== run) return;
    if (!document.hidden) windowCommand("yieldToGame", {pid:run.pid});
    finish(run);
  }

  async function onExit(pid) {
    if (pid && pid !== gamePid) return;
    finishedPid = pid;
    gamePid = null;
    finish(launch);
    if (pendingExit) return;
    pendingExit = true;
    try {
      for (let i=0; i<40; i++) {
        const status = await api("sessionStatus");
        if (!status.pending || status.recoveryError) break;
        await delay(300);
      }
      deferredRefresh = true;
      await refresh();
    } catch (error) {notify(error.message,true)}
    finally {pendingExit=false}
  }
  async function refresh() {
    if (!deferredRefresh || refreshing || !ops.available() || document.hidden || modal.open) return;
    refreshing = true;
    try {
      const state = await api("sessionStatus");
      if (!ops.available() || modal.open || document.hidden || (state.pending && !state.recoveryError)) return;
      ops.remember(state);
      await render(main.dataset.page,true);
      if (!ops.available() || modal.open || document.hidden) return;
      deferredRefresh = false;
      if (state.recoveryError) return notify(state.recoveryError,true);
      const ended = finishedPid;
      finishedPid = null;
      if (state.crash && main.dataset.page !== "home") {
        notify("游戏异常退出，可到游戏面板对照本局变化。",true);
      } else if (ended && !state.crash) {
        const score = await api("finishedScore",{pid:ended}).catch(()=>null);
        if (score?.score!=null && !gamePid && !modal.open && !document.hidden && ops.available()) {
          const display = score.display>0 ? " · 显示 "+Math.round(score.display)+" FPS" : "";
          notify("本局流畅度 "+score.score+" 分 · 原始 "+score.fps+" FPS"+display);
        }
      }
    } catch (error) {
      deferredRefresh = false;
      notify(error.message,true);
    } finally {
      refreshing = false;
    }
  }
  function describe(row) {
    const label = row.key.startsWith("mod/") ? names[row.label] || row.label : row.label;
    const value = v => v === true ? "开启" : v === false ? "关闭" : String(v ?? "默认");
    return {label, detail:value(row.before) + " → " + value(row.after)};
  }
  function crashInfo(state, session) {
    const info = state.crashDetail || {};
    const sameRun = session?.status === "failed" && session.kind === "game" &&
      (!state.crash || session.sessionTag === state.crash || (info.report && info.report === session.crashReport));
    const run = sameRun ? session : {};
    const failure = info.failure || run.crashDetail || {};
    const memory = info.videoMemory || run.videoMemory || failure.videoMemory;
    const code = (failure.exception || failure.exitHex || "").replace(/^0X/, "0x");
    const location = failure.module && failure.module + (failure.offset ? " + " + failure.offset : "");
    const deviceLost = failure.kind === "显卡设备异常";
    const signature = [...new Set([failure.kind, failure.deviceError, failure.deviceReason, code, location].filter(Boolean))].join(" · ");
    const over = memory?.overBudgetCount ?? memory?.overBudget ?? 0;
    const sampleCount = memory?.samples;
    const budget = memory?.budgetMiB || memory?.peakBudgetMiB;
    const used = memory?.usedMiB ?? memory?.peakMiB;
    const count = sampleCount ? "最近 " + sampleCount + " 次采样中有 " : "";
    const usage = budget && Number.isFinite(used) ?
      "压力最高时占用 " + used + " MiB，系统预算 " + budget + " MiB。" + count + over + " 次超出预算。" : "";
    const gpu = info.gpu || run.crashGpu;
    const capacity = info.vramMiB || run.crashVramMiB;
    const dlss = failure.dlssStartup;
    const generation = dlss ? "DLSS 帧生成设置为 " + dlss.requested + "×，内核启动时采用 " + dlss.applied + "×。" : "";
    return {
      engine:info.engine || run.engine, variant:info.variant || run.variant,
      version:info.version || run.coreVersion, report:info.report || run.crashReport,
      reason:info.reason || run.crashMessage, watchdog:info.watchdog ?? run.watchdog,
      adapter:[gpu, capacity && Math.round(capacity / 1024) + " GB"].filter(Boolean).join(" · "),
      signature, usage, generation, over, peak:memory?.peakMiB, deviceLost, heap:failure.shaderHeapMiB,
      heapTarget:failure.shaderHeapTargetMiB, menuStall:failure.menuStallSeconds,
      transition:failure.fgPresentFailed, mapRecovery:info.mapRecovery??run.mapRecovery,
      hang:["显卡队列等待超时","游戏窗口无响应"].includes(failure.kind)
    };
  }
  function diagnose(state, session) {
    const changes = state.changes || [];
    const info = crashInfo(state, session);
    const runtime = state.external ? {} : ops.home()?.runtime || {};
    const canOptimize = !state.external && state.crash && info.over > 0 && info.engine === "larp" && runtime.engine === info.engine &&
      info.variant && info.variant === runtime.variant && !runtime.running && !state.pending;
    const mapFailure=info.menuStall||info.transition;
    const canAdjustHeap=info.heapTarget&&info.heap&&!state.external&&state.crash&&!state.pending&&
      info.engine==="larp"&&info.variant==="nvidia"&&runtime.engine===info.engine&&runtime.variant===info.variant&&
      runtime.coreReady&&!runtime.running;
    const protectedMap=mapFailure&&runtime.mapRecovery&&!info.mapRecovery&&runtime.engine===info.engine&&runtime.variant===info.variant;
    const canRecover=(info.hang||info.deviceLost)&&!info.heap&&!mapFailure&&!info.mapRecovery&&!state.external&&state.crash&&!runtime.running&&!state.pending&&
      info.engine==="larp"&&runtime.engine===info.engine&&info.variant==="nvidia"&&runtime.variant===info.variant;
    const restored = new Set(state.restored || []);
    const rows = changes.map(row => {
      const {label, detail} = describe(row);
      const action = restored.has(row.key) ? "<small>已还原</small>" :
        act("restoreChange","只还原此项","clock-counter-clockwise","button",'data-key="'+esc(row.key)+'"');
      return `<div class="check-row"><div><h3>${esc(label)}</h3>
        <div>${esc(detail)}</div></div>${action}</div>`;
    });
    const title = info.heap ? "建议检查 NVIDIA 着色器堆" : info.menuStall ? "地图或菜单卡住后退出" : info.transition ? "切换画面时显卡停止响应" : info.deviceLost ? "显卡停止响应" : info.watchdog||info.hang ? "游戏长时间无响应" : state.external ? "游戏异常退出" : "上次游戏异常退出";
    const reason = info.reason || (info.watchdog ? "请保留编译缓存，再启动一次。" : "可以从游戏面板尝试安全启动。");
    const memoryCard = info.usage ? `<section class="crash-memory ${info.over ? "over-budget" : ""}">
      <h3>${info.over ? "显存超出预算" : "显存使用情况"}</h3><p>${esc(info.usage)}</p>
      ${canOptimize ? '<div class="row-actions">' + act("applyVram8", "应用 8 GB 显存优化", "sparkle", "primary") + '</div>' : ""}
      </section>` : "";
    const hardware = [info.engine?.toUpperCase(), info.version, info.adapter].filter(Boolean).join(" · ");
    const source = state.external ? "外部崩溃包 · Club v" + state.crashDetail.club + " · 只读分析" : "";
    body.innerHTML = `${source ? '<p class="check-source">' + esc(source) + '</p>' : ""}<h2>${esc(title)}</h2>
      <div class="check-content">
        ${hardware ? `<p class="help">${esc(hardware)}</p>` : ""}
        <p class="check-reason">${esc(reason)}</p>
        ${canAdjustHeap?'<div class="row-actions">'+act("shaderHeap","调整着色器堆","sliders","primary","data-from-crash")+'</div>':""}
        ${protectedMap?'<p class="help">已为下次启动开启地图兼容。直接点「开始游戏」即可，原画质设置会保留。</p>':""}
        ${canRecover?'<div class="row-actions">'+act("applyGpuRecovery","应用显卡兼容设置","sliders","primary")+'</div>':""}
        ${memoryCard}
        ${info.generation ? '<p class="help">' + esc(info.generation) + '</p>' : ""}
        ${info.signature ? `<p class="help crash-signature">${esc(info.signature)}</p>` : ""}
        ${changes.length ? `<h3 class="check-comparison">与上次正常游玩相比，有 ${changes.length} 项变化</h3>` : ""}
        <section class="check-rows">${rows.join("")}</section>
      </div>
      <p role="status" data-copy-status></p>
      <div class="row-actions check-actions">
      ${act("dismiss","关闭")}
      ${act("copyCheck","复制排查报告","clipboard-text",state.external?"primary":"button")}
      ${!state.external&&state.canRestore?act("restoreStable","恢复稳定配置","clock-counter-clockwise","primary"):""}
      </div>`;
    const status = body.querySelector("[data-copy-status]");
    body.querySelector("[data-action=copyCheck]").onclick = async event => {
      event.stopPropagation();
      try {
        await copy(state, runtime, info);
        status.textContent = "已复制排查报告";
      } catch (error) { status.textContent = error.message; }
    };
    modal.showModal();
    body.querySelector("[data-action=dismiss]").focus({preventScroll:true});
  }
  async function copy(state, runtime, info) {
    const header = state.external ? "GTA 6 Club v" + state.crashDetail.club + " · 外部崩溃包分析" :
      "GTA 6 Club " + ops.home().version + " · 闪退排查";
    const lines = [header,
      [info.engine?.toUpperCase()||runtime.engineName, info.version||runtime.coreVersion].filter(Boolean).join(" "),
      info.reason||"上次游戏异常退出"];
    if(info.adapter)lines.push(info.adapter);
    if(info.generation)lines.push(info.generation);
    if(info.signature)lines.push("故障类型："+info.signature);
    if(info.usage)lines.push("显存："+info.usage);
    if(info.peak)lines.push("退出前显存峰值 "+info.peak+" MiB");
    for (const row of state.changes || []) {
      const data = describe(row);
      lines.push(data.label+"　"+data.detail);
      if (state.restored?.includes(row.key)) lines.push("  已还原");
    }
    if(info.report)lines.push(info.report.split(/[\\/]/).pop());
    await api("copyText",{text:lines.map(ops.feedbackText).join("\n")});
  }
  document.addEventListener("visibilitychange", () => {
    document.body.classList.toggle("background-window",document.hidden);
    if (document.hidden) clearLight();
    else void refresh();
  });
  modal.addEventListener("close", () => {if (deferredRefresh) void refresh()});
  // Wait for the initial dashboard before copying its action and status.
  let restoreCover = false;
  try { restoreCover = localStorage.getItem(coverPreference) === "1"; }
  catch (_) { /* Storage may be disabled in this profile. */ }
  function dashboardReady(){
    if(restoreCover){
      restoreCover=false;
      openCover(true);
    }
    syncCover();
  }
  return {origin,reveal,openCover,closeScreen,syncCover,dashboardReady,start,watch,visible,onExit,refresh,diagnose,staging:()=>!!launch};
};
