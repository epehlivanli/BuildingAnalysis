#!/usr/bin/env python3
"""
building_thermal_expansion_analysis_v6.py

Paper-comparable ASC + DSC thermal expansion analysis for high-rise buildings.

Why this version
----------------
The terminology and outputs follow the style used in the related InSAR
thermal-expansion papers:

- Thermal expansion coefficient is reported as:
      alpha x 10^-6 (degC^-1)
  instead of microstrain/degC.

- Thermal parameter versus building height is plotted in:
      mm/degC versus m
  similar to the height-dependent thermal-amplitude analysis used in
  high-rise InSAR studies.

- Building results are summarized in paper-style tables.

Important assumption
--------------------
For each track and each building, the conversion from LOS thermal response to
alpha assumes that the temperature-dependent building motion is mainly vertical:

    k_LOS = b + alpha * (1000 * lU * z)

where:
    k_LOS  = per-PS LOS thermal parameter [mm/degC]
    b      = fitted LOS offset [mm/degC]
    lU     = vertical component of LOS unit vector
    z      = structural height [m]
    alpha  = apparent vertical-equivalent expansion coefficient [degC^-1]

This is therefore an apparent/equivalent coefficient, not automatically a
laboratory material coefficient. ASC and DSC are analyzed separately because
their LOS geometries differ.

Per-PS apparent coefficient:
    alpha_i = (k_LOS,i - b) / (1000 * lU_i * z_i)

For display:
    alpha_i_display = alpha_i * 1e6
so the axis/table unit is:
    alpha x 10^-6 (degC^-1)

Main outputs
------------
thermal_coefficients_per_ps.csv
building_summary.csv

histograms_ASC_4x1.png
histograms_DSC_4x1.png

thermal_parameter_vs_height_ASC_4x1.png
thermal_parameter_vs_height_DSC_4x1.png

building_alpha_ASC_DSC_comparison.png
paper_style_summary_table.png
paper_style_summary_table.csv
literature_range_comparison.png

pairwise_significance_ASC.csv
pairwise_significance_DSC.csv
overall_significance.txt
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy import stats


# =============================================================================
# CLI
# =============================================================================

def parse_args():
    p = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        description=(
            "Paper-comparable ASC + DSC high-rise thermal expansion analysis."
        ),
    )

    p.add_argument("--thermal-params-asc", type=Path, required=True)
    p.add_argument(
        "--thermal-params-desc", "--thermal-params-dsc",
        dest="thermal_params_desc", type=Path, required=True,
    )
    p.add_argument(
        "--building",
        action="append",
        nargs=3,
        required=True,
        metavar=("NAME", "ASC_POINT_FIT", "DSC_POINT_FIT"),
        help="Repeat once per building.",
    )

    p.add_argument("--thermal-model", default="exp")
    p.add_argument(
        "--delta-bic-min",
        type=float,
        default=None,
        help="Optional minimum DeltaBIC. Default uses all selected PS.",
    )
    p.add_argument(
        "--min-height-m",
        type=float,
        default=20.0,
        help="Exclude PS below this structural height.",
    )

    p.add_argument("--hist-bins", type=int, default=35)
    p.add_argument(
        "--hist-percentile-range",
        nargs=2,
        type=float,
        default=[0.5, 99.5],
        metavar=("LOW", "HIGH"),
        help="Percentile range used only for histogram display limits.",
    )

    p.add_argument(
        "--literature-alpha-min",
        type=float,
        default=6.0,
        help="Lower reference value for published high-rise alpha range, x10^-6 /degC.",
    )
    p.add_argument(
        "--literature-alpha-max",
        type=float,
        default=12.0,
        help="Upper reference value for published high-rise alpha range, x10^-6 /degC.",
    )

    p.add_argument(
        "--alpha",
        type=float,
        default=0.05,
        help="Significance level for statistical tests.",
    )
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--out", type=Path, required=True)
    return p.parse_args()


# =============================================================================
# Helpers
# =============================================================================

def normalize_model_name(value):
    x = str(value).strip().lower()
    return "exp" if x in {"exp", "exponential"} else x


def normalize_point_id(series):
    out = []
    for value in series:
        if pd.isna(value):
            out.append("")
            continue
        try:
            f = float(value)
            if np.isfinite(f) and abs(f - round(f)) < 1e-8:
                out.append(str(int(round(f))))
            else:
                out.append(str(value).strip())
        except Exception:
            out.append(str(value).strip())
    return pd.Series(out, index=series.index, dtype="object")


def parse_bool_series(series):
    if pd.api.types.is_bool_dtype(series):
        return series.astype(bool)
    x = series.astype(str).str.strip().str.lower()
    return x.isin(["true", "1", "yes", "y", "t"])


def ensure_columns(df, cols, label):
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"{label}: missing required columns: {missing}")


def linear_fit(x, y):
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    good = np.isfinite(x) & np.isfinite(y)
    x = x[good]
    y = y[good]

    if len(x) < 3:
        raise ValueError("Need at least 3 points for linear fit.")

    X = np.column_stack([np.ones(len(x)), x])
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)

    pred = X @ beta
    residual = y - pred
    ss_res = float(np.sum(residual**2))
    ss_tot = float(np.sum((y - np.mean(y))**2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else np.nan

    return {
        "intercept": float(beta[0]),
        "slope": float(beta[1]),
        "r2": r2,
        "pred": pred,
    }


# =============================================================================
# Thermal parameter table
# =============================================================================

def load_thermal_params(path, model, track):
    df = pd.read_csv(path)
    ensure_columns(
        df,
        ["point_id", "model", "thermal_term", "BIC", "thermal_coeff_mm_C"],
        f"{track} thermal parameters",
    )

    wanted = normalize_model_name(model)
    d = df.loc[
        df["model"].astype(str).map(normalize_model_name) == wanted
    ].copy()

    if d.empty:
        raise ValueError(f"{track}: no rows found for model={model}")

    d["_thermal_bool"] = parse_bool_series(d["thermal_term"])

    no = d.loc[~d["_thermal_bool"]].copy()
    th = d.loc[d["_thermal_bool"]].copy()

    no["_pid"] = normalize_point_id(no["point_id"])
    th["_pid"] = normalize_point_id(th["point_id"])

    no = no[["_pid", "BIC"]].rename(columns={"BIC": "BIC_no_thermal"})
    th = th[["_pid", "BIC", "thermal_coeff_mm_C"]].rename(
        columns={"BIC": "BIC_with_thermal"}
    )

    m = no.merge(th, on="_pid", how="inner", validate="one_to_one")

    for c in ["BIC_no_thermal", "BIC_with_thermal", "thermal_coeff_mm_C"]:
        m[c] = pd.to_numeric(m[c], errors="coerce")

    m["delta_BIC"] = m["BIC_no_thermal"] - m["BIC_with_thermal"]
    return m


# =============================================================================
# Building processing
# =============================================================================

def fit_building_vertical_equivalent(df):
    """
    Paper-comparable building fit under vertical-motion assumption:

        k_LOS = b + alpha * (1000*lU*z)

    alpha is [degC^-1].
    """

    k = df["thermal_coeff_mm_C"].to_numpy(float)
    x = (
        1000.0
        * df["los_U"].to_numpy(float)
        * df["height_m"].to_numpy(float)
    )

    fit = linear_fit(x, k)

    return (
        fit["intercept"],
        fit["slope"],
        fit["r2"],
    )


def load_building(name, track, point_fit_path, thermal_params,
                  delta_bic_min, min_height_m):

    df = pd.read_csv(point_fit_path)

    ensure_columns(
        df,
        ["point_id", "height_m", "los_U", "thermal_coeff_mm_C"],
        f"{name} {track}",
    )

    df = df.copy()
    df["_pid"] = normalize_point_id(df["point_id"])

    m = df.merge(
        thermal_params,
        on="_pid",
        how="left",
        suffixes=("_point_fit", "_thermal_params"),
        validate="many_to_one",
    )

    k_pf = pd.to_numeric(
        m["thermal_coeff_mm_C_point_fit"], errors="coerce"
    )
    k_tp = pd.to_numeric(
        m["thermal_coeff_mm_C_thermal_params"], errors="coerce"
    )
    m["thermal_coeff_mm_C"] = k_tp.where(np.isfinite(k_tp), k_pf)

    for c in ["height_m", "los_U", "thermal_coeff_mm_C", "delta_BIC"]:
        m[c] = pd.to_numeric(m[c], errors="coerce")

    keep = (
        np.isfinite(m["height_m"])
        & np.isfinite(m["los_U"])
        & np.isfinite(m["thermal_coeff_mm_C"])
        & (m["height_m"] >= min_height_m)
        & (m["los_U"] > 0)
    )

    if delta_bic_min is not None:
        keep &= (
            np.isfinite(m["delta_BIC"])
            & (m["delta_BIC"] > delta_bic_min)
        )

    m = m.loc[keep].copy().reset_index(drop=True)

    if len(m) < 3:
        raise ValueError(
            f"{name} {track}: too few points after filtering."
        )

    intercept, building_alpha, r2 = fit_building_vertical_equivalent(m)

    # Direct height relationship in the paper-style observable:
    # k_LOS [mm/degC] versus z [m].
    hz = linear_fit(
        m["height_m"].to_numpy(float),
        m["thermal_coeff_mm_C"].to_numpy(float),
    )

    m["building"] = name
    m["track"] = track

    m["building_intercept_mm_per_C"] = intercept
    m["building_alpha_per_C"] = building_alpha
    m["building_alpha_x1e6_per_C"] = building_alpha * 1e6
    m["vertical_equivalent_fit_R2"] = r2

    m["thermal_height_gradient_mm_per_C_per_m"] = hz["slope"]
    m["thermal_height_gradient_R2"] = hz["r2"]

    m["alpha_apparent_per_C"] = (
        (m["thermal_coeff_mm_C"] - intercept)
        / (1000.0 * m["los_U"] * m["height_m"])
    )

    # Display in the same numerical form commonly used in the papers:
    # alpha x 10^-6 (degC^-1).
    m["alpha_apparent_x1e6_per_C"] = (
        m["alpha_apparent_per_C"] * 1e6
    )

    return m, {
        "intercept": intercept,
        "building_alpha": building_alpha,
        "vertical_R2": r2,
        "height_gradient": hz["slope"],
        "height_gradient_R2": hz["r2"],
        "height_intercept": hz["intercept"],
    }


# =============================================================================
# Summary statistics
# =============================================================================

def building_summary(name, track, df, fitinfo,
                     literature_min, literature_max):

    v = df["alpha_apparent_x1e6_per_C"].to_numpy(float)
    v = v[np.isfinite(v)]

    mean = float(np.mean(v))
    sd = float(np.std(v, ddof=1))

    if mean < literature_min:
        relation = "below"
    elif mean > literature_max:
        relation = "above"
    else:
        relation = "within"

    return {
        "building": name,
        "track": track,
        "N_PS": len(v),

        "alpha_mean_x1e6_per_C": mean,
        "alpha_SD_x1e6_per_C": sd,

        "alpha_building_fit_x1e6_per_C":
            fitinfo["building_alpha"] * 1e6,

        "vertical_equivalent_fit_R2":
            fitinfo["vertical_R2"],

        "thermal_height_gradient_mm_per_C_per_m":
            fitinfo["height_gradient"],

        "thermal_height_gradient_R2":
            fitinfo["height_gradient_R2"],

        "published_6_12_relation": relation,
    }


def pairwise_tests(building_map, alpha_level):
    names = list(building_map.keys())
    rows = []

    n_pairs = len(names) * (len(names) - 1) // 2
    corrected_alpha = alpha_level / max(n_pairs, 1)

    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a = names[i]
            b = names[j]

            va = (
                building_map[a]["alpha_apparent_x1e6_per_C"]
                .dropna()
                .to_numpy(float)
            )
            vb = (
                building_map[b]["alpha_apparent_x1e6_per_C"]
                .dropna()
                .to_numpy(float)
            )

            _, p = stats.ttest_ind(
                va, vb, equal_var=False, nan_policy="omit"
            )

            rows.append({
                "building_A": a,
                "building_B": b,
                "alpha_mean_A_x1e6_per_C": float(np.mean(va)),
                "alpha_mean_B_x1e6_per_C": float(np.mean(vb)),
                "difference_A_minus_B_x1e6_per_C":
                    float(np.mean(va) - np.mean(vb)),
                "p_value": float(p),
                "significant_p_lt_0_05": bool(p < alpha_level),
                "significant_after_6_pair_correction":
                    bool(p < corrected_alpha),
            })

    return pd.DataFrame(rows), corrected_alpha


# =============================================================================
# Plotting
# =============================================================================

def common_hist_edges(building_map, n_bins, pct_range):
    pooled = np.concatenate([
        d["alpha_apparent_x1e6_per_C"].dropna().to_numpy(float)
        for d in building_map.values()
    ])

    lo, hi = np.percentile(pooled, pct_range)

    if hi <= lo:
        lo = float(np.min(pooled))
        hi = float(np.max(pooled))

    return np.linspace(lo, hi, n_bins + 1)


def plot_histograms(track, building_map, summary_df,
                    edges, outpath, dpi):

    names = list(building_map.keys())

    fig, axes = plt.subplots(
        len(names), 1,
        figsize=(10, 11.5),
        sharex=True,
        constrained_layout=True,
    )

    if len(names) == 1:
        axes = [axes]

    for ax, name in zip(axes, names):
        vals = (
            building_map[name]["alpha_apparent_x1e6_per_C"]
            .dropna()
            .to_numpy(float)
        )

        row = summary_df.loc[
            (summary_df["building"] == name)
            & (summary_df["track"] == track)
        ].iloc[0]

        ax.hist(vals, bins=edges, alpha=0.8)

        mean = row["alpha_mean_x1e6_per_C"]
        sd = row["alpha_SD_x1e6_per_C"]

        ax.axvline(mean, linewidth=2)

        ax.text(
            0.98, 0.92,
            f"Mean α = {mean:.2f} ×10⁻⁶ °C⁻¹\n"
            f"SD = {sd:.2f} ×10⁻⁶ °C⁻¹\n"
            f"N = {int(row['N_PS'])}",
            transform=ax.transAxes,
            ha="right",
            va="top",
            bbox=dict(
                boxstyle="round",
                facecolor="white",
                alpha=0.88,
            ),
        )

        ax.set_title(name, loc="left")
        ax.set_ylabel("PS count")
        ax.grid(axis="y", alpha=0.18)

    axes[-1].set_xlabel(
        r"Apparent thermal expansion coefficient, "
        r"$\alpha$  [$\times 10^{-6}\ ^\circ$C$^{-1}$]"
    )

    fig.suptitle(
        f"{track} thermal expansion coefficient distributions",
        fontsize=15,
    )

    fig.savefig(outpath, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def plot_thermal_parameter_vs_height(
    track,
    building_map,
    summary_df,
    outpath,
    dpi,
):
    """
    Observable equivalent of the height-dependence figures used in
    high-rise thermal expansion papers:
        y = k_LOS [mm/degC]
        x = structural height [m]
    """

    names = list(building_map.keys())

    fig, axes = plt.subplots(
        len(names), 1,
        figsize=(9.5, 12.0),
        sharex=False,
        constrained_layout=True,
    )

    if len(names) == 1:
        axes = [axes]

    for ax, name in zip(axes, names):
        d = building_map[name]

        x = d["height_m"].to_numpy(float)
        y = d["thermal_coeff_mm_C"].to_numpy(float)

        fit = linear_fit(x, y)

        xx = np.linspace(np.nanmin(x), np.nanmax(x), 200)
        yy = fit["intercept"] + fit["slope"] * xx

        ax.scatter(x, y, s=12, alpha=0.45)
        ax.plot(xx, yy, linewidth=2.0)

        row = summary_df.loc[
            (summary_df["building"] == name)
            & (summary_df["track"] == track)
        ].iloc[0]

        ax.text(
            0.02, 0.94,
            f"Gradient = {fit['slope']:.4f} mm °C⁻¹ m⁻¹\n"
            f"$R^2$ = {fit['r2']:.3f}\n"
            f"α = {row['alpha_building_fit_x1e6_per_C']:.2f} ×10⁻⁶ °C⁻¹",
            transform=ax.transAxes,
            ha="left",
            va="top",
            bbox=dict(
                boxstyle="round",
                facecolor="white",
                alpha=0.88,
            ),
        )

        ax.set_title(name, loc="left")
        ax.set_xlabel("Structural height, H (m)")
        ax.set_ylabel(
            r"LOS thermal parameter, $k_{\rm LOS}$ (mm °C$^{-1}$)"
        )
        ax.grid(alpha=0.18)

    fig.suptitle(
        f"{track}: temperature-related LOS response versus building height",
        fontsize=15,
    )

    fig.savefig(outpath, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def plot_building_alpha_comparison(
    summary_df,
    literature_min,
    literature_max,
    outpath,
    dpi,
):
    """
    Side-by-side ASC/DSC building coefficients plus the 6-12 x10^-6 /degC
    reference interval reported for most high-rise buildings in Zhou et al. 2024.
    """

    buildings = list(dict.fromkeys(summary_df["building"].tolist()))
    x = np.arange(len(buildings), dtype=float)

    fig, ax = plt.subplots(
        figsize=(10, 5.6),
        constrained_layout=True,
    )

    ax.axhspan(
        literature_min,
        literature_max,
        alpha=0.15,
        label=(
            f"Published high-rise range "
            f"({literature_min:g}–{literature_max:g})"
        ),
    )

    for offset, track, marker in [
        (-0.10, "ASC", "o"),
        (+0.10, "DSC", "s"),
    ]:
        vals = []
        errs = []

        for b in buildings:
            row = summary_df.loc[
                (summary_df["building"] == b)
                & (summary_df["track"] == track)
            ].iloc[0]

            vals.append(row["alpha_mean_x1e6_per_C"])
            errs.append(row["alpha_SD_x1e6_per_C"])

        vals = np.asarray(vals, float)
        errs = np.asarray(errs, float)

        ax.errorbar(
            x + offset,
            vals,
            yerr=errs,
            fmt=marker,
            capsize=4,
            linewidth=1.2,
            markersize=7,
            label=f"{track}: mean ± SD",
        )

    ax.axhline(0.0, linewidth=0.8)

    ax.set_xticks(x)
    ax.set_xticklabels(buildings, rotation=18, ha="right")

    ax.set_ylabel(
        r"Apparent $\alpha$ [$\times 10^{-6}\ ^\circ$C$^{-1}$]"
    )

    ax.set_title(
        "Building thermal expansion coefficients: ASC and DSC"
    )

    ax.legend()
    ax.grid(axis="y", alpha=0.2)

    fig.savefig(outpath, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def plot_literature_range_comparison(
    summary_df,
    literature_min,
    literature_max,
    outpath,
    dpi,
):
    """
    DESC-only comparison to the literature range because the current data
    show that the vertical-equivalent assumption is much better supported
    for DESC than for most ASC buildings.
    """

    d = summary_df.loc[summary_df["track"] == "DSC"].copy()

    fig, ax = plt.subplots(
        figsize=(9.5, 5.0),
        constrained_layout=True,
    )

    y = np.arange(len(d))

    ax.axvspan(
        literature_min,
        literature_max,
        alpha=0.15,
        label=(
            f"Zhou et al. (2024): most buildings "
            f"{literature_min:g}–{literature_max:g}"
            r" $\times10^{-6}\ ^\circ$C$^{-1}$"
        ),
    )

    ax.errorbar(
        d["alpha_mean_x1e6_per_C"],
        y,
        xerr=d["alpha_SD_x1e6_per_C"],
        fmt="o",
        capsize=4,
        markersize=7,
        linewidth=1.2,
        label="This study: DESC mean ± SD",
    )

    ax.set_yticks(y)
    ax.set_yticklabels(d["building"])

    ax.set_xlabel(
        r"Thermal expansion coefficient, "
        r"$\alpha$ [$\times10^{-6}\ ^\circ$C$^{-1}$]"
    )

    ax.set_title(
        "DESC building coefficients compared with published high-rise range"
    )

    ax.grid(axis="x", alpha=0.2)
    ax.legend()

    fig.savefig(outpath, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def make_paper_style_table(summary_df, out_csv, out_png, dpi):
    """
    Create one compact comparison table, similar in purpose to the comparative
    result tables used in the related papers.
    """

    buildings = list(dict.fromkeys(summary_df["building"].tolist()))

    rows = []
    for b in buildings:
        a = summary_df.loc[
            (summary_df["building"] == b)
            & (summary_df["track"] == "ASC")
        ].iloc[0]

        d = summary_df.loc[
            (summary_df["building"] == b)
            & (summary_df["track"] == "DSC")
        ].iloc[0]

        rows.append({
            "Building": b,

            "ASC N": int(a["N_PS"]),
            "ASC alpha x10^-6 /C":
                a["alpha_mean_x1e6_per_C"],
            "ASC SD x10^-6 /C":
                a["alpha_SD_x1e6_per_C"],
            "ASC R2":
                a["vertical_equivalent_fit_R2"],

            "DSC N": int(d["N_PS"]),
            "DSC alpha x10^-6 /C":
                d["alpha_mean_x1e6_per_C"],
            "DSC SD x10^-6 /C":
                d["alpha_SD_x1e6_per_C"],
            "DSC R2":
                d["vertical_equivalent_fit_R2"],

            "DSC vs published 6-12":
                d["published_6_12_relation"],
        })

    table_df = pd.DataFrame(rows)
    table_df.to_csv(out_csv, index=False)

    display = table_df.copy()

    for c in [
        "ASC alpha x10^-6 /C",
        "ASC SD x10^-6 /C",
        "DSC alpha x10^-6 /C",
        "DSC SD x10^-6 /C",
    ]:
        display[c] = display[c].map(lambda x: f"{x:.2f}")

    for c in ["ASC R2", "DSC R2"]:
        display[c] = display[c].map(lambda x: f"{x:.3f}")

    fig, ax = plt.subplots(
        figsize=(15, 2.7 + 0.55 * len(display)),
        constrained_layout=True,
    )
    ax.axis("off")

    tbl = ax.table(
        cellText=display.values,
        colLabels=display.columns,
        cellLoc="center",
        loc="center",
    )

    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8.5)
    tbl.scale(1.0, 1.5)

    ax.set_title(
        r"Building thermal expansion results "
        r"($\alpha \times 10^{-6}\ ^\circ$C$^{-1}$)",
        pad=14,
    )

    fig.savefig(out_png, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


# =============================================================================
# Main
# =============================================================================

def main():
    args = parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    print(f"[LOAD] ASC thermal parameters: {args.thermal_params_asc}")
    params_asc = load_thermal_params(
        args.thermal_params_asc,
        args.thermal_model,
        "ASC",
    )

    print(f"[LOAD] DSC thermal parameters: {args.thermal_params_desc}")
    params_dsc = load_thermal_params(
        args.thermal_params_desc,
        args.thermal_model,
        "DSC",
    )

    track_maps = {"ASC": {}, "DSC": {}}
    all_rows = []
    summaries = []

    for name, asc_point_fit, dsc_point_fit in args.building:
        print(f"\n[BUILDING] {name}")

        for track, point_fit, params in [
            ("ASC", Path(asc_point_fit), params_asc),
            ("DSC", Path(dsc_point_fit), params_dsc),
        ]:

            d, fitinfo = load_building(
                name,
                track,
                point_fit,
                params,
                args.delta_bic_min,
                args.min_height_m,
            )

            track_maps[track][name] = d
            all_rows.append(d)

            s = building_summary(
                name,
                track,
                d,
                fitinfo,
                args.literature_alpha_min,
                args.literature_alpha_max,
            )
            summaries.append(s)

            print(
                f"  {track}: N={s['N_PS']:,} | "
                f"mean alpha={s['alpha_mean_x1e6_per_C']:.3f} x10^-6 /degC | "
                f"SD={s['alpha_SD_x1e6_per_C']:.3f} x10^-6 /degC | "
                f"building fit alpha={s['alpha_building_fit_x1e6_per_C']:.3f} x10^-6 /degC | "
                f"R2={s['vertical_equivalent_fit_R2']:.3f} | "
                f"height gradient={s['thermal_height_gradient_mm_per_C_per_m']:.5f} mm/degC/m"
            )

    all_df = pd.concat(all_rows, ignore_index=True, sort=False)
    summary_df = pd.DataFrame(summaries)

    all_path = args.out / "thermal_coefficients_per_ps.csv"
    summary_path = args.out / "building_summary.csv"

    all_df.to_csv(all_path, index=False)
    summary_df.to_csv(summary_path, index=False)

    # Histograms and observable height plots for ASC/DSC.
    for track in ["ASC", "DSC"]:

        edges = common_hist_edges(
            track_maps[track],
            args.hist_bins,
            args.hist_percentile_range,
        )

        plot_histograms(
            track,
            track_maps[track],
            summary_df,
            edges,
            args.out / f"histograms_{track}_4x1.png",
            args.dpi,
        )

        plot_thermal_parameter_vs_height(
            track,
            track_maps[track],
            summary_df,
            args.out / f"thermal_parameter_vs_height_{track}_4x1.png",
            args.dpi,
        )

    # Literature-comparison visuals.
    plot_building_alpha_comparison(
        summary_df,
        args.literature_alpha_min,
        args.literature_alpha_max,
        args.out / "building_alpha_ASC_DSC_comparison.png",
        args.dpi,
    )

    plot_literature_range_comparison(
        summary_df,
        args.literature_alpha_min,
        args.literature_alpha_max,
        args.out / "literature_range_comparison_DESC.png",
        args.dpi,
    )

    make_paper_style_table(
        summary_df,
        args.out / "paper_style_summary_table.csv",
        args.out / "paper_style_summary_table.png",
        args.dpi,
    )

    # Keep the prior significance outputs, but do not make them the main result.
    overall_lines = []

    for track in ["ASC", "DSC"]:
        pair_df, corrected_alpha = pairwise_tests(
            track_maps[track],
            args.alpha,
        )

        pair_df.to_csv(
            args.out / f"pairwise_significance_{track}.csv",
            index=False,
        )

        groups = [
            track_maps[track][name]["alpha_apparent_x1e6_per_C"]
            .dropna()
            .to_numpy(float)
            for name in track_maps[track]
        ]

        _, p_overall = stats.f_oneway(*groups)

        overall_lines.append(
            f"{track}: ANOVA p-value = {p_overall:.6g}; "
            + (
                "building means differ significantly"
                if p_overall < args.alpha
                else "no significant overall difference detected"
            )
            + f"; pairwise corrected threshold = {corrected_alpha:.6g}"
        )

    overall_path = args.out / "overall_significance.txt"
    overall_path.write_text(
        "ASC + DSC building thermal expansion comparison\n"
        "==============================================\n\n"
        + "\n".join(overall_lines)
        + "\n"
    )

    print("\n[DONE]")
    print(f"  per-PS coefficients:                  {all_path}")
    print(f"  building summary:                     {summary_path}")
    print(f"  ASC histograms:                       {args.out / 'histograms_ASC_4x1.png'}")
    print(f"  DSC histograms:                       {args.out / 'histograms_DSC_4x1.png'}")
    print(f"  ASC thermal response vs height:       {args.out / 'thermal_parameter_vs_height_ASC_4x1.png'}")
    print(f"  DSC thermal response vs height:       {args.out / 'thermal_parameter_vs_height_DSC_4x1.png'}")
    print(f"  ASC/DSC coefficient comparison:       {args.out / 'building_alpha_ASC_DSC_comparison.png'}")
    print(f"  literature comparison (DESC):        {args.out / 'literature_range_comparison_DESC.png'}")
    print(f"  paper-style table PNG:                {args.out / 'paper_style_summary_table.png'}")
    print(f"  paper-style table CSV:                {args.out / 'paper_style_summary_table.csv'}")
    print(f"  overall significance:                 {overall_path}")

    print("\nSummary:")
    cols = [
        "building",
        "track",
        "N_PS",
        "alpha_mean_x1e6_per_C",
        "alpha_SD_x1e6_per_C",
        "alpha_building_fit_x1e6_per_C",
        "vertical_equivalent_fit_R2",
        "thermal_height_gradient_mm_per_C_per_m",
    ]
    print(summary_df[cols].to_string(index=False))


if __name__ == "__main__":
    main()
