"""Small ephemeral numerical records for portable tests; no demonstration assets or CLI."""
import json
from pathlib import Path
import h5py
import numpy as np
import pandas as pd
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from correct_geolocation import offsets,forward
TEXT=h5py.string_dtype('utf-8')

def make_fixture(root):
    root=Path(root);catalog={};n=64;z=np.linspace(5,205,n);ids=np.array([str(i) for i in range(n)]);order=np.argsort(ids)
    def put(g,k,a):
        a=np.asarray(a)
        g.create_dataset(k,data=a.astype(str).astype(object) if a.dtype.kind in 'OUS' else a,dtype=TEXT if a.dtype.kind in 'OUS' else a.dtype)
    for name,track,building,joint in [('Unit_ASC','ASC','FixtureJoint',True),('Unit_DESC','DESC','FixtureJoint',True),('UnitSingle_DESC','DESC','FixtureSingle',False)]:
        folder=root/'processed/regional'/name;folder.mkdir(parents=True)
        dates=pd.date_range('2020-01-01' if track=='ASC' else '2020-01-07',periods=16,freq='60D');calendar=[d.strftime('%Y%m%d') for d in dates];t=np.asarray((dates-dates[0]).days)/365.25
        inc=np.full(n,34.);azi=np.full(n,-260. if track=='ASC' else -100.);u=np.cos(np.deg2rad(inc));e=-np.sin(np.deg2rad(inc))*np.sin(np.deg2rad(azi))
        uniform=-2*u[:,None]*t;height=-.04*u[:,None]*z[:,None]*t;east=(40e-3*e[:,None]*z[:,None]*t) if joint else np.zeros((n,16));corrected=uniform+height+east;thermal=u*z*.01;raw=corrected+thermal[:,None]*np.sin(np.arange(16))[None,:]
        x=-80.+np.arange(n)*.000002;y=25.+np.arange(n)*.000002;dem=np.full(n,-2.);de=z+dem;dx,dy=offsets(de,inc,azi);xx,yy=forward(x,y,dx,dy);fit=np.arange(n)>0
        attributes={'point_id':ids,'X':x,'Y':y,'dem':dem,'dem_error':de,'coherence':np.where(fit,.95,.01),'velocity':corrected[:,-1]/t[-1],'thermal_coeff_mm_C':thermal}
        frame=pd.DataFrame(attributes)
        for j,day in enumerate(calendar):frame['D'+day]=corrected[:,j]
        source=root/'source'/name;source.mkdir(parents=True);frame.to_csv(source/'thermal_corrected.csv',index=False)
        # Only this test needs a native grid; write a tiny, explicitly controlled one.
        native=source.parent/'inputs';native.mkdir(exist_ok=True)
        if name=='Unit_ASC':
            attrs=dict(LENGTH=8,WIDTH=8,SUBSET_XMIN=0,SUBSET_XMAX=8,SUBSET_YMIN=0,SUBSET_YMAX=8,ORBIT_DIRECTION='ASCENDING',relative_orbit=11)
            with h5py.File(native/'geometryRadar.h5','w') as g:
                g.attrs.update(attrs)
                for k,a in {'longitude':x,'latitude':y,'height':dem,'incidenceAngle':inc,'azimuthAngle':azi}.items():g[k]=a.reshape(8,8)
            with h5py.File(native/'slcStack.h5','w') as g:g.attrs.update(attrs);g['date']=np.array(calendar,dtype='S8');g.create_dataset('slc',shape=(16,8,8),dtype='complex64')
        with h5py.File(folder/'spatial.h5','w') as h:
            values={'point_id':ids,'X_original':x,'Y_original':y,'X_geocorr':xx,'Y_geocorr':yy,'height':z,'dem':dem,'dem_error':de,'incidence_angle_deg':inc,'azimuth_angle_deg':azi,'horizontal_shift_m':np.hypot(dx,dy),'geolocation_status':np.repeat('provisional_method_a',n),'selected_by_building':np.ones(n,bool),'structural_fit_member':fit,'index_point_ids':ids[order],'index_rows':order}
            for k,a in values.items():put(h,k,a)
            for variant in ['source_original','source_thermal']:
                g=h.create_group(variant)
                for k,a in attributes.items():put(g,k,a)
            g=h.create_group('memberships')
            for k,a in {'row_index':np.arange(n),'building_id':np.repeat(building,n),'fit_member':fit,'test_duplicate_selection':np.zeros(n,bool),'selection_source':np.repeat('controlled unit records',n)}.items():put(g,k,a)
        with h5py.File(folder/'timeseries.h5','w') as h:
            for variant,values in [('original',raw),('thermal_corrected',corrected)]:
                g=h.create_group(variant)
                for k,a in {'point_id':ids,'dates':calendar,'values':values,'index_point_ids':ids[order],'index_rows':order}.items():put(g,k,a)
        with h5py.File(folder/'structures.h5','w') as h:
            g=h.create_group(building);g.attrs['model_summary.json']=json.dumps({'model':'linear','joint':joint,'parameters':{'vU':-2.,'gU':-.04,**({'thetaE':40.} if joint else {})}})
            p=g.create_group('point_fit_'+track);p.attrs['source']='controlled unit records'
            for k,a in {'point_id':ids[fit],'observed_final_mm':corrected[fit,-1],'uniform_final_mm':uniform[fit,-1],'height_final_mm':height[fit,-1],'ew_final_mm':east[fit,-1],'prediction_final_mm':corrected[fit,-1],'residual_final_mm':np.zeros(fit.sum())}.items():put(p,k,a)
            p=g.create_group('mean_timeseries_'+track)
            for k,a in {'date':dates.strftime('%Y-%m-%d'),'observed_mm':corrected[fit].mean(axis=0),'uniform_mm':uniform[fit].mean(axis=0),'height_mm':height[fit].mean(axis=0),'ew_mm':east[fit].mean(axis=0),'prediction_mm':corrected[fit].mean(axis=0),'residual_mm':np.zeros(16)}.items():put(p,k,a)
        metadata={'REF_LAT':25.,'REF_LON':-80.}
        manifest={'dataset_id':name,'variants':{v:{'dates':calendar,'count':n} for v in ['original','thermal_corrected']},'original_available':True,'source_metadata':{'original':metadata,'thermal_corrected':metadata},'pair_geometry_mismatches':0,'vertical_reference_status':'controlled','units':'LOS mm','los_sign':'controlled'}
        (folder/'manifest.json').write_text(json.dumps(manifest));catalog[name]={'dataset_id':name,'track':track,'region':'Unit','directory':'regional/'+name}
    (root/'processed/buildings').mkdir();(root/'processed/buildings/catalog.json').write_text(json.dumps({'FixtureJoint':[{'dataset_id':'Unit_ASC'},{'dataset_id':'Unit_DESC'}],'FixtureSingle':[{'dataset_id':'UnitSingle_DESC'}]}))
    return catalog
