/* Native scene streaming only. No coordinate or elevation modification. */
export class BuildingManager {
 constructor(owner, ui=document) {
  this.owner=owner; this.ui=ui; this.layers=[]; this.generation=0; this.pendingKey=null;
 }
 control(id) { return this.ui.getElementById(id); }
 candidates(config, selection) {
  const eligible=(config.items||[]).filter(s=>s.viewer_enabled && s.rendering_type==="scene-layer"
    && s.scene_url?.includes("/SceneServer/layers/") && Number.isInteger(s.layer_id));
  return selection==="auto" ? eligible.sort((a,b)=>(a.role==="primary"?0:1)-(b.role==="primary"?0:1))
    : eligible.filter(s=>s.id===selection);
 }
 async load(config, selection="auto") {
  this.config=config; this.selection=selection;
  if(!this.owner.viewReady || !this.owner.SceneLayer)return 0;
  const key=JSON.stringify([selection,config.items]);
  if(this.pendingKey===key)return this.layers.length;
  this.pendingKey=key;
  const generation=++this.generation;
  for(const layer of this.layers){this.owner.map.remove(layer);layer.destroy?.();}
  this.layers=[];this.owner.buildingLayers=this.layers;
  const visibility=this.control("buildings"),opacity=this.control("buildingOpacity");
  const status=this.control("buildingStatus");
  visibility.disabled=false;opacity.disabled=false;
  const candidates=this.candidates(config,selection);
  const failures=[];
  status.textContent="loading native scene…";
  for(const source of candidates) {
   const options={
    title:source.title,layerId:source.layer_id,popupEnabled:false,
    opacity:Number(opacity.value),visible:visibility.checked,
    renderer:{type:"simple",symbol:{type:"mesh-3d",symbolLayers:[
      {type:"fill",material:{color:"#c7cbd0"}}]}}
   };
   // Primary service identity is resolved through its actual Scene Service item.
   if(source.role==="primary")options.portalItem={id:source.portal_item_id};
   else options.url=source.scene_url;
   const layer=new this.owner.SceneLayer(options);
   this.owner.map.add(layer);
   let timeout;
   try {
    await Promise.race([layer.load(),new Promise((_,reject)=>{timeout=setTimeout(()=>reject(Error("Scene metadata timed out")),15000);})]);
    if(generation!==this.generation){this.owner.map.remove(layer);layer.destroy?.();return 0;}
    const type=String(layer.layerType||"").toLowerCase();
    if(type && !["3d-object","3dobject"].includes(type))throw Error("Service is not a 3D object layer");
    this.layers.push(layer);
    // Controls may have changed while metadata was loading.
    layer.visible=visibility.checked;layer.opacity=Number(opacity.value);
    status.textContent=source.title+" · metadata loaded; target presence unverified";
    status.title=failures.join("; ");
    this.owner.view.whenLayerView(layer).then(()=>{
     if(generation===this.generation)status.textContent=source.title+" · layer view ready; target presence unverified";
    }).catch(error=>{
     if(generation===this.generation)status.textContent="Building layer-view error · "+error.message;
    });
    return 1;
   } catch(error) {
    this.owner.map.remove(layer);layer.destroy?.();
    failures.push(source.title+": "+error.message);
    if(generation!==this.generation)return 0;
   } finally {
    clearTimeout(timeout);
   }
  }
  status.textContent="buildings unavailable · scatterers remain active";
  status.title=failures.join("; ")||"No configured compatible scene layer";
  if(generation===this.generation)this.pendingKey=null;
  return 0;
 }
}
