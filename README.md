# BuildingAnalysis

## Software overview

Scientific Python tools for selecting building persistent scatterers, fitting single-track and joint ascending/descending InSAR deformation models, plotting structural components, and inspecting observations in a local 3D InSAR Explorer.

## Installation

The Python 3.10 pip installation has been validated in a fresh virtual environment:

```bash
git clone https://github.com/epehlivanli/BuildingAnalysis.git
cd BuildingAnalysis
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/run_viewer.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) to explore the included Sunny Isles data. No structural fitting or viewer-data preparation is needed.

Dependencies are NumPy, pandas, SciPy, h5py, Matplotlib, pyproj, Pillow and contextily. Keep **`numpy>=1.26,<2`** to preserve the reference native-geometry lookup behavior. A minsar, SARvey or MintPy installation is not required for these downstream tools.

Conda is an alternative, but installation remains unverified because conda-forge downloads failed:

```bash
conda env create -f environment.yml
conda activate buildinganalysis
```

The viewer uses a standard-library HTTP server; FastAPI and uvicorn are optional. ArcGIS SDK **4.32**, Plotly **2.35.2**, basemaps and streamed building services need internet access. Node.js is required only for JavaScript tests.

## Input data requirements

| Input | Required fields or datasets | Units and conventions |
|---|---|---|
| Displacement CSV | `point_id`, `X`, `Y`, `dem`, `dem_error`, at least three `DYYYYMMDD` columns | WGS84 longitude/latitude in degrees; heights in m; LOS displacement in mm |
| Optional CSV attributes | `coherence`, `velocity`, `thermal_coeff_mm_C` | Unitless coherence; mm/year velocity; LOS mm/°C response |
| Building selection CSV | `track`, `point_id` | `ASC` or `DESC`; IDs remain scoped to their dataset and track |
| Native `geometryRadar.h5` | `longitude`, `latitude`, `incidenceAngle`, `azimuthAngle`; also `height` for native-grid correction/preparation | Original radar grid, subset association and native angle conventions in degrees |
| Native `slcStack.h5` | `date`, acquisition timing and applicable grid/orbit metadata | Original acquisition calendar and native grid association |

No displacement-unit conversion or temporal interpolation is applied. The default elevation is:

```text
height = dem_error - dem
```

Structural fitting normally locates geometry and stack files in the CSV processing directory's sibling `inputs/` folder. Otherwise supply `--asc-geometry`, `--desc-geometry`, `--asc-stack` and `--desc-stack` explicitly. Each track requires its own matching native inputs; the example paths below do not imply shared geometry.

The compact Sunny Isles `acquisitions.h5` files contain original dates and timing metadata, without SLC samples. They support structural timing through explicit stack arguments, but **refitting still requires external native geometry**. Native-grid geolocation and data preparation require their original grid/stack associations. Do not crop, reshape or renumber grids to fit a compact CSV.

## Building point selection

```bash
python scripts/select_building_points.py \
    --asc data/ascending/TSX_ASC.csv \
    --desc data/descending/TSX_DESC.csv \
    --basemap esri-gray \
    --building "Example Building" \
    --bbox 25.790:25.767,-80.202:-80.181 \
    --out-dir building_points
```

The bbox format is `LATMIN:LATMAX,LONMIN:LONMAX`; either order within each pair is accepted. It restricts candidate points before polygon selection. For the local Sunny Isles example, use:

```bash
python scripts/select_building_points.py \
    --asc data/sunny_isles/ascending/TSX_ASC.csv \
    --desc data/sunny_isles/descending/TSX_DESC.csv \
    --basemap esri-gray --building "Ritz Review" \
    --bbox 25.920:25.925,-80.128:-80.116 \
    --out-dir outputs/building_points_review
```

Zoom/pan first, then press **S** to activate polygon selection and **Enter** to accept. **R** clears/redraws, **B** refreshes the basemap, and **Q** skips a track. Use `--tracks DESC --desc FILE` for DESC only. Outputs are `<building>.csv`, `<building>_selection_polygons.csv` and `buildings_manifest.csv`; point IDs are preserved. Replacing an existing selection requires `--overwrite`.

Run the selector in a graphical Terminal session. Researcher-performed native macOS validation in the Python 3.10 environment confirmed both tracks loaded, bbox filtering, acceptance of all 725 Ritz ASC points and intentional skipping of 1,152 DESC candidates. The selection, polygon and manifest files were checked against source identities and counts. Individual keyboard controls and basemap interactions were not separately documented.

![Building selection from verified manual outputs](figures/refined/building_selection.png)

*Ritz-Carlton Residences: 725 ASC points and the polygon recorded during native macOS selection; DESC was intentionally skipped. This renders verified outputs and is not a GUI screenshot.*

## Structural deformation analysis

Batch single-track analysis:

```bash
python scripts/structure_analysis.py \
    --desc data/descending/TSX_DESC.csv \
    --building-points-dir building_points \
    --model linear \
    --out results_desc
```

Batch joint ASC/DESC analysis:

```bash
python scripts/structure_analysis.py \
    --asc data/ascending/TSX_ASC.csv \
    --desc data/descending/TSX_DESC.csv \
    --building-points-dir building_points \
    --model linear \
    --out results_joint
```

These commands assume matching native inputs can be inferred. For an individual Sunny Isles building, supply the external geometry and included timing files explicitly:

```bash
python scripts/structure_analysis.py \
    --asc data/sunny_isles/ascending/TSX_ASC.csv \
    --desc data/sunny_isles/descending/TSX_DESC.csv \
    --building-points data/sunny_isles/building_points/Ritz_Carlton_Residences.csv \
    --asc-geometry /path/to/ASC/inputs/geometryRadar.h5 \
    --desc-geometry /path/to/DESC/inputs/geometryRadar.h5 \
    --asc-stack data/sunny_isles/ascending/acquisitions.h5 \
    --desc-stack data/sunny_isles/descending/acquisitions.h5 \
    --model linear --out outputs/ritz_joint
```

Individual single-track analysis uses `--building-points`:

```bash
python scripts/structure_analysis.py \
    --desc data/descending/TSX_DESC.csv \
    --building-points building_points/Example_Building.csv \
    --model linear --out outputs/example_desc
```

Supply `--desc-geometry` and `--desc-stack` when native inputs cannot be inferred. For a Sunny Isles batch, replace `--building-points FILE` in the explicit joint command with `--building-points-dir data/sunny_isles/building_points`. Batch discovery scans selection CSVs recursively and excludes polygon/manifest files.

Models are `linear` (default), `exponential` and `uniform`. Height-dependent joint models fit uniform and height-dependent contributions plus E-W tilt, projected into LOS. Single-track models omit independent E-W tilt; the uniform model fits only a uniform contribution. Residual LOS completes the observed decomposition.

The default coherence threshold is 0.05. Incomplete time series are excluded without interpolation, and each track is referenced to its own first fitted acquisition. Outputs include `model_summary.json`, `track_summary.csv`, `selected_points_<track>.csv`, `point_fit_<track>.csv`, `mean_timeseries_<track>.csv` and optional component/time-series figures. Here `selected_points_*` contains fitted points; preserve the original building selection to retain exclusions. `--no-plots` suppresses fitting figures. Nonempty result directories are rejected.

## Structural component plotting

Basic plotting from an existing archive:

```bash
python scripts/plot_structure_analysis_components.py \
    --results data/sunny_isles/results_joint/Ritz_Carlton_Residences \
    --no-basemap --out figures/ritz_joint.png
```

Advanced plotting of single-track results:

```bash
python scripts/plot_structure_analysis_components.py \
    --results-root results_desc \
    --image-dir data/building_images/ \
    --layout buildings-y \
    --hide-coordinates \
    --basemap-provider esri_satellite \
    --basemap-zoom 19 \
    --basemap-alpha 0.28 \
    --total-vmin -30 --total-vmax 30 \
    --uniform-vmin -30 --uniform-vmax 30 \
    --height-vmin -30 --height-vmax 30 \
    --tilt-vmin -30 --tilt-vmax 30 \
    --residual-vmin -20 --residual-vmax 20 \
    --map-target-ratio 0.50 \
    --lon-pad-fraction 0.03 \
    --row-spacing 0.04 \
    --dpi 300 \
    --out figures/desc_buildings.png
```

Outputs are **PNG and PDF**. Building images are optional; filenames use the lowercase result-folder name. Missing photographs are omitted, and long horizontal colorbar labels wrap across lines. `buildings-x` is the alternative layout, and limits are in LOS mm. Single-track figures omit tilt even when tilt limits are supplied. Plot single and joint results separately. Basemaps require network access and attribution; `--no-basemap` supports offline plotting.

![Archived joint structural component comparison](figures/refined/joint_components.png)

*Archived joint Ritz-Carlton LOS decomposition: ASC 2022-09-29–2026-06-13; DESC 2022-09-01–2026-05-27. Each track retains its own reference date. Color limits are ±30 mm, with residual ±20 mm.*

![Single-track validation component comparison](figures/refined/single_components.png)

*Existing DESC-only Ritz-Carlton validation fit, 2022-09-01–2026-05-27; distinct from the archived joint research model. E-W tilt is omitted. Distortion/Differential Settlement denotes residual LOS, not an independent settlement measurement.*

## 3D InSAR Explorer

The included five-building example is ready to use:

```bash
python scripts/run_viewer.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Use `--port 8767` if the port is occupied. No structural fitting or store preparation is required for the ready-to-use viewer example. External roots are supported:

```bash
python scripts/run_viewer.py --data-root data/sunny_isles/processed \
    --config-dir viewer/configs --port 8767
```

The viewer provides regional, structural and thermal modes; ASC/DESC controls; exact picking/lookup and native time-series charts; acquisition playback; and component comparison exports. It retains the optimized GraphicsLayer and InSARMaps rainbow palette with a vertical legend. Playback changes colors with fixed XYZ; tracks without an exact native acquisition are gray.

The **1,000-point total rendering ceiling** applies to display sampling, not analysis: building statistics use complete eligible populations. Excluded points receive no fitted components. Joint archives provide Total Displacement, Uniform Settlement, Height-Dependent Component, E-W Tilt and Distortion/Differential Settlement; single-track models omit E-W Tilt.

`viewer/configs/` defines regions, dataset subsets, authorized SceneLayers and optional thermal-support sources. Prepared-store catalog directories are relative to and confined to the selected data root; selection-file references resolve to the included sibling `building_points/` folder. The Sunny Isles configuration streams existing Miami-Dade building geometry without bundling meshes. Captures are written locally under `figures/viewer/`; preserve provider credits and obtain publication permission before sharing them.

![Live structural visualization in the 3D InSAR Explorer](figures/refined/viewer_structural.png)

*Live Ritz-Carlton SceneView and native-date charts: 1,000 displayed points from 1,877 selected points; statistics use complete eligible populations. Mesh identity and vertical-datum compatibility remain unverified. Basemap/building credits: State of Florida, Microsoft, Vantor; Miami-Dade County GIS Technical Support Group.*

![Live thermal response visualization](figures/refined/viewer_thermal.png)

*Estates at Acqualina North: 401 points colored by source LOS thermal response in mm/°C, not a material expansion coefficient. Basemap/building credits: State of Florida, Microsoft, Vantor; Miami-Dade County GIS Technical Support Group.*

## Sunny Isles example data

The repository includes the verified **approximately 42 MB** five-building Sunny Isles Beach example under `data/sunny_isles/`. Clone the repository, install the requirements and launch the viewer directly. Both tracks, their complete native histories and existing joint structural results are included:

```text
data/sunny_isles/
  ascending/TSX_ASC.csv, acquisitions.h5
  descending/TSX_DESC.csv, acquisitions.h5
  building_points/
  results_joint/
  processed/
    index/catalog.json
    buildings/catalog.json
    regional/SunnyIsles_ASC/{spatial.h5,timeseries.h5,structures.h5,manifest.json}
    regional/SunnyIsles_DESC/{spatial.h5,timeseries.h5,structures.h5,manifest.json}
```

| Building selection filename | ASC selected / fitted / excluded | DESC selected / fitted / excluded |
|---|---:|---:|
| `Ritz_Carlton_Residences.csv` | 725 / 725 / 0 | 1,152 / 1,077 / 75 |
| `Estates_at_Acqualina_North.csv` | 174 / 174 / 0 | 227 / 189 / 38 |
| `Estates_at_Acqualina_South.csv` | 340 / 340 / 0 | 444 / 401 / 43 |
| `Trump_Royale.csv` | 277 / 277 / 0 | 238 / 237 / 1 |
| `Turnberry_Ocean_Club.csv` | 563 / 563 / 0 | 311 / 275 / 36 |

The example contains **4,451 selected points**, **4,258 fitted points**, **193 fit exclusions**, 512,451 existing displacement observations and archived linear joint models for all five buildings. ASC retains 113 acquisitions (2022-09-29–2026-06-13); DESC retains 117 (2022-09-01–2026-05-27). The CSVs contain previously thermal-corrected LOS observations. All native IDs, calendars and available values are preserved.

This is ready-to-use **visualization data**, not a self-contained structural-fitting package: refitting needs the external native geometry described above.

## Additional utilities

```bash
# Plot archived fitted-population means without refitting or rebasing
python scripts/plot_building_component_timeseries.py \
    --results data/sunny_isles/results_joint/Ritz_Carlton_Residences \
    --out figures/ritz_component_timeseries.png

# Apparent vertical-equivalent thermal response analysis; external tables required
python scripts/building_thermal_expansion_analysis.py \
    --thermal-params-asc data/thermal/ASC_parameters.csv \
    --thermal-params-desc data/thermal/DESC_parameters.csv \
    --building "Example Building" results_joint/Example/point_fit_ASC.csv results_joint/Example/point_fit_DESC.csv \
    --out outputs/thermal_analysis

# Provisional correction of a native, previously uncorrected CSV
python scripts/correct_geolocation.py data/ascending/TSX_ASC.csv \
    --geometry /path/to/ASC/inputs/geometryRadar.h5 \
    --stack /path/to/ASC/inputs/slcStack.h5 \
    --adoption-reference "Reviewed dataset-specific Method A record" \
    --out outputs/TSX_ASC_geocorr.csv

# Prepare new stores from your native inputs and existing structural archives
python scripts/prepare_insar_data.py --config examples/datasets.json --input-root .
```

Thermal analysis requires matched thermal/nonthermal model rows with `point_id`, `model`, `thermal_term`, `BIC` and `thermal_coeff_mm_C`. The inferred apparent coefficient assumes predominantly vertical thermal motion; it is not automatically a material coefficient.

Coordinate correction preserves native angle conventions and uses a WGS84 ellipsoidal forward transformation with provisional Method A:

```text
delta_h = dem_error
delta_east = delta_h / tan(incidence) * sin(azimuth)
delta_north = -delta_h / tan(incidence) * cos(azimuth)
```

It adds `X_geocorr`/`Y_geocorr`, preserves source rows and values, checks prior-correction markers, and refuses existing outputs. `--sarvey` supplies authoritative native point/radar associations; `--metadata` supplies a source sidecar. Do not apply correction again to stored viewer XYZ.

`examples/datasets.json` illustrates explicit source associations. Supply its external native files and a reviewed adoption record before running preparation. New stores go under ignored `data/processed/` and can be viewed with `--data-root data/processed`. Preparation does not fit structural models. All eight principal scripts expose `--help`.

## Testing

Portable numerical/software tests require no research data:

```bash
MPLBACKEND=Agg python -m unittest discover -s tests -p 'test*.py' -v
node tests/test_colormap.mjs
node tests/test_rendering_performance.mjs
node tests/test_point_symbols.mjs
node tests/test_building_layer.mjs
node tests/test_scientific_viewer.mjs
node tests/test_structural_components.mjs
```

Included-example integration and optional HTTP checks are separate:

```bash
python -m unittest discover -s tests/integration -v
python -m unittest discover -s tests/optional -v
```

Set `BUILDINGANALYSIS_RESEARCH_ROOT=/path/to/Analysis` for full source comparisons, and `BUILDINGANALYSIS_REFIT_ROOT=/path/to/separately/generated/fits` for archive-refit checks. The included-example checks run without external inputs. Source and refit comparisons skip when their external inputs are unavailable; substitute observations are never supplied.

The validated pip environment passed 22 existing portable Python tests, 58 JavaScript checks, four data/source-refit integration tests and the HTTP test. Two additional presentation regressions verify optional-photo handling, both plotting layouts, source values/color limits and PNG/PDF exports; these and all 58 JavaScript checks also pass after figure refinement. Existing live-browser checks verified meshes, picking/charts, playback, components, thermal coloring and exports. Numerical tests and browser rendering do not establish absolute geolocation, named-mesh identity or vertical-datum compatibility. The native selector was also validated manually on macOS for the workflow described above. Long-duration rendering stress and optional FastAPI serving remain unverified.

## Scientific limitations

Method A horizontal geolocation is provisional. Its physical residual reference and upstream coordinate history remain unresolved. Research elevation has not been reconciled with building vertical datums, including NAVD88. Visual overlap with a mesh does not validate positioning, and named building meshes have not been independently authenticated.

Physical LOS sign depends on exporter provenance. LOS contributions are projections under model assumptions, not direct vertical or eastward measurements. Structural height is a proxy; nearest-coordinate geometry lookup can be ambiguous at duplicate geographic positions. Joint models do not independently resolve northward motion. Numerical refit agreement or component closure alone is not physical validation.

“Distortion/Differential Settlement” denotes **residual LOS**, not independently measured differential settlement. Missing point-specific component histories are not reconstructed from end values. Display sampling is not a statistical population sample.

Original Sunny Isles observations and supporting thermal predictor/parameter archives are unavailable. The toolkit consumes previously thermal-corrected observations; the original `fit_thermal_models_csv.py` thermal-removal algorithm is **not included**. Missing quantities are reported rather than fabricated.

## References and acknowledgments

The workflow consumes downstream products associated with [SARvey](https://github.com/luhipi/sarvey), [MiAPLpy](https://github.com/insarlab/MiaplPy) and [MintPy](https://github.com/insarlab/MintPy). Repository and visualization conventions draw on [InSARMaps](https://github.com/geodesymiami/insarmaps), [insarmaps_scripts](https://github.com/geodesymiami/insarmaps_scripts) and [MinSAR](https://github.com/geodesymiami/minsar). Native buildings are streamed from Miami-Dade County services through Esri ArcGIS; charts use Plotly. External libraries and services retain their licenses and attribution requirements.

## License

No software license has been selected; `LICENSE` retains the pending-approval notice and grants no software license. The included TerraSAR-X-derived research example and figures are separate from software licensing; their inclusion does not place them under an open-source software license. Applicable data, imagery, library and service terms remain in effect. Streamed building meshes are not bundled.
