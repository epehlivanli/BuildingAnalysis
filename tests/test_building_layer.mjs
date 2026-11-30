/* Mocked SDK lifecycle regression; does not assert real remote rendering. */
import fs from "node:fs/promises";
import {fileURLToPath} from "node:url";
const root=fileURLToPath(new URL("../",import.meta.url)).replace(/\/$/,"");
await fs.mkdir(root+"/.cache/viewer-tests",{recursive:true});
await fs.writeFile(root+"/.cache/viewer-tests/buildings-phase4b-final.mjs",await fs.readFile(root+"/viewer/frontend/buildings.js"));
const {BuildingManager}=await import(root+"/.cache/viewer-tests/buildings-phase4b-final.mjs");
const cfg=JSON.parse(await fs.readFile(root+"/tests/fixtures/building_sources.json","utf8"));
const checks=[];
const controls={buildings:{checked:true,disabled:true},buildingOpacity:{value:".35",disabled:true},buildingStatus:{}};
const ui={getElementById:id=>controls[id]};
let added=[],failPrimary=false,failAll=false;
class FakeScene {
 constructor(opts){Object.assign(this,opts);this.layerType="3d-object";}
 async load(){if(failAll||(failPrimary&&this.portalItem))throw Error("test outage");}
 destroy(){this.destroyed=true;}
}
const owner={viewReady:true,SceneLayer:FakeScene,map:{
 add:layer=>added.push(layer),remove:layer=>{added=added.filter(x=>x!==layer);}
},view:{whenLayerView:async()=>({})}};
const manager=new BuildingManager(owner,ui);
function assert(value,message){if(!value)throw Error(message);checks.push(message);}
await manager.load(cfg);
assert(added.length===1&&added[0].portalItem.id==="30248a2ae6f344799f817aaf3aa59940"&&added[0].layerId===0,"primary portal item and layer 0");
assert(!added[0].popupEnabled&&added[0].opacity===.35,"popups disabled and opacity retained");
await manager.load(cfg);
assert(added.length===1,"duplicate initialization avoided");
await manager.load(cfg,"1d1790eb8a1b48c99d2831c84126596a");
assert(added.length===1&&added[0].url.includes("Buildings_Models_3D"),"secondary switch removes primary");
failPrimary=true;
await manager.load(cfg,"auto");
assert(added.length===1&&added[0].url.includes("Buildings_Models_3D"),"primary failure falls back");
failAll=true;
await manager.load(cfg,"30248a2ae6f344799f817aaf3aa59940");
assert(added.length===0&&controls.buildingStatus.textContent.includes("unavailable"),"all failures leave scatterers active");
failAll=false;failPrimary=false;
controls.buildings.checked=false;
await manager.load(cfg,"30248a2ae6f344799f817aaf3aa59940");
assert(added.length===1&&!added[0].visible,"retry succeeds and preserves user visibility");
const report={sdk_mocked:true,checks,passed:true,real_building_rendering_observed:false};
await fs.writeFile(root+"/.cache/viewer-tests/phase4b_javascript_tests.json",JSON.stringify(report,null,2)+"\n");
console.log(JSON.stringify(report));
