// LiquidGlass renderer adapted from Amir Mushich's exported Liquid Glass component.
// https://amirmushich.com/lab/liquid-glass/tool/liquid-glass.js
// Club draws just the control bounds on a shared surface. Small buttons use a wider bevel.
(() => {
"use strict";
// WebGL 2. Positions are in top-left logical coordinates, independent of device pixels.
// Pass an image, video, or canvas to source(). Reuse the same renderer between frames.
class LiquidGlass {
  constructor(canvas) {
    const gl=this.gl=canvas.getContext('webgl2',{alpha:false,antialias:false,depth:false,preserveDrawingBuffer:false,powerPreference:"low-power"});
    if(!gl)throw Error("WebGL 2 unavailable");
    const program=this.program=gl.createProgram();
    const attach=(kind,src)=>{
      const s=gl.createShader(kind);
      gl.shaderSource(s,src);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);gl.deleteShader(s);
    };
    attach(gl.VERTEX_SHADER,`#version 300 es
    out vec2 uv;
    void main() {
      vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2);
      gl_Position=vec4(p*2.-1.,0.,1.);
      uv=vec2(p.x,1.-p.y);
    }`);
    attach(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    uniform sampler2D plate;
    uniform vec2 size,center,halfSize,viewScale,viewOffset,pointer;
    uniform float radius,bend,split,shine,softness;
    in vec2 uv;
    out vec4 pixel;

    float roundBox(vec2 p,float r){
      vec2 q=abs(p)-halfSize+r;
      return length(max(q,0.))+min(max(q.x,q.y),0.)-r;
    }
    // The two sides of a fold sample the same texel. A separate normal
    // envelope keeps that turning point smooth at the rounded corners.
    vec2 offsetAt(vec2 p,float scale){
      vec2 t=max((halfSize-abs(p))/scale,vec2(0.));
      vec2 u=pow(max(1.-t/107.,0.),vec2(4.44));
      vec2 w=exp(-t/34.)*pow(clamp((95.-t)/44.,0.,1.),vec2(1.6));
      float lengthUV=pow(dot(pow(u,vec2(2.55)),vec2(1.)),1./2.55);
      return -sign(p)*w*inversesqrt(dot(w,w)+1.e-9)*lengthUV*77.75*scale*bend;
    }
    vec2 project(vec2 u){return (u-.5)*viewScale+.5+viewOffset;}
    vec3 readAt(vec2 v){return textureLod(plate,project(v),0.).rgb;}
    // Nine bilinear taps of a prefiltered level, blended between adjacent
    // mip levels. Softness is a radius in logical pixels, independent of bend.
    vec3 frosted(vec2 v,float radiusPx){
      vec2 st=project(v);
      vec2 delta=radiusPx*viewScale/size;
      float level=log2(max(1.,delta.y*float(textureSize(plate,0).y)*.94));
      vec2 dx=vec2(delta.x*.78,0.),dy=vec2(0.,delta.y*.78);
      vec3 result=textureLod(plate,st,level).rgb*4.;
      result+=2.*(textureLod(plate,st+dx,level).rgb+textureLod(plate,st-dx,level).rgb
                +textureLod(plate,st+dy,level).rgb+textureLod(plate,st-dy,level).rgb);
      result+=textureLod(plate,st+dx+dy,level).rgb+textureLod(plate,st-dx-dy,level).rgb
             +textureLod(plate,st+dx-dy,level).rgb+textureLod(plate,st-dx+dy,level).rgb;
      return result/16.;
    }
    void main(){
      vec2 p=uv*size-center;
      float s=min(halfSize.x/141.5,halfSize.y/110.);
      float r=min(radius,min(halfSize.x,halfSize.y));
      float d=roundBox(p,r);
      float aa=max(.45,fwidth(d));
      vec3 base=readAt(uv);
      if(d>max(1.8*s,aa*1.5)){pixel=vec4(base,1.);return;}
      vec2 offs=offsetAt(p,s);
      // A capsule needs a continuous radial normal along its end caps.
      float rounded=smoothstep(.28,1.,r/min(halfSize.x,halfSize.y));
      if(rounded>0.){
        vec2 axis=max(halfSize-r,0.);
        vec2 v=p-clamp(p,-axis,axis);
        float falloff=pow(max(1.+min(d,0.)/(107.*s),0.),4.44);
        offs=mix(offs,-v/max(length(v),.001)*77.75*s*bend*falloff,rounded);
      }
      // Borrow a little extra curvature near the pointer, without moving the label.
      vec2 toLight=uv*size-pointer;
      float gleam=exp(-dot(toLight,toLight)/(halfSize.y*halfSize.y*3.));
      offs*=1.+.21*gleam;
      vec2 q=uv+(offs+.065*toLight*gleam)/size;
      vec2 chroma=offs*split*.032/size;
      vec3 lens;
      if(softness<=0.){
        lens=vec3(readAt(q+chroma).r,readAt(q).g,readAt(q-chroma).b);
      }else{
        lens=frosted(q,softness);
        if(dot(chroma,chroma)>1.e-10){
          lens.r=frosted(q+chroma,softness).r;
          lens.b=frosted(q-chroma,softness).b;
        }
      }
      float edge=max(0.,-d/s);
      float veil=.021+.011*exp(-edge/16.);
      lens=mix(lens,vec3(.91,.94,1.),veil);
      lens*=1.-.038*exp(-edge/17.);
      float coverage=1.-smoothstep(-aa*.69,aa*.69,d);
      vec3 color=mix(base,lens,coverage);
      // Feathered specular edge, weighted toward opposite corners.
      float diagonal=dot(p/halfSize,vec2(.5));
      float light=.24+.25*smoothstep(.05,.83,abs(diagonal))+.38*gleam;
      float rim=1.-smoothstep(.12*s,.78*s+aa*.68,abs(d));
      color=mix(color,vec3(1.),clamp(light*rim*shine,0.,1.));
      pixel=vec4(color,1.);
    }`);
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    this.loc=Object.fromEntries('size center halfSize radius bend split shine softness viewScale viewOffset pointer'.split(' ').map(key=>[key,gl.getUniformLocation(program,key)]));
  }
  allocate(){
    const gl=this.gl;
    this.tex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,this.tex);
    for(const axis of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,axis,gl.CLAMP_TO_EDGE);
    for(const filter of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,filter,gl.LINEAR);
  }
  source(frame){
    const g=this.gl;
    if(!this.tex)this.allocate();
    g.bindTexture(g.TEXTURE_2D,this.tex);
    g.texImage2D(g.TEXTURE_2D,0,g.RGBA,g.RGBA,g.UNSIGNED_BYTE,frame);
    this.mipsReady=false;
    return this;
  }
  draw({size,center,halfSize,radius,bend,split,shine,softness,viewScale,viewOffset,pointer}){
    const g=this.gl;
    if(softness>0&&!this.mipsReady){
      g.generateMipmap(g.TEXTURE_2D);
      this.mipsReady=true;
    }
    g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,softness>0?g.LINEAR_MIPMAP_LINEAR:g.LINEAR);
    g.viewport(0,0,g.drawingBufferWidth,g.drawingBufferHeight);
    for(const [k,v] of Object.entries({size,center,halfSize,viewScale,viewOffset,pointer}))g.uniform2fv(this.loc[k],v);
    for(const [k,v] of Object.entries({radius,bend,split,shine,softness}))g.uniform1f(this.loc[k],v);
    g.drawArrays(g.TRIANGLES,0,3);
  }
  release(){this.gl.deleteTexture(this.tex);this.tex=null}
}

// Club integration. One texture per window, no continuous draw loop.
const buffer=document.createElement("canvas");
const lenses=new Set();
const opaque=matchMedia("(forced-colors: active), (prefers-reduced-transparency: reduce)");
let frame=0,renderer,plate,photo,sourceImage,revision=0;
const coast=new Image();
coast.onload=refresh;
const noLight=[-1000,-1000];
const paused=()=>document.hidden||opaque.matches||
  document.body.matches(".map-only,.club-running,.background-window");

function forgetSource(){
  if(renderer?.tex)renderer.release();
  sourceImage=plate=null;
}
function wallpaper(image){
  photo=image;
  forgetSource();
  revision++;
  for(const lens of lenses)lens.clear();
  refresh();
}
function refresh(){
  if(paused()){
    if(frame)cancelAnimationFrame(frame);
    frame=0;
    forgetSource();
    return;
  }
  if(!frame&&lenses.size)frame=requestAnimationFrame(render);
}
function useSoftware(){
  forgetSource();
  renderer=null;
  revision++;
}
buffer.addEventListener("webglcontextlost",event=>{
  event.preventDefault();
  useSoftware();
  refresh();
});
buffer.addEventListener("webglcontextrestored",()=>{
  renderer=undefined;
  revision++;
  refresh();
});
function source(){
  const art=document.querySelector("body.immersive .art-ready:not(.surface-exit) .launch-art[data-current]");
  const image=photo||art||coast;
  if(plate&&image===sourceImage)return plate;
  if(image===coast&&!coast.src)coast.src="assets/club-coast.webp";
  const w=image.naturalWidth,h=image.naturalHeight;
  if(!w||!h)return null;
  sourceImage=image;
  revision++;
  const ratio=Math.min(1,1920/Math.max(w,h));
  let input=image;
  if(ratio<1){
    input=document.createElement("canvas");
    input.width=Math.max(1,Math.round(w*ratio));
    input.height=Math.max(1,Math.round(h*ratio));
    input.getContext("2d").drawImage(image,0,0,input.width,input.height);
  }
  try{
    if(renderer===undefined)renderer=new LiquidGlass(buffer);
    renderer?.source(input);
  }catch(_){useSoftware()}
  return plate=input;
}

// Match background-size: cover in the local coordinate system of each photograph.
// Offset metrics ignore transient CSS presses and the cover entrance animation.
function view(lens,image){
  const control=lens.parentElement;
  const cover=lens.closest(".club-starting");
  const rail=control.matches(".nav-selection");
  if(!!cover!==document.body.classList.contains("immersive"))return;
  const root=cover||(rail?document.body:lens.closest(".dashboard-hero"));
  const w=lens.offsetWidth,h=lens.offsetHeight;
  if(!root||w<2||h<2)return;
  let x=0,y=0;
  for(let el=lens;el&&el!==root;el=el.offsetParent){
    x+=el.offsetLeft;
    y+=el.offsetTop;
    if(el.offsetParent!==root){
      x+=el.offsetParent?.clientLeft||0;
      y+=el.offsetParent?.clientTop||0;
    }
  }
  if(rail)y+=new DOMMatrixReadOnly(control.style.transform||undefined).m42;
  const custom=document.body.classList.contains("photo-background");
  const alignX=cover && !custom && sourceImage?.style.objectPosition ? parseFloat(sourceImage.style.objectPosition)/100 :
    (cover||custom||rail) ? .5 : .64;
  const alignY=cover ? (custom||sourceImage===coast ? .55 : .05) : rail ? .53 : custom ? .45 : .59;
  const scale=Math.max(root.clientWidth/image.width,root.clientHeight/image.height);
  const sw=image.width*scale,sh=image.height*scale;
  const halfSize=[w/2,h/2];
  const radius=Math.min(...halfSize,parseFloat(getComputedStyle(control).borderTopLeftRadius)||0);
  const strong=control.matches(".play");
  return {
    size:[w,h],halfSize,center:halfSize,radius,pointer:lens.pointer||noLight,
    viewScale:[w/sw,h/sh],
    viewOffset:[(x+w/2-(root.clientWidth-sw)*alignX)/sw-.5,(y+h/2-(root.clientHeight-sh)*alignY)/sh-.5],
    bend:strong?1.19:.94,split:strong?1.55:.96,shine:1.36,
    softness:rail?2.8:strong?0:1.15
  };
}

// A small CPU lens for machines where WebView2 cannot create a WebGL context.
// Read only the button crop and sample it once per resize or wallpaper change.
function software(ctx,image,opts){
  const {viewScale,viewOffset,bend,split}=opts;
  const {width:w,height:h}=ctx.canvas;
  const r=Math.min(w/2,h/2,opts.radius*w/opts.size[0]);
  const crop=[image.width*viewScale[0],image.height*viewScale[1]];
  ctx.drawImage(image,image.width*(.5+viewOffset[0])-crop[0]/2,
    image.height*(.5+viewOffset[1])-crop[1]/2,...crop,0,0,w,h);
  const raw=ctx.getImageData(0,0,w,h).data,output=ctx.createImageData(w,h);
  const depth=Math.min(w,h)*.48;
  for(let j=0,k=0;j<h;j++)for(let i=0;i<w;i++,k+=4){
    const x=i+.5-w/2,y=j+.5-h/2;
    const a=Math.abs(x)-w/2+r,b=Math.abs(y)-h/2+r;
    const u=Math.max(0,a),v=Math.max(0,b),len=Math.sqrt(u*u+v*v);
    const dist=Math.max(0,r-len-Math.min(0,Math.max(a,b)));
    const dx=Math.sign(x)*(len?u/len:+(a>b)),dy=Math.sign(y)*(len?v/len:+(b>=a));
    const shift=bend*depth*.38*Math.pow(Math.max(0,1-dist/depth),4);
    for(let c=0;c<3;c++){
      const d=shift*(1+(1-c)*split*.05);
      const px=Math.max(0,Math.min(w-1,Math.round(i-d*dx)));
      const py=Math.max(0,Math.min(h-1,Math.round(j-d*dy)));
      output.data[k+c]=raw[(py*w+px)*4+c];
    }
    output.data[k+3]=255;
  }
  ctx.putImageData(output,0,0);
}
function paint(lens,image,opts){
  const ratio=Math.min(devicePixelRatio||1,renderer?2:1.25);
  const [w,h]=opts.size.map(n=>Math.round(n*ratio));
  const stamp=[revision,w,h,opts.radius,...opts.viewOffset,...opts.viewScale,...opts.pointer].join("/");
  if(lens.stamp===stamp)return;
  const out=lens.surface;
  if(out.width!==w)out.width=w;
  if(out.height!==h)out.height=h;
  const ctx=out.getContext("2d");
  if(renderer){
    try{
      if(buffer.width!==w)buffer.width=w;
      if(buffer.height!==h)buffer.height=h;
      renderer.draw(opts);
      ctx.drawImage(buffer,0,0);
    }catch(_){useSoftware()}
  }
  if(!renderer)software(ctx,image,opts);
  lens.stamp=stamp;
}
function render(){
  frame=0;
  if(paused())return;
  try{
    const image=source();
    if(!image)return;
    for(const lens of lenses){
      const opts=view(lens,image);
      if(opts)paint(lens,image,opts);
    }
  }catch(_){
    // Retain the native, high-contrast button even on a failed image decode.
    for(const lens of lenses)lens.clear();
    forgetSource();
  }
}

const sizes=new ResizeObserver(refresh);
class ClubLens extends HTMLElement{
  constructor(){
    super();
    // Only the lens host is mirrored by cloneNode. Text and actions remain native.
    this.surface=document.createElement("canvas");
    this.surface.setAttribute("part","image");
    this.surface.style.cssText="display:block;width:100%;height:100%";
    this.attachShadow({mode:"open"}).append(this.surface);
  }
  connectedCallback(){
    lenses.add(this);
    sizes.observe(this);
    refresh();
  }
  disconnectedCallback(){
    sizes.unobserve(this);
    lenses.delete(this);
  }
  light(x,y){
    this.pointer=x===undefined?null:[Math.round(x),Math.round(y)];
    if(!renderer||paused())return;
    // Reuse the pointer event's animation frame. Only redraw this small lens.
    if(!plate||!this.isConnected)return;
    try{
      const opts=view(this,plate);
      if(opts)paint(this,plate,opts);
    }catch(_){this.clear()}
  }
  clear(){this.stamp=null;this.surface.width=1;this.surface.height=1}
}
customElements.define("club-lens",ClubLens);
new MutationObserver(refresh).observe(document.body,{attributes:true,attributeFilter:["class"]});
window.addEventListener("resize",refresh);
document.addEventListener("visibilitychange",refresh);
opaque.addEventListener("change",refresh);
window.ClubLiquid={wallpaper,refresh};
})();
