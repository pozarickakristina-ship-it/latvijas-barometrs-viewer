"""Local focus controls. The component receives one rendered image, never survey records."""
from functools import lru_cache

CSS = """
.rh-focus {font:14px Arial;color:#24374C;display:flex;flex-direction:column;gap:8px;
 height:calc(100dvh - 166px);min-height:145px;background:white}
.rh-title {font-size:18px;font-weight:600;max-height:10vh;overflow:auto}
.rh-sub {color:#506077;max-height:6vh;overflow:auto}
.rh-tools,.rh-legend {display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.rh-legend {max-height:12vh;overflow:auto;gap:6px 16px}
.rh-legend span {display:flex;align-items:center;gap:6px}
.rh-legend i {flex:none;width:12px;height:12px;border-radius:3px}
.rh-tools button,.rh-tools input {background:white;color:#314E66;font:14px Arial;min-height:32px;
 border:1px solid #CCD7E2;border-radius:7px;padding:4px 10px;box-sizing:border-box}
.rh-tools button {cursor:pointer}
.rh-tools button:hover,.rh-tools button[aria-pressed=true] {background:#E3F2F1;color:#145E62;border-color:#76B3AE}
.rh-tools input {width:86px;text-align:right}
.rh-tools small {margin-left:8px;color:#516475}
.rh-window {overflow:hidden;flex:1;min-height:0;position:relative;touch-action:none;outline-offset:1px}
.rh-window img {position:absolute;top:0;left:0;user-select:none;max-width:none;pointer-events:none}
@media (max-width:760px),(max-height:590px) {
 .rh-tools small,.rh-tools button[data-z="75"],.rh-tools button[data-z="125"] {display:none}
 .rh-title {font-size:15px}.rh-tools button {padding:3px 6px}.rh-focus {gap:4px}
}
"""
JS = """
export default function({data,parentElement}) {
  const d=parentElement.ownerDocument;
  const make=(p,tag,cls,text)=>{
    const el=d.createElement(tag);el.className=cls;
    if(text)el.textContent=text;
    p.append(el);return el;
  };
  const root=make(parentElement,'div','rh-focus');
  make(root,'div','rh-title',data.title);
  make(root,'div','rh-sub',data.subtitle);
  const tools=make(root,'div','rh-tools');
  const box=make(root,'div','rh-window');
  box.tabIndex=0;
  box.setAttribute('aria-label','Grafiks. Mērogs: + vai −. Pārvietot: bultiņas. Atiestatīt: 0.');
  const img=make(box,'img','');
  img.alt=data.title;
  img.src='data:image/svg+xml;base64,'+data.image;
  const key=make(root,'div','rh-legend');
  for(const [color,name] of data.legend){
    const span=make(key,'span','');
    make(span,'i','').style.backgroundColor=color;
    span.append(d.createTextNode(name));
  }
  if(data.note)make(root,'small','',data.note);
  let z=100,x=0,y=0,drag=null;
  const clamp=(a,b,c)=>Math.min(c,Math.max(b,a));
  const maximum=Math.max(1000,Math.ceil(data.width/3),Math.ceil(data.height/2));
  function paint() {
    const w=box.clientWidth,h=box.clientHeight;
    const k=Math.min(w/data.width,h/data.height)*z/100;
    const iw=data.width*k,ih=data.height*k;
    x=iw<=w?(w-iw)/2:clamp(x,w-iw,0);
    y=ih<=h?(h-ih)/2:clamp(y,h-ih,0);
    Object.assign(img.style,{width:iw+'px',height:ih+'px',transform:'translate('+x+'px,'+y+'px)'});
    box.style.cursor=z>100?(drag?'grabbing':'grab'):'zoom-in';
    input.value=z;
    tools.querySelectorAll('[data-z]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.z)===z)));
  }
  function zoom(next,cx=box.clientWidth/2,cy=box.clientHeight/2) {
    const old=z; z=clamp(Math.round(next)||100,10,maximum);
    x=cx-(cx-x)*z/old;y=cy-(cy-y)*z/old;paint();
  }
  function button(label,tip,fn) {
    const b=make(tools,'button','',label);b.type='button';b.title=tip;
    b.addEventListener('click',fn);return b;
  }
  for(const n of [75,100,125,150,200]){
    button(n===100?'100% · Ietilpināt':n+'%',n===100?'Rādīt visu grafiku':n+'%',()=>zoom(n)).dataset.z=n;
  }
  button('−','Samazināt',()=>zoom(z/1.2));
  const input=make(tools,'input','');
  input.type='number'; input.min=10; input.max=maximum;input.step=1;
  input.setAttribute('aria-label','Mērogs procentos');
  input.onchange=()=>zoom(Number(input.value));
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();input.blur();}};
  make(tools,'span','','%');
  button('+','Palielināt',()=>zoom(z*1.2));
  make(tools,'small','','Ritiniet, lai mainītu mērogu. Velciet, lai pārvietotu grafiku.');
  box.addEventListener('wheel',e=>{
    if(e.ctrlKey||e.metaKey||!e.deltaY)return;
    e.preventDefault();
    const r=box.getBoundingClientRect();
    zoom(z*Math.exp(-clamp(e.deltaY*(e.deltaMode?16:1),-150,150)*0.0016),e.clientX-r.left,e.clientY-r.top);
  },{passive:false});
  box.onpointerdown=e=>{
    if(e.button!==0)return;
    box.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY,x,y];box.focus({preventScroll:true});
  };
  box.onpointermove=e=>{if(drag){x=drag[2]+e.clientX-drag[0];y=drag[3]+e.clientY-drag[1];paint();}};
  box.onpointerup=e=>{
    if(drag && Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<4 && z===100){
      const r=box.getBoundingClientRect();zoom(150,e.clientX-r.left,e.clientY-r.top);
    }
    drag=null;paint();
  };
  box.onpointercancel=()=>{drag=null;paint();};
  box.ondblclick=()=>zoom(100);
  box.onkeydown=e=>{
    if(e.key==='+'||e.key==='=')zoom(z*1.2);
    else if(e.key==='-')zoom(z/1.2);
    else if(e.key==='0')zoom(100);
    else if(e.key.startsWith('Arrow')){
      x+=(e.key==='ArrowLeft'?60:e.key==='ArrowRight'?-60:0);
      y+=(e.key==='ArrowUp'?60:e.key==='ArrowDown'?-60:0);paint();
    }else return;
    e.preventDefault();
  };
  const observer=new ResizeObserver(paint);observer.observe(box);paint();
  return ()=>{observer.disconnect();root.remove();};
}
"""

@lru_cache(maxsize=1)
def focus_component():
    import streamlit as st
    return st.components.v2.component('barometer_zoom',js=JS,css=CSS)
