(() => {
  "use strict";
  const activePages = new WeakMap();
  const series = [
    ["gameFps", "原始帧率", "#ffb298"], ["presentFps", "显示帧率", "#91edda"], ["generatedFps", "额外生成的帧", "#d4b1ff"]
  ];
  const metrics = [
    ["gameFps", "原始帧率", "FPS"], ["presentFps", "显示帧率", "FPS"], ["generatedFps", "额外生成的帧", "FPS"],
    ["peakMiB", "本局显存峰值", "MiB"], ["frameMs", "每帧平均耗时", "ms"], ["gpuBusy", "显卡占用率", "%"], ["cpuMs", "处理器准备耗时", "ms"],
    ["gpuMs", "等待显卡耗时", "ms"], ["worstWindowP95Ms", "最慢采样段的帧间隔（P95）", "ms"]
  ];
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const number = v => typeof v === "number" && Number.isFinite(v);
  const fmt = v => number(v) ? (Math.abs(v)<.05?0:v).toLocaleString("zh-CN", {maximumFractionDigits:1}) : "—";
  const value = (v, unit) => number(v) ? fmt(v) + (unit === "%" ? "%" : " " + unit) : "—";
  const clock = (v, short=false) => {
    const date = v && new Date(v);
    if (!date || !Number.isFinite(+date)) return "时间未记录";
    return date.toLocaleString("zh-CN", short ? {hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false} :
      {month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
  };
  const duration = v => !number(v) ? "时长未记录" : v < 90 ? fmt(v)+" 秒" : v < 3600 ?
    fmt(v/60)+" 分钟" : fmt(v/3600)+" 小时";
  const icon = name => '<i aria-hidden="true" class="ic i-'+name+'"></i>';
  const panel = (name, body) => '<section class="glass panel"><div class="panel-head"><h2>'+esc(name)+'</h2></div>'+body+'</section>';
  const opt = (id,label,selected) => '<option value="'+esc(id)+'"'+(String(id)===String(selected)?" selected":"")+'>'+esc(label)+'</option>';
  const summary = rec => clock(rec.end) + " · " + value(rec.metrics.gameFps, "FPS");
  function coverage(sample) {
    if (!sample?.count) return "";
    const {count,generatedCount:n,physicalCount:p}=sample;
    if (!n && !p) return "日志未记录显示和插帧数据";
    if (!n) return "日志未单独记录生成帧数";
    if (n<count) return "插帧有记录 "+n+" / "+count+" 次";
    return "";
  }

  function recent(sample,engine){
    const name=esc(engine);
    if(!sample)return '<div class="recent-frames"><b>最近游玩实测</b><span>'+name+' 暂无帧率记录，游玩并产生采样后会显示在这里。</span></div>';
    const m=sample.metrics, fps=n=>number(n)?fmt(n)+' FPS':'未记录';
    const effect=number(m.generatedFps)?'额外生成 '+fps(m.generatedFps):coverage(sample)||'本次未记录生成帧数';
    return '<div class="recent-frames"><header><b>最近游玩实测</b><span>'+name+' · '+esc(clock(sample.end))+'</span></header>'+
      '<div class="recent-readings"><span>原始帧率 <strong>'+fps(m.gameFps)+'</strong></span><span>显示帧率 <strong>'+fps(m.presentFps)+'</strong></span></div>'+
      '<small>'+esc([number(sample.duration)?'采样 '+duration(sample.duration):'',sample.profile,effect,number(m.generatedFps)&&coverage(sample),number(m.peakMiB)?'显存峰值 '+fmt(m.peakMiB)+' MiB':''].filter(Boolean).join(" · "))+'</small></div>';
  }

  function draw(canvas, points, muted) {
    // The entrance animation temporarily scales the whole page. Use layout
    // dimensions so the backing bitmap stays sharp after that transform ends.
    const rect = {width:canvas.clientWidth,height:canvas.clientHeight};
    if (!rect.width || !rect.height) return;
    const ratio = Math.min(devicePixelRatio || 1, 3);
    canvas.width = Math.round(rect.width * ratio); canvas.height = Math.round(rect.height * ratio);
    const ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    const W=rect.width, H=rect.height, left=40, right=W-12, top=14, bottom=H-24;
    const all=series.filter(([k])=>!muted.has(k)).flatMap(([key])=>points.map(p=>p[key]).filter(number));
    const largest=Math.max(0,...all);
    const scale=[10,15,30,45,60,90,120,144,180,240,360].find(n=>n>=largest)||Math.ceil(largest/60)*60;
    const y=v=>bottom-Math.max(0,Math.min(1,v/scale))*(bottom-top);
    const dates=points.map(p=>p.time?Date.parse(p.time):NaN);
    const realTime=dates.length>1 && dates.every((v,i)=>Number.isFinite(v)&&(!i||v>=dates[i-1])) && dates.at(-1)>dates[0];
    const x=i => left+(right-left)*(realTime?(dates[i]-dates[0])/(dates.at(-1)-dates[0]):points.length>1?i/(points.length-1):.5);
    canvas.positions=points.map((_,i)=>x(i));
    ctx.font='11px Geist,"Microsoft YaHei UI",sans-serif';ctx.textBaseline="middle";
    for (let i=0;i<=3;i++) {
      const n=scale*i/3, yy=y(n);
      ctx.strokeStyle="rgba(255,220,238,.13)";ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(left,yy);ctx.lineTo(right,yy);ctx.stroke();
      ctx.fillStyle="#d2bdcf";ctx.textAlign="right";ctx.fillText(fmt(n),left-8,yy);
    }
    const gaps=realTime?dates.slice(1).map((v,i)=>v-dates[i]).filter(v=>v>0).sort((a,b)=>a-b):[];
    const typical=gaps.length?gaps[Math.floor((gaps.length-1)/2)]:null;
    const peak=Math.max(...points.map(p=>number(p.peakMiB)?p.peakMiB:0));
    const hottest=peak>0?points.findIndex(p=>p.peakMiB===peak):-1;
    for(const [i,p] of points.entries()){
      if(p.slowWindows>0){
        ctx.fillStyle="#ff98822a";ctx.fillRect(x(i)-3,top,6,bottom-top);
        ctx.fillStyle="#ffab8f";ctx.fillRect(x(i)-2,top-5,4,4);
      }
      if(i===hottest){
        ctx.fillStyle="#8edefb";ctx.beginPath();ctx.arc(x(i),bottom-2,3.5,0,2*Math.PI);ctx.fill();
      }
    }
    for (const [key,,color] of series) {
      if(muted.has(key))continue;
      let last=null;ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath();
      points.forEach((p,i)=>{
        if(!number(p[key])){last=null;return}
        const had=last!==null && !(realTime&&typical&&dates[i]-dates[last]>Math.max(typical*3,15000));
        if(had)ctx.lineTo(x(i),y(p[key]));else ctx.moveTo(x(i),y(p[key])); last=i;
      });
      ctx.stroke();ctx.fillStyle=color;
      points.forEach((p,i)=>{if(number(p[key]) && (points.length<=35 || i===last ||
         (!number(points[i-1]?.[key]) && !number(points[i+1]?.[key])))){
        ctx.beginPath();ctx.arc(x(i),y(p[key]),points.length<=35?1.7:2.5,0,2*Math.PI);ctx.fill();
      }});
    }
    ctx.fillStyle="#d2bdcf";
    if(realTime) {
      ctx.textAlign="left";ctx.fillText(clock(points[0].time,!canvas.closest(".career-trend")),left,H-9);
      ctx.textAlign="right";ctx.fillText(clock(points.at(-1).time,!canvas.closest(".career-trend")),right,H-9);
    } else if(points.length) {
      ctx.textAlign="left";ctx.fillText(points.length===1?"1 个采样点":"采样顺序",left,H-9);
    }
  }

  function inspectPoints(canvas,points,muted) {
    const box=canvas.parentElement, readout=box.querySelector(".perf-cursor");
    let index=points.length-1,anchor=null,end=null;
    const legend=box.nextElementSibling,range=box.querySelector(".perf-range"),info=legend.nextElementSibling;
    const nearest=event=>canvas.positions.reduce((best,v,i,a)=>Math.abs(v-event.offsetX)<Math.abs(a[best]-event.offsetX)?i:best,0);
    const reset=()=>{
      range.hidden=info.hidden=true;anchor=end=null;box.removeAttribute("data-selected");
    };
    function select(a,b){
      if(!canvas.positions)return;
      const [lo,hi]=[Math.min(a,b),Math.max(a,b)],sub=points.slice(lo,hi+1);
      range.hidden=info.hidden=false;
      box.dataset.selected="";
      range.style.left=canvas.positions[lo]+"px";
      range.style.width=Math.max(2,canvas.positions[hi]-canvas.positions[lo])+"px";
      const stats=[];
      for(const [k,label] of series){
        const ns=sub.map(p=>p[k]).filter(number);
        if(ns.length&&!muted.has(k))stats.push(label+" "+fmt(ns.reduce((a,b)=>a+b,0)/ns.length));
      }
      const peak=Math.max(0,...sub.map(p=>p.peakMiB||0));
      if(peak)stats.push("峰值 "+fmt(peak/1024)+" GB");
      if(sub.some(p=>number(p.slowWindows)))stats.push("卡顿时段 "+sub.reduce((sum,p)=>sum+(p.slowWindows||0),0));
      info.firstElementChild.textContent="所选 "+sub.length+" 点均值（FPS） · "+stats.join(" · ");
    }
    info.querySelector("button").onclick=reset;
    legend.onclick=e=>{
      const key=e.target.closest("[data-curve]")?.dataset.curve;
      if(!key)return;
      const labels=[...legend.querySelectorAll("[data-curve]")];
      if(muted.has(key))muted.delete(key);
      else if(labels.some(b=>b.dataset.curve!==key&&!muted.has(b.dataset.curve)))muted.add(key);
      labels.forEach(b=>b.setAttribute("aria-pressed",String(!muted.has(b.dataset.curve))));
      draw(canvas,points,muted);show(index,false);readout.hidden=true;
      if(anchor!==null)select(anchor,end);
    };
    function show(i,visible=true){
      index=Math.max(0,Math.min(points.length-1,i));
      const point=points[index];
      const when=point.time?clock(point.time,!canvas.closest(".career-trend")):"第 "+(index+1)+" 个点";
      const visibleSeries=series.filter(([key])=>!muted.has(key)&&points.some(p=>number(p[key])));
      const reading=visibleSeries.map(([key,label])=>label+" "+(number(point[key])?value(point[key],"FPS"):"未记录"));
      if(number(point.peakMiB))reading.push("显存峰值 "+fmt(point.peakMiB/1024)+" GB");
      if(point.slowWindows>0)reading.push("卡顿时段 "+point.slowWindows);
      canvas.setAttribute("aria-valuenow",String(index+1));
      canvas.setAttribute("aria-valuetext",[when,...reading].join("，"));
      if(!canvas.positions||!visible)return;
      const left=canvas.positions[index];
      box.style.setProperty("--cursor",left+"px");
      readout.classList.toggle("on-left",left>canvas.clientWidth/2);
      readout.innerHTML='<b>'+esc(when)+'</b>'+reading.map((text,j)=>'<span style="color:'+(visibleSeries[j]?.[2]||"#fff1cd")+'">'+esc(text)+'</span>').join("");
      readout.hidden=false;
    }
    canvas.onpointermove=event=>{
      if(!canvas.positions)return;
      const i=nearest(event);
      if(readout.hidden||i!==index)show(i);
      if(anchor!==null&&canvas.hasPointerCapture(event.pointerId)&&i!==end){end=i;select(anchor,end)}
    };
    canvas.onpointerdown=e=>{
      if(!canvas.positions||e.button!==0)return;
      reset();anchor=end=nearest(e);canvas.setPointerCapture(e.pointerId);show(anchor);
    };
    canvas.onpointerup=e=>{
      if(!canvas.hasPointerCapture(e.pointerId))return;
      canvas.releasePointerCapture(e.pointerId);end=nearest(e);
      if(anchor===null||anchor===end)reset();else select(anchor,end);
    };
    canvas.onpointercancel=reset;
    canvas.onfocus=()=>show(index);
    canvas.onblur=canvas.onpointerleave=()=>{readout.hidden=true};
    canvas.onkeydown=e=>{
      const target={ArrowLeft:index-1,ArrowDown:index-1,ArrowRight:index+1,ArrowUp:index+1,Home:0,End:points.length-1};
      if(e.key==="Escape"){readout.hidden=true;reset();return}
      if(e.key in target){
        e.preventDefault();if(e.shiftKey)anchor??=index;else reset();
        show(target[e.key]);if(e.shiftKey){end=index;select(anchor,end)}
      }
    };
    show(index,false);
    return ()=>{draw(canvas,points,muted);if(!readout.hidden)show(index);if(anchor!==null&&end!==null)select(anchor,end)};
  }

  function chartMarkup(points,muted,hint){
    const available=series.filter(([key])=>points.some(p=>number(p[key])));
    if(available.every(([k])=>muted.has(k)))muted.clear();
    return '<div class="perf-chart"><canvas class="perf-plot" tabindex="0" role="slider" aria-valuemin="1" aria-valuemax="'+points.length+'" aria-label="使用左右键查看帧率采样"></canvas><div class="perf-range" hidden></div><div class="perf-cursor" aria-hidden="true" hidden></div></div><div class="perf-legend"><small>'+esc(hint||"拖动选区 · 点击图例显隐")+'</small>'+available.map(([key,label,color])=>'<button type="button" aria-pressed="'+!muted.has(key)+'" data-curve="'+key+'"><i style="--series:'+color+'"></i>'+label+'</button>').join("")+
             (points.some(p=>p.slowWindows>0)?'<span class="slow-key">▪ 卡顿</span>':'')+(points.some(p=>p.peakMiB>0)?'<span class="peak-key">● 显存峰值</span>':'')+
             '</div><div class="perf-interval" hidden><span></span><button type="button" class="text-button">清除选区</button></div>';
  }
  function trend(root,rows){
    const muted=new Set();
    const points=rows.slice().reverse().map(r=>({...r,time:r.end}));
    if(!points.length)return;
    root.innerHTML=chartMarkup(points,muted,"每个点代表一次游玩");
    const canvas=root.querySelector("canvas");
    const redraw=inspectPoints(canvas,points,muted);
    const observer=new ResizeObserver(()=>{
      if(!canvas.isConnected){observer.disconnect();return}
      redraw();
    });
    observer.observe(canvas);
    redraw();
  }

  // A live sample may change the values, but the player's controls and canvas stay put.
  function updateChart(wrapper,html){
    const tpl=document.createElement("template");
    tpl.innerHTML=html;
    const next=tpl.content;
    const canvas=wrapper.querySelector("canvas"),other=next.querySelector("canvas");
    if(!canvas||!other)return false;
    const keys=node=>Array.from(node.querySelectorAll("[data-reading]"),el=>el.dataset.reading).join();
    if(keys(wrapper)!==keys(next))return false;
    for(const key of [".review-grade",".perf-legend","[data-pm-capture]",".perf-result"]){
      if(!!wrapper.querySelector(key)!==!!next.querySelector(key))return false;
    }
    canvas.setAttribute("aria-valuemax",other.getAttribute("aria-valuemax"));
    for(const key of [".review-grade",".perf-legend","[data-pm-capture]",".perf-result"]){
      const old=wrapper.querySelector(key),fresh=next.querySelector(key);
      if(!old)continue;
      if(old.innerHTML!==fresh.innerHTML)old.replaceChildren(...fresh.childNodes);
      if(old.tagName==="BUTTON")old.disabled=fresh.disabled;
    }
    const values=next.querySelectorAll("[data-reading]");
    wrapper.querySelectorAll("[data-reading]").forEach((el,i)=>{
      if(el.textContent!==values[i].textContent)el.textContent=values[i].textContent;
    });
    return true;
  }

  function mount(root, initial, ops) {
    activePages.get(root)?.();
    const wrapper=document.createElement("div");wrapper.className="page perf-page";root.replaceChildren(wrapper);
    let state=initial, selectedA=null, selectedB=null, follow=true, saving=false, timer=0, seq=0, chartSize=null, view="chart";
    let pendingSource=initial.source,pendingSeconds=initial.seconds,loading="";
    function dispose(){clearInterval(timer);chartSize?.disconnect();seq++}
    activePages.set(root,dispose);

    function compare() {
      const el=wrapper.querySelector("[data-pm-compare]");if(!el)return;
      const rows=new Map();
      if(state.sample) rows.set(state.sample.id,state.sample);
      (state.history||[]).forEach(r=>rows.set(r.id,r));
      const entries=[...rows.values()];
      if(entries.length<2){el.innerHTML='<p class="help">再保存一份记录，就能比较更改画面设置前后的流畅度。</p>';return}
      if(!rows.has(selectedB))selectedB=state.sample?.id||entries[0].id;
      if(!rows.has(selectedA)||selectedA===selectedB)selectedA=entries.find(r=>r.id!==selectedB).id;
      const a=rows.get(selectedA), b=rows.get(selectedB);
      const pick=(attr,val,label)=>'<label><span>'+label+'</span><select data-pm-compare-id="'+attr+'" aria-label="'+label+'">'+
        entries.map(r=>opt(r.id,summary(r),val)).join("")+'</select></label>';
      const visible=metrics.filter(([key])=>number(a.metrics[key])||number(b.metrics[key]));
      const buildRow=([key,label,unit])=>{
        const av=a.metrics[key],bv=b.metrics[key],delta=number(av)&&number(bv)?bv-av:null;
        const diff=number(delta)?(delta>=.05?"+":"")+fmt(delta)+(unit==="%"?" 个百分点":" "+unit):"—";
        return '<tr><th scope="row">'+esc(label)+'</th><td>'+esc(value(av,unit))+'</td><td>'+esc(value(bv,unit))+'</td><td>'+esc(diff)+'</td></tr>';
      };
      const profiles=(a.profile||b.profile)?'<p class="help perf-compare-profile">A · '+esc(a.profile||"设置未记录")+'　 /　 B · '+esc(b.profile||"设置未记录")+'</p>':"";
      el.innerHTML='<div class="perf-picks">'+pick("a",selectedA,"基准 A")+pick("b",selectedB,"对比 B")+'</div>'+profiles+
        '<div data-pm-diff></div>';
      window.ClubTools.paged(el.querySelector("[data-pm-diff]"),"perf-compare",visible,buildRow,{rows:41,table:'<thead><tr><th>指标</th><th>基准 A</th><th>对比 B</th><th>B − A</th></tr></thead>'});
    }
    const muted=new Set();
    let previousReadings,previousCanvas=false,readingId=0;
    function smoothReadings(item){
      const before=previousReadings,current=++readingId;
      previousReadings=item&&view==="chart"?{source:state.source,seconds:state.seconds,values:item.metrics}:null;
      if(!before||!previousReadings||before.source!==state.source||before.seconds!==state.seconds||
          document.hidden||document.body.classList.contains("reduce-motion")||matchMedia("(prefers-reduced-motion: reduce)").matches)return;
      for(const node of wrapper.querySelectorAll(".perf-reading b[data-reading]")){
        const key=node.dataset.reading,from=before.values[key],to=item.metrics[key];
        if(!number(from)||!number(to)||from===to)continue;
        const start=performance.now();
        function step(now){
          if(!node.isConnected||current!==readingId)return;
          const t=Math.min(1,Math.max(0,(now-start)/175));
          node.textContent=fmt(t===1?to:from+(to-from)*(1-(1-t)**3));
          if(t<1)requestAnimationFrame(step)
        }
        step(start)
      }
    }
    function paint(message="",partial=false) {
      chartSize?.disconnect();chartSize=null;
      const {tabs,paged,keepFocus}=window.ClubTools,restore=keepFocus(wrapper);
      const item=state.sample, sources=state.sources||[], points=state.points||[],saved=state.history||[];
      const header='<header class="page-head" aria-label="实测帧率操作"><button type="button" class="text-button" data-page="settings">'+icon("arrow-left")+'检测与诊断</button><div class="row-actions"><button class="button" data-player="frames">逐帧分析</button><button class="button" data-pm-refresh>'+icon("arrow-clockwise")+' 刷新</button>'+
        '<button class="primary" data-pm-capture '+(!item||state.saved||loading==="manual"?"disabled":"")+'>'+icon(state.saved?"check":"plus")+' '+(state.saved?"已保存":"保存记录")+'</button></div></header>';
      const filter='<div class="perf-filters"><label><span>游玩记录</span><select data-pm-source aria-label="游玩记录">'+sources.map(s=>opt(s.id,s.label,state.source)).join("")+
        '</select></label><label><span>查看时段</span><select data-pm-seconds aria-label="查看时段">'+
        [[30,"最近 30 秒"],[60,"最近 60 秒"],[300,"最近 5 分钟"],[0,"整场游戏"]].map(([id,t])=>opt(id,t,state.seconds)).join("")+
        '</select></label><label class="perf-follow"><input type="checkbox" class="toggle" data-pm-follow '+(follow?"checked":"")+'><span>自动刷新</span></label></div>';
      const nav=tabs("performance",[["chart","帧率走势"],["details","测量详情"],["history","已存记录"],["compare","对比记录"]],view);
      const notice=(state.warnings||[]).concat(message?[message]:[]).map(esc).join("　");
      let content="";
      if(view==="chart"){
        const cards=series.filter(([key])=>number(item?.metrics[key])).map(([key,label])=>'<div class="perf-reading"><span>'+label+'</span><b data-reading="'+key+'">'+fmt(item.metrics[key])+'</b><small>FPS</small></div>').join("");
        const m=item?.metrics;
        content=(m?'<p class="review-grade">'+esc([m.smoothness!=null?"流畅度 "+m.smoothness+" 分":"",m.timedWindows?"卡顿时段 "+m.slowWindows+" / "+m.timedWindows:"",m.generationStatus].filter(Boolean).join("　·　"))+'</p>':"")+(cards?'<div class="perf-cards">'+cards+'</div>':'')+
          (points.length?chartMarkup(points,muted,coverage(item)):
             '<p class="empty">'+(sources.length?"这段记录中还没有可读的帧率采样。":"进入游戏场景后，这里会显示实际帧率走势。")+'</p>');
      }else if(view==="details"){
        if(item){
          const entries=[item.profile,clock(item.end),duration(item.duration)].filter(Boolean);
          content='<p class="perf-subtitle">'+entries.map(esc).join('<span>·</span>')+'</p>'+
            '<dl class="perf-timings">'+metrics.slice(3).filter(([key])=>number(item.metrics[key])).map(([key,label,unit])=>'<div><dt>'+label+'</dt><dd>'+esc(value(item.metrics[key],unit))+'</dd></div>').join("")+'</dl>'+
            '<p class="help perf-cover">共 '+esc(item.count)+' 次采样，'+esc(item.physicalCount)+' 次记录显示帧率，'+esc(item.generatedCount)+' 次记录生成帧率。平均值只计算有记录的采样。</p>';
          const m=item.metrics;
          if(m.marks?.length)content+='<p class="help">'+m.marks.map(p=>esc("标记 "+p.time+(p.count?" · 前后 30 秒最低采样 "+p.minimum+" FPS":" · 此时段无采样"))).join("<br>")+"</p>";
          if(m.budgetMiB)content+='<p class="help perf-cover '+(m.overBudgetCount?'high':'')+'">显存压力最高时使用 '+fmt(m.usedMiB)+' / '+fmt(m.budgetMiB)+' MiB，'+
            (m.overBudgetCount?'有 '+fmt(m.overBudgetCount)+' 次采样超出系统预算。':'未超出系统预算。')+'</p>';
        }else content='<p class="empty">所选时段还没有测量记录。</p>';
      }else content=view==="history"?'<div data-pm-history></div>':'<div data-pm-compare></div>';
      const html=header+(sources.length?'<section class="glass panel local-panel perf-filter-panel">'+filter+'</section>':'')+
        '<section class="glass panel local-panel">'+nav+content+'</section>'+(notice?'<p class="perf-result" role="status">'+notice+'</p>':'');
      if(!partial||!updateChart(wrapper,html))wrapper.innerHTML=html;
      smoothReadings(item);
      if(view==="history")paged(wrapper.querySelector("[data-pm-history]"),"perf-history",saved,r=>'<tr><th scope="row">'+esc(clock(r.end))+'</th><td>'+esc(r.profile||"未记录")+'</td><td>'+esc(duration(r.duration))+'</td><td>'+esc(value(r.metrics.gameFps,"FPS"))+'</td><td>'+esc(value(r.metrics.presentFps,"FPS"))+'</td></tr>',{
        rows:43,table:'<thead><tr><th>时间</th><th>画面设置</th><th>时长</th><th>原始帧率</th><th>显示帧率</th></tr></thead>',empty:"保存测量结果后，可以在这里比较每次游玩。"});
      if(view==="compare")compare();
      const canvas=wrapper.querySelector("canvas");
      if(canvas){const redraw=inspectPoints(canvas,points,muted);chartSize=new ResizeObserver(()=>{if(canvas.isConnected)redraw()});chartSize.observe(canvas);redraw()}
      if(canvas&&!previousCanvas&&!ClubSurface.quiet()){
        canvas.animate([{clipPath:"inset(0 100% 0 0)"},{clipPath:"inset(0)"}],{duration:ClubSurface.times.page,easing:"ease-out"});
      }
      previousCanvas=!!canvas;
      restore();
    }
    async function load(source,seconds,capture=false,quiet=false) {
      // A manual save takes precedence over a background sample refresh.
      if(saving||!wrapper.isConnected||(loading&&quiet)||(loading==="manual"&&capture))return;
      pendingSource=source;pendingSeconds=seconds;saving=capture;
      loading=quiet?"background":"manual";const call=++seq;
      if(!quiet)wrapper.querySelector("[data-pm-capture]").disabled=true;
      if(capture)wrapper.querySelectorAll(".perf-filters select").forEach(s=>s.disabled=true);
      try{
        const next=await (capture?ops.capture:ops.refresh)(source,seconds);
        if(call!==seq||!wrapper.isConnected)return;
        const changed=JSON.stringify([next.source,next.seconds,next.sample?.id,next.saved,next.history.map(h=>h.id),next.sources,next.warnings])!==
          JSON.stringify([state.source,state.seconds,state.sample?.id,state.saved,state.history.map(h=>h.id),state.sources,state.warnings]);
        const partial=quiet&&view==="chart"&&next.source===state.source&&next.seconds===state.seconds&&
          JSON.stringify(next.sources)===JSON.stringify(state.sources);
        if(quiet&&wrapper.querySelector(".perf-chart[data-selected],.perf-plot:focus,.perf-cursor:not([hidden])"))return;
        const valuesChanged=partial&&(JSON.stringify(state.points)!==JSON.stringify(next.points)||
          JSON.stringify(state.sample?.metrics)!==JSON.stringify(next.sample?.metrics));
        state=next;
        if(changed||valuesChanged||!quiet)paint(capture?"已保存这次记录。":"",partial);
      }catch(e){if(call===seq&&wrapper.isConnected){paint(e?.message||"读取失败，请重新选择数据来源。")}}
      finally{if(call===seq){
        loading="";saving=false;pendingSource=state.source;pendingSeconds=state.seconds;
        const btn=wrapper.querySelector("[data-pm-capture]");
        if(btn)btn.disabled=!state.sample||state.saved;
      }}
    }
    wrapper.addEventListener("change",e=>{
      const t=e.target;
      if(t.hasAttribute("data-pm-follow")){follow=t.checked;return}
      if(t.hasAttribute("data-pm-source")){load(t.value,pendingSeconds);return}
      if(t.hasAttribute("data-pm-seconds")){load(pendingSource,Number(t.value));return}
      if(t.dataset.pmCompareId){if(t.dataset.pmCompareId==="a"){if(t.value===selectedB)selectedB=selectedA;selectedA=t.value}
        else {if(t.value===selectedA)selectedA=selectedB;selectedB=t.value}compare()}
    });
    wrapper.addEventListener("click",e=>{
      const b=e.target.closest("button");if(!b||b.disabled)return;
      if(b.dataset.localTab){if(!saving)window.ClubTools.switchTab(wrapper,b,()=>{view=b.dataset.localTab;paint()},".perf-chart,.perf-timings,[data-pm-history],[data-pm-compare]");return}
      if(b.hasAttribute("data-pm-capture"))load(state.source,state.seconds,true);
      if(b.hasAttribute("data-pm-refresh"))load(state.source,state.seconds);
    });
    paint();
    timer=setInterval(()=>{
      if(!wrapper.isConnected){dispose();return}
      if(wrapper.querySelector(".perf-chart[data-selected]")||!follow||document.hidden||loading||state.seconds===0||document.querySelector('.choice-button[aria-expanded="true"],dialog[open],.perf-plot:focus,.perf-cursor:not([hidden])'))return;
      load(state.source,state.seconds,false,true);
    },6000);
  }
  window.ClubPerformance = Object.freeze({mount,recent,trend});
})();

