import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
globalThis.HTMLElement=class{};globalThis.customElements={get:()=>false,define:()=>{}};globalThis.window={};
const src=await readFile(new URL('../custom_components/solar_forecast_3d/module-studio.js',import.meta.url));
const {aerialPlacement,mergeRoofFaces,suggestedRoof,moduleVertices3d,roofPreview,gridModules,vegetationObstacle,vegetationBoxes,validateObstacle}=await import('data:text/javascript;base64,'+src.toString('base64'));
const photo={data_url:'data:image/jpeg;base64,/9j/2Q==',half_extent_m:80};assert.deepEqual(aerialPlacement(photo),{x:-80,y:-80,width:160,height:160});assert.equal(aerialPlacement({...photo,data_url:'javascript:alert(1)'}),null);assert.equal(aerialPlacement({...photo,half_extent_m:900}),null);
const base={slope:0,azimuth:null,z0:20,dzdx:0,dzdy:0};const left={...base,id:'a',points:[[-3,-3,20],[3,-3,20],[3,3,20]]};const right={...base,id:'b',points:[[-3,-3,20],[3,3,20],[-3,3,20]]};const joined=mergeRoofFaces([left,right]);assert.equal(joined.length,1);assert.equal(joined[0].points.length,4);assert.equal(suggestedRoof(joined).id,joined[0].id);assert.deepEqual(left.points,[[-3,-3,20],[3,-3,20],[3,3,20]]);
const separate={...base,id:'c',points:[[4,4,20],[5,4,20],[5,5,20]]};assert.equal(mergeRoofFaces([...joined,separate]).length,2);
const angled={...right,id:'d',z0:21,dzdx:.3,points:[[-3,-3,20.1],[3,3,21.9],[-3,3,20.1]]};assert.equal(mergeRoofFaces([left,angled]).length,2);
const concaveA={...base,id:'x',points:[[0,0,20],[4,0,20],[4,2,20],[0,2,20]]};const concaveB={...base,id:'y',points:[[0,2,20],[2,2,20],[2,4,20],[0,4,20]]};assert.equal(mergeRoofFaces([concaveA,concaveB]).length,2);
const m={id:'M1',x:0,y:0,z:20.25,azimuth:180,tilt:30,width:1,height:2,wp:445,mppt:1,string:'1',mode:'series'};const points=moduleVertices3d(m,2);assert.equal(points.length,4);assert(Math.abs(points[0][2]-20.75)<1e-10);assert(Math.abs(points[3][2]-19.75)<1e-10);
assert.equal(gridModules([0,0],m,2,2,.05,2,joined[0]).length,4);
const p=roofPreview(joined,[m],2,10,()=> '#425a89');const turned=roofPreview(joined,[m],2,10,()=> '#425a89',125);assert.equal(p.faces.length,2);assert(p.faces.some(x=>x.id==='M1'));assert.notDeepEqual(p.faces,turned.faces);
console.log('PASS orthophoto alignment, conservative roof merge, layout placement and 3D module projection');

const c={id:'V01',x:10,y:15,bounds:[8,13,12,17],equivalent_radius_m:2,top_elevation_estimate_m:28,leaf_type_hint:'deciduous_possible'};
const draft=vegetationObstacle(c);assert.equal(draft.kind,'deciduous');assert.equal(draft.base_z,null);assert.equal(draft.confirmed,false);assert.throws(()=>validateObstacle(draft));assert.throws(()=>validateObstacle({...draft,confirmed:true}));assert.equal(validateObstacle({...draft,base_z:21,confirmed:true}).top_z,28);
assert.equal(vegetationObstacle({...c,leaf_type_hint:'unknown'}).kind,'solid');assert.equal(vegetationObstacle({...c,leaf_type_hint:'evergreen_possible'}).kind,'evergreen');
assert.match(vegetationBoxes({candidates:[c]},'V01'),/fill-opacity="0.25"/);assert.match(vegetationBoxes({candidates:[c]},null),/fill-opacity="0.09"/);assert.equal(vegetationBoxes({candidates:[{...c,bounds:['<img',0,1,1]}]},null),'');
console.log('PASS vegetation overlay, explicit canopy confirmation, editable lower crown height and conservative unknown fallback');
const {sungrowSH8Profile,parseEfficiencyCurve,validateElectrical,electricalStringRows}=await import('data:text/javascript;base64,'+src.toString('base64'));
const moduleSpec={model:'Synthetic 445',vmp:32.4,voc:39.6,imp:445/32.4,isc:14.4,alpha_isc_pct:.045,beta_voc_pct:-.25,gamma_pmp_pct:-.35,beta_vmp_pct:null,cells_series:54,noct_c:45,diode_ideality:1.2,bypass_drop_v:.5};
const inv=sungrowSH8Profile(),profile={confirmed:true,default_module:moduleSpec,inverter:inv,module_overrides:{}};
const ms=Array.from({length:19},(_,i)=>({...m,id:'T'+i,mppt:i<7?1:2,string:'s',mode:'series'}));
assert.equal(validateElectrical(profile,ms,2),profile);
assert.deepEqual(electricalStringRows(profile,ms).map(r=>r.count),[7,12]);
assert(Math.abs(electricalStringRows(profile,ms)[0].margin-26.8)<1e-9);
assert.throws(()=>validateElectrical({...profile,confirmed:false},ms,2));
assert.throws(()=>validateElectrical({...profile,default_module:{...moduleSpec,imp:10}},ms,2));
assert.throws(()=>validateElectrical(profile,[{...ms[0],mode:'optimizer'}],2));
assert.deepEqual(parseEfficiencyCurve('1:80; 5:94; 100:98'),[[1,80],[5,94],[100,98]]);
assert.throws(()=>parseEfficiencyCurve('5:95;1:90'));assert.throws(()=>parseEfficiencyCurve('1:;5:95'));
console.log('PASS datasheet confirmation, Sungrow nameplate preset, series voltage margins and efficiency curve validation');

// Alpha 19: continuous local panel shading, without changing electrical totals.
const {panelMask}=await import('data:text/javascript;base64,'+src.toString('base64'));
const api={panelPoint:(m,b,x,y)=>[x,y,10],panelCells:()=>Array.from({length:27},()=>({transmission:25}))};
const raster={scale:10,n:20,trace:x=>x<9.5?1:0};
const mask=panelMask({},0,api,raster,{front:true,shade:50});
assert.equal(mask.length,1800);
assert.equal(mask[0],1);assert.equal(mask[29],0);
assert.ok(mask[14]>mask[15]&&mask[14]<1&&mask[15]>0);
assert.equal(mask.reduce((a,b)=>a+b)/mask.length,.5);
assert.ok(panelMask({},0,api,raster,{front:true,shade:75}).every(t=>t===.25));
console.log('PASS 30 x 60 panel mask, edge smoothing, far-field fallback and mean');

// Alpha 20: the quick preview avoids ray tracing but keeps the forecast mean.
// The display transfer curve strengthens partial shadows without changing energy values.
const {visualShade}=await import('data:text/javascript;base64,'+src.toString('base64'));
assert.equal(visualShade(1),0);
assert.equal(visualShade(0),1);
assert.ok(visualShade(.68)>.5);
let fastTraces=0;
const fastRaster={...raster,trace:()=>{fastTraces++;throw Error('Interactive mode must not ray trace panels')}};
const fastMask=panelMask({},0,api,fastRaster,{front:true,shade:75},true);
assert.equal(fastTraces,0);
assert.equal(fastMask.length,1800);
assert.ok(Math.abs(fastMask.reduce((a,b)=>a+b)/fastMask.length-.25)<1e-6);
assert.ok(panelMask({},0,api,fastRaster,{front:true,shade:0}).every(t=>t===1));
assert.ok(panelMask({},0,api,fastRaster,{front:true,shade:100}).every(t=>t===0));
assert.doesNotMatch(src.toString('utf8'),/toDataURL\(/);
console.log('PASS stable canvas rendering, geometric shadow contrast and inexpensive interactive mask');
