"""Georgia Power Energy Dashboard — Flask backend."""

import glob
import os
from datetime import datetime, timedelta
from functools import lru_cache

import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "output")


def _find_csv(pattern: str) -> str | None:
    matches = sorted(glob.glob(os.path.join(OUTPUT_DIR, pattern)))
    return matches[0] if matches else None

_df: pd.DataFrame | None = None
_hdf: pd.DataFrame | None = None
_cache: dict = {}

SEASON_MAP = {12: "Winter", 1: "Winter", 2: "Winter",
              3: "Spring", 4: "Spring", 5: "Spring",
              6: "Summer", 7: "Summer", 8: "Summer",
              9: "Fall", 10: "Fall", 11: "Fall"}


# ---------------------------------------------------------------------------
# Data Loading
# ---------------------------------------------------------------------------

def _load_data() -> pd.DataFrame:
    path = _find_csv("daily_usage_*_all.csv")
    if not path:
        raise FileNotFoundError(
            "No daily_usage_*_all.csv found in output/. "
            "Run `python pull_usage.py` first to fetch your usage data."
        )
    df = pd.read_csv(path, parse_dates=["date"])
    df = df.dropna(subset=["usage_kwh", "cost_dollars"])
    df = df.sort_values("date").reset_index(drop=True)
    df["year_month"] = df["date"].dt.to_period("M").astype(str)
    df["day_of_week"] = df["date"].dt.dayofweek
    df["day_name"] = df["date"].dt.day_name()
    df["avg_temp_f"] = ((df["low_temp_f"] + df["high_temp_f"]) / 2).round(1)
    df["rate_per_kwh"] = (df["cost_dollars"] / df["usage_kwh"]).round(4)
    df["week_of_year"] = df["date"].dt.isocalendar().week.astype(int)
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.month
    df["day"] = df["date"].dt.day
    df["season"] = df["month"].map(SEASON_MAP)
    return df


def _load_hourly_data() -> pd.DataFrame:
    path = _find_csv("hourly_usage_*_all.csv")
    if not path:
        return pd.DataFrame()
    df = pd.read_csv(path, parse_dates=["datetime"])
    df = df.dropna(subset=["usage_kwh"])
    df = df.sort_values("datetime").reset_index(drop=True)
    df["date"] = df["datetime"].dt.date
    df["hour"] = df["datetime"].dt.hour
    df["day_of_week"] = df["datetime"].dt.dayofweek
    df["is_weekend"] = df["day_of_week"] >= 5
    df["year"] = df["datetime"].dt.year
    df["month"] = df["datetime"].dt.month
    df["rate_per_kwh"] = (df["cost_dollars"] / df["usage_kwh"]).where(df["usage_kwh"] > 0).round(4)
    df["season"] = df["month"].map(SEASON_MAP)
    df["is_peak_hour"] = df["hour"].between(14, 19)
    return df


def get_df() -> pd.DataFrame:
    global _df
    if _df is None:
        _df = _load_data()
    return _df


def get_hdf() -> pd.DataFrame:
    global _hdf
    if _hdf is None:
        _hdf = _load_hourly_data()
    return _hdf


def _ensure_cache():
    if not _cache:
        _precompute()


# ---------------------------------------------------------------------------
# Compute Functions — called once at startup, results stored in _cache
# ---------------------------------------------------------------------------

def _compute_kpis(df: pd.DataFrame) -> dict:
    today = df["date"].max()
    today_row = df[df["date"] == today].iloc[0]
    cur_month = today.to_period("M")
    cm = df[df["date"].dt.to_period("M") == cur_month]
    cm_total_kwh = cm["usage_kwh"].sum()
    cm_total_cost = cm["cost_dollars"].sum()
    days_in_month = today.days_in_month
    days_elapsed = today.day
    cm_proj_kwh = round(cm_total_kwh / days_elapsed * days_in_month, 1) if days_elapsed else 0
    cm_proj_cost = round(cm_total_cost / days_elapsed * days_in_month, 2) if days_elapsed else 0
    prev_month = cur_month - 1
    pm = df[df["date"].dt.to_period("M") == prev_month]
    pm_total_kwh = pm["usage_kwh"].sum()
    pm_total_cost = pm["cost_dollars"].sum()
    mom_kwh_pct = round((cm_proj_kwh - pm_total_kwh) / pm_total_kwh * 100, 1) if pm_total_kwh else 0
    last30 = df[df["date"] > today - timedelta(days=30)]
    last7 = df[df["date"] > today - timedelta(days=7)]
    roll30_kwh = round(last30["usage_kwh"].mean(), 1)
    roll7_kwh = round(last7["usage_kwh"].mean(), 1)
    ytd = df[df["date"].dt.year == today.year]
    ytd_cost = round(ytd["cost_dollars"].sum(), 2)
    ytd_kwh = round(ytd["usage_kwh"].sum(), 1)
    total_kwh = round(df["usage_kwh"].sum(), 1)
    total_cost = round(df["cost_dollars"].sum(), 2)
    avg_rate = round(df["rate_per_kwh"].mean(), 4)
    return {
        "latest_date": today.strftime("%Y-%m-%d"),
        "latest_kwh": float(today_row["usage_kwh"]),
        "latest_cost": float(today_row["cost_dollars"]),
        "latest_high_temp": float(today_row["high_temp_f"]) if pd.notna(today_row["high_temp_f"]) else None,
        "latest_low_temp": float(today_row["low_temp_f"]) if pd.notna(today_row["low_temp_f"]) else None,
        "current_month": str(cur_month),
        "cm_total_kwh": round(float(cm_total_kwh), 1),
        "cm_total_cost": round(float(cm_total_cost), 2),
        "cm_proj_kwh": float(cm_proj_kwh),
        "cm_proj_cost": float(cm_proj_cost),
        "cm_days_elapsed": days_elapsed,
        "cm_days_total": days_in_month,
        "prev_month": str(prev_month),
        "pm_total_kwh": round(float(pm_total_kwh), 1),
        "pm_total_cost": round(float(pm_total_cost), 2),
        "mom_kwh_pct": float(mom_kwh_pct),
        "roll30_kwh": float(roll30_kwh),
        "roll7_kwh": float(roll7_kwh),
        "ytd_cost": float(ytd_cost),
        "ytd_kwh": float(ytd_kwh),
        "total_kwh": float(total_kwh),
        "total_cost": float(total_cost),
        "avg_rate": float(avg_rate),
        "data_start": df["date"].min().strftime("%Y-%m-%d"),
        "data_end": df["date"].max().strftime("%Y-%m-%d"),
        "total_days": len(df),
    }


def _compute_monthly(df: pd.DataFrame) -> list:
    monthly = df.groupby("year_month").agg(
        total_kwh=("usage_kwh", "sum"),
        avg_kwh=("usage_kwh", "mean"),
        max_kwh=("usage_kwh", "max"),
        min_kwh=("usage_kwh", "min"),
        total_cost=("cost_dollars", "sum"),
        avg_cost=("cost_dollars", "mean"),
        avg_temp=("avg_temp_f", "mean"),
        count=("usage_kwh", "count"),
    ).reset_index()
    monthly = monthly.sort_values("year_month")
    monthly["mom_kwh_pct"] = monthly["total_kwh"].pct_change().mul(100).round(1)
    monthly["mom_cost_pct"] = monthly["total_cost"].pct_change().mul(100).round(1)
    for col in ["total_kwh", "avg_kwh", "max_kwh", "min_kwh", "total_cost", "avg_cost", "avg_temp"]:
        monthly[col] = monthly[col].round(2)
    return monthly.fillna(0).to_dict(orient="records")


def _compute_yearly(df: pd.DataFrame) -> dict:
    df_c = df.copy()
    df_c["month_num"] = df_c["date"].dt.month
    pivot = df_c.groupby(["year", "month_num"]).agg(
        total_kwh=("usage_kwh", "sum"),
        avg_kwh=("usage_kwh", "mean"),
        total_cost=("cost_dollars", "sum"),
    ).reset_index()
    years = sorted(pivot["year"].unique().tolist())
    month_names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                   "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    series = {}
    for y in years:
        ydata = pivot[pivot["year"] == y]
        row = {"total_kwh": [None]*12, "avg_kwh": [None]*12, "total_cost": [None]*12}
        for _, r in ydata.iterrows():
            idx = int(r["month_num"]) - 1
            row["total_kwh"][idx] = round(float(r["total_kwh"]), 1)
            row["avg_kwh"][idx] = round(float(r["avg_kwh"]), 1)
            row["total_cost"][idx] = round(float(r["total_cost"]), 2)
        series[str(y)] = row
    return {"months": month_names, "series": series}


def _compute_temperature(df: pd.DataFrame) -> list:
    subset = df[["avg_temp_f", "usage_kwh", "cost_dollars"]].dropna().copy()
    conditions = [subset["avg_temp_f"] < 45, subset["avg_temp_f"] < 65, subset["avg_temp_f"] < 80]
    subset["season"] = np.select(conditions, ["cold", "mild", "warm"], default="hot")
    return subset.rename(columns={"avg_temp_f": "avg_temp", "cost_dollars": "cost"}).to_dict(orient="records")


def _compute_dow(df: pd.DataFrame) -> list:
    dow = df.groupby("day_of_week").agg(
        avg_kwh=("usage_kwh", "mean"),
        median_kwh=("usage_kwh", "median"),
        avg_cost=("cost_dollars", "mean"),
        count=("usage_kwh", "count"),
    ).reset_index()
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    dow["day_name"] = dow["day_of_week"].map(lambda x: day_names[x])
    dow["avg_kwh"] = dow["avg_kwh"].round(1)
    dow["median_kwh"] = dow["median_kwh"].round(1)
    dow["avg_cost"] = dow["avg_cost"].round(2)
    return dow.to_dict(orient="records")


def _compute_cost_analysis(df: pd.DataFrame) -> list:
    monthly = df.groupby("year_month").agg(
        total_kwh=("usage_kwh", "sum"),
        total_cost=("cost_dollars", "sum"),
        avg_rate=("rate_per_kwh", "mean"),
    ).reset_index().sort_values("year_month")
    monthly["avg_rate"] = monthly["avg_rate"].round(4)
    monthly["total_kwh"] = monthly["total_kwh"].round(1)
    monthly["total_cost"] = monthly["total_cost"].round(2)
    monthly["cumulative_cost"] = monthly["total_cost"].cumsum().round(2)
    return monthly.to_dict(orient="records")


def _compute_heatmap(df: pd.DataFrame) -> dict:
    records = df[["date", "usage_kwh", "year", "month", "day", "day_of_week", "week_of_year"]].copy()
    records["date"] = records["date"].dt.strftime("%Y-%m-%d")
    records["usage_kwh"] = records["usage_kwh"].round(1)
    years = sorted(df["year"].unique().tolist())
    return {"years": years, "data": records.to_dict(orient="records")}


def _compute_hourly_hod(hdf: pd.DataFrame) -> dict:
    """Hour-of-day profiles for all, weekday, weekend, and compare."""
    if hdf.empty:
        return {"all": [], "weekday": [], "weekend": [], "compare": {"weekday": [], "weekend": []}}

    def _agg(subset):
        grouped = subset.groupby("hour").agg(
            avg_kwh=("usage_kwh", "mean"),
            median_kwh=("usage_kwh", "median"),
            max_kwh=("usage_kwh", "max"),
            avg_cost=("cost_dollars", "mean"),
            avg_rate=("rate_per_kwh", "mean"),
            count=("usage_kwh", "count"),
        ).reset_index()
        for col in ["avg_kwh", "median_kwh", "max_kwh", "avg_cost", "avg_rate"]:
            grouped[col] = grouped[col].round(3)
        return grouped.to_dict(orient="records")

    return {
        "all": _agg(hdf),
        "weekday": _agg(hdf[~hdf["is_weekend"]]),
        "weekend": _agg(hdf[hdf["is_weekend"]]),
        "compare": {
            "weekday": _agg(hdf[~hdf["is_weekend"]]),
            "weekend": _agg(hdf[hdf["is_weekend"]]),
        },
    }


def _compute_hourly_peak(hdf: pd.DataFrame) -> dict:
    if hdf.empty:
        return {"distribution": [], "most_common_peak_hour": 0, "avg_peak_usage": 0, "max_peak_usage": 0, "total_days": 0}
    daily_peaks = hdf.loc[hdf.groupby("date")["usage_kwh"].idxmax()]
    dist = daily_peaks["hour"].value_counts().sort_index()
    distribution = [{"hour": int(h), "count": int(c)} for h, c in dist.items()]
    return {
        "distribution": distribution,
        "most_common_peak_hour": int(dist.idxmax()),
        "avg_peak_usage": round(float(daily_peaks["usage_kwh"].mean()), 3),
        "max_peak_usage": round(float(daily_peaks["usage_kwh"].max()), 3),
        "total_days": len(daily_peaks),
    }


def _compute_hourly_cost(hdf: pd.DataFrame) -> dict:
    """Cost by hour for all, weekday, weekend."""
    if hdf.empty:
        return {"all": [], "weekday": [], "weekend": []}

    def _agg(subset):
        grouped = subset.groupby("hour").agg(
            avg_cost=("cost_dollars", "mean"),
            median_cost=("cost_dollars", "median"),
            total_cost=("cost_dollars", "sum"),
            avg_rate=("rate_per_kwh", "mean"),
            avg_kwh=("usage_kwh", "mean"),
            count=("usage_kwh", "count"),
        ).reset_index()
        for col in ["avg_cost", "median_cost", "total_cost", "avg_rate", "avg_kwh"]:
            grouped[col] = grouped[col].round(3)
        return grouped.to_dict(orient="records")

    return {
        "all": _agg(hdf),
        "weekday": _agg(hdf[~hdf["is_weekend"]]),
        "weekend": _agg(hdf[hdf["is_weekend"]]),
    }


def _compute_seasonal_profile(hdf: pd.DataFrame) -> dict:
    if hdf.empty:
        return {s: [] for s in ["Winter", "Spring", "Summer", "Fall"]}
    result = {}
    for season in ["Winter", "Spring", "Summer", "Fall"]:
        subset = hdf[hdf["season"] == season]
        if subset.empty:
            result[season] = []
            continue
        grouped = subset.groupby("hour").agg(
            avg_kwh=("usage_kwh", "mean"),
            avg_cost=("cost_dollars", "mean"),
            avg_temp=("temp_f", "mean"),
            count=("usage_kwh", "count"),
        ).reset_index()
        for col in ["avg_kwh", "avg_cost", "avg_temp"]:
            grouped[col] = grouped[col].round(3)
        result[season] = grouped.to_dict(orient="records")
    return result


def _compute_hourly_heatmap(hdf: pd.DataFrame) -> dict:
    if hdf.empty:
        return {"years": [], "stats": {}, "data": []}
    years = sorted(hdf["year"].unique().tolist())
    usages = hdf["usage_kwh"].dropna()
    stats = {
        "min": round(float(usages.min()), 2),
        "max": round(float(usages.max()), 2),
        "p25": round(float(usages.quantile(0.25)), 2),
        "p50": round(float(usages.quantile(0.50)), 2),
        "p75": round(float(usages.quantile(0.75)), 2),
        "p95": round(float(usages.quantile(0.95)), 2),
    }
    records = hdf[["datetime", "hour", "usage_kwh"]].copy()
    records["date"] = records["datetime"].dt.strftime("%Y-%m-%d")
    records["usage_kwh"] = records["usage_kwh"].round(2)
    data = records[["date", "hour", "usage_kwh"]].to_dict(orient="records")
    return {"years": years, "stats": stats, "data": data}


# ---------------------------------------------------------------------------
# New Analytics Compute Functions
# ---------------------------------------------------------------------------

def _compute_anomalies(df: pd.DataFrame) -> dict:
    """Detect days with usage > 2 std devs above rolling 30-day mean."""
    dfc = df[["date", "usage_kwh", "cost_dollars", "avg_temp_f"]].copy()
    dfc["roll_mean"] = dfc["usage_kwh"].rolling(30, min_periods=7).mean()
    dfc["roll_std"] = dfc["usage_kwh"].rolling(30, min_periods=7).std()
    dfc["z_score"] = ((dfc["usage_kwh"] - dfc["roll_mean"]) / dfc["roll_std"]).round(2)
    dfc = dfc.dropna(subset=["z_score"])
    anomalies = dfc[dfc["z_score"] > 2.0].copy()
    anomalies["pct_above"] = ((anomalies["usage_kwh"] - anomalies["roll_mean"]) / anomalies["roll_mean"] * 100).round(1)
    anomalies["likely_cause"] = np.where(
        (anomalies["avg_temp_f"] > 90) | (anomalies["avg_temp_f"] < 30),
        "extreme_weather", "behavioral"
    )
    anomaly_list = []
    for _, r in anomalies.nlargest(15, "z_score").iterrows():
        anomaly_list.append({
            "date": r["date"].strftime("%Y-%m-%d"),
            "usage_kwh": round(float(r["usage_kwh"]), 1),
            "expected_kwh": round(float(r["roll_mean"]), 1),
            "cost": round(float(r["cost_dollars"]), 2),
            "z_score": float(r["z_score"]),
            "pct_above": float(r["pct_above"]),
            "avg_temp_f": round(float(r["avg_temp_f"]), 1) if pd.notna(r["avg_temp_f"]) else None,
            "likely_cause": r["likely_cause"],
        })

    avg_rate = df["rate_per_kwh"].mean()
    excess_kwh = float((anomalies["usage_kwh"] - anomalies["roll_mean"]).sum())
    return {
        "anomalies": anomaly_list,
        "summary": {
            "total_anomaly_days": len(anomalies),
            "pct_of_all_days": round(len(anomalies) / len(dfc) * 100, 1) if len(dfc) > 0 else 0,
            "excess_kwh": round(excess_kwh, 1),
            "excess_cost": round(excess_kwh * avg_rate, 2),
            "weather_caused": int((anomalies["likely_cause"] == "extreme_weather").sum()),
            "behavioral": int((anomalies["likely_cause"] == "behavioral").sum()),
        },
    }


def _compute_baseline(hdf: pd.DataFrame) -> dict:
    """Estimate always-on (baseload) usage from hourly data."""
    if hdf.empty:
        return {"baseline_kwh_per_hour": 0, "baseline_kwh_per_day": 0,
                "baseline_kwh_per_month": 0, "baseline_cost_per_month": 0,
                "baseline_pct_of_total": 0, "overnight_avg_kwh": 0,
                "details_by_season": {}}

    daily_mins = hdf.groupby("date")["usage_kwh"].min()
    baseline = float(daily_mins.median())

    overnight = hdf[hdf["hour"].between(1, 5)]
    overnight_avg = float(overnight["usage_kwh"].mean()) if not overnight.empty else baseline

    total_avg_per_hour = float(hdf["usage_kwh"].mean())
    avg_rate = float(hdf["rate_per_kwh"].dropna().mean()) if not hdf["rate_per_kwh"].dropna().empty else 0.16

    baseline_monthly = baseline * 24 * 30
    baseline_cost = baseline_monthly * avg_rate

    total_monthly_kwh = total_avg_per_hour * 24 * 30
    baseline_pct = (baseline / total_avg_per_hour * 100) if total_avg_per_hour > 0 else 0

    details_by_season = {}
    for season in ["Winter", "Spring", "Summer", "Fall"]:
        s = hdf[hdf["season"] == season]
        if s.empty:
            continue
        s_daily_mins = s.groupby("date")["usage_kwh"].min()
        s_baseline = float(s_daily_mins.median())
        s_avg = float(s["usage_kwh"].mean())
        details_by_season[season] = {
            "baseline_kwh": round(s_baseline, 3),
            "pct_of_seasonal_total": round(s_baseline / s_avg * 100, 1) if s_avg > 0 else 0,
        }

    return {
        "baseline_kwh_per_hour": round(baseline, 3),
        "baseline_kwh_per_day": round(baseline * 24, 1),
        "baseline_kwh_per_month": round(baseline_monthly, 1),
        "baseline_cost_per_month": round(baseline_cost, 2),
        "baseline_pct_of_total": round(baseline_pct, 1),
        "overnight_avg_kwh": round(overnight_avg, 3),
        "avg_rate": round(avg_rate, 4),
        "details_by_season": details_by_season,
    }


def _compute_bill_projection(df: pd.DataFrame) -> dict:
    """Project current month's final bill."""
    today = df["date"].max()
    cur_month = today.to_period("M")
    cm = df[df["date"].dt.to_period("M") == cur_month]
    days_elapsed = today.day
    days_in_month = today.days_in_month
    days_remaining = days_in_month - days_elapsed

    actual_kwh = float(cm["usage_kwh"].sum())
    actual_cost = float(cm["cost_dollars"].sum())

    # Linear projection
    lin_kwh = round(actual_kwh / days_elapsed * days_in_month, 1) if days_elapsed else 0
    lin_cost = round(actual_cost / days_elapsed * days_in_month, 2) if days_elapsed else 0

    # Seasonal-adjusted: use same month last year's pattern
    last_year_month = cur_month - 12
    ly = df[df["date"].dt.to_period("M") == last_year_month]
    if not ly.empty and days_elapsed > 0:
        ly_sorted = ly.sort_values("date")
        ly_total = ly_sorted["usage_kwh"].sum()
        ly_first_n = ly_sorted.head(days_elapsed)["usage_kwh"].sum()
        fraction = ly_first_n / ly_total if ly_total > 0 else (days_elapsed / days_in_month)
        seasonal_kwh = round(actual_kwh / fraction, 1) if fraction > 0 else lin_kwh
        avg_rate = actual_cost / actual_kwh if actual_kwh > 0 else 0.16
        seasonal_cost = round(seasonal_kwh * avg_rate, 2)
    else:
        seasonal_kwh = lin_kwh
        seasonal_cost = lin_cost

    # Pessimistic: 110% of linear
    pess_kwh = round(lin_kwh * 1.1, 1)
    pess_cost = round(lin_cost * 1.1, 2)

    # vs last month
    prev_month = cur_month - 1
    pm = df[df["date"].dt.to_period("M") == prev_month]
    pm_kwh = float(pm["usage_kwh"].sum()) if not pm.empty else 0
    pm_cost = float(pm["cost_dollars"].sum()) if not pm.empty else 0

    # vs same month last year
    ly_kwh = float(ly["usage_kwh"].sum()) if not ly.empty else 0
    ly_cost = float(ly["cost_dollars"].sum()) if not ly.empty else 0

    def pct_change(new, old):
        return round((new - old) / old * 100, 1) if old > 0 else 0

    return {
        "current_month": str(cur_month),
        "days_elapsed": days_elapsed,
        "days_remaining": days_remaining,
        "days_in_month": days_in_month,
        "actual_so_far": {"kwh": round(actual_kwh, 1), "cost": round(actual_cost, 2)},
        "projections": {
            "linear": {"kwh": lin_kwh, "cost": lin_cost},
            "seasonal": {"kwh": seasonal_kwh, "cost": seasonal_cost},
            "pessimistic": {"kwh": pess_kwh, "cost": pess_cost},
        },
        "vs_last_month": {
            "kwh_pct": pct_change(lin_kwh, pm_kwh),
            "cost_pct": pct_change(lin_cost, pm_cost),
            "pm_kwh": round(pm_kwh, 1),
            "pm_cost": round(pm_cost, 2),
        },
        "vs_last_year": {
            "kwh_pct": pct_change(lin_kwh, ly_kwh),
            "cost_pct": pct_change(lin_cost, ly_cost),
            "ly_kwh": round(ly_kwh, 1),
            "ly_cost": round(ly_cost, 2),
        },
    }


def _compute_savings(df: pd.DataFrame, hdf: pd.DataFrame) -> dict:
    """Generate data-driven savings recommendations."""
    recommendations = []
    avg_rate = float(df["rate_per_kwh"].mean())

    # 1. Peak shifting
    if not hdf.empty:
        peak = hdf[hdf["is_peak_hour"]]
        offpeak = hdf[~hdf["is_peak_hour"]]
        peak_avg = float(peak["usage_kwh"].mean()) if not peak.empty else 0
        offpeak_avg = float(offpeak["usage_kwh"].mean()) if not offpeak.empty else 0
        if peak_avg > offpeak_avg * 1.2:
            shift_kwh = (peak_avg - offpeak_avg) * 0.2 * 6 * 30  # 20% shift, 6 peak hours, 30 days
            recommendations.append({
                "id": "peak_shifting",
                "title": "Shift Peak Usage to Off-Peak Hours",
                "detail": f"Your 2-7 PM usage averages {peak_avg:.2f} kWh/hr vs {offpeak_avg:.2f} kWh/hr off-peak. Shifting 20% of peak usage (laundry, dishwasher, EV charging) to morning or late evening could save significantly.",
                "potential_savings_kwh_month": round(shift_kwh, 1),
                "potential_savings_dollars_month": round(shift_kwh * avg_rate, 2),
            })

    # 2. Weekend vs weekday
    weekday_avg = float(df[df["day_of_week"] < 5]["usage_kwh"].mean())
    weekend_avg = float(df[df["day_of_week"] >= 5]["usage_kwh"].mean())
    we_pct = round((weekend_avg - weekday_avg) / weekday_avg * 100, 1) if weekday_avg > 0 else 0
    if abs(we_pct) > 10:
        higher = "weekend" if we_pct > 0 else "weekday"
        recommendations.append({
            "id": "weekend_pattern",
            "title": f"{'Weekend' if we_pct > 0 else 'Weekday'} Usage Is {abs(we_pct)}% Higher",
            "detail": f"Weekday avg: {weekday_avg:.1f} kWh/day, Weekend avg: {weekend_avg:.1f} kWh/day. {'Consider spreading weekend activities (laundry, cooking) more evenly.' if we_pct > 0 else 'Your weekend efficiency is great!'}",
            "potential_savings_kwh_month": round(abs(weekend_avg - weekday_avg) * 0.15 * 8, 1) if we_pct > 0 else 0,
            "potential_savings_dollars_month": round(abs(weekend_avg - weekday_avg) * 0.15 * 8 * avg_rate, 2) if we_pct > 0 else 0,
        })

    # 3. Baseload reduction
    if not hdf.empty:
        daily_mins = hdf.groupby("date")["usage_kwh"].min()
        baseline = float(daily_mins.median())
        if baseline > 0.5:
            reduction_kwh = baseline * 0.15 * 24 * 30  # 15% reduction
            recommendations.append({
                "id": "baseload_reduction",
                "title": "Reduce Always-On Power Draw",
                "detail": f"Your home draws at least {baseline:.2f} kWh/hr 24/7 (fridge, HVAC standby, networking, phantom loads). An energy audit to identify and eliminate phantom loads could reduce this by 10-20%.",
                "potential_savings_kwh_month": round(reduction_kwh, 1),
                "potential_savings_dollars_month": round(reduction_kwh * avg_rate, 2),
            })

    # 4. Seasonal prep — compare summer to spring
    summer = df[df["season"] == "Summer"]
    spring = df[df["season"] == "Spring"]
    if not summer.empty and not spring.empty:
        summer_avg = float(summer["usage_kwh"].mean())
        spring_avg = float(spring["usage_kwh"].mean())
        summer_pct = round((summer_avg - spring_avg) / spring_avg * 100, 1) if spring_avg > 0 else 0
        if summer_pct > 20:
            savings = (summer_avg - spring_avg) * 0.1 * 90  # 10% reduction over 90 summer days
            recommendations.append({
                "id": "seasonal_prep",
                "title": f"Summer Bills Are {summer_pct}% Higher Than Spring",
                "detail": f"Summer avg: {summer_avg:.1f} kWh/day vs Spring: {spring_avg:.1f} kWh/day. Pre-cooling your home in the morning and raising the thermostat 2-3 degrees in the afternoon can reduce cooling costs.",
                "potential_savings_kwh_month": round(savings / 3, 1),
                "potential_savings_dollars_month": round(savings / 3 * avg_rate, 2),
            })

    total_monthly = sum(r.get("potential_savings_dollars_month", 0) for r in recommendations)
    return {
        "recommendations": recommendations,
        "total_potential_savings_month": round(total_monthly, 2),
        "total_potential_savings_year": round(total_monthly * 12, 2),
    }


def _compute_efficiency(df: pd.DataFrame, hdf: pd.DataFrame) -> dict:
    """Composite efficiency score 0-100."""
    scores = {}

    # 1. Baseload (0-25): lower always-on = better
    if not hdf.empty:
        daily_mins = hdf.groupby("date")["usage_kwh"].min()
        baseline = float(daily_mins.median())
        # 0.3 kWh/hr = perfect (25), 2.0 = terrible (0)
        bl_score = max(0, min(25, round(25 * (1 - (baseline - 0.3) / 1.7))))
        scores["baseload"] = {"score": bl_score, "max": 25,
                              "detail": f"Always-on: {baseline:.2f} kWh/hr"}
    else:
        scores["baseload"] = {"score": 12, "max": 25, "detail": "No hourly data"}

    # 2. Peak-to-average ratio (0-25): lower = better
    if not hdf.empty:
        hourly_avg = hdf.groupby("hour")["usage_kwh"].mean()
        peak_to_avg = float(hourly_avg.max() / hourly_avg.mean()) if hourly_avg.mean() > 0 else 2
        # 1.0 ratio = perfect (25), 3.0 = terrible (0)
        par_score = max(0, min(25, round(25 * (1 - (peak_to_avg - 1.0) / 2.0))))
        scores["peak_ratio"] = {"score": par_score, "max": 25,
                                "detail": f"Peak/avg ratio: {peak_to_avg:.1f}"}
    else:
        scores["peak_ratio"] = {"score": 12, "max": 25, "detail": "No hourly data"}

    # 3. Temperature sensitivity (0-25): lower slope = better insulation
    temps = df[["avg_temp_f", "usage_kwh"]].dropna()
    if len(temps) > 30:
        temp_dev = (temps["avg_temp_f"] - 65).abs()
        high_dev = temps[temp_dev > 15]
        low_dev = temps[temp_dev <= 15]
        if not high_dev.empty and not low_dev.empty:
            sensitivity = float(high_dev["usage_kwh"].mean() - low_dev["usage_kwh"].mean())
            # 0 extra kWh = perfect (25), 40+ = terrible (0)
            ts_score = max(0, min(25, round(25 * (1 - sensitivity / 40))))
            scores["temp_sensitivity"] = {"score": ts_score, "max": 25,
                                          "detail": f"+{sensitivity:.1f} kWh on extreme temp days"}
        else:
            scores["temp_sensitivity"] = {"score": 15, "max": 25, "detail": "Insufficient temp range"}
    else:
        scores["temp_sensitivity"] = {"score": 15, "max": 25, "detail": "Insufficient data"}

    # 4. Trend (0-25): is usage going down vs last year same period?
    today = df["date"].max()
    last_6mo = df[df["date"] > today - timedelta(days=180)]
    prev_6mo_start = today - timedelta(days=545)
    prev_6mo_end = today - timedelta(days=365)
    prev_6mo = df[(df["date"] > prev_6mo_start) & (df["date"] <= prev_6mo_end)]
    if not last_6mo.empty and not prev_6mo.empty:
        cur_avg = float(last_6mo["usage_kwh"].mean())
        prev_avg = float(prev_6mo["usage_kwh"].mean())
        trend_pct = (cur_avg - prev_avg) / prev_avg * 100 if prev_avg > 0 else 0
        # -10% or better = 25, +10% or worse = 0
        tr_score = max(0, min(25, round(25 * (1 - (trend_pct + 10) / 20))))
        scores["trend"] = {"score": tr_score, "max": 25,
                           "detail": f"{'Down' if trend_pct < 0 else 'Up'} {abs(trend_pct):.1f}% vs last year"}
    else:
        scores["trend"] = {"score": 12, "max": 25, "detail": "Insufficient historical data"}

    overall = sum(s["score"] for s in scores.values())
    grades = [(90, "A"), (80, "B+"), (70, "B"), (60, "C+"), (50, "C"), (40, "D"), (0, "F")]
    grade = next(g for threshold, g in grades if overall >= threshold)

    return {
        "overall_score": overall,
        "grade": grade,
        "components": scores,
    }


def _compute_temp_bands(df: pd.DataFrame) -> list:
    """Average usage/cost grouped by temperature bands."""
    dfc = df[["avg_temp_f", "usage_kwh", "cost_dollars"]].dropna().copy()
    bands = [(-999, 30, "<30"), (30, 45, "30-45"), (45, 60, "45-60"),
             (60, 75, "60-75"), (75, 90, "75-90"), (90, 999, ">90")]
    result = []
    for low, high, label in bands:
        subset = dfc[(dfc["avg_temp_f"] >= low) & (dfc["avg_temp_f"] < high)]
        if subset.empty:
            continue
        result.append({
            "band": label,
            "avg_kwh": round(float(subset["usage_kwh"].mean()), 1),
            "avg_cost": round(float(subset["cost_dollars"].mean()), 2),
            "count": len(subset),
        })
    return result


def _compute_comfort_zone(df: pd.DataFrame) -> dict:
    """Find temperature range where usage is below overall mean."""
    temps = df[["avg_temp_f", "usage_kwh"]].dropna()
    if temps.empty:
        return {"low": 60, "high": 75, "avg_kwh_in_zone": 0, "avg_kwh_outside": 0, "premium_pct": 0}

    overall_mean = float(temps["usage_kwh"].mean())
    # Group by temperature (rounded to nearest degree) and find where avg < overall mean
    by_temp = temps.groupby(temps["avg_temp_f"].round(0))["usage_kwh"].mean()
    below_mean = by_temp[by_temp < overall_mean]
    if below_mean.empty:
        return {"low": 60, "high": 75, "avg_kwh_in_zone": round(overall_mean, 1),
                "avg_kwh_outside": round(overall_mean, 1), "premium_pct": 0}

    comfort_low = float(below_mean.index.min())
    comfort_high = float(below_mean.index.max())

    in_zone = temps[(temps["avg_temp_f"] >= comfort_low) & (temps["avg_temp_f"] <= comfort_high)]
    outside = temps[(temps["avg_temp_f"] < comfort_low) | (temps["avg_temp_f"] > comfort_high)]

    avg_in = float(in_zone["usage_kwh"].mean()) if not in_zone.empty else overall_mean
    avg_out = float(outside["usage_kwh"].mean()) if not outside.empty else overall_mean
    premium = round((avg_out - avg_in) / avg_in * 100, 1) if avg_in > 0 else 0

    return {
        "low": round(comfort_low),
        "high": round(comfort_high),
        "avg_kwh_in_zone": round(avg_in, 1),
        "avg_kwh_outside": round(avg_out, 1),
        "premium_pct": premium,
    }


def _compute_overview_insights(df: pd.DataFrame) -> list:
    """Generate natural-language insight strings for the overview tab."""
    insights = []
    kpis = _cache.get("kpis", {})
    proj = _cache.get("bill_projection", {})

    # Projected bill comparison
    proj_cost = proj.get("projections", {}).get("linear", {}).get("cost", 0)
    pm_cost = proj.get("vs_last_month", {}).get("pm_cost", 0)
    if pm_cost > 0:
        delta_pct = round((proj_cost - pm_cost) / pm_cost * 100, 1)
        direction = "higher" if delta_pct > 0 else "lower"
        insights.append({
            "type": "warning" if delta_pct > 5 else "success" if delta_pct < -5 else "neutral",
            "icon": "trending_up" if delta_pct > 0 else "trending_down",
            "text": f"Your projected bill this month is ${proj_cost:.2f}, which is {abs(delta_pct)}% {direction} than last month (${pm_cost:.2f}).",
        })

    # Most expensive day this month
    today = df["date"].max()
    cur_month = today.to_period("M")
    cm = df[df["date"].dt.to_period("M") == cur_month]
    if not cm.empty:
        worst = cm.loc[cm["cost_dollars"].idxmax()]
        insights.append({
            "type": "info",
            "icon": "local_fire_department",
            "text": f"Most expensive day this month: {worst['date'].strftime('%b %d')} at ${worst['cost_dollars']:.2f} ({worst['usage_kwh']:.1f} kWh, high of {worst['high_temp_f']:.0f}°F).",
        })

    # Rolling average trend
    roll7 = kpis.get("roll7_kwh", 0)
    roll30 = kpis.get("roll30_kwh", 0)
    if roll30 > 0:
        delta = round((roll7 - roll30) / roll30 * 100, 1)
        if abs(delta) > 5:
            direction = "up" if delta > 0 else "down"
            insights.append({
                "type": "warning" if delta > 5 else "success",
                "icon": "trending_up" if delta > 0 else "trending_down",
                "text": f"Your 7-day average ({roll7:.1f} kWh/day) is {abs(delta)}% {direction} compared to your 30-day average ({roll30:.1f} kWh/day).",
            })

    return insights


# ---------------------------------------------------------------------------
# Pre-computation orchestrator
# ---------------------------------------------------------------------------

def _precompute():
    global _cache
    df = get_df()
    hdf = get_hdf()
    c = {}
    c["kpis"] = _compute_kpis(df)
    c["monthly"] = _compute_monthly(df)
    c["yearly"] = _compute_yearly(df)
    c["temperature"] = _compute_temperature(df)
    c["day_of_week"] = _compute_dow(df)
    c["cost_analysis"] = _compute_cost_analysis(df)
    c["heatmap"] = _compute_heatmap(df)
    c["hourly_hod"] = _compute_hourly_hod(hdf)
    c["hourly_peak"] = _compute_hourly_peak(hdf)
    c["hourly_cost"] = _compute_hourly_cost(hdf)
    c["seasonal_profile"] = _compute_seasonal_profile(hdf)
    c["hourly_heatmap"] = _compute_hourly_heatmap(hdf)
    c["anomalies"] = _compute_anomalies(df)
    c["baseline"] = _compute_baseline(hdf)
    c["bill_projection"] = _compute_bill_projection(df)
    c["temp_bands"] = _compute_temp_bands(df)
    c["comfort_zone"] = _compute_comfort_zone(df)
    _cache = c
    # These depend on _cache being populated
    _cache["savings"] = _compute_savings(df, hdf)
    _cache["efficiency"] = _compute_efficiency(df, hdf)
    _cache["overview_insights"] = _compute_overview_insights(df)


# ---------------------------------------------------------------------------
# LRU-cached on-demand queries
# ---------------------------------------------------------------------------

@lru_cache(maxsize=32)
def _daily_range(start: str, end: str) -> list:
    df = get_df()
    subset = df.copy()
    if start:
        subset = subset[subset["date"] >= pd.Timestamp(start)]
    if end:
        subset = subset[subset["date"] <= pd.Timestamp(end)]
    records = subset[["date", "usage_kwh", "cost_dollars", "low_temp_f", "high_temp_f", "avg_temp_f"]].copy()
    records["date"] = records["date"].dt.strftime("%Y-%m-%d")
    return records.to_dict(orient="records")


@lru_cache(maxsize=32)
def _hourly_range(start: str, end: str) -> list:
    hdf = get_hdf()
    if hdf.empty:
        return []
    subset = hdf.copy()
    if start:
        subset = subset[subset["datetime"] >= pd.Timestamp(start)]
    if end:
        subset = subset[subset["datetime"] <= pd.Timestamp(end) + timedelta(days=1)]
    records = subset[["datetime", "usage_kwh", "cost_dollars", "temp_f"]].copy()
    records["datetime"] = records["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return records.to_dict(orient="records")


@lru_cache(maxsize=64)
def _daily_profile(date_str: str) -> dict:
    hdf = get_hdf()
    if hdf.empty:
        return {"date": date_str, "data": []}
    if date_str:
        target = pd.Timestamp(date_str).date()
    else:
        target = hdf["date"].max()
    subset = hdf[hdf["date"] == target].sort_values("hour")
    records = subset[["hour", "usage_kwh", "cost_dollars", "temp_f"]].copy()
    return {"date": str(target), "data": records.to_dict(orient="records")}


# ---------------------------------------------------------------------------
# Routes — Pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("dashboard.html")


# ---------------------------------------------------------------------------
# Global date filter helper
# ---------------------------------------------------------------------------

def _get_global_filter():
    """Return (start, end) strings from query params, or (None, None)."""
    return request.args.get("start"), request.args.get("end")


def _filter_df(df: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    """Filter daily DataFrame by date range."""
    if start:
        df = df[df["date"] >= pd.Timestamp(start)]
    if end:
        df = df[df["date"] <= pd.Timestamp(end)]
    return df


def _filter_hdf(hdf: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    """Filter hourly DataFrame by date range."""
    if hdf.empty:
        return hdf
    if start:
        hdf = hdf[hdf["datetime"] >= pd.Timestamp(start)]
    if end:
        hdf = hdf[hdf["datetime"] <= pd.Timestamp(end) + timedelta(days=1)]
    return hdf


def _compute_for_filter(start: str | None, end: str | None) -> dict:
    """Recompute all analytics for a filtered date range. Returns a dict like _cache."""
    df = _filter_df(get_df(), start, end)
    hdf = _filter_hdf(get_hdf(), start, end)
    if df.empty:
        return _cache  # fallback to full cache if filter yields nothing

    c = {}
    c["kpis"] = _compute_kpis(df)
    c["monthly"] = _compute_monthly(df)
    c["yearly"] = _compute_yearly(df)
    c["temperature"] = _compute_temperature(df)
    c["day_of_week"] = _compute_dow(df)
    c["cost_analysis"] = _compute_cost_analysis(df)
    c["heatmap"] = _compute_heatmap(df)
    c["hourly_hod"] = _compute_hourly_hod(hdf)
    c["hourly_peak"] = _compute_hourly_peak(hdf)
    c["hourly_cost"] = _compute_hourly_cost(hdf)
    c["seasonal_profile"] = _compute_seasonal_profile(hdf)
    c["hourly_heatmap"] = _compute_hourly_heatmap(hdf)
    c["anomalies"] = _compute_anomalies(df)
    c["baseline"] = _compute_baseline(hdf)
    c["bill_projection"] = _compute_bill_projection(df)
    c["temp_bands"] = _compute_temp_bands(df)
    c["comfort_zone"] = _compute_comfort_zone(df)
    c["savings"] = _compute_savings(df, hdf)
    c["efficiency"] = _compute_efficiency(df, hdf)
    # overview insights need kpis/bill_projection in _cache, so use local c
    # We'll build them inline
    insights = []
    kpis = c["kpis"]
    proj = c["bill_projection"]
    proj_cost = proj.get("projections", {}).get("linear", {}).get("cost", 0)
    pm_cost = proj.get("vs_last_month", {}).get("pm_cost", 0)
    if pm_cost > 0:
        delta_pct = round((proj_cost - pm_cost) / pm_cost * 100, 1)
        direction = "higher" if delta_pct > 0 else "lower"
        insights.append({
            "type": "warning" if delta_pct > 5 else "success" if delta_pct < -5 else "neutral",
            "icon": "trending_up" if delta_pct > 0 else "trending_down",
            "text": f"Your projected bill this month is ${proj_cost:.2f}, which is {abs(delta_pct)}% {direction} than last month (${pm_cost:.2f}).",
        })
    roll7 = kpis.get("roll7_kwh", 0)
    roll30 = kpis.get("roll30_kwh", 0)
    if roll30 > 0:
        delta = round((roll7 - roll30) / roll30 * 100, 1)
        if abs(delta) > 5:
            direction = "up" if delta > 0 else "down"
            insights.append({
                "type": "warning" if delta > 5 else "success",
                "icon": "trending_up" if delta > 0 else "trending_down",
                "text": f"Your 7-day average ({roll7:.1f} kWh/day) is {abs(delta)}% {direction} compared to your 30-day average ({roll30:.1f} kWh/day).",
            })
    c["overview_insights"] = insights
    return c


def _get_tab_cache():
    """Return the appropriate cache: filtered recompute or global cache."""
    start, end = _get_global_filter()
    if start or end:
        return _compute_for_filter(start, end)
    _ensure_cache()
    return _cache


# ---------------------------------------------------------------------------
# Routes — Consolidated Tab Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/tab/overview")
def api_tab_overview():
    c = _get_tab_cache()
    start, end = _get_global_filter()
    # For the mini chart, use filtered range or last 30 days
    df = _filter_df(get_df(), start, end) if (start or end) else get_df()
    today = df["date"].max()
    d_start = (start or (today - timedelta(days=30)).strftime("%Y-%m-%d"))
    d_end = (end or today.strftime("%Y-%m-%d"))
    return jsonify({
        "kpis": c["kpis"],
        "bill_projection": c["bill_projection"],
        "anomalies_summary": c["anomalies"]["summary"],
        "efficiency": c["efficiency"],
        "insights": c["overview_insights"],
        "daily_30d": _daily_range(d_start, d_end),
    })


@app.route("/api/tab/usage")
def api_tab_usage():
    c = _get_tab_cache()
    start, end = _get_global_filter()
    df = _filter_df(get_df(), start, end) if (start or end) else get_df()
    today = df["date"].max()
    d_start_90 = (start or (today - timedelta(days=90)).strftime("%Y-%m-%d"))
    d_end = (end or today.strftime("%Y-%m-%d"))
    d_start_7d = (start or (today - timedelta(days=7)).strftime("%Y-%m-%d"))
    return jsonify({
        "daily_90d": _daily_range(d_start_90, d_end),
        "hourly_7d": _hourly_range(d_start_7d, d_end),
        "heatmap": c["heatmap"],
        "day_of_week": c["day_of_week"],
        "hourly_hod": c["hourly_hod"],
        "hourly_peak": c["hourly_peak"],
        "seasonal_profile": c["seasonal_profile"],
        "hourly_heatmap": c["hourly_heatmap"],
    })


@app.route("/api/tab/costs")
def api_tab_costs():
    c = _get_tab_cache()
    return jsonify({
        "kpis": c["kpis"],
        "monthly": c["monthly"],
        "yearly": c["yearly"],
        "cost_analysis": c["cost_analysis"],
        "hourly_cost": c["hourly_cost"],
        "bill_projection": c["bill_projection"],
    })


@app.route("/api/tab/weather")
def api_tab_weather():
    c = _get_tab_cache()
    return jsonify({
        "temperature": c["temperature"],
        "temp_bands": c["temp_bands"],
        "comfort_zone": c["comfort_zone"],
        "monthly": c["monthly"],
    })


@app.route("/api/tab/insights")
def api_tab_insights():
    c = _get_tab_cache()
    return jsonify({
        "anomalies": c["anomalies"],
        "baseline": c["baseline"],
        "savings": c["savings"],
        "efficiency": c["efficiency"],
        "bill_projection": c["bill_projection"],
    })


# ---------------------------------------------------------------------------
# Routes — Individual Endpoints (thin wrappers, kept for interactive controls)
# ---------------------------------------------------------------------------

@app.route("/api/kpis")
def api_kpis():
    _ensure_cache()
    return jsonify(_cache["kpis"])


@app.route("/api/daily")
def api_daily():
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    return jsonify(_daily_range(start, end))


@app.route("/api/monthly")
def api_monthly():
    _ensure_cache()
    return jsonify(_cache["monthly"])


@app.route("/api/yearly")
def api_yearly():
    _ensure_cache()
    return jsonify(_cache["yearly"])


@app.route("/api/temperature")
def api_temperature():
    _ensure_cache()
    return jsonify(_cache["temperature"])


@app.route("/api/day-of-week")
def api_day_of_week():
    _ensure_cache()
    return jsonify(_cache["day_of_week"])


@app.route("/api/cost-analysis")
def api_cost_analysis():
    _ensure_cache()
    return jsonify(_cache["cost_analysis"])


@app.route("/api/heatmap")
def api_heatmap():
    _ensure_cache()
    return jsonify(_cache["heatmap"])


@app.route("/api/hourly")
def api_hourly():
    hdf = get_hdf()
    if hdf.empty:
        return jsonify({"error": "No hourly data available."}), 404
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    return jsonify(_hourly_range(start, end))


@app.route("/api/hourly/hour-of-day")
def api_hourly_hour_of_day():
    _ensure_cache()
    hod = _cache.get("hourly_hod", {})
    compare = request.args.get("compare", "").lower() == "true"
    if compare:
        return jsonify(hod.get("compare", {}))
    day_type = request.args.get("day_type", "all")
    return jsonify(hod.get(day_type, hod.get("all", [])))


@app.route("/api/hourly/peak-analysis")
def api_hourly_peak_analysis():
    _ensure_cache()
    return jsonify(_cache["hourly_peak"])


@app.route("/api/hourly/daily-profile")
def api_hourly_daily_profile():
    date_str = request.args.get("date", "")
    return jsonify(_daily_profile(date_str))


@app.route("/api/hourly/cost-by-hour")
def api_hourly_cost_by_hour():
    _ensure_cache()
    cost = _cache.get("hourly_cost", {})
    day_type = request.args.get("day_type", "all")
    return jsonify(cost.get(day_type, cost.get("all", [])))


@app.route("/api/hourly/seasonal-profile")
def api_hourly_seasonal_profile():
    _ensure_cache()
    return jsonify(_cache["seasonal_profile"])


@app.route("/api/hourly/heatmap")
def api_hourly_heatmap():
    _ensure_cache()
    hm = _cache["hourly_heatmap"]
    year_param = request.args.get("year")
    if year_param:
        year = int(year_param)
        filtered = [d for d in hm["data"] if d["date"].startswith(str(year))]
        usages = [d["usage_kwh"] for d in filtered if d["usage_kwh"] is not None]
        if usages:
            arr = np.array(usages)
            stats = {
                "min": round(float(arr.min()), 2),
                "max": round(float(arr.max()), 2),
                "p25": round(float(np.percentile(arr, 25)), 2),
                "p50": round(float(np.percentile(arr, 50)), 2),
                "p75": round(float(np.percentile(arr, 75)), 2),
                "p95": round(float(np.percentile(arr, 95)), 2),
            }
        else:
            stats = hm["stats"]
        return jsonify({"years": hm["years"], "stats": stats, "data": filtered})
    return jsonify(hm)


# ---------------------------------------------------------------------------
# Routes — Insight Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/insights/anomalies")
def api_insights_anomalies():
    _ensure_cache()
    return jsonify(_cache["anomalies"])


@app.route("/api/insights/baseline")
def api_insights_baseline():
    _ensure_cache()
    return jsonify(_cache["baseline"])


@app.route("/api/insights/bill-projection")
def api_insights_bill_projection():
    _ensure_cache()
    return jsonify(_cache["bill_projection"])


@app.route("/api/insights/savings")
def api_insights_savings():
    _ensure_cache()
    return jsonify(_cache["savings"])


@app.route("/api/insights/efficiency")
def api_insights_efficiency():
    _ensure_cache()
    return jsonify(_cache["efficiency"])


@app.route("/api/temperature/bands")
def api_temperature_bands():
    _ensure_cache()
    return jsonify(_cache["temp_bands"])


@app.route("/api/temperature/comfort-zone")
def api_temperature_comfort_zone():
    _ensure_cache()
    return jsonify(_cache["comfort_zone"])


# ---------------------------------------------------------------------------
# Reload
# ---------------------------------------------------------------------------

@app.route("/api/reload", methods=["POST"])
def api_reload():
    global _df, _hdf, _cache
    _df = _load_data()
    _hdf = _load_hourly_data()
    _cache = {}
    _daily_range.cache_clear()
    _hourly_range.cache_clear()
    _daily_profile.cache_clear()
    _precompute()
    return jsonify({"status": "ok", "rows": len(_df), "hourly_rows": len(_hdf)})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
