import{SpatialRequests}from"./viewer_state.js";
export function nativeCalendar(metadata,ids,variant){
 const days=new Map();for(const id of ids)for(const date of metadata[id]?.variants?.[variant]?.dates||[]){if(!days.has(date))days.set(date,[]);days.get(date).push(id);}
 return [...days].sort(([a],[b])=>a.localeCompare(b)).map(([date,datasets])=>({date,datasets}));
}
export function applyFrame(data,responses){
 const records=new Map(responses.map(r=>[r.dataset_id,new Map(r.point_ids.map((id,i)=>[id,r.values[i]]))]));
 return data.map(d=>({...d,points:d.points.map(p=>[...p.slice(0,4),records.get(d.dataset_id)?.get(p[0])??null,...p.slice(5)])}));
}
export function copySpatial(data){return data.map(d=>({...d,points:d.points.map(p=>p.slice())}));}
const scienceElement=id=>document.getElementById(id);
function option(value,label){return new Option(label,value);}
function plot(id,traces,xlabel,ylabel){
 const target=scienceElement(id);if(!window.Plotly){target.textContent='Plotly unavailable; quantitative source tables remain available.';return;}
 window.Plotly.react(target,traces,{margin:{l:65,r:18,t:traces.length>4?115:48,b:65},xaxis:{title:{text:xlabel,standoff:12},automargin:true},yaxis:{title:{text:ylabel,standoff:10},automargin:true},legend:{orientation:'h',y:1.03,yanchor:'bottom',x:0,font:{size:10}},font:{size:11},uirevision:id},{responsive:true,displaylogo:false});
}
export class ScientificUI{
 constructor({map,api,state,reload,selectPoint}){
  Object.assign(this,{map,api,state,reload,selectPoint});this.frames=new SpatialRequests(16);this.base=[];this.metadata={};this.colorSerial=0;this.summarySerial=0;this.playing=false;this.lastColorKey=null;this.summaryKey=null;
 }
 configure(datasets,config,buildingCatalog={}){
  this.buildingCatalog=buildingCatalog;this.config=config;this.metadata=Object.fromEntries(datasets.map(d=>[d.dataset_id,d]));
  for(const d of datasets)scienceElement('exactDataset').add(option(d.dataset_id,d.dataset_id));
  scienceElement('structuralComponent').onchange=()=>this.chooseComponent(scienceElement('structuralComponent').value);
  scienceElement('structuralModel').onchange=()=>{this.drawSummary();this.chooseComponent(scienceElement('structuralComponent').value);};
  scienceElement('compareComponents').onclick=()=>this.compareComponents();
  scienceElement('saveSnapshot').onclick=()=>this.saveSnapshot();
  scienceElement('exactSearch').onclick=()=>{this.selectPoint(scienceElement('exactDataset').value,scienceElement('exactPoint').value.trim());};
  scienceElement('mode').onchange=()=>{this.stop();document.body.dataset.mode=scienceElement('mode').value;scienceElement('structuralControls').hidden=scienceElement('mode').value!=='structural';scienceElement('analysisPanel').open=scienceElement('mode').value!=='regional';
   if(scienceElement('mode').value==='regional'){scienceElement('membership').value='all';scienceElement('attribute').value='epoch';}
   if(scienceElement('mode').value==='thermal'){scienceElement('attribute').value='thermal';scienceElement('variant').value='combined';scienceElement('variant').dispatchEvent(new Event('change'));}
   if(scienceElement('mode').value==='structural'){scienceElement('membership').value='selected';scienceElement('attribute').value='struct:observed_final_mm';}
   scienceElement('attribute').dispatchEvent(new Event('change'));this.refreshSummary();
  };
  scienceElement('acquisition').onchange=()=>{this.stop();scienceElement('timeline').value=scienceElement('acquisition').selectedIndex;this.lastColorKey=null;this.applyColors();};
  scienceElement('timeline').oninput=()=>{this.stop();scienceElement('acquisition').selectedIndex=+scienceElement('timeline').value;this.lastColorKey=null;this.applyColors();};
  scienceElement('play').onclick=()=>{if(this.playing)this.stop();else{if(scienceElement('attribute').value!=='epoch'){scienceElement('attribute').value='epoch';scienceElement('attribute').dispatchEvent(new Event('change'));}this.playing=true;scienceElement('play').textContent='Pause';this.tick();}};
  scienceElement('analysisMembership').onchange=()=>this.refreshSummary(true);
  scienceElement('analysisComponent').onchange=()=>this.drawSummary();
  scienceElement('analysisPanel').ontoggle=()=>{if(scienceElement('analysisPanel').open)this.refreshSummary();};
 }
 cancelFrames(){this.stop();this.colorSerial++;this.frames.begin();this.lastColorKey=null;}
 setSpatial(data){this.base=data;this.map.set(copySpatial(data));this.lastColorKey=null;this.refreshCalendar();this.applyColors();this.refreshSummary();}
 sourceVariant(){return scienceElement('variant').value==='original'?'original':'thermal_corrected';}
 refreshCalendar(){
  const ids=this.base.filter(d=>d.points.length).map(d=>d.dataset_id),variant=this.sourceVariant(),key=JSON.stringify([ids,variant]);
  if(key===this.calendarKey)return;this.calendarKey=key;this.stop();const previous=scienceElement('acquisition').value;
  this.calendar=nativeCalendar(this.metadata,ids,variant);scienceElement('acquisition').replaceChildren();
  for(const day of this.calendar){const label=day.datasets.map(id=>this.metadata[id].track+' '+id.replace('_outputs2226','')).join(', ');scienceElement('acquisition').add(option(day.date,day.date.slice(0,4)+'-'+day.date.slice(4,6)+'-'+day.date.slice(6)+' · '+label));}
  if(this.calendar.some(d=>d.date===previous))scienceElement('acquisition').value=previous;
  scienceElement('timeline').max=Math.max(0,this.calendar.length-1);scienceElement('timeline').value=Math.max(0,scienceElement('acquisition').selectedIndex);
  for(const id of ['acquisition','timeline','play'])scienceElement(id).disabled=!this.calendar.length;
 }
 async applyColors(){
  const attribute=scienceElement('attribute').value;this.refreshCalendar();
  const key=JSON.stringify([attribute,scienceElement('acquisition').value,this.sourceVariant(),scienceElement('buildingSearch').value,this.base.map(d=>[d.dataset_id,d.points.map(p=>p[0])])]);
  if(key===this.lastColorKey)return;this.lastColorKey=key;const serial=++this.colorSerial,request=this.frames.begin(),start=performance.now();
  if(attribute!=='epoch'&&!attribute.startsWith('struct:')){this.map.set(copySpatial(this.base));scienceElement('legendUnit').textContent=this.base[0]?.units||'Unavailable';scienceElement('temporalNote').textContent='Native calendars only · XYZ remains fixed';return;}
  try{
   let responses=[];
   if(attribute==='epoch'){
    const date=scienceElement('acquisition').value;responses=await Promise.all(this.base.map(d=>{
     const ids=d.points.map(p=>p[0]);if(!ids.length||!this.metadata[d.dataset_id]?.variants?.[this.sourceVariant()]?.dates.includes(date))return{dataset_id:d.dataset_id,point_ids:ids,values:ids.map(()=>null),available:false};
     const q=new URLSearchParams({variant:this.sourceVariant(),date,ids:ids.join(',')});return this.frames.get('datasets/'+d.dataset_id+'/epoch?'+q,this.api,request.signal);
    }));
    if(!request.current()||serial!==this.colorSerial)return;
    scienceElement('temporalNote').textContent=(date||'No acquisitions')+' · '+this.sourceVariant()+' · exact dates; tracks without an acquisition are gray · XYZ fixed'+(scienceElement('variant').value==='combined'?' · compare applies to charts; map uses thermal-corrected':'');
    scienceElement('legendUnit').textContent='LOS mm · native acquisition '+(date||'unavailable');
   }else{
    const building=scienceElement('buildingSearch').value,field=attribute.slice(7);
    responses=await Promise.all(this.base.map(d=>{const ids=d.points.map(p=>p[0]);if(!building||!ids.length)return{dataset_id:d.dataset_id,point_ids:ids,values:ids.map(()=>null),available:false};const q=new URLSearchParams({building,field,ids:ids.join(',')});if(this.summary&&scienceElement('mode').value==='structural'&&!this.structuralDatasets().some(s=>s.dataset_id===d.dataset_id))return{dataset_id:d.dataset_id,point_ids:ids,values:ids.map(()=>null),available:false};return this.frames.get('datasets/'+d.dataset_id+'/components?'+q,this.api,request.signal);}));
    if(!request.current()||serial!==this.colorSerial)return;
    const label=this.componentDefinitions().find(c=>c.field===field)?.name||'Archived component';scienceElement('legendUnit').textContent=label+' [LOS mm]';
    scienceElement('temporalNote').textContent='Archived fitted-point end values only · excluded/unavailable points gray · end dates: '+responses.filter(r=>r.available).map(r=>r.dataset_id.replace('_outputs2226','')+' '+r.end_date).join('; ');
    if(!responses.some(r=>r.available)&&building)scienceElement('temporalNote').textContent+=' · component unavailable for visible tracks; missing archive or no independent east/tilt estimate';
    if(!building)scienceElement('temporalNote').textContent='Choose an existing building for archived structural component maps.';
   }
   if(!request.current()||serial!==this.colorSerial)return;
   this.map.set(applyFrame(this.base,responses));window.scienceMetrics={...(window.scienceMetrics||{}),frameMs:performance.now()-start,renderedPoints:this.map.data.reduce((n,d)=>n+d.points.length,0),attribute};
  }catch(e){if(request.current()&&e.name!=='AbortError'){scienceElement('temporalNote').textContent='Color data unavailable · '+e.message;this.lastColorKey=null;this.stop();}}
 }
 stop(){this.playing=false;clearTimeout(this.timer);if(scienceElement('play'))scienceElement('play').textContent='Play';}
 async tick(){
  if(!this.playing||!this.calendar?.length)return;const start=performance.now();await this.applyColors();if(!this.playing)return;
  const elapsed=performance.now()-start;if(elapsed>(this.config.playback_overload_ms||1800)){this.stop();scienceElement('temporalNote').textContent+=' · playback paused: frame overloaded';return;}
  this.timer=setTimeout(()=>{if(!this.playing)return;const next=(scienceElement('acquisition').selectedIndex+1)%this.calendar.length;scienceElement('acquisition').selectedIndex=next;scienceElement('timeline').value=next;this.lastColorKey=null;this.tick();},Math.max(200,(this.config.playback_interval_ms||1200)-elapsed));
 }
 async refreshSummary(force=false){
  const building=scienceElement('buildingSearch').value,mode=scienceElement('mode').value;
  if(mode==='regional'&&!scienceElement('analysisPanel').open)return;
  if(!building){
   if(this.summary||this.summaryKey){this.summarySerial++;this.summaryAbort?.abort();this.summary=null;this.summaryKey=null;for(const id of ['analysisCounts','analysisParameters'])scienceElement(id).replaceChildren();for(const id of ['analysisMean','analysisHeight','analysisDistribution','analysisTemperature']){if(window.Plotly)window.Plotly.purge(scienceElement(id));scienceElement(id).replaceChildren();}scienceElement('analysisProvenance').textContent='';}
   if(scienceElement('structuralComponent')){scienceElement('structuralComponent').replaceChildren();scienceElement('structuralReference').textContent='Choose a building with archived model results.';scienceElement('componentStatistics').replaceChildren();scienceElement('compareComponents').disabled=true;}
   scienceElement('analysisStatus').textContent='Choose an existing building. Analysis uses complete eligible membership, never the map sample.';return;
  }
  const candidates=this.buildingCatalog?.[building]?.map(d=>d.dataset_id)||this.base.map(d=>d.dataset_id);
  const ids=candidates.filter(id=>this.metadata[id]?.track==='ASC'?scienceElement('asc').checked:scienceElement('desc').checked),kind=scienceElement('analysisMembership').value,key=JSON.stringify([building,ids,kind]);
  if(key===this.summaryKey&&!force){this.drawCounts();this.drawSummary();return;}this.summaryKey=key;const serial=++this.summarySerial;this.summaryAbort?.abort();this.summaryAbort=new AbortController();scienceElement('analysisStatus').textContent='Loading complete-population analysis…';
  try{const start=performance.now(),q=new URLSearchParams({datasets:ids.join(','),membership:kind});const result=await this.api('buildings/'+encodeURIComponent(building)+'/analysis?'+q,this.summaryAbort.signal);if(serial!==this.summarySerial)return;this.summary=result;this.drawCounts();this.drawSummary();scienceElement('analysisStatus').textContent=building+' · complete analysis population '+result.analysis_total+' · '+Math.round(performance.now()-start)+' ms. No model refitting.';window.scienceMetrics={...(window.scienceMetrics||{}),buildingSummaryMs:performance.now()-start,analysisPopulation:result.analysis_total};}
  catch(e){if(serial===this.summarySerial&&e.name!=='AbortError'){scienceElement('analysisStatus').textContent=e.message;this.summaryKey=null;}}
 }
 drawCounts(){
  if(!this.summary)return;scienceElement('analysisCounts').replaceChildren();
  const table=document.createElement('table');const heading=document.createElement('tr');for(const value of ['Track / dataset','Selected','Fit','Excluded','Analysis','Map submitted']){const th=document.createElement('th');th.textContent=value;heading.append(th);}table.append(heading);
  for(const ds of this.summary.datasets){const row=document.createElement('tr');const n=this.map.data.find(d=>d.dataset_id===ds.dataset_id)?.points.length||0;for(const value of [ds.dataset_id.replace('_outputs2226',''),ds.counts.selected,ds.counts.fitted,ds.counts.excluded,ds.analysis_population,n]){const td=document.createElement('td');td.textContent=value;row.append(td);}table.append(row);} scienceElement('analysisCounts').append(table);
 }
 drawSummary(){
  if(!this.summary)return;this.syncStructuralControls();const thermal=scienceElement('mode').value==='thermal',old=scienceElement('analysisComponent').value;
  const fields=new Map();for(const ds of this.structuralDatasets())for(const [key,spec]of Object.entries(ds.component_fields))if(spec.available)fields.set(key,spec.label);
  scienceElement('analysisComponent').replaceChildren(option('cumulative','Stored last − first LOS (all eligible points)'));
  for(const[key,label]of fields)if(key!=='prediction_final_mm')scienceElement('analysisComponent').add(option(key,label));if(fields.has(old))scienceElement('analysisComponent').value=old;else if(scienceElement('mode').value==='structural'&&fields.has('observed_final_mm'))scienceElement('analysisComponent').value='observed_final_mm';
  const component=scienceElement('analysisComponent').value,mean=[],height=[],distribution=[],temperatures=[],details=[];scienceElement('analysisParameters').replaceChildren();
  for(const ds of this.structuralDatasets()){
   const parameterTable=document.createElement('table');const caption=document.createElement('caption');caption.textContent=ds.dataset_id+' · archived model '+(ds.model.model||'unavailable');parameterTable.append(caption);
   const addRow=(name,value,unit)=>{const row=document.createElement('tr');for(const text of [name,String(value),unit]){const cell=document.createElement('td');cell.textContent=text;row.append(cell);}parameterTable.append(row);};
   for(const [key,value]of Object.entries(ds.model.parameters||{}))addRow(key,value,ds.parameter_metadata?.[key]?.units_or_status||'Raw archive; unit undeclared');
   if(ds.model.rmse_mm!==undefined)addRow('model RMSE',ds.model.rmse_mm,'LOS mm (source fit quality)');
   for(const [key,values]of Object.entries(ds.fit_quality||{}))addRow(key,values.join(', '),'Archived track summary');
   scienceElement('analysisParameters').append(parameterTable);
   const tag=ds.track+' '+ds.dataset_id.replace('_outputs2226',''),p=ds.point_data;
   for(const [variant,series]of Object.entries(ds.observed_means))mean.push({x:series.dates.map(formatDate),y:series.values,name:ds.track+' stored '+(variant==='original'?'original':'thermal'),meta:ds.dataset_id,mode:'lines',hovertemplate:'%{x}<br>%{y} LOS mm<extra>%{fullData.name}</extra>'});
   const archived=ds.archived_mean_components;if(!thermal&&archived)for(const [field,values]of Object.entries(archived)){if(field==='date'||!Array.isArray(values)||(field==='ew_mm'&&!ds.model.joint))continue;mean.push({x:archived.date,y:values,name:ds.track+' fitted '+({observed_mm:'observed',prediction_mm:'modeled',uniform_mm:'uniform',height_mm:'height',ew_mm:'E/tilt',residual_mm:'residual'}[field]||field),meta:ds.dataset_id,mode:'lines',visible:field==='prediction_mm'||field==='observed_mm'?true:'legendonly'});}
   const predictor=ds.thermal_archives?.temperature;if(thermal&&predictor){temperatures.push({x:predictor.dates.map(formatDate),y:predictor.temperature_C,name:ds.track+' archived temperature',mode:'lines'});temperatures.push({x:predictor.dates.map(formatDate),y:predictor.temperature_anomaly_C,name:ds.track+' archived anomaly',mode:'lines',visible:'legendonly'});}
   const attr=p.attributes.thermal_corrected,values=thermal?attr?.thermal_coeff_mm_C:component==='cumulative'?p.attributes[this.sourceVariant()]?.cumulative_mm:p.archived_end_values[component];
   height.push({x:p.height,y:values||p.height.map(()=>null),customdata:p.point_id,type:'scatter',mode:'markers',marker:{size:4},name:tag,hovertemplate:'height %{x} m<br>%{y}<br>ID %{customdata}<extra>%{fullData.name}</extra>'});
   const residual=thermal?attr?.thermal_coeff_mm_C:p.archived_end_values.residual_final_mm;
   if(residual)distribution.push({x:residual.filter(v=>v!==null),type:'histogram',opacity:.55,name:tag});
   details.push({dataset:ds.dataset_id,native_acquisitions:Object.fromEntries(Object.entries(ds.native_dates).map(([v,dates])=>[v,{count:dates.length,first:dates[0],last:dates.at(-1)}])),model:ds.model,parameter_metadata:ds.parameter_metadata,fit_quality:ds.fit_quality,provenance:ds.provenance,component_fields:ds.component_fields,archived_mean_population:ds.archived_mean_population,archived_mean_reference:ds.archived_mean_reference,mean_aggregation:Object.fromEntries(Object.entries(ds.observed_means).map(([variant,series])=>[variant,{population_size:series.population_size,method:series.aggregation,minimum_finite_points:Math.min(...series.finite_counts),maximum_finite_points:Math.max(...series.finite_counts)}])),pairing:ds.pairing,thermal_summary:ds.thermal_summary,thermal_archives:ds.thermal_archives});
  }
  scienceElement('analysisProvenance').textContent=JSON.stringify(details,null,2);
  scienceElement('analysisComponent').disabled=thermal;scienceElement('analysisTemperature').hidden=!thermal; if(thermal){plot('analysisTemperature',temperatures,'Native acquisition','Archived predictor (°C)');if(!temperatures.length)scienceElement('analysisTemperature').textContent='Archived temperature predictor unavailable; not regenerated.';}
  scienceElement('analysisLimitations').textContent='Archived mean charts retain their original fitted population, independently of the descriptive analysis filter. Archived end values are not acquisition-dependent. Point-specific modeled time series, additional tilt/rates and temperature histories are unavailable unless archived. East/tilt terms in single-track models are not independently estimated. Distortion/Differential Settlement denotes residual LOS, not independently measured differential settlement. Thermal response is not a material CTE.';
  plot('analysisMean',mean,'Native acquisition','LOS mm · population/source labeled');plot('analysisHeight',height,'Calculated research elevation (m)',thermal?'Source LOS thermal response (mm/°C)':component==='cumulative'?'Last − first LOS (mm)':'Archived end value (LOS mm)');plot('analysisDistribution',distribution,thermal?'Source LOS thermal response (mm/°C)':'Archived residual end value (LOS mm)','Point count');
 }
 structuralDatasets(){
  const datasets=this.summary?.datasets||[],key=scienceElement('structuralModel')?.value;
  return scienceElement('mode')?.value==='structural'&&key&&datasets.some(d=>d.decomposition?.model_key===key)?datasets.filter(d=>d.decomposition?.model_key===key):datasets;
 }
 componentDefinitions(){const all=new Map();for(const ds of this.structuralDatasets())for(const c of ds.decomposition?.components||[])if(!all.has(c.field))all.set(c.field,c);return [...all.values()];}
 componentLimits(attribute){const field=attribute.replace('struct:','');return ['ew_final_mm','residual_final_mm'].includes(field)?[-20,20]:[-30,30];}
 chooseComponent(field,defaults=true){
  if(!field)return;scienceElement('structuralComponent').value=field;scienceElement('attribute').value='struct:'+field;
  if(defaults){const [min,max]=this.componentLimits(field);scienceElement('cmin').value=min;scienceElement('cmax').value=max;this.map.style({min,max});scienceElement('legendMin').textContent=min;scienceElement('legendMax').textContent=max;}
  this.lastColorKey=null;return this.applyColors();
 }
 syncStructuralControls(){
  if(scienceElement('mode').value!=='structural')return;
  const selector=scienceElement('structuralModel'),old=selector.value,models=new Map();
  for(const ds of this.summary.datasets)if(ds.decomposition)models.set(ds.decomposition.model_key,ds.decomposition.model_type+' · '+ds.model.model+' · '+ds.track);
  selector.replaceChildren();for(const [key,label]of models)selector.add(option(key,label));if(models.has(old))selector.value=old;selector.parentElement.hidden=models.size<2;
  const definitions=this.componentDefinitions(),control=scienceElement('structuralComponent'),attribute=scienceElement('attribute'),wasStructural=attribute.value.startsWith('struct:'),previous=attribute.value.slice(7);
  control.replaceChildren();scienceElement('structuralOptions').replaceChildren();for(const c of definitions){control.add(option(c.field,c.name));scienceElement('structuralOptions').append(option('struct:'+c.field,c.name));}
  const field=definitions.some(c=>c.field===previous)?previous:definitions[0]?.field;
  control.value=field||'';if(field&&wasStructural){attribute.value='struct:'+field;if(field!==previous)this.chooseComponent(field);}
  const datasets=this.structuralDatasets();scienceElement('structuralReference').textContent=datasets.map(d=>d.track+' · '+d.decomposition.model_type+' · '+d.decomposition.reference_start+' to '+d.decomposition.reference_end).join('; ');
  scienceElement('compareComponents').disabled=!field||!datasets.every(d=>d.decomposition.closure.passes);
  const box=scienceElement('componentStatistics');box.replaceChildren();
  for(const ds of datasets){const table=document.createElement('table'),caption=document.createElement('caption');caption.textContent=ds.track+' · complete fitted population '+ds.decomposition.fitted_rows+' · source interval above';table.append(caption);
   for(const c of ds.decomposition.components){const stat=ds.decomposition.statistics[c.field],row=document.createElement('tr');for(const text of [c.name,(c.field==='uniform_final_mm'?'Signed median: ':'Max |.|: ')+(stat.annotation_value_cm===null?'unavailable':stat.annotation_value_cm.toFixed(2)+' cm')]){const cell=document.createElement('td');cell.textContent=text;row.append(cell);}table.append(row);}
   const gradient=ds.decomposition.height_coefficient;if(gradient){const note=document.createElement('caption');note.textContent='Height coefficient gU × track duration: '+gradient.value_mm_per_m.toFixed(3)+' mm/m; model coefficient, not LOS map value';table.append(note);}box.append(table);
  }
 }
 async compareComponents(){
  if(this.capturing)return;this.capturing=true;this.cancelFrames();const button=scienceElement('compareComponents');
  const view=this.map.view,building=scienceElement('buildingSearch').value,definitions=this.componentDefinitions(),datasets=this.structuralDatasets();
  const previous={attribute:scienceElement('attribute').value,min:this.map.min,max:this.map.max,legend:scienceElement('legendUnit').textContent,data:copySpatial(this.map.data),component:scienceElement('structuralComponent').value};
  const inputs=[...document.querySelectorAll('input,select,button')],disabled=inputs.map(el=>el.disabled);inputs.forEach(el=>el.disabled=true);
  const pointer=view?.container?.style.pointerEvents;const identities=JSON.stringify(this.base.map(d=>[d.dataset_id,d.points.map(p=>p.slice(0,4))]));let camera;
  try{
   if(!view||!this.map.viewReady||!building||!definitions.length||!datasets.every(d=>d.decomposition.closure.passes))throw Error('A live scene, selected model and verified archived closure are required');
   camera=view.camera.clone();view.container.style.pointerEvents='none';
   const canvas=document.createElement('canvas');canvas.width=640*definitions.length;canvas.height=850;const ctx=canvas.getContext('2d');ctx.fillStyle='white';ctx.fillRect(0,0,canvas.width,850);const captures=[];
   const idle=async()=>{const start=performance.now();let quiet=0;while(quiet<3){await new Promise(r=>requestAnimationFrame(r));quiet=view.updating?0:quiet+1;if(performance.now()-start>20000)throw Error('Scene did not become idle; comparison not saved');}};
   for(let i=0;i<definitions.length;i++){
    const c=definitions[i];await this.chooseComponent(c.field);await idle();
    if(JSON.stringify(this.base.map(d=>[d.dataset_id,d.points.map(p=>p.slice(0,4))]))!==identities||JSON.stringify(view.camera.toJSON())!==JSON.stringify(camera.toJSON()))throw Error('Scene context changed; comparison canceled');
    const shot=await view.takeScreenshot({width:550,height:520,format:'png'}),image=new Image();await new Promise((resolve,reject)=>{image.onload=resolve;image.onerror=reject;image.src=shot.dataUrl;});const x=i*640;
    ctx.fillStyle='#122d3a';ctx.font='bold 18px sans-serif';const title=c.name==='Distortion/Differential Settlement'?['Distortion/','Differential Settlement']:[c.name];title.forEach((line,j)=>ctx.fillText(line,x+12,28+j*22));ctx.font='12px sans-serif';
    datasets.forEach((d,j)=>{const stat=d.decomposition.statistics[c.field];ctx.fillText(d.track+' '+(c.field==='uniform_final_mm'?'median: ':'max |.|: ')+(stat?.annotation_value_cm?.toFixed(2)??'unavailable')+' cm · fit '+d.decomposition.fitted_rows,x+12,78+j*18);});if(c.field==='height_final_mm')ctx.fillText(datasets.map(d=>d.track+' gU × duration: '+(d.decomposition.height_coefficient?.value_mm_per_m?.toFixed(3)??'unavailable')+' mm/m').join(' · '),x+12,117);ctx.drawImage(image,x+8,130,550,520);
    for(let j=0;j<256;j++){ctx.fillStyle=this.map.color(this.map.max-(this.map.max-this.map.min)*j/255);ctx.fillRect(x+570,130+j*2,18,3);}ctx.fillStyle='#122d3a';ctx.font='12px sans-serif';ctx.fillText(String(this.map.max),x+592,141);ctx.fillText(String(this.map.min),x+592,642);ctx.fillText('LOS mm',x+567,674);
    datasets.forEach((d,j)=>ctx.fillText(d.track+' '+d.decomposition.reference_start+' to '+d.decomposition.reference_end,x+12,704+j*18));
    captures.push({field:c.field,limits:[this.map.min,this.map.max],camera:view.camera.toJSON(),identities_unchanged:true,submitted:this.map.data.reduce((n,d)=>n+d.points.length,0)});
   }
   ctx.fillStyle='#122d3a';ctx.font='13px sans-serif';ctx.fillText('Map submitted: '+this.map.data.reduce((n,d)=>n+d.points.length,0)+' · '+datasets.map(d=>d.track+' selected '+d.counts.selected+' / fitted '+d.counts.fitted+' / excluded '+d.counts.excluded).join(' · '),12,744);ctx.fillText(building+' · same camera / XYZ / sampled IDs / building source across panels · full-population annotations',12,768);ctx.fillText('Provisional Method A · research Z vs mesh vertical datum unresolved · physical LOS sign unresolved · named mesh identity unverified',12,792);ctx.fillText('Distortion/Differential Settlement = residual LOS; not independently measured differential settlement. Basemap/building attribution: '+(document.querySelector('.esri-attribution__sources')?.textContent||Array.from(view.map?.allLayers||[]).map(l=>l.copyright||'').filter(Boolean).join('; ')||'Configured scene/basemap providers; verify required credits'),12,816);
   const blob=await new Promise(r=>canvas.toBlob(r,'image/png')),response=await fetch('/api/snapshot/components-'+encodeURIComponent(building),{method:'POST',headers:{'Content-Type':'image/png'},body:blob}),result=await response.json();if(!response.ok)throw Error(result.error||response.status);
   window.componentComparison={building,captures,path:result.path,complete_statistics:datasets.map(d=>({dataset:d.dataset_id,decomposition:d.decomposition})),rendering_limit:1000};scienceElement('status').textContent='Saved sequential live component comparison: '+result.path;
  }catch(e){scienceElement('status').textContent='Comparison unavailable · '+e.message;}
  finally{if(view?.container)view.container.style.pointerEvents=pointer||'';inputs.forEach((el,i)=>el.disabled=disabled[i]);this.capturing=false;scienceElement('attribute').value=previous.attribute;scienceElement('structuralComponent').value=previous.component;scienceElement('cmin').value=previous.min;scienceElement('cmax').value=previous.max;scienceElement('legendMin').textContent=previous.min;scienceElement('legendMax').textContent=previous.max;scienceElement('legendUnit').textContent=previous.legend;this.map.style({min:previous.min,max:previous.max});this.map.set(previous.data);this.lastColorKey=null;button.disabled=!this.structuralDatasets().every(d=>d.decomposition?.closure.passes)||!definitions.length;}
 }
 async saveSnapshot(){
  if(this.capturing)return;this.capturing=true;
  const button=scienceElement('saveSnapshot');button.disabled=true;this.cancelFrames();
  try{
   await this.applyColors();
   if(!this.map.viewReady)throw Error('A live SceneView is required for a captured scene');
   const canvas=document.createElement('canvas');canvas.width=2000;canvas.height=1220;const ctx=canvas.getContext('2d');ctx.fillStyle='#f4f7f9';ctx.fillRect(0,0,2000,1220);
   ctx.fillStyle='#112c3b';ctx.font='bold 23px sans-serif';ctx.fillText('3D InSAR Explorer · '+scienceElement('mode').selectedOptions[0].text,20,35);
   ctx.font='14px sans-serif';ctx.fillText((scienceElement('buildingSearch').value||scienceElement('region').value)+' · '+scienceElement('counts').textContent,20,60);
   ctx.fillText(scienceElement('temporalNote').textContent.slice(0,185),20,83);
   const draw=async(url,x,y,w,h)=>{const image=new Image();await new Promise((resolve,reject)=>{image.onload=resolve;image.onerror=reject;image.src=url;});ctx.drawImage(image,x,y,w,h);};
   const screenshot=await this.map.view.takeScreenshot({width:1280,height:1000,format:'png'});await draw(screenshot.dataUrl,15,105,1280,1000);
   const thermal=scienceElement('mode').value==='thermal',structural=scienceElement('mode').value==='structural';
   const charts=thermal?['analysisHeight','analysisDistribution']:structural?['analysisMean','analysisHeight']:['chart'];
   for(let i=0;i<charts.length;i++){const element=scienceElement(charts[i]);if(window.Plotly&&element?.data?.length){const image=await window.Plotly.toImage(element,{format:'png',width:680,height:480});await draw(image,1310,105+i*510,680,480);}}
   ctx.font='14px sans-serif';ctx.fillText('Captured live SDK scene and Plotly panels · map: '+scienceElement('legendUnit').textContent,20,1130);
   ctx.fillText('Provisional Method A · height = dem_error - dem · LOS sign / vertical-datum compatibility unresolved · mesh identity unverified',20,1160);
   ctx.fillText('Basemap/building attribution: '+(document.querySelector('.esri-attribution__sources')?.textContent||Array.from(this.map.view.map?.allLayers||[]).map(l=>l.copyright||'').filter(Boolean).join('; ')||'Verify configured provider credits'),20,1190,1960);
   for(let j=0;j<256;j++){ctx.fillStyle=this.map.color(this.map.min+(this.map.max-this.map.min)*j/255);ctx.fillRect(1360+j*2,20,3,10);}
   ctx.fillStyle='#112c3b';ctx.font='13px sans-serif';ctx.fillText(String(this.map.min),1360,48);ctx.fillText(String(this.map.max),1870,48);ctx.fillText('Map color limits · source units',1360,69);
   const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));const mode=scienceElement('mode').value;
   const response=await fetch('/api/snapshot/'+mode,{method:'POST',headers:{'Content-Type':'image/png'},body:blob});const result=await response.json();if(!response.ok)throw Error(result.error||response.status);
   scienceElement('status').textContent='Saved live-scene/Plotly capture: '+result.path;
  }catch(e){scienceElement('status').textContent='Capture unavailable · '+e.message;}finally{button.disabled=false;this.capturing=false;}
 }

 async pointInfo(detail,observations){
  detail={...detail,dataset_id:detail.dataset_id||detail.dataset_metadata?.dataset_id};
  const token=(this.pointToken||0)+1;this.pointToken=token;scienceElement('exactDataset').value=detail.dataset_id;scienceElement('exactPoint').value=detail.point_id;
  try{const result=await this.api('datasets/'+detail.dataset_id+'/points/'+detail.point_id+'/science');if(token!==this.pointToken)return;
   const box=document.createElement('details');box.open=true;const label=document.createElement('summary');label.textContent='Archived structural end values / thermal coverage';box.append(label);
   const note=document.createElement('p');note.textContent='Variants: '+Object.keys(observations.observations).join(', ')+'. '+(observations.removed_displacement?.available?'Matched removed-displacement comparison available.':observations.removed_displacement?.reason||'')+' Per-point modeled component time series are not archived.';box.append(note);
   for(const record of result.records){const title=document.createElement('p');title.textContent=record.building+' · '+record.status+' · end '+(record.end_date||'unavailable');box.append(title);const table=document.createElement('table');for(const[key,value]of Object.entries(record.end_values)){const row=document.createElement('tr');for(const text of [record.fields[key]?.label||key,String(value)+' LOS mm'+(record.fields[key]?.available?'':' (archived value; term not estimated)')]){const cell=document.createElement('td');cell.textContent=text;row.append(cell);}table.append(row);}box.append(table);const source=document.createElement('small');source.textContent=record.source||'No archived model source';box.append(source);}
   const parameters=result.thermal?.parameters;if(parameters){const thermalBox=document.createElement('details'),title=document.createElement('summary'),body=document.createElement('pre');title.textContent=parameters.available?'Verified archive association · thermal fit parameters':'Thermal parameter availability';body.textContent=JSON.stringify(parameters,null,2);thermalBox.append(title,body);box.append(thermalBox);}
   if(!result.records.length){const unavailable=document.createElement('p');unavailable.textContent='No existing building structural association. Thermal coefficient is available only when supplied by the source.';box.append(unavailable);} scienceElement('pointInfo').append(box);
  }catch(e){if(token===this.pointToken){const p=document.createElement('p');p.textContent='Additional archive data unavailable: '+e.message;scienceElement('pointInfo').append(p);}}
 }
}
function formatDate(d){return /^\d{8}$/.test(d)?d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6):d;}
