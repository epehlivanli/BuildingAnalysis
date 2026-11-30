let current=null,mode="thermal_corrected",chartObserver=null;
let plotlyLoading=null;
export function chartMode(value){mode=value;if(current)draw(current);}
export function draw(data){
 chartObserver?.disconnect();current=data;
 const target=document.getElementById("chart");
 const observations={...data.observations};
 if(mode==="combined"&&data.removed_displacement?.available)observations["removed displacement (original − corrected)"]=data.removed_displacement;
 const available=Object.keys(observations);
 const wanted=mode==="combined"?available:available.filter(v=>v===mode);
 document.getElementById("chartTitle").textContent=data.dataset_id+" · Point "+data.point_id;
 document.getElementById("chartNote").textContent=(!data.original_available?"Original observations unavailable. ":"")+"LOS source units (mm convention); physical sign unresolved. Native dates; no interpolation. Scroll to zoom.";
 if(window.Plotly){
  window.Plotly.newPlot(target,wanted.map((v,i)=>({x:observations[v].dates.map(d=>d.slice(0,4)+"-"+d.slice(4,6)+"-"+d.slice(6)),y:observations[v].values,mode:"markers",marker:{size:4,color:v==="original"?"#a64d21":v.startsWith("removed")?"#7b459c":"#146e9b"},name:v})),{margin:{l:52,r:15,t:6,b:30},yaxis:{title:"LOS (source mm)"},xaxis:{type:"date"},legend:{orientation:"h"},uirevision:data.dataset_id+":"+data.point_id},{responsive:true,displaylogo:false});
  return;
 }
 target.replaceChildren();const canvas=document.createElement("canvas");target.append(canvas);
 const ctx=canvas.getContext("2d");let zoom=1,center=.5;
 const series=wanted.map(v=>({name:v,color:v==="original"?"#a64d21":v.startsWith("removed")?"#7b459c":"#146e9b",dates:observations[v].dates,values:observations[v].values}));
 function paint(){
  const w=target.clientWidth,h=target.clientHeight;canvas.width=w*devicePixelRatio;canvas.height=h*devicePixelRatio;ctx.setTransform(devicePixelRatio,0,0,devicePixelRatio,0,0);ctx.clearRect(0,0,w,h);
  const vals=series.flatMap(s=>s.values.filter(v=>v!==null));if(!vals.length){ctx.fillText("No observations for this variant",40,50);return;}
  const allDates=series.flatMap(s=>s.dates.map(dateValue));let lo=Math.min(...allDates),hi=Math.max(...allDates);
  const span=(hi-lo)/zoom,mid=lo+center*(hi-lo);lo=mid-span/2;hi=mid+span/2;
  let min=Math.min(...vals),max=Math.max(...vals);if(min===max){min-=1;max+=1;}const pad=(max-min)*.08;min-=pad;max+=pad;
  const px=t=>45+(w-65)*(t-lo)/(hi-lo),py=v=>h-28-(h-43)*(v-min)/(max-min);
  ctx.font="10px sans-serif";ctx.fillStyle="#526777";
  for(let j=0;j<4;j++){const v=min+(max-min)*j/3,y=py(v);ctx.strokeStyle="#e1e9ed";ctx.beginPath();ctx.moveTo(43,y);ctx.lineTo(w-12,y);ctx.stroke();ctx.fillText(v.toFixed(1),4,y+3);}
  ctx.fillText("LOS (source mm)",48,12);
  ctx.fillText(new Date(lo).toISOString().slice(0,10),45,h-8);ctx.fillText(new Date(hi).toISOString().slice(0,10),w-85,h-8);
  canvas._picks=[];
  series.forEach((s,k)=>{ctx.fillStyle=s.color;ctx.fillText(s.name,180+k*135,12);
   s.values.forEach((v,j)=>{if(v===null)return;const x=px(dateValue(s.dates[j])),y=py(v);if(x<45||x>w-12)return;ctx.beginPath();ctx.arc(x,y,2.5,0,Math.PI*2);ctx.fill();canvas._picks.push({x,y,text:s.name+" · "+s.dates[j]+" · "+v});});
  });
 }
 canvas.addEventListener("wheel",e=>{e.preventDefault();zoom=Math.max(1,Math.min(20,zoom*Math.exp(-e.deltaY*.002)));paint();},{passive:false});
 canvas.addEventListener("mousemove",e=>{const r=canvas.getBoundingClientRect();const p=canvas._picks?.find(p=>Math.hypot(p.x-e.clientX+r.left,p.y-e.clientY+r.top)<7);canvas.title=p?.text||"Scroll to zoom; double click resets";});
 canvas.ondblclick=()=>{zoom=1;center=.5;paint();};
 chartObserver=new ResizeObserver(paint);chartObserver.observe(target);paint();
}
function dateValue(d){return Date.UTC(+d.slice(0,4),+d.slice(4,6)-1,+d.slice(6,8));}
// Plotly UMD must finish before the ArcGIS AMD loader is introduced.
// Concurrent script injection can register Plotly with Dojo's anonymous define queue.
export function loadPlotly(){
 if(window.localPreviewApi||window.Plotly)return Promise.resolve();
 if(plotlyLoading)return plotlyLoading;
 plotlyLoading=new Promise(resolve=>{const s=document.createElement("script");s.src="https://cdn.plot.ly/plotly-2.35.2.min.js";
  s.onload=()=>{if(current)draw(current);resolve();};s.onerror=()=>resolve();document.head.append(s);
 });
 return plotlyLoading;
}
