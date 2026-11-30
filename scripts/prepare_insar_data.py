"""Prepare local HDF5 stores from configured native scientific inputs."""
import argparse
from contextlib import nullcontext
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import resource
import shutil
import tempfile
import time

import h5py
import numpy as np
import pandas as pd

from correct_geolocation import (association_flags, correct, correction_evidence, grid_shape,
                                 radar_indices, research_policy)
import inspect_inputs
from inspect_inputs import ROOT, dates, fp, infer_geometry, output_path
INPUT_ROOT = ROOT
CONFIG = ROOT / "examples/datasets.json"
GEO_CONFIG = ROOT / "viewer/configs/geolocation.json"
from validate_geolocation import compare_optional_angles, read_json

VERSION = "phase3-hdf5-v1"
TEXT = h5py.string_dtype("utf-8")
CHUNK = 4096


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def atomic_json(path, value):
    path = output_path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
        json.dump(value,f,indent=2,allow_nan=False)
        f.write("\n")
    os.replace(tmp,path)


def baseline_paths(d):
    pair = d["active_csv_pair"]
    return [INPUT_ROOT/p for p in [pair["thermal_corrected"],d["geometry"],d["stack"],
            *[p for p in pair["final_metadata"].values() if p],
            *([d["sarvey_ts"]] if d["sarvey_ts"] else [])]]


def dependencies(d):
    paths = baseline_paths(d)
    if d["active_csv_pair"]["original"]:
        paths.append(INPUT_ROOT/d["active_csv_pair"]["original"])
    paths += [INPUT_ROOT/s["selection"] for s in d["building_selections"]]
    paths += [INPUT_ROOT/p for p in d["selection_manifests"]]
    for r in d["structural_results"]:
        paths += [INPUT_ROOT/r["path"]/f for f in r["files"] if f.endswith((".csv",".json"))
                  and (not any(t in f for t in ("_ASC","_DESC")) or "_"+d["track"] in f)]
    return sorted(set(paths))


def fingerprint(d, cfg, limit=None):
    source = [fp(p) for p in dependencies(d)]
    code = {p:hashlib.sha256(output_path("scripts/"+p).read_bytes()).hexdigest()
            for p in ("prepare_insar_data.py","correct_geolocation.py")}
    payload = {"dataset":d,"source":source,"settings":{k:v for k,v in cfg.items() if k!="research_approvals"},
               "approval":cfg["research_approvals"][d["dataset_id"]]["regional_method_a"],
               "code":code,"limit":limit,"version":VERSION}
    return digest(payload),source


def authorize(active):
    cfg = read_json(GEO_CONFIG)
    for d in active:
        if not d.get("method_a_approval"):
            raise ValueError("Dataset requires an explicit provisional Method A adoption reference")
        inputs = [fp(p) for p in baseline_paths(d)]
        approval = {
            "baseline_inputs":inputs,"baseline_verified":False,
            "baseline_evidence":"Per-point native grid check required; Phase 3 researcher-authorized candidate native CSV baseline",
            "horizontal_crs_evidence":"Configured geographic WGS84 inputs; provisional visualization only",
            "horizontal_crs_status":"inferred",
            "residual":{"column":"dem_error","sign":1,"units":"m","convention":"delta_h = dem_error",
                        "verified":False,"common_vertical_reference":None,
                        "evidence":"Researcher adopts Method A provisionally for regional visualization",
                        "researcher_approval_reference":d["method_a_approval"]}
        }
        cfg["research_approvals"].setdefault(d["dataset_id"],{})["regional_method_a"] = approval
    return cfg


def put(group, name, values):
    values = np.asarray(values)
    if values.dtype.kind in "OUS":
        return group.create_dataset(name,data=values.astype(str).astype(object),dtype=TEXT)
    return group.create_dataset(name,data=values,compression="lzf" if values.size else None)


def append(group, name, values):
    a = np.asarray(values)
    is_text = a.dtype.kind in "OUS"
    if name not in group:
        shape = (0,)+a.shape[1:]
        chunks = (min(256,CHUNK),min(16,a.shape[1])) if a.ndim==2 else (CHUNK,)
        group.create_dataset(name,shape=shape,maxshape=(None,)+a.shape[1:],
                             dtype=TEXT if is_text else a.dtype,chunks=chunks,compression="lzf")
    target = group[name]
    start = len(target)
    target.resize(start+len(a),axis=0)
    target[start:] = a.astype(str).astype(object) if is_text else a


def source_chunks(path, limit):
    return pd.read_csv(path,dtype={"point_id":str},float_precision="round_trip",
                       chunksize=CHUNK,nrows=limit)


def numeric(frame, column):
    return pd.to_numeric(frame[column],errors="coerce").to_numpy(float)


def membership(d, ids, directory):
    lookup = {v:i for i,v in enumerate(ids)}
    records = []
    missing = []
    path = directory/"structures.h5"
    with h5py.File(path,"w") as out:
        for selection in d["building_selections"]:
            p = INPUT_ROOT/selection["selection"]
            f = pd.read_csv(p,dtype={"point_id":str},float_precision="round_trip")
            f = f[f.track==d["track"]]
            if "source_file" in f:
                f = f[f.source_file==d.get("selection_source_filename",Path(d["active_csv_pair"]["thermal_corrected"]).name)]
            building = p.stem
            matching_results = [r for r in d["structural_results"] if r["building"]==building]
            fit_ids = set()
            if matching_results:
                fit = INPUT_ROOT/matching_results[0]["path"]/f'point_fit_{d["track"]}.csv'
                fit_ids = set(pd.read_csv(fit,usecols=["point_id"],dtype=str).point_id)
            for pid in f.point_id:
                if pid not in lookup:
                    missing.append({"building":building,"point_id":pid})
                else:
                    records.append((lookup[pid],building,pid in fit_ids,building=="aaa",selection["selection"]))
        for r in d["structural_results"]:
            building_group = out.require_group(r["building"])
            for filename in r["files"]:
                if not filename.endswith((".csv",".json")):
                    continue
                if any(t in filename for t in ("_ASC","_DESC")) and "_"+d["track"] not in filename:
                    continue
                p = INPUT_ROOT/r["path"]/filename
                if p.suffix==".json":
                    building_group.attrs[filename] = p.read_text()
                else:
                    table = pd.read_csv(p,dtype={"point_id":str},float_precision="round_trip")
                    g = building_group.create_group(p.stem)
                    g.attrs["source"] = str(p.relative_to(INPUT_ROOT))
                    g.attrs["interpretation"] = "Existing model product; units and component names preserved; residual is residual LOS"
                    for col in table:
                        put(g,col,table[col].fillna("").to_numpy() if table[col].dtype.kind=="O" else table[col].to_numpy())
        manifest_group = out.create_group("_selection_manifests")
        for j,p in enumerate(d["selection_manifests"]):
            manifest_group.attrs[str(j)] = json.dumps({"source":p,"content":(INPUT_ROOT/p).read_text()})
    return records,missing


def prepare(d, cfg, force=False, limit=None):
    import re
    for field in ("dataset_id", "subset"):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", d[field]):
            raise ValueError("Unsafe dataset identifier")
    for selection in d["building_selections"]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", Path(selection["selection"]).stem):
            raise ValueError("Unsafe building identifier")
    key,source_stats = fingerprint(d,cfg,limit)
    folder = f'{d["subset"]}_{d["track"]}'
    base = "data/processed/regional" if limit is None else f"data/processed/development/first_{limit}"
    destination = output_path(f"{base}/{folder}")
    for source in dependencies(d):
        if source.resolve().is_relative_to(destination):
            raise ValueError("Input files cannot be inside the prepared output directory")
    manifest_path = destination/"manifest.json"
    if manifest_path.exists() and not force:
        old = read_json(manifest_path)
        if old["fingerprint"]==key and all((destination/p).is_file() for p in old["files"]):
            print(d["dataset_id"]+": reused cache")
            return old
    destination.parent.mkdir(parents=True,exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=destination.parent,prefix="."+folder+"-"))
    start = time.perf_counter()
    try:
        pair = d["active_csv_pair"]
        thermal = INPUT_ROOT/pair["thermal_corrected"]
        inferred = infer_geometry(thermal,INPUT_ROOT/d["output_dir"])
        if inferred["geometryRadar.h5"] != INPUT_ROOT/d["geometry"] or inferred["slcStack.h5"] != INPUT_ROOT/d["stack"]:
            raise ValueError("Non-native geometry association")
        if any(p.resolve()!=p for p in inferred.values()):
            raise ValueError("Geometry symlink substitution")
        metadata = {k:read_json(INPUT_ROOT/p) for k,p in pair["final_metadata"].items() if p}
        policy_approval = cfg["research_approvals"][d["dataset_id"]]["regional_method_a"]
        fields = list(pd.read_csv(thermal,nrows=0).columns)
        prior,evidence = correction_evidence(fields,metadata)
        policy = research_policy("experimental",prior,policy_approval,[fp(p) for p in baseline_paths(d)])
        sarvey = INPUT_ROOT/d["sarvey_ts"] if d["sarvey_ts"] else None
        if sarvey and sarvey.resolve() != (INPUT_ROOT/d["output_dir"]/"p1_ts.h5").resolve():
            raise ValueError("SARvey file is from a different dataset")
        hashes = {}; missing_values = {}
        with h5py.File(stage/"spatial.h5","w") as spatial, h5py.File(stage/"timeseries.h5","w") as ts, \
                h5py.File(INPUT_ROOT/d["geometry"],"r") as geom, h5py.File(INPUT_ROOT/d["stack"],"r") as stack:
            shape = grid_shape(stack,geom,d)
            stack_dates = [v.decode() if isinstance(v,bytes) else str(v) for v in stack["date"][:]]
            spatial.attrs.update(dataset_id=d["dataset_id"],region=d["region"],orbit_direction=d["track"],
                                 relative_orbit=d["relative_orbit"],geolocation_status="provisional_method_a",
                                 vertical_reference_status=cfg["vertical_reference_status"],method_version=cfg["method_version"])
            source_meta = spatial.create_group("source_thermal")
            status = []
            all_ids = []
            with (h5py.File(sarvey,"r") if sarvey else nullcontext()) as support:
                support_cache = None
                if support:
                    support_cache = {"point_id":support["point_id"][:],"coord_xy":support["coord_xy"][:]}
                for frame in source_chunks(thermal,limit):
                    ids = frame.point_id.fillna("").to_numpy(str)
                    numeric_ids = pd.to_numeric(frame.point_id,errors="coerce").to_numpy(float)
                    valid_ids = np.isfinite(numeric_ids) & (numeric_ids>=0) & (numeric_ids==np.floor(numeric_ids)) & (numeric_ids<2**53)
                    index_ids = np.where(valid_ids,numeric_ids,-1).astype(np.int64)
                    indices,found = radar_indices(index_ids,shape[1],support_cache)
                    xyz = np.column_stack([numeric(frame,c) for c in ("X","Y","dem")])
                    angles = compare_optional_angles(frame.columns,frame.to_dict("records")) if any("angle" in c.lower() for c in frame.columns) else {}
                    flags,native = association_flags(indices,found & valid_ids,shape,geom,xyz,cfg,angles)
                    sidecar = metadata.get("thermal_corrected",{})
                    expected_direction = "ASCENDING" if d["track"]=="ASC" else "DESCENDING"
                    if str(sidecar.get("ORBIT_DIRECTION","")).upper()!=expected_direction or int(sidecar.get("relative_orbit",-1))!=d["relative_orbit"]:
                        flags[:] = "dataset_identity_mismatch"
                    height = numeric(frame,"dem_error")-numeric(frame,"dem")
                    residual = numeric(frame,"dem_error")
                    good = (flags=="match") & np.isfinite(height) & np.isfinite(residual)
                    good &= np.isfinite(xyz[:,:2]).all(axis=1) & (abs(xyz[:,0])<=180) & (abs(xyz[:,1])<=90)
                    corrected = np.full((len(frame),5),np.nan)
                    if policy.output_status=="experimental":
                        x,y,e,n = correct("experimental",xyz[good,0],xyz[good,1],residual[good],
                                         native[good,3],native[good,4],policy)
                        corrected[good] = np.column_stack([x,y,e,n,np.hypot(e,n)])
                    state = np.where(flags!="match","invalid_native_association",
                                     np.where(~good,"invalid_nonfinite_height_or_coordinates",
                                              "provisional_method_a" if policy.output_status=="experimental" else policy.output_status))
                    values = {"point_id":ids,"radar_row":indices[:,0],"radar_column":indices[:,1],
                              "X_original":xyz[:,0],"Y_original":xyz[:,1],"dem":numeric(frame,"dem"),
                              "dem_error":residual,"height":height,"delta_h":residual,
                              "incidence_angle_deg":native[:,3],"azimuth_angle_deg":native[:,4],
                              "X_geocorr":corrected[:,0],"Y_geocorr":corrected[:,1],
                              "delta_east_m":corrected[:,2],"delta_north_m":corrected[:,3],"horizontal_shift_m":corrected[:,4],
                              "native_grid_validation":flags,"geolocation_status":state,
                              "height_qc":np.where(~np.isfinite(height),"nonfinite",np.where(height<0,"negative",np.where(height>500,"review_high","finite")))}
                    for name,a in values.items():
                        append(spatial,name,a)
                    epoch = ["D"+t for t in dates(frame.columns)]
                    matrix = frame[epoch].to_numpy(np.float64)
                    group = ts.require_group("thermal_corrected")
                    if "dates" not in group:
                        put(group,"dates",np.array(dates(frame.columns)))
                        if [v for v in stack_dates if v in set(dates(frame.columns))] != dates(frame.columns):
                            raise ValueError("CSV acquisition order does not match native stack")
                    append(group,"point_id",ids);append(group,"values",matrix)
                    hashes.setdefault("thermal_corrected",hashlib.sha256()).update(matrix.tobytes())
                    missing_values["thermal_corrected"] = missing_values.get("thermal_corrected",0)+int(np.isnan(matrix).sum())
                    for name in frame.columns:
                        if name not in epoch:
                            append(source_meta,name,frame[name].fillna("").to_numpy(str) if frame[name].dtype.kind=="O" else frame[name].to_numpy())
                    all_ids.extend(ids)
                    status.extend(state)
            ids = np.array(all_ids)
            if len(set(ids)) != len(ids):
                raise ValueError("Duplicate dataset-scoped source point IDs; staging retained no published output")
            order = np.argsort(ids)
            put(spatial,"index_point_ids",ids[order]);put(spatial,"index_rows",order)
            rows_lookup = {pid:i for i,pid in enumerate(ids)}
            pairing_failures = 0
            original = pair["original"]
            if original:
                meta_original = spatial.create_group("source_original")
                original_ids = []
                for frame in source_chunks(INPUT_ROOT/original,limit):
                    raw_ids = frame.point_id.fillna("").to_numpy(str)
                    # Independent original variant ordering and identity are retained.
                    epoch = ["D"+t for t in dates(frame.columns)]
                    group = ts.require_group("original")
                    if "dates" not in group:
                        put(group,"dates",np.array(dates(frame.columns)))
                        if dates(frame.columns) != list(ts["thermal_corrected/dates"].asstr()[:]):
                            raise ValueError("Original/thermal date pairing mismatch")
                    append(group,"point_id",raw_ids)
                    matrix = frame[epoch].to_numpy(np.float64)
                    append(group,"values",matrix)
                    hashes.setdefault("original",hashlib.sha256()).update(matrix.tobytes())
                    missing_values["original"] = missing_values.get("original",0)+int(np.isnan(matrix).sum())
                    mapped = np.array([rows_lookup.get(pid,-1) for pid in raw_ids])
                    if np.any(mapped<0):
                        raise ValueError("Original-only IDs require reviewed active pair configuration")
                    for name in ("X","Y","dem","dem_error"):
                        # h5py ordered fancy indexing with arbitrary original row order.
                        unique,inverse = np.unique(mapped,return_inverse=True)
                        expected = spatial[{"X":"X_original","Y":"Y_original"}.get(name,name)][unique][inverse]
                        tolerance = cfg["xy_tolerance_deg"] if name in ("X","Y") else 1e-12
                        pairing_failures += int(np.count_nonzero(~np.isclose(numeric(frame,name),expected,rtol=0,atol=tolerance,equal_nan=True)))
                    for name in frame.columns:
                        if name not in epoch:
                            append(meta_original,name,frame[name].fillna("").to_numpy(str) if frame[name].dtype.kind=="O" else frame[name].to_numpy())
                    original_ids.extend(raw_ids)
                if set(original_ids)!=set(ids) or len(set(original_ids))!=len(original_ids) or pairing_failures:
                    raise ValueError("Original/thermal spatial identity mismatch")
            for variant in ts:
                v_ids = ts[variant+"/point_id"].asstr()[:]
                v_order = np.argsort(v_ids)
                put(ts[variant],"index_point_ids",v_ids[v_order]);put(ts[variant],"index_rows",v_order)
            records,missing = membership(d,ids,stage)
            members = spatial.create_group("memberships")
            for j,name in enumerate(("row_index","building_id","fit_member","test_duplicate_selection","selection_source")):
                put(members,name,np.array([r[j] for r in records],dtype=object if j in (1,4) else bool if j in (2,3) else np.int64))
            selected = np.zeros(len(ids),bool); fitted = selected.copy()
            for row,_,fit,_,_ in records:
                selected[row] = True
                fitted[row] |= fit
            put(spatial,"selected_by_building",selected);put(spatial,"structural_fit_member",fitted)
            manifest = {"dataset_id":d["dataset_id"],"region":d["region"],"track":d["track"],"fingerprint":key,
                        "source_fingerprints":source_stats,"count":len(ids),"expected_count":d.get("point_count"),
                        "subset_shape":shape,"limit":limit,"files":["spatial.h5","timeseries.h5","structures.h5"],
                        "geometry_status_counts":{k:status.count(k) for k in sorted(set(status))},
                        "corrected":status.count("provisional_method_a"),
                        "selected_unique":int(selected.sum()),"fit_unique":int(fitted.sum()),
                        "selected_excluded_unique":int((selected & ~fitted).sum()),"membership_records":len(records),
                        "missing_selection_ids":missing,"pair_geometry_mismatches":pairing_failures,
                        "numeric_sha256":{k:v.hexdigest() for k,v in hashes.items()},"missing_observations":missing_values,
                        "variants":{v:{"dates":list(ts[v+"/dates"].asstr()[:]),"count":len(ts[v+"/point_id"])} for v in ts},
                        "original_available":bool(original),"source_metadata":metadata,
                        "coordinate_baseline_status":policy.baseline,"residual_status":policy.residual_status,
                        "prior_correction_evidence":evidence,"method_version":cfg["method_version"],
                        "vertical_reference_status":cfg["vertical_reference_status"],
                        "units":d["units"],
                        "los_sign":"physical positive direction unresolved",
                        "structural_interpretation":"Existing native model columns retained. Residual LOS is not measured differential settlement. Per-point full component time series unavailable where not archived.",
                        "source_stats_unchanged":all(fp(INPUT_ROOT/f["path"])==f for f in source_stats)}
            if not manifest["source_stats_unchanged"]:
                raise RuntimeError("Source stats changed during processing")
        manifest["elapsed_seconds"] = time.perf_counter()-start
        manifest["process_peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        manifest["size_bytes"] = sum(p.stat().st_size for p in stage.iterdir())
        atomic_json(stage/"manifest.json",manifest)
        # Rollback restores the prior complete dataset if a publish step fails.
        backup = destination.with_name(destination.name+".previous")
        if backup.exists():
            raise RuntimeError("Previous interrupted transaction requires recovery")
        if destination.exists():
            os.replace(destination,backup)
        try:
            os.replace(stage,destination)
        except BaseException:
            if backup.exists():
                os.replace(backup,destination)
            raise
        if backup.exists():
            shutil.rmtree(backup)
        print(f'{d["dataset_id"]}: {len(ids)} points, {manifest["corrected"]} provisional, {manifest["elapsed_seconds"]:.1f}s')
        return manifest
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def benchmark():
    folder = output_path(".cache/storage_benchmark");folder.mkdir(parents=True,exist_ok=True)
    rng = np.random.default_rng(42)
    values = rng.normal(size=(2048,113))
    result = {"rows":2048,"epochs":113,"precision":"float64"}
    start = time.perf_counter()
    with h5py.File(folder/"sample.h5","w") as h:
        h.create_dataset("values",data=values,chunks=(256,16),compression="lzf")
    result["hdf5_write_seconds"] = time.perf_counter()-start
    with h5py.File(folder/"sample.h5","r") as h:
        start=time.perf_counter();sample=h["values"][107,:]
        result["hdf5_point_seconds"]=time.perf_counter()-start
        start=time.perf_counter();epoch=h["values"][:,50]
        result["hdf5_epoch_seconds"]=time.perf_counter()-start
        assert np.array_equal(sample,values[107]) and np.array_equal(epoch,values[:,50])
    result["hdf5_bytes"]=(folder/"sample.h5").stat().st_size
    start=time.perf_counter()
    try:
        pd.DataFrame(values).to_parquet(folder/"sample.parquet")
        result["parquet_write_seconds"]=time.perf_counter()-start
        result["parquet_bytes"]=(folder/"sample.parquet").stat().st_size
    except ImportError:
        result["parquet_status"]="unavailable: neither pyarrow nor fastparquet installed; write attempt failed; no measured Parquet latency"
    result["choice"]="HDF5 spatial columns and independent chunked time series; existing dependency and exact float64 storage"
    return result


def main():
    global INPUT_ROOT, CONFIG
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",help="Exact active dataset ID; omitted means all active")
    parser.add_argument("--limit",type=int,help="First N source rows, isolated development output")
    parser.add_argument("--force",action="store_true")
    parser.add_argument("--benchmark",action="store_true")
    parser.add_argument("--config", type=Path, default=CONFIG, help="Explicit dataset source configuration")
    parser.add_argument("--input-root", type=Path, default=ROOT, help="Read-only base for relative input paths")
    args=parser.parse_args()
    INPUT_ROOT = args.input_root.resolve()
    inspect_inputs.INPUT_ROOT = INPUT_ROOT
    CONFIG = args.config.resolve()
    if args.limit is not None and args.limit<1:
        parser.error("--limit must be positive")
    active=[d for d in read_json(CONFIG)["datasets"] if d.get("active")]
    chosen=[d for d in active if args.dataset in (None,d["dataset_id"])]
    if not chosen:parser.error("Unknown active dataset")
    cfg=authorize(chosen)
    if args.benchmark:
        atomic_json("reports/storage_benchmark.json",benchmark())
    results=[prepare(d,cfg,args.force,args.limit) for d in chosen]
    if args.limit is None:
        index=[]
        for d in active:
            path=output_path(f'data/processed/regional/{d["subset"]}_{d["track"]}/manifest.json')
            if path.exists():
                m=read_json(path)
                index.append({"dataset_id":d["dataset_id"],"region":d["region"],"subset":d["subset"],"track":d["track"],
                              "directory":str(path.parent.relative_to(ROOT/"data/processed")),"count":m["count"],"fingerprint":m["fingerprint"]})
        atomic_json("data/processed/index/catalog.json",{"version":VERSION,"storage":"HDF5","datasets":index})
        buildings = {}
        for entry in active:
            for selection in entry["building_selections"]:
                building = Path(selection["selection"]).stem
                buildings.setdefault(building, []).append({"dataset_id": entry["dataset_id"], "track": entry["track"]})
        atomic_json("data/processed/buildings/catalog.json",buildings)
        atomic_json("data/processed/index/datasets.json",index)


if __name__=="__main__":
    main()
