"""Shared angle checks and synthetic geolocation validation."""
import json
import numpy as np
from correct_geolocation import correct, offsets
from diagnose_geometry_conventions import GEOD, synthetic, look

def read_json(path):
    from pathlib import Path
    return json.loads(Path(path).read_text())


def number(value):
    try:
        return float(value)
    except (ValueError, TypeError):
        return float("nan")


def compare_optional_angles(headers, rows):
    columns = {h.lower(): h for h in headers}
    angles = {}
    for j, keys in ((3, ("incidenceangle", "incidence_angle", "incidence_angle_deg", "incidence_deg")),
                    (4, ("azimuthangle", "azimuth_angle", "azimuth_angle_deg", "azimuth_deg"))):
        for key in keys:
            if key in columns:
                angles[j] = np.array([number(row.get(columns[key])) for row in rows])
                break
    return angles


def synthetic_validation():
    maximum_range_error = 0.0
    maximum_roundtrip_error = 0.0
    for case in synthetic():
        h,i,a = (case[k] for k in ("residual_m","incidence_deg","azimuth_deg"))
        x,y,e,n = correct("synthetic",-80.13,25.94,h,i,a)
        if not np.allclose([e,n],[case["east_m"],case["north_m"]],atol=1e-10,rtol=0):
            raise AssertionError("Phase 2A synthetic offset mismatch")
        maximum_range_error = max(maximum_range_error, abs(float(look(i,a) @ [e,n,h])))
        _,_,distance = GEOD.inv(-80.13,25.94,float(x),float(y))
        maximum_roundtrip_error = max(maximum_roundtrip_error,abs(distance-np.hypot(e,n)))
    if maximum_range_error > 1e-10 or maximum_roundtrip_error > 1e-7:
        raise AssertionError("Synthetic range or geodesic round trip failed")
    return {"cases":len(synthetic()),"max_linear_range_residual_m":maximum_range_error,
            "max_geodesic_roundtrip_error_m":maximum_roundtrip_error}

