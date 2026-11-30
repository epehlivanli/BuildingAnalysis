// Small, dependency-free display/query policies. No scientific transformations.
export function allocateBudget(ids,total,capacity={}){
 const out=Object.fromEntries(ids.map(id=>[id,0]));let remaining=Math.max(0,Math.floor(total));
 while(remaining){const active=ids.filter(id=>out[id]<(capacity[id]??Infinity));if(!active.length)break;
  const share=Math.max(1,Math.floor(remaining/active.length));for(const id of active){const n=Math.min(share,remaining,(capacity[id]??Infinity)-out[id]);out[id]+=n;remaining-=n;if(!remaining)break;}
 }return out;
}
export function extentKey(bbox){return bbox?.map(v=>Number(v.toFixed(6)))||null;}
export class SpatialRequests{
 constructor(limit=16){this.limit=limit;this.cache=new Map();this.version=0;}
 begin(){this.controller?.abort();this.controller=new AbortController();const version=++this.version;return{signal:this.controller.signal,current:()=>version===this.version};}
 async get(key,fetcher,signal){if(this.cache.has(key)){const value=this.cache.get(key);this.cache.delete(key);this.cache.set(key,value);return value;}
  const value=await fetcher(key,signal);if(signal?.aborted)throw Object.assign(new Error('Stale spatial request'),{name:'AbortError'});
  this.cache.set(key,value);if(this.cache.size>this.limit)this.cache.delete(this.cache.keys().next().value);return value;
 }
}
