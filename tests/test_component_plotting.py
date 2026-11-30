"""Presentation regressions without fitting models or accessing research data."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import plot_structure_analysis_components as plotting

class ComponentPlottingTests(unittest.TestCase):
    def test_missing_photos_keep_name_without_placeholder(self):
        for draw in [plotting.draw_building_image,plotting.draw_building_header_side]:
            for path in [None,'unavailable_building_photo.png']:
                fig,ax=plt.subplots()
                try:
                    draw(ax,path,'Example Building')
                    self.assertEqual(len(ax.child_axes),0)
                    self.assertFalse(any('NO IMAGE' in text.get_text() for text in ax.texts))
                    self.assertTrue(any('Example' in text.get_text() for text in ax.texts))
                    self.assertFalse(ax.get_frame_on())
                finally:plt.close(fig)

    def test_both_layouts_export_source_values_scales_and_correct_components(self):
        for joint in [False,True]:
            for layout in ['buildings-x','buildings-y']:
                with self.subTest(joint=joint,layout=layout),TemporaryDirectory() as directory:
                    frame=pd.DataFrame({'_plot_x':[0.2,0.5,0.8],'_plot_y':[0.2,0.4,0.6],
                        'observed_final_mm':[-12.,0.,12.],'uniform_final_mm':[-3.,0.,3.],
                        'height_final_mm':[-6.,0.,6.],'ew_final_mm':[-1.,0.,1.],
                        'residual_final_mm':[-2.,0.,2.]})
                    building={'joint':joint,'name':'Example Building','image_path':None,
                        'combined':frame,'track_frames':{'DESC':frame},'extent':[0,1,0,1]}
                    output=Path(directory)/'components.png'
                    with patch.object(plotting,'load_all_buildings',return_value=[building]),patch.object(plt,'close'):
                        plotting.make_figure([],output,layout=layout,no_basemap=True,
                            fig_width=24,header_height=.8,map_row_height=2,row_spacing=.2,
                            component_label_fontsize=14,total_vmin=-30,total_vmax=30,
                            uniform_vmin=-30,uniform_vmax=30,height_vmin=-30,height_vmax=30,
                            tilt_vmin=-30,tilt_vmax=30,residual_vmin=-20,residual_vmax=20,dpi=35)
                        fig=plt.gcf()
                    try:
                        maps=[ax for ax in fig.axes if ax.collections and ax.collections[0].get_array() is not None and len(ax.collections[0].get_array())==3]
                        keys=['total','uniform','height']+(['tilt'] if joint else [])+['residual']
                        self.assertEqual(len(maps),len(keys))
                        for ax,key in zip(maps,keys):
                            scatter=ax.collections[0]
                            np.testing.assert_array_equal(scatter.get_array(),plotting.component_values(frame,key))
                            self.assertEqual(scatter.cmap.name,'jet')
                            self.assertEqual(scatter.get_clim(),(-20,20) if key=='residual' else (-30,30))
                        self.assertTrue(output.read_bytes().startswith(b'\x89PNG'))
                        self.assertTrue(output.with_suffix('.pdf').read_bytes().startswith(b'%PDF'))
                        self.assertFalse(any('NO IMAGE' in t.get_text() for ax in fig.axes for t in ax.texts))
                        if layout=='buildings-y':
                            labels=[ax.get_xlabel() for ax in fig.axes if ax.get_xlabel()]
                            self.assertEqual(len(labels),len(keys))
                            expected=[c[3] for c in plotting.COMPONENTS if joint or c[0]!='tilt']
                            self.assertEqual([' '.join(t.split()) for t in labels],expected)
                    finally:plt.close(fig)
