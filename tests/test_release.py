"""Portable numerical regression; ephemeral controlled records, no research inputs."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from viewer.backend import data_access as d,science as s
from viewer.backend.main import response
import structure_analysis as model
from correct_geolocation import offsets,forward
from _fixtures import make_fixture
from tempfile import TemporaryDirectory
from unittest.mock import patch


class StructuralTests(unittest.TestCase):
    def tracks(self,joint,kind='linear'):
        tracks=[];t0=pd.Timestamp('2020-01-01')
        for i,(name,e) in enumerate([('ASC',.55),('DESC',-.55)] if joint else [('DESC',-.55)]):
            z=np.linspace(5,205,40);u=np.full(40,.83);dates=pd.date_range(t0+pd.Timedelta(days=i*6),periods=16,freq='60D')
            tr=dict(name=name,z=z,u=u,e=np.full(40,e),dates=dates,joint=joint)
            terms,_,elapsed,t,a=model.design(tr,kind,t0)
            height=(-.04*z[:,None]*u[:,None]*elapsed if kind=='linear' else -.04*z[:,None]*u[:,None]*3*(np.exp(-a/3)-np.exp(-t/3)))
            tr['y']=-2*terms[0]+height+(40*terms[-1] if joint else 0)
            tracks.append(tr)
        return tracks
    def test_single_and_joint_parameter_recovery_and_closure(self):
        for joint in [False,True]:
            tracks=self.tracks(joint);params,components,fit=model.fit_model(tracks,'linear')
            self.assertTrue(fit.success);self.assertAlmostEqual(params['vU'],-2.,places=8);self.assertAlmostEqual(params['gU'],-.04,places=8)
            self.assertEqual('thetaE' in params,joint)
            if joint:self.assertAlmostEqual(params['thetaE'],40.,places=8)
            for tr in tracks:
                c=components[tr['name']];np.testing.assert_allclose(tr['y'],c['uniform']+c['height']+c['ew']+c['residual'],atol=1e-12)
                if not joint:np.testing.assert_array_equal(c['ew'],np.zeros_like(c['ew']))
    def test_exponential_recovery(self):
        params,comp,fit=model.fit_model(self.tracks(True,'exponential'),'exponential')
        self.assertTrue(fit.success)
        for key,value in {'vU':-2.,'s0':-.04,'tau':3.,'thetaE':40.}.items():self.assertAlmostEqual(params[key],value,places=6)
    def test_identity_selection_reordered_and_missing(self):
        frame=pd.DataFrame({'point_id':['003','9007199254740993','8'],'X':[1,2,3]})
        selected=pd.DataFrame({'track':['ASC','ASC'],'_id':['8','003']})
        result=model.selection_for_track(frame,selected,'ASC');self.assertEqual(list(result.point_id),['8','003'])
        selected.loc[0,'_id']='missing'
        with self.assertRaises(ValueError):model.selection_for_track(frame,selected,'ASC')
    def test_prepare_filters_without_interpolation(self):
        import h5py
        folder=ROOT/'.cache/tests';folder.mkdir(parents=True,exist_ok=True);path=folder/'stack.h5'
        with h5py.File(path,'w') as h:h['date']=np.array([b'20200101',b'20200201',b'20200301'])
        frame=pd.DataFrame({'point_id':['1','2'],'dem_error':[10,20],'dem':[-2,-2],'los_E':[.5,.5],'los_U':[.8,.8],'D20200101':[2,2],'D20200201':[3,np.nan],'D20200301':[4,4]})
        tr=model.prepare(frame,path,'dem_error_minus_dem','ASC');self.assertEqual(list(tr['frame'].point_id),['1']);np.testing.assert_array_equal(tr['y'],[[0,1,2]]);np.testing.assert_array_equal(tr['z'],[12])


class ViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT/'.cache/tests').mkdir(parents=True,exist_ok=True)
        cls.temporary=TemporaryDirectory(dir=ROOT/'.cache/tests')
        cls.fixture_root=Path(cls.temporary.name)
        catalog=make_fixture(cls.fixture_root)
        cls.patches=[patch.object(d,'DATA_ROOT',cls.fixture_root/'processed'),patch.object(d,'CATALOG',catalog)]
        for p in cls.patches:p.start()
        d.manifest.cache_clear();s._analysis.cache_clear()
        cls.paths=[p for name in d.CATALOG for p in d.directory(name).glob('*.h5')]
        cls.before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in cls.paths}
    @classmethod
    def tearDownClass(cls):
        for p,value in cls.before.items():
            if hashlib.sha256(p.read_bytes()).hexdigest()!=value:raise AssertionError('Query altered store: '+str(p))
        for p in reversed(cls.patches):p.stop()
        d.manifest.cache_clear();s._analysis.cache_clear();cls.temporary.cleanup()
    def test_input_schemas_and_source_values(self):
        for name in d.CATALOG:
            frame=pd.read_csv(self.fixture_root/'source'/name/'thermal_corrected.csv',dtype={'point_id':str})
            self.assertTrue({'point_id','X','Y','dem','dem_error'}.issubset(frame))
            self.assertEqual(len(frame),64)
            for pid in ['0','15','63']:
                actual=d.timeseries(name,pid)['observations']['thermal_corrected'];row=frame.loc[frame.point_id==pid].iloc[0]
                self.assertEqual(actual['dates'],[c[1:] for c in frame if c.startswith('D') and len(c)==9])
                np.testing.assert_allclose(actual['values'],row[['D'+day for day in actual['dates']]].to_numpy(float),rtol=0,atol=2e-14)
    def test_complete_populations_exclusions_closure_and_applicability(self):
        for building,total,joint in [('FixtureJoint',128,True),('FixtureSingle',64,False)]:
            r=s.building_analysis(building,{})
            self.assertEqual(r['selected_total'],total);self.assertFalse(r['rendering_limit_applies_to_analysis'])
            for ds in r['datasets']:
                self.assertEqual(ds['counts'],dict(selected=64,fitted=63,excluded=1));dec=ds['decomposition'];self.assertTrue(dec['closure']['passes']);self.assertEqual(len(dec['components']),5 if joint else 4)
                response=s.component_values(ds['dataset_id'],{'building':building,'field':'observed_final_mm','ids':'0,1'})
                self.assertIsNone(response['values'][0]);self.assertIsNotNone(response['values'][1])
    def test_exact_native_dates_and_removed_displacement(self):
        for ds in d.CATALOG:
            date=d.manifest(ds)['variants']['thermal_corrected']['dates'][3];r=s.epoch(ds,{'date':date,'ids':'63,1'})
            self.assertEqual(r['point_ids'],['63','1'])
            for pid,v in zip(r['point_ids'],r['values']):self.assertEqual(v,d.timeseries(ds,pid)['observations']['thermal_corrected']['values'][3])
            self.assertFalse(s.epoch(ds,{'date':'19990101','ids':'1'})['available'])
            ts=d.timeseries(ds,'1');self.assertTrue(ts['removed_displacement']['available']);np.testing.assert_allclose(ts['removed_displacement']['values'],np.array(ts['observations']['original']['values'])-ts['observations']['thermal_corrected']['values'])
    def test_geolocation_exact_xyz_and_sampling_identity(self):
        for ds in d.CATALOG:
            point=d.detail(ds,'15');east,north=offsets(point['dem_error'],point['incidence_angle_deg'],point['azimuth_angle_deg']);x,y=forward(point['X_original'],point['Y_original'],east,north)
            self.assertEqual(point['height'],point['dem_error']-point['dem']);self.assertEqual(point['X_geocorr'],float(x));self.assertEqual(point['Y_geocorr'],float(y))
            r=d.spatial(ds,{'limit':'10','attribute':'height'})
            self.assertEqual(len(r['points']),10)
            for p in r['points']:self.assertEqual(p[1:4],[d.detail(ds,p[0])[c] for c in ['X_geocorr','Y_geocorr','height']])
    def test_api_bounds_unknowns_and_budget(self):
        self.assertEqual(response('datasets/unknown','')[0],404)
        self.assertEqual(response('datasets/Unit_ASC/points','limit=1001')[0],400)
        self.assertEqual(response('datasets/Unit_ASC/epoch','ids='+','.join(str(i) for i in range(1001)))[0],400)
        self.assertEqual(response('datasets/Unit_ASC/points/..','')[0],400)
        self.assertEqual(response('config','')[0],200)
    def test_order_independent_display_sample(self):
        n=600;x=np.linspace(-80.2,-80.1,n);y=np.sin(np.arange(n))*.01+25.;z=np.arange(n)%137-20;ids=np.array([str(i) for i in range(n)]);rows=np.arange(n)
        a=d.display_sample(rows,x,y,z,ids,100);p=np.random.default_rng(17).permutation(n);b=d.display_sample(rows,x[p],y[p],z[p],ids[p],100)
        self.assertEqual(set(ids[a]),set(ids[p][b]));self.assertEqual(len(a),100)


class CLITests(unittest.TestCase):
    def test_public_entrypoints_help(self):
        env=dict(os.environ,MPLCONFIGDIR=str(ROOT/'.cache/matplotlib'),MPLBACKEND='Agg',PYTHONDONTWRITEBYTECODE='1')
        for name in ['select_building_points','structure_analysis','plot_structure_analysis_components','plot_building_component_timeseries','building_thermal_expansion_analysis','correct_geolocation','prepare_insar_data','run_viewer']:
            r=subprocess.run([sys.executable,str(ROOT/'scripts'/(name+'.py')),'--help'],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,(name,r.stderr));self.assertIn('usage:',r.stdout)



class AdditionalTests(unittest.TestCase):
    def test_selection_source_alias_keeps_original_provenance(self):
        import prepare_insar_data as preparation
        with TemporaryDirectory(dir=ROOT/'.cache/tests') as name:
            root=Path(name)
            pd.DataFrame({'point_id':['42'],'track':['ASC'],'source_file':['original_long.csv']}).to_csv(root/'Building.csv',index=False)
            dataset={'track':'ASC','active_csv_pair':{'thermal_corrected':'TSX_ASC.csv'},'selection_source_filename':'original_long.csv','building_selections':[{'selection':'Building.csv'}],'structural_results':[],'selection_manifests':[]}
            with patch.object(preparation,'INPUT_ROOT',root):records,missing=preparation.membership(dataset,np.array(['42']),root)
            self.assertEqual(len(records),1);self.assertEqual(records[0][:3],(0,'Building',False));self.assertEqual(missing,[])

    def test_building_selector_preserves_lexical_identity(self):
        import select_building_points as selector
        folder=ROOT/'.cache/tests';folder.mkdir(parents=True,exist_ok=True);path=folder/'selection_source.csv'
        pd.DataFrame({'point_id':['003','9007199254740993'],'X':[-80.,-80.001],'Y':[25.,25.001],'dem':[-2.,-2.],'dem_error':[8.,18.]}).to_csv(path,index=False)
        frame=selector.load_points(path,'DESC');chosen=selector.prepare_output(frame,'Example')
        self.assertEqual(list(chosen.point_id),['003','9007199254740993']);self.assertEqual(list(chosen.track),['DESC','DESC'])
        np.testing.assert_array_equal(frame.height_m,[10.,20.])

    def test_thermal_apparent_coefficient_recovery(self):
        import building_thermal_expansion_analysis as thermal
        # Exercise the archived source regression, with synthetic known LOS response.
        x=np.linspace(10,200,40);y=.2+1000*.83*1e-5*x
        frame=pd.DataFrame({'height_m':x,'lU':np.full(len(x),.83),'thermal_coeff_mm_C':y})
        # Source fit helper expects its own explicitly documented derived predictor.
        predictor=1000*.83*x
        fit=thermal.linear_fit(predictor,y)
        self.assertAlmostEqual(fit['slope'],1e-5,places=12)
        self.assertAlmostEqual(fit['intercept'],.2,places=12)
    def test_geolocation_cli_preserves_observations(self):
        (ROOT/'.cache/tests').mkdir(parents=True,exist_ok=True)
        temporary=TemporaryDirectory(dir=ROOT/'.cache/tests');self.addCleanup(temporary.cleanup)
        folder=Path(temporary.name);make_fixture(folder)
        source=folder/'source/Unit_ASC/thermal_corrected.csv'
        before=source.read_bytes();target=ROOT/'.cache/tests/geocorr.csv'
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():target.unlink()
        r=subprocess.run([sys.executable,str(ROOT/'scripts/correct_geolocation.py'),str(source),'--adoption-reference','synthetic-regression','--out',str(target)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        a=pd.read_csv(source,dtype={'point_id':str},float_precision='round_trip');b=pd.read_csv(target,dtype={'point_id':str},float_precision='round_trip')
        self.assertEqual(list(b.columns),list(a.columns)+['X_geocorr','Y_geocorr']);pd.testing.assert_frame_equal(a,b[a.columns],check_exact=False,rtol=0,atol=2e-14)
        self.assertEqual(before,source.read_bytes())

if __name__=='__main__':unittest.main()
