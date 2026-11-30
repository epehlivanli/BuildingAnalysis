import{ScientificUI}from"./science.js";
import{allocateBudget,extentKey,SpatialRequests}from"./viewer_state.js";
import{ScatterMap}from"./map.js";import{draw,chartMode,loadPlotly}from"./charts.js";
const $=id=>document.getElementById(id);let datasets=[],regions={},buildingList={},config,abort,serial=0,lastPoint=null;
const map=new ScatterMap(selectPoint,()=>schedule());window.viewerMap=map;window.viewerRequestMetrics=[];
// Prevent anonymous AMD module collisions between the two pinned libraries.
loadPlotly().then(()=>{if(!window.localPreviewApi)map.arcgis();});
const science=new ScientificUI({map,api,state,reload:()=>schedule(),selectPoint});window.viewerScience=science;
const requests=new SpatialRequests();let lastQueryKey=null;
let timer;function schedule(){clearTimeout(timer);timer=setTimeout(load,350);}
async function api(path,signal){if(window.localPreviewApi)return window.localPreviewApi(path);const started=performance.now();const r=await fetch("/api/"+path,{signal});const headersAt=performance.now();const text=await r.text();const receivedAt=performance.now();const data=JSON.parse(text);window.viewerRequestMetrics.push({path:path.split("?")[0],headersMs:headersAt-started,bodyMs:receivedAt-headersAt,parseMs:performance.now()-receivedAt,backendMs:data.backend_query_ms??null,key:path,bytes:new TextEncoder().encode(text).length});if(window.viewerRequestMetrics.length>100)window.viewerRequestMetrics.shift();if(!r.ok)throw Error(data.error||r.status);return data;}
function state(){return{region:$("region").value,building:$("buildingSearch").value,membership:$("membership").value,coordinates:$("coordinates").value,variant:$("variant").value==="original"?"original":"thermal_corrected",attribute:$("attribute").value};}
async function load(){
 if(!config)return;let id,request;
 try{const s=state(),subsets=regions[s.region].subsets,tracks=[$("asc").checked?"ASC":null,$("desc").checked?"DESC":null];
 const eligible=datasets.filter(d=>subsets.some(area=>d.subset?d.subset===area:d.dataset_id.startsWith(area+"_"))&&tracks.includes(d.track));
 const bbox=extentKey(s.building?null:map.extent());
 const baseBudget=+$("budget").value||config.regional_point_budget||1000;
 const regionBox=regions[s.region].bbox,area=bbox?(bbox[2]-bbox[0])*(bbox[3]-bbox[1]):Infinity,regionalArea=(regionBox[2]-regionBox[0])*(regionBox[3]-regionBox[1]);
 const budget=Math.min(Math.min(1000,config.max_rendering_budget||1000),s.building?config.building_point_budget||baseBudget:area<regionalArea/9?baseBudget*2:baseBudget);
 const limits=allocateBudget(eligible.map(d=>d.dataset_id),budget);
 const query=new URLSearchParams({coordinates:s.coordinates,variant:s.variant,attribute:s.attribute==="epoch"||s.attribute.startsWith("struct:")?"height":s.attribute,membership:s.membership});
 if(bbox&&bbox.every(Number.isFinite)&&bbox[0]<bbox[2]&&bbox[1]<bbox[3])query.set("bbox",bbox.map((v,i)=>Math.max(i%2?-90:-180,Math.min(i%2?90:180,v))).join(","));
 if(s.building){if(!buildingList[s.building])throw Error("Choose an existing building name");query.set("building",s.building);}
 const queryKey=JSON.stringify([eligible.map(d=>d.dataset_id),query.toString(),limits]);
 if(queryKey===lastQueryKey){science.applyColors();science.refreshSummary();return;}lastQueryKey=queryKey;id=++serial;request=requests.begin();$("status").textContent="Loading spatial points…";
 const start=performance.now();
 const fetchPoints=(dataset,n)=>{const q=new URLSearchParams(query);q.set("limit",n);return requests.get("datasets/"+dataset+"/points?"+q,api,request.signal);};
 let results=await Promise.all(eligible.filter(d=>limits[d.dataset_id]>0).map(d=>fetchPoints(d.dataset_id,limits[d.dataset_id])));
 if(!request.current()||id!==serial)return;
 // Water-fill unused capacity, including complete existing building selections when safe.
 const availableById=Object.fromEntries(results.map(d=>[d.dataset_id,d.available]));
 const adjusted=allocateBudget(eligible.map(d=>d.dataset_id),budget,availableById);
 if(results.some(d=>adjusted[d.dataset_id]>d.displayed))results=await Promise.all(results.map(d=>adjusted[d.dataset_id]>d.displayed?fetchPoints(d.dataset_id,adjusted[d.dataset_id]):d));
 if(!request.current()||id!==serial)return;science.setSpatial(results);
 if(s.building&&queryKey!==map.lastBuildingFocus){map.lastBuildingFocus=queryKey;map.focusLoaded();}
 const available=results.reduce((n,d)=>n+d.available,0),shown=results.reduce((n,d)=>n+d.displayed,0);
 $("counts").textContent=shown.toLocaleString()+(window.localPreviewApi?" displayed / ":" API points / ")+available.toLocaleString()+(window.localPreviewApi?" available in snapshot":" available in extent")+(shown<available?" · deterministic display sample":"");
 $("status").textContent="Spatial response "+Math.round(performance.now()-start)+" ms · "+eligible.length+" datasets";
 if(s.attribute!=="epoch"&&!s.attribute.startsWith("struct:"))$("legendUnit").textContent=results[0]?.units||"No visible dataset";
 if(results.some(d=>!d.variant_available))$("status").textContent+=" · Original observations unavailable for at least one dataset";
 window.viewerMetrics={lastSpatialMilliseconds:performance.now()-start,displayed:shown,available,datasets:eligible.map(d=>d.dataset_id)};
 }catch(e){if(request?.current()&&e.name!=="AbortError"){lastQueryKey=null;$("status").textContent="Load error · "+e.message;}}
}
let pointSerial=0;
async function selectPoint(ds,pid){const selected=++pointSerial;const started=performance.now();
 $("status").textContent="Loading point "+pid+"…";
 try{const[d,t]=await Promise.all([api("datasets/"+ds+"/points/"+pid),api("datasets/"+ds+"/points/"+pid+"/timeseries")]);
 if(selected!==pointSerial)return;window.viewerPointLatencyMs=performance.now()-started;lastPoint={ds,pid};const info=$("pointInfo");info.replaceChildren();const title=document.createElement("h2");title.textContent="Point "+pid;info.append(title);
 const attrs=d.attributes[state().variant];
 const metadata=d.dataset_metadata;
 const fields={"Dataset":ds,"Region":metadata.region,"Track":metadata.track+" / "+(metadata.source_metadata.thermal_corrected?.relative_orbit??"undeclared orbit"),"Original lon / lat":d.X_original+" / "+d.Y_original,"Method A lon / lat":d.X_geocorr+" / "+d.Y_geocorr,"Research elevation (m)":d.height,"Incidence / azimuth (°)":d.incidence_angle_deg+" / "+d.azimuth_angle_deg,"Horizontal shift (m)":d.horizontal_shift_m,"Original velocity (source mm/yr)":d.attributes.original?.velocity,"Thermal-corrected velocity (source mm/yr)":d.attributes.thermal_corrected?.velocity,"Coherence (selected variant)":attrs?.coherence,"Thermal response (source mm/°C)":d.attributes.thermal_corrected?.thermal_coeff_mm_C,"Buildings":d.buildings.map(b=>b.name+(b.fit_member?" [fit]":" [outside fit]")).join(", ")||"No existing selection","Status":d.geolocation_status,"Vertical reference":metadata.vertical_reference_status};
 const dl=document.createElement("dl");for(const[k,v]of Object.entries(fields)){const dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=k;dd.textContent=v===null||v===undefined?"Unavailable":typeof v==="number"?v.toPrecision(8):v;dl.append(dt,dd);}info.append(dl);draw(t);science.pointInfo(d,t);$("status").textContent="Loaded "+ds+" · "+pid;
 }catch(e){if(selected===pointSerial)$("status").textContent="Point error · "+e.message;}
}
function style(){const min=+$("cmin").value,max=+$("cmax").value;if(!Number.isFinite(min)||!Number.isFinite(max)||max<=min){$("status").textContent="Color maximum must exceed minimum";return;}map.style({min,max,size:+$("size").value,opacity:+$("opacity").value});$("legendMin").textContent=min;$("legendMax").textContent=max;}
function buildingChange(){science.cancelFrames();science.summarySerial++;science.summaryAbort?.abort();science.summaryKey=null;const b=$("buildingSearch").value;if(!b){schedule();return;}const entries=buildingList[b];if(!entries){$("status").textContent="Choose a building from the suggestions";return;}const first=entries[0].dataset_id;const selectedDataset=datasets.find(d=>d.dataset_id===first);const region=Object.keys(regions).find(r=>regions[r].subsets.some(s=>selectedDataset?.subset?selectedDataset.subset===s:first.startsWith(s+"_")));if(region){$("region").value=region;map.region(regions[region].bbox);}schedule();}
async function init(){
 try{[config,datasets,regions,buildingList]=await Promise.all(["config","datasets","regions","buildings"].map(p=>api(p)));
 science.configure(datasets,config,buildingList);
 for(const name of Object.keys(regions)){$("region").add(new Option(name,name));}$("region").value=config.default_region;map.region(regions[config.default_region].bbox);
 for(const name of Object.keys(buildingList).sort()){$("buildingNames").append(new Option(name,name));}
 for(const text of config.scientific_limitations){const p=document.createElement("p");p.textContent=text;$("limitations").append(p);}
 $("region").onchange=()=>{science.cancelFrames();science.summarySerial++;science.summaryAbort?.abort();science.summaryKey=null;$("buildingSearch").value="";map.region(regions[$("region").value].bbox);schedule();};
 $("buildingSearch").onchange=buildingChange;$("clearBuilding").onclick=()=>{science.cancelFrames();$("buildingSearch").value="";schedule();};
 for(const id of["asc","desc","membership","coordinates","attribute"])$(id).onchange=()=>{if(id!=="attribute")science.cancelFrames();if(id==="asc"||id==="desc"){science.summarySerial++;science.summaryAbort?.abort();science.summaryKey=null;}if(id==="attribute"){const v=$("attribute").value;$("cmin").value=v.startsWith("struct:")?science.componentLimits(v)[0]:v==="height"||v==="coherence"||v==="thermal"?0:-10;$("cmax").value=v.startsWith("struct:")?science.componentLimits(v)[1]:v==="height"?250:v==="coherence"?1:v==="thermal"?2:10;if(v.startsWith("struct:"))$("structuralComponent").value=v.slice(7);style();}schedule();};
 $("variant").onchange=()=>{science.stop();science.frames.begin();science.colorSerial++;science.lastColorKey=null;chartMode($("variant").value);schedule();};
 let styleTimer;for(const id of["cmin","cmax","size","opacity"])$(id).oninput=()=>{clearTimeout(styleTimer);styleTimer=setTimeout(style,100);};
 $("budget").value=config.regional_point_budget||1000;$("budget").max=Math.min(1000,config.max_rendering_budget||1000);$("budget").onchange=()=>{const n=+$("budget").value;$("budget").value=Math.max(100,Math.min(Math.min(1000,config.max_rendering_budget||1000),Number.isFinite(n)?n:1000));schedule();};
 $("reset").onclick=()=>{map.reset();schedule();};$("basemap").onchange=()=>map.basemap($("basemap").value);
 const sources=await api("building-sources");for(const source of sources.items||[]){if(source.viewer_enabled&&source.rendering_type==="scene-layer")$("buildingSource").add(new Option(source.title,source.id));}$("buildingStatus").textContent="waiting for SceneView";
 $("buildingSource").onchange=()=>map.buildingSources(sources);
 const n=await map.buildingSources(sources);if(n){$("buildings").disabled=false;$("buildingOpacity").disabled=false;}
 $("buildings").onchange=()=>{for(const l of map.buildingLayers||[])l.visible=$("buildings").checked;};
 $("buildingOpacity").oninput=()=>{for(const l of map.buildingLayers||[])l.opacity=+$("buildingOpacity").value;};
 await load();
 }catch(e){$("status").textContent="Startup error · "+e.message;}
}
init();
