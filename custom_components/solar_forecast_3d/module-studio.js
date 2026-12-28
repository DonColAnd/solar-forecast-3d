/* Solar Forecast 3D Module Studio. All layout edits are local until Save.
 * Roofs and predictions come from the selected HA config entry only. */
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=1)=>Number.isFinite(v)?v.toFixed(d):'—';
const rad=d=>d*Math.PI/180;
const clone=v=>JSON.parse(JSON.stringify(v));
const canonical=v=>v&&typeof v==='object'?(Array.isArray(v)?v.map(canonical):Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])]))):v;
const signature=v=>JSON.stringify(canonical(v));
const defaults={width:1.13,height:1.72,wp:435,mppt:1,string:'1',mode:'series',vmp:32,voc:40,isc_ratio:1.1,output_limit_w:null};

/* Datasheet inputs: no invented module defaults or automatically applied profiles. */
const moduleFields=[
 ['model','Modell / Datenblatt'],['vmp','Vmp · V',10,100,.01],['voc','Voc · V',10,150,.01],
 ['imp','Imp · A',.2,40,.01],['isc','Isc · A',.2,50,.01],
 ['alpha_isc_pct','Isc-Temperaturkoeff. · %/°C',-.2,.3,.001],
 ['beta_voc_pct','Voc-Temperaturkoeff. · %/°C',-.8,-.05,.001],
 ['gamma_pmp_pct','Pmax-Temperaturkoeff. · %/°C',-.9,-.05,.001],
 ['beta_vmp_pct','Vmp-Temperaturkoeff. · %/°C (optional)',-.9,-.05,.001],
 ['cells_series','Zellen elektrisch in Reihe',24,144,1],['noct_c','NOCT/NMOT · °C',25,65,.1],
 ['diode_ideality','Diodenfaktor (Modellannahme)',1,2,.05],['bypass_drop_v','Bypass-Spannungsabfall · V',.1,1.5,.05]
];
const inverterFields=[
 ['model','Wechselrichter-Modell'],['mppt_count','MPPT-Anzahl',1,16,1],
 ['start_v','Startspannung · V',1,1500,1],['mppt_min_v','MPPT Minimum · V',1,1500,1],
 ['mppt_max_v','MPPT Maximum · V',1,1700,1],['max_dc_v','Absolutes DC-Maximum · V',1,1800,1],
 ['rated_min_v','Nennleistungsbereich min. · V',1,1500,1],['rated_max_v','Nennleistungsbereich max. · V',1,1700,1],
 ['max_current_a','Max. Arbeitsstrom je MPPT · A',.1,200,.1],['max_isc_a','Max. Kurzschlussstrom je MPPT · A',.1,300,.1],
 ['max_strings_per_mppt','Strings je MPPT max.',1,16,1],['nominal_ac_w','AC-Nennleistung · W',50,100000,1],
 ['efficiency_pct','Konstanter Wirkungsgrad · %',50,100,.1],['dc_loss_pct','Zusätzlicher DC-Verlust · %',0,20,.1],
 ['auxiliary_w','Eigenbedarf · W (0 = unbekannt/nicht modelliert)',0,500,1],
 ['start_power_w','Startleistung · W (0 = unbekannt)',0,2000,1],['stop_power_w','Halteleistung · W (0 = unbekannt)',0,2000,1]
];
export function sungrowSH8Profile(){return {model:'Sungrow SH8.0RT (nicht -20)',mppt_count:2,start_v:250,mppt_min_v:200,mppt_max_v:950,max_dc_v:1000,rated_min_v:330,rated_max_v:850,max_current_a:12.5,max_isc_a:16,max_strings_per_mppt:1,nominal_ac_w:8000,efficiency_pct:97.9,dc_loss_pct:0,auxiliary_w:0,start_power_w:0,stop_power_w:0,efficiency_curve:[],tracker_overrides:{}}}
const blankModule=()=>Object.fromEntries(moduleFields.map(([k])=>[k,k==='diode_ideality'?1.2:k==='bypass_drop_v'?.5:k==='beta_vmp_pct'?null:'']));
const blankInverter=count=>({...Object.fromEntries(inverterFields.map(([k])=>[k,['dc_loss_pct','auxiliary_w','start_power_w','stop_power_w'].includes(k)?0:k==='mppt_count'?count:''])),efficiency_curve:[],tracker_overrides:{}});
const blankElectrical=count=>({default_module:blankModule(),inverter:blankInverter(count),module_overrides:{},confirmed:false});
export function parseEfficiencyCurve(text){
 if(!String(text||'').trim())return [];
 const v=String(text).split(';').map(pair=>{const a=pair.trim().split(':');if(a.length!==2||a.some(x=>!x.trim()))throw Error('Kennlinie: Last%:Wirkungsgrad%, getrennt mit Semikolon.');return a.map(x=>Number(x.trim().replace(',','.')))});
 if(v.length<2||v.length>16||v.some(([x,y],i)=>!Number.isFinite(x)||!Number.isFinite(y)||x<0||x>200||y<0||y>100||(i&&x<=v[i-1][0])))throw Error('Kennlinie braucht 2–16 aufsteigende Lastpunkte.');
 return v;
}
const curveText=p=>(p||[]).map(([x,y])=>x+':'+y).join('; ');
function validateFields(fields,values){
 for(const [k,label,lo,hi,step] of fields){const v=values[k];if(k==='beta_vmp_pct'&&v===null)continue;if(lo===undefined){if(typeof v!=='string'||!v.trim()||v.trim().length>80)throw Error(label+' fehlt.');}
 else if(typeof v!=='number'||!Number.isFinite(v)||v<lo||v>hi||(step===1&&['cells_series','mppt_count','max_strings_per_mppt'].includes(k)&&!Number.isInteger(v)))throw Error('Ungültig: '+label);}
}
export function validateElectrical(profile,modules,count){
 if(profile.confirmed!==true)throw Error('Datenblatt und Annahmen ausdrücklich bestätigen.');
 validateFields(moduleFields,profile.default_module);validateFields(inverterFields,profile.inverter);
 const p=profile.inverter;
 if(p.mppt_count!==count||!(p.mppt_min_v<=p.start_v&&p.start_v<=p.max_dc_v&&p.mppt_min_v<p.mppt_max_v&&p.mppt_max_v<=p.max_dc_v&&p.mppt_min_v<=p.rated_min_v&&p.rated_min_v<=p.rated_max_v&&p.rated_max_v<=p.mppt_max_v&&p.max_current_a<=p.max_isc_a&&p.stop_power_w<=p.start_power_w&&p.start_power_w<p.nominal_ac_w))throw Error('MPPT-Anzahl, Spannungs-, Strom- oder Startgrenzen nicht konsistent.');
 parseEfficiencyCurve(curveText(p.efficiency_curve));
 const validateModule=m=>{validateFields(moduleFields,m);if(!(m.voc>m.vmp&&m.isc>m.imp&&m.vmp/m.voc>.5&&m.vmp/m.voc<.98&&m.imp/m.isc>.5&&m.imp/m.isc<.999))throw Error('Voc > Vmp und Isc > Imp prüfen.');};
 validateModule(profile.default_module);
 for(const [id,m] of Object.entries(profile.module_overrides||{})){if(!modules.some(x=>x.id===id))throw Error('Unbekannter Modul-Override.');validateModule(m);}
 const strings={};for(const m of modules){if(m.mode!=='series')throw Error('Detailliertes Modell derzeit nur für konventionelle Strings ohne Optimierer/Mikrowechselrichter.');const spec=profile.module_overrides?.[m.id]||profile.default_module;if(Math.abs(spec.vmp*spec.imp-m.wp)>Math.max(3,.03*m.wp))throw Error(m.id+': Vmp × Imp passt nicht zur Modulleistung (±3%).');(strings[m.mppt]??=new Set()).add(m.string);}
 for(const [k,v] of Object.entries(p.tracker_overrides||{})){if(!Number.isInteger(Number(k))||Number(k)<1||Number(k)>count||!Number.isFinite(v.max_current_a)||v.max_current_a<=0||v.max_current_a>200||!Number.isFinite(v.max_isc_a)||v.max_isc_a>300||v.max_isc_a<v.max_current_a||!Number.isInteger(v.max_strings_per_mppt)||v.max_strings_per_mppt<1||v.max_strings_per_mppt>16)throw Error('Ungültige individuelle MPPT-Grenze.');}
 for(const [k,ss] of Object.entries(strings)){if(ss.size>(p.tracker_overrides?.[k]?.max_strings_per_mppt??p.max_strings_per_mppt))throw Error('MPPT '+k+': zu viele parallele Strings.');}
 return profile;
}
export function electricalStringRows(profile,modules){
 if(!profile)return [];
 const groups={};for(const m of modules){const p=profile.module_overrides?.[m.id]||profile.default_module,key=m.mppt+'/'+m.string,r=groups[key]??={mppt:m.mppt,string:m.string,count:0,vmp:0,voc:0};r.count++;r.vmp+=Number(p.vmp)||0;r.voc+=Number(p.voc)||0;}
 return Object.values(groups).map(r=>({...r,margin:r.vmp-profile.inverter.mppt_min_v,ratedMargin:r.vmp-profile.inverter.rated_min_v,vocMargin:profile.inverter.max_dc_v-r.voc}));
}
function electricalField(prefix,entry,[k,label,lo,hi,step]){
 const value=entry?.[k]??'',id=prefix+k;return '<label>'+esc(label)+'<input id="'+id+'" '+(lo===undefined?'type="text" maxlength="80"':'type="number" min="'+lo+'" max="'+hi+'" step="'+step+'"')+' value="'+esc(value)+'"></label>';
}


export function axes(azimuth,tilt,bearing=0){const a=rad(azimuth+bearing),t=rad(tilt);return {across:[Math.cos(a),-Math.sin(a)],down:[Math.sin(a)*Math.cos(t),Math.cos(a)*Math.cos(t)]};}
export function corners(m,bearing=0,display=false){const a=axes(m.azimuth,m.tilt,bearing);let d=a.down;if(display&&Math.hypot(...d)<.08){const angle=rad(m.azimuth+bearing);d=[Math.sin(angle)*.08,Math.cos(angle)*.08];}return [[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>[m.x+u*a.across[0]*m.width/2+v*d[0]*m.height/2,m.y+u*a.across[1]*m.width/2+v*d[1]*m.height/2]);}
export function inside(point,pts){const [x,y]=point;let ok=false;for(let i=0,j=pts.length-1;i<pts.length;j=i++){const [xi,yi]=pts[i],[xj,yj]=pts[j];if((yi>y)!==(yj>y)&&x<(xj-xi)*(y-yi)/(yj-yi)+xi)ok=!ok;}return ok;}
// The local editor x/y axes are projected east/north, not true north.
// Orthophoto and roof vertices therefore share the exact same metre grid.
export function aerialPlacement(a){const r=a?.half_extent_m;return Number.isFinite(r)&&r>0&&r<=80&&/^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(a.data_url)?{x:-r,y:-r,width:2*r,height:2*r}:null;}
const area=pts=>Math.abs(pts.reduce((a,p,i)=>{const q=pts[(i+1)%pts.length];return a+p[0]*q[1]-p[1]*q[0];},0))/2;
const xyzKey=p=>p.map(x=>Math.round(x*100)).join(',');
function hull(points){const p=[...new Map(points.map(v=>[xyzKey(v),v])).values()].sort((a,b)=>a[0]-b[0]||a[1]-b[1]);const cross=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]);const lower=[],upper=[];for(const x of p){while(lower.length>1&&cross(lower.at(-2),lower.at(-1),x)<=1e-8)lower.pop();lower.push(x);}for(const x of [...p].reverse()){while(upper.length>1&&cross(upper.at(-2),upper.at(-1),x)<=1e-8)upper.pop();upper.push(x);}return lower.slice(0,-1).concat(upper.slice(0,-1));}
// Merge only edge-adjacent coplanar faces whose exact union is convex. Never
// fill concavities, gaps, noncoplanar junctions or holes via a bounding box.
export function mergeRoofFaces(roofs){const out=roofs.map(r=>({...r,points:r.points.map(p=>[...p])}));let again=true;while(again){again=false;outer:for(let i=0;i<out.length;i++)for(let j=i+1;j<out.length;j++){const a=out[i],b=out[j];if(Math.abs(a.dzdx-b.dzdx)>.015||Math.abs(a.dzdy-b.dzdy)>.015||!b.points.every(p=>Math.abs(p[2]-(a.z0+a.dzdx*p[0]+a.dzdy*p[1]))<.035))continue;const edges=new Set(a.points.map((p,k)=>[xyzKey(p),xyzKey(a.points[(k+1)%a.points.length])].sort().join('|')));if(!b.points.some((p,k)=>edges.has([xyzKey(p),xyzKey(b.points[(k+1)%b.points.length])].sort().join('|'))))continue;const h=hull([...a.points,...b.points]);if(h.length<3||Math.abs(area(h)-area(a.points)-area(b.points))>Math.max(.002,area(h)*1e-5))continue;out[i]={...a,id:[a.id,b.id].sort().join('+'),points:h};out.splice(j,1);again=true;break outer;}}return out.sort((a,b)=>(inside([0,0],a.points)?0:Math.min(...a.points.map(p=>Math.hypot(p[0],p[1]))))-(inside([0,0],b.points)?0:Math.min(...b.points.map(p=>Math.hypot(p[0],p[1])))));}
export function suggestedRoof(roofs){return [...roofs].filter(r=>inside([0,0],r.points)).sort((a,b)=>b.z0-a.z0||area(a.points)-area(b.points))[0]||null;}
export function moduleVertices3d(m,bearing=0){const rise=Math.sin(rad(m.tilt))*m.height/2;return corners(m,bearing).map(([x,y],i)=>[x,y,m.z+(i<2?rise:-rise)]);}
export function editorExtent(modules,roof){const coords=modules.flatMap(m=>corners(m));if(!coords.length&&roof)coords.push(...roof.points);const max=coords.reduce((n,p)=>Math.max(n,Math.abs(p[0]),Math.abs(p[1])),0);return Math.max(10,Math.min(80,Math.ceil((max+3)/5)*5||15));}
export function roofPreview(roofs,modules,bearing,view,moduleColor,angle=35,selectedRoof=null,obstacles=[]){
 const q=rad(angle),c=Math.cos(q),s=Math.sin(q),around=pts=>pts.some(p=>Math.abs(p[0])<=view&&Math.abs(p[1])<=view)||inside([0,0],pts);
 const faces=roofs.filter(r=>around(r.points)).map(r=>{const direction=rad(r.azimuth??180),shade=42+Math.sin(rad(r.slope))*Math.cos(direction-q)*18;return {points:r.points,roof:true,selected:r.id===selectedRoof,color:`hsl(211,12%,${Math.max(28,Math.min(65,shade))}%)`};});
 for(const o of obstacles){const ring=z=>Array.from({length:16},(_,i)=>[o.x+Math.cos(i*Math.PI/8)*o.radius,o.y+Math.sin(i*Math.PI/8)*o.radius,z]),lo=ring(o.base_z),hi=ring(o.top_z),color=o.kind!=='solid'?'#65b97a':'#d18a51';for(let i=0;i<16;i++)faces.push({points:[lo[i],lo[(i+1)%16],hi[(i+1)%16],hi[i]],color,obstacle:true});faces.push({points:hi,color,obstacle:true});}
 for(const m of modules)faces.push({points:moduleVertices3d(m,bearing),color:moduleColor(m),id:m.id});if(!faces.length)return null;
 const reference=modules.length?modules.reduce((p,m)=>[p[0]+m.x/modules.length,p[1]+m.y/modules.length,p[2]+m.z/modules.length],[0,0,0]):[0,0,suggestedRoof(roofs)?.z0??faces[0].points[0][2]];
 const project=([x,y,h])=>[x*c-y*s,-(x*s+y*c)*.58-(h-reference[2])*.82],depth=f=>f.points.reduce((n,p)=>n+p[0]*s+p[1]*c,0)/f.points.length;
 // A roof-only preview, not a physical occlusion renderer. Draw panels on
 // top of the roof surfaces so every configured module remains inspectable.
 faces.sort((a,b)=>(a.roof?0:a.obstacle?1:2)-(b.roof?0:b.obstacle?1:2)||depth(b)-depth(a));
 const center=project(reference),projectedModules=faces.filter(f=>!f.roof&&!f.obstacle).flatMap(f=>f.points.map(project)),needed=projectedModules.reduce((max,p)=>Math.max(max,Math.abs(p[0]-center[0]),Math.abs(p[1]-center[1])),0)+3,half=Math.max(view*.8,needed);
 return {viewBox:[center[0]-half,center[1]-half,2*half,2*half].join(' '),faces:faces.map(f=>({...f,projected:f.points.map(project)}))};
}
const newObstacle=()=>({kind:'solid',x:null,y:null,radius:.25,base_z:null,top_z:null,confirmed:false,leaf_on_transmission:.15,leaf_off_transmission:.55,leaf_start_month:5,leaf_end_month:10});
// Evidence is only a suggestion; the lower edge and explicit confirmation are mandatory.
export function vegetationObstacle(c){return {...newObstacle(),kind:c.leaf_type_hint==='deciduous_possible'?'deciduous':c.leaf_type_hint==='evergreen_possible'?'evergreen':'solid',x:c.x,y:c.y,radius:c.equivalent_radius_m,top_z:c.top_elevation_estimate_m??null};}
const vegetationHint=c=>c.leaf_type_hint==='deciduous_possible'?'Laubbaum möglich':c.leaf_type_hint==='evergreen_possible'?'Nadelbaum möglich':'Baumtyp unbekannt';
export function vegetationBoxes(scan,selected){return (scan?.candidates||[]).filter(c=>Array.isArray(c.bounds)&&c.bounds.length===4&&c.bounds.every(Number.isFinite)&&c.bounds[2]>c.bounds[0]&&c.bounds[3]>c.bounds[1]).map(c=>{const [l,b,r,t]=c.bounds;return `<rect x="${l}" y="${-t}" width="${r-l}" height="${t-b}" fill="#64c989" fill-opacity="${c.id===selected?0.25:0.09}" stroke="#64c989" stroke-width="1.5" stroke-dasharray="4 3" vector-effect="non-scaling-stroke" pointer-events="none"/>`;}).join('');}
export function validateObstacle(o){const valid=(v,min,max)=>Number.isFinite(v)&&v>=min&&v<=max;if(!['solid','deciduous','evergreen'].includes(o.kind)||o.confirmed!==true)throw Error('Art und gemessene bzw. geschätzte Geometrie ausdrücklich bestätigen.');if(!valid(o.x,-80,80)||!valid(o.y,-80,80)||!valid(o.radius,.05,15)||Math.abs(o.x)+o.radius>80||Math.abs(o.y)+o.radius>80||!valid(o.base_z,-100,3000)||!valid(o.top_z,-100,3000)||!valid(o.top_z-o.base_z,.05,50))throw Error('Position, Radius oder absolute Höhen ungültig.');if(o.kind==='deciduous'&&(!valid(o.leaf_on_transmission,0,1)||!valid(o.leaf_off_transmission,0,1)||o.leaf_off_transmission<o.leaf_on_transmission||![o.leaf_start_month,o.leaf_end_month].every(n=>Number.isInteger(n)&&n>=1&&n<=12)))throw Error('Laubmonate und Durchlässigkeit prüfen.');if(o.kind==='evergreen'&&!valid(o.leaf_on_transmission,0,1))throw Error('Ganzjährige Durchlässigkeit prüfen.');return o;}
export function limitingPoints(h,bearing=0){if(!h?.limiting_distance_m)return [];return h.azimuth_deg.flatMap((a,i)=>{const d=h.limiting_distance_m[i],angle=h.center_deg[i];if(!Number.isFinite(d)||d<=0||!Number.isFinite(angle)||angle<=0)return [];const t=rad(a+bearing);return [[h.point[0]+Math.sin(t)*d,h.point[1]+Math.cos(t)*d,angle]];});}
export function horizonProfile(h,row){if(!h?.azimuth_deg?.length)return '';const a=h.azimuth_deg,x=v=>18+v/360*344,y=v=>88-Math.max(0,Math.min(90,v))/90*78,line=rows=>a.map((v,i)=>`${x(v)},${y(rows[i])}`).join(' ');const envelope=line(h.max_deg)+' '+[...a].reverse().map((v,i)=>`${x(v)},${y(h.min_deg[a.length-1-i])}`).join(' ');const bands=(h.manual||[]).map(o=>a.map((v,i)=>o.lower_deg[i]==null?'':`<line x1="${x(v)}" x2="${x(v)}" y1="${y(o.lower_deg[i])}" y2="${y(o.upper_deg[i])}" class="${o.kind!=='solid'?'canopy-band':'solid-band'}"/>`).join('')).join('');const sun=Number.isFinite(row?.solar_azimuth_deg)&&Number.isFinite(row?.solar_elevation_deg)&&row.solar_elevation_deg>0?`<circle class="sun-dot" cx="${x(row.solar_azimuth_deg)}" cy="${y(row.solar_elevation_deg)}" r="3"/>`:'';return `<svg class="horizon-plot" viewBox="0 0 380 106" role="img" aria-label="DSM-Höhenwinkel über der Windrichtung">${[0,30,60,90].map(v=>`<path d="M18 ${y(v)} H362" class="h-grid"/><text x="3" y="${y(v)+2}">${v}°</text>`).join('')}<polygon points="${envelope}" class="h-envelope"/><polyline points="${line(h.center_deg)}" class="h-center"/>${bands}${sun}${['N','O','S','W','N'].map((v,i)=>`<text x="${x(i*90)}" y="101" text-anchor="middle">${v}</text>`).join('')}</svg>`;}
export function gridModules(anchor,template,rows,cols,gap,bearing=0,roof=null){
 if(!Number.isInteger(rows)||!Number.isInteger(cols)||rows<1||cols<1||rows*cols>80||!Number.isFinite(gap)||gap<0||gap>2)throw Error('Ungültiges Modulraster (max. 80 Module).');
 const a=axes(template.azimuth,template.tilt,bearing),out=[];
 for(let r=0;r<rows;r++)for(let c=0;c<cols;c++){
  const u=(c-(cols-1)/2)*(template.width+gap),v=(r-(rows-1)/2)*(template.height+gap);
  const m={...template,x:anchor[0]+u*a.across[0]+v*a.down[0],y:anchor[1]+u*a.across[1]+v*a.down[1]};
  if(roof){m.z=roof.z0+roof.dzdx*m.x+roof.dzdy*m.y+.25;if(!corners(m,bearing).every(p=>inside(p,roof.points)))throw Error('Das Raster passt nicht vollständig auf die gewählte Dachfläche. Raster verkleinern oder Pin ändern.');}
  if(Math.abs(m.x)>80||Math.abs(m.y)>80)throw Error('Module liegen außerhalb des lokalen 160-m-Editorbereichs.');out.push(m);
 }return out;
}
const CSS=`:host{display:block;min-width:0;container-type:inline-size;color:var(--primary-text-color,#202124);--surface:var(--secondary-background-color,rgba(127,127,127,.09));--muted:var(--secondary-text-color,#8593a1);--accent:var(--primary-color,#53a1dc);--line:var(--divider-color,rgba(127,127,127,.24))}*{box-sizing:border-box}ha-card{display:block;background:var(--ha-card-background,var(--card-background-color));border-radius:var(--ha-card-border-radius,22px);overflow:hidden}.body{padding:16px;display:grid;gap:14px;min-width:0}.head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}.head h2{margin:0;font-size:1.4rem;letter-spacing:-.04em}.meta,.hint{color:var(--muted);font-size:.77rem;line-height:1.4}.tag{border:1px solid var(--line);border-radius:20px;padding:5px 9px;font-size:.73rem;font-weight:650}.toolbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center}.toolbar>*{max-width:100%}button,input,select{font:inherit;color:inherit}button,select,input{border:1px solid var(--line);background:var(--surface);border-radius:10px;padding:8px;min-width:0}button{min-height:42px;font-size:.82rem;cursor:pointer;font-weight:600}button.primary,button[aria-pressed=true]{background:color-mix(in srgb,var(--accent) 21%,var(--surface));border-color:var(--accent);color:var(--primary-text-color)}button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--accent)}.cols{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(210px,1fr);gap:12px}.mapbox{border:1px solid var(--line);border-radius:16px;overflow:hidden;background:var(--surface);min-width:0}.map{width:100%;height:auto;aspect-ratio:1/1;display:block;touch-action:manipulation}.roof{fill:rgba(127,160,169,.25);stroke:var(--muted);stroke-width:.35}.roof.selected{fill:rgba(83,161,220,.25);stroke:var(--accent);stroke-width:.6}.grid{stroke:rgba(127,127,127,.18);stroke-width:.12}.module{stroke:#dbe8f0;stroke-width:.25;cursor:pointer}.module.selected{stroke:#ffdd75;stroke-width:.65}.modlabel{pointer-events:none;fill:#fff;text-anchor:middle;dominant-baseline:middle;font-size:.9px;font-weight:700;paint-order:stroke;stroke:#18212b;stroke-width:.16}.north{font-size:2.1px;fill:var(--muted);font-weight:750}.form{min-width:0;display:grid;gap:8px;align-content:start}.form h3{margin:0;font-size:1rem}.fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.fields label{display:grid;gap:3px;font-size:.71rem;color:var(--muted)}.fields input,.fields select{width:100%;height:38px;font-size:.82rem;color:var(--primary-text-color)}.fields .wide{grid-column:1/-1}.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(126px,100%),1fr));gap:7px}.kpi{border:1px solid var(--line);border-radius:12px;padding:9px;min-width:0;display:grid;gap:4px}.kpi b{font-size:1.04rem;overflow-wrap:anywhere}.kpi span{font-size:.73rem;color:var(--muted)}.period{display:grid;grid-template-columns:1fr auto;align-items:center;gap:7px}.period input{width:100%;padding:0;accent-color:var(--accent)}.tables{overflow:auto;max-height:230px}.tables table{width:100%;border-collapse:collapse;font-size:.77rem;text-align:right;white-space:nowrap}.tables th,.tables td{padding:7px 5px;border-bottom:1px solid var(--line)}.tables td:first-child,.tables th:first-child{text-align:left}.warning{color:#e9a656}.error{color:var(--error-color,#ce5353)}.actions{display:flex;gap:7px;flex-wrap:wrap}.actions>button{flex:1}.legend{display:flex;align-items:center;gap:5px;font-size:.72rem;color:var(--muted);padding:4px 9px 10px}.gradient{height:8px;flex:1;border-radius:20px;background:linear-gradient(90deg,#35c59b,#f0c458,#df5959)}.mapbox{position:relative;align-self:start}.map{background:linear-gradient(145deg,#2c3846,#182532)}.photo-map .roof{fill:rgba(255,255,255,.07);stroke:#f5f7fc;stroke-opacity:.55}.roof,.roof.selected,.module,.module.selected,.grid{vector-effect:non-scaling-stroke}.roof{stroke-width:1.2}.roof.selected,.photo-map .roof.selected{fill:rgba(71,181,255,.13);stroke:#58c6ff;stroke-width:2;stroke-opacity:1}.module{stroke-width:.8;fill-opacity:.88}.module.selected{stroke-width:2;fill-opacity:.95}.grid{stroke-width:.7}.modlabel{stroke-width:.045;paint-order:stroke;stroke-linejoin:round}.north{fill:#fff}.map-caption{padding:7px 10px 0;font-size:.67rem;color:var(--muted);line-height:1.35}.view-switch{padding:6px;border-radius:12px;background:var(--surface)}.preview-roof{stroke:#bcc4cb;stroke-width:1;vector-effect:non-scaling-stroke}.preview-roof.selected{stroke:#6ad7ff;stroke-width:2}.preview-obstacle{stroke:#f6dfa9;stroke-width:.7;fill-opacity:.38;vector-effect:non-scaling-stroke}.obstacle-circle{stroke:#f4b77a;fill:#d28b44;fill-opacity:.4;stroke-width:1.6;vector-effect:non-scaling-stroke;cursor:pointer}.obstacle-circle.canopy{fill:#4caf75;stroke:#8fea9e}.obstacle-circle.chosen{stroke:#fff;stroke-width:3}.dsm-dot{fill:#ffb15e;stroke:#fff;stroke-width:.5;vector-effect:non-scaling-stroke;pointer-events:none}.sun-arrow{stroke:#ffda69;fill:none;stroke-width:2;vector-effect:non-scaling-stroke;pointer-events:none}.sun-arrow path,.sun-arrow circle{vector-effect:non-scaling-stroke}.sun-arrow circle{fill:#ffda69}.shadow-tools{border:1px solid var(--line);border-radius:14px;padding:12px;display:grid;gap:10px;background:var(--surface)}.shadow-tools h3{margin:0;font-size:1rem}.shadow-tools .fields{grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr))}.confirm-ob{display:flex!important;align-items:center;gap:6px}.confirm-ob input{width:20px;height:20px}.horizon-plot{width:100%;display:block;background:var(--ha-card-background,var(--card-background-color));border-radius:10px;overflow:visible}.horizon-plot text{fill:var(--muted);font-size:7px}.h-grid{stroke:var(--line);stroke-width:.4}.h-envelope{fill:#9ba9b5;fill-opacity:.3}.h-center{fill:none;stroke:#aabfce;stroke-width:1.1}.canopy-band{stroke:#69bd88;stroke-width:1.7;opacity:.65}.solid-band{stroke:#eaa267;stroke-width:1.7;opacity:.65}.sun-dot{fill:#ffda69;stroke:#d69c33}.horizon-label{font-size:.84rem;font-weight:650}.preview-module{stroke:#fff;stroke-width:1.1;vector-effect:non-scaling-stroke}.empty-preview{display:grid;place-items:center;min-height:220px;color:var(--muted);padding:16px;text-align:center}.advanced{border:1px solid var(--line);border-radius:10px;padding:8px;font-size:.78rem;color:var(--muted)}.advanced summary{cursor:pointer;min-height:25px;line-height:25px}.advanced .fields{padding-top:7px}.head h2{font-size:1.58rem}.kpi{background:var(--surface)}@container(max-width:550px){.cols{grid-template-columns:1fr}.body{padding:12px}.form{gap:7px}.period{grid-template-columns:1fr}.map{aspect-ratio:1/1}}`;
const read16=encoded=>{
 const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
 return new Uint16Array(bytes.buffer);
};
// This curve is a display transfer function, not an irradiance correction.
// It makes partial canopy shade visible even on a cloudy day.
export function visualShade(transmission){
 return Math.sqrt(1-Math.max(0,Math.min(1,transmission)));
}
class RoofRaster{
 constructor(s){
  const {n,scale,solid,canopy,rows,cols,base}=s.surface;
  this.n=n;this.scale=scale;this.base=base;
  this.z=Float32Array.from(read16(solid),x=>x/100+base);
  this.crown=new Float32Array(n*n);
  const c=read16(canopy);
  let max=base;
  for(let i=0,r=0;i<n;i++){
   if(i===rows[r+1])r++;
   for(let j=0,k=0;j<n;j++){
    if(j===cols[k+1])k++;
    const p=i*n+j,h=c[r*cols.length+k]/10;
    if(h>0)this.crown[p]=this.z[p]+h;
    max=Math.max(max,this.z[p],this.crown[p]);
   }
  }
  this.objects=s.layout.obstacles||[];
  for(const o of this.objects){
   max=Math.max(max,o.top_z);
   if(o.kind==='solid')continue;
   for(let i=0;i<n*n;i++)
    if(((i%n+.5-n/2)/scale-o.x)**2+((n/2-.5-Math.floor(i/n))/scale-o.y)**2<=o.radius**2)this.crown[i]=0;
  }
  this.max=max;
  this.canvas=document.createElement('canvas');
 }
 layer(v,angle,elevation,month,relief,contrast,fast=false){
  const {z,crown,n,scale,canvas,max}=this;
  const w=Math.min(n,Math.round(v*scale)*2);
  if(canvas.width!==w)canvas.width=canvas.height=w;
  const ctx=canvas.getContext('2d'),img=ctx.createImageData(w,w),rgba=img.data;
  const dx=Math.sin(rad(angle)),dy=-Math.cos(rad(angle)),rise=Math.tan(rad(elevation))/scale;
  const leaf=[.68,.68,.60,.38,.16,.12,.12,.12,.16,.33,.56,.68][month-1];
  this.trace=(x,y,origin)=>{
   let light=1;
   for(let d=1.6,h=origin+d*rise;h<max;d++,h+=rise){
    const u=x+.5+dx*d,t=y+.5+dy*d;
    if(u<0||u>=n||t<0||t>=n)break;
    const k=(t|0)*n+(u|0);
    if(z[k]>h+.09){light=0;break}
    if(crown[k]>h)light=leaf;
   }
   for(const o of this.objects){
    const a=o.x*scale+n/2-x-.5,b=-o.y*scale+n/2-y-.5;
    const along=a*dx+b*dy,q=(o.radius*scale)**2-(a*dy-b*dx)**2;
    if(q<0)continue;
    const l=Math.sqrt(q);
    if(along+l<=0||origin+Math.max(0,along-l)*rise>o.top_z||origin+(along+l)*rise<o.base_z)continue;
    const lo=o.leaf_start_month??5,hi=o.leaf_end_month??10;
    const on=o.kind==='evergreen'||(lo<=hi?month>=lo&&month<=hi:month>=lo||month<=hi);
    light*=o.kind==='solid'?0:(on?o.leaf_on_transmission:o.leaf_off_transmission)??1;
   }
   return light;
  };
  const shift=(n-w)/2,stride=Math.max(1,Math.ceil(w/(fast?110:240)));
  for(let i=0;i<w;i+=stride)for(let j=0;j<w;j+=stride){
   const bh=Math.min(stride,w-i),bw=Math.min(stride,w-j);
   const x=j+shift+bw/2-.5,y=i+shift+bh/2-.5,p=Math.round(y)*n+Math.round(x);
   const tree=crown[p]>0,origin=tree?crown[p]:z[p];
   const light=this.trace(x,y,origin),shade=visualShade(light)*contrast;
   let color;
   if(relief){
    const height=origin-this.base;
    const tone=tree?[48+height*2,106+height*3,96+height*2]:height>4?[95+height*8,115+height*7,136+height*6]:[64,83,98];
    color=[...tone.map(t=>t*(1-shade*.72)),255];
   }else if(tree){
    color=[27,119-84*shade,81-35*shade,78+98*shade];
   }else{
    // Solid shade is dark navy, transmitted canopy shade a softer blue.
    color=[9,25,light>0?66:43,Math.round(204*shade)];
   }
   for(let dy=0;dy<bh;dy++)for(let dx=0;dx<bw;dx++)rgba.set(color,((i+dy)*w+j+dx)*4);
  }
  ctx.putImageData(img,0,0);
  return w/(2*scale);
 }
}
// The local mask resolves the projected shadow across the panel plane.
// Electrical sampling and the reported percentage remain server values.
export function panelMask(m,b,api,raster,reading,fast=false){
 const W=30,H=60,out=new Float32Array(W*H);
 if(!reading?.front){out.fill(.39);return out}
 const target=1-reading.shade/100;
 if(target===0||target===1){out.fill(target);return out}
 const P=(u,v)=>api.panelPoint(m,b,u,v),p=P(-.5,-.5);
 const du=P(.5,-.5).map((v,i)=>(v-p[i])/W),dv=P(-.5,.5).map((v,i)=>(v-p[i])/H);
 let sum=0;
 if(!fast)for(let j=0;j<H;j++)for(let i=0;i<W;i++){
  const u=i+.5,v=j+.5;
  const light=raster.trace((p[0]+u*du[0]+v*dv[0])*raster.scale+raster.n/2-.5,
    raster.n/2-(p[1]+u*du[1]+v*dv[1])*raster.scale-.5,p[2]+u*du[2]+v*dv[2]);
  sum+=light;out[j*W+i]=light;
 }
 // Far-field DSM and the solar disc may reveal a shadow outside the local tile.
 // Preserve that evidence with continuous interpolation of the server grid.
 if(fast||Math.abs(sum/out.length-target)>.12){
  const cells=api.panelCells(m,b,reading.samples),nx=cells.length/3;
  if(nx){
   const cell=(x,y)=>cells[Math.max(0,Math.min(nx-1,x))*3+Math.max(0,Math.min(2,y))].transmission/100;
   for(let j=0;j<H;j++)for(let i=0;i<W;i++){
    const u=(i+.5)*nx/W-.5,v=(j+.5)*3/H-.5,x=Math.floor(u),y=Math.floor(v);
    const row=k=>cell(x,k)*(1-u+x)+cell(x+1,k)*(u-x);
    out[j*W+i]=row(y)*(1-v+y)+row(y+1)*(v-y);
   }
  }else if(Number.isFinite(target))out.fill(target);
 }
 // Small separable penumbra filter, followed by mean alignment to the forecast.
 const tmp=new Float32Array(out.length);
 sum=0;
 for(let i=0;i<out.length;i++)tmp[i]=(out[i%W?i-1:i]+2*out[i]+out[i%W===W-1?i:i+1])/4;
 for(let i=0;i<out.length;i++){
  out[i]=(tmp[i<W?i:i-W]+2*tmp[i]+tmp[i<out.length-W?i+W:i])/4;
  sum+=out[i];
 }
 const mean=sum/out.length;
 if(Number.isFinite(target)&&target>=0&&target<=1&&mean!==target){
  for(let i=0;i<out.length;i++)out[i]=mean>target?out[i]*target/mean:1-(1-out[i])*(1-target)/(1-mean);
 }
 return out;
}
function drawTexture(canvas,mask,heat,beam,diff,known,base,visible){
 const ctx=canvas.getContext('2d'),img=ctx.createImageData(30,60);
 const colors=base?.match(/[0-9a-f]{2}/gi)?.map(x=>parseInt(x,16));
 for(let k=0;k<mask.length;k++){
  if(visible&&!visible(k))continue;
  const t=mask[k],i=k*4;
  if(heat){
   const hue=(215-175*Math.min(1,(beam*t+diff)/(known?1000:1)))/60;
   const channel=n=>Math.round(255*(.47-.3854*Math.max(-1,Math.min((n+hue)%6-1,4-(n+hue)%6,1))));
   img.data.set([channel(0),channel(4),channel(2),255],i);
  }else{
   const a=.94*visualShade(t);
   for(let j=0;j<3;j++)img.data[i+j]=colors?colors[j]*(1-a)+[4,21,43][j]*a:[4,21,43][j];
   img.data[i+3]=colors?255:Math.round(255*a);
  }
 }
 ctx.putImageData(img,0,0);
}
function textureCanvas(){
 const canvas=document.createElement('canvas');canvas.width=30;canvas.height=60;return canvas;
}
function panelColor(m){
 return m.groupIndex>0?['#d98a35','#459c83','#cb6497'][m.groupIndex-1]:['#168ab9','#9461bf','#278575','#b36a25'][(m.mppt-1)%4]||'#168ab9';
}

export const mapCSS=`
#sunmap{background:#101f2d;color:#eef6ff;border-radius:16px;padding:14px;max-width:740px;margin:auto;font:14px system-ui}
#sunmap .bar{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:6px 0}
#sunmap button,#sunmap input{color:white;background:#20384b;border:1px solid #405669;padding:8px;border-radius:9px;font:inherit;color-scheme:dark;cursor:pointer}
#sunmap button[aria-pressed=true]{color:#102a31;background:#74e0c3}
#sunmap svg{width:100%;display:block;border-radius:12px;background:#344351}
#sunmap #shadowMap{position:relative;width:100%;max-width:850px;aspect-ratio:1;margin:auto;overflow:hidden;border-radius:12px;background:#344351}
#sunmap #shadowMap>svg,#sunmap #shadowMap>canvas{position:absolute;inset:0;width:100%;height:100%;max-width:none;margin:0;border-radius:0;background:transparent}
#sunmap #mapPhoto,#sunmap #mapPixels{pointer-events:none}
#sunmap #mapLines{touch-action:pan-y}
#sunmap small{color:#bbcedc;line-height:1.55}
#sunmap input[type=range]{flex:1;min-width:80px;accent-color:#74e0c3;padding:0}
#sunmap #summary{color:#8ce4cb;font-size:13px;margin:9px 0}#sunmap #status{font-size:13px;color:#c2d5e5;margin:10px 0}#sunmap strong{font-variant-numeric:tabular-nums;font-size:18px}
`;
function renderOblique(view,target){
 const {raster:r,scene:s,host:h}=view;
 const n=r.n,w=960,ht=760;
 target.width=w;target.height=ht;
 const ctx=target.getContext('2d'),img=ctx.createImageData(w,ht),pix=img.data;
 const az=rad(view.rot??-41),co=Math.cos(az),si=Math.sin(az),ca=.68,sa=Math.sqrt(1-ca*ca);
 const scale=w/(h.view*2.55),center=r.z[(n/2)*n+n/2]-2;
 const step=1/scale;
 const shadow=r.canvas.getContext('2d').getImageData(0,0,r.canvas.width,r.canvas.height),sz=shadow.width;
 const L=1.65*h.view;
 // Orthographic height-field renderer. Traverse each view column front to back.
 for(let col=0;col<w;col++){
  const u=(col-w/2)*step;
  let lower=ht,prevZ=null;
  for(let d=L;d>=-L;d-=step*.75){
   const x=u*co+d*si,y=u*si-d*co;
   const ix=Math.floor(n/2+x*r.scale),iy=Math.floor(n/2-y*r.scale);
   if(ix<0||ix>=n||iy<0||iy>=n)continue;
   const k=iy*n+ix,tree=r.crown[k]>0,z=tree?r.crown[k]:r.z[k];
   const top=Math.max(0,Math.round(ht*.5+scale*(d*ca-(z-center)*sa)));
   const edge=prevZ!==null&&z-prevZ>.6;
   prevZ=z;
   if(top>=lower)continue;
   const a=ix-(n-sz)/2,b=iy-(n-sz)/2;
   let t=.96;
   if(a>=0&&a<sz&&b>=0&&b<sz)t=1-shadow.data[(b*sz+a)*4+3]/265;
   const height=z-r.base;
   let rgb=tree?[49+height*2,111+height*3,98+height*1.7]:height>4?[130+height*6,151+height*5,166+height*5]:[83,104,121];
   if(!tree&&height>4){
    const slope=r.z[k+1]-r.z[k-1];
    if(Math.abs(slope)<.4)t*=.89+Math.max(-.13,Math.min(.11,slope*.6))
   }
   for(let j=top;j<lower;j++){
    const p=(j*w+col)*4,v=edge&&j>top+1?(tree?.62:.5):1;
    pix[p]=rgb[0]*t*v;pix[p+1]=rgb[1]*t*v;pix[p+2]=rgb[2]*t*v;pix[p+3]=255
   }
   lower=top;
  }
 }
 ctx.putImageData(img,0,0);
 const project=([x,y,z])=>[w/2+scale*(x*co+y*si),ht/2+scale*((x*si-y*co)*ca-(z-center)*sa)];
 // Draw panel cells only when no higher foreground surface obscures them.
 const visible=([x,y,z])=>{
  for(let d=.12;d<2*L;d+=.1){
   const i=Math.floor(n/2+(x+si*d)*r.scale),j=Math.floor(n/2-(y-co*d)*r.scale);
   if(i<0||j<0||i>=n||j>=n)break;
   const k=j*n+i;
   if(Math.max(r.z[k],r.crown[k])>z+d*ca/sa+.1)return false;
  }return true
 };
 const source=view.frames[view.index].modules;
 for(const m of s.layout.modules){
  const a=source[m.id];
  if(!a?.samples)continue;
  const P=(u,v)=>view.api.panelPoint(m,s.bearing,u,v);
  const [A,B,C]=[P(-.5,-.5),P(.5,-.5),P(-.5,.5)].map(project);
  const tex=view.texture;
  drawTexture(tex,view.masks.get(m.id),false,0,0,false,panelColor(m),
    k=>visible(P((k%30+.5)/30-.5,(Math.floor(k/30)+.5)/60-.5)));
  ctx.save();
  ctx.transform(B[0]-A[0],B[1]-A[1],C[0]-A[0],C[1]-A[1],A[0],A[1]);
  ctx.drawImage(tex,.015,.015,.97,.97);ctx.restore();
 }
}

class SunMap extends HTMLElement{
 disconnectedCallback(){
  clearInterval(this.timer);this.timer=null;
  clearTimeout(this.settle);this.settle=null;
  if(this.paintRequest!=null){cancelAnimationFrame(this.paintRequest);this.paintRequest=null}
 }
 queuePaint(fast=false){
  this.nextFast=fast;
  if(this.paintRequest!=null)return;
  this.paintRequest=requestAnimationFrame(()=>{
   this.paintRequest=null;
   if(this.isConnected&&this.frames?.length)this.paint(this.nextFast);
  });
 }
 stopPlayback(){
  clearInterval(this.timer);this.timer=null;
  const play=this.querySelector('#play');if(play)play.textContent='▶';
 }
 updateControls(){
  this.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(this.mode===+b.dataset.mode&&!this.tilt)));
  for(const [id,value] of [['cloud',this.clouds],['relief',this.relief],['tilt',this.tilt]])this.querySelector('#'+id)?.setAttribute('aria-pressed',String(!!value));
  this.queuePaint(false);
 }
 async load(host,date){
  this.host=host;this.follow=!date;this.texture??=textureCanvas();const serial=this.serial=(this.serial||0)+1;host.view=Math.max(5,Math.min(24,host.view));this.frames=null;this.mode??=0;this.clouds??=true;
  this.disconnectedCallback();this.textContent='Sonnenlauf wird berechnet …';
  const ask=(type,extra={})=>host._hass.callWS({type:'solar_forecast_3d/'+type,entry_id:host.id,...extra});
  try{
   const [api,scene,day,now]=await Promise.all([import('/solar_forecast_3d/live-shadow.js?v=0.1.0-alpha.20'),ask('local_surface'),ask('shadow_day',{minutes:true,...(date?{date}:{})}),ask('shadow_now')]);
   if(this.serial!==serial)return;
   this.raster=new RoofRaster(scene);this.api=api;this.scene=scene;this.date=day.date;this.nightPreview=!date&&!now.daylight;
   let modules={};
   const rows=day.frames.map(f=>({...f,modules:modules=f.modules||{...modules,...f.changes}}));
   this.frames=rows.filter(f=>f.daylight);
   if(!this.frames.length)throw Error('Keine Tageslichtdaten');
   api.attachWeather(this.frames,now);
   this.index=date||!now.daylight?Math.floor(this.frames.length/2):api.nearestFrame(this.frames,now.time);
   this.clock=new Intl.DateTimeFormat('de-DE',{timeZone:scene.timezone||'Europe/Berlin',hour:'2-digit',minute:'2-digit'});
   if(host.jump){
    const k=this.frames.findIndex(row=>this.clock.format(new Date(row.time))===host.jump);
    if(k>=0)this.index=k;
    host.jump=null;
   }
   this.build();
  }catch(e){if(serial!==this.serial)return;this.textContent='Schattenkarte nicht verfügbar · '+host.reason(e);const b=document.createElement('button');b.textContent='Heute laden';b.onclick=()=>this.load(host);this.append(b)}
 }
 build(){
  this.disconnectedCallback();
  this.innerHTML=`<div class="bar"><strong>Schattenkarte</strong><span style="flex:1"></span><input aria-label="Datum" type="date" min="2000-01-01" max="2100-12-31" value="${esc(this.date)}"><button id="today">Heute</button></div>
  <div class="bar">${['Schatten','Einstrahlung','Direktverlust'].map((m,i)=>`<button data-mode="${i}" aria-pressed="${this.mode===i&&!this.tilt}">${m}</button>`).join('')}<button id="cloud" aria-pressed="${this.clouds}">Wolken</button><button id="relief" aria-pressed="${!!this.relief}">Höhenmodell</button><button id="tilt" aria-pressed="${!!this.tilt}">3D</button></div>
  <div class="bar" id="status"></div><div id="shadowMap"><svg id="mapPhoto" aria-hidden="true"><image/></svg><canvas id="mapPixels" width="850" height="850" aria-hidden="true"></canvas><svg id="mapLines" viewBox="-15 -15 30 30" aria-label="Schatten auf dem Dach"></svg></div><canvas id="oblique" aria-label="Schräge 3D-Ansicht der Gebäude und Kronen" style="width:100%;border-radius:12px;display:none;background:#142b38"></canvas><div id="rotation" class="bar" style="display:none">Drehen <input type="range" min="-180" max="180" aria-label="3D drehen" value="${this.rot??-41}"></div>
  <div class="bar" id="summary"></div><div class="bar"><button id="play" aria-label="Tagesverlauf starten oder pausieren">▶</button><strong id="hour"></strong><input aria-label="Uhrzeit" type="range" min="0" max="${this.frames.length-1}"><button id="plus">+</button><button id="minus">−</button></div><small id="legend"></small>`;
  const q=s=>this.querySelector(s);
  this.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>{this.stopPlayback();this.tilt=false;this.mode=+b.dataset.mode;this.updateControls()});
  q('#tilt').onclick=()=>{this.stopPlayback();this.tilt=!this.tilt;this.relief=false;this.mode=0;this.updateControls()};
  q('#rotation input').oninput=e=>{this.rot=+e.target.value;this.queuePaint(true)};
  q('#rotation input').onchange=()=>this.queuePaint(false);
  q('#relief').onclick=()=>{this.stopPlayback();this.tilt=false;this.relief=!this.relief;this.updateControls()};
  q('#cloud').disabled=this.frames.every(r=>r.sky.cloud==null);
  q('#cloud').hidden=q('#cloud').disabled;
  q('#cloud').onclick=()=>{this.clouds=!this.clouds;this.updateControls()};
  q('#today').onclick=()=>this.load(this.host);
  q('[type=date]').onchange=e=>{if(e.target.validity.valid)this.load(this.host,e.target.value)};
  const timeSlider=q('[aria-label=Uhrzeit]');
  timeSlider.oninput=e=>{
   this.stopPlayback();this.follow=false;this.index=+e.target.value;
   this.queuePaint(true);clearTimeout(this.settle);this.settle=setTimeout(()=>this.queuePaint(false),180);
  };
  timeSlider.onchange=()=>{clearTimeout(this.settle);this.queuePaint(false)};
  q('#play').onclick=()=>{
   if(this.timer){this.stopPlayback();this.queuePaint(false);return}
   this.follow=false;q('#play').textContent='Ⅱ';this.timer=setInterval(()=>{this.index=(this.index+4)%this.frames.length;this.queuePaint(true)},200)
  };
  for(const [id,k] of [['plus',.8],['minus',1.25]])q('#'+id).onclick=()=>{this.host.view=Math.min(24,Math.max(5,this.host.view*k));this.queuePaint(false)};
  this.paint()
 }
 paint(fast=false){
  const {scene:s,api,host:h,mode}=this,f=this.frames[this.index],sky=f.sky,b=s.bearing||0,v=h.view;
  const q=x=>this.querySelector(x),svg=q('#mapLines'),photoLayer=q('#mapPhoto'),time=i=>this.clock.format(new Date(this.frames.at(i).time));
  const photo=h.photoEnabled&&aerialPlacement(h.photo),cloud=sky.cloud;
  q('#hour').textContent=time(this.index);q('[aria-label=Uhrzeit]').value=this.index;
  q('#status').textContent=(this.nightPreview?'Nacht · Tagesvorschau · ':this.follow&&h.dashboard?'Live · ':'')+'☀ '+num(f.elevation)+'° Höhe  ·  '+num(f.azimuth,0)+'° Azimut  ·  '+(cloud==null?'Geometrie ohne Wetter':num(cloud,0)+' % bewölkt')+'  ·  '+time(0)+' – '+time(-1);
  const box=[-v,-v,2*v,2*v].join(' ');
  svg.setAttribute('viewBox',box);photoLayer.setAttribute('viewBox',box);
  const pts=p=>p.map(([x,y])=>x+','+(-y)).join(' ');
  let html='';
  const month=Number(this.date.slice(5,7)),relief=!this.tilt&&(this.relief||!photo);
  // Keep the large aerial image in a stable DOM node; changing the clock
  // must not delete, reparse or decode it. The overlay is drawn offscreen.
  const photoNode=photoLayer.querySelector('image');
  if(photo&&photoNode.getAttribute('href')!==h.photo.data_url){
   photoNode.setAttribute('href',h.photo.data_url);
   for(const k of ['x','y','width','height'])photoNode.setAttribute(k,photo[k]);
   photoNode.style.filter='contrast(.62) brightness(1.21) saturate(.65)';
  }
  photoLayer.style.visibility=photo&&!relief?'visible':'hidden';
  const display=q('#mapPixels'),buffer=this.buffer??=document.createElement('canvas');
  const size=850;if(buffer.width!==size){buffer.width=size;buffer.height=size}
  const ctx=buffer.getContext('2d'),scale=size/(2*v);
  ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,size,size);
  ctx.setTransform(scale,0,0,scale,size/2,size/2);
  // Geometric shadow remains legible even when the weather is overcast.
  const contrast=mode===1&&this.clouds?api.contrastAt(f,[0,0,1]):1;
  const radius=this.raster.layer(this.tilt?Math.min(40,v*2):v,f.azimuth+b,f.elevation,month,relief,contrast,fast);
  if(!this.tilt)ctx.drawImage(this.raster.canvas,-radius,-radius,2*radius,2*radius);
  if(this.clouds&&cloud!=null&&!this.tilt){
   ctx.fillStyle='rgba(41,61,92,'+(cloud*.0008)+')';ctx.fillRect(-v,-v,2*v,2*v);
  }
  const edges=new Map();
  for(const roof of s.surface.roofs){
   for(let i=0;i<roof.length;i++){
    const p=roof[i],r=roof[(i+1)%roof.length];
    const key=[p,r].map(x=>x.map(y=>y.toFixed(2)).join(',')).sort().join('|');
    const old=edges.get(key);
    if(old)old.count++;else edges.set(key,{p,r,count:1});
   }
  }
  for(const {p,r,count} of edges.values()){
   if(count>1&&Math.abs(p[2]-r[2])>.25)continue;
   html+=`<polyline points="${pts([p,r])}" stroke="#e9f6ff" stroke-opacity=".62" stroke-width=".025" fill="none"/>`;
  }
  const known=sky.dni!=null&&sky.dhi!=null;
  let hit=0,front=0;const readings=f.modules;this.masks=new Map();
  for(const m of s.layout.modules){
   const a=readings[m.id];
   if(a?.front){front++;if(a.shade>.1)hit++}
   const incidence=Math.max(0,api.sunVector(f.azimuth,f.elevation).reduce((r,x,i)=>r+x*api.sunVector(m.azimuth,90-m.tilt)[i],0));
   const beam=known?incidence*sky.dni:incidence,diff=known?sky.dhi*(1+Math.cos(rad(m.tilt)))/2:0;
   const loss=beam+diff>0&&a?.shade!=null?a.shade*beam/(beam+diff):null;
   const value=mode===2?(incidence>0?a?.shade:null):a?.shade==null?null:(beam*(1-a.shade/100)+diff);
   const label=!mode?(v>17?'':(m.label||m.id)):value==null?'–':Math.round(value*(mode===1&&!known?100:1))+(mode===2||!known?'%':'');
   const color=t=>mode===0?panelColor(m):mode===2?(value==null?'#526276':`hsl(${155-1.55*value} 68% 42%)`):`hsl(${215-175*Math.min(1,(beam*t+diff)/(known?1000:1))} 82% 47%)`;
   const points=corners(m,b,true),outline=pts(points);
   html+=`<g><title>${esc(m.groupName?m.groupName+' · '+m.label:m.id)} · ${a?.front?num(a.shade)+' % Direktlicht blockiert':'Kein frontales Direktlicht'}</title>`;
   if(!this.tilt){
    ctx.beginPath();for(const [i,p] of points.entries())i?ctx.lineTo(p[0],-p[1]):ctx.moveTo(p[0],-p[1]);ctx.closePath();
    ctx.fillStyle=a?color(1):'#526276';ctx.fill();
   }
   if(mode!==2&&a?.samples){
    const mask=panelMask(m,b,api,this.raster,a,fast);
    this.masks.set(m.id,mask);
    if(!this.tilt){
     drawTexture(this.texture,mask,mode===1,beam,diff,known);
     const [A,B,,C]=points;
     ctx.save();ctx.transform(B[0]-A[0],A[1]-B[1],C[0]-A[0],A[1]-C[1],A[0],-A[1]);
     ctx.drawImage(this.texture,0,0,1,1);ctx.restore();
    }
   }
   html+=`<polygon points="${outline}" stroke="#effaff" stroke-width=".035" fill="transparent"/><text x="${m.x}" y="${-m.y}" text-anchor="middle" dy=".12" style="font:650 ${v>15?.34:.30}px system-ui;paint-order:stroke;stroke:#122537;stroke-width:.05;fill:white">${esc(label)}</text></g>`
  }
  q('#summary').textContent=hit+' von '+front+' zugewandten Modulen verschattet  ·  '+(s.layout.modules.length-front)+' sonnenabgewandt';
  svg.innerHTML=html+`<g transform="translate(${v*.81} ${-v*.81}) scale(${v*.09})"><circle r="1.55" fill="#0c1c30de"/><g transform="rotate(${f.azimuth+b})" fill="#ffd263"><path d="M0 -1.32L.44 -.35H.12V.9H-.12V-.35H-.44Z"/><circle r=".3"/></g></g>`;
  if(!this.tilt){
   const visible=display.getContext('2d');
   // Copy the finished frame at once; no SVG image load or intermediate blank.
   visible.globalCompositeOperation='copy';visible.drawImage(buffer,0,0);
   visible.globalCompositeOperation='source-over';
  }
  q('#shadowMap').style.display=this.tilt?'none':'block';
  q('#oblique').style.display=this.tilt?'block':'none';
  q('#rotation').style.display=this.tilt?'flex':'none';
  if(this.tilt)renderOblique(this,q('#oblique'));
  q('#legend').textContent=['Dunkle Flächen: geometrischer Direktlichtschatten, auch bei Bewölkung sichtbar. 30 × 60 Bildpunkte pro Modul im Standbild, 27 Prüfpunkte für die Prognose.',known?'Blau → Gelb · geschätzte Einstrahlung in W/m² (direkt + diffus)':'Blau → Gelb · relatives Direktlicht zur senkrechten Einstrahlung, ohne Wetter.','Grün → Rot · blockierter Anteil des Direktlichts, kein elektrischer Verlust.'][mode]+(this.tilt?' 3D-Höhenraster, Kronen als Hüllflächen.':' Gelber Pfeil zur Sonne.')+' Grün im Gelände: geschätzte Baumkronen. '+(photo?'Geobasis NRW · LoD2, DGM1, nDOM50, DOP · dl-zero-de/2.0.':'');
 }
}
if(!customElements.get('sf3d-sun-map'))customElements.define('sf3d-sun-map',SunMap);

class ModuleStudio extends HTMLElement{
 constructor(){super();this.attachShadow({mode:'open'});this.entries=[];this.site=null;this.roofs=[];this.draft={mppt_count:2,modules:[],obstacles:[]};this.template={...defaults};this.selected=null;this.roof=null;this.view=15;this.photo=null;this.photoLoading=false;this.photoError="";this.photoEnabled=true;this.roofLoading=false;this.roofError="";this.viewMode="plan";this.previewAngle=35;this.roofSuggested=false;this.advancedOpen=false;this.electricalOpen=false;this.electricalScope="default";this.electricalDraft=blankElectrical(2);this.electricalCurveText="";this.shadowOpen=false;this.horizonData=null;this.horizonModule=null;this.horizonLoading=false;this.horizonError="";this.horizonSeq=0;this.obstacleDraft=newObstacle();this.selectedObstacle=null;this.vegetationScan=null;this.vegetationLoading=false;this.vegetationError='';this.selectedVegetation=null;this.rows=1;this.cols=1;this.gap=.08;this.placing=false;this.dirty=false;this.loadedForecast=null;this.hour=0;this.notice='';this.error='';this.busy=false;this.token=0;this.seq=0;}
 setConfig(config){this.config={...config};if(this._hass&&!this.initialized)this.start();}
 set hass(h){this._hass=h;if(this.config&&!this.initialized)this.start();else if(this.site&&Date.now()-(this.lastFetch||0)>30000&&!this.busy)this.refreshForecast(false);}
 static getStubConfig(){return {type:'custom:solar-forecast-3d-module-studio'};}
 getCardSize(){return 10;}
 async start(){if(this.initialized)return;this.initialized=true;this.render();try{this.entries=await this._hass.callWS({type:'solar_forecast_3d/entries'});const configured=this.config.entry_id;const entry=this.entries.find(e=>e.entry_id===configured)||this.entries.find(e=>e.loaded);if(entry)await this.openEntry(entry.entry_id);else this.notice='Zuerst Solar Forecast 3D unter Geräte & Dienste einrichten.';}catch(e){this.error=this.reason(e);}this.render();}
 reason(e){return String(e?.message||e?.code||'HA-Anfrage fehlgeschlagen.');}
 async openEntry(id){this.sunPanel=null;const token=++this.token;this.busy=true;this.error='';this.site=null;this.loadedForecast=null;this.photo=null;this.photoError='';this.photoLoading=false;this.roofLoading=false;this.roofError='';this.photoEnabled=true;this.viewMode='plan';this.roofSuggested=false;this.horizonData=null;this.horizonModule=null;this.horizonError='';this.horizonLoading=false;this.horizonSeq++;this.selectedObstacle=null;this.obstacleDraft=newObstacle();this.vegetationScan=null;this.vegetationLoading=false;this.vegetationError='';this.selectedVegetation=null;this.render();try{const data=await this._hass.callWS({type:'solar_forecast_3d/site',entry_id:id});if(token!==this.token)return;this.site=data;this.roofs=mergeRoofFaces(data.roofs||[]);this.draft=clone(data.layout||{mppt_count:2,modules:[]});this.draft.obstacles=this.draft.obstacles||[];this.electricalDraft=clone(this.draft.electrical||blankElectrical(this.draft.mppt_count));this.electricalCurveText=curveText(this.electricalDraft.inverter.efficiency_curve);this.electricalScope="default";this.electricalOpen=false;this.template={...defaults,tilt:data.default_tilt,azimuth:data.default_azimuth,z:data.default_height??''};this.roof=null;this.selected=null;this.id=id;this.dirty=false;this.placing=false;this.notice='';this.hour=0;this.view=editorExtent(this.draft.modules,null);this.suggestInitialRoof();await this.refreshForecast(false);}catch(e){if(token===this.token)this.error=this.reason(e);}finally{if(token===this.token){this.busy=false;this.render();if(this.site){this.loadAerial();if(!this.roofs.length)this.loadRoofs();}}}}
 suggestInitialRoof(){if(this.draft.modules.length||this.dirty||this.selected||this.roof)return;const roof=suggestedRoof(this.roofs);if(!roof)return;this.roof=roof;this.roofSuggested=true;this.template={...this.template,tilt:roof.slope,azimuth:roof.azimuth??this.site.default_azimuth,z:roof.z0+.25};this.view=editorExtent([],roof);}
 async loadAerial(){if(this.photoLoading||!this.id||!this.site)return;const token=this.token;this.photoLoading=true;this.photoError='';this.renderPassive();try{const a=await this._hass.callWS({type:'solar_forecast_3d/aerial',entry_id:this.id});if(token!==this.token)return;if(!aerialPlacement(a))throw Error('Luftbild ungültig');this.photo=a;}catch(e){if(token===this.token)this.photoError=this.reason(e);}finally{if(token===this.token){this.photoLoading=false;this.renderPassive();}}}
 async loadRoofs(){if(this.roofLoading||!this.id||!this.site)return;const token=this.token;this.roofLoading=true;this.roofError='';this.renderPassive();try{const roofs=await this._hass.callWS({type:'solar_forecast_3d/roofs',entry_id:this.id});if(token!==this.token)return;this.roofs=mergeRoofFaces(roofs);if(!this.shadowRoot.activeElement)this.suggestInitialRoof();if(!this.roofs.length)this.roofError='Keine Dachflächen gefunden. Manuelle Platzierung bleibt möglich.';}catch(e){if(token===this.token)this.roofError=this.reason(e);}finally{if(token===this.token){this.roofLoading=false;this.renderPassive();}}}
 renderPassive(){const field=this.shadowRoot.activeElement;if(field&&['INPUT','SELECT'].includes(field.tagName)){this.template=this.changeFields();field.addEventListener('blur',()=>queueMicrotask(()=>{if(!this.shadowRoot.activeElement)this.render();}),{once:true});return;}this.render();}
 async refreshForecast(render=true){if(!this.id||!this.site)return;const token=this.token;this.lastFetch=Date.now();try{const f=await this._hass.callWS({type:'solar_forecast_3d/forecast',entry_id:this.id});if(token!==this.token)return;this.loadedForecast=f;if(this.shadowOpen&&!this.dirty&&!this.horizonData&&!this.horizonLoading)this.loadHorizon();this.hour=Math.min(this.hour,Math.max(0,(f?.aggregate?.length||1)-1));if(render||(!this.dirty&&!this.shadowRoot.activeElement))this.render();}catch(e){if(token===this.token&&render){this.error=this.reason(e);this.render();}}}
 chooseRoof(id){this.roofSuggested=false;this.roof=this.roofs.find(r=>r.id===id)||null;if(this.roof){this.template={...this.template,tilt:this.roof.slope,azimuth:this.roof.azimuth??this.site.default_azimuth,z:this.roof.z0+.25};}else this.template={...this.template,tilt:this.site.default_tilt,azimuth:this.site.default_azimuth,z:this.site.default_height??''};this.selected=null;this.placing=false;this.render();}
 uniqueId(){const used=new Set(this.draft.modules.map(m=>m.id));let id;do{id='M'+String(++this.seq).padStart(2,'0');}while(used.has(id));return id;}
 changeFields(){const root=this.shadowRoot;const f=id=>root.getElementById(id);if(!f('wp'))return this.template;const value={...this.template};for(const k of ['width','height','wp','tilt','azimuth','z','vmp','voc','isc_ratio','mppt']){const field=f(k);value[k]=field.value===''?NaN:(field.dataset.display===field.value&&Number.isFinite(Number(field.dataset.exact))?Number(field.dataset.exact):Number(field.value));}value.mode=f('mode').value;value.string=f('string').value.trim();value.output_limit_w=f('limit').value===''?null:Number(f('limit').value);this.rows=Number(f('rows').value);this.cols=Number(f('cols').value);this.gap=Number(f('gap').value);return value;}
 validateTemplate(t){const checks=[['width',.3,3],['height',.3,3],['wp',50,1000],['tilt',0,90],['azimuth',0,359.9999],['vmp',10,100],['voc',10,150],['isc_ratio',1.01,1.5],['mppt',1,this.draft.mppt_count]];if(!this.roof)checks.push(['z',-100,3000]);for(const [k,min,max] of checks)if(!Number.isFinite(t[k])||t[k]<min||t[k]>max)throw Error('Ungültiger Wert: '+k);if(t.voc<=t.vmp||!/^[A-Za-z0-9_-]{1,24}$/.test(t.string))throw Error('String-ID oder Modulspannungen ungültig.');if(t.output_limit_w!==null&&(!Number.isFinite(t.output_limit_w)||t.output_limit_w<10||t.output_limit_w>1000))throw Error('Ungültiges Leistungs-Limit.');}
 async save(){if(this.busy||!this.site||!this.draft.modules.length)return;if(!window.confirm('Modul-Layout speichern und diese PV-Prognose neu berechnen? Die bisherige Flächenprognose dieses Eintrags wird ersetzt. Keine Gerätesteuerung.'))return;this.busy=true;this.error='';this.render();try{await this._hass.callWS({type:'solar_forecast_3d/save_layout',entry_id:this.id,layout:this.draft,confirmed:true});this.site.layout=clone(this.draft);this.dirty=false;this.loadedForecast=null;this.horizonData=null;this.horizonLoading=false;this.horizonSeq++;this.notice='Layout gespeichert. Home Assistant berechnet die neue Prognose; bitte nach dem Laden Prognose aktualisieren.';}catch(e){this.error=this.reason(e);}finally{this.busy=false;this.render();}}
 async clear(){if(this.busy||!this.site?.layout)return;if(!window.confirm('Gespeichertes Modul-Layout löschen? Die bisherige Punkt-/Flächenprognose bleibt erhalten.'))return;this.busy=true;this.render();try{await this._hass.callWS({type:'solar_forecast_3d/clear_layout',entry_id:this.id,confirmed:true});this.site.layout=null;this.draft={mppt_count:2,modules:[],obstacles:[]};this.electricalDraft=blankElectrical(2);this.electricalCurveText="";this.electricalScope="default";this.loadedForecast=null;this.horizonData=null;this.horizonLoading=false;this.horizonSeq++;this.selected=null;this.dirty=false;this.notice='Flächenprognose wird wieder verwendet.';}catch(e){this.error=this.reason(e);}finally{this.busy=false;this.render();}}
 graphData(){const f=this.loadedForecast;return !this.dirty&&f&&signature({...f.layout,obstacles:f.layout.obstacles||[]})===signature(this.draft)?f:null;}
 getMapAnchor(e){const svg=this.shadowRoot.getElementById('map');let p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;p=p.matrixTransform(svg.getScreenCTM().inverse());return [p.x,-p.y];}
 async scanVegetation(){if(!this.site||!this.id||this.vegetationLoading)return;const token=this.token;this.template=this.changeFields();this.obstacleDraft=this.readObstacle();this.vegetationLoading=true;this.vegetationError='';this.renderPassive();try{const result=await this._hass.callWS({type:'solar_forecast_3d/vegetation',entry_id:this.id});if(token!==this.token)return;this.vegetationScan=result;this.selectedVegetation=null;this.view=Math.min(80,Math.max(this.view,result.half_extent_m||80));this.viewMode='plan';}catch(e){if(token===this.token)this.vegetationError=this.reason(e);}finally{if(token===this.token){this.vegetationLoading=false;this.renderPassive();}}}
 loadVegetationCandidate(){const c=this.vegetationScan?.candidates?.find(c=>c.id===this.selectedVegetation);if(!c)return;this.template=this.changeFields();this.selectedObstacle=null;this.obstacleDraft=vegetationObstacle(c);this.placing=false;this.error='';this.render();}
 readObstacle(){const field=id=>this.shadowRoot.getElementById('ob_'+id),out={...this.obstacleDraft};if(!field('kind'))return out;out.kind=field('kind').value;out.confirmed=field('confirmed').checked;for(const k of ['x','y','radius','base_z','top_z','leaf_on_transmission','leaf_off_transmission','leaf_start_month','leaf_end_month']){const f=field(k);if(f)out[k]=f.value===''?null:Number(f.value);}return out;}
 editObstacle(id){this.selectedObstacle=id||null;this.obstacleDraft=id?{...this.draft.obstacles.find(o=>o.id===id)}:newObstacle();this.placing=false;this.shadowOpen=true;this.render();}
 saveObstacle(){this.obstacleDraft=this.readObstacle();try{const o=validateObstacle(this.obstacleDraft);if(!this.selectedObstacle&&this.draft.obstacles.length>=16)throw Error('Maximal 16 zusätzliche Hindernisse.');const used=new Set(this.draft.obstacles.map(i=>i.id));let id=this.selectedObstacle,n=1;if(!id){do{id='O'+String(n++).padStart(2,'0');}while(used.has(id));}const value={...o,id};if(value.kind==='evergreen'){value.leaf_off_transmission=value.leaf_on_transmission;}if(value.kind==='solid'){value.leaf_on_transmission=0;value.leaf_off_transmission=0;value.leaf_start_month=5;value.leaf_end_month=10;}this.draft.obstacles=this.draft.obstacles.filter(i=>i.id!==id).concat(value);this.selectedObstacle=id;this.obstacleDraft={...value};this.dirty=true;this.placing=false;this.error='';}catch(e){this.error=this.reason(e);}this.render();}
 removeObstacle(){if(!this.selectedObstacle)return;this.draft.obstacles=this.draft.obstacles.filter(o=>o.id!==this.selectedObstacle);this.selectedObstacle=null;this.obstacleDraft=newObstacle();this.dirty=true;this.render();}
 async loadHorizon(id=this.selected||this.horizonModule||this.draft.modules[0]?.id){if(!this.draft.modules.some(m=>m.id===id))id=this.draft.modules[0]?.id;if(!id||!this.id||!this.graphData()||this.dirty)return;const seq=++this.horizonSeq,token=this.token;this.horizonModule=id;this.horizonData=null;this.horizonError='';this.horizonLoading=true;this.renderPassive();try{const h=await this._hass.callWS({type:'solar_forecast_3d/horizon',entry_id:this.id,module_id:id});if(seq!==this.horizonSeq||token!==this.token)return;this.horizonData=h;}catch(e){if(seq===this.horizonSeq&&token===this.token)this.horizonError=this.reason(e);}finally{if(seq===this.horizonSeq&&token===this.token){this.horizonLoading=false;this.renderPassive();}}}
 mapEvent(e){if(this.busy||!this.site||this.viewMode==='3d')return;if(this.placing==='obstacle'){this.obstacleDraft=this.readObstacle();const [x,y]=this.getMapAnchor(e);this.obstacleDraft.x=Number(x.toFixed(3));this.obstacleDraft.y=Number(y.toFixed(3));this.obstacleDraft.confirmed=false;this.placing=false;this.render();return;}const obstacle=e.target.closest('[data-obstacle]')?.getAttribute('data-obstacle');if(obstacle&&!this.placing){this.editObstacle(obstacle);return;}const id=e.target.closest('[data-module]')?.getAttribute('data-module');if(id&&!this.placing){this.selected=id;this.roofSuggested=false;this.template={...this.draft.modules.find(m=>m.id===id)};this.roof=null;this.render();if(this.shadowOpen)this.loadHorizon(id);return;}if(!this.placing){const roofId=e.target.closest('[data-roof]')?.getAttribute('data-roof');if(roofId)this.chooseRoof(roofId);return;}try{const svg=this.shadowRoot.getElementById('map');let p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;p=p.matrixTransform(svg.getScreenCTM().inverse());const anchor=[p.x,-p.y];const template=this.changeFields();this.validateTemplate(template);if(this.placing==='move'&&this.selected){const m=this.draft.modules.find(m=>m.id===this.selected);Object.assign(m,{...template,x:anchor[0],y:anchor[1],id:m.id});if(this.roof)m.z=this.roof.z0+this.roof.dzdx*m.x+this.roof.dzdy*m.y+.25;}
 else {const added=gridModules(anchor,template,this.rows,this.cols,this.gap,this.site.bearing,this.roof);if(this.draft.modules.length+added.length>80)throw Error('Maximal 80 Module pro Anlage.');if(added.some(m=>this.draft.modules.some(n=>Math.hypot(m.x-n.x,m.y-n.y,m.z-n.z)<.1)))throw Error("An dieser Position befindet sich bereits ein Modul.");for(const m of added)this.draft.modules.push({...m,id:this.uniqueId()});this.selected=this.draft.modules.at(-1).id;this.template={...this.draft.modules.at(-1)};}
 this.dirty=true;this.placing=false;this.error='';this.render();}catch(err){this.error=this.reason(err);this.notice='';this.render();}}
 updateSelected(){try{const t=this.changeFields();if(!this.selected)return;this.validateTemplate(t);const m=this.draft.modules.find(x=>x.id===this.selected);Object.assign(m,{...t,id:m.id,x:m.x,y:m.y});this.dirty=true;this.error='';}catch(e){this.error=this.reason(e);}this.render();}
 removeSelected(){if(this.selected){this.draft.modules=this.draft.modules.filter(m=>m.id!==this.selected);if(this.draft.electrical)delete this.draft.electrical.module_overrides[this.selected];delete this.electricalDraft.module_overrides[this.selected];if(this.electricalScope===this.selected)this.electricalScope="default";this.selected=null;this.dirty=true;this.render();}}

 readElectrical(){
  const root=this.shadowRoot,p=this.electricalDraft;if(!root.getElementById('e_confirmed'))return p;
  const read=(prefix,fields)=>Object.fromEntries(fields.map(([k,label,lo])=>{const el=root.getElementById(prefix+k),v=el?.value?.trim()??'';return [k,lo===undefined?v:(v===''?(k==='beta_vmp_pct'?null:''):Number(v))]}));
  const module=read('em_',moduleFields),inv=read('ei_',inverterFields);
  if(this.electricalScope==='default')p.default_module=module;else p.module_overrides[this.electricalScope]=module;
  const overrides={};for(let k=1;k<=this.draft.mppt_count;k++){const a=root.getElementById('et_'+k+'_max_current_a')?.value??'',b=root.getElementById('et_'+k+'_max_isc_a')?.value??'',c=root.getElementById('et_'+k+'_max_strings_per_mppt')?.value??'';if(a||b||c)overrides[String(k)]={max_current_a:a?Number(a):inv.max_current_a,max_isc_a:b?Number(b):inv.max_isc_a,max_strings_per_mppt:c?Number(c):inv.max_strings_per_mppt};}
  this.electricalCurveText=root.getElementById('ei_curve')?.value??'';
  p.inverter={...inv,tracker_overrides:overrides,efficiency_curve:p.inverter.efficiency_curve||[]};p.confirmed=root.getElementById('e_confirmed').checked;return p;
 }
 applyElectrical(){
  try{const p=this.readElectrical();p.inverter.efficiency_curve=parseEfficiencyCurve(this.electricalCurveText);validateElectrical(p,this.draft.modules,this.draft.mppt_count);this.draft.electrical=clone(p);this.dirty=true;this.error='';this.notice='Elektrisches Modell übernommen. Mit „Layout speichern“ neu berechnen.';}catch(e){this.error=this.reason(e);}this.render();
 }
 electricalPanel(f){
  const active=!!this.draft.electrical;if(!this.electricalOpen)return '';
  const p=this.electricalDraft,s=this.electricalScope,mod=s==='default'?p.default_module:p.module_overrides[s]||p.default_module;
  const input=(key,k,o)=>'<label>'+esc(o.label)+'<input type="number" step="'+o.step+'" min="'+o.min+'" max="'+o.max+'" id="et_'+key+'_'+k+'" placeholder="'+esc(p.inverter[k])+'" value="'+esc(p.inverter.tracker_overrides?.[key]?.[k]??'')+'"></label>';
  const overrideRows=Array.from({length:this.draft.mppt_count},(_,i)=>{const k=i+1;return '<div class="fields"><span class="wide hint">MPPT '+k+' (leer = Standard)</span>'+input(k,'max_current_a',{label:'Arbeitsstrom A',step:.1,min:.1,max:200})+input(k,'max_isc_a',{label:'Kurzschlussstrom A',step:.1,min:.1,max:300})+input(k,'max_strings_per_mppt',{label:'Strings max.',step:1,min:1,max:16})+'</div>'}).join('');
  const strings=electricalStringRows(this.draft.electrical,this.draft.modules);
  const rows=strings.map(r=>'<tr><td>MPPT '+r.mppt+' / '+esc(r.string)+'</td><td>'+r.count+'</td><td>'+num(r.vmp,1)+'</td><td>'+num(r.voc,1)+'</td><td class="'+(r.margin<0?'error':r.margin<40?'warning':'')+'">'+num(r.margin,1)+'</td><td class="'+(r.ratedMargin<0?'warning':'')+'">'+num(r.ratedMargin,1)+'</td><td class="'+(r.vocMargin<0?'error':'')+'">'+num(r.vocMargin,1)+'</td></tr>').join('');
  let trackerRows='';if(f?.electrical?.trackers){for(const [id,values] of Object.entries(f.electrical.trackers)){const r=values[this.hour];if(!r)continue;const warning=[];if(r.below_mppt_min>0)warning.push('MPP < min');if(r.outside_rated_range>0)warning.push('außer Nennbereich');if(r.overvoltage>0)warning.push('DC-Spannung über Max.');if(r.isc_rating_exceeded>0)warning.push('Isc-Grenze');trackerRows+='<tr><td>MPPT '+esc(id)+'</td><td>'+num(r.open_circuit_v_max,1)+'</td><td>'+num(r.unconstrained_mpp_v,1)+'</td><td>'+num(r.operating_v,1)+'</td><td>'+num(r.operating_a,2)+'</td><td>'+num(r.dc_wh,1)+'</td><td>'+num(r.voltage_loss_wh,1)+'</td><td>'+num(r.current_loss_wh,1)+'</td><td>'+num(r.startup_loss_wh,1)+'</td><td>'+num(r.bypassed_groups,1)+'</td><td class="warning">'+esc(warning.join(' · ')||'—')+'</td></tr>';}}
  return '<section class="shadow-tools"><div class="head"><div><div class="meta">ELEKTRISCHES MODELL · OPTIONAL</div><h3>String & Wechselrichter</h3></div><div class="tag">'+(active?'Datenblattmodell aktiv':'Standardmodell aktiv')+'</div></div><div class="hint">Nur konventionelle Strings ohne Optimierer/Mikrowechselrichter. Datenblattwerte selbst prüfen; keine Gerätebefehle oder elektrische Anlagenfreigabe. Ohne Aktivierung bleibt das bisherige Modell erhalten.</div>'+
   '<h3>1 · Moduldatenblatt</h3><div class="toolbar"><label class="hint">Profil anwenden auf <select id="el_scope"><option value="default" '+(s==='default'?'selected':'')+'>Alle Module (Standard)</option>'+this.draft.modules.map(m=>'<option value="'+esc(m.id)+'" '+(s===m.id?'selected':'')+'>'+esc(m.id)+' · '+(p.module_overrides[m.id]?'eigenes Profil':'Standard')+'</option>').join('')+'</select></label>'+(s!=='default'&&p.module_overrides[s]?'<button id="el_remove_override">Modul auf Standard zurücksetzen</button>':'')+'</div><div class="fields">'+moduleFields.map(f=>electricalField('em_',mod,f)).join('')+'</div><div class="hint">Wp = Vmp × Imp. Bei Halbzellen die elektrisch in Reihe geschaltete Zellzahl eingeben (z. B. 54 bei 108 Halbzellen, sofern Datenblatt bestätigt). Temperaturkoeffizienten in %/°C, nicht V/°C. Ohne Vmp-Koeffizient: Pmax − Isc als Näherung. Diodenfaktor und Bypass-Abfall sind Modellparameter, keine automatisch ermittelten Werte.</div>'+
   '<h3>2 · Wechselrichter</h3><div class="toolbar"><button id="el_preset">Sungrow SH8.0RT – Datenblattwerte laden</button><button id="el_blank_inv">Manuelles Profil</button></div><div class="hint">Sungrow-Preset: 200–950 V, Start 250 V, 12,5 A/MPPT, 1 String/MPPT, max. 8 kW AC. 97,9 % EU-Wirkungsgrad nur als konstante Näherung; Eigenbedarf und Start-/Halteleistung sind unbestätigt (0). <a href="https://ger.sungrowpower.com/upload/file/20240916/DE_DS_SH5.0RT_6.0RT_8.0RT_10RT_Datenblatt.pdf" target="_blank" rel="noopener noreferrer">Herstellerdatenblatt</a>.</div><div class="fields">'+inverterFields.map(f=>electricalField('ei_',p.inverter,f)).join('')+'<label class="wide">Optionale Wirkungsgrad-Kennlinie · Last%:Wirkungsgrad%<input id="ei_curve" type="text" placeholder="z. B. 1:80; 5:94; 50:97; 100:98" value="'+esc(this.electricalCurveText)+'"></label></div><div class="hint">Kennlinie nur aus Messung/Datenblatt übernehmen; Beispiel ist keine Sungrow-Kennlinie. Der Nennleistungs-Spannungsbereich ist ein Warnhinweis, kein Abschaltlimit. Startspannung gilt für den gemeinsamen Wechselrichter, nicht für jeden aktiven MPPT separat.</div><details class="advanced"><summary>Individuelle MPPT-Grenzen (optional)</summary>'+overrideRows+'</details>'+
   '<label class="confirm-ob"><input id="e_confirmed" type="checkbox" '+(p.confirmed?'checked':'')+'> Ich bestätige Datenblattwerte und bewusst gewählte Modellannahmen.</label><div class="actions"><button id="el_apply" class="primary">Elektrisches Modell übernehmen</button>'+(active?'<button id="el_disable">Standardmodell wiederherstellen</button>':'')+'</div>'+
   (rows?'<h3>3 · Stringprüfung bei STC</h3><div class="tables"><table><thead><tr><th>String</th><th>Module</th><th>Vmp V</th><th>Voc V</th><th>Reserve MPPT min. V</th><th>Reserve Nennbereich V</th><th>Reserve DC max. V</th></tr></thead><tbody>'+rows+'</tbody></table></div><div class="hint">STC ist 25 °C / 1000 W/m². Kurze Strings können unter realer Temperatur/Verschattung außerhalb des MPPT-Fensters liegen; STC-Werte allein beweisen weder sicheren Betrieb noch Auslegung.</div>':'')+
   (trackerRows?'<h3>4 · Prognosestunde – MPPT-Diagnose</h3><div class="tables"><table><thead><tr><th>MPPT</th><th>max. Voc V</th><th>freier MPP V</th><th>Betrieb V</th><th>Ø Strom A</th><th>DC Wh</th><th>Spannungsverlust Wh</th><th>Stromlimit Wh</th><th>Startverlust Wh</th><th>Bypass Ø</th><th>Hinweis</th></tr></thead><tbody>'+trackerRows+'</tbody></table></div><div class="hint">Spannungen sind modelliert; kein auslesender Wechselrichter-Sensor. Betriebs-V nur während aktiver Teilintervalle. Warnungen sind Hinweise für die Prognose, keine Sicherheitsprüfung.</div>':'')+'</section>';
 }


 render(){const root=this.shadowRoot;if(!root)return;const s=this.site,t=this.template,f=this.graphData(),row=f?.aggregate?.[this.hour], by=m=>f?.modules?.[m?.id]?.[this.hour];
 const fmt=(p)=>p.map(([x,y])=>`${x},${-y}`).join(' ');const colors=['#408fc3','#bb77d6','#38a48c','#d49f4e','#b76475','#5173c9'];const moduleColor=m=>{const shade=by(m)?.shade_pct;if(shade==null)return colors[(m.mppt-1)%colors.length];return `hsl(${155-(shade*1.55)},65%,45%)`;};const v=this.view,grid=[];for(let i=-v;i<=v;i+=5)grid.push(`<path class="grid" d="M${-v} ${i}H${v} M${i} ${-v}V${v}"/>`);
 const roofShapes=this.roofs.map(r=>`<polygon data-roof="${esc(r.id)}" class="roof${this.roof?.id===r.id?' selected':''}" points="${fmt(r.points)}"/>`).join('');const modules=this.draft.modules.map(m=>`<g data-module="${esc(m.id)}"><polygon class="module${this.selected===m.id?' selected':''}" points="${fmt(corners(m,s?.bearing||0,true))}" fill="${moduleColor(m)}"/><text class="modlabel" style="font-size:${Math.min(.38,v*.035)}px;display:${v>18?'none':'inline'}" x="${m.x}" y="${-m.y}">${esc(m.id)}</text></g>`).join('');
 const aerial=this.photoEnabled&&aerialPlacement(this.photo), preview=this.viewMode==='3d'&&s?roofPreview(this.roofs,this.draft.modules,s.bearing,v,moduleColor,this.previewAngle,this.roof?.id,this.draft.obstacles):null;
 const mapImage=aerial?`<image x="${aerial.x}" y="${aerial.y}" width="${aerial.width}" height="${aerial.height}" href="${esc(this.photo.data_url)}" preserveAspectRatio="none" pointer-events="none"/>`:'';
 const previewSvg=preview?`<svg class="map preview" viewBox="${preview.viewBox}" role="img" aria-label="3D-Vorschau amtlicher Dachflächen und Module">${preview.faces.map(face=>`<polygon points="${face.projected.map(p=>p.join(',')).join(' ')}" fill="${esc(face.color)}" class="${face.roof?`preview-roof${face.selected?' selected':''}`:face.obstacle?'preview-obstacle':'preview-module'}"/>`).join('')}</svg>`:'<div class="empty-preview">Noch keine Dach- oder Modulgeometrie vorhanden.</div>';
 const h=!this.dirty&&f?this.horizonData:null;
 const obstacleShapes=this.draft.obstacles.map(o=>`<g data-obstacle="${esc(o.id)}"><circle class="obstacle-circle ${o.kind!=='solid'?'canopy':'solid'} ${this.selectedObstacle===o.id?'chosen':''}" cx="${o.x}" cy="${-o.y}" r="${o.radius}"/><text class="modlabel" style="font-size:${Math.min(.6,v*.045)}px" x="${o.x}" y="${-o.y}">${esc(o.id)}</text></g>`).join('');
 const dsmMarkers=this.shadowOpen&&h?limitingPoints(h,s.bearing).filter(p=>Math.abs(p[0])<=v&&Math.abs(p[1])<=v).map(([x,y,a])=>`<circle class="dsm-dot" cx="${x}" cy="${-y}" r="${v*.008}" opacity="${.35+Math.min(.6,a/90)}"/>`).join(''):'';
 const sunOrigin=h?.point||this.draft.modules.find(m=>m.id===this.horizonModule)||this.draft.modules[0];const sunXY=Array.isArray(sunOrigin)?sunOrigin:[sunOrigin?.x,sunOrigin?.y];const sunArrow=this.shadowOpen&&sunOrigin&&Number.isFinite(row?.solar_elevation_deg)&&row.solar_elevation_deg>0?`<g class="sun-arrow" transform="translate(${sunXY[0]} ${-sunXY[1]}) rotate(${(row.solar_azimuth_deg+s.bearing)%360})"><path d="M0 0 V${-v*.42} M${-v*.025} ${-v*.37} L0 ${-v*.42} ${v*.025} ${-v*.37}"/><circle cy="${-v*.44}" r="${v*.018}"/></g>`:'';
 const ob=this.obstacleDraft,obIn=(key,title,min,max,step=.1)=>`<label>${title}<input id="ob_${key}" type="number" min="${min}" max="${max}" step="${step}" value="${esc(ob[key])}"></label>`;
 const vc=this.vegetationScan?.candidates?.find(c=>c.id===this.selectedVegetation);
 const vegetationTools=`<h3>Automatische Vegetationsvorschläge · NRW</h3><div class="hint">Nur auf Anfrage: sommerliches nDOM und Nahinfrarot-Luftbild liefern mögliche erhöhte Vegetation. Keine Laubfrei-Messung, keine automatische Freigabe des DOM. Vorschläge verändern die Prognose nicht.</div><button id="vegetationScan" ${this.vegetationLoading?'disabled':''}>${this.vegetationLoading?'Vegetation wird gesucht…':'Vegetation suchen'}</button>${this.vegetationError?`<div class="hint warning">${esc(this.vegetationError)}</div>`:''}${this.vegetationScan?`<div class="hint">${this.vegetationScan.candidates.length} von ${this.vegetationScan.candidate_regions_total} Regionen · gestrichelte grüne Rechtecke in der Draufsicht. ${this.vegetationScan.ground_available?'Geländehöhen vorhanden.':'Keine Geländehöhe, absolute Oberkante manuell angeben.'}</div><div class="toolbar"><select id="vegetationSelect" aria-label="Vegetationsvorschlag"><option value="">Vorschlag auswählen</option>${this.vegetationScan.candidates.map(c=>`<option value="${esc(c.id)}" ${c.id===this.selectedVegetation?'selected':''}>${esc(c.id)} · ${num(c.height_p90_m,1)} m · ${esc(vegetationHint(c))}</option>`).join('')}</select><button id="vegetationApply" ${vc?'':'disabled'}>Als Hindernis-Entwurf prüfen</button></div>${vc?`<div class="hint">${esc(vc.id)} · ${num(vc.distance_m,1)} m Entfernung · Fläche ${num(vc.evidence_area_m2,1)} m² · ${vc.region_kind==='canopy_region'?'möglicherweise mehrere Kronen!':'mögliche Einzelkrone'} ${vc.touches_extent?'· Rand abgeschnitten!':''} · ${esc(vegetationHint(vc))}. Typ/Radius und absolute Oberkante prüfen, Kronenunterkante selbst ergänzen. ${vc.land_cover?'Flächenklasse: '+esc(vc.land_cover.label):'Keine bestätigte Landbedeckungsklasse.'}</div>`:''}<div class="hint">${esc(this.vegetationScan.source_attribution)} · ${esc(this.vegetationScan.land_cover_attribution)}</div>`:''}`;
 const shadowTools=this.shadowOpen?`<section class="shadow-tools"><h3>Schattenanalyse · 1 m DOM / 27 Punkte / 2°</h3><div class="toolbar"><label>Modul <select id="horizonModule">${this.draft.modules.map(m=>`<option value="${esc(m.id)}" ${this.horizonModule===m.id?'selected':''}>${esc(m.id)}</option>`).join('')}</select></label><button id="horizonReload" ${!f||this.horizonLoading?'disabled':''}>${this.horizonLoading?'Horizont laden…':'Horizont laden'}</button></div>${h?`<div class="horizon-label">${esc(h.module_id)} · ${h.sample_count} Flächensamples · ${num(by(this.draft.modules.find(m=>m.id===h.module_id))?.sky_view_pct,1)}% sichtbarer POA-Himmel</div>${horizonProfile(h,row)}<div class="hint">Graues Band: kleinster/größter DSM-Höhenwinkel; Linie: Modulmitte. Orange Markierungen: höchste DSM-Zellgrenze je Strahl, keine Objektklassifikation; Grün/Orange im Diagramm: manuelle Hinderniswinkel; Gelb: Sonne zur Stundenmitte.</div>`:`<div class="hint">${esc(this.horizonError||(!f?'Layout speichern und Prognose aktualisieren.':'Modul auswählen und Horizont laden.'))}</div>`}${vegetationTools}<h3>Lokale Zusatzhindernisse</h3><div class="hint">Nur fehlende, bekannte Hindernisse ergänzen. Das vorhandene DOM bleibt stets undurchlässig; annotierte Laubkronen können bereits erfasste Bäume oder Gebäude nicht freigeben. Kreis/Zylinder ist eine vereinfachte Geometrie. Höhen als absolute Meter im selben Bezug wie die Module angeben.</div><div class="toolbar"><select id="ob_select" aria-label="Hindernis"><option value="">Neues Hindernis</option>${this.draft.obstacles.map(o=>`<option value="${esc(o.id)}" ${this.selectedObstacle===o.id?'selected':''}>${esc(o.id)} · ${o.kind==='deciduous'?'Laubkrone':o.kind==='evergreen'?'Immergrüne Krone':'Festkörper'}</option>`).join('')}</select><button id="ob_new">＋ Neu</button><button id="ob_pin" aria-pressed="${this.placing==='obstacle'}">${this.placing==='obstacle'?'Auf Karte tippen…':'Position auf Karte wählen'}</button></div><div id="ob_fields" class="fields"><label class="wide">Typ<select id="ob_kind"><option value="solid" ${ob.kind==='solid'?'selected':''}>Fester Zylinder (Kamin, Gaube …)</option><option value="deciduous" ${ob.kind==='deciduous'?'selected':''}>Bestätigte Laubkrone</option><option value="evergreen" ${ob.kind==='evergreen'?'selected':''}>Bestätigte immergrüne Krone</option></select></label>${obIn('x','Ost-Offset (m)',-80,80,.01)}${obIn('y','Nord-Offset (m)',-80,80,.01)}${obIn('radius','Radius (m)',.05,15,.01)}${obIn('base_z','Unterkante (m ü. Bezug)',-100,3000,.01)}${obIn('top_z','Oberkante (m ü. Bezug)',-100,3000,.01)}${ob.kind==='deciduous'?`${obIn('leaf_start_month','Laub ab Monat',1,12,1)}${obIn('leaf_end_month','Laub bis Monat',1,12,1)}${obIn('leaf_on_transmission','Mit Laub · Lichtanteil 0–1',0,1,.05)}${obIn('leaf_off_transmission','Ohne Laub · Lichtanteil 0–1',0,1,.05)}<div class="hint wide">Vorgaben sind beispielhafte Annahmen, keine gemessenen Baumwerte. Kronenmodell ohne separaten Stamm, kein Wind/Artmodell.</div>`:ob.kind==='evergreen'?obIn('leaf_on_transmission','Ganzjähriger Lichtanteil 0–1',0,1,.05):''}<label class="wide confirm-ob"><input id="ob_confirmed" type="checkbox" ${ob.confirmed?'checked':''}> Art, Position und angenommene Geometrie bestätigt</label></div><div class="actions"><button id="ob_apply">In Entwurf übernehmen</button>${this.selectedObstacle?'<button id="ob_remove">Aus Entwurf entfernen</button>':''}</div><div class="hint">Änderungen werden erst über »Layout speichern« wirksam.</div></section>`:'';
 const input=(key,label,min,max,step=.1,wide=false)=>{const exact=key==='limit'?t.output_limit_w:t[key],display=['z','tilt','azimuth'].includes(key)&&Number.isFinite(exact)?Number(exact.toFixed(key==='z'?3:1)):exact;return `<label class="${wide?'wide':''}">${label}<input id="${key}" type="number" min="${min}" max="${max}" step="${step}" value="${esc(display)}" data-display="${esc(display)}" data-exact="${esc(exact)}"></label>`;};
 const kpi=(title,value)=>`<div class="kpi"><span>${title}</span><b>${value}</b></div>`;
 const wp=this.draft.modules.reduce((a,m)=>a+m.wp,0), sums=(key)=>f?f.aggregate.reduce((a,x)=>a+(x[key]||0),0)/1000:0;
 let groups={},mppts={};const lossKeys=['geometric_dc_loss_wh','electrical_dc_loss_wh'];const periodLoss=m=>f?.modules?.[m.id]?.reduce((sum,x)=>sum+lossKeys.reduce((n,k)=>n+(x[k]||0),0),0)/1000;for(const m of this.draft.modules){const key=`MPPT ${m.mppt} · String ${m.string}`;for(const [target,label] of [[groups,key],[mppts,`MPPT ${m.mppt} gesamt`]]){const r=target[label]||(target[label]={count:0,wh:0,unshaded_wh:0,geometric_dc_loss_wh:0,electrical_dc_loss_wh:0,direct_dc_loss_wh:0,diffuse_dc_loss_wh:0,totalLoss:0});r.count++;for(const k of ['wh','unshaded_wh','direct_dc_loss_wh','diffuse_dc_loss_wh',...lossKeys])r[k]+=by(m)?.[k]||0;r.totalLoss+=periodLoss(m)||0;}}
 root.innerHTML=`<style>${CSS}${mapCSS}</style><ha-card><div class="body"><div class="head"><div><div class="meta">SOLAR FORECAST 3D</div><h2>Module Studio</h2></div><div class="tag">Modellschätzung</div></div><div class="toolbar"><select id="entry" aria-label="PV-Anlage" ${this.busy?'disabled':''}><option value="">Anlage auswählen</option>${this.entries.map(e=>`<option value="${esc(e.entry_id)}" ${e.entry_id===this.id?'selected':''} ${!e.loaded?'disabled':''}>${esc(e.name)}</option>`).join('')}</select><button id="roofs" ${!s||this.roofLoading?'disabled':''}>${this.roofLoading?'Dachflächen werden geladen…':this.roofs.length?'▱ Dachflächen aktualisieren':'▱ Dachflächen laden'}</button><button id="refresh" ${!s||this.busy?'disabled':''}>Prognose aktualisieren</button></div>${this.error?`<div role="alert" class="error">${esc(this.error)}</div>`:''}${this.notice?`<div class="hint">${esc(this.notice)}</div>`:''}${!s?'':`<div class="kpis">${kpi('Module',this.draft.modules.length)}${kpi('DC-Leistung',num(wp/1000,2)+' kWp')}${kpi('MPPTs',this.draft.mppt_count)}${kpi('AC-Limit',s.ac_limit_w?num(s.ac_limit_w,0)+' W':'nicht begrenzt')}</div><div class="toolbar"><label class="hint">${this.roofSuggested?'Vorgeschlagene Dachfläche · bitte prüfen':'Dachfläche'} <select id="roof"><option value="">Manuell / Balkon</option>${this.roofs.map((r,i)=>`<option value="${esc(r.id)}" ${this.roof?.id===r.id?'selected':''}>Dach ${i+1} · ${num(r.slope)}° / ${r.azimuth==null?'flach':num(r.azimuth,0)+'°'}</option>`).join('')}</select></label><label class="hint">MPPT-Anzahl <input id="mppts" type="number" min="1" max="16" value="${this.draft.mppt_count}" style="width:65px"></label><button id="zoomIn" aria-label="Vergrößern">＋</button><button id="zoomOut" aria-label="Verkleinern">−</button><button id="fit">Zentrieren</button></div><div class="toolbar view-switch"><button id="plan" aria-pressed="${this.viewMode==='plan'}">Bearbeiten</button><button id="aerialShade" aria-pressed="${this.viewMode==='sun'}" ${this.dirty?'disabled':''}>Schattenkarte</button>${this.dirty?'<small>Für die Schattenkarte Änderungen speichern.</small>':''}<button id="preview" aria-pressed="${this.viewMode==='3d'}">3D-Dachansicht</button><button id="shadow" aria-pressed="${this.shadowOpen}">Schattenanalyse</button><button id="electrical" aria-pressed="${this.electricalOpen}">String & Wechselrichter</button>${this.viewMode==='plan'?`<button id="photo" aria-pressed="${this.photoEnabled&&!!this.photo}" ${this.photoLoading?'disabled':''}>${this.photoLoading?'Luftbild wird geladen…':this.photo?(this.photoEnabled?'Luftbild ausblenden':'Luftbild einblenden'):'Luftbild laden'}</button>`:`<button id="rotate">Ansicht drehen ↻</button>`}</div>${this.roofError?`<div class="hint warning">${esc(this.roofError)}</div>`:''}${this.photoError&&!this.photo?`<div class="hint warning">${esc(this.photoError)} · Der Planeditor funktioniert auch ohne Foto.</div>`:''}<div id="mapSlot"></div><div class="cols" style="${this.viewMode==='sun'?'display:none':''}"><div class="mapbox">${this.viewMode==='3d'?previewSvg:`<svg id="map" class="map ${aerial?'photo-map':''}" viewBox="${-v} ${-v} ${v*2} ${v*2}" role="img" aria-label="Dachflächen und Modulraster">${mapImage}${aerial?'':`<g>${grid.join('')}</g>`}${roofShapes}${dsmMarkers}${this.shadowOpen?vegetationBoxes(this.vegetationScan,this.selectedVegetation):''}<circle cx="0" cy="0" r="${v*.014}" fill="var(--accent)" stroke="#fff" stroke-width="1" vector-effect="non-scaling-stroke" pointer-events="none"/>${modules}${obstacleShapes}${sunArrow}<g transform="translate(${-v+v*.11} ${-v+v*.20}) rotate(${s.bearing}) scale(${v*.035})"><path d="M0 2 V-3 M-1.3 -1.5 L0 -3 1.3 -1.5" fill="none" stroke="var(--muted)" stroke-width=".4"/><text y="-3.5" text-anchor="middle" class="north">N</text></g></svg>`}<div class="map-caption">${this.viewMode==='3d'?'3D-Dachgeometrie · manuelle Hindernisse als Modellkörper':aerial?esc(this.photo.attribution):'Kartengitter · 5 m Raster'}${this.viewMode==='plan'?' · ':''}${this.viewMode==='plan'?`Ausschnitt ${v*2} × ${v*2} m`:''}</div><div class="legend">${f?'Direktlicht <span class="gradient"></span> abgeschwächt':'Modulfarben = MPPT-Eingänge'}</div></div><div class="form"><div class="hint">${this.viewMode==='3d'?'Für Änderungen zur Draufsicht wechseln.':'1 · Dachfläche antippen. 2 · Modul oder Raster einstellen. 3 · Raster auf dem Luftbild platzieren.'}</div><h3>${this.selected?`Modul ${esc(this.selected)}`:'Modulvorlage / Raster'}</h3><div class="fields">${input('wp','Modulleistung (Wp)',50,1000,1)}${input('tilt','Neigung (°)',0,90)}${input('azimuth','Ausrichtung (° N=0)',0,359.99)}${input('z','Absolute Höhe (m)',-100,3000)}${input('width','Breite (m)',.3,3,.01)}${input('height','Länge (m)',.3,3,.01)}<label>MPPT<select id="mppt">${Array.from({length:this.draft.mppt_count},(_,i)=>`<option ${t.mppt===i+1?'selected':''} value="${i+1}">${i+1}</option>`).join('')}</select></label><label>String<input id="string" maxlength="24" value="${esc(t.string)}"></label><label class="wide">Elektronik<select id="mode"><option value="series" ${t.mode==='series'?'selected':''}>String · ohne Optimierer</option><option value="optimizer" ${t.mode==='optimizer'?'selected':''}>String · DC-Optimierer</option><option value="micro" ${t.mode==='micro'?'selected':''}>Mikrowechselrichter / eigener MPPT</option></select></label><details id="advanced" class="wide advanced" ${this.advancedOpen?'open':''}><summary>Elektrische Details · optional</summary><div class="fields">${input('vmp','Vmp (V)',10,100)}${input('voc','Voc (V)',10,150)}${input('isc_ratio','Isc/Imp',1.01,1.5,.01)}${input('limit','Optionales Modul-Limit W',10,1000,1)}</div></details><button id="orientation" type="button" class="wide">Hoch- / Querformat wechseln ↻</button><label>Rasterzeilen<input id="rows" type="number" min="1" max="20" value="${this.rows}"></label><label>Rasterspalten<input id="cols" type="number" min="1" max="20" value="${this.cols}"></label><label class="wide">Abstand (m)<input id="gap" type="number" min="0" max="2" step=".01" value="${this.gap}"></label></div><div class="actions"><button id="place" ${this.viewMode==='3d'?'disabled':''} aria-pressed="${this.placing==='add'}">${this.placing==='add'?'Auf Karte tippen…':'＋ Raster platzieren'}</button>${this.selected?`<button id="apply" ${this.viewMode==='3d'?'disabled':''}>Werte übernehmen</button><button id="move" ${this.viewMode==='3d'?'disabled':''} aria-pressed="${this.placing==='move'}">Verschieben</button><button id="remove" ${this.viewMode==='3d'?'disabled':''}>Modul entfernen</button>`:''}</div><div class="hint">Dachvorschläge prüfen. Für manuelle oder aufgeständerte Module die tatsächliche Höhe/Neigung bestätigen. Elektrische Kennwerte sind Näherungen, wenn keine Datenblattwerte vorliegen.</div></div></div>${shadowTools}${this.electricalPanel(f)}<div class="actions"><button id="save" class="primary" ${!this.draft.modules.length||!this.dirty||this.busy?'disabled':''}>Layout speichern & Prognose berechnen</button><button id="clear" ${s.layout&&!this.busy?'':'disabled'}>Gespeichertes Layout entfernen</button></div>${f&&row?`<div class="period"><input id="hour" aria-label="Prognosestunde" type="range" min="0" max="${f.aggregate.length-1}" value="${this.hour}"><span class="hint">${esc(new Date(row.time).toLocaleString('de-DE',{dateStyle:'short',timeStyle:'short'}))}</span></div><div class="kpis">${kpi('Ertrag dieser Stunde',num(row.wh,0)+' Wh')}${kpi('Geometrischer DC-Verlust',num(row.geometric_dc_loss_wh,0)+' Wh')}${kpi('Direktlicht · DC-Verlust',num(row.direct_dc_loss_wh,0)+' Wh')}${kpi('Diffushimmel · DC-Verlust',num(row.diffuse_dc_loss_wh,0)+' Wh')}${kpi('Elektrischer DC-Verlust',num(row.electrical_dc_loss_wh,0)+' Wh')}${f.electrical?`${kpi('MPPT-Spannung',num(row.mppt_voltage_loss_wh,1)+' Wh')}${kpi('MPPT-Stromlimit',num(row.mppt_current_loss_wh,1)+' Wh')}${kpi('Wechselrichterstart',num(row.startup_loss_wh,1)+' Wh')}${kpi('Umwandlung & DC-Verluste',num(row.inverter_conversion_loss_wh,1)+' Wh')}`:''}${kpi('AC-Begrenzung',num(row.ac_clipping_wh,0)+' Wh')}${kpi('Prognosezeitraum',num(sums('wh'),2)+' kWh')}${kpi('AC-Verlust Zeitraum',num(sums('shading_loss_wh'),2)+' kWh')}</div><div class="tables"><table><thead><tr><th>Modul / Strang</th><th>Direktverlust %</th><th>POA-Himmel %</th><th>Ertrag Wh</th><th>ohne Schatten Wh</th><th>Direkt-DC Wh</th><th>Diffus-DC Wh</th><th>Geom. DC-Verlust Wh</th><th>Elektr. DC-Verlust Wh</th><th>DC-Verlust Zeitraum kWh</th></tr></thead><tbody>${this.draft.modules.map(m=>`<tr><td>${esc(m.id)} · ${m.mppt}/${esc(m.string)}</td><td>${num(by(m)?.shade_pct,0)} ${by(m)?.shade_pct==null?'':'%'}</td><td>${num(by(m)?.sky_view_pct,1)}</td><td>${num(by(m)?.wh,0)}</td><td>${num(by(m)?.unshaded_wh,0)}</td><td>${num(by(m)?.direct_dc_loss_wh,0)}</td><td>${num(by(m)?.diffuse_dc_loss_wh,0)}</td><td>${num(by(m)?.geometric_dc_loss_wh,0)}</td><td>${num(by(m)?.electrical_dc_loss_wh,0)}</td><td>${num(periodLoss(m),3)}</td></tr>`).join('')}${[...Object.entries(groups),...Object.entries(mppts)].map(([k,g])=>`<tr><td>${esc(k)} (${g.count})</td><td>—</td><td>—</td><td>${num(g.wh,0)}</td><td>${num(g.unshaded_wh,0)}</td><td>${num(g.direct_dc_loss_wh,0)}</td><td>${num(g.diffuse_dc_loss_wh,0)}</td><td>${num(g.geometric_dc_loss_wh,0)}</td><td>${num(g.electrical_dc_loss_wh,0)}</td><td>${num(g.totalLoss,3)}</td></tr>`).join('')}</tbody></table></div>`:`<div class="hint">${this.dirty?'Vorschau der Geometrie – für neue Ertragswerte speichern.':'Nach erfolgreicher Berechnung wird hier die stündliche Heatmap mit Modul- und Stringwerten angezeigt. Prognose ggf. aktualisieren.'}</div>`}`}</div></ha-card>`;
 const on=(id,evt,fn)=>root.getElementById(id)?.addEventListener(evt,fn);on('entry','change',e=>{if(!e.target.value)return;if(this.dirty&&!window.confirm('Ungespeicherte Änderungen verwerfen?')){e.target.value=this.id;return;}this.openEntry(e.target.value);});on('roofs','click',()=>this.loadRoofs());on('refresh','click',()=>this.refreshForecast());on("electrical","click",()=>{this.template=this.changeFields();this.readElectrical();this.electricalOpen=!this.electricalOpen;this.render();});on("el_scope","change",e=>{this.readElectrical();this.electricalScope=e.target.value;this.electricalDraft.confirmed=false;this.render();});on("el_preset","click",()=>{this.readElectrical();this.electricalDraft.inverter=sungrowSH8Profile();this.electricalCurveText="";this.electricalDraft.confirmed=false;this.render();});on("el_blank_inv","click",()=>{this.readElectrical();this.electricalDraft.inverter=blankInverter(this.draft.mppt_count);this.electricalCurveText="";this.electricalDraft.confirmed=false;this.render();});on("el_remove_override","click",()=>{delete this.electricalDraft.module_overrides[this.electricalScope];this.electricalScope="default";this.electricalDraft.confirmed=false;this.render();});on("el_apply","click",()=>this.applyElectrical());on("el_disable","click",()=>{this.readElectrical();delete this.draft.electrical;this.dirty=true;this.error="";this.notice="Standardmodell wiederhergestellt. Layout speichern.";this.render();});for(const el of root.querySelectorAll("[id^=em_],[id^=ei_],[id^=et_]"))el.addEventListener("input",()=>{this.readElectrical();root.getElementById("e_confirmed").checked=false;this.electricalDraft.confirmed=false;});on("e_confirmed","change",()=>this.readElectrical());on('shadow','click',()=>{this.template=this.changeFields();this.shadowOpen=!this.shadowOpen;this.render();if(this.shadowOpen)this.loadHorizon();});on('horizonModule','change',e=>this.loadHorizon(e.target.value));on('horizonReload','click',()=>this.loadHorizon(root.getElementById('horizonModule')?.value));on('vegetationScan','click',()=>this.scanVegetation());on('vegetationSelect','change',e=>{this.template=this.changeFields();this.obstacleDraft=this.readObstacle();this.selectedVegetation=e.target.value;this.render();});on('vegetationApply','click',()=>this.loadVegetationCandidate());on('ob_select','change',e=>this.editObstacle(e.target.value));on('ob_new','click',()=>this.editObstacle(null));on('ob_pin','click',()=>{this.obstacleDraft=this.readObstacle();this.viewMode='plan';this.placing=this.placing==='obstacle'?false:'obstacle';this.render();});on('ob_apply','click',()=>this.saveObstacle());on('ob_remove','click',()=>this.removeObstacle());on('ob_kind','change',()=>{this.obstacleDraft=this.readObstacle();this.obstacleDraft.confirmed=false;this.render();});root.getElementById('ob_fields')?.addEventListener('input',e=>{this.obstacleDraft=this.readObstacle();if(e.target.id!=='ob_confirmed'){this.obstacleDraft.confirmed=false;root.getElementById('ob_confirmed').checked=false;}});on('roof','change',e=>this.chooseRoof(e.target.value));on('mppts','change',e=>{const n=Number(e.target.value);if(!Number.isInteger(n)||n<1||n>16||this.draft.modules.some(m=>m.mppt>n)){this.error='MPPT-Anzahl ungültig oder bereits belegte Eingänge.';}else{this.draft.mppt_count=n;this.template.mppt=Math.min(this.template.mppt,n);this.dirty=true;}this.render();});on('zoomIn','click',()=>{this.template=this.changeFields();this.view=Math.max(5,this.view-5);this.render();});on('zoomOut','click',()=>{this.template=this.changeFields();this.view=Math.min(80,this.view+5);this.render();});on('orientation','click',()=>{this.template=this.changeFields();[this.template.width,this.template.height]=[this.template.height,this.template.width];this.render();});on('advanced','toggle',e=>{this.advancedOpen=e.target.open;});on('fit','click',()=>{this.template=this.changeFields();this.view=editorExtent(this.draft.modules,this.roof);this.render();});on('aerialShade','click',()=>{this.template=this.changeFields();this.placing=false;this.viewMode='sun';this.photoEnabled=true;this.sunPanel=null;this.render();if(!this.photo)this.loadAerial()});
 if(s&&this.viewMode==='sun'){
  const panel=this.sunPanel||document.createElement('sf3d-sun-map');
  panel.id='sunmap';panel.style.display='block';root.getElementById('mapSlot').append(panel);
  if(!this.sunPanel){this.sunPanel=panel;panel.load(this)}
  else if(panel.frames&&panel.querySelector('svg'))panel.build();
 }
 on('plan','click',()=>{this.template=this.changeFields();this.viewMode='plan';this.render();});on('preview','click',()=>{this.template=this.changeFields();this.placing=false;this.viewMode='3d';this.render();});on('rotate','click',()=>{this.previewAngle=(this.previewAngle+90)%360;this.render();});on('photo','click',()=>{this.template=this.changeFields();if(this.photo){this.photoEnabled=!this.photoEnabled;this.render();}else this.loadAerial();});on('place','click',()=>{this.template=this.changeFields();this.placing=this.placing==='add'?false:'add';this.render();});on('move','click',()=>{this.template=this.changeFields();this.placing=this.placing==='move'?false:'move';this.render();});on('apply','click',()=>this.updateSelected());on('remove','click',()=>this.removeSelected());on('map','click',e=>this.mapEvent(e));on('save','click',()=>this.save());on('clear','click',()=>this.clear());root.querySelector('.fields')?.addEventListener('input',()=>{this.template=this.changeFields();});on('hour','change',e=>{this.hour=Number(e.target.value);this.render();});
 }
}
if(!customElements.get('solar-forecast-3d-module-studio'))customElements.define('solar-forecast-3d-module-studio',ModuleStudio);
window.customCards=window.customCards||[];if(!window.customCards.some(c=>c.type==='solar-forecast-3d-module-studio'))window.customCards.push({type:'solar-forecast-3d-module-studio',name:'Solar Forecast 3D: Module Studio',description:'Dachflächen, Modulraster, String- und MPPT-Konfiguration mit Verschattungs-Heatmap',preview:false});
