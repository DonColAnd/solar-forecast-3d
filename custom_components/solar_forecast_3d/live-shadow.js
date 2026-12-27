/* Local, dependency-free 3D shadow dashboard. Mesh context is illustrative;
   individual panel cells come from the forecast's actual DSM beam samples. */
const rad=v=>v*Math.PI/180;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clamp=(v,l,h)=>Math.max(l,Math.min(h,v));
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
export function sunVector(azimuth,elevation,bearing=0){
 const a=rad(azimuth+bearing),e=rad(elevation);
 return [Math.sin(a)*Math.cos(e),Math.cos(a)*Math.cos(e),Math.sin(e)];
}
export function panelPoint(m,bearing,u,v){
 const a=rad(m.azimuth+bearing),t=rad(m.tilt);
 return [m.x+u*m.width*Math.cos(a)+v*m.height*Math.sin(a)*Math.cos(t),m.y-u*m.width*Math.sin(a)+v*m.height*Math.cos(a)*Math.cos(t),m.z-v*m.height*Math.sin(t)];
}
export function panelCells(m,bearing,encoded){
 if(!encoded)return [];
 let samples;try{samples=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));}catch{return [];}
 if(![9,27].includes(samples.length)||samples.some(v=>v>100))return [];
 const nx=samples.length/3,out=[];
 for(let i=0;i<nx;i++)for(let j=0;j<3;j++){
  const u=i/nx-.5,U=(i+1)/nx-.5,v=j/3-.5,V=(j+1)/3-.5;
  out.push({transmission:samples[i*3+j],points:[[u,v],[U,v],[U,V],[u,V]].map(([x,y])=>panelPoint(m,bearing,x,y))});
 }
 return out;
}
function normalOf(points){
 const p=points[0];for(let i=1;i<points.length-1;i++){let n=cross(sub(points[i],p),sub(points[i+1],p));const a=Math.hypot(...n);if(a>1e-8){n=n.map(v=>v/a);return n[2]<0?n.map(v=>-v):n;}}return null;
}
export function shadowOnPlane(source,target,sun){
 // Clip caster to the illuminated half-space, then project along -sun.
 const n=normalOf(target);if(!n||dot(n,sun)<=1e-4)return [];
 const p=target[0],distance=q=>dot(n,sub(q,p))-.025;
 let polygon=[];
 for(let i=0;i<source.length;i++){
  const a=source[i],b=source[(i+1)%source.length],da=distance(a),db=distance(b);
  if(da>0)polygon.push(a);
  if((da>0)!==(db>0)){const f=da/(da-db);polygon.push(a.map((x,k)=>x+f*(b[k]-x)));}
 }
 if(polygon.length<3)return [];
 return polygon.map(q=>{const t=dot(n,sub(q,p))/dot(n,sun);return q.map((x,i)=>x-t*sun[i]);});
}
const poly=(points,project)=>points.map(p=>project(p).map(v=>v.toFixed(2)).join(',')).join(' ');
const finitePoint=p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite);
function faceColor(kind,night,points,sun){
 if(night)return kind==='wall'?'#394856':kind==='ground'?'#1e2b35':'#48515b';
 if(kind==='ground')return '#6d806b';
 if(kind==='wall'){const n=normalOf(points)||[0,0,0];return 'hsl(35 13% '+(54+Math.abs(dot(n,sun))*19)+'%)';}
 const n=normalOf(points)||[0,0,1];return 'hsl(211 13% '+(31+Math.max(0,dot(n,sun))*21)+'%)';
}
function cellColor(t,front,night){
 if(night)return '#28394a';if(!front)return '#4a4659';
 // Lit blue/teal and nearly black shadow; partial canopy transmittance continuous.
 const f=t/100;return 'rgb('+[Math.round(28+18*f),Math.round(35+104*f),Math.round(45+135*f)].join(',')+')';
}
const rectModule=(m,b)=>[[-.5,-.5],[.5,-.5],[.5,.5],[-.5,.5]].map(([u,v])=>panelPoint(m,b,u,v));
function insideXY(x,y,pts){
 let hit=false;for(let i=0,j=pts.length-1;i<pts.length;j=i++){const a=pts[i],b=pts[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])hit=!hit;}return hit;
}
function supportingRoof(module,roofs){
 let selected=null,best=1.5;
 for(const f of roofs){if(!insideXY(module.x,module.y,f.points))continue;const n=normalOf(f.points);if(!n||Math.abs(n[2])<.2)continue;
 const p=f.points[0],z=p[2]-(n[0]*(module.x-p[0])+n[1]*(module.y-p[1]))/n[2],d=Math.abs(module.z-z);
 if(d<best){selected=f;best=d;}}
 return selected;
}

function obstacleFaces(o){
 const ring=z=>Array.from({length:16},(_,i)=>[o.x+Math.cos(i*Math.PI/8)*o.radius,o.y+Math.sin(i*Math.PI/8)*o.radius,z]);
 const lo=ring(o.base_z),hi=ring(o.top_z),out=[{kind:'obstacle',points:hi,canopy:o.kind!=='solid'}];
 for(let i=0;i<16;i++)out.push({kind:'obstacle',points:[lo[i],lo[(i+1)%16],hi[(i+1)%16],hi[i]],canopy:o.kind!=='solid'});
 return out;
}
export function makeScene(scene,frame,angle=35,zoom=1,selected=''){
 const modules=scene.layout?.modules||[],bearing=scene.bearing||0,night=!frame?.daylight;
 const source=(scene.faces||[]).filter(f=>['roof','wall','ground'].includes(f.kind)&&Array.isArray(f.points)&&f.points.length>=3&&f.points.every(finitePoint));
 const obstacles=(scene.layout?.obstacles||[]).flatMap(obstacleFaces);
 const center=modules.length?modules.reduce((r,m)=>r.map((v,i)=>v+[m.x,m.y,m.z][i]/modules.length),[0,0,0]):[0,0,0];
 const near=source.filter(f=>f.points.some(p=>Math.hypot(p[0]-center[0],p[1]-center[1])<35));
 const extent=clamp(Math.max(12,...modules.flatMap(m=>rectModule(m,bearing).map(p=>Math.hypot(p[0]-center[0],p[1]-center[1]))))+9,18,55);
 const groundNear=near.filter(f=>f.kind==='ground').flatMap(f=>f.points.filter(p=>Math.hypot(p[0]-center[0],p[1]-center[1])<22));
 const groundZ=groundNear.length?groundNear.map(p=>p[2]).sort((a,b)=>a-b)[Math.floor(groundNear.length/2)]:center[2]-5;
 const q=rad(angle),c=Math.cos(q),s=Math.sin(q),project=([x,y,z])=>[(x-center[0])*c-(y-center[1])*s,-((x-center[0])*s+(y-center[1])*c)*.64-(z-groundZ)*.77];
 const depth=points=>points.reduce((d,p)=>d+((p[0]-center[0])*s+(p[1]-center[1])*c)*.77-(p[2]-groundZ)*.64,0)/points.length;
 const sun=sunVector(frame?.azimuth??0,frame?.elevation??0,bearing),half=extent/zoom;
 const base=[[center[0]-extent,center[1]-extent,groundZ-.04],[center[0]+extent,center[1]-extent,groundZ-.04],[center[0]+extent,center[1]+extent,groundZ-.04],[center[0]-extent,center[1]+extent,groundZ-.04]];
 const roofs=near.filter(f=>f.kind==='roof');
 const roofModules=new Map(),free=[];
 for(const m of modules){const row={kind:'module',points:rectModule(m,bearing),m},roof=supportingRoof(m,roofs);
  if(roof){if(!roofModules.has(roof))roofModules.set(roof,[]);roofModules.get(roof).push(row);}else free.push(row);}
 const faces=[...near,...obstacles,...free];
 faces.sort((a,b)=>depth(b.points)-depth(a.points)||((a.kind==='module')?1:0)-((b.kind==='module')?1:0));
 const caster=[...near.filter(f=>f.kind!=='ground'),...obstacles.filter(f=>!f.canopy)];
 const scenePrefix='shadow-';
 const defs=roofs.map((f,i)=>'<clipPath id="'+scenePrefix+i+'"><polygon points="'+poly(f.points,project)+'"/></clipPath>').join('')+'<clipPath id="shadow-ground"><polygon points="'+poly(base,project)+'"/></clipPath>';
 const draw=f=>{
  const coords=poly(f.points,project);
  if(f.kind==='module'){
   const a=frame?.modules?.[f.m.id],cells=panelCells(f.m,bearing,a?.samples);
   const title=f.m.id+' · '+(!frame?'keine Daten':night?'Nacht':!a?'Horizont fehlt':!a.front?'Sonne hinter Modulebene':a.shade.toFixed(1)+' % Direktschatten');
   return '<g data-module="'+esc(f.m.id)+'" role="button" tabindex="0" aria-label="'+esc(title)+'" class="panel"><title>'+esc(title)+'</title><polygon points="'+coords+'" fill="#28394a" stroke="#88adc7" stroke-width=".08"/>'+cells.map(cell=>'<polygon points="'+poly(cell.points,project)+'" fill="'+cellColor(cell.transmission,a.front,night)+'" stroke="#253749" stroke-width=".025"/>').join('')+'<polygon points="'+coords+'" fill="none" stroke="'+(selected===f.m.id?'#ffd36a':'#a2c2d6')+'" stroke-width="'+(selected===f.m.id?'.17':'.045')+'"/></g>';
  }
  if(f.kind==='obstacle')return '<polygon points="'+coords+'" fill="'+(f.canopy?'#67ac7d':'#ac9877')+'" fill-opacity="'+(f.canopy?.44:.95)+'" stroke="#b1c8b0" stroke-width=".04"/>';
  let shadow='';
  // Only nearest roof surfaces receive mesh shadows; visual context is not DSM.
  if(f.kind==='roof'&&!night&&roofs.indexOf(f)>=0&&Math.hypot(...f.points[0].slice(0,2))<35){
   const paths=caster.filter(g=>g!==f).map(g=>shadowOnPlane(g.points,f.points,sun)).filter(p=>p.length>=3);
   shadow='<g clip-path="url(#'+scenePrefix+roofs.indexOf(f)+')" opacity=".39">'+paths.map(p=>'<polygon fill="#101825" points="'+poly(p,project)+'"/>').join('')+'</g>';
  }
  return '<polygon points="'+coords+'" fill="'+faceColor(f.kind,night,f.points,sun)+'" stroke="#9eacb4" stroke-opacity=".46" stroke-width=".04"/>'+shadow+(roofModules.get(f)||[]).map(draw).join('');
 };
 const chunks=faces.map(draw).join('');
 const groundShadow=night?'':'<g clip-path="url(#shadow-ground)" opacity=".34">'+caster.map(f=>shadowOnPlane(f.points,base,sun)).filter(p=>p.length>=3).map(p=>'<polygon points="'+poly(p,project)+'" fill="#162332"/>').join('')+'</g>';
 const sunStart=[center[0],center[1],groundZ+.12],sunEnd=[center[0]+sun[0]*extent*.65,center[1]+sun[1]*extent*.65,groundZ+sun[2]*extent*.65];
 const p=project(sunStart),e=project(sunEnd);
 const north=sunVector(0,0,bearing),np=project([center[0]+north[0]*extent*.8,center[1]+north[1]*extent*.8,groundZ]);
 const compass='<path d="M'+p.join(' ')+' L'+np.join(' ')+'" stroke="#c1d0df" stroke-width=".08" stroke-dasharray=".35 .25" opacity=".8"/><text x="'+np[0]+'" y="'+np[1]+'" fill="#dfebef" font-size="1.1" font-weight="bold">N</text>';
 const sunlight=night?'':'<path d="M'+p.join(' ')+' L'+e.join(' ')+'" stroke="#ffe292" stroke-width=".12" stroke-dasharray=".5 .3" opacity=".9"/><circle cx="'+e[0]+'" cy="'+e[1]+'" r=".8" fill="#ffce5e" stroke="#ffedaf" stroke-width=".15"/><circle cx="'+e[0]+'" cy="'+e[1]+'" r="1.4" fill="none" stroke="#ffce5e" opacity=".35" stroke-width=".18"/>';
 return '<svg class="scene" viewBox="'+[-half,-half*.79-2,2*half,half*1.52].join(' ')+'" role="img" aria-label="Drehbare 3D-Darstellung von Gebäuden und Modulen"><defs>'+defs+'</defs><polygon points="'+poly(base,project)+'" fill="'+(night?'#263645':'#4d6460')+'" stroke="#83918b" stroke-opacity=".4" stroke-width=".08"/>'+groundShadow+compass+chunks+sunlight+'</svg>';
}
export function nearestFrame(frames,iso){
 const t=Date.parse(iso);if(!frames?.length||!Number.isFinite(t))return 0;
 let i=0;for(let j=1;j<frames.length;j++)if(Math.abs(Date.parse(frames[j].time)-t)<Math.abs(Date.parse(frames[i].time)-t))i=j;
 return i;
}
const css=`:host{display:block;color:var(--primary-text-color,#e4edf4);--muted:var(--secondary-text-color,#a5b6c8);--line:var(--divider-color,#46566b)}*{box-sizing:border-box}ha-card{overflow:hidden;display:block;border-radius:var(--ha-card-border-radius,20px);background:var(--ha-card-background,var(--card-background-color,#172433))}.shell{padding:16px;display:grid;gap:12px}.header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}.header h2{margin:0;font-size:1.28rem;letter-spacing:-.03em}.sub,.note{font-size:.77rem;line-height:1.45;color:var(--muted)}button,select,input{font:inherit;color:inherit}button,select{border:1px solid var(--line);border-radius:11px;padding:8px 12px;background:var(--secondary-background-color,#263849)}button{cursor:pointer;min-height:40px;font-weight:650}button[aria-pressed=true]{background:#196b5b;color:white;border-color:#57d3a9}button:focus-visible,select:focus-visible,input:focus-visible,.panel:focus-visible{outline:2px solid #ffc96a}.visual{position:relative;background:radial-gradient(ellipse at 70% 0%,#243c50,#101b28 80%);border-radius:14px;overflow:hidden}.scene{display:block;width:100%;height:auto;max-height:560px;touch-action:pan-y}.panel{cursor:pointer}.controls{display:flex;gap:6px;flex-wrap:wrap}.controls button{flex:1;min-width:40px}.timeline{display:grid;grid-template-columns:1fr auto;align-items:center;gap:8px}.timeline input{width:100%;accent-color:#58c6a9}.timeline strong{font-variant-numeric:tabular-nums;white-space:nowrap}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:7px}.kpi{padding:10px;border:1px solid var(--line);border-radius:12px;display:grid;gap:4px}.kpi b{font-size:1.2rem}.kpi span{font-size:.71rem;color:var(--muted)}.legend{display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:.74rem}.gradient{height:8px;min-width:60px;flex:1;border-radius:8px;background:linear-gradient(90deg,#2e8bb4,#1c232d)}.status{font-size:.75rem;color:#ffd385}.picker{max-width:100%;min-width:0}.detail{border-top:1px solid var(--line);padding-top:8px}.night{font-weight:600;color:#abc0d3}.error{color:#ffb1a3}.stage{position:relative}.badge{position:absolute;top:10px;left:10px;background:#17283bd9;color:#f1f6fc;padding:6px 9px;border-radius:8px;font-size:.73rem;pointer-events:none}@media(max-width:420px){.shell{padding:10px}.header h2{font-size:1.08rem}.kpi b{font-size:1.05rem}.controls button{padding:7px}}`;
const kpi=(title,v)=>'<div class="kpi"><b>'+esc(v)+'</b><span>'+esc(title)+'</span></div>';
class LiveShadow extends HTMLElement{
 constructor(){super();this.attachShadow({mode:'open'});this.angle=35;this.zoom=1;this.follow=true;this.index=0;this.selected='';this.generation=0;this.entries=[];this.sceneData=null;this.frames=[];this.live=null;}
 setConfig(config){clearInterval(this.timer);this.timer=null;this.config=config||{};this.id=config?.entry_id||null;this.generation++;this.sceneData=null;this.frames=[];this.live=null;this.started=false;this.render();this.start();}
 set hass(h){this._hass=h;this.start();}
 connectedCallback(){this.start();}
 disconnectedCallback(){clearInterval(this.timer);this.timer=null;this.started=false;this.generation++;}
 getCardSize(){return 7;}
 start(){if(!this._hass||!this.config||!this.isConnected||this.started)return;this.started=true;this.load();this.timer=setInterval(()=>this.refreshLive(),60000);}
 async load(){const tag=++this.generation;this.error='';this.loading=true;this.render();
  try{const entries=await this._hass.callWS({type:'solar_forecast_3d/entries'});if(tag!==this.generation)return;this.entries=entries.filter(e=>e.loaded);this.id=this.id||this.entries[0]?.entry_id;if(!this.id)throw Error('Keine aktive Solar Forecast 3D-Anlage.');
   const req=type=>this._hass.callWS({type,entry_id:this.id});
   const [scene,day,live]=await Promise.all([req('solar_forecast_3d/shadow_scene'),req('solar_forecast_3d/shadow_day'),req('solar_forecast_3d/shadow_now')]);
   if(tag!==this.generation)return;this.sceneData=scene;this.frames=day.frames;this.date=day.date;this.live=live;this.index=nearestFrame(this.frames,live.time);this.loading=false;this.render();
  }catch(e){if(tag!==this.generation)return;this.error=e.message||String(e);this.loading=false;this.render();}
 }
 async refreshLive(){if(this.loading||!this.sceneData||!this.isConnected)return;const tag=this.generation;
  try{const live=await this._hass.callWS({type:'solar_forecast_3d/shadow_now',entry_id:this.id});if(tag!==this.generation)return;this.error='';
   const civil=new Intl.DateTimeFormat('sv-SE',{timeZone:this.sceneData.timezone,year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(live.time));
   if(civil!==this.date){await this.load();return;}this.live=live;if(this.follow){this.index=nearestFrame(this.frames,live.time);this.render();}
  }catch{if(tag===this.generation){this.error='Live-Aktualisierung fehlgeschlagen; letzter Sonnenstand bleibt sichtbar.';this.render();}}
 }
 frame(){return this.follow?this.live:this.frames[this.index];}
 clock(f){return f?new Date(f.time).toLocaleTimeString('de-DE',{timeZone:this.sceneData?.timezone||'Europe/Berlin',hour:'2-digit',minute:'2-digit'}):'—';}
 render(){const root=this.shadowRoot;if(!root)return;
  const f=this.frame(),mods=this.sceneData?.layout?.modules||[],samples=mods.map(m=>[m,f?.modules?.[m.id]]),front=samples.filter(([,a])=>a?.front&&a.shade!=null),shaded=front.filter(([,a])=>a.shade>.1),mean=front.length?front.reduce((s,[,a])=>s+a.shade,0)/front.length:null,sel=samples.find(([m])=>m.id===this.selected);
  const title=esc(this.config?.title||'Live Shadow · 3D');
  root.innerHTML='<style>'+css+'</style><ha-card><div class="shell"><div class="header"><div><h2>'+title+'</h2><div class="sub">Sonnenstand & modellierter Direktschatten</div></div><select class="picker" id="entry" aria-label="PV-Anlage">'+this.entries.map(e=>'<option value="'+esc(e.entry_id)+'" '+(e.entry_id===this.id?'selected':'')+'>'+esc(e.name)+'</option>').join('')+'</select></div>'+(this.error?'<div class="error">'+esc(this.error)+'</div>':'')+(this.loading?'<div class="sub">3D-Gebäudedaten und Schatten werden geladen…</div>':'')+(!this.sceneData?'<button id="retry">Neu laden</button>':'<div class="stage"><div class="visual" id="visual">'+makeScene(this.sceneData,f,this.angle,this.zoom,this.selected)+'</div><div class="badge">'+(this.follow?'● LIVE':'ZEITVORSCHAU')+' · '+this.clock(f)+(f&&!f.daylight?' · Nacht':'')+'</div></div><div class="controls"><button id="left" aria-label="Nach links drehen">↶</button><button id="right" aria-label="Nach rechts drehen">↷</button><button id="out" aria-label="Verkleinern">−</button><button id="in" aria-label="Vergrößern">+</button><button id="reset">Ansicht</button><button id="live" aria-pressed="'+this.follow+'">● Jetzt</button></div><div class="timeline"><input id="time" type="range" min="0" max="'+Math.max(0,this.frames.length-1)+'" step="1" value="'+this.index+'" aria-label="Uhrzeit heute"><strong id="clock">'+this.clock(f)+'</strong></div><div class="legend"><span>00:00</span><span>Tagessimulation · 5-Minuten-Schritte</span><span>24:00</span></div><div class="kpis">'+kpi('Sonnenhöhe',f?f.elevation.toFixed(1)+'°':'—')+kpi('Azimut · 0° Nord',f?f.azimuth.toFixed(1)+'°':'—')+kpi('Verschattete Module',f?.daylight?shaded.length+' / '+front.length:'Nacht')+kpi('Mittlerer Direktschatten',mean==null?'—':mean.toFixed(1)+' %')+'</div><div class="legend"><span>Direktlicht</span><span class="gradient"></span><span>Schatten</span><span>Violett: Sonne hinter Paneelebene</span></div>'+(sel?'<div class="detail"><strong>'+esc(sel[0].id)+'</strong> · '+(sel[1]?.shade==null?'Kein direktes Licht':!sel[1].front?'Sonne hinter Modulebene':sel[1].shade.toFixed(1)+' % Direktschatten')+' · Datenabdeckung '+(sel[1]?Math.round(sel[1].coverage*100)+' %':'—')+'</div>':'')+'<div class="note">'+esc(this.sceneData.source)+(this.sceneData.truncated?' · Umgebung gekürzt':'')+'. Gebäudeschatten im Modell sind geometrische Orientierung; die Modulflächen zeigen DSM-Stichproben je Modul (bis zu 27) und bestätigte Hindernisse. Keine Wolken, keine Kamera oder Echtzeitmessung. '+(!this.sceneData.faces?.length?'Keine Gebäudeflächen verfügbar; nur Module dargestellt.':'')+'</div>')+'</div></ha-card>';
  const on=(id,event,fn)=>root.getElementById(id)?.addEventListener(event,fn);
  on('entry','change',e=>{this.id=e.target.value;this.sceneData=null;this.frames=[];this.live=null;this.selected='';this.follow=true;this.load();});on('retry','click',()=>this.load());
  for(const [id,delta] of [['left',-30],['right',30]])on(id,'click',()=>{this.angle=(this.angle+delta+360)%360;this.render();});
  for(const [id,delta] of [['out',-.2],['in',.2]])on(id,'click',()=>{this.zoom=clamp(this.zoom+delta,.65,2.4);this.render();});
  on('reset','click',()=>{this.angle=35;this.zoom=1;this.render();});on('live','click',()=>{this.follow=true;this.index=nearestFrame(this.frames,this.live?.time);this.error='';this.render();this.refreshLive();});
  // Do not replace the input during a drag. Update the visualization and label
  // immediately, then refresh summaries once the user releases the thumb.
  on('time','input',e=>{this.follow=false;this.index=Number(e.target.value);const v=root.getElementById('visual');v.innerHTML=makeScene(this.sceneData,this.frame(),this.angle,this.zoom,this.selected);root.getElementById('clock').textContent=this.clock(this.frame());const badge=root.querySelector('.badge');if(badge)badge.textContent='ZEITVORSCHAU · '+this.clock(this.frame())+(this.frame()?.daylight?'':' · Nacht');});
  on('time','change',()=>this.render());
  for(const p of root.querySelectorAll('[data-module]')){const select=()=>{this.selected=p.dataset.module;this.render();};p.addEventListener('click',select);p.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}});}
  const v=root.getElementById('visual');if(v){let initial=null,moved=false;v.addEventListener('pointerdown',e=>{if(e.button!==0)return;initial=[e.clientX,this.angle];moved=false;});v.addEventListener('pointermove',e=>{if(initial&&Math.abs(e.clientX-initial[0])>7){moved=true;this.angle=(initial[1]+(e.clientX-initial[0])*.65+360)%360;v.innerHTML=makeScene(this.sceneData,this.frame(),this.angle,this.zoom,this.selected);}});const end=()=>{if(initial){initial=null;if(moved)this.render();}};v.addEventListener('pointerup',end);v.addEventListener('pointerleave',end);v.addEventListener('pointercancel',end);}
 }
}
if(!customElements.get('solar-forecast-3d-live-shadow'))customElements.define('solar-forecast-3d-live-shadow',LiveShadow);
window.customCards=window.customCards||[];
if(!window.customCards.some(c=>c.type==='solar-forecast-3d-live-shadow'))window.customCards.push({type:'solar-forecast-3d-live-shadow',name:'Solar Forecast 3D: Live Shadow',description:'Drehbares LoD2-Haus, Live-Sonnenstand und Tages-Schattenverlauf pro Modul',preview:false});
