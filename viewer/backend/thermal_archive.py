"""Targeted read-only access to configured thermal support archives."""
import csv
import json
import re
from functools import lru_cache
import numpy as np
from . import data_access as d


def configured_sources(dataset):
    entries=d.config('datasets')['datasets']
    entry=next((e for e in entries if e.get('dataset_id')==dataset and e.get('active')),None)
    if not entry:return {}
    output=(d.CONFIG_DIR/entry['output_dir']).resolve()
    allowed={'temperature_predictor.csv','thermal_model_parameters.csv','thermal_model_summary.csv'}
    result={}
    for source in entry.get('supporting_thermal_sources',[]):
        path=(d.CONFIG_DIR/source).resolve()
        if path.name in allowed and path.is_relative_to(output) and path.is_file():result[path.name]=path
    return result


def stamp(dataset):
    files=configured_sources(dataset)
    return ((d.CONFIG_DIR/'datasets.json').stat().st_mtime_ns,)+tuple((str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files.values())


def provenance(path):
    return {'source':path.name,'size':path.stat().st_size,'mtime_ns':path.stat().st_mtime_ns,'access':'read-only configured native archive'}


def _number(value):
    try:
        result=float(value)
        return result if np.isfinite(result) else None
    except (ValueError,TypeError):return None


@lru_cache(maxsize=8)
def _temperature(dataset,source_stamp):
    files=configured_sources(dataset);path=files.get('temperature_predictor.csv')
    info={'temperature_series':False,'local_parameter_tables':bool(files.get('thermal_model_parameters.csv')),'modeled_thermal_series':False,
          'modeled_series_note':'No separate per-acquisition modeled thermal series is archived in the configured stores; use exact reference-compatible removed displacement where available',
          'sources':{name:provenance(p) for name,p in files.items()}}
    if path is None:return {**info,'reason':'Configured local temperature predictor unavailable; not regenerated'}
    with path.open(newline='') as handle:records=list(csv.DictReader(handle))
    native=d.manifest(dataset)['variants']['thermal_corrected']['dates'];lookup={r.get('date','').replace('-',''):r for r in records}
    if len(lookup)!=len(records) or set(lookup)!=set(native):return {**info,'reason':'Archived predictor does not match the exact active native calendar; not substituted'}
    rows=[lookup[date] for date in native]
    if not all('temperature_C' in r for r in rows):return {**info,'reason':'Temperature column unavailable'}
    modes=sorted({r.get('temperature_mode','undeclared') for r in rows})
    series={'dates':native,'temperature_C':[_number(r['temperature_C']) for r in rows],
            'temperature_anomaly_C':[_number(r.get('temperature_anomaly_C')) for r in rows],
            'acquisition_datetime_utc':[r.get('acquisition_datetime_utc') for r in rows],
            'temperature_target_datetime_utc':[r.get('temperature_target_datetime_utc') for r in rows],
            'temperature_modes':modes,'metadata_first_acquisition':rows[0] if rows else {},
            'definition':'Archived acquisition temperature predictor, not a building thermometer or reconstructed history',
            'units':'degree Celsius','date_association':'Exact native acquisition date; no interpolation',**provenance(path)}
    return {**info,'temperature_series':True,'temperature':series}


def temperature(dataset):return _temperature(dataset,stamp(dataset))


def canonical_id(raw):
    match=re.fullmatch(r'([0-9]+)(?:\.0+)?',str(raw).strip())
    return match.group(1) if match else None


@lru_cache(maxsize=24)
def _point_rows(dataset,pid,source_stamp):
    files=configured_sources(dataset);path=files.get('thermal_model_parameters.csv')
    if path is None:return {'available':False,'reason':'Configured local thermal parameter table unavailable'}
    matches=[]
    with path.open(newline='') as handle:
        for row in csv.DictReader(handle):
            if canonical_id(row.get('point_id'))==pid and row.get('model','').lower() in ('exp','exponential') and row.get('thermal_term','').lower()=='true':matches.append(row)
    if len(matches)!=1:return {'available':False,'reason':'No unique archived exponential-plus-thermal parameter row for this dataset-scoped identity','matching_rows':len(matches),**provenance(path)}
    return {'available':True,'raw_parameters':matches[0],'identity_normalization':'Only exact trailing .0 removed from integral source IDs; original lexical ID retained',**provenance(path)}


def point_parameters(dataset,detail):
    info=temperature(dataset)
    if not info['temperature_series']:return {'available':False,'reason':info.get('reason','Native predictor association unresolved'),'sources':info['sources']}
    record=dict(_point_rows(dataset,str(detail['point_id']),stamp(dataset)))
    if not record['available']:return record
    raw=record['raw_parameters'];checks={}
    for name,target,tolerance in [('X',detail['X_original'],1e-8),('Y',detail['Y_original'],1e-8),('dem',detail['dem'],1e-7),('dem_error',detail['dem_error'],1e-7),('thermal_coeff_mm_C',detail['attributes'].get('thermal_corrected',{}).get('thermal_coeff_mm_C'),1e-7)]:
        value=_number(raw.get(name));checks[name]=value is not None and target is not None and bool(np.isclose(value,target,rtol=1e-8,atol=tolerance))
    if not all(checks.values()):return {'available':False,'reason':'Parameter table does not match this active point geometry/coefficient; no parameter assignment','association_checks':checks,'source':record['source']}
    return {**record,'association_checks':checks,'native_calendar_validated':True,'definition':'Archived exponential-plus-thermal fit parameters; no refitting or new modeled time series',
            'units':'Source column suffixes retained (mm, years, mm/degree Celsius); other units not inferred'}
