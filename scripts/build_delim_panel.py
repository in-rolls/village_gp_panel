#!/usr/bin/env python3
"""Build village and GP name records by year and delimitation period
directly from official state Gazette delimitation repositories:

- in-rolls/local_elections_delimitation_rajasthan (2014 pre-delim, 2025 pre & post)
- in-rolls/local_elections_delimitation_uttar_pradesh (2020-2025 pre & post)
- in-rolls/local_elections_delimitation_haryana (2015-2025 pre & post)

Outputs under data/release/:
- village_gp_panel_from_delim.parquet  (village-level rows from Gazette schedules)
- delim_panel_summary.csv              (state x year x period_role counts)
"""

import io
import re
import subprocess
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
IN_ROLLS = REPO_ROOT.parent
RELEASE_DIR = REPO_ROOT / "data" / "release"
OUT_PARQUET = RELEASE_DIR / "village_gp_panel_from_delim.parquet"
OUT_SUMMARY = RELEASE_DIR / "delim_panel_summary.csv"

COLS = [
    "state_name",
    "year",
    "period_role",
    "source_repo",
    "source_pdf",
    "district",
    "block",
    "gp_name",
    "other_period_gp_name",
    "village_name",
    "script",
]


def _read_raj_file(rel_path: str) -> pd.DataFrame | None:
    raj_root = IN_ROLLS / "local_elections_delimitation_rajasthan"
    local_p = raj_root / rel_path
    if local_p.exists():
        if rel_path.endswith(".parquet"):
            return pd.read_parquet(local_p)
        return pd.read_csv(local_p)
    # Fallback: read from git history if working tree moved processed files.
    try:
        blob = subprocess.check_output(
            ["git", "-C", str(raj_root), "show", f"HEAD:{rel_path}"],
            stderr=subprocess.DEVNULL,
        )
        if rel_path.endswith(".parquet"):
            return pd.read_parquet(io.BytesIO(blob))
        return pd.read_csv(io.BytesIO(blob))
    except Exception:
        return None


def _split_numbered_list(text: str) -> list[str]:
    if not text or pd.isna(text):
        return []
    s = str(text).strip()
    if not s:
        return []
    # Split on semicolons or numbered items like "1-foo 2-bar" / "1. foo".
    if ";" in s:
        parts = [p.strip(" .,-|") for p in s.split(";")]
    else:
        parts = [p.strip(" .,-|") for p in re.split(r"(?:^|\s)\d+\s*[-.)]\s*", s)]
    return [p for p in parts if p]


def load_rajasthan_2014() -> pd.DataFrame:
    df = _read_raj_file("data/processed/gp_2014_delim_processed.csv")
    if df is None or df.empty:
        return pd.DataFrame(columns=COLS)
    sub = df.dropna(subset=["current_gp_name", "old_gp_village_fixed"]).copy()
    return pd.DataFrame(
        {
            "state_name": "RAJASTHAN",
            "year": 2014,
            "period_role": "pre_delim",
            "source_repo": "local_elections_delimitation_rajasthan",
            "source_pdf": "gp_2014_delim_processed.csv",
            "district": sub["district"].fillna("").astype(str).str.strip().str.upper(),
            "block": sub["ps"].fillna("").astype(str).str.strip(),
            "gp_name": sub["current_gp_name"].astype(str).str.strip(),
            "other_period_gp_name": "",
            "village_name": sub["old_gp_village_fixed"].astype(str).str.strip(),
            "script": "hi",
        }
    )


def load_rajasthan_2025() -> pd.DataFrame:
    df = _read_raj_file("data/processed/gp_2025_delim_processed.parquet")
    if df is None or df.empty:
        return pd.DataFrame(columns=COLS)
    rows: list[dict] = []
    for r in df.itertuples(index=False):
        dist = str(getattr(r, "district_hi", "") or "").strip()
        blk = str(getattr(r, "panchayat_samiti_hi", "") or "").strip()
        old_gp = str(getattr(r, "old_gp_name_hi", "") or "").strip()
        new_gp = str(getattr(r, "new_gp_name_hi", "") or "").strip()
        src = str(getattr(r, "source_pdf", "") or "")
        if old_gp:
            for v in _split_numbered_list(getattr(r, "old_gp_villages", "")):
                rows.append(
                    {
                        "state_name": "RAJASTHAN",
                        "year": 2025,
                        "period_role": "pre_delim",
                        "source_repo": "local_elections_delimitation_rajasthan",
                        "source_pdf": src,
                        "district": dist,
                        "block": blk,
                        "gp_name": old_gp,
                        "other_period_gp_name": new_gp,
                        "village_name": v,
                        "script": "hi",
                    }
                )
        if new_gp:
            for v in _split_numbered_list(getattr(r, "new_gp_villages", "")):
                rows.append(
                    {
                        "state_name": "RAJASTHAN",
                        "year": 2026,
                        "period_role": "post_delim",
                        "source_repo": "local_elections_delimitation_rajasthan",
                        "source_pdf": src,
                        "district": dist,
                        "block": blk,
                        "gp_name": new_gp,
                        "other_period_gp_name": old_gp,
                        "village_name": v,
                        "script": "hi",
                    }
                )
    return pd.DataFrame(rows, columns=COLS)


def load_haryana() -> pd.DataFrame:
    p = (
        IN_ROLLS
        / "local_elections_delimitation_haryana"
        / "data"
        / "release"
        / "haryana_gp_delimitation.parquet"
    )
    if not p.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_parquet(p)
    rows: list[dict] = []
    for r in df.itertuples(index=False):
        yr = int(str(r.gazette_date)[:4]) if str(r.gazette_date)[:4].isdigit() else 0
        dist = str(r.district or "").strip()
        blk = str(r.block or "").strip()
        parent = str(r.parent_gp or "").strip()
        new_gp = str(r.new_gp or "").strip()
        src = str(r.source_pdf or "")
        vills = [
            re.sub(r"\(Hadbast[^)]*\)", "", v, flags=re.I).strip(" ,.-")
            for v in re.split(r",|;|\band\b", str(r.villages or ""))
        ]
        vills = [v for v in vills if v and len(v) >= 2]
        for v in vills:
            if parent:
                rows.append(
                    {
                        "state_name": "HARYANA",
                        "year": yr,
                        "period_role": "pre_delim",
                        "source_repo": "local_elections_delimitation_haryana",
                        "source_pdf": src,
                        "district": dist,
                        "block": blk,
                        "gp_name": parent,
                        "other_period_gp_name": new_gp,
                        "village_name": v,
                        "script": "en",
                    }
                )
            if new_gp:
                rows.append(
                    {
                        "state_name": "HARYANA",
                        "year": yr,
                        "period_role": "post_delim",
                        "source_repo": "local_elections_delimitation_haryana",
                        "source_pdf": src,
                        "district": dist,
                        "block": blk,
                        "gp_name": new_gp,
                        "other_period_gp_name": parent,
                        "village_name": v,
                        "script": "en",
                    }
                )
    return pd.DataFrame(rows, columns=COLS)


def load_up() -> pd.DataFrame:
    p = (
        IN_ROLLS
        / "local_elections_delimitation_uttar_pradesh"
        / "data"
        / "release"
        / "up_gp_delimitation.parquet"
    )
    if not p.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_parquet(p)
    rows: list[dict] = []
    for r in df.itertuples(index=False):
        yr = int(str(r.gazette_date)[:4]) if str(r.gazette_date)[:4].isdigit() else 0
        dist = str(r.district_hi or "").strip()
        old_blk = str(r.old_block_hi or "").strip()
        new_blk = str(r.new_block_hi or "").strip() or old_blk
        old_gp = str(r.old_gp_name_hi or "").strip()
        new_gp = (
            "" if bool(r.is_urbanized_note) else str(r.new_gp_name_hi or "").strip()
        )
        src = str(r.source_pdf or "")
        if old_gp:
            for v in _split_numbered_list(r.old_villages_hi):
                rows.append(
                    {
                        "state_name": "UTTAR PRADESH",
                        "year": yr,
                        "period_role": "pre_delim",
                        "source_repo": "local_elections_delimitation_uttar_pradesh",
                        "source_pdf": src,
                        "district": dist,
                        "block": old_blk,
                        "gp_name": old_gp,
                        "other_period_gp_name": new_gp,
                        "village_name": v,
                        "script": "hi",
                    }
                )
        if new_gp:
            for v in _split_numbered_list(r.new_villages_hi):
                rows.append(
                    {
                        "state_name": "UTTAR PRADESH",
                        "year": yr,
                        "period_role": "post_delim",
                        "source_repo": "local_elections_delimitation_uttar_pradesh",
                        "source_pdf": src,
                        "district": dist,
                        "block": new_blk,
                        "gp_name": new_gp,
                        "other_period_gp_name": old_gp,
                        "village_name": v,
                        "script": "hi",
                    }
                )
    return pd.DataFrame(rows, columns=COLS)


def main() -> None:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    parts = [load_rajasthan_2014(), load_rajasthan_2025(), load_haryana(), load_up()]
    parts = [p for p in parts if not p.empty]
    panel = pd.concat(parts, ignore_index=True)
    panel["year"] = panel["year"].astype("int16")
    panel = panel.drop_duplicates().reset_index(drop=True)
    panel.to_parquet(OUT_PARQUET, index=False)

    summ = (
        panel.groupby(
            ["state_name", "year", "period_role", "source_repo"], dropna=False
        )
        .agg(
            n_rows=("village_name", "size"),
            n_districts=("district", "nunique"),
            n_blocks=("block", "nunique"),
            n_gps=("gp_name", "nunique"),
            n_villages=("village_name", "nunique"),
        )
        .reset_index()
        .sort_values(["state_name", "year", "period_role"])
    )
    summ.to_csv(OUT_SUMMARY, index=False)
    print(f"Wrote {OUT_PARQUET} ({len(panel):,} village-GP-year rows)")
    print("\nSummary by state x year x period_role:")
    print(summ.to_string(index=False))


if __name__ == "__main__":
    main()
