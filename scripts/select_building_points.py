#!/usr/bin/env python3
"""
select_building_points_v3.py

Interactive building PS selector with basemap and correct map geometry.

Canonical track names
---------------------
Ascending  -> ASC
Descending -> DESC

Purpose
-------
Create one reusable PS-selection file per building before any structural or
thermal analysis. A building may contain:
    - ASC + DESC PSs
    - ASC-only PSs
    - DESC-only PSs

The selector:
    - uses one configured bbox for both tracks
    - plots PSs on a real basemap
    - projects lon/lat to Web Mercator analytically before plotting so the map
      is not stretched/squeezed and does not depend on a local PROJ database
    - lets you zoom/pan first, then activate polygon selection

Interactive controls
--------------------
Use the normal Matplotlib toolbar to zoom/pan.

Keyboard:
    S = start/activate polygon selection
    ENTER = accept selected polygon
    R = clear polygon and redraw
    B = refresh basemap for the current zoom level
    Q = skip this track

Suggested workflow:
    1. Open the configured study-area view.
    2. Use toolbar zoom/pan to navigate to the target building.
    3. Press B if you want the basemap reloaded at the new zoom.
    4. Press S.
    5. Draw polygon around the building PSs.
    6. Press ENTER.

Output per building
-------------------
<out-dir>/<building_name>.csv

The file contains selected PS metadata from both tracks with a `track` column
containing only ASC or DESC.

A shared manifest is also maintained:
    <out-dir>/buildings_manifest.csv

Dependencies
------------
numpy
pandas
matplotlib
contextily

Install basemap dependency if needed:
    python3 -m pip install contextily
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.path import Path as MplPath
from matplotlib.widgets import PolygonSelector

try:
    import contextily as cx
except ImportError as exc:
    raise SystemExit(
        "\n[ERROR] contextily is required for the basemap.\n"
        "Install it with:\n"
        "    python3 -m pip install contextily\n"
    ) from exc


# -----------------------------------------------------------------------------
# Coordinate transforms
# -----------------------------------------------------------------------------
#
# We intentionally avoid pyproj/GDAL here. Some macOS/conda environments have
# conflicting PROJ installations that can trigger:
#     PROJ: Cannot find proj.db
#
# Web Mercator conversion is simple enough to do analytically. Contextily also
# expects EPSG:3857 coordinates by default, so no reprojection is needed when
# adding the basemap.

WEBMERC_R = 6378137.0


def project_lonlat(lon, lat):
    """WGS84 lon/lat degrees -> Web Mercator meters (EPSG:3857)."""
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    lat = np.clip(lat, -85.05112878, 85.05112878)

    x = WEBMERC_R * np.deg2rad(lon)
    y = WEBMERC_R * np.log(
        np.tan(np.pi / 4.0 + np.deg2rad(lat) / 2.0)
    )
    return x, y


def webmerc_to_lonlat(x, y):
    """Web Mercator meters -> WGS84 lon/lat degrees."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)

    lon = np.rad2deg(x / WEBMERC_R)
    lat = np.rad2deg(
        2.0 * np.arctan(np.exp(y / WEBMERC_R)) - np.pi / 2.0
    )
    return lon, lat


# -----------------------------------------------------------------------------
# CLI
# -----------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description=(
            "Interactively select reusable ASC/DESC PS sets for buildings "
            "using a basemap."
        ),
    )

    p.add_argument(
        "--asc",
        type=Path,
        required=False,
        help="Full ASC CSV containing point_id, X, Y, etc.",
    )
    p.add_argument(
        "--desc",
        type=Path,
        required=False,
        help="Full DESC CSV containing point_id, X, Y, etc.",
    )

    p.add_argument("--building", required=True, help="Building name.")

    p.add_argument(
        "--tracks",
        nargs="+",
        default=["ASC", "DESC"],
        choices=["ASC", "DESC", "asc", "desc"],
        help=(
            "Tracks to select for this building. "
            "ASC-only and DESC-only buildings are valid."
        ),
    )

    p.add_argument(
        "--bbox",
        default=None,
        help=(
            "Study-area bbox as "
            "LATMIN:LATMAX,LONMIN:LONMAX. "
            "Example: 25.920:25.960,-80.129:-80.117"
        ),
    )

    p.add_argument(
        "--color",
        default="height_m",
        help=(
            "PS color field. Examples: height_m, thermal_coeff_mm_C, "
            "velocity, coherence, dem_error."
        ),
    )

    p.add_argument(
        "--point-size",
        type=float,
        default=12.0,
        help="Scatter point size.",
    )

    p.add_argument(
        "--basemap",
        default="cartodb",
        choices=["cartodb", "esri-gray", "osm", "satellite"],
        help="Basemap provider.",
    )

    p.add_argument(
        "--basemap-zoom",
        default="auto",
        help=(
            "Basemap tile zoom. Use 'auto' or an integer such as 17. "
            "Press B after zooming to reload at the current view."
        ),
    )

    p.add_argument(
        "--out-dir",
        type=Path,
        default=Path("building_points"),
    )

    p.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing building selection file.",
    )

    return p.parse_args()


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def safe_name(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(text).strip())
    return s.strip("_") or "building"


def normalize_track(value: str) -> str:
    x = str(value).strip().upper()
    if x not in {"ASC", "DESC"}:
        raise ValueError(f"Unsupported track: {value}")
    return x


def parse_bbox(text: str | None):
    if text is None:
        return None

    try:
        lat_part, lon_part = text.split(",")
        lat0, lat1 = [float(x) for x in lat_part.split(":")]
        lon0, lon1 = [float(x) for x in lon_part.split(":")]
    except Exception as exc:
        raise ValueError(
            "--bbox must be LATMIN:LATMAX,LONMIN:LONMAX"
        ) from exc

    return (
        min(lat0, lat1),
        max(lat0, lat1),
        min(lon0, lon1),
        max(lon0, lon1),
    )


def get_basemap_source(name: str):
    if name == "cartodb":
        return cx.providers.CartoDB.Positron
    if name == "esri-gray":
        return cx.providers.Esri.WorldGrayCanvas
    if name == "osm":
        return cx.providers.OpenStreetMap.Mapnik
    if name == "satellite":
        return cx.providers.Esri.WorldImagery
    raise ValueError(name)


def parse_zoom(value):
    if str(value).strip().lower() == "auto":
        return "auto"
    return int(value)


def load_points(path: Path, track: str) -> pd.DataFrame:
    """
    Read only metadata needed for selection. The many DYYYYMMDD time-series
    columns are deliberately not loaded.
    """

    header = pd.read_csv(path, nrows=0)

    required = ["X", "Y", "point_id"]
    missing = [c for c in required if c not in header.columns]

    if missing:
        raise ValueError(
            f"{track}: {path} missing required columns {missing}"
        )

    preferred = [
        "X",
        "Y",
        "point_id",
        "velocity",
        "coherence",
        "omega",
        "st_consist",
        "dem_error",
        "dem",
        "thermal_coeff_mm_C",
    ]

    usecols = [c for c in preferred if c in header.columns]

    df = pd.read_csv(path, usecols=usecols, dtype={"point_id": str})

    for c in usecols:
        if c != "point_id":
            df[c] = pd.to_numeric(df[c], errors="coerce")

    if "dem_error" in df.columns and "dem" in df.columns:
        df["height_m"] = df["dem_error"] - df["dem"]
    else:
        df["height_m"] = np.nan

    xmap, ymap = project_lonlat(
        df["X"].to_numpy(float),
        df["Y"].to_numpy(float),
    )

    df["_map_x"] = xmap
    df["_map_y"] = ymap

    df["track"] = track
    df["source_file"] = path.name

    return df


def subset_bbox(df: pd.DataFrame, bbox):
    if bbox is None:
        return df.copy()

    latmin, latmax, lonmin, lonmax = bbox

    return df.loc[
        df["Y"].between(latmin, latmax)
        & df["X"].between(lonmin, lonmax)
    ].copy()


def bbox_to_webmerc(bbox):
    if bbox is None:
        return None

    latmin, latmax, lonmin, lonmax = bbox

    xmin, ymin = project_lonlat(lonmin, latmin)
    xmax, ymax = project_lonlat(lonmax, latmax)

    return xmin, xmax, ymin, ymax


# -----------------------------------------------------------------------------
# Basemap handling
# -----------------------------------------------------------------------------

def add_or_refresh_basemap(ax, source, zoom):
    """
    Remove previous basemap image(s) and fetch tiles for the current extent.
    Keeps the current x/y extent unchanged.
    """

    xlim = ax.get_xlim()
    ylim = ax.get_ylim()

    for image in list(ax.images):
        try:
            image.remove()
        except Exception:
            pass

    try:
        cx.add_basemap(
            ax,
            source=source,
            zoom=zoom,
            reset_extent=False,
            attribution_size=6,
        )
    except Exception as exc:
        print(f"[WARN] Could not load basemap: {exc}")

    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    ax.set_aspect("equal", adjustable="box")
    ax.figure.canvas.draw_idle()


# -----------------------------------------------------------------------------
# Interactive selection
# -----------------------------------------------------------------------------

def interactive_polygon_select(
    df: pd.DataFrame,
    building: str,
    track: str,
    color_col: str,
    point_size: float,
    basemap_source,
    basemap_zoom,
    initial_extent,
):
    if df.empty:
        print(f"[{track}] No points available in requested view.")
        return df.iloc[0:0].copy(), None

    if color_col not in df.columns:
        print(
            f"[WARN] {track}: color field {color_col!r} is unavailable."
        )
        color_col = (
            "coherence"
            if "coherence" in df.columns
            else None
        )

    x = df["_map_x"].to_numpy(float)
    y = df["_map_y"].to_numpy(float)

    fig, ax = plt.subplots(figsize=(10, 10))

    if initial_extent is not None:
        xmin, xmax, ymin, ymax = initial_extent
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
    else:
        good = np.isfinite(x) & np.isfinite(y)
        xmin, xmax = np.nanmin(x[good]), np.nanmax(x[good])
        ymin, ymax = np.nanmin(y[good]), np.nanmax(y[good])

        padx = max((xmax - xmin) * 0.03, 25.0)
        pady = max((ymax - ymin) * 0.03, 25.0)

        ax.set_xlim(xmin - padx, xmax + padx)
        ax.set_ylim(ymin - pady, ymax + pady)

    ax.set_aspect("equal", adjustable="box")

    # Basemap first, then PSs above it.
    add_or_refresh_basemap(
        ax,
        basemap_source,
        basemap_zoom,
    )

    if color_col is not None:
        c = pd.to_numeric(
            df[color_col],
            errors="coerce",
        ).to_numpy(float)

        sc = ax.scatter(
            x,
            y,
            c=c,
            s=point_size,
            alpha=0.82,
            zorder=5,
        )

        cb = fig.colorbar(
            sc,
            ax=ax,
            fraction=0.035,
            pad=0.02,
        )
        cb.set_label(color_col)

    else:
        ax.scatter(
            x,
            y,
            s=point_size,
            alpha=0.82,
            zorder=5,
        )

    ax.set_title(
        f"{building} — {track}\n"
        "Zoom/pan first | S = select | ENTER = accept | "
        "R = redraw | B = refresh basemap | Q = skip"
    )

    # Coordinates shown in projected meters internally. Hide those from the user.
    ax.set_xlabel("")
    ax.set_ylabel("")

    state = {
        "verts": None,
        "accepted": False,
        "skip": False,
        "preview": None,
        "selector_active": False,
    }

    def onselect(verts):
        state["verts"] = np.asarray(verts, dtype=float)

        if state["preview"] is not None:
            try:
                state["preview"].remove()
            except Exception:
                pass

        inside = MplPath(
            state["verts"]
        ).contains_points(
            np.column_stack([x, y])
        )

        state["preview"] = ax.scatter(
            x[inside],
            y[inside],
            s=max(point_size * 1.8, 20),
            facecolors="none",
            edgecolors="red",
            linewidths=1.0,
            zorder=8,
        )

        ax.set_title(
            f"{building} — {track} — selected {inside.sum()} PS\n"
            "ENTER = accept | R = redraw | B = refresh basemap"
        )

        fig.canvas.draw_idle()

    selector = PolygonSelector(
        ax,
        onselect,
        useblit=True,
        props=dict(
            color="red",
            linewidth=1.5,
            alpha=0.9,
        ),
    )

    # Start inactive so normal toolbar zoom/pan works naturally.
    selector.set_active(False)

    def activate_selector():
        selector.set_active(True)
        state["selector_active"] = True

        ax.set_title(
            f"{building} — {track}\n"
            "Polygon selection ACTIVE — draw around PSs | "
            "ENTER = accept | R = redraw"
        )
        fig.canvas.draw_idle()

    def clear_selector():
        state["verts"] = None

        if state["preview"] is not None:
            try:
                state["preview"].remove()
            except Exception:
                pass
            state["preview"] = None

        try:
            selector.clear()
        except Exception:
            pass

        fig.canvas.draw_idle()

    def onkey(event):
        key = (event.key or "").lower()

        if key == "s":
            activate_selector()

        elif key == "enter":
            if state["verts"] is None or len(state["verts"]) < 3:
                print(
                    f"[{track}] No polygon yet. "
                    "Press S and draw a polygon first."
                )
                return

            state["accepted"] = True
            plt.close(fig)

        elif key == "r":
            clear_selector()
            activate_selector()

        elif key == "b":
            was_active = state["selector_active"]
            selector.set_active(False)

            add_or_refresh_basemap(
                ax,
                basemap_source,
                basemap_zoom,
            )

            if was_active:
                selector.set_active(True)

        elif key == "q":
            state["skip"] = True
            plt.close(fig)

    fig.canvas.mpl_connect(
        "key_press_event",
        onkey,
    )

    plt.show()

    selector.disconnect_events()

    if (
        state["skip"]
        or not state["accepted"]
        or state["verts"] is None
    ):
        print(f"[{track}] Track skipped.")
        return df.iloc[0:0].copy(), None

    polygon_map = state["verts"]

    inside = MplPath(
        polygon_map
    ).contains_points(
        np.column_stack([x, y])
    )

    selected = (
        df.loc[inside]
        .copy()
        .reset_index(drop=True)
    )

    # Save polygon in ordinary lon/lat, not Web Mercator.
    polygon_lon, polygon_lat = webmerc_to_lonlat(
        polygon_map[:, 0],
        polygon_map[:, 1],
    )

    polygon_lonlat = np.column_stack(
        [polygon_lon, polygon_lat]
    )

    print(f"[{track}] Selected {len(selected):,} PS.")

    return selected, polygon_lonlat


# -----------------------------------------------------------------------------
# Output
# -----------------------------------------------------------------------------

OUTPUT_COLUMNS = [
    "building",
    "track",
    "point_id",
    "X",
    "Y",
    "velocity",
    "coherence",
    "omega",
    "st_consist",
    "dem_error",
    "dem",
    "height_m",
    "thermal_coeff_mm_C",
    "source_file",
]


def prepare_output(selected: pd.DataFrame, building: str):
    d = selected.copy()

    d["building"] = building

    for c in OUTPUT_COLUMNS:
        if c not in d.columns:
            d[c] = np.nan

    return d[OUTPUT_COLUMNS].copy()


def update_manifest(
    manifest_path: Path,
    building: str,
    building_file: Path,
    output_df: pd.DataFrame,
):
    n_asc = int(
        (output_df["track"] == "ASC").sum()
    )

    n_desc = int(
        (output_df["track"] == "DESC").sum()
    )

    row = pd.DataFrame([{
        "building": building,
        "selection_file": building_file.name,
        "has_ASC": n_asc > 0,
        "has_DESC": n_desc > 0,
        "n_ASC": n_asc,
        "n_DESC": n_desc,
    }])

    if manifest_path.exists():
        old = pd.read_csv(manifest_path)

        old = old.loc[
            old["building"].astype(str)
            != str(building)
        ].copy()

        out = pd.concat(
            [old, row],
            ignore_index=True,
        )

    else:
        out = row

    out = (
        out.sort_values("building")
        .reset_index(drop=True)
    )

    out.to_csv(
        manifest_path,
        index=False,
    )


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

def main():
    args = parse_args()

    tracks = []

    for t in args.tracks:
        t = normalize_track(t)

        if t not in tracks:
            tracks.append(t)

    bbox = parse_bbox(args.bbox)
    initial_extent = bbox_to_webmerc(bbox)

    basemap_source = get_basemap_source(
        args.basemap
    )
    basemap_zoom = parse_zoom(
        args.basemap_zoom
    )

    args.out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    building_path = (
        args.out_dir
        / f"{safe_name(args.building)}.csv"
    )

    polygon_path = (
        args.out_dir
        / f"{safe_name(args.building)}_selection_polygons.csv"
    )

    manifest_path = (
        args.out_dir
        / "buildings_manifest.csv"
    )

    if building_path.exists() and not args.overwrite:
        raise FileExistsError(
            f"{building_path} already exists. "
            "Use --overwrite to replace it."
        )

    track_data = {}
    for track in tracks:
        source = args.asc if track == "ASC" else args.desc
        if source is None:
            raise ValueError(f"Supply --{track.lower()} for each selected track")
        print(f"[LOAD] {track}: {source}")
        track_data[track] = subset_bbox(load_points(source, track), bbox)

    if bbox is not None:
        print(
            f"[BBOX] lat={bbox[0]:.6f}:{bbox[1]:.6f}, "
            f"lon={bbox[2]:.6f}:{bbox[3]:.6f}"
        )

    selected_parts = []
    polygon_rows = []

    for track in tracks:
        view = track_data[track]

        print(
            f"\n[SELECT] {args.building} — {track}"
        )
        print(
            f"  candidate PS in study-area view: "
            f"{len(view):,}"
        )

        selected, polygon = interactive_polygon_select(
            view,
            args.building,
            track,
            args.color,
            args.point_size,
            basemap_source,
            basemap_zoom,
            initial_extent,
        )

        if not selected.empty:
            selected_parts.append(
                prepare_output(
                    selected,
                    args.building,
                )
            )

        if polygon is not None:
            for i, (lon, lat) in enumerate(polygon):
                polygon_rows.append({
                    "building": args.building,
                    "track": track,
                    "vertex": i,
                    "X": lon,
                    "Y": lat,
                })

    if selected_parts:
        output = pd.concat(
            selected_parts,
            ignore_index=True,
        )
    else:
        output = pd.DataFrame(
            columns=OUTPUT_COLUMNS
        )

    output.to_csv(
        building_path,
        index=False,
    )

    pd.DataFrame(
        polygon_rows,
        columns=[
            "building",
            "track",
            "vertex",
            "X",
            "Y",
        ],
    ).to_csv(
        polygon_path,
        index=False,
    )

    update_manifest(
        manifest_path,
        args.building,
        building_path,
        output,
    )

    n_asc = int(
        (output["track"] == "ASC").sum()
    ) if len(output) else 0

    n_desc = int(
        (output["track"] == "DESC").sum()
    ) if len(output) else 0

    print("\n[DONE]")
    print(
        f"  building selection: {building_path}"
    )
    print(
        f"  polygon vertices:   {polygon_path}"
    )
    print(
        f"  manifest:           {manifest_path}"
    )
    print(
        f"  ASC PS:             {n_asc:,}"
    )
    print(
        f"  DESC PS:            {n_desc:,}"
    )

    if n_asc == 0 and n_desc == 0:
        print(
            "\n[NOTE] No PSs selected for either track."
        )
    elif n_asc == 0:
        print(
            "\n[NOTE] This is a DESC-only building."
        )
    elif n_desc == 0:
        print(
            "\n[NOTE] This is an ASC-only building."
        )
    else:
        print(
            "\n[NOTE] This building has both ASC and DESC PSs."
        )


if __name__ == "__main__":
    main()
