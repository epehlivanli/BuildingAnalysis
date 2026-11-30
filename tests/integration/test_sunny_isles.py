"""Opt-in integration checks for the restricted local Sunny Isles demonstration."""
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest
import h5py
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from viewer.backend import data_access as d,science as science
from correct_geolocation import RASTERS,read_native
NAMES=['Ritz_Carlton_Residences','Estates_at_Acqualina_North','Estates_at_Acqualina_South','Trump_Royale','Turnberry_Ocean_Club']
COUNTS={'ASC':[(725,725,0),(174,174,0),(340,340,0),(277,277,0),(563,563,0)],'DESC':[(1152,1077,75),(227,189,38),(444,401,43),(238,237,1),(311,275,36)]}
RESEARCH=Path(os.environ['BUILDINGANALYSIS_RESEARCH_ROOT']) if os.environ.get('BUILDINGANALYSIS_RESEARCH_ROOT') else None

def compare(a,b):
    if a.dtype.kind in 'OUS' or b.dtype.kind in 'OUS':np.testing.assert_array_equal(a.astype(str),b.astype(str))
    else:np.testing.assert_array_equal(a,b)

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

class RealDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT/'data/sunny_isles/processed/index/catalog.json').is_file():raise unittest.SkipTest('Authorized local Sunny Isles example is not installed')
        cls.paths=list((ROOT/'data/sunny_isles/processed').rglob('*.h5'));cls.hashes={p:digest(p) for p in cls.paths}
    @classmethod
    def tearDownClass(cls):
        for p,v in cls.hashes.items():
            if digest(p)!=v:raise AssertionError('Query changed demo store')
    def test_complete_populations_models_closure_references(self):
        self.assertEqual(set(d.buildings()),set(NAMES))
        for i,name in enumerate(NAMES):
            result=science.building_analysis(name,{})
            for dataset in result['datasets']:
                track=dataset['track'];self.assertEqual(tuple(dataset['counts'][k] for k in ['selected','fitted','excluded']),COUNTS[track][i])
                self.assertEqual(dataset['model']['model'],'linear');self.assertIs(dataset['model']['joint'],True)
                decomp=dataset['decomposition'];self.assertTrue(decomp['closure']['passes']);self.assertLessEqual(decomp['closure']['maximum_error_mm'],1e-4);self.assertEqual(len(decomp['components']),5)
                self.assertEqual(decomp['reference_start'],'2022-09-29' if track=='ASC' else '2022-09-01');self.assertEqual(decomp['reference_end'],'2026-06-13' if track=='ASC' else '2026-05-27')
                self.assertEqual(dataset['analysis_population'],COUNTS[track][i][0]);self.assertFalse(dataset['population_is_map_sample'])
    def test_available_observations_and_exact_point_queries(self):
        for dataset in d.CATALOG:
            m=d.manifest(dataset);self.assertFalse(m['original_available']);self.assertEqual(set(m['variants']),{'thermal_corrected'})
            with h5py.File(d.directory(dataset)/'timeseries.h5','r') as h:
                g=h['thermal_corrected'];ids=g['point_id'].asstr()[:];date=str(g['dates'].asstr()[3]);choose=list(ids[[0,len(ids)//2,-1]])[::-1]
                epoch=science.epoch(dataset,{'date':date,'ids':','.join(choose)})
                for pid,value in zip(choose,epoch['values']):
                    ts=d.timeseries(dataset,pid);self.assertEqual(value,ts['observations']['thermal_corrected']['values'][3]);self.assertFalse(ts['removed_displacement']['available'])
                    detail=d.detail(dataset,pid);self.assertEqual(detail['height'],detail['dem_error']-detail['dem'])
            self.assertFalse(science.epoch(dataset,{'date':'19990101','ids':','.join(choose)})['available'])
            self.assertEqual(d.spatial(dataset,{'limit':'1000'})['displayed'],1000)
            self.assertFalse(science.thermal_archive.temperature(dataset)['temperature_series'])
    @unittest.skipUnless(RESEARCH,'Set BUILDINGANALYSIS_RESEARCH_ROOT for full source comparison')
    def test_every_spatial_observation_membership_and_archived_record(self):
        for dataset,entry in d.CATALOG.items():
            track=entry['track'];source=RESEARCH/'3D/data/processed/regional'/('SunnyIsles_'+track);target=d.directory(dataset)
            with h5py.File(source/'spatial.h5','r') as a,h5py.File(target/'spatial.h5','r') as b:
                original_ids=a['point_id'].asstr()[:];ids=b['point_id'].asstr()[:];wanted=set(ids);rows=np.flatnonzero(np.isin(original_ids,ids));compare(original_ids[rows],ids)
                def walk(x,y):
                    self.assertEqual(set(x),set(y))
                    for k,v in x.items():
                        if k in ('index_point_ids','index_rows','memberships','selected_by_building','structural_fit_member'):continue
                        if isinstance(v,h5py.Group):walk(v,y[k])
                        else:compare(v.asstr()[rows] if v.dtype.kind in 'OS' else v[rows],y[k].asstr()[:] if y[k].dtype.kind in 'OS' else y[k][:])
                walk(a,b);m=a['memberships'];mask=np.isin(m['building_id'].asstr()[:],NAMES);mapping={int(old):new for new,old in enumerate(rows)}
                for k,v in m.items():
                    value=v.asstr()[:][mask] if v.dtype.kind in 'OS' else v[:][mask]
                    if k=='row_index':value=np.array([mapping[int(i)] for i in value])
                    compare(value,b['memberships'][k].asstr()[:] if v.dtype.kind in 'OS' else b['memberships'][k][:])
            with h5py.File(source/'timeseries.h5','r') as a,h5py.File(target/'timeseries.h5','r') as b:
                self.assertEqual(set(a),set(b))
                for variant,g in a.items():
                    vrows=np.flatnonzero(np.isin(g['point_id'].asstr()[:],ids));compare(g['values'][vrows,:],b[variant]['values'][:]);compare(g['dates'].asstr()[:],b[variant]['dates'].asstr()[:]);compare(g['point_id'].asstr()[vrows],b[variant]['point_id'].asstr()[:])
            with h5py.File(source/'structures.h5','r') as a,h5py.File(target/'structures.h5','r') as b:
                for name in NAMES:
                    self.assertEqual(dict(a[name].attrs),dict(b[name].attrs))
                    for table,g in a[name].items():
                        self.assertEqual(dict(g.attrs),dict(b[name][table].attrs))
                        for col,v in g.items():compare(v.asstr()[:] if v.dtype.kind in 'OS' else v[:],b[name][table][col].asstr()[:] if v.dtype.kind in 'OS' else b[name][table][col][:])
            # Exact native cell metadata, all selected points; no cropped grid or remapped identity.
            config=json.loads((RESEARCH/'3D/configs/datasets.json').read_text());native=next(x for x in config['datasets'] if x.get('active') and x['dataset_id']==dataset)
            with h5py.File(RESEARCH/native['geometry'],'r') as a,h5py.File(target/'spatial.h5','r') as b:
                rc=np.column_stack([b['radar_row'][:],b['radar_column'][:]]);values=read_native(a,rc,np.ones(len(rc),bool))
                for j,key in enumerate(['X_original','Y_original','dem','incidence_angle_deg','azimuth_angle_deg']):np.testing.assert_allclose(values[:,j],b[key][:],rtol=0,atol=1e-8 if j<2 else 1e-5)
            csvpath=ROOT/'data/sunny_isles'/('ascending' if track=='ASC' else 'descending')/('TSX_'+track+'.csv');frame=pd.read_csv(csvpath,dtype={'point_id':str},float_precision='round_trip')
            with h5py.File(target/'timeseries.h5','r') as h:
                g=h['thermal_corrected'];f=frame.set_index('point_id').loc[g['point_id'].asstr()[:]];compare(f[['D'+x for x in g['dates'].asstr()[:]]].to_numpy(float),g['values'][:])
            for name in NAMES:
                original=RESEARCH/'Building_Info/building_points/ASC-DESC'/(name+'.csv');copy=ROOT/'data/sunny_isles/building_points'/original.name;self.assertEqual(original.read_bytes(),copy.read_bytes())

REFIT=Path(os.environ['BUILDINGANALYSIS_REFIT_ROOT']) if os.environ.get('BUILDINGANALYSIS_REFIT_ROOT') else None
class ArchiveRefitTests(unittest.TestCase):
    @unittest.skipUnless(REFIT,'Set BUILDINGANALYSIS_REFIT_ROOT to separately generated validation fits')
    def test_native_cells_and_all_fitted_components_match_archive(self):
        for building in NAMES:
            archive=ROOT/'data/sunny_isles/results_joint'/building
            for track in ['ASC','DESC']:
                a=pd.read_csv(archive/f'point_fit_{track}.csv',dtype={'point_id':str});b=pd.read_csv(REFIT/building/f'point_fit_{track}.csv',dtype={'point_id':str})
                self.assertEqual(list(a.point_id),list(b.point_id));cols=[c for c in a if c.endswith('_final_mm')]
                self.assertLessEqual(float(np.max(np.abs(a[cols].to_numpy()-b[cols].to_numpy()))),1e-4)
                a=pd.read_csv(archive/f'selected_points_{track}.csv');b=pd.read_csv(REFIT/building/f'selected_points_{track}.csv')
                np.testing.assert_array_equal(a[['geometry_row','geometry_col']].to_numpy(),b[['geometry_row','geometry_col']].to_numpy())

if __name__=='__main__':unittest.main()
