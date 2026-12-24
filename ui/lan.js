(() => {
  "use strict";

  function mount(main, initial, {api, players, esc, icon, notify, confirm, feedbackButton, modal, terms, active, hosting}) {
    const view = document.createElement("div");
    view.className = "page lan-page";
    main.replaceChildren(view);
    const find = selector => view.querySelector(selector);
    let state = initial, rooms = [], roomPage = 0, scanning = false, working = "", problem = "", scanProblem = "";
    const perPage = 2;
    const button = (op, text, cls = "button", attrs = "") =>
      `<button type="button" class="${cls}" data-lan="${op}" ${attrs}>${esc(text)}</button>`;
    const update = (selector, html) => {
      const element = find(selector);
      if (element._html !== html) { element.innerHTML = html; element._html = html; }
    };
    const player = () => find("#lan-player").value.trim();
    view.innerHTML = `<aside class="lan-scope" aria-label="联机范围"><span class="lan-phase">测试阶段</span>
        <div><strong>和朋友一起玩</strong><p>同网搜房间，异地粘贴邀请。</p></div>
        <label class="lan-player" for="lan-player">我的昵称<input id="lan-player" maxlength="32" autocomplete="off" value="${esc(state.player)}"></label></aside>
      <div class="lan-notice" role="status" aria-live="polite" hidden></div>
      <section class="glass panel lan-host"><div class="panel-head"><h2 id="lan-host-title">我来开房</h2><span class="lan-count"></span></div>
        <form class="lan-form" id="lan-host-form"><label for="lan-name">房间名</label>
          <input id="lan-name" autocomplete="off" maxlength="32" value="${esc(state.roomName)}" required>
          <button class="primary" data-lan="remote" type="submit">好友开房</button>
          <button class="button" data-lan="local" type="submit">局域网开房</button></form>
        <div id="lan-network"></div><div id="lan-hosted"></div><p class="help lan-host-help"></p></section>
      <section class="glass panel lan-nearby"><div class="panel-head"><h2>附近房间</h2>
        <button class="button" type="button" data-lan="scan">${icon("arrow-clockwise")}<span>刷新</span></button></div>
        <div id="lan-rooms"></div><div id="lan-pager"></div>
        <form class="lan-form lan-direct" id="lan-direct-form"><label for="lan-address">好友邀请</label>
          <input id="lan-address" autocomplete="off" spellcheck="false" placeholder="粘贴邀请或输入局域网地址" maxlength="256" required>
          <button class="button" type="submit">加入房间</button></form></section>`;

    window.clubJoinPanel={name:player,play:async code=>{
      if(!active())return;
      await run("准备加入…",()=>join(code||"",code?null:state.room))
    }};
    const lobbyButton=document.createElement("button");
    lobbyButton.className="text-button";lobbyButton.type="button";lobbyButton.textContent="准备大厅";
    lobbyButton.onclick=()=>ClubCenter.lobby();
    find(".lan-scope").append(lobbyButton);
    const coop=document.createElement("button");
    coop.type="button";coop.className="text-button";coop.textContent="四人打丧尸";
    find(".lan-scope").append(coop);
    coop.onclick=()=>{
      if(modal.open)return;
      const body=modal.querySelector("#modal-body");
      body.innerHTML='<h2>丧尸合作 · 测试</h2><p class="help">先开启丧尸生存 1.4.0。仅与信任的好友分享邀请。连接会优先直连，需要时自动使用加密中继。</p><input class="control" style="width:100%" placeholder="粘贴丧尸合作邀请" maxlength="170" aria-label="合作邀请码"><p role="status"></p><div class="row-actions"><button class="button" data-coop="host">创建邀请</button><button class="button" data-coop="join">加入</button><button class="button" data-coop="close">离房</button><button class="button" data-coop="back">返回</button></div>';
      modal.showModal();
      const field=body.querySelector("input"),msg=body.querySelector("[role=status]"),buttons=body.querySelectorAll("[data-coop]");
      if(state?.coop){
        field.value=state.coopCode||"";
        msg.textContent=state.coop==="host"?"房间已创建，复制上方邀请发给好友。":"已加入好友的合作房间。";
      }
      buttons.forEach(b=>b.onclick=async()=>{
        if(b.dataset.coop==="back"){modal.close();return}
        buttons.forEach(v=>v.disabled=true);
        msg.textContent="正在准备好友连接…";
        try{
          const mode=b.dataset.coop;
          const out=await api("coopRoom",{mode,code:field.value.trim()});
          if(mode==="close"){field.value="";msg.textContent="已离开合作房间。";return}
          field.value=out.code||"";
          if(out.code){field.focus();field.select()}
          msg.textContent=(out.code?"复制上方邀请发给好友。":"连接已准备好。")+"返回游戏面板开始单机，按 "+out.key+" 进入房间设置，"+(out.code?"选择创建房间。":"选择加入房间，输入 1 并回车。");
        }catch(e){msg.textContent=e.message}finally{buttons.forEach(v=>v.disabled=false)}
      });
    };
    function paint() {
      if (!active()) return;
      hosting(Boolean(state.room || (state.busy && state.session?.multiplayer)));
      const localRoom = state.room;
      const own = localRoom && (rooms.find(item => item.address === localRoom.address) || localRoom);
      if(state.reconnecting)notify("网络波动，正在重新连接好友房间…");
      const busy = Boolean(working), cannotJoin = busy || state.busy || !state.supported;
      const hostForm = find("#lan-host-form");
      hostForm.hidden = Boolean(own);
      find('[data-lan="remote"]').disabled=cannotJoin;
      find('[data-lan="local"]').disabled = cannotJoin || !state.interfaces.length;
      find("#lan-host-title").textContent = own ? own.name : "我来开房";
      find(".lan-count").textContent = own ? "房间已开放 · " + own.players + " / " + own.capacity + " 人" : "最多 8 人";
      find(".lan-host-help").textContent = localRoom?.invite ? "只把邀请私发给朋友。游玩期间请保持 Club 开启。" :
        own ? "朋友可以从附近房间加入。开房期间请保持 Club 开启。" : "开房后把邀请发给朋友。连接同一台路由器时，也可以选「局域网开房」。";
      find("#lan-network").hidden=true;
      update("#lan-hosted", own ? `<div class="lan-host-actions"><div><span class="lan-caption">${localRoom.invite?"仅限受邀朋友":"房主地址"}</span><strong>${esc(localRoom.invite?"邀请已就绪":own.address)}</strong></div>
        <div class="row-actions">${button("enter","进入游戏","primary",cannotJoin ? "disabled" : "")}
        ${button("copy",localRoom.invite?"复制邀请":"复制地址")}${button("close","解散房间","button",busy ? "disabled" : "")}</div></div>` : "");
      const found = rooms.filter(r => r.address !== localRoom?.address);
      const pages = Math.ceil(found.length / perPage);
      roomPage = Math.max(0, Math.min(roomPage, pages - 1));
      let list = found.slice(roomPage * perPage, (roomPage + 1) * perPage).map(r => {
        const full = r.players >= r.capacity;
        return `<div class="lan-room"><span class="tile-icon">${icon("broadcast")}</span><div><strong>${esc(r.name)}</strong>
          <small>${esc(r.address)} · ${esc(r.players)} / ${esc(r.capacity)} 人${r.locked ? " · 需要密码" : ""}</small></div>
          ${button("join",full ? "已满" : "加入房间","button",`data-address="${esc(r.address)}" ${cannotJoin || full ? "disabled" : ""}`)}</div>`;
      }).join("");
      if (!list) {
        const text = scanProblem || (scanning ? "正在搜索附近房间…" : "还没发现附近房间。也可以粘贴好友邀请加入。");
        list = `<div class="lan-empty">${icon("broadcast")}<span>${esc(text)}</span></div>`;
      }
      update("#lan-rooms",list);
      update("#lan-pager",pages > 1 ? `<div class="row-actions">${button("prev","上一页","button",roomPage === 0 ? "disabled" : "")}
        <span>${roomPage + 1} / ${pages}</span>${button("next","下一页","button",roomPage >= pages - 1 ? "disabled" : "")}</div>` : "");
      const refresh = find('[data-lan="scan"]');
      refresh.disabled = scanning;
      refresh.querySelector("span").textContent = scanning ? "搜索中…" : "刷新";
      find("#lan-direct-form button").disabled = cannotJoin;
      const task = state.transfer || {};
      let message = problem || state.issue, extra = "";
      if (task.stage === "downloading") message = `正在下载联机组件 ${Math.floor(task.received * 100 / task.total)}%`;
      else if (task.stage === "verifying") message = "正在校验联机组件…";
      else if (working) message = working;
      else if (!message && !state.supported) {
        message = "当前内核尚未验证联机。请在游戏面板选择 LARP 或 VODKA。";
        extra = '<button type="button" class="button" data-page="home">选择内核</button>';
      } else if (!message && state.session?.status === "failed") {
        message = state.session.issue || "联机启动失败，请查看运行日志后重试。";
        extra = '<button type="button" class="button" data-action="folder" data-kind="logs">打开日志文件夹</button>';
      } else if (!message && state.busy) {
        message = state.session?.multiplayer ? "正在联机。F2 设置，F3 玩家列表，回车聊天，按住 N 说话。" : "退出当前游戏后即可加入房间。";
      }
      if (problem && /游戏目录|游戏面板|MicrosoftGame|内核/.test(problem))
        extra = '<button type="button" class="button" data-page="home">去游戏面板</button>';
      const note = find(".lan-notice");
      note.hidden = !message;
      if (message) {
        if (!working && (problem || state.issue || state.session?.status === "failed")) extra += feedbackButton("联机模式",message);
        update(".lan-notice",`<span>${esc(message)}</span>` + extra);
      }
    }

    async function search() {
      if (scanning || !active()) return;
      scanning = true; scanProblem = ""; paint();
      try { rooms = state.interfaces.length ? await api("lanScan") : []; }
      catch (error) { rooms = []; scanProblem = error.message; }
      finally { scanning = false; paint(); }
    }

    function askPassword(room) {
      if (modal.open) return Promise.resolve(null);
      return new Promise(resolve => {
        const body = modal.querySelector("#modal-body");
        body.innerHTML = `<form><h2>加入「${esc(room.name)}」</h2><label class="lan-password">房间密码
          <input type="password" required maxlength="64" autocomplete="off"></label><div class="row-actions">
          <button type="button" class="button">取消</button><button type="submit" class="primary">加入房间</button></div></form>`;
        let password = null;
        const input = body.querySelector("input");
        body.querySelector("form").onsubmit = e => { e.preventDefault(); password = input.value; modal.close(); };
        body.querySelector("button").onclick = () => modal.close();
        modal.onclose = () => { modal.onclose = null; input.value = ""; resolve(password); };
        modal.showModal(); input.focus();
      });
    }

    async function join(address, known) {
      if (!state.supported || state.busy) return;
      const invited=!known&&address.startsWith("Club6-"),own=known?.invite?known.id:null;
      const args={player:player(),engine:state.engine};
      if(invited||own){
        if(invited){
          const [token,kernel,version,protocol,...more]=address.split("~");
          args.invite=token;
          if(more.length||address.includes("~")&&(!kernel||!version||!protocol)||kernel&&!["larp","vodka"].includes(kernel))throw Error("请复制完整邀请。");
          if(protocol&&protocol!==state.version)throw Error("联机组件版本不同，请和好友一起更新 Club。");
          if(kernel)args.hostCore={kernel,version};
        }else args.own=own;
      }else{
        const old=!known&&/^Club6 (\d{1,3}(?:\.\d{1,3}){3}:7788) ([a-f0-9]{12})$/.exec(address);
        if(!known&&/^Club6/i.test(address)&&!old)throw Error("邀请不完整，请重新复制。");
        if(old&&!await confirm("加入好友房间？","请确认邀请来自信任的朋友。","加入"))return;
        const room=known||await api("lanLookup",{address:old?old[1]:address,direct:!!old});
        if(!active())return;
        if(room.players>=room.capacity)throw Error("房间已满，请等待空位。");
        const password=old?old[2]:room.locked?await askPassword(room):"";
        if(password===null)return;
        Object.assign(args,{address:room.address,password,direct:!!old});
      }
      if(!active()||!await terms()||!active())return;
      const r=await api("runtime");
      if(args.hostCore){
        const plan=await api("roomPlan",{...args.hostCore,invite:args.invite});
        if(plan.reason)throw Error(plan.reason);
        if(plan.change){
          if(!await confirm("准备并加入？",plan.message,"准备并加入"))return;
          args.align=true
        }
      }
      if(!r.ready&&!r.running&&!args.align){
        await players.install(r.engine,null);
        if(!active()||!(await api("runtime")).ready)return
      }
      if(!active())return;
      const session=await api("lanJoin",args);
      if (!known && addressField.value.trim() === address) {
        addressField.value = "";
        addressField.type = "text";
      }
      state = {...state,session,busy:true};
      notify("正在进入房间，请保持 Club 开启。");
    }
    async function run(message, operation) {
      if (working) return;
      working = message; problem = ""; paint();
      try { await operation(); }
      catch (error) { problem = error.message; }
      finally {
        if (active()) {
          try { state = await api("lanStatus"); } catch (error) { if (!problem) problem = error.message; }
          working = ""; paint();
        }
      }
    }
    find("#lan-host-form").onsubmit = e => {
      e.preventDefault();
      if (state.room || state.busy || !state.supported || modal.open) return;
      const friends = e.submitter?.dataset.lan !== "local";
      if (!friends && !state.interfaces.length) return;
      void run(friends ? "正在创建好友房间…" : "正在准备房间…",async () => {
        const params = {name:find("#lan-name").value,player:player()};
        if (friends) params.route = "friends";
        const room = await api("lanCreate",params);
        hosting(true); state = {...state,room};
        notify(friends ? "已开房，复制邀请发给朋友。" : "房间已开放，朋友现在可以加入。");
      });
    };
    const addressField=find("#lan-address");
    addressField.addEventListener("input",()=>{
      addressField.type=/^Club6\b/i.test(addressField.value.trim())?"password":"text";
    });
    find("#lan-direct-form").onsubmit = e => {
      e.preventDefault();
      const address=addressField.value.trim();
      void run("正在查找房间…",() => join(address));
    };
    view.addEventListener("click", async e => {
      const el = e.target.closest("[data-lan]");
      if (!el || el.disabled) return;
      const action = el.dataset.lan;
      if (action === "scan") { await search(); return; }
      if (action === "prev" || action === "next") { roomPage += action === "next" ? 1 : -1; paint(); return; }
      if (action === "copy" && state.room) {
        const room=state.room;
        try {
          let text=room.address;
          if(room.invite){
            const fresh=await api("lanStatus");
            if(!active())return;
            if(fresh.room?.id!==room.id||fresh.room.invite!==room.invite)throw Error("房间已经改变，请重新复制。");
            text=fresh.coreVersion&&fresh.version?[room.invite,fresh.engine,fresh.coreVersion,fresh.version].join("~"):room.invite;
          }
          await api("copyText",{text});
          notify(room.invite?"已复制邀请，请私发给朋友。":"已复制房主地址。");
        }
        catch (error) { problem = error.message; paint(); }
      } else if (action === "close" && state.room) {
        const id = state.room.id;
        if (!await confirm("解散房间？","房内的玩家会断开。","解散房间") || !active()) return;
        await run("正在解散房间…",async () => {
          await api("lanDisband",{id}); hosting(false);
          rooms = rooms.filter(r => r.address !== state.room?.address);
          state = {...state,room:null}; notify("房间已解散");
        });
        await search();
      } else if (action === "enter" || action === "join") {
        const room = action === "enter" ? state.room : rooms.find(r => r.address === el.dataset.address);
        if (room) await run("正在准备联机游戏…",() => join(room.address,room));
      }
    });
    paint(); void search();
    let nextScan = Date.now() + 6000;
    async function poll() {
      if (!active()) return;
      if (!document.hidden) {
        try { state = await api("lanStatus"); paint(); }
        catch (error) { if (active()) { problem = error.message; paint(); } }
        if (Date.now() >= nextScan && !working && !modal.open) { nextScan = Date.now() + 6000; await search(); }
      }
      if (active()) setTimeout(poll,working ? 550 : 2000);
    }
    setTimeout(poll,1200);
  }

  window.ClubLan = {mount};
})();
