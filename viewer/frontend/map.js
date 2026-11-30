import {BuildingManager} from "./buildings.js";
// Classic jet-style display palette: low blue, high red; no source-value conversion.
export function rainbowColor(value,min,max){
 if(value===null||!Number.isFinite(value)||!Number.isFinite(min)||!Number.isFinite(max)||max<=min)return "#87949d";
 const t=Math.max(0,Math.min(1,(value-min)/(max-min)));
 return "rgb("+[3,2,1].map(k=>Math.round(255*Math.max(0,Math.min(1,1.5-Math.abs(4*t-k))))).join(",")+")";
}
export function rainbowGradient(){return "linear-gradient(to top,"+Array.from({length:257},(_,j)=>rainbowColor(j,0,256)+" "+(j/256*100)+"%").join(",")+")";}
export class ScatterMap{
 constructor(select,changed){
  this.select=select;this.changed=changed;this.legend();
  const requested=new URLSearchParams(window.location.search).get("diagnosticPoints");
  this.diagnosticLimit=/^\d+$/.test(requested||"")&&Number(requested)>=1&&Number(requested)<=24000?Number(requested):null;this.canvas=document.getElementById("fallbackMap");this.ctx=this.canvas.getContext("2d");
  this.buildingManager=new BuildingManager(this);this.buildingLayers=this.buildingManager.layers;this.viewReady=false;this.data=[];this.zoom=1;this.angle=-.2;this.tilt=.65;this.size=3;this.opacity=.85;this.min=-10;this.max=10;
  this.canvas.onpointerdown=e=>{this.drag={x:e.clientX,y:e.clientY,startX:e.clientX,startY:e.clientY};this.canvas.setPointerCapture(e.pointerId);};
  this.canvas.onpointermove=e=>{if(this.drag){this.angle+=(e.clientX-this.drag.x)*.006;this.tilt=Math.max(.05,Math.min(1.5,this.tilt+(e.clientY-this.drag.y)*.004));this.drag.x=e.clientX;this.drag.y=e.clientY;this.paint();}};
  this.canvas.onpointerup=e=>{const d=this.drag;this.drag=null;if(d&&Math.hypot(e.clientX-d.startX,e.clientY-d.startY)<5){const r=this.canvas.getBoundingClientRect();let nearest=null,best=10;for(const p of this.picks||[]){const dist=Math.hypot(p.x-e.clientX+r.left,p.y-e.clientY+r.top);if(dist<best){nearest=p;best=dist;}}if(nearest)this.select(nearest.dataset,nearest.id);}};
  this.canvas.onwheel=e=>{e.preventDefault();this.zoom=Math.max(.4,Math.min(18,this.zoom*Math.exp(-e.deltaY*.001)));this.paint();this.changed();};
  new ResizeObserver(()=>this.paint()).observe(this.canvas);
 }
 color(value){return rainbowColor(value,this.min,this.max);}
 legend(){const ramp=document.querySelector("#legend .ramp");if(ramp)ramp.style.background=rainbowGradient();}
 region(bbox){this.bbox=bbox;this.zoom=1;if(this.view&&!this.diagnosticLimit)this.reset();this.paint();}
 extent(){if(this.diagnosticLimit)return this.bbox||null;if(this.view?.extent){let e=this.view.extent;if(e.spatialReference.wkid!==4326)e=this.webMercator.webMercatorToGeographic(e);return[e.xmin,e.ymin,e.xmax,e.ymax];}if(!this.bbox)return null;const [w,s,e,n]=this.bbox,cx=(w+e)/2,cy=(s+n)/2;return[cx-(e-w)/2/this.zoom,cy-(n-s)/2/this.zoom,cx+(e-w)/2/this.zoom,cy+(n-s)/2/this.zoom];}
 set(data){this.data=data;this.paint();this.renderArcgis();}
 style(style){const old=[this.min,this.max,this.size].join("|");Object.assign(this,style);this.paint();
  if(this.layer)this.layer.opacity=this.opacity;
  if(old!==[this.min,this.max,this.size].join("|"))this.renderArcgis();
 }
 reset(){this.zoom=1;this.angle=-.2;this.tilt=.65;this.paint();if(this.view&&this.bbox){const[w,s,e,n]=this.bbox;this.view.goTo({position:{longitude:(w+e)/2,latitude:s-(n-s)*.6,z:Math.max(900,(n-s)*180000)},heading:0,tilt:48}).catch(()=>{});}}
 paint(){
  if(!this.bbox)return;const c=this.canvas,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;
  c.width=w*devicePixelRatio;c.height=h*devicePixelRatio;const ctx=this.ctx;ctx.setTransform(devicePixelRatio,0,0,devicePixelRatio,0,0);
  ctx.fillStyle="#e5ecf1";ctx.fillRect(0,0,w,h);
  const[west,south,east,north]=this.bbox,lon=(west+east)/2,lat=(south+north)/2,cos=Math.cos(lat*Math.PI/180);
  const span=Math.max((east-west)*111320*cos,(north-south)*110800),scale=Math.min(w,h)*.8/span*this.zoom;
  const project=(x,y,z)=>{const e=(x-lon)*111320*cos,n=(y-lat)*110800;const xx=e*Math.cos(this.angle)-n*Math.sin(this.angle),yy=e*Math.sin(this.angle)+n*Math.cos(this.angle);return[w/2+xx*scale,h/2+yy*Math.sin(this.tilt)*scale-z*Math.cos(this.tilt)*scale];};
  ctx.strokeStyle="#b8c9d4";ctx.font="10px sans-serif";ctx.fillStyle="#6b8291";
  for(let j=0;j<=6;j++){const x=west+(east-west)*j/6,y=south+(north-south)*j/6;for(const[a,b]of[[project(x,south,0),project(x,north,0)],[project(west,y,0),project(east,y,0)]]){ctx.beginPath();ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();}const p=project(x,south,0);ctx.fillText(x.toFixed(3)+"°",p[0],p[1]+12);}
  const origin=project(west,south,0),z=project(west,south,200);ctx.beginPath();ctx.moveTo(...origin);ctx.lineTo(...z);ctx.stroke();ctx.fillText("200 m Z",z[0],z[1]-5);
  this.picks=[];ctx.globalAlpha=this.opacity;
  for(const ds of this.data)for(const p of ds.points){const[x,y]=project(p[1],p[2],p[3]);if(x<0||x>w||y<0||y>h)continue;ctx.fillStyle=this.color(p[4]);ctx.beginPath();ctx.arc(x,y,this.size/2+1,0,Math.PI*2);ctx.fill();this.picks.push({x,y,dataset:ds.dataset_id,id:p[0]});}
  ctx.globalAlpha=1;
 }
 arcgis(){
  const script=document.createElement("script");script.src="https://js.arcgis.com/4.32/";
  script.onload=()=>window.require(["esri/Map","esri/views/SceneView","esri/layers/GraphicsLayer","esri/Graphic","esri/core/reactiveUtils","esri/geometry/support/webMercatorUtils","esri/layers/SceneLayer","esri/symbols/PointSymbol3D","esri/symbols/IconSymbol3DLayer","esri/geometry/Point"],(Map,SceneView,GraphicsLayer,Graphic,reactive,webMercator,SceneLayer,PointSymbol3D,IconSymbol3DLayer,Point)=>{
   try{
    this.reactive=reactive;this.Graphic=Graphic;this.PointSymbol3D=PointSymbol3D;this.IconSymbol3DLayer=IconSymbol3DLayer;this.Point=Point;this.webMercator=webMercator;this.SceneLayer=SceneLayer;
    this.map=new Map({basemap:"satellite",ground:[]});this.layer=new GraphicsLayer({elevationInfo:{mode:"absolute-height"}});this.map.add(this.layer);
    this.view=new SceneView({container:"arcgisMap",map:this.map,environment:{background:{type:"color",color:[229,236,241,1]},starsEnabled:false,atmosphereEnabled:false},popupEnabled:false});
    document.getElementById("arcgisMap").style.display="block";
    this.view.when(()=>{this.viewReady=true;this.canvas.style.display="none";document.getElementById("mapNote").textContent="ArcGIS SceneView · Research Z, vertical datum unresolved";if(!this.diagnosticLimit)this.reset();this.renderArcgis();if(this.buildingConfig)this.buildingSources(this.buildingConfig);}).catch(()=>{this.view=null;document.getElementById("arcgisMap").style.display="none";this.canvas.style.display="block";document.getElementById("mapNote").textContent="SceneView unavailable · Local 3D fallback";});
    this.view.on("click",async e=>{const hit=await this.view.hitTest(e,{include:[this.layer]});const g=hit.results.find(r=>r.graphic?.attributes?.dataset);if(g)this.select(g.graphic.attributes.dataset,g.graphic.attributes.pid);});
    reactive.watch(()=>this.view.stationary,s=>{if(s&&!this.diagnosticLimit){
     const key=JSON.stringify(this.extent()?.map(v=>+v.toFixed(6)));
     if(key!==this.lastQueryExtentKey){this.lastQueryExtentKey=key;this.changed();}
    }});
   }catch(e){document.getElementById("mapNote").textContent="ArcGIS unavailable · Local 3D fallback";document.getElementById("arcgisMap").style.display="none";}
  });
  script.onerror=()=>{document.getElementById("mapNote").textContent="Offline 3D · Drag to orbit/tilt · Scroll to zoom · Click a point";};
  document.head.append(script);
 }
 // One construction pathway for initial points, tracks, attributes, style and XY mode.
 makeGraphic(dataset,p,existing=null){
  const geometry=existing&&existing.geometry.longitude===p[1]&&existing.geometry.latitude===p[2]&&existing.geometry.z===p[3]?existing.geometry:new this.Point({longitude:p[1],latitude:p[2],z:p[3],spatialReference:{wkid:4326}});
  const key=this.size+"|"+this.color(p[4]);this.symbolCache??=new Map();
  let symbol=this.symbolCache.get(key);
  if(!symbol){const icon=new this.IconSymbol3DLayer({size:this.size,resource:{primitive:"circle"},material:{color:this.color(p[4])},outline:{size:0}});
   symbol=new this.PointSymbol3D({symbolLayers:[icon]});this.symbolCache.set(key,symbol);}

  const graphic=existing||new this.Graphic({geometry,attributes:{dataset,pid:p[0]},symbol});
  if(existing){if(graphic.geometry!==geometry)graphic.geometry=geometry;if(graphic.symbol!==symbol)graphic.symbol=symbol;}
  // Fail once before submission rather than generating thousands of renderer errors.
  if(!(graphic.symbol instanceof this.PointSymbol3D)||!(graphic.symbol.symbolLayers.getItemAt(0) instanceof this.IconSymbol3DLayer))throw Error("Invalid nested 3D scatterer symbol");
  return graphic;
 }
 renderArcgis(){
  if(!this.layer||!this.PointSymbol3D||!this.viewReady)return;
  const diagnostic={apiReturned:this.data.reduce((n,d)=>n+d.points.length,0),limit:this.diagnosticLimit,
   constructed:0,submitted:0,constructionError:null,visibleRendering:"not verified programmatically",firstPoint:null};
  const features=[];const nextCache=new Map();this.graphicCache??=new Map();this.symbolCache=new Map();const started=performance.now();
  try{
   outer:for(const ds of this.data)for(const p of ds.points){
    if(this.diagnosticLimit&&features.length>=this.diagnosticLimit)break outer;
    const key=ds.dataset_id+"\0"+p[0],old=this.graphicCache.get(key),signature=JSON.stringify([p[1],p[2],p[3],this.color(p[4]),this.size]);
    const graphic=old?.signature===signature?old.graphic:this.makeGraphic(ds.dataset_id,p,old?.graphic);
    nextCache.set(key,{signature,graphic});features.push(graphic);
   }
   diagnostic.constructed=features.length;diagnostic.constructionMs=performance.now()-started;const updateStart=performance.now();
   const unchanged=this.lastFeatures?.length===features.length&&features.every((g,i)=>g===this.lastFeatures[i]);
   if(!unchanged){this.layer.removeAll();this.layer.addMany(features);}this.layer.opacity=this.opacity;
   this.lastFeatures=features;this.graphicCache=nextCache;
   diagnostic.submitted=this.layer.graphics.length;diagnostic.layerUpdateMs=performance.now()-updateStart;diagnostic.heapBytes=performance.memory?.usedJSHeapSize??null;
   if(features.length){const g=features[0];diagnostic.firstPoint={...g.attributes,longitude:g.geometry.longitude,latitude:g.geometry.latitude,height:g.geometry.z};}
   // Only bounded diagnostics center on a stored point; normal regional navigation is unchanged.
   const key=JSON.stringify(diagnostic.firstPoint);
   if(this.diagnosticLimit&&features.length&&this.diagnosticCameraKey!==key){
    this.diagnosticCameraKey=key;
    this.view.goTo({target:features[0].geometry,scale:1500,tilt:55},{animate:false}).catch(()=>{});
   }
   document.getElementById("mapNote").textContent=`ArcGIS SceneView · ${diagnostic.submitted.toLocaleString()} graphics submitted / ${diagnostic.apiReturned.toLocaleString()} API points${this.diagnosticLimit?" · bounded diagnostic":""} · Research Z, vertical datum unresolved`;
  }catch(error){diagnostic.constructed=features.length;diagnostic.constructionError=String(error);console.error("Scatterer construction failed",error);document.getElementById("mapNote").textContent="Scatterer symbol construction failed; see console";}
  window.viewerRenderDiagnostics=diagnostic;
 }

 async benchmark(counts=[100,500,1000,2000,5000,10000,12000,24000]){
  if(!this.viewReady)throw Error("SceneView not ready");
  const saved=this.diagnosticLimit,visibility=this.buildingLayers.map(l=>l.visible),rows=[];
  const restore=()=>{this.diagnosticLimit=saved;this.buildingLayers.forEach((l,i)=>{l.visible=visibility[i];});};
  for(const buildings of [false,true]){
   for(const layer of this.buildingLayers)layer.visible=buildings;
   for(const count of counts){
    this.diagnosticLimit=count;const started=performance.now();this.renderArcgis();
    const row={...window.viewerRenderDiagnostics,buildings,requested:count};
    let timer;try{await Promise.race([this.reactive.whenOnce(()=>!this.view.updating),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error("update timeout")),5000);})]);row.sceneUpdateMs=performance.now()-started;}
    catch(e){row.sceneUpdateMs=null;row.blocker=String(e);}finally{clearTimeout(timer);}
    const frameStart=performance.now();await new Promise(requestAnimationFrame);row.nextFrameMs=performance.now()-frameStart;
    rows.push(row);window.viewerBenchmark=rows;
    if(row.blocker||row.constructionError||row.constructionMs+row.layerUpdateMs>800||row.nextFrameMs>500){row.stopped=true;restore();return rows;}
   }
  }
  restore();return rows;
 }
 focusLoaded(){if(!this.viewReady)return;const geometry=[];for(const d of this.data)for(const p of d.points)geometry.push(new this.Point({longitude:p[1],latitude:p[2],z:p[3],spatialReference:{wkid:4326}}));
  if(geometry.length)this.view.goTo({target:geometry,tilt:55},{animate:false}).catch(()=>{});
 }
 basemap(name){if(this.map)this.map.basemap=name==="none"?null:name;}
 async buildingSources(sources) {
  this.buildingConfig=sources;
  return this.buildingManager.load(sources,document.getElementById("buildingSource").value);
 }
}
