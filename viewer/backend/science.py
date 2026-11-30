"""Read-only Phase 5 queries. Descriptive aggregation only; no model fitting."""
import json
from functools import lru_cache
from time import perf_counter
import h5py
import numpy as np
from . import data_access as d
from . import thermal_archive
from validate_processed_data import structural_components

END_FIELDS={
 'observed_final_mm':'Total Displacement',
 'prediction_final_mm':'Archived modeled LOS, end of fitted period',
 'uniform_final_mm':'Uniform Settlement',
 'height_final_mm':'Height-Dependent Component',
 'ew_final_mm':'E-W Tilt',
 'residual_final_mm':'Distortion/Differential Settlement'}


def building_name(name):
    if name not in d.buildings():raise KeyError('Unknown existing building')
    return name


def ids_value(text):
    ids=[] if not text else text.split(',')
    if len(ids)>1000 or len(set(ids))!=len(ids):raise ValueError('Supply at most 1000 unique rendered point IDs')
    return [d.point_id(v) for v in ids]


def indexed_rows(group,ids):
    if not ids:return np.array([],int)
    index=group['index_point_ids'].asstr()[:];positions=np.searchsorted(index,ids)
    if np.any(positions>=len(index)) or not np.array_equal(index[np.minimum(positions,len(index)-1)],ids):raise KeyError('Point ID outside this dataset')
    return group['index_rows'][:][positions]


def read_rows(values,rows,column=None):
    if not len(rows):return np.empty((0,values.shape[1])) if column is None and values.ndim==2 else np.array([],float)
    unique,back=np.unique(rows,return_inverse=True)
    return (values[unique,:] if column is None else values[unique,column])[back]


def pairing(dataset):
    m=d.manifest(dataset)
    if not m['original_available']:return {'compatible':False,'reason':'Original observations unavailable; not reconstructed'}
    if m.get('pair_geometry_mismatches')!=0:return {'compatible':False,'reason':'Original/thermal geometry pairing unresolved'}
    a,b=m['source_metadata'].get('original',{}),m['source_metadata'].get('thermal_corrected',{})
    required=['REF_LAT','REF_LON']
    if not all(k in a and k in b and a[k]==b[k] for k in required):return {'compatible':False,'reason':'Spatial reference metadata missing or different'}
    for key in set(a)|set(b):
        if key.upper().startswith(('REF_','REFERENCE_')) and a.get(key)!=b.get(key):return {'compatible':False,'reason':'Reference metadata differs: '+key}
    if m['variants']['original']['dates']!=m['variants']['thermal_corrected']['dates']:return {'compatible':False,'reason':'Native calendars differ; no interpolation'}
    return {'compatible':True,'reason':'Stored identity/geometry validation; matching native calendars and declared source reference metadata',
            'label':'Removed displacement: original minus thermal-corrected LOS (not a material expansion coefficient)',
            'reference_status':'Source pairing verified; physical LOS sign and absolute reference accuracy remain unresolved'}


def point_difference(dataset,observations):
    status=pairing(dataset)
    if not status['compatible']:return {**status,'available':False}
    a,b=observations.get('original'),observations.get('thermal_corrected')
    if not a or not b or a['dates']!=b['dates']:return {'available':False,'reason':'Point calendars/variants incompatible'}
    return d.clean({**status,'available':True,'dates':a['dates'],'values':np.asarray(a['values'])-np.asarray(b['values']),'units':'LOS mm, source convention'})


def calendar(dataset):
    return {'dataset_id':dataset,'track':d.metadata(dataset)['track'],'variants':{k:v['dates'] for k,v in d.manifest(dataset)['variants'].items()},'pairing':pairing(dataset),'interpolation':False}


def epoch(dataset,params):
    ids=ids_value(params.get('ids'));variant=params.get('variant','thermal_corrected');date=params.get('date','')
    if variant not in ('original','thermal_corrected'):raise ValueError('Invalid source variant')
    m=d.manifest(dataset)
    if variant not in m['variants']:return {'dataset_id':dataset,'date':date,'variant':variant,'available':False,'reason':'Source variant unavailable','point_ids':ids,'values':[None]*len(ids)}
    if date not in m['variants'][variant]['dates']:return {'dataset_id':dataset,'date':date,'variant':variant,'available':False,'reason':'No native acquisition at this exact date; no substitution','point_ids':ids,'values':[None]*len(ids)}
    with h5py.File(d.directory(dataset)/'timeseries.h5','r') as h:
        g=h[variant];rows=indexed_rows(g,ids);col=m['variants'][variant]['dates'].index(date)
        values=read_rows(g['values'],rows,col)
    return d.clean({'dataset_id':dataset,'variant':variant,'date':date,'available':True,'point_ids':ids,'values':values,'units':'LOS mm, source convention','interpolation':False})


def memberships(h,building,kind='all'):
    if kind not in ('all','selected','fitted','excluded'):raise ValueError('Invalid analysis membership')
    g=h['memberships'];match=g['building_id'].asstr()[:]==building
    rows=g['row_index'][:][match];flags=g['fit_member'][:][match]
    # Source membership may have duplicate records: use each scatterer once.
    selected=np.unique(rows);fitted=np.unique(rows[flags]);excluded=np.setdiff1d(selected,fitted)
    return {'selected':selected,'fitted':fitted,'excluded':excluded,'population':fitted if kind=='fitted' else excluded if kind=='excluded' else selected}


def model_metadata(group):
    raw=group.attrs.get('model_summary.json')
    if not raw:return {}
    try:return json.loads(raw)
    except (ValueError,TypeError):return {'unparsed_source_metadata':str(raw)}


def component_specs(group,track):
    name='point_fit_'+track;model=model_metadata(group)
    if name not in group:return {}
    return {k:{'label':label,'units':'LOS mm','kind':'point-specific archived end value',
               'available':k!='ew_final_mm' or bool(model.get('joint')),
               'availability_note':'Source single-track model does not estimate an independent east/tilt term' if k=='ew_final_mm' and not model.get('joint') else 'Only fitted point IDs in this exact dataset',
               'source':group[name].attrs.get('source',''),'rate':False,'acquisition_dependent':False}
            for k,label in END_FIELDS.items() if k in group[name]}


def parameter_metadata(model):
    info={}
    for key in model.get('parameters',{}):
        units={'vU':'mm/year (source model uniform vertical-rate parameter, LOS-projected in archived components)',
               'gU':'mm/(m year) (source linear height-dependent parameter)',
               's0':'source exponential parameter; raw archive does not declare units',
               'tau':'years (source elapsed-time convention)',
               'thetaE':'raw source parameter; unit not declared in archive, source east/height term uses scale 1e-3'}.get(key,'Raw archived parameter; unit not declared')
        info[key]={'units_or_status':units,'source_code':'Building_Analysis/scripts/structure_analysis.py:221-280 (read-only reference)',
                   'interpretation':'Model parameter under source assumptions; not an independently measured vertical/east displacement'}
    return info


def fit_table(dataset,building):
    track=d.metadata(dataset)['track']
    with h5py.File(d.directory(dataset)/'structures.h5','r') as h:
        if building not in h:return {'available':False,'fields':{},'source':None,'data':{},'model':{}}
        group=h[building];table='point_fit_'+track;fields=component_specs(group,track)
        if table not in group:return {'available':False,'fields':{},'source':None,'data':{},'model':model_metadata(group)}
        source=group[table].attrs.get('source','')
        data={k:(v.asstr()[:] if v.dtype.kind in 'OS' else v[:]) for k,v in group[table].items() if k=='point_id' or k in fields}
        means=group.get('mean_timeseries_'+track);end_date=str(means['date'].asstr()[-1]) if means is not None and len(means['date']) else None
        start_date=str(means['date'].asstr()[0]) if means is not None and len(means['date']) else None
    return {'available':True,'fields':fields,'source':source,'data':data,'model':model_metadata_from_file(dataset,building),'end_date':end_date,'start_date':start_date}


def model_metadata_from_file(dataset,building):
    with h5py.File(d.directory(dataset)/'structures.h5','r') as h:return model_metadata(h[building])


def point_components(dataset,pid):
    detail=d.detail(dataset,pid);records=[]
    for member in detail['buildings']:
        if member['test_duplicate']:continue
        b=member['name'];table=fit_table(dataset,b);data=table['data'];idx=np.flatnonzero(data.get('point_id',np.array([],str))==pid)
        values={k:data[k][idx[0]] for k in table['fields']} if member['fit_member'] and len(idx)==1 else {}
        records.append({'building':b,'fit_member':member['fit_member'],'status':'fitted archive' if values else 'No per-point model assigned (excluded or archive unavailable)',
                        'end_date':table.get('end_date'),'fields':table['fields'],'end_values':values,'source':table['source'],
                        'per_point_modeled_time_series_available':False})
    return d.clean({'dataset_id':dataset,'point_id':pid,'records':records,'per_point_modeled_time_series_available':False,'thermal':{'coefficient_definition':'Source LOS displacement response, mm/°C; not a material CTE','temperature_time_series_available':thermal_archive.temperature(dataset)['temperature_series'],'parameters':thermal_archive.point_parameters(dataset,detail)}})


def component_values(dataset,params):
    b=building_name(params.get('building',''));ids=ids_value(params.get('ids'));field=params.get('field','')
    table=fit_table(dataset,b);spec=table['fields'].get(field)
    if field not in END_FIELDS:raise ValueError('Unsupported archived point component')
    with h5py.File(d.directory(dataset)/'spatial.h5','r') as h:
        indexed_rows(h,ids);member=memberships(h,b);fitted=set(h['point_id'].asstr()[:][member['fitted']])
    data=table['data'];lookup={pid:i for i,pid in enumerate(data.get('point_id',[]))}
    vals=[data[field][lookup[pid]] if spec and spec['available'] and pid in fitted and pid in lookup else None for pid in ids]
    return d.clean({'dataset_id':dataset,'building':b,'field':field,'point_ids':ids,'values':vals,'metadata':spec,'start_date':table.get('start_date'),'end_date':table.get('end_date'),
                    'available':bool(spec and spec['available']),'reason':None if spec and spec['available'] else 'Component unavailable or not estimated for this track','source':table['source']})


COMPONENT_ORDER=['observed_final_mm','uniform_final_mm','height_final_mm','ew_final_mm','residual_final_mm']

def decomposition(table):
    """Archived fitted population only. Match source plotting annotations; no fit/reconstruction."""
    model=table.get('model',{});joint=model.get('joint')
    fields=[k for k in COMPONENT_ORDER if k!='ew_final_mm' or joint is True]
    data=table.get('data',{});known=isinstance(joint,bool) and table.get('available',False)
    pieces=['uniform_final_mm','height_final_mm']+(['ew_final_mm'] if joint is True else [])+['residual_final_mm']
    closure={'available':False,'reason':'Missing model type or required archived fields','tolerance_mm':1e-4}
    if known and all(k in data for k in ['point_id','observed_final_mm']+pieces):
        arrays=[np.asarray(data[k],float) for k in ['observed_final_mm']+pieces]
        mask=np.logical_and.reduce([np.isfinite(a) for a in arrays]);error=np.abs(arrays[0][mask]-sum(a[mask] for a in arrays[1:]))
        unique=len(set(data['point_id']))==len(data['point_id'])
        closure={'available':True,'checked':len(error),'unavailable_rows':len(mask)-int(mask.sum()),'unique_point_ids':unique,'tolerance_mm':1e-4,
                 'maximum_error_mm':float(error.max()) if len(error) else None,'median_error_mm':float(np.median(error)) if len(error) else None,
                 'p95_error_mm':float(np.percentile(error,95)) if len(error) else None,'passes':bool(len(error) and unique and mask.all() and (error<=1e-4).all())}
    specs=[];statistics={}
    for field in fields:
        limit=20 if field in ('ew_final_mm','residual_final_mm') else 30
        available=known and field in data and bool(table.get('fields',{}).get(field,{}).get('available'))
        specs.append({'field':field,'name':END_FIELDS[field],'limits':[-limit,limit],'units':'LOS mm','available':available})
        arr=np.asarray(data.get(field,[]),float);a=arr[np.isfinite(arr)]
        statistics[field]={**finite_summary(arr),'max_absolute_mm':float(np.max(np.abs(a))) if len(a) else None,
          'annotation_definition':'Signed median of finite fitted-point LOS end values' if field=='uniform_final_mm' else 'Maximum absolute finite fitted-point LOS end value',
          'annotation_value_cm':float(np.median(a)/10 if field=='uniform_final_mm' else np.max(np.abs(a))/10) if len(a) else None}
    params=model.get('parameters',{});gradient=None
    if model.get('model')=='linear' and table.get('start_date') and table.get('end_date') and 'gU' in params:
        years=float((np.datetime64(table['end_date'])-np.datetime64(table['start_date']))/np.timedelta64(1,'D'))/365.25
        gradient={'value_mm_per_m':params['gU']*years,'definition':'Archived linear gU times this track duration; fitted physical height coefficient, NOT LOS map value','source_parameter_gU':params['gU'],'rate_units':'mm/(m year)'}
    return {'model_type':'joint ASC-DESC' if joint is True else 'single-track' if joint is False else 'unresolved',
      'model_key':json.dumps({'model':model.get('model'),'joint':joint,'parameters':params},sort_keys=True),
      'reference_start':table.get('start_date'),'reference_end':table.get('end_date'),'components':specs,'closure':closure,'statistics':statistics,
      'statistics_population':'Complete archived fitted point table, independent of analysis and map filters','fitted_rows':len(data.get('point_id',[])),
      'height_coefficient':gradient,'residual_explanation':'Distortion/Differential Settlement is the archived residual LOS contribution, not independently measured differential settlement.',
      'source':table.get('source'),'definition_source':'scripts/plot_structure_analysis_components.py; scripts/structure_analysis.py'}


def full_mean(group,rows):
    sums=np.zeros(group['values'].shape[1],float);count=np.zeros(len(sums),int)
    for start in range(0,len(rows),256):
        block=group['values'][rows[start:start+256],:];finite=np.isfinite(block);sums+=np.where(finite,block,0).sum(axis=0);count+=finite.sum(axis=0)
    values=np.divide(sums,count,out=np.full(len(sums),np.nan),where=count>0)
    return {'dates':list(group['dates'].asstr()[:]),'values':values,'finite_counts':count,'population_size':len(rows),
            'aggregation':'Arithmetic mean of finite stored LOS values at each native acquisition; each eligible selected ID once; no rebasing/interpolation','units':'LOS mm, source convention'}


def finite_summary(values):
    a=np.asarray(values,float);a=a[np.isfinite(a)]
    return {'finite_count':len(a),'missing_count':len(values)-len(a),'mean':float(a.mean()) if len(a) else None,'median':float(np.median(a)) if len(a) else None,'min':float(a.min()) if len(a) else None,'max':float(a.max()) if len(a) else None}


def _stamp(dataset):
    return tuple((d.directory(dataset)/f).stat().st_mtime_ns for f in ('spatial.h5','timeseries.h5','structures.h5','manifest.json'))+thermal_archive.stamp(dataset)


@lru_cache(maxsize=16)
def _analysis(dataset,building,kind,stamp):
    started=perf_counter();track=d.metadata(dataset)['track'];means={};attributes={};native_dates={}
    with h5py.File(d.directory(dataset)/'spatial.h5','r') as s, h5py.File(d.directory(dataset)/'timeseries.h5','r') as t:
        member=memberships(s,building,kind);rows=member['population'];ids=s['point_id'].asstr()[:][rows];height=s['height'][:][rows]
        for variant,g in t.items():
            mapped=indexed_rows(g,list(ids));means[variant]=full_mean(g,np.sort(mapped));native_dates[variant]=means[variant]['dates']
            group='source_original' if variant=='original' else 'source_thermal';attrs={}
            for key in ('velocity','thermal_coeff_mm_C','coherence'):
                attrs[key]=s[group][key][:][mapped] if key in s[group] else np.full(len(ids),np.nan)
            first=read_rows(g['values'],mapped,0);last=read_rows(g['values'],mapped,len(g['dates'])-1)
            attrs['cumulative_mm']=last-first;attributes[variant]=attrs
        all_ids=s['point_id'].asstr()[:];fitted_ids=set(all_ids[member['fitted']])
        counts={k:len(member[k]) for k in ('selected','fitted','excluded')}
    table=fit_table(dataset,building);archive_means=None;quality=None;archive_metadata={}
    with h5py.File(d.directory(dataset)/'structures.h5','r') as h:
        if building in h:
            g=h[building]
            archive_metadata={'tables':{k:dict(v.attrs) for k,v in g.items()},'model':model_metadata(g)}
            name='mean_timeseries_'+track
            if name in g:archive_means=structural_components(str(d.directory(dataset)),building,name)
            if 'track_summary' in g:
                quality=structural_components(str(d.directory(dataset)),building,'track_summary')
                if 'track' in quality:
                    mask=quality['track']==track;quality={k:v[mask] for k,v in quality.items()}
    data=table['data'];fit_lookup={pid:i for i,pid in enumerate(data.get('point_id',[]))}
    point_fields={k:[data[k][fit_lookup[pid]] if pid in fitted_ids and pid in fit_lookup else None for pid in ids] for k in table['fields']}
    thermal=attributes.get('thermal_corrected',{}).get('thermal_coeff_mm_C',np.full(len(ids),np.nan))
    return d.clean({'dataset_id':dataset,'track':track,'building':building,'counts':counts,'analysis_population':len(ids),'membership_filter':kind,'population_is_map_sample':False,
        'native_dates':native_dates,'observed_means':means,'archived_mean_components':archive_means,'archived_mean_population':len(data.get('point_id',[])),
        'archived_mean_reference':'Fitted population, each point referenced to its first fitted acquisition before averaging (source save_results); distinct from raw stored-observation means',
        'decomposition':decomposition(table),'model':table['model'],'parameter_metadata':parameter_metadata(table['model']),'fit_quality':quality,'provenance':archive_metadata,'component_fields':table['fields'],'component_end_date':table.get('end_date'),
        'point_data':{'point_id':list(ids),'height':height,'fit_member':[pid in fitted_ids for pid in ids],'attributes':attributes,'archived_end_values':point_fields},
        'thermal_summary':finite_summary(thermal),'thermal_definition':'Source LOS response in mm/°C, not material CTE','thermal_archives':thermal_archive.temperature(dataset),
        'pairing':pairing(dataset),'per_point_component_time_series_available':False,'elapsed_ms':(perf_counter()-started)*1000})


def building_analysis(name,params):
    building_name(name);kind=params.get('membership','all')
    if kind not in ('all','selected','fitted','excluded'):raise ValueError('Invalid analysis membership')
    ds=params.get('datasets')
    allowed={e['dataset_id'] for e in d.buildings()[name]}
    requested=ds.split(',') if ds else ([] if ds is not None else sorted(allowed))
    if len(requested)>8 or any(v not in d.CATALOG for v in requested):raise ValueError('Unknown configured dataset')
    entries=[_analysis(v,name,kind,_stamp(v)) for v in requested if v in allowed]
    return {'building':name,'datasets':entries,'selected_total':sum(e['counts']['selected'] for e in entries),'analysis_total':sum(e['analysis_population'] for e in entries),
            'rendering_limit_applies_to_analysis':False,'unavailable_datasets':[v for v in requested if v not in allowed]}
