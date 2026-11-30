"""Read-only access to prepared scientific stores; no private-source validation imports."""
from pathlib import Path
import h5py
import numpy as np
from inspect_inputs import output_path


def row_for_id(group, point_id):
    ids=group["index_point_ids"].asstr()[:]
    i=int(np.searchsorted(ids,str(point_id)))
    if i>=len(ids) or ids[i]!=str(point_id):
        raise KeyError(point_id)
    return int(group["index_rows"][i])


def point_timeseries(directory, point_id):
    result={}
    with h5py.File(Path(directory)/"timeseries.h5","r") as h:
        for variant in h:
            group=h[variant];row=row_for_id(group,point_id)
            result[variant]={"dates":list(group["dates"].asstr()[:]),"values":group["values"][row,:]}
    return result


def points(directory, bbox=None, building=None, corrected=True):
    """Return spatial row indices. Dataset directory supplies region and track scope."""
    with h5py.File(Path(directory)/"spatial.h5","r") as h:
        mask=np.ones(len(h["point_id"]),bool)
        if bbox:
            x,y=(h[k][:] for k in (("X_geocorr","Y_geocorr") if corrected else ("X_original","Y_original")))
            west,south,east,north=bbox
            mask &= (x>=west)&(x<=east)&(y>=south)&(y<=north)
        if building:
            memberships=h["memberships"]
            rows=memberships["row_index"][:][memberships["building_id"].asstr()[:]==building]
            mask &= np.isin(np.arange(len(mask)),rows)
        return np.flatnonzero(mask)


def epoch_values(directory, variant, acquisition):
    with h5py.File(Path(directory)/"timeseries.h5","r") as h:
        g=h[variant]
        epoch=list(g["dates"].asstr()[:]).index(acquisition)
        return g["point_id"].asstr()[:],g["values"][:,epoch]


def structural_components(directory, building, table=None, point_id=None):
    with h5py.File(Path(directory)/"structures.h5","r") as h:
        group=h[building]
        if table is None:
            return {"tables":list(group),"metadata":dict(group.attrs)}
        t=group[table]
        rows=slice(None)
        if point_id is not None:
            if "point_id" not in t:
                raise ValueError("This is a building-level table")
            rows=np.flatnonzero(t["point_id"].asstr()[:]==str(point_id))
        return {k:(v.asstr()[rows] if v.dtype.kind=="O" else v[rows]) for k,v in t.items()}

