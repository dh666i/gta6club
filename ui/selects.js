(() => {
 "use strict";
 // Keep functional native selects on older WebView2 runtimes.
 if(typeof HTMLElement.prototype.showPopover!=="function")return;
 let active = null, counter = 0;
 const widgets = new WeakMap();
 const list = document.createElement("div");
 list.id = "club-options";
 list.className = "glass-options";
 list.setAttribute("role", "listbox");
 list.hidden = true;
 document.body.appendChild(list);

 function close(returnFocus=false) {
   if (!active) return;
   const button=active.widget.button;
   active=null;
   if(list.isConnected && list.matches(":popover-open")){
     if(!ClubSurface.quiet()){
       const rect=ClubSurface.layoutRect(list),ghost=list.cloneNode(true);
       ghost.removeAttribute("id");ghost.removeAttribute("popover");ghost.inert=true;
       ghost.querySelectorAll("[id]").forEach(node=>node.removeAttribute("id"));
       ghost.style.cssText+=";position:fixed;margin:0;pointer-events:none;animation:none;top:"+rect.top+"px;left:"+rect.left+"px;height:"+rect.height+"px";
       list.parentNode.append(ghost);ghost.scrollTop=list.scrollTop;
       ClubSurface.motion("choice-out",ghost,[{opacity:.94},{opacity:0,transform:"translateY("+(list.dataset.side==="above"?5:-5)+"px)"}],"hover",()=>ghost.remove());
     }
     list.hidePopover();
   }
   list.hidden=true;list.replaceChildren();
   if(list.parentElement!==document.body)document.body.appendChild(list);
   button.setAttribute("aria-expanded","false");
   button.removeAttribute("aria-activedescendant");
   if (returnFocus && button.isConnected) button.focus({preventScroll:true});
 }
 function nameOf(select) {
   return select.getAttribute("aria-label") || select.labels?.[0]?.querySelector("span")?.textContent || "选项";
 }
 function sync(w) {
   const option=w.select.options[w.select.selectedIndex];
   const value=option?.textContent||"请选择";
   if(w.text.textContent!==value) w.text.textContent=value;
   w.button.title=value;
   if(w.button.disabled!==w.select.disabled)w.button.disabled=w.select.disabled;
   w.button.setAttribute("aria-label",nameOf(w.select)+"，"+value);
 }
 function enhance(select) {
   if(!select.isConnected || select.multiple || select.size>1) return;
   if(widgets.has(select)){sync(widgets.get(select));return}
   const wrap=document.createElement("span");wrap.className="choice";
   wrap.style.display="inline-flex";
   const button=document.createElement("button");button.type="button";button.className="choice-button";
   button.setAttribute("role","combobox");button.setAttribute("aria-expanded","false");button.setAttribute("aria-haspopup","listbox");
   button.setAttribute("aria-controls",list.id);
   const text=document.createElement("span");text.className="choice-value";
   const arrow=document.createElement("i");arrow.className="ic i-caret-down";arrow.setAttribute("aria-hidden","true");
   const w={select,wrap,button,text};widgets.set(select,w);
   select.before(wrap);wrap.append(select,button);button.append(text,arrow);
   select.classList.add("choice-native");select.tabIndex=-1;select.setAttribute("aria-hidden","true");
   button.addEventListener("click",e=>{e.preventDefault();if(active?.widget===w)close();else open(w)});
   select.addEventListener("club-sync",()=>sync(w));
   select.addEventListener("input",()=>sync(w));select.addEventListener("change",()=>sync(w));
   sync(w);
 }
 function selectable(index) {
   const o=active.widget.select.options[index];
   return !!o&&!o.disabled&&!o.parentElement?.disabled;
 }
 function highlight(index) {
   if(!active||!selectable(index))return;
   if(active.index===index&&list.children[index]?.classList.contains("pointed"))return;
   const previous=list.querySelector(".pointed");
   active.index=index;
   for(const node of list.children)node.classList.toggle("pointed",Number(node.dataset.index)===index);
   const item=list.children[index];
   if(item) {
     if(previous&&previous!==item&&!ClubSurface.quiet()){
       const shift=Math.max(-48,Math.min(48,previous.offsetTop-item.offsetTop));
       item.animate([{transform:"translateY("+shift+"px)",opacity:.52},{transform:"none",opacity:1}],
         {duration:ClubSurface.times.hover,easing:"ease-out",pseudoElement:"::before"});
     }
     active.widget.button.setAttribute("aria-activedescendant",item.id);
     const delta=ClubSurface.layoutRect(item),panel=ClubSurface.layoutRect(list);
     if(delta.top<panel.top+5)list.scrollTop-=panel.top+5-delta.top;
     else if(delta.bottom>panel.bottom-5)list.scrollTop+=delta.bottom-panel.bottom+5;
   }
 }
 function step(direction,end=false){
   const lim=active.widget.select.options.length;
   let i=end?(direction>0?-1:lim):active.index;
   do {i+=direction;if(i<0||i>=lim)return}while(!selectable(i)); highlight(i);
 }
 function place() {
   if(!active)return;
   // The button scales on press. Its wrapper stays at the intended anchor.
   const target=ClubSurface.layoutRect(active.widget.wrap),z=ClubSurface.zoom();
   const vw=innerWidth/z,vh=innerHeight/z;
   if(!active.widget.button.isConnected || !target.width || target.bottom<8 || target.top>vh-8){close();return}
   const margin=10,gap=5;
   list.style.width=Math.min(vw-margin*2,Math.max(target.width,active.naturalWidth))+"px";
   const width=list.offsetWidth;
   const height=Math.min(list.scrollHeight,300);
   const below=vh-target.bottom-margin-gap,above=target.top-margin-gap;
   const down=below>=height || below>=above;
   const max=Math.max(36, Math.min(300,down?below:above,vh-margin*2));
   list.style.maxHeight=max+"px";list.dataset.side=down?"below":"above";
   list.style.left=Math.max(margin,Math.min(target.left,vw-width-margin))+"px";
   list.style.top=(down?target.bottom+gap:Math.max(margin,target.top-gap-Math.min(list.offsetHeight,max)))+"px";
 }
 function open(w){
   close();
   if(w.select.disabled||!w.select.options.length)return;
   active={widget:w,index:w.select.selectedIndex,query:"",typed:0};
   const owner=w.button.closest("dialog[open]");
   (owner||document.body).appendChild(list);
   list.setAttribute("popover","manual");
   list.style.width="max-content";list.style.maxHeight="300px";
   list.setAttribute("aria-label",nameOf(w.select));list.hidden=false;w.button.setAttribute("aria-expanded","true");
   list.showPopover();
   w.button.focus({preventScroll:true});const group=++counter;
   for(const [index,opt] of Array.from(w.select.options).entries()){
     const row=document.createElement("div");row.dataset.index=String(index);row.setAttribute("role","option");
     row.setAttribute("aria-selected",String(opt.selected));row.id="club-option-"+group+"-"+index;
     if(!selectable(index))row.setAttribute("aria-disabled","true");
     const label=document.createElement("span");label.textContent=opt.textContent;
     const tick=document.createElement("i");tick.className="ic i-check";tick.setAttribute("aria-hidden","true");
     row.append(label,tick);list.append(row);
   }
   active.naturalWidth=Math.min(360,list.offsetWidth);
   place();
   if(!active)return;
   if(selectable(w.select.selectedIndex))highlight(w.select.selectedIndex);
   else step(1,true);
 }
 function choose(index) {
   if(!active||!selectable(index))return;
   const w=active.widget, was=w.select.selectedIndex;
   close(true);
   if(was===index)return;
   w.select.selectedIndex=index;sync(w);
   w.select.dispatchEvent(new Event("input",{bubbles:true}));
   w.select.dispatchEvent(new Event("change",{bubbles:true}));
 }
 list.addEventListener("pointerdown",e=>e.preventDefault());
 list.addEventListener("pointermove",e=>{const o=e.target.closest("[data-index]");if(o&&e.pointerType!=="touch")highlight(+o.dataset.index)});
 list.addEventListener("click",e=>{const o=e.target.closest("[data-index]");if(o)choose(+o.dataset.index)});
 document.addEventListener("pointerdown",e=>{if(active&&!list.contains(e.target)&&!active.widget.wrap.contains(e.target))close()},true);
 document.addEventListener("focusin",e=>{if(active && !active.widget.wrap.contains(e.target) && !list.contains(e.target))close()});
 document.addEventListener("keydown",e=>{
   const btn=e.target.closest(".choice-button");if(!btn)return;
   const w=widgets.get(btn.parentElement.querySelector("select"));if(!w)return;
   if(!active){
     if(["Enter"," ","ArrowDown","ArrowUp","Home","End"].includes(e.key)){e.preventDefault();open(w);if(e.key==="Home"||e.key==="End")step(e.key==="Home"?1:-1,true)}return;
   }
   if(active.widget!==w)return;
   if(e.key==="Tab"){close();return}
   if(e.key==="Escape"){e.preventDefault();e.stopPropagation();close(true);return}
   if(["ArrowDown","ArrowUp","Home","End","Enter"," "].includes(e.key)){
     e.preventDefault();
     if(e.key==="Enter"||e.key===" "){choose(active.index);return}
     step(["ArrowDown","Home"].includes(e.key)?1:-1,["Home","End"].includes(e.key));return;
   }
   if(!e.altKey&&!e.ctrlKey&&!e.metaKey&&e.key.length===1){
     const now=performance.now();active.query=(now-active.typed<700?active.query:"")+e.key.toLocaleLowerCase();active.typed=now;
     const idx=Array.from(w.select.options).findIndex((o,i)=>selectable(i)&&o.text.trim().toLocaleLowerCase().startsWith(active.query));
     if(idx>=0)highlight(idx);
   }
 });
 const observer=new MutationObserver(records=>{
   if(active&&(!active.widget.select.isConnected||active.widget.select.disabled))close();
   const changed=new Set();
   for(const record of records){
     const select=record.target.closest("select");
     if(select)changed.add(select);
     for(const node of record.addedNodes){
       if(node.nodeType!==Node.ELEMENT_NODE)continue;
       if(node.tagName==="SELECT")changed.add(node);
       else node.querySelectorAll("select").forEach(s=>changed.add(s));
     }
   }
   for(const select of changed)enhance(select);
 });
 for(const root of document.querySelectorAll("main,dialog")){
   observer.observe(root,{childList:true,subtree:true,attributes:true,attributeFilter:["disabled","selected"]});
   root.querySelectorAll("select").forEach(enhance);
 }
 document.querySelector("dialog").addEventListener("close",e=>{if(!e.target.open&&active?.widget.button.closest("dialog"))close()});
 ClubSurface.onLayout(place);
 document.addEventListener("scroll",e=>{if(active && e.target!==list && !list.contains(e.target))place()},true);
 document.addEventListener("visibilitychange",()=>{if(document.hidden)close()});
})();

