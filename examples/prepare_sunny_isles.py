#!/usr/bin/env python3
"""Prepare a local, redistribution-restricted Sunny Isles example from existing stores.

Copies only five building memberships and their union of existing records. Never fits
models, corrects coordinates, recreates missing observations, or writes research inputs.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import sys
import h5py
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
BUILDINGS=['Ritz_Carlton_Residences','Estates_at_Acqualina_North','Estates_at_Acqualina_South','Trump_Royale','Turnberry_Ocean_Club']
TEXT=h5py.string_dtype('utf-8')

def sha(path):
    result=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):result.update(block)
    return result.hexdigest()

def put(parent,name,values,attrs=None):
    a=np.asarray(values)
    if a.dtype.kind in 'OUS':d=parent.create_dataset(name,data=a.astype(str).astype(object),dtype=TEXT,compression='lzf' if a.size else None)
    else:d=parent.create_dataset(name,data=a,compression='lzf' if a.size else None)
    if attrs:d.attrs.update(attrs)
    return d

def columns(source,target,rows):
    target.attrs.update(dict(source.attrs))
    for name,value in source.items():
        if name in ('index_point_ids','index_rows','memberships'):continue
        if isinstance(value,h5py.Group):columns(value,target.create_group(name),rows)
        else:put(target,name,value.asstr()[rows] if value.dtype.kind in 'OS' else value[rows],dict(value.attrs))

def index(group):
    ids=group['point_id'].asstr()[:];order=np.argsort(ids)
    if len(set(ids))!=len(ids):raise ValueError('Duplicate scoped point IDs')
    put(group,'index_point_ids',ids[order]);put(group,'index_rows',order)

def export_csv(source,destination,wanted):
    found=set();destination.parent.mkdir(parents=True,exist_ok=True)
    with source.open(newline='') as a,destination.open('w',newline='') as b:
        reader=csv.DictReader(a);writer=csv.DictWriter(b,fieldnames=reader.fieldnames);writer.writeheader()
        for row in reader:
            if row['point_id'] in wanted:
                if row['point_id'] in found:raise ValueError('Duplicate source ID')
                found.add(row['point_id']);writer.writerow(row)
    if found!=wanted:raise ValueError('Source CSV lacks selected IDs')

def prepare(research,out):
    research=Path(research).resolve();out=Path(out).resolve()
    if not out.is_relative_to(ROOT/'data'):raise ValueError('Restricted example output must stay in ignored repository data/')
    if out.exists() and any(out.iterdir()):raise ValueError('Choose an empty --out directory')
    source_root=research/'3D';processed=source_root/'data/processed';cfg=json.loads((source_root/'configs/datasets.json').read_text())
    active={d['track']:d for d in cfg['datasets'] if d.get('active') and d.get('subset')=='SunnyIsles'}
    if set(active)!={'ASC','DESC'}:raise ValueError('Expected exact active Sunny Isles ASC/DESC sources')
    catalog=json.loads((processed/'buildings/catalog.json').read_text())
    if any(name not in catalog for name in BUILDINGS):raise ValueError('Requested building missing from authoritative catalog')
    originals=[];audit={'buildings':BUILDINGS,'source_root':str(research),'tracks':{},'files':[],
                       'redistribution':'Local review only. Commercial satellite-derived products/unpublished results; no redistribution approval granted.'}
    out.mkdir(parents=True,exist_ok=True)
    def copy(source,dest):
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
        audit['files'].append({'source':str(source),'destination':str(dest.relative_to(ROOT)),'source_sha256':sha(source)})
    for track,d in active.items():
        dataset=d['dataset_id'];src=processed/'regional'/('SunnyIsles_'+track);dest=out/'processed/regional'/('SunnyIsles_'+track);dest.mkdir(parents=True)
        for n in ['spatial.h5','timeseries.h5','structures.h5','manifest.json']:
            p=src/n;originals.append((p,p.stat().st_size,p.stat().st_mtime_ns))
        with h5py.File(src/'spatial.h5','r') as s,h5py.File(src/'timeseries.h5','r') as t,h5py.File(src/'structures.h5','r') as st:
            m=s['memberships'];membership=np.isin(m['building_id'].asstr()[:],BUILDINGS);source_rows=m['row_index'][:][membership];rows=np.unique(source_rows)
            ids=s['point_id'].asstr()[:][rows];wanted=set(ids);mapping=np.full(len(s['point_id']),-1,int);mapping[rows]=np.arange(len(rows))
            counts={}
            with h5py.File(dest/'spatial.h5','w') as target:
                columns(s,target,rows);g=target.create_group('memberships');g.attrs.update(dict(m.attrs))
                for name,values in m.items():
                    a=values.asstr()[:][membership] if values.dtype.kind in 'OS' else values[:][membership]
                    if name=='row_index':a=mapping[a]
                    put(g,name,a,dict(values.attrs))
                selected=np.zeros(len(rows),bool);fit=selected.copy();selected[g['row_index'][:]]=True;fit[g['row_index'][:][g['fit_member'][:]]]=True
                target['selected_by_building'][:]=selected;target['structural_fit_member'][:]=fit;index(target)
            with h5py.File(dest/'timeseries.h5','w') as target:
                target.attrs.update(dict(t.attrs))
                for variant,g in t.items():
                    allids=g['point_id'].asstr()[:];vrows=np.flatnonzero(np.isin(allids,ids))
                    if set(allids[vrows])!=wanted:raise ValueError('Observation identity coverage mismatch')
                    v=target.create_group(variant);v.attrs.update(dict(g.attrs))
                    for name,values in g.items():
                        if name in ('index_point_ids','index_rows'):continue
                        selection=slice(None) if name=='dates' else vrows
                        put(v,name,values.asstr()[selection] if values.dtype.kind in 'OS' else values[selection],dict(values.attrs))
                    index(v)
            with h5py.File(dest/'structures.h5','w') as target:
                target.attrs.update(dict(st.attrs))
                for name in BUILDINGS:st.copy(name,target)
                # Preserve only the applicable selection provenance, not an unrelated region catalog.
                g=target.create_group('_selection_manifests')
                for j,name in enumerate(BUILDINGS):g.attrs[str(j)]=json.dumps({'source':next(e['selection_source'] for e in catalog[name] if e['track']==track),'content':(research/next(e['selection_source'] for e in catalog[name] if e['track']==track)).read_text()})
            for name in BUILDINGS:
                mask=m['building_id'].asstr()[:]==name;selected=np.unique(m['row_index'][:][mask]);fitted=np.unique(m['row_index'][:][mask&m['fit_member'][:]])
                g=st[name];mean=g['mean_timeseries_'+track];counts[name]={'selected':len(selected),'fitted':len(fitted),'excluded':len(np.setdiff1d(selected,fitted)),
                  'model':json.loads(g.attrs['model_summary.json']),'reference_start':str(mean['date'].asstr()[0]),'reference_end':str(mean['date'].asstr()[-1])}
            stats=src/'manifest.json';manifest=json.loads(stats.read_text());manifest['source_prepared_store']=str(src);manifest['parent_manifest_sha256']=sha(stats)
            manifest['fingerprint']=hashlib.sha256((manifest['parent_manifest_sha256']+'|'.join(ids)).encode()).hexdigest();manifest['count']=len(rows);manifest['expected_count']=len(rows);manifest['selected_unique']=len(rows);manifest['fit_unique']=int(fit.sum());manifest['selected_excluded_unique']=int((~fit).sum())
            manifest['membership_records']=len(source_rows);manifest['example_buildings']=BUILDINGS;manifest['subset_only']=True
            manifest['geometry_status_counts']={str(x):int(c) for x,c in zip(*np.unique(s['geolocation_status'].asstr()[:][rows],return_counts=True))}
            manifest['corrected']=manifest['geometry_status_counts'].get('provisional_method_a',0)
            manifest['variants']={v:{'dates':list(g['dates'].asstr()[:]),'count':len(rows)} for v,g in t.items()}
            manifest['numeric_sha256']={};manifest['missing_observations']={}
            with h5py.File(dest/'timeseries.h5','r') as h:
                for variant,g in h.items():
                    values=g['values'][:];manifest['numeric_sha256'][variant]=hashlib.sha256(values.tobytes()).hexdigest();manifest['missing_observations'][variant]=int(np.isnan(values).sum())
            manifest['size_bytes']=sum(p.stat().st_size for p in dest.glob('*.h5'));manifest['redistribution_status']='restricted_local_review_only'
            (dest/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
            audit['tracks'][track]={'dataset_id':dataset,'unique_points':len(rows),'membership_records':len(source_rows),'buildings':counts,'source_store':str(src)}
        # Preserve every existing source field and acquisition cell as CSV strings.
        source=research/d['active_csv_pair']['thermal_corrected'];csvdest=out/('ascending' if track=='ASC' else 'descending')/('TSX_'+track+'.csv')
        export_csv(source,csvdest,wanted);audit['files'].append({'source':str(source),'destination':str(csvdest.relative_to(ROOT)),'subset_point_ids':len(wanted)})
        for variant,sourcepath in d['active_csv_pair']['final_metadata'].items():
            if sourcepath:copy(research/sourcepath,out/('ascending' if track=='ASC' else 'descending')/('TSX_'+track+'_final_metadata.json'))
        # Date/metadata package only: no SLC array or substituted radar grid.
        with h5py.File(research/d['stack'],'r') as s,h5py.File(out/('ascending' if track=='ASC' else 'descending')/'acquisitions.h5','w') as t:
            t.attrs.update(dict(s.attrs));s.copy('date',t)
        audit['tracks'][track]['external_geometry']=str(research/d['geometry']);audit['tracks'][track]['geometry_bytes']=(research/d['geometry']).stat().st_size
    # Copy exact selections/polygons and existing model result CSV/JSON, never new fits.
    for name in BUILDINGS:
        selection=research/next(e['selection_source'] for e in catalog[name])
        copy(selection,out/'building_points'/selection.name)
        polygon=selection.with_name(selection.stem+'_selection_polygons.csv')
        if polygon.is_file():copy(polygon,out/'building_points'/polygon.name)
        result=next(r for r in active['ASC']['structural_results'] if r['building']==name)
        for filename in result['files']:
            if filename.endswith(('.csv','.json')):copy(research/result['path']/filename,out/'results_joint'/name/filename)
        # Existing DESC-only archives are optional and kept separate from joint products.
        single=research/'Building_Analysis/results_desc'/name
        if single.is_dir() and (single/'model_summary.json').is_file():
            for p in sorted(single.iterdir()):
                if p.suffix in ('.csv','.json'):copy(p,out/'results_desc'/name/p.name)
    manifest_path=research/'Building_Info/building_points/buildings_manifest.csv'
    with manifest_path.open(newline='') as a,(out/'building_points/buildings_manifest.csv').open('w',newline='') as b:
        reader=csv.DictReader(a);writer=csv.DictWriter(b,fieldnames=reader.fieldnames);writer.writeheader()
        for row in reader:
            if row.get('building') in BUILDINGS:writer.writerow(row)
    index_entries=[{'dataset_id':active[t]['dataset_id'],'track':t,'subset':'SunnyIsles','region':'Sunny Isles Beach','directory':'regional/SunnyIsles_'+t,'count':audit['tracks'][t]['unique_points']} for t in ['ASC','DESC']]
    (out/'processed/index').mkdir();(out/'processed/index/catalog.json').write_text(json.dumps({'datasets':index_entries},indent=2)+'\n')
    (out/'processed/buildings').mkdir();(out/'processed/buildings/catalog.json').write_text(json.dumps({n:[{**e,'spatial_membership':'regional/SunnyIsles_'+e['track']+'/spatial.h5:memberships','structural_file':'regional/SunnyIsles_'+e['track']+'/structures.h5'} for e in catalog[n]] for n in BUILDINGS},indent=2)+'\n')
    audit['source_store_stats_unchanged']=all(p.stat().st_size==size and p.stat().st_mtime_ns==mtime for p,size,mtime in originals)
    if not audit['source_store_stats_unchanged']:raise RuntimeError('Source stores changed during subsetting')
    audit['file_inventory']=[{'path':str(p.relative_to(ROOT)),'bytes':p.stat().st_size,'sha256':sha(p)} for p in sorted(out.rglob('*')) if p.is_file()]
    audit['total_bytes']=sum(e['bytes'] for e in audit['file_inventory'])
    target=ROOT/'.development/stage2';target.mkdir(parents=True,exist_ok=True);(target/'demo_provenance.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps({'points':{t:audit['tracks'][t]['unique_points'] for t in active},'bytes':audit['total_bytes'],'source_stores_unchanged':audit['source_store_stats_unchanged']}))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--research-root',type=Path,required=True);p.add_argument('--out',type=Path,default=ROOT/'data/sunny_isles');a=p.parse_args();prepare(a.research_root,a.out)
