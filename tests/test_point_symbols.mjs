/* SDK constructor mocks verify application contracts, not real WebGL rendering. */
import fs from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
const root=fileURLToPath(new URL('../',import.meta.url)).replace(/\/$/,'');
const cache=root+'/.cache/viewer-tests';await fs.mkdir(cache,{recursive:true});
await fs.writeFile(cache+'/buildings-4c.mjs',await fs.readFile(root+'/viewer/frontend/buildings.js'));
const source=await fs.readFile(root+'/viewer/frontend/map.js','utf8');
await fs.writeFile(cache+'/map-4c.mjs',source.replace('./buildings.js','./buildings-4c.mjs'));
const {ScatterMap}=await import(cache+'/map-4c.mjs');
class Point{constructor(o){Object.assign(this,o);}}
class IconSymbol3DLayer{constructor(o){Object.assign(this,o);this.type='icon';}}
class PointSymbol3D{constructor(o){this.type='point-3d';this.symbolLayers={getItemAt:i=>o.symbolLayers[i]};}}
class Graphic{constructor(o){Object.assign(this,o);}}
const note={};globalThis.document={getElementById:()=>note};globalThis.window={};
const map=Object.assign(Object.create(ScatterMap.prototype),{Point,IconSymbol3DLayer,PointSymbol3D,Graphic,size:3,opacity:.85,min:-10,max:10,viewReady:true,paint(){},view:{goTo:async o=>{map.camera=o;}},layer:{graphics:[],removeAll(){this.graphics=[];},addMany(g){this.graphics.push(...g);}}});
const p=['86',-80.13961042070072,25.914543728322357,30.526477336883545,.19609518];
const snapshot=JSON.stringify(p),checks=[];
function check(name,fn){fn();checks.push(name);}
check('explicit Point / PointSymbol3D / IconSymbol3DLayer nesting',()=>{const g=map.makeGraphic('SunnyIsles_ASC_outputs2226',p);assert(g.geometry instanceof Point);assert(g.symbol instanceof PointSymbol3D);assert(g.symbol.symbolLayers.getItemAt(0) instanceof IconSymbol3DLayer);});
check('stored XYZ, WGS84 and dataset-scoped identity preserved',()=>{const g=map.makeGraphic('ASC',p);assert.deepEqual([g.geometry.longitude,g.geometry.latitude,g.geometry.z],p.slice(1,4));assert.equal(g.geometry.spatialReference.wkid,4326);assert.deepEqual(g.attributes,{dataset:'ASC',pid:'86'});});
check('colors, size and layer opacity update through common path',()=>{map.set([{dataset_id:'ASC',points:[p]}]);map.style({size:8,opacity:.4,min:0,max:1});assert.equal(map.layer.opacity,.4);const icon=map.layer.graphics[0].symbol.symbolLayers.getItemAt(0);assert.equal(icon.size,8);assert.equal(icon.material.color,map.color(p[4]));});
check('ASC/DESC switches replace graphics and retain scoped IDs',()=>{map.set([{dataset_id:'DESC',points:[p]}]);assert.equal(map.layer.graphics.length,1);assert.equal(map.layer.graphics[0].attributes.dataset,'DESC');});
check('coordinate mode changes geometry without changing height/point ID',()=>{map.set([{dataset_id:'ASC',points:[[...p.slice(0,1),-80.1397552490234,25.9145183563232,...p.slice(3)]]}]);assert.equal(map.layer.graphics[0].geometry.longitude,-80.1397552490234);assert.equal(map.layer.graphics[0].geometry.z,p[3]);assert.equal(map.layer.graphics[0].attributes.pid,p[0]);});
check('1 / 10 / 100 diagnostic limits and camera use stored point',()=>{for(const limit of [1,10,100]){map.diagnosticLimit=limit;map.set([{dataset_id:'ASC',points:Array(120).fill(p)}]);assert.equal(map.layer.graphics.length,limit);assert.equal(window.viewerRenderDiagnostics.apiReturned,120);assert.equal(map.camera.target.longitude,p[1]);assert.match(window.viewerRenderDiagnostics.visibleRendering,/not verified/);}map.bbox=[-81,25,-80,26];assert.deepEqual(map.extent(),map.bbox);});
check('regional path has no diagnostic cap and no input mutation',()=>{map.diagnosticLimit=null;map.set([{dataset_id:'ASC',points:Array(24000).fill(p)}]);assert.equal(map.layer.graphics.length,24000);assert.equal(JSON.stringify(p),snapshot);});
check('malformed standalone icon is rejected before layer submission',()=>{const Good=map.Graphic;map.Graphic=class{constructor(o){Object.assign(this,o);this.symbol=o.symbol.symbolLayers.getItemAt(0);}};assert.throws(()=>map.makeGraphic('ASC',p),/Invalid nested/);map.Graphic=Good;});
check('SDK not ready does not submit graphics',()=>{map.viewReady=false;const prior=map.layer.graphics;map.renderArcgis();assert.equal(map.layer.graphics,prior);map.viewReady=true;});
check('explicit AMD imports, scatterer-only picker, single constructor pathway',()=>{for(const path of ['esri/symbols/PointSymbol3D','esri/symbols/IconSymbol3DLayer','esri/geometry/Point','esri/Graphic'])assert(source.includes('"'+path+'"'));assert(source.includes('hitTest(e,{include:[this.layer]})'));assert.equal((source.match(/new this.Graphic\(/g)||[]).length,1);});
await fs.writeFile(cache+'/charts-4c.mjs',await fs.readFile(root+'/viewer/frontend/charts.js'));
const {loadPlotly}=await import(cache+'/charts-4c.mjs');
let appended;document.createElement=()=>({});document.head={append:s=>{appended=s;}};
const promise=loadPlotly();assert.equal(loadPlotly(),promise);let finished=false;promise.then(()=>{finished=true;});await Promise.resolve();assert.equal(finished,false);appended.onload();await promise;assert.equal(finished,true);checks.push('Plotly loader promise settles only after script completion and deduplicates');
const app=await fs.readFile(root+'/viewer/frontend/app.js','utf8');assert(app.includes('loadPlotly().then(()=>{if(!window.localPreviewApi)map.arcgis();})'));checks.push('ArcGIS bootstrap waits for Plotly UMD to finish');
const report={sdk_mocked:true,passed:true,count:checks.length,checks,real_rendering_proven_by_these_tests:false};
await fs.writeFile(root+'/.cache/viewer-tests/phase4c_symbol_tests.json',JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report));
