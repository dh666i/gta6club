(() => {
  "use strict";
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
  const actions = {clone:"复制方案", rename:"重命名", delete:"删除方案",
                   reset:"重置按键", export:"导出方案", import:"导入方案"};

  function editProfile(method, profile, exported=null, copyText=null) {
    const dialog = document.querySelector("#modal");
    const body = dialog.querySelector("#modal-body");
    if (dialog.open) return Promise.resolve(null);
    const needsCode = method === "import" || method === "export";
    const isName = ["clone","rename","import"].includes(method);
    const name = method === "clone" ? profile.name+" 副本" : method === "rename" ? profile.name : "";
    const key = method === "export" ? "关闭" : method === "import" ? "导入并使用" : "保存";
    body.innerHTML = '<h2>'+actions[method]+'</h2>' +
      (isName?'<label class="profile-editor-label">方案名称<input type="text" maxlength="80" id="input-profile-name" value="'+esc(name)+'" placeholder="'+(method==="import"?"留空以使用原名称":"方案名称")+'"></label>':"") +
      (method==="export"?'<label class="field"><span>导出内容</span><select id="profile-export-format" aria-label="导出格式"><option value="code">完整 Club 方案</option><option value="text">简版按键列表（INI）</option><option value="larpText">游戏控制配置（INI）</option></select></label>':"") +
      (needsCode?'<label class="profile-editor-label">'+(method==="export"?"当前方案":"粘贴之前导出的完整方案或键位配置")+'<textarea id="input-profile-json" rows="8" spellcheck="false" '+(method==="export"?"readonly":"")+'></textarea></label>':"") +
      '<div class="row-actions">'+(method==="export"?'<button type="button" class="button" data-profile-copy>复制文本</button>':'<button type="button" class="button" data-profile-cancel>取消</button>')+'<button type="button" class="primary" data-profile-accept>'+key+'</button></div>';
    if(method==="export"){
      body.querySelector("textarea").value=exported.code;
      body.querySelector("select").onchange=e=>{body.querySelector("textarea").value=exported[e.target.value];body.querySelector("textarea").select();};
      const copy=body.querySelector("[data-profile-copy]");
      copy.onclick=async()=>{
        const text=body.querySelector("textarea");
        try{
          if(!copyText)throw new Error();
          await copyText(text.value);copy.textContent="已复制";
        }catch(_){text.focus();text.select();copy.textContent="按 Ctrl+C 复制";}
      };
    }
    let answer=null;
    return new Promise(resolve=>{
      const accept=()=>{
        const nameField=body.querySelector("input");
        const codeField=body.querySelector("textarea");
        if(nameField && method!=="import" && !nameField.value.trim()){nameField.focus();return;}
        if(method==="import" && !codeField.value.trim()){codeField.focus();return;}
        answer={name:nameField?.value.trim()||"",code:codeField?.value||""};
        dialog.close();
      };
      body.querySelector("[data-profile-accept]").onclick=accept;
      const cancel=body.querySelector("[data-profile-cancel]");
      if(cancel) cancel.onclick=()=>dialog.close();
      dialog.addEventListener("close",()=>resolve(answer),{once:true});
      dialog.showModal();
      const focus=body.querySelector(method==="export"||method==="import"?"textarea":"input");
      if(focus){focus.focus(); if(method!=="import")focus.select();}
    });
  }

  async function mount(root, controls) {
    if(!root) return;
    const {api,notify,confirm,refresh,view,drafts,changed} = controls;
    let status;
    try { status=await api("inputTools");}
    catch(err){if(root.isConnected){root.removeAttribute("aria-busy");root.textContent=err.message}return;}
    if(!root.isConnected)return;
    root.removeAttribute("aria-busy");
    const profile=status.profiles.find(p=>p.id===status.active);
    if(!profile){root.textContent="当前没有键位方案。";return;}
    const buttons=Object.entries(actions).map(([id,name])=>{
      const disabled=profile.readonly && ["rename","reset","delete"].includes(id);
      return '<button type="button" class="button" data-profile-op="'+id+'" '+(disabled?'disabled title="只读方案可先复制"':"")+'>'+name+'</button>';
    }).join("");
    if(view==="profiles"){
      root.innerHTML='<h2>'+esc(profile.name)+'</h2><p class="help">'+(profile.readonly?"编辑默认按键后可保存为个人方案。":"当前使用的个人键位方案。")+'</p><div class="profile-actions">'+buttons+'</div>';
    }else{
      const fields=status.fields.map(f=>{
        const value=drafts[f.key]??f.value;
        const options=f.options.map(o=>'<option value="'+esc(o.value)+'" '+(o.value===value?"selected":"")+'>'+esc(o.label)+'</option>');
        if(!f.options.some(o=>o.value===value))options.push('<option selected value="'+esc(value)+'">'+esc(value)+'（当前值）</option>');
        return '<label class="field"><span>'+esc(f.label)+'</span><select aria-label="'+esc(f.label)+'" data-input-option="'+esc(f.key)+'">'+options.join("")+'</select></label>';
      }).join("");
      root.innerHTML='<div class="panel-head"><p class="help" data-slot-status></p><button type="button" class="button" data-input-detect>重新检测</button></div><div class="form-grid">'+fields+'</div>';
    }
    function displaySlots(slots) {
      const label=root.querySelector("[data-slot-status]");
      if(label)label.textContent=Array.isArray(slots)?(slots.length?"已连接 "+slots.length+" 个 Xbox 兼容手柄。":"当前未连接 Xbox 兼容手柄。"):"无法读取手柄连接状态。";
    }
    displaySlots(status.slots);
    root.onchange=e=>{
      const select=e.target.closest("[data-input-option]");
      if(select){
        const key=select.dataset.inputOption, original=status.fields.find(f=>f.key===key)?.value;
        if(select.value===original)delete drafts[key];else drafts[key]=select.value;
        changed();
      }
    };
    let busy=false;
    root.onclick=async e=>{
      const b=e.target.closest("[data-profile-op],[data-input-detect]");if(!b||busy||b.disabled)return;
      busy=true;const caption=b.textContent;b.disabled=true;b.setAttribute("aria-busy","true");
      try {
        if(b.hasAttribute("data-input-detect")) {b.textContent="正在检测…";displaySlots((await api("inputTools")).slots);return;}
        const op=b.dataset.profileOp;
        if(!op)return;
        if(document.querySelector("[data-action=saveKeys]:not(:disabled)")) {
          notify("请先保存当前编辑，再管理键位方案。",true);return;
        }
        const payload={action:op,id:profile.id};
        if(op==="export"){
          const exported=await api("manageProfile",payload);await editProfile(op,profile,exported,text=>api("copyText",{text}));return;
        }
        if(op==="delete"||op==="reset"){
          const text=op==="delete"?"删除这个个人方案后将切换到默认键位。":"当前方案里的自定义按键将恢复为默认键位。";
          if(!await confirm(actions[op]+"？",text,actions[op]))return;
        } else {
          const input=await editProfile(op,profile);
          if(!input)return;
          Object.assign(payload,input);
        }
        await api("manageProfile",payload);notify("键位方案已更新");await refresh();
      } catch(err){notify(err.message,true);}
      finally{busy=false;if(b.isConnected){b.disabled=false;b.removeAttribute("aria-busy");b.textContent=caption;}}
    };
  }
  window.ClubInputTools={mount};
})();

