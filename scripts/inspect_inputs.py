"""Portable shared input helpers, extracted from the verified preparation workflow."""
import json, re
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
INPUT_ROOT = ROOT

def rel(p):
    return str(Path(p).resolve().relative_to(INPUT_ROOT.resolve()))

def fp(p):
    s = p.stat()
    return {'path': rel(p), 'size': s.st_size, 'mtime_ns': s.st_mtime_ns}


def output_path(name):
    p = (ROOT / name).resolve()
    if not p.is_relative_to(ROOT):
        raise ValueError('Output escapes project root: ' + str(p))
    return p


def safe(v):
    if isinstance(v, bytes): return v.decode(errors='replace')
    if isinstance(v, complex): return {'real':safe(float(v.real)), 'imag':safe(float(v.imag))}
    if isinstance(v, np.ndarray): return [safe(x) for x in v.tolist()] if v.size <= 20 else {'shape': list(v.shape), 'omitted': True}
    if isinstance(v, np.generic): return safe(v.item())
    if isinstance(v, float) and not np.isfinite(v): return str(v)
    if isinstance(v, (list,tuple)): return [safe(x) for x in v]
    if isinstance(v, dict): return {str(k):safe(x) for k,x in v.items()}
    return v


def dates(cols): return [c[1:] for c in cols if re.fullmatch(r'D\d{8}',c)]


def infer_geometry(csv_path, output_dir):
    """Never search siblings or follow a CSV symlink into another processing run."""
    p, out = Path(csv_path).resolve(), Path(output_dir).resolve()
    if p.parent != out:
        raise ValueError('CSV is not directly inside its exact configured processing directory')
    inputs = out.parent / 'inputs'
    if inputs.resolve() != out.parent / 'inputs':
        raise ValueError('Inputs symlink substitutes another area geometry directory')
    paths = {name: inputs / name for name in ('slcStack.h5', 'geometryRadar.h5')}
    if any(p.resolve().parent != inputs.resolve() for p in paths.values()):
        raise ValueError('Geometry symlink escapes exact area inputs')
    return paths

