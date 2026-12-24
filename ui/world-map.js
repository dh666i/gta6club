(() => {
  "use strict";
  const sources = ["https://clown262.github.io/gta6-map-cn/", "https://gta6map.top/"];
  const tileCache = "club-map-jpg-v1";
  let cachePromise, writes=0;
  function cacheStore(){
    return cachePromise ??= globalThis.caches?.open(tileCache).catch(()=>null);
  }
  // Only the mirror allows CORS. Keep up to 256 validated tiles across both views.
  async function cachedTile(url, signal, refresh){
    const cache=await cacheStore();
    let image=await cache?.match(url).catch(()=>null);
    if(!image || refresh){
      try{
        const response=await fetch(url,{signal,referrerPolicy:"no-referrer",credentials:"omit",
          cache:refresh?"reload":"default",redirect:"error"});
        if(!response.ok||!response.headers.get("content-type")?.startsWith("image/jpeg"))throw Error();
        const blob=await response.blob();
        if(!blob.size||blob.size>256*1024)throw Error();
        const bitmap=await createImageBitmap(blob);
        bitmap.close();
        image=new Response(blob);
        if(cache)cache.put(url,image.clone()).then(async()=>{
          if(++writes%16===1){
            const keys=await cache.keys();
            await Promise.all(keys.slice(0,Math.max(0,keys.length-240)).map(k=>cache.delete(k)));
          }
        }).catch(()=>{});
      }catch(e){ if(!image)throw e; }
    }
    return image.blob();
  }
  const filters = [
    ["all","全部",()=>true], ["eggs","彩蛋",p=>["easter-egg","vice-city-portal"].includes(p.category)],
    ["finds","收藏品",p=>["collectibles","cards"].includes(p.group)],
    ["cars","特色车",p=>p.category==="standout-vehicle"], ["safe","保险箱",p=>p.category==="safe"]
  ];
  const colors = {eggs:"#ff88bd", finds:"#ffd67a", cars:"#7ae6e1", safe:"#aaee99", all:"#cdbbff"};
  const actions = new Set(["mapCatalog","mapGPS","mapPosition","mapProgress","mapPhone","mapRoute","mapMark","mapLink","pickMapProgress","window.mapShortcut"]);
  let call, separate, dispose;
  function connect(api, standalone) {
    separate = standalone;
    const bus = new BroadcastChannel("club-local-map");
    if (!standalone) {
      call = api;
      bus.onmessage = async ({data}) => {
        if (!actions.has(data?.method)) return;
        try {
          const params = data.method === "mapLink" ? {path:""} : data.params;
          bus.postMessage({id:data.id, result:await api(data.method,params)});
        } catch (e) { bus.postMessage({id:data.id, error:e.message}); }
      };
      return;
    }
    const pending = new Map();
    const connection=crypto.randomUUID();
    let sequence = 0;
    bus.onmessage = ({data}) => {
      if (!data.method) pending.get(data.id)?.(data);
    };
    call = (method, params = {}) => new Promise((resolve,reject) => {
      const id = connection+"-"+(++sequence);
      const timeout = setTimeout(()=>{
        pending.delete(id);
        reject(new Error("地图连接超时，请重试。"));
      }, method==="pickMapProgress" ? 120000 : 45000);
      pending.set(id, response=>{
        clearTimeout(timeout);
        pending.delete(id);
        if (response.error) reject(new Error(response.error));
        else resolve(response.result);
      });
      bus.postMessage({method,params,id});
    });
  }

  function unmount() {
    dispose?.();
    dispose = null;
  }
  const distance = (p,center) => Math.hypot(p.x-center[0],p.y-center[1]);
  const meters = n => n<1000 ? Math.round(n)+" 米" : (n/1000).toFixed(1)+" 公里";
  function loadView() {
    try { return JSON.parse(localStorage.getItem("club-map-view")) || {}; }
    catch { return {}; }
  }
  function mount(main,{esc,icon,modal,notify}) {
    const button = (action,text,glyph,style="button") => '<button class="'+style+'" data-world="'+action+'">'+(glyph?icon(glyph):"")+text+'</button>';
    main.innerHTML = '<div class="page world-page"><div class="page-head" role="group" aria-label="地图操作"><div class="row-actions">'+
      '<span class="map-hotkey"></span>'+button("route","路线","map-pin")+button("phone","手机查看","share-network")+
      (separate?"":button("pop","独立窗口","arrow-square-out"))+'</div></div>'+
      '<section class="map-panel glass"><div class="map-toolbar">'+
      '<input type="search" class="search" placeholder="搜索地点、车型或区域" aria-label="搜索地图">'+
      '<div class="map-groups">'+filters.map(([key,label])=>button(key,label,"","seg")).join("")+'</div>'+
      button("options","设置","gear","text-button")+'</div>'+
      '<div class="map-content"><div class="map-canvas" tabindex="0" role="region" aria-label="游戏地图，用方向键移动，滚轮缩放，右键标记自己的位置">'+
      '<div class="map-tiles"></div><canvas></canvas><div class="map-tools">'+
      button("zoom-in","+")+button("zoom-out","−")+button("fit","全图")+button("night","夜间")+'</div>'+
      '<div class="map-status" role="status">正在加载中文点位…</div>'+
      '<div class="map-location">'+button("follow","跟随","crosshair")+button("locate","标记位置","map-pin")+'</div></div>'+
      '<aside class="map-side"><div class="map-overview"><b>地点</b><label><input type="checkbox">隐藏已收集</label></div>'+
      '<div class="map-results"></div><div class="map-pages" hidden>'+button("prev","上页")+'<span></span>'+button("next","下页")+'</div></aside></div>'+
      '<div class="map-foot"><span></span>'+button("attribution","地图来源 · gta6map.top / GTADB","info","text-button")+'</div></section></div>';
    const root=main.firstElementChild, find=s=>root.querySelector(s), field=find("input[type=search]");
    const viewport=find(".map-canvas"), tiles=find(".map-tiles"), canvas=find("canvas");
    const results=find(".map-results"), pages=find(".map-pages"), help=find(".map-status");
    const ctx=canvas.getContext("2d");
    const saved=loadView();
    let group=filters.some(f=>f[0]===saved.group)?saved.group:"eggs";
    let center=saved.center || [-3940,540], zoom=saved.zoom ?? 0, night=saved.night ?? true;
    let firstSize=true;
    let manual=saved.manual || null, follow=saved.follow ?? true, extra=!!saved.extra;
    let quiet=!!saved.quiet, category=saved.category||"", folders=saved.folders||{};
    const titleOf=p=>quiet&&!done.has(p.id)?"未探索地点":p.name;
    let hidden=!!saved.hidden, page=0, selected=null, live=null, placing=false, drag=null, hover=null;
    let stops=[];
    let state={done:[],route:[]}, places=[], visible=[], done=new Set(), pins=[], rendered=0, checking=false;
    let width=0,height=0,frame=0,lastSync=0,offline=false,dead=false;
    const here=()=>live||manual;
    const focus=()=>here()||center;
    const perPage=()=>Math.max(1,Math.floor(results.clientHeight/48));
    const scale=()=>Math.pow(2,zoom)/32;
    const fitZoom=()=>Math.log2(32*Math.min(width/15200,height/21200));
    const screen=point=>[width/2+(point[0]-center[0])*scale(),height/2-(point[1]-center[1])*scale()];
    const world=(x,y)=>[center[0]+(x-width/2)/scale(),center[1]-(y-height/2)/scale()];
    const hideToggle=find(".map-overview input");
    hideToggle.checked=hidden;
    function saveView() {
      localStorage.setItem("club-map-view",JSON.stringify({quiet,category,folders,group,center,zoom,night,manual,follow,extra,hidden,selected:selected?.id}));
    }
    function status(text) {
      help.textContent=text;
      help.hidden=!text;
    }
    function message() {
      if(!places.length)return;
      find('[data-world="locate"]').setAttribute("aria-pressed", String(placing));
      const hint=placing?"单击地图标记你的位置":live?(follow?"正在跟随玩家":"已接收游戏位置"):
        manual?"已手动定位":follow?"等待单机游戏定位，可右键标记":"右键地图标记位置";
      status(offline&&!placing?"底图加载不完整，点位仍可用":hint);
    }
    function applyState(next) {
      state=next;
      done=new Set(state.done);
      const lookup=new Map(places.map(p=>[p.id,p]));
      stops=(state.route||[]).map(id=>lookup.get(id)).filter(Boolean);
      find('[data-world="route"]').textContent="路线"+(stops.length?" · "+stops.length:"");
      const available=extra?places:places.filter(p=>!p.extra);
      find(".map-foot span").textContent=state.warning||("已收集 "+available.filter(p=>done.has(p.id)).length+" / "+available.length+
        (state.linked?" · 已同步 "+state.synced+" 处":""));
    }

    // One map unit is approximately one metre. Request only visible tiles.
    const layers=new Map();
    let refreshTiles=false;
    function loadTile(tile,key){
      const controller=new AbortController();
      const primary=sources[0]+"assets/tiles/"+key;
      const alternate=sources[1]+"assets/tiles/"+key;
      let fallback,objectUrl,failed=0,finished=false;
      const active=()=>!dead&&!finished&&layers.get(key)===tile;
      function cancel(){
        clearTimeout(timer);
        controller.abort();
        if(fallback){fallback.onload=fallback.onerror=null;fallback.removeAttribute("src")}
      }
      function show(url){
        if(!active())return;
        finished=true;
        tile.src=url;
        cancel();
      }
      function fail(){
        if(active()&&++failed===2){
          tile.hidden=true;
          offline=true;
          message();
        }
      }
      function backup(){
        if(!active()||fallback)return;
        fallback=new Image();
        fallback.referrerPolicy="no-referrer";
        fallback.onload=()=>show(alternate);
        fallback.onerror=fail;
        fallback.src=alternate;
      }
      const timer=setTimeout(backup,800);
      tile.release=()=>{
        finished=true;
        cancel();
        if(objectUrl)URL.revokeObjectURL(objectUrl);
        tile.remove();
      };
      cachedTile(primary,controller.signal,refreshTiles).then(blob=>{
        if(active())show(objectUrl=URL.createObjectURL(blob));
      }).catch(()=>{if(active()){fail();backup()}});
    }
    function drawTiles() {
      const z=Math.min(6,Math.max(0,Math.ceil(zoom)));
      const span=8192/Math.pow(2,z), size=span*scale();
      const [ox,oy]=screen([-16384,16384]);
      const needed=new Set();
      for(let x=Math.floor(-ox/size);x<Math.ceil((width-ox)/size);x++){
        for(let y=Math.floor(-oy/size);y<Math.ceil((height-oy)/size);y++){
          const left=x*span-16384,top=16384-y*span;
          if(left+span<=-12032||left>=5120||top-span>=12032||top<=-10112)continue;
          const key=z+"/"+x+"/"+y+".jpg";
          needed.add(key);
          let tile=layers.get(key);
          if(!tile){
            tile=new Image();
            tile.alt="";
            tile.referrerPolicy="no-referrer";
            tile.onerror=()=>{if(tile.isConnected){tile.hidden=true;offline=true;message()}};
            tile.onload=()=>{
              if(offline&&tile.isConnected&&![...layers.values()].some(t=>t.hidden)){
                offline=false;
                message();
              }
            };
            layers.set(key,tile);
            tiles.append(tile);
            loadTile(tile,key);
          }
          tile.style.transform="translate("+(ox+x*size)+"px,"+(oy+y*size)+"px)";
          tile.style.width=tile.style.height=(size+.5)+"px";
        }
      }
      for(const [key,tile] of layers)if(!needed.has(key)){tile.release();layers.delete(key)}
      refreshTiles=false;
      tiles.classList.toggle("night",night);
    }
    function draw() {
      frame=0;
      if(!width||!height||dead)return;
      drawTiles();
      if(!places.length)return;
      ctx.clearRect(0,0,width,height);
      if(stops.length){
        ctx.save();
        ctx.strokeStyle="#ffc970";ctx.lineWidth=3;ctx.setLineDash([7,5]);
        ctx.beginPath();
        stops.forEach((p,i)=>{
          const xy=screen([p.x,p.y]);
          if(i)ctx.lineTo(...xy);else ctx.moveTo(...xy);
        });
        ctx.stroke();ctx.restore();
      }
      const clusters=new Map();
      for(const p of visible){
        if(selected===p)continue;
        const [x,y]=screen([p.x,p.y]);
        if(x<-12||x>width+12||y<-12||y>height+12)continue;
        const key=zoom>5.5?p.id:Math.floor(x/30)+":"+Math.floor(y/30);
        const cluster=clusters.get(key);
        if(cluster){
          cluster.count++;
          cluster.x+=(x-cluster.x)/cluster.count;
          cluster.y+=(y-cluster.y)/cluster.count;
        }else clusters.set(key,{x,y,point:p,count:1});
      }
      pins=Array.from(clusters.values());
      if(selected){
        const [x,y]=screen([selected.x,selected.y]);
        pins.push({x,y,point:selected,count:1});
      }
      ctx.lineWidth=1.5;
      ctx.font='bold 11px Geist, sans-serif';
      ctx.textAlign="center";ctx.textBaseline="middle";
      for(const {x,y,point,count} of pins){
        const chosen=point===selected, checked=done.has(point.id);
        const cluster=count>1;
        const r=cluster?(count>99?15:12):(chosen||checked?9:5);
        const tint=cluster?"#e9dfff":checked?"#87e6c9":colors[point.kind];
        ctx.fillStyle=cluster?"#2a2446":tint;
        ctx.strokeStyle=cluster?tint:"#362840";
        ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.fill();ctx.stroke();
        if(chosen){
          ctx.strokeStyle="#fff";
          ctx.beginPath();ctx.arc(x,y,13,0,Math.PI*2);ctx.stroke();
        }
        if(cluster||checked){
          ctx.fillStyle=cluster?"#fff":"#092f2a";
          ctx.fillText(cluster?String(count):"✓",x,y+.5);
        }
      }
      stops.forEach((p,i)=>{
        const [x,y]=screen([p.x,p.y]);
        ctx.fillStyle="#ffce87";ctx.strokeStyle="#332440";
        ctx.beginPath();ctx.arc(x,y,10,0,Math.PI*2);ctx.fill();ctx.stroke();
        ctx.fillStyle="#271c35";ctx.fillText(i+1,x,y);
        if(!visible.includes(p))pins.push({x,y,point:p,count:1});
      });
      if(here()){
        const [x,y]=screen(here());
        ctx.fillStyle="#1885ff";ctx.strokeStyle="#fff";ctx.lineWidth=2;
        ctx.beginPath();ctx.arc(x,y,7,0,Math.PI*2);ctx.fill();ctx.stroke();
        ctx.beginPath();ctx.arc(x,y,12,0,Math.PI*2);ctx.stroke();
      }
    }
    function paint(){
      if(!frame)frame=requestAnimationFrame(draw);
    }
    function list() {
      pages.hidden=!!selected;
      const origin=focus();
      const quant=perPage(), total=Math.max(Math.ceil(visible.length/quant),1);
      page=Math.max(0,Math.min(page,total-1));
      find(".map-overview b").textContent=selected?"地点详情":(here()?"附近":"地图中心附近")+" · "+visible.length;
      results.scrollTop=0;
      if(selected){
        const p=selected,checked=done.has(p.id);
        results.innerHTML='<div class="map-card">'+button("back","返回列表","arrow-left","text-button")+
          '<div class="map-description"><h3>'+esc(titleOf(p))+'</h3><small>'+esc(p.area+" · "+p.label)+'</small>'+
          '<p>'+esc(quiet&&!checked?"到达后标记为已收集即可查看详情。":p.note||p.alias||"可在地图上查看位置。")+'</p><small class="map-distance"></small></div>'+
          '<div class="map-card-actions">'+button("mark",checked?"取消已收集":"标为已收集","check",checked?"button":"primary")+
          button("stop",stops.includes(p)?"移出路线":"加入路线","map-pin")+button("gps","游戏导航","map-pin")+button("target","定位","crosshair")+button("collect","收藏","star")+button("meet","集合点","share-network")+'</div></div>';
        updateDistance();
      }else{
        for(const p of visible)p.distance=distance(p,origin);
        visible.sort((a,b)=>a.distance-b.distance);
        results.innerHTML=visible.slice(page*quant,(page+1)*quant).map(p=>
          '<button class="map-result" data-place="'+esc(p.id)+'"><i style="background:'+colors[p.kind]+'"></i><div><b>'+
          (done.has(p.id)?"✓ ":"")+esc(titleOf(p))+'</b><small>'+esc(p.label)+' · '+meters(p.distance)+'</small></div></button>'
        ).join("")||'<p class="help">没有匹配的地点，试试换个分类或搜索词。</p>';
        pages.querySelector("span").textContent=(page+1)+" / "+total;
        pages.firstElementChild.disabled=!page;
        pages.lastElementChild.disabled=page+1>=total;
      }
      rendered=performance.now();
    }
    function updateDistance() {
      const output=find(".map-distance");
      if(output&&selected)output.textContent=(here()?"距你 ":"距地图中心 ")+meters(distance(selected,focus()));
    }
    function filter(reset=false){
      if(reset){selected=null;page=0;applyState(state)}
      const test=filters.find(f=>f[0]===group)[2], word=field.value.trim().toLowerCase();
      visible=places.filter(p=>(!category||folders[p.id]===category)&&(extra||!p.extra)&&(!hidden||!done.has(p.id))&&test(p)&&p.search.includes(word));
      for(const b of root.querySelectorAll(".map-groups button"))b.setAttribute("aria-pressed",String(b.dataset.world===group));
      find('[data-world="night"]').textContent=night?"日间":"夜间";
      find('[data-world="follow"]').setAttribute("aria-pressed",String(follow));
      list();paint();message();
    }
    function move(point,level=zoom) {
      center=[Math.max(-12032,Math.min(5120,point[0])),Math.max(-10112,Math.min(12032,point[1]))];
      zoom=Math.min(7,Math.max(-2,level));
      paint();
    }
    function detach(){
      follow=false;
      find('[data-world="follow"]').setAttribute("aria-pressed","false");
    }
    function select(point){
      selected=point;
      detach();
      move([point.x,point.y],Math.max(zoom,4));
      list();message();saveView();
    }
    function locate(x,y) {
      manual=world(x,y);
      live=null;placing=false;
      detach();filter();saveView();
    }
    function pointAt(x,y) {
      return pins.slice().reverse().find(p=>Math.hypot(p.x-x,p.y-y)<(p.count>1?15:10));
    }
    function changeZoom(delta,x=width/2,y=height/2) {
      const before=world(x,y);
      zoom=Math.min(7,Math.max(-2,zoom+delta));
      const after=world(x,y);
      move([center[0]+before[0]-after[0],center[1]+before[1]-after[1]]);
      if(!here())list();
      saveView();
    }
    canvas.onwheel=e=>{
      e.preventDefault();
      detach();
      changeZoom(e.deltaY>0?-.5:.5,e.offsetX,e.offsetY);
      message();
    };
    canvas.oncontextmenu=e=>{e.preventDefault();locate(e.offsetX,e.offsetY)};
    canvas.onpointerdown=e=>{
      if(e.button!==0)return;
      canvas.setPointerCapture(e.pointerId);
      drag={x:e.clientX,y:e.clientY,center,moved:false};
    };
    canvas.onpointermove=e=>{
      if(!drag){
        const hit=pointAt(e.offsetX,e.offsetY);
        if(hover!==hit){
          hover=hit;
          canvas.style.cursor=hit?"pointer":"grab";
          if(hit)status(hit.count>1?"放大查看 "+hit.count+" 个地点":titleOf(hit.point));
          else message();
        }
        return;
      }
      const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
      if(Math.hypot(dx,dy)<4&&!drag.moved)return;
      drag.moved=true;detach();
      move([drag.center[0]-dx/scale(),drag.center[1]+dy/scale()]);
    };
    canvas.onpointerleave=()=>{hover=null;message()};
    canvas.onpointercancel=()=>{drag=null};
    canvas.onpointerup=e=>{
      if(!drag)return;
      const moved=drag.moved;drag=null;
      if(moved){list();message();saveView();return}
      if(placing){locate(e.offsetX,e.offsetY);return}
      const pin=pointAt(e.offsetX,e.offsetY);
      if(!pin)return;
      if(pin.count>1){
        detach();move(world(pin.x,pin.y),zoom+1.5);list();message();saveView();
      }else select(pin.point);
    };
    viewport.onkeydown=e=>{
      if(e.target!==viewport)return;
      const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];
      if(delta){
        e.preventDefault();detach();
        move(center.map((n,i)=>n+delta[i]*80/scale()));list();message();saveView();
      }else if(["+","=","-"].includes(e.key))changeZoom(e.key==="-"?-1:1);
    };
    function dialog(content){
      const body=modal.querySelector("#modal-body");
      body.innerHTML=content+'<div class="row-actions"><button class="button" data-action="dismiss">关闭</button></div>';
      modal.showModal();
      return body;
    }
    async function changeRoute(points) {
      const route=await call("mapRoute",{points,previous:state.route||[]});
      if(!dead){applyState({...state,route});filter()}
    }
    function shareRoute(ids){
      if(!ids.length)throw Error("请先选择地点。");
      const value="ClubMap-"+btoa(unescape(encodeURIComponent(JSON.stringify(ids))));
      const pane=dialog('<h2>分享'+(ids.length===1?"集合点":"路线")+'</h2><p class="help">发给好友，在互动地图的「路线」里粘贴。</p><input aria-label="路线码" readonly style="width:100%"><button class="button">复制</button>');
      const input=pane.querySelector("input");input.value=value;
      const copy=()=>{input.select();pane.querySelector("button").textContent=document.execCommand("copy")?"已复制":"选中后按 Ctrl+C"};
      pane.querySelector("button").onclick=copy;copy();
    }
    function routeView(){
      const content=dialog('<h2>我的路线</h2><p class="help">分钟数按停留与距离估算。生成后替换当前路线。</p><div class="row-actions map-plan"><button class="button" data-min="-1">附近 4 处</button><button class="button" data-min="0">随机探索</button><button class="button" data-min="30">30 分钟</button><button class="button" data-min="60">60 分钟</button><button class="button" data-share>分享路线</button></div><div class="row-actions"><label><input type="checkbox" data-quiet> 无剧透</label><select data-cat aria-label="收藏分类"><option value="">所有地点</option></select></div><div class="row-actions"><input data-code placeholder="粘贴好友路线码" maxlength="12000"><button class="button" data-load>使用路线</button></div><div class="club-stops"></div>');
      const list=content.querySelector(".club-stops");
      const cat=content.querySelector("[data-cat]"),q=content.querySelector("[data-quiet]");
      for(const label of new Set(Object.values(folders)))cat.add(new Option(label,label));
      cat.value=category;q.checked=quiet;
      cat.onchange=q.onchange=()=>{quiet=q.checked;category=cat.value;saveView();filter(true);render()};
      content.addEventListener("click",async e=>{
        const b=e.target.closest("[data-min],[data-share],[data-load]");
        if(!b)return;
        try{
          if(b.hasAttribute("data-share")){modal.close();shareRoute(stops.map(p=>p.id));return}
          let ids=[];
          if(b.hasAttribute("data-load")){
            const raw=content.querySelector("[data-code]").value.trim();
            if(!raw.startsWith("ClubMap-"))throw Error("请粘贴完整路线码。");
            ids=JSON.parse(decodeURIComponent(escape(atob(raw.slice(8)))));
            const known=new Set(places.map(p=>p.id));
            if(!Array.isArray(ids)||!ids.length||ids.length>80||ids.some(id=>!known.has(id))||new Set(ids).size!==ids.length)throw Error("路线含未知或重复地点。");
          }else{
            const pool=visible.filter(p=>!done.has(p.id));
            if(!pool.length)throw Error("当前筛选没有未探索地点。");
            let left=+b.dataset.min, pos=focus();
            if(left===-1){
              ids=pool.sort((a,b)=>distance(a,pos)-distance(b,pos)).slice(0,4).map(p=>p.id);
            }
            if(!left){const p=pool[Math.floor(Math.random()*pool.length)];modal.close();select(p);return}
            while(pool.length&&left>0){
              pool.sort((a,b)=>distance(a,pos)-distance(b,pos));
              const p=pool.shift(),cost=6+distance(p,pos)/500;
              if(cost>left&&ids.length)break;
              ids.push(p.id);pos=[p.x,p.y];left-=cost;
            }
          }
          await changeRoute(ids);render();
          if(ids.length===1){modal.close();select(stops[0])}
        }catch(error){content.querySelector("p").textContent=error.message}
      });
      function render(){
        list.innerHTML=stops.map((p,i)=>'<div><button class="text-button" data-place="'+i+'">'+(i+1)+'. '+esc(titleOf(p))+'</button>'+
          '<button class="button" data-move="'+i+'" '+(i?"":"disabled")+'>上移</button><button class="button" data-remove="'+i+'">移除</button></div>').join("")||'<p class="empty">还没有添加地点</p>';
      }
      list.onclick=async e=>{
        const b=e.target.closest("button");
        if(!b||b.disabled)return;
        if(b.dataset.place!=null){modal.close();select(stops[+b.dataset.place]);return}
        const points=stops.map(p=>p.id);
        if(b.dataset.move!=null){
          const i=+b.dataset.move;
          [points[i-1],points[i]]=[points[i],points[i-1]];
        }else points.splice(+b.dataset.remove,1);
        list.inert=true;
        try{await changeRoute(points);render()}catch(err){content.querySelector("p").textContent=err.message}
        finally{list.inert=false}
      };
      render();
    }
    async function phone(){
      const point=selected;
      const code=await call("mapPhone",{id:point?.id});
      if(dead||modal.open)return;
      const body=dialog('<div class="map-qr"><h2>手机扫码查看</h2><canvas></canvas><p>'+esc(point?.name||"雷奥尼达州中文互动地图")+
        '</p><small>打开网页版，手动标记保存在这台电脑上。</small></div>');
      const qr=body.querySelector("canvas"), c=qr.getContext("2d");
      qr.width=qr.height=(code.rows.length+8)*5;
      c.fillStyle="#fff";c.fillRect(0,0,qr.width,qr.height);
      c.fillStyle="#121022";
      code.rows.forEach((line,y)=>[...line].forEach((v,x)=>{if(v==="1")c.fillRect((x+4)*5,(y+4)*5,5,5)}));
    }
    function settings(){
      const body=dialog('<h2>地图设置</h2><div class="map-options"><section><h3>收集进度</h3>'+
        '<p class="help">手动标记保存在 Club。使用 GTAVIMap Native 时，选择它旁边的 progress.json，自动同步能准确匹配的地点。手动修改优先。</p>'+
        (state.linked?'<p>已关联 · 同步 '+state.synced+' 处</p>':"")+
        button("link",state.linked?"取消关联":"关联收集记录","folder-open")+'</section>'+
        '<label><input type="checkbox" '+(extra?"checked":"")+'>显示额外版本的专属地点</label>'+
        '<section>'+button("refresh","更新地图数据","arrow-clockwise")+'</section></div>');
      body.querySelector("input").onchange=e=>{extra=e.target.checked;filter(true);saveView()};
      const link=body.querySelector("[data-world=link]");
      link.onclick=async()=>{
        link.disabled=true;
        try{
          const progress=state.linked?await call("mapLink",{path:""}):await call("pickMapProgress");
          if(!progress||dead)return;
          applyState(progress);filter();modal.close();
          notify(state.linked?"已关联，地图打开时自动同步":"已取消关联，保留手动标记");
        }catch(e){body.querySelector("p").textContent=e.message}
        finally{link.disabled=false}
      };
      body.querySelector("[data-world=refresh]").onclick=()=>{modal.close();load(true)};
    }
    field.oninput=()=>{
      if(field.value)group="all";
      filter(true);
    };
    hideToggle.onchange=()=>{hidden=hideToggle.checked;filter(true);saveView()};
    root.onclick=async e=>{
      const target=e.target.closest("button");
      if(!target||target.disabled)return;
      if(target.dataset.place){select(places.find(p=>p.id===target.dataset.place));return}
      const action=target.dataset.world;
      if(!places.length&&action!=="phone"&&action!=="attribution"&&action!=="pop")return;
      try{
        if(filters.some(f=>f[0]===action)){group=action;filter(true);saveView();return}
        switch(action){
          case "gps":{
            const out=await call("mapGPS",{id:selected.id});
            notify(out.message);break;
          }
          case "route":routeView();break;
          case "meet":shareRoute([selected.id]);break;
          case "collect":{
            const id=selected.id,pane=dialog('<h2>收藏地点</h2><input maxlength="24" placeholder="分类名，清空可移除"><button class="button">保存</button>');
            const field=pane.querySelector("input");field.value=folders[id]||"我的收藏";
            pane.querySelector("button").onclick=()=>{
              if(field.value.trim())folders[id]=field.value.trim();else delete folders[id];
              category="";saveView();filter();modal.close()
            };break
          }
          case "stop":{
            const ids=stops.map(p=>p.id);
            await changeRoute(ids.includes(selected.id)?ids.filter(id=>id!==selected.id):[...ids,selected.id]);
            break;
          }
          case "phone":await phone();break;
          case "pop":saveView();await call("window.map");break;
          case "options":settings();break;
          case "attribution":
            dialog('<h2>地图来源</h2><p class="help">中文地点与图块由 clown262 的 gta6map.top 提供。底图与部分坐标源自 GTADB.org。收集记录匹配使用 GTAVIMap Native 和 fbritoferreira 的 Open GTA 6 Map。</p>'+
              '<p class="help">Club 按用途重排分类、匹配坐标并计算直线距离。CC BY 4.0 · 来源和许可详见程序许可文件。</p>');
            break;
          case "night":night=!night;filter();break;
          case "zoom-in":changeZoom(1);break;
          case "zoom-out":changeZoom(-1);break;
          case "fit":
            detach();selected=null;
            move([-3940,540],fitZoom());list();message();break;
          case "follow":
            follow=!follow;placing=false;
            if(follow){manual=null;if(live)move(live,Math.max(zoom,3))}
            filter();break;
          case "locate":placing=!placing;message();break;
          case "prev":page--;list();break;
          case "next":page++;list();break;
          case "back":selected=null;list();paint();break;
          case "target":select(selected);break;
          case "mark":{
            const point=selected;
            target.disabled=true;
            const progress=await call("mapMark",{id:point.id,done:!done.has(point.id)});
            if(dead)return;
            applyState(progress);filter();
            notify(done.has(point.id)?"已标为收集":"已取消标记");
            break;
          }
        }
        saveView();
      }catch(err){target.disabled=false;notify(err.message,true)}
    };

    async function check(){
      if(dead||checking||document.hidden||!places.length)return;
      checking=true;
      try{
        const pos=manual?null:await call("mapPosition");
        if(dead)return;
        if(!manual&&(pos||live)&&String(pos)!==String(live)){
          const first=!live;
          live=pos;
          if(live&&follow)move(live,first?Math.max(zoom,3):zoom);
          if(!hover)message();
          if(selected)updateDistance();
          else if(first||!live||(!results.matches(":focus-within,:hover")&&performance.now()-rendered>900))list();
          paint();
        }
        if(Date.now()-lastSync>=3000){
          lastSync=Date.now();
          const current=await call("mapProgress");
          if(dead)return;
          if(current.warning!==state.warning||current.linked!==state.linked||
              current.synced!==state.synced||String(current.route)!==String(state.route)||String(current.done)!==String(state.done)){
            applyState(current);filter();
          }
        }
      }catch{if(!dead)status("暂时无法同步，等待重新连接")}
      finally{checking=false}
    }
    let loading=false;
    async function load(refresh=false){
      if(loading)return;
      loading=true;
      status(refresh?"更新地图数据中…":"正在加载中文点位…");
      try{
        const data=await call("mapCatalog",{refresh});
        if(dead)return;
        places=data.places;
        for(const p of places){
          p.kind=filters.slice(1).find(f=>f[2](p))?.[0]||"all";
          p.search=[p.name,p.alias,p.area,p.label,p.note].join(" ").toLowerCase();
        }
        if(!refresh&&saved.selected&&!field.value)selected=places.find(p=>p.id===saved.selected&&(extra||!p.extra));
        applyState(data.state);filter(refresh);
        if(refresh){
          saveView();
          reloadTiles(true);
          notify("地图数据已更新");
        }
        void check();
      }catch(e){
        if(dead)return;
        if(places.length){notify(e.message+" 已保留本地地图。",true);message()}
        else{
          status(e.message);
          results.innerHTML=button("reload","重新加载","arrow-clockwise");
          results.firstElementChild.onclick=()=>load();
        }
      }finally{loading=false}
    }
    function reloadTiles(refresh=false){
      refreshTiles=refresh;
      for(const tile of layers.values())tile.release();
      layers.clear();
      offline=false;
      message();
      paint();
    }
    function reconnect(){
      if(offline)reloadTiles();
      if(!places.length)void load();
    }
    window.addEventListener("online",reconnect);
    const observer=new ResizeObserver(()=>{
      const ratio=window.devicePixelRatio||1;
      width=viewport.clientWidth;height=viewport.clientHeight;
      if(firstSize&&width&&height){
        if(saved.zoom==null)move(center,fitZoom());
        firstSize=false;
      }
      canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
      ctx.setTransform(ratio,0,0,ratio,0,0);
      if(places.length)list();
      paint();
    });
    observer.observe(viewport);
    const timer=setInterval(check,400);
    dispose=()=>{
      dead=true;
      for(const tile of layers.values())tile.release();
      layers.clear();
      clearInterval(timer);
      observer.disconnect();
      window.removeEventListener("online",reconnect);
      cancelAnimationFrame(frame);
    };
    call("window.mapShortcut").then(ok=>{
      if(!dead)find(".map-hotkey").textContent=ok?"Ctrl + Alt + M":"快捷键被占用";
    }).catch(()=>{});
    void load();
  }
  window.ClubWorldMap={connect,mount,unmount};
})();
