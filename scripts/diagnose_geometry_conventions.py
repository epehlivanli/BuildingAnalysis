"""Native-angle diagnostics and WGS84 geodesic shared by Method A."""
import math
import numpy as np
from pyproj import Geod
GEOD = Geod(ellps='WGS84')


def look(incidence, azimuth):
    """Ground-to-sensor ENU for the documented ISCE/MintPy angles in degrees."""
    i, a = map(math.radians, (incidence, azimuth))
    return np.array([-math.sin(i)*math.sin(a), math.sin(i)*math.cos(a), math.cos(i)])


def offset(residual, incidence, azimuth):
    i, a = map(math.radians, (incidence, azimuth))
    d = residual / math.tan(i)
    return np.array([d*math.sin(a), -d*math.cos(a)])


def geographic(lon, lat, east, north):
    bearing = math.degrees(math.atan2(east, north))
    x, y, _ = GEOD.fwd(lon, lat, bearing, math.hypot(east, north))
    return x, y


def eligibility(xy_state, prior_transform, common_vertical_reference):
    return (xy_state == "verified_native_dem_based" and not prior_transform
            and common_vertical_reference)


def synthetic():
    results = []
    for track, azimuth, incidence in (("ASC", -258.991, 20.121), ("DESC", -100, 44)):
        for height in (-100, 0, 50, 100, 200):
            e, n = offset(height, incidence, azimuth)
            u = look(incidence, azimuth)
            delta = np.array([e, n, height])
            distance = 650_000
            # Rationalized range difference avoids cancellation at large R.
            change_squared = delta @ delta - 2*distance*(u @ delta)
            range_error = change_squared / (np.linalg.norm(distance*u-delta)+distance)
            i = math.radians(incidence)
            results.append(dict(track=track, incidence_deg=incidence, azimuth_deg=azimuth,
                                residual_m=height, east_m=e, north_m=n,
                                legacy_tan_m=abs(height*math.tan(i)),
                                cot_m=math.hypot(e,n), linear_range_residual_m=float(u@delta),
                                finite_range_error_m=range_error,
                                radial_sigma_m=math.hypot(5/math.tan(i), height/math.sin(i)**2*math.radians(.5)),
                                cross_range_sigma_m=math.hypot(e,n)*math.radians(1)))
    return results

