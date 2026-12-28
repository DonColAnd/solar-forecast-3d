/* Local, dependency-free 3D shadow dashboard. Mesh context is illustrative;
   individual panel cells come from the forecast's actual DSM beam samples. */
const rad=v=>v*Math.PI/180;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clamp=(v,l,h)=>Math.max(l,Math.min(h,v));
const COLORS=['#6ed8f1','#f5bd67','#c69bfa','#8edda6'];
export function nearbySites(sites,anchor,radius=30){
 const a=sites.find(x=>x.entry_id===anchor);if(!a)return [];
 return [a,...sites.filter(b=>b!==a&&Array.isArray(b.origin)&&Array.isArray(a.origin)&&Math.hypot(b.origin[0]-a.origin[0],b.origin[1]-a.origin[1])<=radius)].slice(0,4);
}
export function combineScenes(items){
 if(!items?.length)throw Error('Keine Anlage verfügbar.');
 const first=items[0].scene,origin=first.origin,bearing=first.bearing||0,modules=[],obstacles=[],faces=new Map(),groups=[],offsets={};
 for(const [i,{id,name,scene}] of items.entries()){
  const dx=scene.origin[0]-origin[0],dy=scene.origin[1]-origin[1];
  if(Math.hypot(dx,dy)>30)throw Error('Anlagen zu weit voneinander entfernt.');
  offsets[id]=[dx,dy];const col=COLORS[i%COLORS.length];groups.push({id,name,color:col});
  const shift=p=>[p[0]+dx,p[1]+dy,p[2]];
  for(const m of scene.layout.modules||[]) modules.push({...m,id:id+'|'+m.id,label:m.id,group:id,groupName:name,color:col,x:m.x+dx,y:m.y+dy,azimuth:(m.azimuth+(scene.bearing||0)-bearing+360)%360});
  for(const o of scene.layout.obstacles||[]){const shifted={...o,x:o.x+dx,y:o.y+dy,id:id+'|'+o.id};if(!obstacles.some(p=>p.kind===shifted.kind&&Math.hypot(p.x-shifted.x,p.y-shifted.y)<.03&&Math.abs(p.radius-shifted.radius)<.03&&Math.abs(p.base_z-shifted.base_z)<.03&&Math.abs(p.top_z-shifted.top_z)<.03))obstacles.push(shifted);}
  for(const f of scene.faces||[]){const points=f.points.map(shift);const key=f.kind+'|'+points.map(p=>p.map(t=>Math.round(t*50)).join(',')).sort().join(';');if(!faces.has(key))faces.set(key,{...f,points});}
 }
 const center=modules.reduce((r,m)=>[r[0]+m.x/modules.length,r[1]+m.y/modules.length],[0,0]);
 const mesh=[...faces.values()].sort((a,b)=>{const d=f=>Math.hypot(...f.points.reduce((r,p)=>[r[0]+(p[0]-center[0])/f.points.length,r[1]+(p[1]-center[1])/f.points.length],[0,0]));return d(a)-d(b);});
 return {...first,bearing,origin,offsets,groups,faces:mesh.slice(0,650),truncated:items.some(i=>i.scene.truncated)||mesh.length>650,source:items.every(i=>i.scene.source===first.source)?first.source:'LoD2 · teilweise gespeicherte Dachflächen',layout:{modules,obstacles}};
}
export function combineFrame(items,scene){
 const base=items[0]?.frame;if(!base)return null;
 const modules={};for(const {id,frame} of items){if(!frame)continue;const [dx,dy]=scene.offsets[id];for(const [mid,a] of Object.entries(frame.modules||{})){
  const limiter=a.limiter?{...a.limiter,point:[a.limiter.point[0]+dx,a.limiter.point[1]+dy,a.limiter.point[2]]}:null;
  modules[id+'|'+mid]={...a,limiter};
 }}
 return {...base,modules};
}
export function combineDays(items,scene){
 const by=items.map(x=>{
  let modules={};
  return {id:x.id,rows:new Map(x.day.frames.map(f=>{
   if(f.changes)modules={...modules,...f.changes};
   return [f.time,f.changes?{...f,modules}:f];
  }))};
 });
 return items[0].day.frames.map(f=>combineFrame(by.map(x=>({id:x.id,frame:x.rows.get(f.time)})),scene));
}
export function shadeStats(modules,frame){
 const rows=modules.map(m=>[m,frame?.modules?.[m.id]]),known=rows.filter(([,a])=>!!a),front=known.filter(([,a])=>a.front&&a.shade!=null),shaded=front.filter(([,a])=>a.shade>.1),rear=frame?.daylight?known.filter(([,a])=>!a.front).length:0,area=front.reduce((s,[m])=>s+m.width*m.height,0);
 return {total:modules.length,known:known.length,front:front.length,shaded:shaded.length,rear,mean:area?front.reduce((s,[m,a])=>s+a.shade*m.width*m.height,0)/area:null};
}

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
function faceColor(kind,night,points,sun,strength){
 if(night)return kind==='wall'?'#394856':kind==='ground'?'#1e2b35':'#48515b';
 if(kind==='ground')return '#6d806b';
 if(kind==='wall'){const n=normalOf(points)||[0,0,0];return 'hsl(35 13% '+(54+Math.abs(dot(n,sun))*19*strength)+'%)';}
 const n=normalOf(points)||[0,0,1];return 'hsl(211 13% '+(31+Math.max(0,dot(n,sun))*21*strength)+'%)';
}
function cellColor(t,front,night,heatmap=true){
 if(night)return '#28394a';if(!front)return '#4a4659';
 // Lit blue/teal and nearly black shadow; partial canopy transmittance continuous.
 const f=t/100;return 'rgb('+(heatmap?[Math.round(235-194*f),Math.round(142+35*f),Math.round(59+150*f)]:[Math.round(28+18*f),Math.round(35+104*f),Math.round(45+135*f)]).join(',')+')';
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
// Only render observed vegetation regions with actual ground/height evidence.
// A connected crown region may be a stand, not an individual tree.
export function vegetationTrees(scan,confirmed=[],offset=[0,0]){
 const candidates=Array.isArray(scan?.candidates)?scan.candidates:[],trees=[];
 for(const a of candidates.slice(0,40)){
  if(a.evidence==='height_spectral_with_land_cover_conflict'||a.land_cover?.kind==='built_area')continue;
  const nums=[a.x,a.y,a.ground_elevation_m,a.height_p90_m,a.equivalent_radius_m];
  if(!nums.every(Number.isFinite)||a.height_p90_m<2||a.height_p90_m>80||a.equivalent_radius_m<=0||Math.abs(a.x)>81||Math.abs(a.y)>81)continue;
  const x=a.x+offset[0],y=a.y+offset[1],radius=clamp(a.equivalent_radius_m,.5,20);
  if(confirmed.some(o=>o.kind!=='solid'&&Math.hypot(x-o.x,y-o.y)<Math.max(o.radius,radius)))continue;
  const b=a.bounds,validBounds=Array.isArray(b)&&b.length===4&&b.every(Number.isFinite)&&b[2]>b[0]&&b[3]>b[1];
  const rx=validBounds?clamp((b[2]-b[0])/2,.5,20):radius,ry=validBounds?clamp((b[3]-b[1])/2,.5,20):radius;
  trees.push({id:String(a.id||'V'),x,y,rx,ry,radius,base_z:a.ground_elevation_m,top_z:a.ground_elevation_m+a.height_p90_m,
    crownBase:a.ground_elevation_m+a.height_p90_m*.36,kind:a.leaf_type_hint==='evergreen_possible'?'evergreen':'candidate',
    candidate:true,region:a.region_kind==='canopy_region',hint:a.leaf_type_hint||'unknown'});
 }
 return trees;
}
// A small, deterministic, view-independent collection of leafy volumes and
// branches. This is purely an illustrative shape, not a reconstruction of
// the trunk, leaf state or individual trees in the height raster.
export function treeFaces(o,groundZ,month){
 const candidate=!!o.candidate,rx=o.rx||o.radius,ry=o.ry||o.radius,top=o.top_z;
 const low=candidate?o.crownBase:o.base_z;
 const ground=candidate?o.base_z:Math.min(low,groundZ);
 const h=top-low;if(![o.x,o.y,rx,ry,top,low,ground].every(Number.isFinite)||rx<=0||ry<=0||h<=0)return [];
 const season=o.leaf_start_month??5,end=o.leaf_end_month??10;
 const leafOn=season<=end?month>=season&&month<=end:month>=season||month<=end;
 const bare=!candidate&&o.kind==='deciduous'&&!leafOn,evergreen=o.kind==='evergreen';
 const label=(candidate?(o.region?'Mögliche Vegetationsgruppe':'Mögliche Baumkrone'):'Bestätigte Baumkrone')+' · '+(candidate?'Sommerdaten; Form geschätzt':bare?'Laubfrei laut Einstellung':'Form schematisch');
 const out=[],common={candidate,bare,label};
 const p=(u,v,w)=>[o.x+u*rx,o.y+v*ry,low+w*h];
 const lobe=(u,v,w,sx,sy,sz,tone)=>{
  const center=p(u,v,w);
  // All lobe envelopes are constrained to the source visual bounding box.
  const radii=[rx*Math.min(sx,1-Math.abs(u)),ry*Math.min(sy,1-Math.abs(v)),h*Math.min(sz,w,1-w)];
  if(radii.every(r=>r>.001))out.push({...common,kind:'tree-lobe',points:[center],radii,tone,evergreen});
 };
 const branch=(a,b,width,tone=0)=>out.push({...common,kind:'tree-branch',points:[a,b],width,tone});
 if(candidate)out.push({...common,kind:'tree-footprint',points:Array.from({length:32},(_,i)=>p(Math.cos(i*Math.PI/16),Math.sin(i*Math.PI/16),0)).map(q=>[q[0],q[1],ground+.025])});
 // Connected regions use a few illustrative supports, not an estimated
 // number or measured location of trunks.
 if(!o.region){
  const r=clamp(Math.min(rx,ry)*.085,.06,.65),stem=(z,f)=>Array.from({length:8},(_,i)=>[o.x+Math.cos(i*Math.PI/4)*r*f,o.y+Math.sin(i*Math.PI/4)*r*f,z]);
  const lower=stem(ground,1.22),middle=stem(low+h*.12,.72),upper=stem(low+h*(bare?.87:.60),.16);
  for(let i=0;i<8;i++){const j=(i+1)%8;out.push({...common,kind:'tree-stem',points:[lower[i],lower[j],middle[j],middle[i]],tone:i%3},{...common,kind:'tree-stem',points:[middle[i],middle[j],upper[j],upper[i]],tone:i%3});}
  if(!evergreen)for(let i=0;i<(bare?7:4);i++){
   const a=i*Math.PI*2/(bare?7:4)+.48,dx=Math.cos(a),dy=Math.sin(a),z=.26+(i%3)*.10;
   const start=p(0,0,Math.max((ground-low)/h,-.08+(i%3)*.12)),elbow=p(dx*.35,dy*.35,z+.11),end=p(dx*(bare?.83:.55),dy*(bare?.83:.55),z+(bare?.37:.16));
   branch(start,elbow,r*(bare?.77:.66),i%3);branch(elbow,end,r*.42,i%3);
   if(bare){branch(elbow,p(dx*.52-dy*.27,dy*.52+dx*.27,z+.49),r*.30,i%3);branch(end,p(dx*.91-dy*.11,dy*.91+dx*.11,Math.min(.97,z+.53)),r*.18,i%3);}
  }
 }
 if(o.region){
  const r=clamp(Math.min(rx,ry)*.045,.07,.45);
  for(const [u,v,w] of [[-.35,-.17,.29],[.32,.10,.41],[.03,.42,.25]]){
   branch([o.x+u*rx,o.y+v*ry,ground],p(u,v,w),r*1.7,1);
   branch(p(u,v,.02),p(u*.74,v*.68,w+.08),r*.75,0);
  }
 }
 if(bare)return out;
 if(evergreen){
  // Layered tapered evergreen silhouette; land-cover hint is not species ID.
  for(let i=0;i<5;i++){const w=.15+i*.18,r=.93-i*.18;
   lobe(0,0,w,r*.76,r*.76,.16,0);
   for(let j=0;j<4;j++){const a=j*Math.PI/2+i*.45;lobe(Math.cos(a)*r*.42,Math.sin(a)*r*.42,w-.018,r*.52,r*.52,.14,(j+i)%3);}
  }
 }else if(o.region){
  // Interlocking irregular canopy volumes, but no individual tree count.
  lobe(0,0,.54,.60,.63,.45,1);
  for(let i=0;i<8;i++){const a=i*Math.PI/4+.13;const w=.47+.12*Math.sin(i*2.7);lobe(Math.cos(a)*.56,Math.sin(a)*.56,w,.48,.48,.36,i%3);}
  lobe(.04,-.05,.73,.47,.49,.27,2);
 }else{
  lobe(0,0,.48,.73,.75,.45,0);
  for(let i=0;i<6;i++){const a=i*Math.PI/3+.21;const w=.44+.10*Math.sin(i*2.4);lobe(Math.cos(a)*.45,Math.sin(a)*.45,w,.54,.54,.38,i%3);}
  lobe(.04,-.07,.72,.56,.58,.28,2);
  lobe(-.27,.20,.71,.40,.42,.27,1);
 }
 return out;
}
// Exact orthographic projected ellipsoid axes and an organic, softly scalloped
// silhouette. Keeps perspective consistency for rotation and top view.
export function projectedLobe(center,radii,project,tone=0){
 const c=project(center),basis=radii.map((r,i)=>{const p=center.map((v,k)=>v+(k===i?r:0)),q=project(p);return [q[0]-c[0],q[1]-c[1]];});
 const xx=basis.reduce((s,p)=>s+p[0]**2,0),yy=basis.reduce((s,p)=>s+p[1]**2,0),xy=basis.reduce((s,p)=>s+p[0]*p[1],0),d=Math.hypot(xx-yy,2*xy);
 const a=Math.sqrt(Math.max(0,(xx+yy+d)/2)),b=Math.sqrt(Math.max(0,(xx+yy-d)/2)),t=.5*Math.atan2(2*xy,xx-yy);
 if(![...c,a,b,t].every(Number.isFinite)||b<1e-5)return '';
 const points=Array.from({length:24},(_,i)=>{const q=i*Math.PI/12,r=.955+.024*Math.sin(q*5+tone*1.6)+.019*Math.cos(q*7-tone*2.2);const u=a*r*Math.cos(q),v=b*r*Math.sin(q);return [c[0]+u*Math.cos(t)-v*Math.sin(t),c[1]+u*Math.sin(t)+v*Math.cos(t)];});
 const fmt=q=>q.map(v=>v.toFixed(3)).join(' '),mid=(a,b)=>a.map((v,i)=>(v+b[i])/2);
 return 'M'+fmt(mid(points.at(-1),points[0]))+points.map((p,i)=>' Q'+fmt(p)+' '+fmt(mid(p,points[(i+1)%points.length]))).join('')+' Z';
}
export function makeScene(scene,frame,angle=35,zoom=1,selected='',options={}){
 const modules=scene.layout?.modules||[],bearing=scene.bearing||0,night=!frame?.daylight;
 const source=(scene.faces||[]).filter(f=>['roof','wall','ground'].includes(f.kind)&&Array.isArray(f.points)&&f.points.length>=3&&f.points.every(finitePoint));
 const approved=scene.layout?.obstacles||[];
 const obstacles=approved.filter(o=>o.kind==='solid').flatMap(obstacleFaces);
 const center=modules.length?modules.reduce((r,m)=>r.map((v,i)=>v+[m.x,m.y,m.z][i]/modules.length),[0,0,0]):[0,0,0];
 const near=source.filter(f=>f.points.some(p=>Math.hypot(p[0]-center[0],p[1]-center[1])<35));
 const candidateTrees=(scene.vegetation||[]).filter(o=>Math.hypot(o.x-center[0],o.y-center[1])<42);
 const allTrees=options.trees===false?[]:[...approved.filter(o=>o.kind!=='solid'),...candidateTrees];
 const extent=clamp(Math.max(12,...modules.flatMap(m=>rectModule(m,bearing).map(p=>Math.hypot(p[0]-center[0],p[1]-center[1]))))+9,allTrees.length?25:18,55);
 const groundNear=near.filter(f=>f.kind==='ground').flatMap(f=>f.points.filter(p=>Math.hypot(p[0]-center[0],p[1]-center[1])<22));
 const groundZ=groundNear.length?groundNear.map(p=>p[2]).sort((a,b)=>a-b)[Math.floor(groundNear.length/2)]:center[2]-5;
 const q=rad(angle),c=Math.cos(q),s=Math.sin(q),pitch=rad(options.top?90:48),sp=Math.sin(pitch),cp=Math.cos(pitch),project=([x,y,z])=>[(x-center[0])*c-(y-center[1])*s,-((x-center[0])*s+(y-center[1])*c)*sp-(z-groundZ)*cp];
 const depth=points=>points.reduce((d,p)=>d+((p[0]-center[0])*s+(p[1]-center[1])*c)*cp-(p[2]-groundZ)*sp,0)/points.length;
 const sun=sunVector(frame?.azimuth??0,frame?.elevation??0,bearing),half=extent/zoom;
 const base=[[center[0]-extent,center[1]-extent,groundZ-.04],[center[0]+extent,center[1]-extent,groundZ-.04],[center[0]+extent,center[1]+extent,groundZ-.04],[center[0]-extent,center[1]+extent,groundZ-.04]];
 const roofs=near.filter(f=>f.kind==='roof');
 const roofModules=new Map(),free=[];
 for(const m of modules){const row={kind:'module',points:rectModule(m,bearing),m},roof=supportingRoof(m,roofs);
  if(roof){if(!roofModules.has(roof))roofModules.set(roof,[]);roofModules.get(roof).push(row);}else free.push(row);}
 const month=frame?.time?Number(new Intl.DateTimeFormat('en',{timeZone:scene.timezone||'Europe/Berlin',month:'numeric'}).format(new Date(frame.time))):7;
 const trees=allTrees.flatMap(o=>treeFaces(o,groundZ,month));
 const faces=[...near,...obstacles,...trees,...free];
 faces.sort((a,b)=>depth(b.points)-depth(a.points)||((a.kind==='module')?1:0)-((b.kind==='module')?1:0));
 // Cast from the entire loaded mesh. A low winter sun can project a
 // building outside the visible radius onto the array's roof.
 const caster=[...source.filter(f=>f.kind!=='ground'),...obstacles];
 const crowns=approved.filter(o=>o.kind!=='solid').map(o=>{
  const start=o.leaf_start_month??5,end=o.leaf_end_month??10;
  const leaf=start<=end?month>=start&&month<=end:month>=start||month<=end;
  const transmission=o.kind==='evergreen'||leaf?o.leaf_on_transmission:o.leaf_off_transmission;
  return {faces:obstacleFaces(o),opacity:clamp(1-(transmission??1),0,1)};
 });
 const bounds=pts=>[0,1,2].map(k=>[Math.min(...pts.map(p=>p[k])),Math.max(...pts.map(p=>p[k]))]);
 const boxes=new Map(caster.map(g=>[g,bounds(g.points)]));
 function shadows(points,id,receiver){
  if(night)return '';
  const normal=normalOf(points);
  if(!normal||dot(normal,sun)<=1e-4)return '';
  const strength=contrastAt(frame,normal);
  if(strength<=0)return '';
  const box=bounds(points);
  // Intersect intervals of possible travel along the solar ray.
  const reaches=g=>{
   if(g===receiver)return false;
   const b=boxes.get(g);let lo=0,hi=Infinity;
   for(let k=0;k<3;k++){
    const a=b[k][0]-box[k][1],z=b[k][1]-box[k][0],v=sun[k];
    if(Math.abs(v)<1e-9){if(a>0||z<0)return false;continue;}
    lo=Math.max(lo,(v>0?a:z)/v);hi=Math.min(hi,(v>0?z:a)/v);
    if(hi<lo)return false;
   }
   return true;
  };
  const mask=faces=>faces.map(g=>shadowOnPlane(g.points,points,sun)).filter(p=>p.length>=3)
   .map(p=>'<polygon points="'+poly(p,project)+'"/>').join('');
  const layers=mask(caster.filter(reaches))+crowns.map(c=>'<g opacity="'+c.opacity+'">'+mask(c.faces)+'</g>').join('');
  return '<g fill="#071326" clip-path="url(#'+id+')" opacity="'+(.69*strength).toFixed(3)+'">'+layers+'</g>';
 }
 const scenePrefix='shadow-';
 const defs=roofs.map((f,i)=>'<clipPath id="'+scenePrefix+i+'"><polygon points="'+poly(f.points,project)+'"/></clipPath>').join('')+'<clipPath id="shadow-ground"><polygon points="'+poly(base,project)+'"/></clipPath>';
 const palette=night?[['#536f55','#304d3f','#1f3a32'],['#638264','#3c5a48','#284336'],['#73906b','#48664e','#2c4635']]:[['#94b576','#507e49','#2d573b'],['#a3c68a','#628d52','#38683e'],['#b4cf91','#789e5c','#467345']];
 const sunP=project(sun),zeroP=project([0,0,0]),light=night?[-.3,-.4]:[sunP[0]-zeroP[0],sunP[1]-zeroP[1]];
 const l=Math.max(.001,Math.hypot(...light)),gx=50+26*light[0]/l,gy=50+26*light[1]/l;
 const pines=night?[['#536f55','#304d3f','#1f3a32'],['#638264','#3c5a48','#284336'],['#73906b','#48664e','#2c4635']]:[['#7ca37b','#3e714f','#234735'],['#89b28a','#52845b','#29533a'],['#a0c19a','#659466','#365d42']];
 const foliageDefs=[...palette,...pines].map((col,i)=>'<radialGradient id="tree-leaf-'+i+'" cx="'+gx+'%" cy="'+gy+'%" r="74%"><stop offset="0%" stop-color="'+col[0]+'"/><stop offset="60%" stop-color="'+col[1]+'"/><stop offset="100%" stop-color="'+col[2]+'"/></radialGradient>').join('');

 const draw=f=>{
  const coords=poly(f.points,project);
  if(f.kind==='module'){
   const a=frame?.modules?.[f.m.id],cells=panelCells(f.m,bearing,a?.samples);
   const strength=contrastAt(frame,sunVector(f.m.azimuth-bearing,90-f.m.tilt));
   const title=(f.m.groupName?f.m.groupName+' · ':'')+(f.m.label||f.m.id)+' · '+(!frame?'keine Daten':night?'Nacht':!a?'Horizont fehlt':!a.front?'Sonne hinter Modulebene':a.shade.toFixed(1)+' % Direktschatten');
   return '<g data-module="'+esc(f.m.id)+'" role="button" tabindex="0" aria-label="'+esc(title)+'" class="panel"><title>'+esc(title)+'</title><polygon points="'+coords+'" fill="#28394a" stroke="#88adc7" stroke-width=".08"/>'+cells.map(cell=>'<polygon points="'+poly(cell.points,project)+'" fill="'+cellColor(options.heatmap===false?30+(cell.transmission-30)*strength:cell.transmission,a.front,night,options.heatmap!==false)+'" stroke="#253749" stroke-opacity=".48" stroke-width=".014"/>').join('')+'<polygon points="'+coords+'" fill="none" stroke="'+(selected===f.m.id?'#fff5b4':f.m.color||'#a2c2d6')+'" stroke-width="'+(selected===f.m.id?'.18':'.075')+'"/></g>';
  }
  const treeData=' data-tree="'+(f.candidate?'candidate':'confirmed')+'" pointer-events="none"';
  if(f.kind==='tree-lobe'){
   const path=projectedLobe(f.points[0],f.radii,project,f.tone);
   if(!path)return '';
   return '<path'+treeData+' data-tree-part="crown" d="'+path+'" fill="url(#tree-leaf-'+(f.tone+(f.evergreen?3:0))+')" fill-opacity="'+(f.candidate?.82:.97)+'" stroke="'+(night?'#263c31':'#3e6844')+'" stroke-opacity=".27" stroke-width=".025"><title>'+esc(f.label)+'</title></path>';
  }
  if(f.kind==='tree-stem'){
   const cols=night?['#594c3d','#766650','#40382e']:['#8e7456','#b0936c','#6a5039'];
   return '<polygon'+treeData+' data-tree-part="trunk" points="'+coords+'" fill="'+cols[f.tone]+'" fill-opacity=".92" stroke="#483b2d" stroke-width=".025"><title>'+esc(f.label)+'</title></polygon>';
  }
  if(f.kind==='tree-branch'){
   const a=project(f.points[0]),b=project(f.points[1]);
   return '<path'+treeData+' data-tree-part="branch" d="M'+a.join(' ')+' L'+b.join(' ')+'" fill="none" stroke="'+(night?'#71624e':'#8e7456')+'" stroke-width="'+f.width+'" stroke-linecap="round"><title>'+esc(f.label)+'</title></path>';
  }
  if(f.kind==='tree-footprint')return '<polygon'+treeData+' data-tree-part="footprint" points="'+coords+'" fill="none" stroke="#bce9ad" stroke-opacity=".75" stroke-width=".065" stroke-dasharray=".22 .18"><title>'+esc(f.label)+'</title></polygon>';
  if(f.kind==='obstacle')return '<polygon points="'+coords+'" fill="'+(f.canopy?'#67ac7d':'#ac9877')+'" fill-opacity="'+(f.canopy?.44:.95)+'" stroke="#b1c8b0" stroke-width=".04"/>';
  let shadow='';
  if(f.kind==='roof')shadow=shadows(f.points,scenePrefix+roofs.indexOf(f),f);
  return '<polygon points="'+coords+'" fill="'+faceColor(f.kind,night,f.points,sun,contrastAt(frame,normalOf(f.points)||[0,0,1]))+'" stroke="#9eacb4" stroke-opacity=".46" stroke-width=".04"/>'+shadow+(roofModules.get(f)||[]).map(draw).join('');
 };
 const chunks=faces.map(draw).join('');
 const groundShadow=shadows(base,'shadow-ground');
 // A direction diagram centred on the array, scaled to stay visible at any zoom.
 const p=project(center);
 const sunPoint=vec=>project(center.map((v,k)=>v+vec[k]*half*.41));
 const e=sunPoint(sun);
 const path=(options.track||[]).filter((f,i)=>i%10===0&&f.daylight)
  .map(f=>sunPoint(sunVector(f.azimuth,f.elevation,bearing)).join(',')).join(' ');
 const arc=path?'<polyline points="'+path+'" stroke="#ffe0a0" fill="none" stroke-dasharray="3 5" vector-effect="non-scaling-stroke" stroke-width="1.5" opacity=".65" pointer-events="none"/>':'';
 const north=sunVector(0,0,bearing),np=project([center[0]+north[0]*half*.39,center[1]+north[1]*half*.39,center[2]]);
 const gp=project([center[0],center[1],groundZ+.12]);
 const compass='<path d="M'+gp.join(' ')+' L'+np.join(' ')+'" stroke="#c1d0df" stroke-width=".08" stroke-dasharray=".35 .25" opacity=".8"/><text x="'+np[0]+'" y="'+np[1]+'" fill="#dfebef" font-size="1.1" font-weight="bold">N</text>';
 const sunlight=night?'':'<g pointer-events="none" opacity="'+(.25+.75*contrastAt(frame,[0,0,1]))+'"><path d="M'+p.join(' ')+' L'+e.join(' ')+'" stroke="#ffe292" stroke-width=".12" stroke-dasharray=".5 .3" opacity=".9"/><circle cx="'+e[0]+'" cy="'+e[1]+'" r=".8" fill="#ffce5e" stroke="#ffedaf" stroke-width=".15"/><circle cx="'+e[0]+'" cy="'+e[1]+'" r="1.4" fill="none" stroke="#ffce5e" opacity=".35" stroke-width=".18"/></g>';
 const markers=[];
 if(options.markers!==false&&!night){for(const m of modules){const a=frame?.modules?.[m.id],lim=a?.limiter;if(!a?.front||!lim||!finitePoint(lim.point))continue;const pos=lim.point;
  if(Math.hypot(pos[0]-center[0],pos[1]-center[1])>48)continue;
  const prior=markers.find(x=>Math.hypot(x.pos[0]-pos[0],x.pos[1]-pos[1])<1.6&&Math.abs(x.pos[2]-pos[2])<3);
  if(prior){prior.count++;if(m.id===selected){prior.pos=pos;prior.selected=m;}}else markers.push({pos,count:1,selected:m.id===selected?m:null});
 }}
 const marks=markers.map(mark=>{const [x,y]=project(mark.pos),r=mark.selected?.55:.35;let line='';if(mark.selected){const q=project([mark.selected.x,mark.selected.y,mark.selected.z]);line='<path d="M'+q.join(' ')+' L'+x+' '+y+'" stroke="#ffc46a" stroke-dasharray=".32 .16" stroke-width=".12"/>';}
 return line+'<g><title>DOM-Höhenpunkt · '+mark.count+' Modul(e), Objektart unbekannt</title><path d="M'+x+' '+(y-r)+' L'+(x+r)+' '+y+' L'+x+' '+(y+r)+' L'+(x-r)+' '+y+' Z" fill="#ffb45c" stroke="#fff1cd" stroke-width=".065"/><circle cx="'+x+'" cy="'+y+'" r="'+(r+.27)+'" fill="none" stroke="#ffb45c" opacity=".65" stroke-width=".07"/></g>';}).join('');
 // Fit the house/module envelope instead of arbitrarily centring on the ground.
 const focal=modules.flatMap(m=>rectModule(m,bearing)).map(project),cx=focal.length?(Math.min(...focal.map(p=>p[0]))+Math.max(...focal.map(p=>p[0])))/2:0,cy=focal.length?(Math.min(...focal.map(p=>p[1]))+Math.max(...focal.map(p=>p[1])))/2:0;
 const vh=half*1.21;return '<svg class="scene" preserveAspectRatio="xMidYMid meet" viewBox="'+[cx-half,cy-vh*.49,2*half,vh].join(' ')+'" role="img" aria-label="Drehbare 3D-Darstellung von Gebäuden, Modulen und Vegetationsregionen"><defs>'+defs+foliageDefs+'</defs><polygon points="'+poly(base,project)+'" fill="'+(night?'#263645':'#4d6460')+'" stroke="#83918b" stroke-opacity=".4" stroke-width=".08"/>'+groundShadow+compass+chunks+marks+arc+sunlight+'</svg>';
}
export function nearestFrame(frames,iso){
 const t=Date.parse(iso);if(!frames?.length||!Number.isFinite(t))return 0;
 let i=0;for(let j=1;j<frames.length;j++)if(Math.abs(Date.parse(frames[j].time)-t)<Math.abs(Date.parse(frames[i].time)-t))i=j;
 return i;
}
const css=`.shell .controls{display:grid;grid-template-columns:repeat(4,minmax(32px,1fr)) repeat(2,minmax(73px,1.35fr));gap:4px}.shell .controls button{padding:5px 2px;min-width:0;font-size:.84rem}.shell .controls button:nth-child(-n+4){font-size:1.12rem}.shell .smallbuttons{display:grid;grid-template-columns:1fr 1fr}.smallbuttons button{white-space:nowrap}.shell .smallbuttons button{padding:5px 2px}.shell .band.plot{margin-bottom:3px}.shell .band.plot svg{border-radius:8px}.ticks{margin-left:calc(24% + 8px);display:flex;justify-content:space-between;color:var(--muted);font-size:.68rem}.bands svg{shape-rendering:geometricPrecision}.bands rect{shape-rendering:crispEdges}.shell{container-type:inline-size}@container(min-width:450px){.shell .smallbuttons{display:flex}}@container(max-width:305px){.shell .controls{grid-template-columns:repeat(4,1fr)}.shell .controls button:nth-child(n+5){grid-column:span 2}}:host .sky{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}.sky .kpi{padding:9px 7px;background:#769eb710;align-content:start}.sky .kpi b{font-size:clamp(.88rem,3vw,1.15rem);font-variant-numeric:tabular-nums}.sky .kpi:nth-child(2) b{color:#25afbf}.sky .kpi:last-child b{color:#ee964d}.band.plot svg{height:64px;background:#142332}.band span{overflow:hidden;text-overflow:ellipsis}.bands .band{grid-template-columns:24% 1fr}.shell .timeline{grid-template-columns:24% 1fr}.shell .time-labels{margin-left:calc(24% + 8px)}.timeline input{margin:0}.band svg{background:#162632}.shell{min-width:0;grid-template-columns:minmax(0,1fr)}.note summary{cursor:pointer}:host{display:block;color:var(--primary-text-color,#e4edf4);--muted:var(--secondary-text-color,#a5b6c8);--line:var(--divider-color,#46566b)}*{box-sizing:border-box}ha-card{overflow:hidden;display:block;border-radius:var(--ha-card-border-radius,20px);background:var(--ha-card-background,var(--card-background-color,#172433))}.shell{padding:16px;display:grid;gap:12px;max-width:1120px;margin:0 auto}.header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}.header h2{margin:0;font-size:1.28rem;letter-spacing:-.03em}.sub,.note{font-size:.77rem;line-height:1.45;color:var(--muted)}button,select,input{font:inherit;color:inherit}button,select{border:1px solid var(--line);border-radius:11px;padding:8px 12px;background:var(--secondary-background-color,#263849)}button{cursor:pointer;min-height:40px;font-weight:650}button[aria-pressed=true]{background:#196b5b;color:white;border-color:#57d3a9}button:focus-visible,select:focus-visible,input:focus-visible,.panel:focus-visible{outline:2px solid #ffc96a}.visual{position:relative;background:radial-gradient(ellipse at 70% 0%,#243c50,#101b28 80%);border-radius:14px;overflow:hidden}.scene{display:block;width:100%;height:auto;max-height:500px;touch-action:pan-y}.panel{cursor:pointer}.controls{display:flex;gap:6px;flex-wrap:wrap}.controls button{flex:1;min-width:40px}.timeline{display:grid;grid-template-columns:minmax(80px,125px) 1fr;align-items:center;gap:8px}.time-labels{margin-left:133px}.time-labels span:nth-child(2){text-align:center;flex:1}.timeline input{width:100%;accent-color:#58c6a9}.timeline strong{font-variant-numeric:tabular-nums;white-space:nowrap}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:7px}.kpi{padding:10px;border:1px solid var(--line);border-radius:12px;display:grid;gap:4px}.kpi b{font-size:1.2rem}.kpi span{font-size:.71rem;color:var(--muted)}.legend{display:flex;justify-content:space-between;gap:8px;align-items:center;flex-wrap:wrap;color:var(--muted);font-size:.74rem}.gradient{height:8px;min-width:60px;flex:1;border-radius:8px;background:linear-gradient(90deg,#29b1d1,#eb8e3b)}.status{font-size:.75rem;color:#ffd385}.picker{max-width:100%;min-width:0}.detail{border-top:1px solid var(--line);padding-top:8px}.night{font-weight:600;color:#abc0d3}.error{color:#ffb1a3}.stage{position:relative}.bands{display:grid;gap:5px}.band{display:grid;grid-template-columns:minmax(80px,125px) 1fr;align-items:center;gap:8px;font-size:.73rem}.band svg{width:100%;height:12px;border-radius:4px;display:block}.arrayrow{display:flex;align-items:center;justify-content:space-between;gap:6px;border:1px solid var(--line);border-radius:11px;padding:8px 10px;font-size:.79rem;flex-wrap:wrap}.arrayrow b{font-size:.92rem}.legend .marker{color:#ffb45c}.smallbuttons{display:flex;flex-wrap:wrap;gap:6px}.smallbuttons button{font-size:.75rem;min-height:34px;padding:6px 9px}.note strong{color:var(--primary-text-color)}.badge{position:absolute;top:10px;left:10px;background:#17283bd9;color:#f1f6fc;padding:6px 9px;border-radius:8px;font-size:.73rem;pointer-events:none}@media(max-width:420px){.shell{padding:10px}.header h2{font-size:1.08rem}.kpi b{font-size:1.05rem}.controls button{padding:7px}.timeline,.band{grid-template-columns:90px 1fr}.time-labels{margin-left:98px}.time-labels span:nth-child(2){display:none}}`;
// Radiation is a preceding-hour mean. Cloud cover is instantaneous.
// Keep gaps explicit and never multiply the all-sky DNI by cloud cover.
export function weatherAt(time, hours){
 const t=Date.parse(time), hour=3600000, start=Math.floor(t/hour)*hour;
 const left=hours.get(start), right=hours.get(start+hour);
 const fraction=(t-start)/hour;
 const cloud=left?.cloud==null?null:fraction===0?left.cloud:right?.cloud==null?null:
  left.cloud+(right.cloud-left.cloud)*fraction;
 return {cloud,dni:right?.dni??null,dhi:right?.dhi??null};
}
export function attachWeather(frames,live){
 const hours=new Map((live.weather||[]).map(row=>[Date.parse(row.time),row]));
 for(const f of [...frames,live])f.sky=weatherAt(f.time,hours);
}
export function planeLight(modules,frame){
 if(!frame?.daylight)return {incident:0,blocked:0};
 if(frame.sky?.dni==null)return null;
 let area=0,incident=0,blocked=0;
 const sun=sunVector(frame.azimuth,frame.elevation);
 for(const m of modules){
  const a=frame.modules[m.id];
  if(a?.shade==null)return null;
  const size=m.width*m.height;
  const power=a.front?size*frame.sky.dni*Math.max(0,dot(sun,sunVector(m.azimuth,90-m.tilt))):0;
  area+=size;incident+=power;blocked+=power*a.shade/100;
 }
 return area?{incident:incident/area,blocked:blocked/area}:null;
}
export function contrastAt(frame,normal){
 if(!frame?.daylight)return 0;
 const sky=frame.sky;
 if(sky?.dni==null||sky.dhi==null)return 1;
 const direct=sky.dni*Math.max(0,dot(normal,sunVector(frame.azimuth,frame.elevation)));
 const diffuse=sky.dhi*(1+normal[2])/2;
 return direct/Math.max(1,direct+diffuse);
}
function skySummary(f,modules){
 const sky=f?.sky,light=planeLight(modules,f);
 const fmt=(v,u=' W/m²')=>v==null?'—':Math.round(v)+u;
 return '<div class="sky">'+kpi('Bewölkung',fmt(sky?.cloud,' %'))+
  kpi('Direkt am Modul',fmt(light?light.incident-light.blocked:null))+
  kpi('Durch Schatten blockiert',fmt(light?.blocked))+'</div>'+
  (sky?.dni==null||sky.dhi==null?'<div class="sub">Strahlungsdaten fehlen · geometrische Ansicht</div>':'');
}
function lightChart(frames,modules,index){
 const light=frames.map(f=>planeLight(modules,f)),n=frames.length;
 const peak=Math.max(100,Math.ceil(Math.max(...light.map(v=>v?.incident||0))/100)*100);
 const area=key=>{
  let d='',open=false;
  light.forEach((v,i)=>{
   if(v){
    const y=100-98*(v.incident-(key?v.blocked:0))/peak;
    d+=(open?'L':'M'+i+' 100 L')+i+' '+y.toFixed(2);open=true;
   }
   if(open&&(!v||i===n-1)){d+='L'+i+' 100Z';open=false;}
  });
  return d;
 };
 return '<div class="band plot"><span>Direktlicht<br>'+peak+' W/m²</span><svg viewBox="0 0 '+n+' 100" preserveAspectRatio="none" role="img" aria-label="Direktstrahlung auf Modulfläche vor und nach Verschattung"><path fill="#ed984e" d="'+area(false)+'"/><path fill="#36b6c8" d="'+area(true)+'"/>'+cursor(index,100)+'</svg></div>';
}
function cursor(i,h){
 return '<line x1="'+i+'" x2="'+i+'" y1="0" y2="'+h+'" stroke="#fff" vector-effect="non-scaling-stroke" stroke-width="1.5"/>';
}
function timelineBands(scene,frames,index,selected){
 if(!scene?.groups?.length||!frames?.length)return '';
 const all=scene.layout.modules,one=all.find(m=>m.id===selected),focus=one?[one]:all;
 const band=(label,color,values)=>{
  const runs=[];
  for(let i=0;i<values.length;){
   let j=i+1;while(j<values.length&&values[j]===values[i])j++;
   runs.push('<rect x="'+i+'" width="'+(j-i+.2)+'" height="9" fill="'+values[i]+'"/>');i=j;
  }
  return '<div class="band"><span style="color:'+color+'">'+esc(label)+'</span><svg viewBox="0 0 '+frames.length+' 9" preserveAspectRatio="none" role="img" aria-label="'+esc(label)+'">'+runs.join('')+cursor(index,9)+'</svg></div>';
 };
 const clouds=band('Wolken','inherit',frames.map(f=>{
  const c=f.sky?.cloud;
  return c==null?'#554957':'hsl(208 32% '+Math.round(20+.72*c)+'%)';
 }));
 const groups=scene.groups.map(g=>({...g,mods:all.filter(m=>m.group===g.id)}));
 if(one)groups.push({name:one.label,color:'#ffc769',mods:focus});
 const format=new Intl.DateTimeFormat('de-DE',{timeZone:scene.timezone||'Europe/Berlin',hour:'2-digit',minute:'2-digit'});
 const ticks='<div class="ticks">'+[0,.25,.5,.75,1].map(x=>'<span>'+(x===1?'24:00':format.format(new Date(frames[Math.floor(x*frames.length)].time)))+'</span>').join('')+'</div>';
 return '<div class="bands">'+lightChart(frames,focus,index)+ticks+clouds+groups.map(g=>band(g.name,g.color,frames.map(f=>{
  if(!f.daylight)return '#304051';
  const st=shadeStats(g.mods,f);
  if(st.known<st.total)return '#554957';
  return st.mean==null?'#75638c':cellColor(100-st.mean,true,false);
 }))).join('')+'</div>';
}
const kpi=(title,v)=>'<div class="kpi"><b>'+esc(v)+'</b><span>'+esc(title)+'</span></div>';
class LiveShadow extends HTMLElement{
 constructor(){super();this.attachShadow({mode:'open'});this.angle=35;this.zoom=1.45;this.top=false;this.heatmap=true;this.markers=true;this.trees=false;this.treeStatus='';this.follow=true;this.index=0;this.selected='';this.generation=0;this.entries=[];this.sceneData=null;this.frames=[];this.live=null;}
 setConfig(config){clearInterval(this.timer);this.timer=null;this.config=config||{};this.trees=config?.vegetation===true;this.treeStatus='';this.anchorId=config?.entry_id||null;this.selection=config?.combined===false?(config?.entry_id||null):'all';this.generation++;this.sceneData=null;this.frames=[];this.live=null;this.started=false;this.render();this.start();}
 set hass(h){this._hass=h;this.start();}
 connectedCallback(){this.start();}
 disconnectedCallback(){clearInterval(this.timer);this.timer=null;this.started=false;this.generation++;}
 getCardSize(){return 7;}
 start(){if(!this._hass||!this.config||!this.isConnected||this.started)return;this.started=true;this.load();this.timer=setInterval(()=>this.refreshLive(),60000);}
 async load(){const tag=++this.generation;this.error='';this.loading=true;this.render();
  try{const entries=await this._hass.callWS({type:'solar_forecast_3d/shadow_sites'});if(tag!==this.generation)return;this.entries=entries;this.anchorId=this.anchorId||this.entries[0]?.entry_id;if(!this.entries.some(x=>x.entry_id===this.anchorId))throw Error('Keine aktive Solar Forecast 3D-Anlage mit Modulhorizont.');
   this.nearby=nearbySites(entries,this.anchorId);if(this.selection==='all'&&this.nearby.length<2)this.selection=this.anchorId;
   const targets=this.selection==='all'?this.nearby:entries.filter(e=>e.entry_id===(this.selection||this.anchorId));if(!targets.length)throw Error('Anlage nicht verfügbar.');this.targets=targets;
   const items=await Promise.all(targets.map(async t=>{const req=type=>this._hass.callWS({type,entry_id:t.entry_id,...(type.endsWith('/shadow_day')?{minutes:true}:{})});const [scene,day,live]=await Promise.all([req('solar_forecast_3d/shadow_scene'),req('solar_forecast_3d/shadow_day'),req('solar_forecast_3d/shadow_now')]);return {id:t.entry_id,name:t.name,scene,day,frame:live};}));
   if(tag!==this.generation)return;this.dragging=false;this.sceneData=combineScenes(items);this.frames=combineDays(items,this.sceneData);this.date=items[0].day.date;this.live=combineFrame(items,this.sceneData);attachWeather(this.frames,this.live);this.index=nearestFrame(this.frames,this.live.time);this.loading=false;this.render();if(this.trees)this.loadTrees();
  }catch(e){if(tag!==this.generation)return;this.error=e.message||String(e);this.loading=false;this.render();}
 }
 async loadTrees(){
  if(!this.sceneData||this.treeLoading===this.generation||this.sceneData.vegetationLoaded)return;
  const tag=this.generation,scene=this.sceneData,entry=this.targets[0];this.treeLoading=tag;this.treeStatus='Vegetationsdaten werden geladen…';this.render();
  try{
   const scan=await this._hass.callWS({type:'solar_forecast_3d/vegetation',entry_id:entry.entry_id});
   if(tag!==this.generation||scene!==this.sceneData)return;
   scene.vegetation=vegetationTrees(scan,scene.layout.obstacles,scene.offsets[entry.entry_id]);
   scene.vegetationLoaded=true;scene.vegetationAttribution=[scan.source_attribution,scan.land_cover_attribution].filter(Boolean).join(' · ');
   const mid=scene.layout.modules.reduce((r,m)=>[r[0]+m.x/scene.layout.modules.length,r[1]+m.y/scene.layout.modules.length],[0,0]);
   const near=scene.vegetation.filter(o=>Math.hypot(o.x-mid[0],o.y-mid[1])<42).length;
   this.treeStatus=near+' mögliche Kronen/Vegetationsgruppen in der Umgebung · Sommerdaten'+(scan.truncated?' · Auswahl begrenzt':'')+(scan.ground_available===false?' · Gelände-Höhen fehlen':'');
  }catch{if(tag===this.generation)this.treeStatus='Vegetationsdaten nicht verfügbar. Bestätigte Bäume bleiben sichtbar.';}
  finally{if(this.treeLoading===tag)this.treeLoading=null;if(tag===this.generation)this.render();}
 }
 async refreshLive(){if(this.loading||!this.sceneData||!this.isConnected)return;const tag=this.generation;
  try{const items=await Promise.all(this.targets.map(async t=>({id:t.entry_id,frame:await this._hass.callWS({type:'solar_forecast_3d/shadow_now',entry_id:t.entry_id})})));if(tag!==this.generation)return;const live=combineFrame(items,this.sceneData);this.error='';
   const civil=new Intl.DateTimeFormat('sv-SE',{timeZone:this.sceneData.timezone,year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(live.time));
   if(civil!==this.date){await this.load();return;}this.live=live;attachWeather(this.frames,live);if(this.follow){this.index=nearestFrame(this.frames,live.time);}if(!this.dragging)this.render();
  }catch{if(tag===this.generation){this.error='Live-Aktualisierung fehlgeschlagen; letzter Sonnenstand bleibt sichtbar.';this.render();}}
 }
 frame(){return this.follow?this.live:this.frames[this.index];}
 visualOptions(){return {top:this.top,heatmap:this.heatmap,markers:this.markers,trees:this.trees,track:this.frames};}
 clock(f){return f?new Date(f.time).toLocaleTimeString('de-DE',{timeZone:this.sceneData?.timezone||'Europe/Berlin',hour:'2-digit',minute:'2-digit'}):'—';}
 render(){const root=this.shadowRoot;if(!root)return;
  const f=this.frame(),mods=this.sceneData?.layout?.modules||[],samples=mods.map(m=>[m,f?.modules?.[m.id]]),st=shadeStats(mods,f),sel=samples.find(([m])=>m.id===this.selected),groupRows=(this.sceneData?.groups||[]).map(g=>{const a=shadeStats(mods.filter(m=>m.group===g.id),f);return '<div class="arrayrow"><b style="color:'+g.color+'">'+esc(g.name)+'</b><span>'+a.total+' Module · '+(f?.daylight?a.front+' sonnenzugewandt · '+a.rear+' Rückseite':'Nacht')+(a.known<a.total?' · '+(a.total-a.known)+' ohne Daten':'')+'</span><strong>'+(a.mean==null?'—':a.mean.toFixed(1)+' % Direktschatten')+'</strong></div>';}).join('');
  const title=esc(this.config?.title||'Sonne & Schatten');
  root.innerHTML='<style>'+css+'</style><ha-card><div class="shell"><div class="header"><div><h2>'+title+'</h2><div class="sub">3D-Prognose · Open-Meteo & Geländemodell</div></div><select class="picker" id="entry" aria-label="PV-Anlage">'+((this.nearby?.length>1?'<option value="all" '+(this.selection==='all'?'selected':'')+'>Gemeinsam · '+this.nearby.length+' Anlagen</option>':'')+this.entries.map(e=>'<option value="'+esc(e.entry_id)+'" '+(e.entry_id===(this.selection||this.anchorId)?'selected':'')+'>'+esc(e.name)+'</option>').join(''))+'</select></div>'+(this.error?'<div class="error">'+esc(this.error)+'</div>':'')+(this.loading?'<div class="sub">3D-Gebäudedaten und Schatten werden geladen…</div>':'')+(!this.sceneData?'<button id="retry">Neu laden</button>':'<div class="stage"><div class="visual" id="visual">'+makeScene(this.sceneData,f,this.angle,this.zoom,this.selected,this.visualOptions())+'</div><div class="badge">'+(this.follow?(this.error?'LETZTER STAND':'● LIVE'):'ZEITVORSCHAU')+' · '+this.clock(f)+(f&&!f.daylight?' · Nacht':'')+'</div></div><div class="controls"><button id="left" aria-label="Nach links drehen">↶</button><button id="right" aria-label="Nach rechts drehen">↷</button><button id="out" aria-label="Verkleinern">−</button><button id="in" aria-label="Vergrößern">+</button><button id="reset">Ansicht</button><button id="live" aria-pressed="'+this.follow+'">● Jetzt</button></div><div class="smallbuttons"><button id="top" aria-pressed="'+this.top+'">Draufsicht</button><button id="heatmap" aria-pressed="'+this.heatmap+'">'+(this.heatmap?'Heatmap aktiv':'Lichtansicht')+'</button><button id="markers" aria-pressed="'+this.markers+'">DSM-Hindernisse</button><button id="trees" aria-pressed="'+this.trees+'">Bäume</button></div>'+(this.trees&&this.treeStatus?'<div class="sub">'+esc(this.treeStatus)+'</div>':'')+'<div class="timeline"><strong id="clock">'+this.clock(f)+'</strong><input id="time" type="range" min="0" max="'+Math.max(0,this.frames.length-1)+'" step="1" value="'+this.index+'" aria-label="Uhrzeit heute"></div><div class="legend time-labels"><span>00:00</span><span>Heute · 1-Minuten-Schritte</span><span>24:00</span></div>'+'<div class="sub">'+(sel?'Modul '+esc(sel[0].label)+' · erneut antippen für Gesamtansicht':'Alle Module · Flächenmittel')+'</div><div id="weather">'+skySummary(f,sel?[sel[0]]:mods)+'</div>'+timelineBands(this.sceneData,this.frames,this.index,this.selected)+'<div class="kpis">'+kpi('Sonnenhöhe',f?f.elevation.toFixed(1)+'°':'—')+kpi('Azimut · 0° Nord',f?f.azimuth.toFixed(1)+'°':'—')+kpi('Sonnenzugewandt',f?.daylight?st.front+' / '+st.total:'Nacht')+kpi('Davon mit Schatten',f?.daylight?st.shaded+' / '+st.front:'—')+kpi('Direktschatten · Fläche',st.mean==null?'—':st.mean.toFixed(1)+' %')+'</div>'+groupRows+'<div class="legend"><span>Direktlicht</span><span class="gradient"></span><span>Schatten</span><span>Violett: Sonne hinter Paneelebene</span><span class="marker">◆ DSM-Höhenpunkt</span>'+(this.trees?'<span style="color:#86c58a">● Baumkrone · schematisch, Kandidat mit gestricheltem Fußabdruck</span>':'')+'</div>'+(sel?'<div class="detail"><strong>'+esc(sel[0].groupName+' · '+sel[0].label)+'</strong> · '+(sel[1]?.shade==null?'Kein direktes Licht':!sel[1].front?'Sonne hinter Modulebene':sel[1].shade.toFixed(1)+' % Direktschatten')+' · Datenabdeckung '+(sel[1]?Math.round(sel[1].coverage*100)+' %':'—')+(sel[1]?.limiter?' · DSM-Hindernis ca. '+sel[1].limiter.distance_m.toFixed(1)+' m entfernt, Höhenwinkel '+sel[1].limiter.horizon_deg.toFixed(1)+'°':'')+'</div>':'')+'<div class="note">'+esc(this.sceneData.source)+(this.sceneData.truncated?' · Umgebung gekürzt':'')+'. <details><summary>Wie lese ich die Prognose?</summary>Die Heatmap zeigt geometrisch blockiertes Direktlicht auf sonnenzugewandten Modulen (flächengewichtet), nicht den prozentualen Ertragsverlust. Orange Rauten markieren anonyme DSM-Begrenzungspunkte. Grüne Kronen mit gestricheltem Fußabdruck zeigen Vegetationskandidaten aus amtlichen Sommer-Höhendaten und Luftbild. Die organischen Baumformen, Stämme und Gruppen sind schematisch, nicht vermessen. Bestätigte Kronen sind kräftiger dargestellt. Bestätigte Kronen werfen je nach Jahreszeit Schatten. Gebäudeschatten sind schematisch. Wolkenband von dunkel (klar) bis hell (bedeckt), stündlich interpoliert. Die Kurve zeigt verbleibendes Direktlicht in Türkis und blockiertes in Orange. Stündliche Strahlungsprognose, keine Messung. Diffuslicht beeinflusst den Kontrast. </details>'+(this.trees&&this.sceneData.vegetationAttribution?esc(this.sceneData.vegetationAttribution)+' · ':'')+(!this.sceneData.faces?.length?'Keine Gebäudeflächen verfügbar; nur Module dargestellt.':'')+'</div>')+'</div></ha-card>';
  const on=(id,event,fn)=>root.getElementById(id)?.addEventListener(event,fn);
  on('entry','change',e=>{this.selection=e.target.value;this.sceneData=null;this.frames=[];this.live=null;this.treeStatus='';this.selected='';this.follow=true;this.load();});on('retry','click',()=>this.load());
  for(const [id,delta] of [['left',-30],['right',30]])on(id,'click',()=>{this.angle=(this.angle+delta+360)%360;this.render();});
  for(const [id,delta] of [['out',-.2],['in',.2]])on(id,'click',()=>{this.zoom=clamp(this.zoom+delta,.65,2.4);this.render();});
  on('reset','click',()=>{this.angle=35;this.zoom=1.45;this.top=false;this.render();});on('top','click',()=>{this.top=!this.top;this.render();});on('heatmap','click',()=>{this.heatmap=!this.heatmap;this.render();});on('markers','click',()=>{this.markers=!this.markers;this.render();});on('trees','click',()=>{this.trees=!this.trees;this.render();if(this.trees)this.loadTrees();});on('live','click',()=>{this.follow=true;this.index=nearestFrame(this.frames,this.live?.time);this.error='';this.render();this.refreshLive();});
  // Do not replace the input during a drag. Update the visualization and label
  // immediately, then refresh summaries once the user releases the thumb.
  on('time','input',e=>{this.dragging=true;this.follow=false;this.index=Number(e.target.value);const v=root.getElementById('visual');v.innerHTML=makeScene(this.sceneData,this.frame(),this.angle,this.zoom,this.selected,this.visualOptions());root.getElementById('weather').innerHTML=skySummary(this.frame(),sel?[sel[0]]:mods);root.getElementById('clock').textContent=this.clock(this.frame());for(const line of root.querySelectorAll('.band svg line')){line.setAttribute('x1',this.index);line.setAttribute('x2',this.index);}const badge=root.querySelector('.badge');if(badge)badge.textContent='ZEITVORSCHAU · '+this.clock(this.frame())+(this.frame()?.daylight?'':' · Nacht');});
  on('time','change',()=>{this.dragging=false;this.render();root.getElementById('time')?.focus({preventScroll:true});});
  for(const p of root.querySelectorAll('[data-module]')){const select=()=>{this.selected=this.selected===p.dataset.module?'':p.dataset.module;this.render();};p.addEventListener('click',select);p.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}});}
  const v=root.getElementById('visual');if(v){let initial=null,moved=false;v.addEventListener('pointerdown',e=>{if(e.button!==0)return;initial=[e.clientX,this.angle];moved=false;});v.addEventListener('pointermove',e=>{if(initial&&Math.abs(e.clientX-initial[0])>7){moved=true;this.angle=(initial[1]+(e.clientX-initial[0])*.65+360)%360;v.innerHTML=makeScene(this.sceneData,this.frame(),this.angle,this.zoom,this.selected,this.visualOptions());}});const end=()=>{if(initial){initial=null;if(moved)this.render();}};v.addEventListener('pointerup',end);v.addEventListener('pointerleave',end);v.addEventListener('pointercancel',end);}
 }
}
// Existing Lovelace card ID now opens the same map used by Module Studio.
// Keep the original inspector available for diagnostics and sites without LoD2.
class ShadowDashboard extends HTMLElement {
 constructor(){super();this.attachShadow({mode:'open'});this.serial=0}
 setConfig(config){
  this.config=config||{};this.anchor=this.config.entry_id;
  this.choice=this.config.combined===false?this.anchor:'all';
  this.classic=false;this.reset();this.start();
 }
 set hass(hass){this._hass=hass;if(this.legacy)this.legacy.hass=hass;this.start()}
 connectedCallback(){this.start()}
 disconnectedCallback(){this.reset()}
 getCardSize(){return 10}
 reset(){
  this.serial++;clearInterval(this.clock);this.running=false;
  this.legacy=null;this.shadowRoot.replaceChildren();
 }
 async start(){
  if(!this.isConnected||!this.config||!this._hass||this.running)return;
  this.running=true;const tag=++this.serial,root=this.shadowRoot;
  root.innerHTML=`<style>${css}
   #sunmap{display:block;width:100%;max-width:100%;padding:0;background:transparent;color:inherit}
   #sunmap svg,#sunmap canvas{max-width:850px;margin:auto}
   #sunmap button[hidden]{display:none}
   #sunmap #summary,#sunmap #status,#sunmap small{color:inherit}
   .header select{min-width:0;max-width:100%}.shell{max-width:980px}
  </style><ha-card><div class="shell"><div class="header"><h2>${esc(this.config.title||'Sonne & Schatten')}</h2>
  <select id="plant" aria-label="PV-Anlage" hidden></select>
  <button id="switch">${this.classic?'Schattenkarte':'Detailanalyse'}</button></div>
  <div id="body">Schattenkarte wird geladen …</div><div id="info" class="sub"></div></div></ha-card>`;
  const q=id=>root.getElementById(id),body=q('body');
  q('switch').onclick=()=>{this.classic=!this.classic;this.reset();this.start()};
  if(this.classic){
   const card=this.legacy=document.createElement('sf3d-shadow-inspector');
   card.setConfig({...this.config,entry_id:this.choice==='all'?this.anchor:this.choice,combined:this.choice==='all'});
   card.hass=this._hass;body.replaceChildren(card);return;
  }
  const ask=(type,id,more={})=>this._hass.callWS({type:'solar_forecast_3d/'+type,...(id?{entry_id:id}:{}),...more});
  try{
   const [ui,entries]=await Promise.all([import('/solar_forecast_3d/module-studio.js?v=0.1.0-alpha.20'),ask('shadow_sites')]);
   if(tag!==this.serial)return;
   this.anchor||=entries[0]?.entry_id;
   const near=nearbySites(entries,this.anchor);
   if(!near.length)throw Error('Keine aktive Anlage mit gespeicherten Modulen gefunden.');
   if(!this.choice||this.choice==='all'&&near.length<2)this.choice=this.anchor;
   const targets=this.choice==='all'?near:entries.filter(e=>e.entry_id===this.choice);
   if(!targets.length)throw Error('Anlage fehlt.');
   const picker=q('plant');
   picker.hidden=entries.length<2;
   if(near.length>1)picker.add(new Option('Gemeinsam · '+near.length+' Anlagen','all'));
   for(const e of entries)picker.add(new Option(e.name,e.entry_id));
   picker.value=this.choice;
   picker.onchange=()=>{this.choice=picker.value;this.reset();this.start()};
   const anchor=targets[0].entry_id;
   const [items,photo]=await Promise.all([Promise.all(targets.map(async(t,i)=>{
    const scene=await ask(i?'shadow_scene':'local_surface',t.entry_id);
    return {id:t.entry_id,name:t.name,scene:{...scene,origin:t.origin}};
   })),ask('aerial',anchor).catch(()=>null)]);
   if(tag!==this.serial)return;
   const scene=combineScenes(items);
   for(const m of scene.layout.modules)m.groupIndex=items.findIndex(o=>o.id===m.group);
   const maxExtent=Math.max(0,...scene.layout.modules.map(m=>Math.max(Math.abs(m.x),Math.abs(m.y))+1.5));
   if(maxExtent>24)throw Error('Module außerhalb des Kartenausschnitts. Bitte eine einzelne Anlage wählen.');
   const grouped=async(type,field,options)=>Promise.all(items.map(async it=>({id:it.id,[field]:await ask(type,it.id,options)})));
   const current=async()=>combineFrame(await grouped('shadow_now','frame'),scene);
   const adapter=async({type,minutes,date})=>{
    if(type.endsWith('/local_surface'))return scene;
    if(type.endsWith('/shadow_now'))return current();
    if(!type.endsWith('/shadow_day'))throw Error('Unerwartete Kartenabfrage');
    const days=await grouped('shadow_day','day',{minutes,...(date?{date}:{})});
    return {date:days[0].day.date,frames:combineDays(days,scene)};
   };
   const host={dashboard:true,id:anchor,view:Math.max(11,maxExtent),photoEnabled:!!photo,photo,reason:e=>e.message||String(e),_hass:{callWS:adapter}};
   const map=document.createElement('sf3d-sun-map'),style=document.createElement('style');
   style.textContent=ui.mapCSS;root.prepend(style);map.id='sunmap';
   body.replaceChildren(map);
   q('info').textContent=items.map(o=>o.name+' · '+o.scene.layout.modules.length+' Module').join('   /   ')+(photo?'':' · Luftbild nicht verfügbar, Höhenmodell aktiv.');
   await map.load(host);
   if(tag!==this.serial)return;
   let pending=false;
   this.clock=setInterval(async()=>{
    if(!map.follow||!map.frames||pending)return;
    const generation=map.serial;
    pending=true;
    try{
     const now=await current();
     if(!map.follow||tag!==this.serial||generation!==map.serial)return;
     const day=new Intl.DateTimeFormat('sv-SE',{timeZone:scene.timezone}).format(new Date(now.time));
     if(day!==map.date||map.nightPreview===now.daylight){await map.load(host);return}
     attachWeather(map.frames,now);
     if(now.daylight)map.index=nearestFrame(map.frames,now.time);
     map.paint();
    }catch{if(tag===this.serial)q('info').textContent='Live-Aktualisierung fehlgeschlagen. Letzter Stand wird angezeigt.'}
    finally{pending=false}
   },60000);
  }catch(e){
   if(tag!==this.serial)return;
   body.textContent='Schattenkarte nicht verfügbar · '+(e.message||String(e))+' ';
   const b=document.createElement('button');b.textContent='Erneut versuchen';b.onclick=()=>{this.reset();this.start()};body.append(b);
  }
 }
}
if(!customElements.get('sf3d-shadow-inspector'))customElements.define('sf3d-shadow-inspector',LiveShadow);

if(!customElements.get('solar-forecast-3d-live-shadow'))customElements.define('solar-forecast-3d-live-shadow',ShadowDashboard);
window.customCards=window.customCards||[];
if(!window.customCards.some(c=>c.type==='solar-forecast-3d-live-shadow'))window.customCards.push({type:'solar-forecast-3d-live-shadow',name:'Solar Forecast 3D: Live Shadow',description:'Schattenkarte mit Luftbild, 3D-Höhenmodell und Tagesverlauf pro Modul',preview:false});
