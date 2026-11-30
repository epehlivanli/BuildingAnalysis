"""Numerical and policy tests retained from the research implementation."""
import sys, json, unittest
from pathlib import Path
import h5py
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from correct_geolocation import *
from validate_geolocation import synthetic_validation
CFG=json.loads((Path(__file__).resolve().parents[1]/'viewer/configs/geolocation.json').read_text())
class GeolocationTests(unittest.TestCase):
    def test_phase2a_numerical_agreement_range_and_geodesic(self):
        result = synthetic_validation()
        self.assertEqual(result["cases"],10)
        self.assertLess(result["max_linear_range_residual_m"],1e-10)
        self.assertLess(result["max_geodesic_roundtrip_error_m"],1e-7)

    def test_signs_wrap_decomposition_and_zero_is_exact(self):
        e,n = offsets(np.array([100,100,-100,-100]),[20.121,44,20.121,44],
                      [-258.991,-100,-258.991,-100])
        np.testing.assert_allclose(e, [267.929716,-101.979828,-267.929716,101.979828],atol=1e-6)
        self.assertTrue(np.all(n[:2]>0))
        np.testing.assert_allclose(n[:2],-n[2:])
        np.testing.assert_allclose(offsets(100,20.121,-258.991),offsets(100,20.121,101.009))
        x,y,*_ = correct("synthetic",-80.1312345,25.9412345,0,44,-100)
        self.assertEqual((float(x),float(y)),(-80.1312345,25.9412345))

    def test_nonfinite_and_unsupported_input(self):
        for case in [(None,44,-100),(4,np.nan,-100),(3,0,-100),(3,90,-100),(3,44,np.inf)]:
            with self.subTest(case=case),self.assertRaises(ValueError):
                offsets(*case)
        with self.assertRaises(ValueError):
            correct("synthetic",np.nan,25.94,100,44,-100)

    def test_indices_prefer_hdf5_and_missing_does_not_fall_back(self):
        native,found = radar_indices([0,5,11,-1],4)
        np.testing.assert_array_equal(native,[[0,0],[1,1],[2,3],[-1,3]])
        np.testing.assert_array_equal(found,[True,True,True,False])
        native,found = radar_indices([1,2,3],2,{"point_id":np.array([1,3,3]),
                                              "coord_xy":np.array([[3,3],[0,0],[0,0]])})
        np.testing.assert_array_equal(native,[[3,3],[-1,-1],[-1,-1]])
        np.testing.assert_array_equal(found,[True,False,False])

    def test_grid_metadata_mismatch_and_per_point_failures(self):
        with h5py.File("geometry",driver="core",backing_store=False,mode="w") as g, \
                h5py.File("stack",driver="core",backing_store=False,mode="w") as s:
            for h in (g,s):
                h.attrs.update(LENGTH=1,WIDTH=2,SUBSET_XMIN=2,SUBSET_XMAX=4,
                               SUBSET_YMIN=3,SUBSET_YMAX=4,ORBIT_DIRECTION="ASCENDING",
                               relative_orbit=135)
            for name,vals in zip(RASTERS,([-80,-81],[25,26],[-20,-21],[20,44],[101,-100])):
                g[name] = [vals]
            s.create_dataset("slc",shape=(1,1,2),dtype="f4")
            dataset = {"track":"ASC","relative_orbit":135}
            self.assertEqual(grid_shape(s,g,dataset),(1,2))
            g.attrs["SUBSET_XMAX"] = 5
            with self.assertRaisesRegex(ValueError,"dimensions"):
                grid_shape(s,g,dataset)
            idx = np.array([[0,0],[0,2],[0,1],[0,0],[0,0],[0,0]])
            csv_values = np.array([[-80,25,-20],[-80,25,-20],[-80,26,-21],
                                   [-80,25,-22],[np.nan,25,-20],[-80,25,-20]])
            flags,_ = association_flags(idx,np.ones(6,bool),(1,2),g,csv_values,CFG,
                                         {4:np.array([-259,0,0,0,0,111])})
            self.assertEqual(list(flags),["match","radar_index_out_of_bounds","native_xy_mismatch",
                                          "native_dem_mismatch","nonfinite_geometry","native_angle_mismatch"])

    def test_residual_approval_and_double_correction(self):
        inputs = [{"path":"native.csv","size":10,"mtime_ns":1}]
        approval = {"baseline_inputs":inputs,"baseline_verified":True,"baseline_evidence":"survey lineage",
                    "horizontal_crs_evidence":"verified WGS84","independent_control_evidence":"control test",
                    "angular_evidence":"verified angles",
                    "residual":{"column":"physical_residual","sign":1,"units":"m","convention":"signed DEM residual",
                                "evidence":"elevation reference audit","common_vertical_reference":"verified common frame",
                                "verified":True}}
        for mode in ("experimental","validated"):
            p = research_policy(mode,False,{},inputs)
            with self.assertRaises(ValueError):
                correct(mode,-80,25,5,44,-100,policy=p)
        self.assertEqual(research_policy("experimental",False,approval,inputs).output_status,
                         "blocked_experiment_not_authorized")
        approval["residual"]["researcher_approval_reference"] = "test approval"
        for mode in ("experimental","validated"):
            p = research_policy(mode,False,approval,inputs)
            self.assertEqual(p.output_status,mode)
            self.assertTrue(np.isfinite(correct(mode,-80,25,5,44,-100,policy=p)[0]))
            for fields,meta in ((["X_geocorr"],{}),([],{"geolocation_corrected":True}),
                                (["method_version"],{})):
                prior,_ = correction_evidence(fields,meta)
                self.assertEqual(research_policy(mode,prior,approval,inputs).output_status,
                                 "blocked_prior_correction")
        self.assertFalse(correction_evidence([],{"processing":{"correct_geo":False}})[0])
        approval["baseline_verified"] = False
        self.assertEqual(research_policy("validated",False,approval,inputs).output_status,
                         "blocked_validated_requirements")
        approval["residual"]["column"] = "height"
        self.assertEqual(research_policy("experimental",False,approval,inputs).output_status,
                         "blocked_residual_unresolved")
        self.assertEqual(research_policy("validated",False,approval,[{"path":"different"}]).baseline,
                         "native_history_unresolved")

    def test_sensitivity_matches_phase2a(self):
        along,cross = sensitivity(100,20.121,CFG["sensitivity_scenario"])
        self.assertAlmostEqual(along,15.512523165025247)
        self.assertAlmostEqual(cross,4.763925279038316)

