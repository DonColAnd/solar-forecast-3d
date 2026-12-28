import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
globalThis.HTMLElement=class{};globalThis.customElements={get:()=>false,define:()=>{}};globalThis.window={};
const {weatherAt,planeLight,contrastAt,sunVector,panelCells,panelPoint,shadowOnPlane,makeScene,nearestFrame,combineScenes,combineFrame,combineDays,nearbySites,shadeStats,vegetationTrees,treeFaces,projectedLobe}=await import('data:text/javascript;base64,'+(await readFile(new URL('../custom_components/solar_forecast_3d/live-shadow.js',import.meta.url))).toString('base64'));
assert(Math.abs(sunVector(180,45)[1]+Math.SQRT1_2)<1e-10);
const m={id:'M1',x:0,y:0,z:10,azimuth:180,tilt:30,width:1,height:2};
const data=Buffer.from([...Array(18).fill(100),...Array(9).fill(0)]).toString('base64');
const cells=panelCells(m,0,data);assert.equal(cells.length,27);assert.equal(cells.filter(c=>c.transmission===0).length,9);assert.equal(panelCells(m,0,null).length,0);
assert.deepEqual(cells[0].points[0],panelPoint(m,0,-.5,-.5));
const roof=[[-4,-3,10],[4,-3,10],[4,3,10],[-4,3,10]],caster=[[-1,-1,12],[1,-1,12],[1,1,12],[-1,1,12]];
const shadow=shadowOnPlane(caster,roof,[0,0,1]);assert.equal(shadow.length,4);assert(shadow.every(p=>p[2]===10));assert.equal(shadowOnPlane(roof,caster,[0,0,1]).length,0);assert.equal(shadowOnPlane(caster,roof,[0,0,-1]).length,0);
const scene={bearing:0,layout:{modules:[m],obstacles:[]},faces:[{kind:'roof',points:roof},{kind:'wall',points:[roof[0],roof[1],[4,-3,5],[-4,-3,5]]},{kind:'roof',points:caster}]};
const f={azimuth:180,elevation:45,daylight:true,modules:{M1:{front:true,shade:33.33,samples:data}}};const html=makeScene(scene,f);assert.match(html,/Direktschatten/);assert.match(html,/clip-path=/);assert.notEqual(makeScene(scene,f,95),html);assert.doesNotMatch(makeScene(scene,{...f,daylight:false,modules:{M1:{samples:null,front:false,shade:null}}}),/\d+(?:\.\d+)? % Direktschatten/);
assert.equal(nearestFrame([{time:'2026-12-27T09:00Z'},{time:'2026-12-27T09:05Z'}],'2026-12-27T09:04Z'),1);
console.log('PASS Live Shadow: solar bearing, 27 cells in model order, physical shadow direction, night and rotation');

const one={id:'a',name:'Roof',scene:{...scene,origin:[100,200]}},two={id:'b',name:'Balcony',scene:{...scene,origin:[102,203],bearing:2}};
const combined=combineScenes([one,two]);assert.equal(combined.layout.modules.length,2);assert.equal(combined.layout.modules[1].x,2);assert.equal(combined.layout.modules[1].y,3);assert.equal(combined.layout.modules[1].azimuth,182);
assert.notEqual(combined.layout.modules[0].id,combined.layout.modules[1].id);
assert.equal(combineScenes([one,{...two,scene:one.scene}]).faces.length,scene.faces.length);
assert.throws(()=>combineScenes([one,{...two,scene:{...two.scene,origin:[900,900]}}]));
const frame1={...f,time:'2026-12-27T09:00Z',modules:{M1:{...f.modules.M1,limiter:{point:[1,2,12],distance_m:5}}}},frame2={...frame1,modules:{M1:{...frame1.modules.M1,front:false}}};
const joined=combineFrame([{id:'a',frame:frame1},{id:'b',frame:frame2}],combined);
assert.deepEqual(joined.modules['b|M1'].limiter.point,[3,5,12]);
assert.equal(shadeStats(combined.layout.modules,joined).front,1);assert.equal(shadeStats(combined.layout.modules,joined).rear,1);assert.equal(shadeStats(combined.layout.modules,joined).total,2);
assert.equal(shadeStats(combined.layout.modules,joined).mean,33.33);
assert.equal(combineDays([{id:'a',day:{frames:[frame1]}},{id:'b',day:{frames:[]}}],combined)[0].modules['b|M1'],undefined);
assert.equal(nearbySites([{entry_id:'a',origin:[0,0]},{entry_id:'b',origin:[2,3]},{entry_id:'c',origin:[100,100]}],'a').length,2);
assert.match(makeScene(combined,joined,35,1,'a|M1',{top:true,markers:true}),/DOM-Höhenpunkt/);
console.log('PASS combined same-site geometry, duplicate module IDs, transformed marker, rear-facing denominator and separate location rejection');

const vg={id:'V01',x:8,y:-9,ground_elevation_m:0,height_p90_m:12,equivalent_radius_m:3,bounds:[5,-12,11,-6],leaf_type_hint:'deciduous_possible',region_kind:'possible_single_crown'};
const scan={candidates:[vg,{...vg,id:'V02',x:-9,ground_elevation_m:null},{...vg,id:'V03',x:-11,evidence:'height_spectral_with_land_cover_conflict'},{...vg,id:'V04',x:-13,region_kind:'canopy_region'}]};
const vt=vegetationTrees(scan,[],[2,3]);assert.equal(vt.length,2);assert.equal(vt[0].x,10);assert.equal(vt[0].y,-6);assert.equal(vt[0].top_z,12);
assert.equal(vegetationTrees({candidates:[vg]},[{kind:'deciduous',x:8,y:-9,radius:3}]).length,0);
const treeScene={...scene,vegetation:vt,timezone:'Europe/Berlin',layout:{...scene.layout,obstacles:[{kind:'deciduous',x:5,y:-7,radius:2,base_z:3,top_z:10,leaf_start_month:5,leaf_end_month:10}]}};
const winter={...f,time:'2026-12-27T11:00Z'},summer={...f,time:'2026-07-27T11:00Z'};
const winterHTML=makeScene(treeScene,winter),summerHTML=makeScene(treeScene,summer);
assert.match(winterHTML,/data-tree="candidate"/);assert.match(winterHTML,/data-tree="confirmed"/);assert.match(winterHTML,/Laubfrei laut Einstellung/);assert.doesNotMatch(summerHTML,/Laubfrei laut Einstellung/);
assert.match(winterHTML,/Sommerdaten; Form geschätzt/);assert.doesNotMatch(makeScene(treeScene,winter,35,1,'',{trees:false}),/data-tree=/);
assert.equal((winterHTML.match(/data-module=/g)||[]).length,1);assert.equal(shadeStats(treeScene.layout.modules,winter).mean,33.33);
assert.match(makeScene(treeScene,{...winter,daylight:false}),/data-tree="candidate"/);
console.log('PASS vegetation evidence, coordinates, deduplication, seasons, night, visibility and unchanged module statistics');

// Organic crown, tree trunk and branches remain purely visual.
const shapes=treeFaces(vt[0],0,12),groupShapes=treeFaces(vt[1],0,12);
assert(shapes.some(s=>s.kind==='tree-lobe'));assert(shapes.some(s=>s.kind==='tree-stem'));assert(shapes.some(s=>s.kind==='tree-footprint'));
assert(groupShapes.some(s=>s.kind==='tree-branch'));assert(!groupShapes.some(s=>s.kind==='tree-stem')); // schematic supports only
for(const shape of shapes.filter(s=>s.kind==='tree-lobe')){
 const [x,y,z]=shape.points[0],[rx,ry,rz]=shape.radii;
 assert(Math.abs(x-vt[0].x)+rx<=vt[0].rx+1e-8);
 assert(Math.abs(y-vt[0].y)+ry<=vt[0].ry+1e-8);
 assert(z-rz>=vt[0].crownBase-1e-8&&z+rz<=vt[0].top_z+1e-8);
}
const winterTree=treeFaces({kind:'deciduous',x:1,y:2,radius:2,base_z:3,top_z:10},0,12);
assert(winterTree.some(s=>s.kind==='tree-branch'));assert(!winterTree.some(s=>s.kind==='tree-lobe'));
const summerTree=treeFaces({kind:'deciduous',x:1,y:2,radius:2,base_z:3,top_z:10},0,7);
assert(summerTree.some(s=>s.kind==='tree-lobe'));
const pine=treeFaces({kind:'evergreen',x:1,y:2,radius:2,base_z:3,top_z:10},0,12);
assert(pine.some(s=>s.kind==='tree-lobe'&&s.evergreen));
assert.match(projectedLobe([0,0,4],[2,1,3],p=>[p[0],p[1]]),/^M.* Q.* Z$/);
assert.doesNotMatch(makeScene(treeScene,winter,75,1,'',{trees:true,top:true}),/NaN|Infinity/);
assert.match(winterHTML,/data-tree-part="crown"/);assert.match(winterHTML,/data-tree-part="trunk"/);assert.match(winterHTML,/data-tree-part="footprint"/);
assert.equal((makeScene(treeScene,winter,35,1,'',{trees:false}).match(/data-tree-part=/g)||[]).length,0);
console.log('PASS natural crown envelopes, deterministic smooth projection, illustrated trunks, winter branches, conifers and no shading mutations');

const hours=new Map([[0,{cloud:20,dni:100,dhi:50}],[3600000,{cloud:80,dni:800,dhi:100}]]);
assert.deepEqual(weatherAt('1970-01-01T00:30Z',hours),{cloud:50,dni:800,dhi:100});
assert.equal(weatherAt('1970-01-01T00:00Z',hours).dni,800);
assert.equal(weatherAt('1970-01-01T01:01Z',hours).dni,null);
const clear={...f,elevation:60,sky:{cloud:0,dni:800,dhi:100}};
const diffuse={...clear,sky:{cloud:100,dni:0,dhi:200}};
assert(Math.abs(planeLight([m],clear).blocked-266.64)<1e-6);
assert.equal(planeLight([m],diffuse).blocked,0);
assert.equal(contrastAt(diffuse,[0,0,1]),0);
assert.equal(planeLight([m],f),null);
assert.equal(contrastAt(f,[0,0,1]),1);
assert.deepEqual(planeLight([m],{...clear,sky:{...clear.sky,cloud:100}}),planeLight([m],clear));
const track=combineDays([{id:'a',day:{frames:[{time:'1',changes:f.modules},{time:'2',changes:{}},{time:'3',changes:{M1:{shade:80}}}]}}],combined);
assert.deepEqual(track.map(row=>row.modules['a|M1'].shade),[33.33,33.33,80]);
console.log('PASS minute deltas, weather alignment, diffuse sky, and plane irradiance');
