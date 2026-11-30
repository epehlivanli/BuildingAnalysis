"""Read-only viewer access to configured Phase 3 stores."""
import os
import json
import re
import sys
from time import perf_counter
from functools import lru_cache
from pathlib import Path

import h5py
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
CONFIG_DIR=Path(os.environ.get("BUILDINGANALYSIS_CONFIG_DIR",ROOT/"viewer/configs")).resolve()
DATA_ROOT=Path(os.environ.get("BUILDINGANALYSIS_DATA_ROOT",ROOT/"data/sunny_isles/processed")).resolve()
sys.path.insert(0,str(ROOT/"scripts"))
from validate_processed_data import point_timeseries, row_for_id

def config(name):
    path = DATA_ROOT/"index/catalog.json" if name=="processed_datasets" else CONFIG_DIR/(name+".json")
    if name=="processed_datasets" and not path.exists():return {"datasets":[]}
    return json.loads(path.read_text())

CATALOG={e["dataset_id"]:e for e in config("processed_datasets")["datasets"]}

def clean(value):
    if isinstance(value,dict):return {str(k):clean(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [clean(v) for v in value]
    if isinstance(value,np.ndarray):return clean(value.tolist())
    if isinstance(value,np.generic):return clean(value.item())
    if isinstance(value,bytes):return value.decode()
    if isinstance(value,float) and not np.isfinite(value):return None
    return value

def directory(dataset):
    if dataset not in CATALOG:raise KeyError("Unknown dataset")
    p=(DATA_ROOT/CATALOG[dataset]["directory"]).resolve()
    if not p.is_relative_to(DATA_ROOT):
        raise ValueError("Unapproved processed path")
    return p

@lru_cache(maxsize=8)
def manifest(dataset):
    return json.loads((directory(dataset)/"manifest.json").read_text())

def metadata(dataset):
    m=manifest(dataset)
    return {**CATALOG[dataset],"variants":m["variants"],"original_available":m["original_available"],
            "source_metadata":m["source_metadata"],"status":"provisional_method_a",
            "vertical_reference_status":m["vertical_reference_status"],
            "units":m["units"],"los_sign":m["los_sign"],
            "attributes":["velocity","cumulative","height","thermal","coherence"]}

def bbox_value(text):
    if text is None:return None
    try:b=np.array([float(x) for x in text.split(",")])
    except ValueError:raise ValueError("bbox needs west,south,east,north")
    if len(b)!=4 or not np.isfinite(b).all() or not (-180<=b[0]<b[2]<=180 and -90<=b[1]<b[3]<=90):
        raise ValueError("Invalid geographic bbox")
    return b

def point_id(value):
    if not re.fullmatch(r"[0-9]{1,24}",value):raise ValueError("Invalid point identifier")
    return value

def read_values(dataset,h,rows,attribute,variant):
    if attribute=="height":return h["height"][:][rows]
    if attribute=="thermal":variant="thermal_corrected"  # Existing thermal-response attribute, independent of displacement variant.
    if variant not in manifest(dataset)["variants"]:return np.full(len(rows),np.nan)
    source="source_original" if variant=="original" else "source_thermal"
    with h5py.File(directory(dataset)/"timeseries.h5","r") as ts:
        g=ts[variant];ids=h["point_id"].asstr()[:][rows]
        sorted_ids=g["index_point_ids"].asstr()[:]
        mapped=g["index_rows"][:][np.searchsorted(sorted_ids,ids)]
        order,back=np.unique(mapped,return_inverse=True)
        if attribute=="cumulative":
            return (g["values"][:,-1][order]-g["values"][:,0][order])[back]
        column={"velocity":"velocity","thermal":"thermal_coeff_mm_C","coherence":"coherence"}[attribute]
        return h[source+"/"+column][:][order][back] if column in h[source] else np.full(len(rows),np.nan)

def display_sample(rows,x,y,z,identities,limit):
    """Deterministic XY-grid/elevation-stratum display sample; never edits the store.

    Round-robin ranks within occupied strata favor geographic/elevation coverage,
    rather than population density. This is a display sample, not a statistical estimator.
    """
    if len(rows)<=limit:return rows
    grid=max(1,int(np.ceil(np.sqrt(limit/4))))
    xx,yy,zz=x[rows],y[rows],z[rows]
    gx=np.minimum(grid-1,((xx-xx.min())/max(float(np.ptp(xx)),1e-12)*grid).astype(int))
    gy=np.minimum(grid-1,((yy-yy.min())/max(float(np.ptp(yy)),1e-12)*grid).astype(int))
    band=np.searchsorted(np.quantile(zz,[.25,.5,.75]),zz,side="right")
    cell=(gx*grid+gy)*4+band
    # Stable coordinate hash and exact identity break ties independently of CSV row order.
    score=np.mod(np.sin(xx*12.9898+yy*78.233+zz*.123)*43758.5453,1)
    order=np.lexsort((identities[rows],score,cell))
    starts=np.r_[0,np.flatnonzero(np.diff(cell[order]))+1]
    ranks=np.arange(len(order))-np.repeat(starts,np.diff(np.r_[starts,len(order)]))
    chosen=order[np.lexsort((identities[rows][order],score[order],ranks))[:limit]]
    return np.sort(rows[chosen])

def spatial(dataset, params):
    started=perf_counter()
    mode=params.get("coordinates","corrected")
    if mode not in ("corrected","original"):raise ValueError("Invalid coordinate mode")
    variant=params.get("variant","thermal_corrected")
    if variant not in ("original","thermal_corrected"):raise ValueError("Invalid variant")
    attr=params.get("attribute","velocity")
    if attr not in ("velocity","height","thermal","coherence","cumulative"):raise ValueError("Unknown attribute")
    membership=params.get("membership","all")
    if membership not in ("all","selected","fitted","excluded"):raise ValueError("Invalid membership filter")
    limit=int(params.get("limit",config("viewer")["point_limit_per_dataset"]))
    if not 1<=limit<=config("viewer")["max_point_limit"]:raise ValueError("Invalid limit")
    bbox=bbox_value(params.get("bbox"))
    building=params.get("building")
    with h5py.File(directory(dataset)/"spatial.h5","r") as h:
        x,y=(h[k][:] for k in (("X_geocorr","Y_geocorr") if mode=="corrected" else ("X_original","Y_original")))
        mask=np.isfinite(x)&np.isfinite(y)&np.isfinite(h["height"][:])
        if bbox is not None:
            w,s,e,n=bbox;mask &= (x>=w)&(x<=e)&(y>=s)&(y<=n)
        selected=h["selected_by_building"][:];fitted=h["structural_fit_member"][:]
        if building:
            g=h["memberships"];match=g["building_id"].asstr()[:]==building
            selected=np.zeros(len(x),bool);fitted=selected.copy()
            indices=g["row_index"][:][match]
            selected[indices]=True;fitted[indices[g["fit_member"][:][match]]]=True
            mask &= selected
        if membership=="selected":mask &= selected
        if membership=="fitted":mask &= fitted
        if membership=="excluded":mask &= selected & ~fitted
        rows=np.flatnonzero(mask);available=len(rows)
        rows=display_sample(rows,x,y,h["height"][:],h["point_id"].asstr()[:],limit)
        vals=read_values(dataset,h,rows,attr,variant)
        result={"dataset_id":dataset,"available":available,"displayed":len(rows),"sampled":available>len(rows),
                "variant_available":variant in manifest(dataset)["variants"],"attribute":attr,"attribute_source_variant":"thermal_corrected" if attr=="thermal" else variant,
                "units":{"velocity":"LOS mm/yr (source convention)","cumulative":"LOS mm, last minus first native acquisition",
                         "height":"m, native research elevation","thermal":"LOS mm/°C","coherence":"unitless"}[attr],
                "columns":["point_id","longitude","latitude","height","value","fit_member"],
                "sampling":"spatial-height-strata-v1","backend_query_ms":(perf_counter()-started)*1000,
                "points":list(zip(h["point_id"].asstr()[:][rows],x[rows],y[rows],h["height"][:][rows],vals,fitted[rows]))}
    return clean(result)

def detail(dataset,pid):
    pid=point_id(pid)
    with h5py.File(directory(dataset)/"spatial.h5","r") as h:
        row=row_for_id(h,pid)
        values={k:v[row] for k,v in h.items() if isinstance(v,h5py.Dataset) and k not in ("index_point_ids","index_rows")}
        values["attributes"]={variant:{k:v[row] for k,v in h[group].items()}
                              for variant,group in [("thermal_corrected","source_thermal")] if group in h}
        g=h["memberships"];sel=g["row_index"][:]==row
        values["buildings"]=[{"name":name,"fit_member":bool(fit),"test_duplicate":bool(test)}
                            for name,fit,test in zip(g["building_id"].asstr()[:][sel],g["fit_member"][:][sel],g["test_duplicate_selection"][:][sel])]
        values["dataset_id"]=dataset
        values["dataset_metadata"]=metadata(dataset)
    # original source order can differ, so retrieve its row by the variant ID index.
    if manifest(dataset)["original_available"]:
        with h5py.File(directory(dataset)/"timeseries.h5","r") as t, h5py.File(directory(dataset)/"spatial.h5","r") as h:
            row=row_for_id(t["original"],pid)
            values["attributes"]["original"]={k:v[row] for k,v in h["source_original"].items()}
    return clean(values)

def timeseries(dataset,pid):
    from .science import point_difference
    pid=point_id(pid);directory(dataset)
    observations=point_timeseries(str(directory(dataset)),pid)
    return clean({"dataset_id":dataset,"point_id":pid,
                  "original_available":manifest(dataset)["original_available"],
                  "observations":observations,"removed_displacement":point_difference(dataset,observations),"units":manifest(dataset)["units"],
                  "los_sign":"unresolved"})

def buildings():
    path=DATA_ROOT/"buildings/catalog.json"
    return json.loads(path.read_text()) if path.exists() else {}

def dispatch(path,params):
    from . import science
    if path=="config":return config("viewer")
    if path=="datasets":return [metadata(ds) for ds in CATALOG]
    if path=="regions":return config("viewer")["regions"]
    if path=="buildings":return buildings()
    if path=="building-sources":return config("building_sources")
    parts=path.split("/")
    if len(parts)==3 and parts[0]=="buildings" and parts[2]=="analysis":return science.building_analysis(parts[1],params)
    if len(parts)>=2 and parts[0]=="datasets":
        ds=parts[1];directory(ds)
        if len(parts)==2:return metadata(ds)
        if parts[2:]==["calendar"]:return science.calendar(ds)
        if parts[2:]==["epoch"]:return science.epoch(ds,params)
        if parts[2:]==["components"]:return science.component_values(ds,params)
        if len(parts)==5 and parts[2]=="points" and parts[4]=="science":return science.point_components(ds,point_id(parts[3]))
        if parts[2:]==["points"]:return spatial(ds,params)
        if len(parts) in (4,5) and parts[2]=="points":
            if len(parts)==4:return detail(ds,parts[3])
            if parts[4]=="timeseries":return timeseries(ds,parts[3])
    raise KeyError("Unknown API endpoint")
