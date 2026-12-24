// Shared UI behavior for the launcher, map and dialogs.
window.ClubSurface = (() => {
  "use strict";
  const $=s=>document.querySelector(s);
  const times=Object.freeze({press:70,hover:120,toggle:160,menu:180,dialog:220,page:240,cover:420});
  for(const [key,ms] of Object.entries(times))document.documentElement.style.setProperty("--time-"+key,ms+"ms");
  const ease="cubic-bezier(.19,.78,.24,1)";
  // DOMRects include body zoom. CSS offsets, transforms and scroll distances
  // are in layout pixels, independent of Windows display scaling.
  const zoom=()=>Number(document.body.style.zoom)||1;
  function layoutRect(element){
    const r=element.getBoundingClientRect(),z=zoom();
    return z===1?r:new DOMRect(r.x/z,r.y/z,r.width/z,r.height/z);
  }
  function onLayout(fn){
    window.addEventListener("resize",fn);
    window.addEventListener("clubzoomchange",fn);
  }
  const quiet=()=>document.hidden||document.body.matches(".reduce-motion,.club-running,.background-window")||
    matchMedia("(prefers-reduced-motion: reduce)").matches;
  const animations=new Map();
  function stop(id){
    const run=animations.get(id);
    if(run){animations.delete(id);run.cancel()}
  }
  function motion(id,target,frames,kind="page",after){
    stop(id);
    if(!target||quiet()){after?.();return}
    const run=target.animate(frames,{duration:times[kind],easing:ease});
    animations.set(id,run);
    run.onfinish=run.oncancel=()=>{
      if(animations.get(id)===run)animations.delete(id);
      after?.();
    };
    return run;
  }
  function rectClip(rect){
    const z=zoom();
    return "inset("+[rect.top,innerWidth-rect.right,innerHeight-rect.bottom,rect.left].map(v=>Math.max(0,v/z)+"px").join(" ")+" round 21px)";
  }
  let carry=null;
  function interrupt(){
    const last=animations.get("page")?.effect.target;
    if(last?.isConnected){
      const style=getComputedStyle(last);
      carry={opacity:Math.max(.52,+style.opacity),transform:style.transform,time:performance.now()};
    }else carry=null;
    stop("page");stop("panel");
  }
  function reveal(main,from,direction){
    const node=main.firstElementChild;
    if(!node||quiet())return;
    const rect=from?.reverse?main.querySelector('[data-page="'+CSS.escape(from.previous)+'"]')?.getBoundingClientRect():from?.rect;
    if(rect){
      const ghost=document.createElement("div");
      ghost.className="surface-flight";ghost.setAttribute("aria-hidden","true");
      document.body.append(ghost);
      const a={clipPath:rectClip(rect),opacity:.8},b={clipPath:rectClip(main.getBoundingClientRect()),opacity:0};
      motion("panel",ghost,from.reverse?[{...b,opacity:.46},{...a,opacity:0}]:[a,b],"page",()=>ghost.remove());
    }
    const start=carry&&performance.now()-carry.time<130?{opacity:carry.opacity,transform:carry.transform}:
      {opacity:.48,transform:"translateY("+Math.sign(direction)*10+"px)"};
    carry=null;
    motion("page",node,[start,{opacity:1,transform:"none"}]);
  }
  function cover(screen,reverse=false,start=false){
    const hero=$(".dashboard-hero");
    if(!hero||quiet()){if(reverse)screen.remove();return}
    const frame=hero.getBoundingClientRect();
    const full="inset(0px 0px 0px 0px round 0px)";
    const end=reverse?rectClip(frame):full;
    const current=reverse?getComputedStyle(screen).clipPath:rectClip(frame);
    screen.classList.add("surface-cover");
    if(reverse)screen.style.pointerEvents="none";
    const run=motion("cover",screen,[{clipPath:current==="none"?full:current,opacity:reverse?1:.78},
      {clipPath:end,opacity:reverse?0:1}],"cover",()=>{if(reverse)screen.remove()});
    if(!run)return;
    const status=screen.querySelector(".cover-actions .game-status");
    if(status&&!start){
      // The play button crosses this status on its way from the dashboard.
      motion("cover-status",status,reverse?[{opacity:0},{opacity:0}]:
        [{opacity:0},{opacity:0,offset:.64},{opacity:1}],"cover");
    }
    for(const [key,from,to] of [["logo",".dashboard-game h2","h2"],["play",".dashboard-start .play",start?".launch-progress":".cover-start .play"]]){
      const origin=$(from),dest=screen.querySelector(to);
      if(!origin||!dest)continue;
      const a=layoutRect(origin),b=layoutRect(dest);
      const outside={transform:"translate("+Math.round(a.x-b.x)+"px,"+Math.round(a.y-b.y)+"px)",opacity:.4};
      const rest={transform:"none",opacity:1};
      motion("cover-"+key,dest,reverse?[{transform:getComputedStyle(dest).transform,opacity:1},outside]:[outside,rest],"cover");
    }
    const side=$(".sidebar");
    const visible={transform:"none",opacity:1},hidden={transform:"translateX(-36px)",opacity:0};
    motion("cover-side",side,reverse?[hidden,visible]:[visible,hidden],"page");
  }

  function loading(page){
    const n=({graphics:4,trainer:6,keys:3,home:3,saves:5})[page]||4;
    return '<div class="surface-loading glass" role="status" aria-label="正在读取"><span></span>'+
      '<i></i>'.repeat(n)+'</div>';
  }
  function empty(message,action="",symbol="archive-box"){
    return '<div class="surface-empty empty"><i aria-hidden="true" class="ic i-'+symbol+'"></i><span>'+message+'</span>'+action+'</div>';
  }
  const transfers=new Map();
  function transfer(source,job){
    if(job)transfers.set(source,job);else transfers.delete(source);
    const side=$('.sidebar [data-page="trainer"]'),entry=$(".download-entry");
    if(!entry||!side)return;
    const current=transfers.get("extension")||transfers.get("install")||transfers.get("background");
    const target=transfers.get("extension");
    for(const [el,value] of [[side,target],[entry,current]]){
      el.classList.toggle("has-transfer",!!value);
      el.classList.toggle("unknown-transfer",!!value&&!(value.size>0));
      el.style.setProperty("--transfer",Math.min(100,Math.max(0,100*(value?.received||0)/(value?.size||1)))+"%");
    }
  }
  function pathText(node,text){
    const segments=text.split(/[\\/]/),tail=segments.pop();
    const sep=text.includes("\\")?"\\":"/";
    const ctx=document.createElement("canvas").getContext("2d");
    function fit(){
      ctx.font=getComputedStyle(node).font;
      const width=node.clientWidth-9;
      if(width<=0)return;
      const fits=s=>ctx.measureText(s).width<=width;
      let result=text;
      if(!fits(text)&&segments.length){
        const prefix=segments[0]+sep+"…"+sep;
        result=prefix+tail;
        if(!fits(result)){
          let t=Array.from(tail);
          while(t.length>2&&!fits(prefix+"…"+t.join("")))t.shift();
          result=prefix+"…"+t.join("");
        }else{
          for(let i=segments.length-1;i>0;i--){
            const next=prefix+segments.slice(i).join(sep)+sep+tail;
            if(!fits(next))break;
            result=next;
          }
        }
      }
      if(node.textContent!==result)node.textContent=result;
      if(node.scrollWidth>node.clientWidth&&segments.length)node.textContent=segments[0]+sep+"…"+sep+tail;
    }
    fit();
    document.fonts.ready.then(()=>{if(node.isConnected)fit()});
    pathWatch?.disconnect();
    pathWatch=new ResizeObserver(fit);pathWatch.observe(node);
  }
  let pathWatch;
  // Reconcile only changed fields. Keep native controls, their enhanced buttons and focus together.
  function syncFields(current,html){
    const template=document.createElement("template");
    template.innerHTML=html;
    const next=template.content.querySelector(".form-grid");
    if(!current||!next)return false;
    const key=row=>row.querySelector("[data-field]").dataset.field;
    const old=new Map([...current.children].map(el=>[key(el),el]));
    const active=document.activeElement.closest(".field");
    const focus=active&&current.contains(active)?key(active):null;
    let cursor=current.firstElementChild;
    for(const row of [...next.children]){
      const id=key(row),prior=old.get(id);
      old.delete(id);
      let field=row;
      if(prior){
        const a=prior.querySelector("[data-field]"),b=row.querySelector("[data-field]");
        if(!row.classList.contains("frame-override")&&a.tagName===b.tagName&&a.type===b.type){
          field=prior;
          const value=b.value;
          if(a.tagName==="SELECT"&&a.innerHTML!==b.innerHTML)a.replaceChildren(...b.children);
          if(a.type==="checkbox")a.checked=b.checked;
          else if(a.value!==value)a.value=value;
          if(a.tagName==="SELECT")a.dispatchEvent(new Event("club-sync"));
        }else{
          // A read-only effective value and its editable preference share a key.
          if(cursor===prior)cursor=prior.nextElementSibling;
          prior.remove();
        }
      }
      if(cursor!==field)current.insertBefore(field,cursor);
      cursor=field.nextElementSibling;
    }
    for(const row of old.values())row.remove();
    if(focus&&!active.isConnected)queueMicrotask(()=>current.querySelector('[data-field="'+CSS.escape(focus)+'"]')?.closest(".field")?.querySelector(".choice-button,input")?.focus({preventScroll:true}));
    return true;
  }
  const html=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  function changeList(data,patch,disable){
    const items=[];
    for(const [id,next] of Object.entries(patch)){
      const field=data.fields.find(f=>f.key===id);
      const fmt=v=>{
        if(typeof v==="boolean")return v?"开启":"关闭";
        const option=field?.options?.find(o=>String(o?.value??o)===String(v));
        return option?.label??(String(v??"")||"自动");
      };
      items.push([field?.label||id,fmt(data.values[id]),fmt(next)]);
    }
    if(disable)items.push(["XeSS-CUDA","开启","关闭"]);
    return items;
  }
  function review(modal,items,reset,save){
    const area=modal.querySelector("#modal-body");
    area.innerHTML='<h2>待保存的画质修改</h2><div class="surface-diff">'+items.map(([name,a,b])=>
      '<div><b>'+html(name)+'</b><span>'+html(a)+'</span><span aria-hidden="true">→</span><strong>'+html(b)+'</strong></div>').join("")+
      '</div><div class="row-actions"><button class="text-button" data-revert>撤销全部</button><button class="button" data-back>继续调整</button><button class="primary" data-apply>保存</button></div>';
    area.querySelector("[data-revert]").onclick=()=>{modal.close();reset()};
    area.querySelector("[data-back]").onclick=()=>modal.close();
    area.querySelector("[data-apply]").onclick=()=>{modal.close();save()};
    modal.showModal();
  }
  function memory(data,patch){
    const el=$("#graphics-memory");
    if(!el)return;
    const m=data.measurement?.metrics||{},card=data.card;
    const model=card?.name?.replace(/NVIDIA |GeForce |AMD |Radeon |Intel | GPU/g,"").trim();
    const capacity=card?.vram?Math.round(card.vram/1073741824):0;
    const used=Number.isFinite(m.usedMiB)&&m.budgetMiB>0;
    const changes=new Set();
    const pixels=v=>{const match=String(v).match(/^(\d+)\s*[x×]\s*(\d+)$/i);return match?match[1]*match[2]:null};
    const rank={resolution:pixels,console:v=>({"series-s":1,"series-x":2}[v]),frame_generation:v=>({off:0,"2x":1,"3x":2,"4x":3}[v]),
      upscaler_mode:v=>({ultra_performance:1,performance:2,balanced:3,quality:4,native:5}[v])};
    for(const [k,order] of Object.entries(rank)){
      if(!(k in patch)||k==="frame_generation"&&data.framePause)continue;
      const a=order(data.values[k]),b=order(patch[k]);
      if(a!=null&&b!=null&&a!==b)changes.add(a<b?"增加":"减少");
      else if(a==null||b==null)changes.add("未知");
    }
    const trend=changes.size===1&&!changes.has("未知")?"显存预计"+[...changes][0]:
      changes.size?"显存变化待实测":Object.keys(patch).length?"调整后待实测":"";
    const gb=value=>(value/1024).toFixed(1);
    const pct=used?Math.min(100,Math.max(0,m.usedMiB*100/m.budgetMiB)):0;
    const reading=used?"上次显存压力最高时 "+gb(m.usedMiB)+" / "+gb(m.budgetMiB)+" GB":
      m.peakMiB?"上次峰值 "+gb(m.peakMiB)+" GB":data.measurement===undefined&&!data.measurementError?"正在读取…":"暂无显存实测";
    const title=used?"上次实测占用与当时的系统预算，预算会随系统负载变化。":"游戏产生采样后，这里会显示近期显存记录。";
    el.title=title;el.classList.toggle("pressure",pct>=94);
    el.innerHTML=(model?'<b title="'+html(card.name)+'">'+html(model)+(capacity?' · '+capacity+' GB':'')+'</b>':'')+
      (used?'<meter min="0" max="100" value="'+pct+'" aria-label="上次显存预算使用率"></meter>':'')+
      '<span>'+reading+'</span>'+(trend?'<em>'+trend+'</em>':'');
  }
  return {times,zoom,layoutRect,onLayout,quiet,motion,interrupt,reveal,cover,empty,loading,transfer,pathText,syncFields,changeList,review,memory};
})();
