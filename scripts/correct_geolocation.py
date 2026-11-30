"""Native geometry validation and guarded provisional Method A correction."""
from dataclasses import dataclass
import math
import re

import numpy as np

from diagnose_geometry_conventions import GEOD
from inspect_inputs import safe

RASTERS = ("longitude", "latitude", "height", "incidenceAngle", "azimuthAngle")
TRACKS = {"ASC": ("ASCENDING", 135), "DESC": ("DESCENDING", 36)}
DIMENSIONS = ("LENGTH", "WIDTH", "SUBSET_XMIN", "SUBSET_XMAX", "SUBSET_YMIN", "SUBSET_YMAX")
CORRECTION_FIELDS = ("delta_h", "delta_east_m", "delta_north_m", "horizontal_shift_m",
                     "coordinate_baseline_status", "geolocation_status", "method_version")


def supported_angles(incidence, azimuth):
    return np.isfinite(incidence) & np.isfinite(azimuth) & (incidence > 0) & (incidence < 90)


def offsets(residual, incidence, azimuth):
    """Physical input in meters, angles in native ISCE/MintPy degrees."""
    residual, incidence, azimuth = np.broadcast_arrays(
        *[np.asarray(v, dtype=float) for v in (residual, incidence, azimuth)])
    if not np.all(np.isfinite(residual) & supported_angles(incidence, azimuth)):
        raise ValueError("Finite signed residuals and incidence strictly between 0 and 90 degrees required")
    i, a = np.deg2rad(incidence), np.deg2rad(azimuth)
    shift = residual / np.tan(i)
    return shift * np.sin(a), -shift * np.cos(a)


def forward(lon, lat, east, north):
    """WGS84 ellipsoidal forward geodesic from locally true east and north."""
    lon, lat, east, north = np.broadcast_arrays(
        *[np.asarray(v, dtype=float) for v in (lon, lat, east, north)])
    if not np.all(np.isfinite([lon, lat, east, north])) or np.any((abs(lat)>90) | (abs(lon)>180)):
        raise ValueError("Invalid geographic coordinate or nonfinite offset")
    shift = np.hypot(east, north)
    x, y, _ = GEOD.fwd(lon, lat, np.rad2deg(np.arctan2(east, north)), shift)
    return np.where(shift == 0, lon, x), np.where(shift == 0, lat, y)


def sensitivity(residual, incidence, scenario):
    """Independent illustrative uncertainties along and across horizontal LOS."""
    i = np.deg2rad(incidence)
    cot = 1 / np.tan(i)
    d = residual * cot
    along = np.hypot(cot * scenario["sigma_residual_m"],
                     residual / np.sin(i)**2 * np.deg2rad(scenario["sigma_incidence_deg"]))
    return along, np.abs(d) * np.deg2rad(scenario["sigma_azimuth_deg"])


def grid_shape(stack, geometry, dataset):
    direction = {"ASC": "ASCENDING", "DESC": "DESCENDING"}[dataset["track"]]
    orbit = int(dataset["relative_orbit"])
    expected = (direction, orbit)
    if str(dataset["relative_orbit"]).zfill(3) != str(orbit).zfill(3):
        raise ValueError("Configured track and relative orbit disagree")
    for handle in (stack, geometry):
        attrs = handle.attrs
        if (str(safe(attrs["ORBIT_DIRECTION"])).upper(), int(attrs["relative_orbit"])) != expected:
            raise ValueError("Native metadata do not match dataset track")
    dims = [int(stack.attrs[k]) for k in DIMENSIONS]
    if dims != [int(geometry.attrs[k]) for k in DIMENSIONS]:
        raise ValueError("Stack and geometry subset dimensions disagree")
    length, width, xmin, xmax, ymin, ymax = dims
    shape = (length, width)
    if (width, length) != (xmax-xmin, ymax-ymin) or stack["slc"].shape[-2:] != shape:
        raise ValueError("Invalid native subset dimensions or offsets")
    if any(geometry[k].shape != shape for k in RASTERS):
        raise ValueError("Native geometry raster dimensions disagree")
    return shape


def radar_indices(point_ids, width, sarvey=None):
    """SARvey indices are authoritative where supplied, with no fallback on a miss."""
    point_ids = np.asarray(point_ids, dtype=np.int64)
    if sarvey is None:
        row, col = np.divmod(point_ids, width)
        return np.column_stack((row, col)), point_ids >= 0
    source_ids = sarvey["point_id"][:]
    order = np.argsort(source_ids)
    sorted_ids = source_ids[order]
    positions = np.searchsorted(sorted_ids, point_ids)
    found = (positions < len(sorted_ids)) & (point_ids >= 0)
    matches = np.flatnonzero(found)
    found[matches] = sorted_ids[positions[matches]] == point_ids[matches]
    if np.any(np.diff(sorted_ids) == 0):
        duplicates = sorted_ids[:-1][np.diff(sorted_ids) == 0]
        found &= ~np.isin(point_ids, duplicates)
    out = np.full((len(point_ids), 2), -1, dtype=np.int64)
    selected = order[positions[found]]
    indices, inverse = np.unique(selected, return_inverse=True)
    if len(indices):
        native = sarvey["coord_xy"][indices]
        if not np.issubdtype(native.dtype, np.integer) or native.shape[1:] != (2,):
            raise ValueError("SARvey radar indices must be integer row/column pairs")
        out[found] = native[inverse]
    return out, found


def read_native(geometry, indices, valid):
    """Read only requested cells, grouping columns by row for h5py."""
    values = np.full((len(indices), len(RASTERS)), np.nan)
    for row in np.unique(indices[valid, 0]):
        mask = valid & (indices[:, 0] == row)
        columns, inverse = np.unique(indices[mask, 1], return_inverse=True)
        for j, field in enumerate(RASTERS):
            values[mask, j] = geometry[field][int(row), columns][inverse]
    return values


def association_flags(indices, found, shape, geometry, csv_values, cfg, optional_angles=None):
    flags = np.full(len(indices), "match", dtype=object)
    bounds = np.all((indices >= 0) & (indices < np.asarray(shape)), axis=1)
    flags[~found] = "missing_or_ambiguous_radar_id"
    flags[found & ~bounds] = "radar_index_out_of_bounds"
    valid = found & bounds
    native = read_native(geometry, indices, valid)
    for failed, label in (
        (~np.all(np.isfinite(native), axis=1) | ~np.all(np.isfinite(csv_values), axis=1), "nonfinite_geometry"),
        (np.any(abs(native[:, :2]-csv_values[:, :2]) > cfg["xy_tolerance_deg"], axis=1), "native_xy_mismatch"),
        (abs(native[:, 2]-csv_values[:, 2]) > cfg["dem_tolerance_m"], "native_dem_mismatch"),
        (~supported_angles(native[:, 3], native[:, 4]), "unsupported_native_angle"),
    ):
        flags[(flags == "match") & failed] = label
    for j, values in (optional_angles or {}).items():
        delta = values - native[:, j]
        if j == 4:
            delta = (delta+180)%360-180
        failed = ~np.isfinite(values) | (abs(delta)>cfg["angle_tolerance_deg"])
        flags[(flags == "match") & failed] = "native_angle_mismatch"
    return flags, native


def correction_evidence(headers, metadata):
    """A prior transform or an ambiguous correction marker blocks correction."""
    pattern = re.compile(r"geocorr|geolocation.?correct|correct.?geo|geo.?correction|"
                         r"corrected.?(longitude|latitude|coordinates)|transform.?lineage", re.I)
    fields = sorted(k for k in headers if pattern.search(k) or k.lower() in CORRECTION_FIELDS)
    markers = {}
    def visit(value, path=""):
        if isinstance(value, dict):
            for k, v in value.items():
                key = f"{path}.{k}" if path else k
                if pattern.search(k):
                    markers[key] = v
                else:
                    visit(v, key)
        elif isinstance(value, list):
            for j, v in enumerate(value):
                visit(v, f"{path}[{j}]")
    visit(metadata)
    prior = bool(fields) or any(str(v).lower() not in {"false", "0", "none", "disabled", "not_applied"}
                                for v in markers.values())
    return prior, {"fields":fields, "metadata_markers":markers}


@dataclass(frozen=True)
class Policy:
    baseline: str
    convention: str
    residual_status: str
    output_status: str
    column: str = ""
    sign: int = 1


def research_policy(mode, prior, approval, baseline_fingerprints):
    """Approval is a reviewed dataset-specific record, bound to native input fingerprints."""
    if mode not in {"diagnostic", "experimental", "validated"}:
        raise ValueError(f"Unknown research mode: {mode}")
    if prior:
        return Policy("prior_correction_or_derived_fields", "unresolved", "unresolved", "blocked_prior_correction")
    trusted = (approval.get("baseline_inputs") == baseline_fingerprints
               and bool(approval.get("baseline_evidence")) and bool(baseline_fingerprints))
    baseline = ("verified_native_dem_based" if trusted and approval.get("baseline_verified") is True
                else "native_history_unresolved")
    if mode == "diagnostic":
        return Policy(baseline, "unresolved", "unresolved", "blocked_residual_unresolved")
    residual = approval.get("residual", {})
    if (not trusted or not residual.get("convention") or not residual.get("evidence")
            or residual.get("units") != "m" or not residual.get("column")
            or (residual.get("column") in {"height", "height_m"}
                and not (mode == "experimental" and residual.get("researcher_approval_reference")
                         and residual.get("height_sensitivity_authorized") is True))
            or type(residual.get("sign")) is not int or residual["sign"] not in {-1, 1}):
        return Policy(baseline, "unresolved", "unresolved", "blocked_residual_unresolved")
    if mode == "experimental":
        if not residual.get("researcher_approval_reference"):
            return Policy(baseline, residual["convention"], "unapproved", "blocked_experiment_not_authorized")
        if not approval.get("horizontal_crs_evidence"):
            return Policy(baseline, residual["convention"], "provisional", "blocked_horizontal_crs")
        return Policy(baseline, residual["convention"], "provisional", "experimental", residual["column"], residual["sign"])
    verified = (residual.get("verified") is True and residual.get("common_vertical_reference")
                and approval.get("angular_evidence") and approval.get("horizontal_crs_evidence")
                and approval.get("independent_control_evidence"))
    if not verified or baseline != "verified_native_dem_based":
        return Policy(baseline, residual["convention"], "unresolved", "blocked_validated_requirements")
    return Policy(baseline, residual["convention"], "verified", "validated", residual["column"], residual["sign"])


def correct(mode, lon, lat, residual, incidence, azimuth, policy=None):
    """Synthetic mode expects explicit physical residuals and synthetic inputs."""
    if mode != "synthetic" and (mode not in {"experimental", "validated"} or
                                policy is None or policy.output_status != mode):
        raise ValueError("Research correction is blocked by policy")
    east, north = offsets(residual, incidence, azimuth)
    x, y = forward(lon, lat, east, north)
    return x, y, east, north


def main():
    """Portable CSV entry point using the same guarded native-grid Method A."""
    import argparse
    import json
    from pathlib import Path
    import h5py
    import pandas as pd
    from inspect_inputs import infer_geometry
    from validate_geolocation import compare_optional_angles
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path)
    parser.add_argument('--geometry', type=Path)
    parser.add_argument('--stack', type=Path)
    parser.add_argument('--sarvey', type=Path, help='Native point_id/coord_xy HDF5; no fallback for unmatched IDs')
    parser.add_argument('--metadata', type=Path, help='Source JSON sidecar, screened for prior correction')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--adoption-reference', required=True, help='Dataset-specific provisional Method A adoption record')
    args = parser.parse_args()
    source=args.csv.resolve();target=(args.out or source.with_name(source.stem+'_geocorr.csv')).resolve()
    if target==source or target.exists():
        raise ValueError('Choose a new output; source and existing files are never overwritten')
    inferred=infer_geometry(source,source.parent)
    geometry=(args.geometry or inferred['geometryRadar.h5']).resolve()
    stack=(args.stack or inferred['slcStack.h5']).resolve()
    frame=pd.read_csv(source,dtype={'point_id':str},float_precision='round_trip')
    if frame.point_id.duplicated().any():raise ValueError('Duplicate source point IDs')
    sidecar=args.metadata or source.with_name(source.stem+'_final_metadata.json')
    if args.metadata and not sidecar.is_file():raise FileNotFoundError(sidecar)
    metadata=json.loads(sidecar.read_text()) if sidecar.exists() else {}
    prior,_=correction_evidence(frame.columns,metadata)
    paths=[source,geometry,stack]+([sidecar.resolve()] if sidecar.exists() else [])+([args.sarvey.resolve()] if args.sarvey else [])
    # Local provenance independent of original research directory layout.
    fingerprints=[{'path':str(p),'size':p.stat().st_size,'mtime_ns':p.stat().st_mtime_ns} for p in paths]
    approval={'baseline_inputs':fingerprints,'baseline_verified':False,'baseline_evidence':'Explicit source/native geometry configuration',
              'horizontal_crs_evidence':'Caller declares geographic WGS84 native XY',
              'residual':{'column':'dem_error','sign':1,'units':'m','convention':'delta_h = dem_error','evidence':'Provisional Method A',
                          'researcher_approval_reference':args.adoption_reference,'verified':False}}
    policy=research_policy('experimental',prior,approval,fingerprints)
    if policy.output_status!='experimental':raise ValueError(policy.output_status)
    cfg=json.loads((Path(__file__).resolve().parents[1]/'viewer/configs/geolocation.json').read_text())
    with h5py.File(stack,'r') as s,h5py.File(geometry,'r') as g:
        track={'ASCENDING':'ASC','DESCENDING':'DESC'}[str(safe(s.attrs['ORBIT_DIRECTION'])).upper()]
        shape=grid_shape(s,g,{'track':track,'relative_orbit':int(s.attrs['relative_orbit'])})
        ids=pd.to_numeric(frame.point_id,errors='coerce').to_numpy(float)
        valid=np.isfinite(ids)&(ids>=0)&(ids==np.floor(ids))&(ids<2**53)
        if args.sarvey:
            with h5py.File(args.sarvey,'r') as h:indices,found=radar_indices(np.where(valid,ids,-1).astype('int64'),shape[1],h)
        else:indices,found=radar_indices(np.where(valid,ids,-1).astype('int64'),shape[1])
        flags,native=association_flags(indices,found&valid,shape,g,frame[['X','Y','dem']].to_numpy(float),cfg,compare_optional_angles(frame.columns,frame.to_dict('records')))
        residual=frame.dem_error.to_numpy(float);good=(flags=='match')&np.isfinite(residual)
        xy=np.full((len(frame),2),np.nan)
        x,y,_,_=correct('experimental',frame.X.to_numpy()[good],frame.Y.to_numpy()[good],residual[good],native[good,3],native[good,4],policy)
        xy[good]=np.column_stack([x,y])
    frame['X_geocorr']=xy[:,0];frame['Y_geocorr']=xy[:,1]
    target.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(target,index=False)
    print(f'{target}: {good.sum()}/{len(frame)} provisional corrections; failures retained with NaN XY. Height remains dem_error - dem; physical reference/sign/datum unresolved.')

if __name__=='__main__':
    main()
