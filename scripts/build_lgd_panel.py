#!/usr/bin/env python3
"""Build an all-India (state, district, block, village, year) -> GP panel
and derived parent -> child GP lineage transitions from annual LGD snapshots.

Sources:
- 2022-2025: ramSeraph/opendata lgd-archive monthly dumps (gp_mapping + villages_by_blocks)
- 2026: canonical Dec 2026 LGD Parquet snapshot from sibling in-rolls/lgd

Outputs under data/release/:
- village_gp_panel.parquet        (one row per state, village, year, lgd_gp_code)
- gp_lineage_transitions.parquet  (parent_lgd_gp_code -> child_lgd_gp_code with village weights)
- panel_summary.csv               (state x year GP and village counts)
"""

import argparse
import re
import subprocess
import tempfile
import time
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_DIR = REPO_ROOT / "data" / "raw" / "lgd_archive"
DEFAULT_LGD_2026_DIR = REPO_ROOT.parent / "lgd" / "data" / "raw" / "lgd"
RELEASE_DIR = REPO_ROOT / "data" / "release"

ANNUAL_ARCHIVES = [
    (2022, "gp_mapping.Feb2022.7z", "villages_by_blocks.Jan2022.7z"),
    (2023, "gp_mapping.Feb2023.7z", "villages_by_blocks.Jan2023.7z"),
    (2024, "gp_mapping.Jan2024.7z", "villages_by_blocks.Jan2024.7z"),
    (2025, "gp_mapping.Jan2025.7z", "villages_by_blocks.Jan2025.7z"),
]

PANEL_COLS = [
    "year",
    "snapshot_date",
    "source",
    "state_code",
    "state_name",
    "district_code",
    "district_name",
    "subdistrict_code",
    "subdistrict_name",
    "block_code",
    "block_name",
    "village_code",
    "village_name",
    "pc11_state_id",
    "pc11_village_id",
    "lgd_gp_code",
    "gp_name",
]


def _pick_latest_csv_in_7z(archive_path: Path) -> str:
    out = subprocess.check_output(["7z", "l", "-slt", str(archive_path)], text=True)
    candidates: list[str] = []
    for block in out.split("\n\n"):
        path = None
        size = 0
        for line in block.splitlines():
            if line.startswith("Path = "):
                path = line.split(" = ", 1)[1]
            elif line.startswith("Size = "):
                try:
                    size = int(line.split(" = ", 1)[1])
                except ValueError:
                    size = 0
        if path and path.endswith(".csv") and size > 100_000:
            candidates.append(path)
    if not candidates:
        raise RuntimeError(f"No valid CSV >100KB found inside {archive_path}")
    candidates.sort()
    return candidates[-1]


def _extract_snapshot_date(csv_name: str, fallback_year: int) -> str:
    m = re.search(r"(\d{2})([A-Za-z]{3})(\d{4})", csv_name)
    if not m:
        return f"{fallback_year}-01-01"
    day, mon_str, yr = m.groups()
    months = {
        "jan": "01",
        "feb": "02",
        "mar": "03",
        "apr": "04",
        "may": "05",
        "jun": "06",
        "jul": "07",
        "aug": "08",
        "sep": "09",
        "oct": "10",
        "nov": "11",
        "dec": "12",
    }
    return f"{yr}-{months.get(mon_str.lower(), '01')}-{day}"


def _clean_code(s: pd.Series) -> pd.Series:
    out = s.astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    return out.where(~out.isin(["", "nan", "None", "<NA>"]), pd.NA)


def _pad_census(s: pd.Series, width: int) -> pd.Series:
    cleaned = _clean_code(s)
    digits = cleaned.where(cleaned.str.fullmatch(r"\d+"), pd.NA)
    nonzero = digits.where(digits != "0", pd.NA)
    return nonzero.str.zfill(width)


def _read_7z_csv(archive_path: Path, member: str) -> pd.DataFrame:
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(
            ["7z", "e", "-y", f"-o{td}", str(archive_path), member],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        csv_path = Path(td) / Path(member).name
        return pd.read_csv(csv_path, dtype=str, low_memory=False)


def _first_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    lower_map = {c.lower().strip(): c for c in df.columns}
    for cand in candidates:
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return None


def load_archive_year(year: int, gp_7z: Path, blk_7z: Path) -> pd.DataFrame:
    gp_member = _pick_latest_csv_in_7z(gp_7z)
    blk_member = _pick_latest_csv_in_7z(blk_7z)
    snap_date = _extract_snapshot_date(gp_member, year)

    gp_raw = _read_7z_csv(gp_7z, gp_member)
    blk_raw = _read_7z_csv(blk_7z, blk_member)

    # Normalize gp_mapping columns across slight year-to-year header variations.
    gp = pd.DataFrame(
        {
            "year": year,
            "snapshot_date": snap_date,
            "source": f"lgd_archive_{year}",
            "state_code": _clean_code(gp_raw[_first_col(gp_raw, ["State Code", "state_code"])]),
            "state_name": gp_raw[
                _first_col(gp_raw, ["State Name", "State Name (In English)", "state_name"])
            ]
            .astype(str)
            .str.strip()
            .str.upper(),
            "district_code": _clean_code(
                gp_raw[_first_col(gp_raw, ["District Code", "district_code"])]
            ),
            "district_name": gp_raw[
                _first_col(gp_raw, ["District Name (In English)", "District Name", "district_name"])
            ].str.strip(),
            "subdistrict_code": _clean_code(
                gp_raw[
                    _first_col(
                        gp_raw, ["Sub District Code", "Subdistrict Code", "subdistrict_code"]
                    )
                ]
            ),
            "subdistrict_name": gp_raw[
                _first_col(
                    gp_raw,
                    [
                        "Sub District Name (In English)",
                        "Subdistrict Name (In English)",
                        "subdistrict_name",
                    ],
                )
            ].str.strip(),
            "village_code": _clean_code(
                gp_raw[_first_col(gp_raw, ["Village Code", "village_code"])]
            ),
            "village_name": gp_raw[
                _first_col(gp_raw, ["Village Name (In English)", "Village Name", "village_name"])
            ].str.strip(),
            "pc11_village_id": _pad_census(
                gp_raw[
                    _first_col(gp_raw, ["Village Census Code 2011", "village_census_2011_code"])
                ],
                6,
            ),
            "lgd_gp_code": _clean_code(
                gp_raw[_first_col(gp_raw, ["Local Body Code", "Localbody Code", "local_body_code"])]
            ),
            "gp_name": gp_raw[
                _first_col(
                    gp_raw,
                    [
                        "Local Body Name (In English)",
                        "Localbody Name (In English)",
                        "local_body_name",
                    ],
                )
            ].str.strip(),
        }
    )
    gp["pc11_state_id"] = _pad_census(gp["state_code"], 2)

    # Attach block_code and block_name from villages_by_blocks (1 block per village).
    v_col = _first_col(blk_raw, ["Village code", "Village Code", "village_code"])
    bc_col = _first_col(
        blk_raw, ["Block code", "Block Code", "Development Block Code", "block_code"]
    )
    bn_col = _first_col(
        blk_raw,
        [
            "Block Name(In English)",
            "Block Name (In English)",
            "Block Name",
            "Development Block Name (In English)",
            "block_name",
        ],
    )
    # Guard against the 2023 LGD portal export bug where Block Code was overwritten
    # with District Code (every row has block_code == district_code).
    d_col = _first_col(blk_raw, ["District code", "District Code", "district_code"])
    if d_col is not None:
        blk_dist = _clean_code(blk_raw[d_col])
        blk_codes = _clean_code(blk_raw[bc_col])
        valid_mask = blk_dist.notna() & blk_codes.notna()
        if valid_mask.any() and (blk_dist[valid_mask] == blk_codes[valid_mask]).mean() > 0.90:
            blk = pd.DataFrame(columns=["village_code", "block_code", "block_name"])
        else:
            blk = (
                pd.DataFrame(
                    {
                        "village_code": _clean_code(blk_raw[v_col]),
                        "block_code": blk_codes,
                        "block_name": blk_raw[bn_col].astype(str).str.strip(),
                    }
                )
                .dropna(subset=["village_code", "block_code"])
                .drop_duplicates(subset=["village_code"])
            )
    else:
        blk = (
            pd.DataFrame(
                {
                    "village_code": _clean_code(blk_raw[v_col]),
                    "block_code": _clean_code(blk_raw[bc_col]),
                    "block_name": blk_raw[bn_col].astype(str).str.strip(),
                }
            )
            .dropna(subset=["village_code", "block_code"])
            .drop_duplicates(subset=["village_code"])
        )

    out = gp.merge(blk, on="village_code", how="left")
    # Keep only rows mapped to a Gram Panchayat (drop unmapped/forest/ULB rows).
    out = out.dropna(subset=["village_code", "lgd_gp_code"])
    out = out[out["lgd_gp_code"] != "0"]
    out = out.drop_duplicates(subset=["state_code", "village_code", "lgd_gp_code"])
    return out[PANEL_COLS]


def load_2026_snapshot(lgd_2026_dir: Path) -> pd.DataFrame:
    gp_files = sorted(lgd_2026_dir.glob("gp_mapping.*.parquet"))
    blk_files = sorted(lgd_2026_dir.glob("villages_by_blocks.*.parquet"))
    if not gp_files or not blk_files:
        raise FileNotFoundError(f"Missing 2026 LGD parquet files in {lgd_2026_dir}")
    gp_raw = pd.read_parquet(gp_files[-1])
    blk_raw = pd.read_parquet(blk_files[-1])

    m = re.search(r"(\d{4}-\d{2}-\d{2})", gp_files[-1].name)
    snap_date = m.group(1) if m else "2026-12-08"

    gp = pd.DataFrame(
        {
            "year": 2026,
            "snapshot_date": snap_date,
            "source": "lgd_parquet_2026",
            "state_code": _clean_code(gp_raw["state_code"]),
            "state_name": gp_raw["state_name"].astype(str).str.strip().str.upper(),
            "district_code": _clean_code(gp_raw["district_code"]),
            "district_name": gp_raw["district_name"].astype(str).str.strip(),
            "subdistrict_code": _clean_code(gp_raw["subdistrict_code"]),
            "subdistrict_name": gp_raw["subdistrict_name"].astype(str).str.strip(),
            "village_code": _clean_code(gp_raw["village_code"]),
            "village_name": gp_raw["village_name"].astype(str).str.strip(),
            "pc11_state_id": _pad_census(gp_raw["state_code"], 2),
            "pc11_village_id": _pad_census(gp_raw["village_census_2011_code"], 6),
            "lgd_gp_code": _clean_code(gp_raw["local_body_code"]),
            "gp_name": gp_raw["local_body_name"].astype(str).str.strip(),
        }
    )
    blk = (
        pd.DataFrame(
            {
                "village_code": _clean_code(blk_raw["village_code"]),
                "block_code": _clean_code(blk_raw["block_code"]),
                "block_name": blk_raw["block_name"].astype(str).str.strip(),
            }
        )
        .dropna(subset=["village_code", "block_code"])
        .drop_duplicates(subset=["village_code"])
    )
    out = gp.merge(blk, on="village_code", how="left")
    out = out.dropna(subset=["village_code", "lgd_gp_code"])
    out = out[out["lgd_gp_code"] != "0"]
    out = out.drop_duplicates(subset=["state_code", "village_code", "lgd_gp_code"])
    return out[PANEL_COLS]


def build_lineage_transitions(panel: pd.DataFrame) -> pd.DataFrame:
    """Derive parent_lgd_gp_code -> child_lgd_gp_code crosswalks by joining
    consecutive years (plus cumulative first->last year) on village_code."""
    years = sorted(panel["year"].unique().tolist())
    pairs = [(years[i], years[i + 1]) for i in range(len(years) - 1)]
    if len(years) >= 3:
        pairs.append((years[0], years[-1]))

    all_edges: list[pd.DataFrame] = []
    for y0, y1 in pairs:
        a = panel[panel["year"] == y0][
            ["state_code", "state_name", "district_name", "village_code", "lgd_gp_code", "gp_name"]
        ].rename(
            columns={
                "lgd_gp_code": "parent_lgd_gp_code",
                "gp_name": "parent_gp_name",
                "district_name": "parent_district_name",
            }
        )
        b = panel[panel["year"] == y1][
            ["state_code", "district_name", "village_code", "lgd_gp_code", "gp_name"]
        ].rename(
            columns={
                "lgd_gp_code": "child_lgd_gp_code",
                "gp_name": "child_gp_name",
                "district_name": "child_district_name",
            }
        )

        parent_sizes = (
            a.groupby("parent_lgd_gp_code")["village_code"].nunique().rename("n_parent_villages")
        )
        child_sizes = (
            b.groupby("child_lgd_gp_code")["village_code"].nunique().rename("n_child_villages")
        )
        existing_parents = set(a["parent_lgd_gp_code"].unique())

        joined = a.merge(b, on=["state_code", "village_code"], how="inner")
        edges = (
            joined.groupby(
                [
                    "state_code",
                    "state_name",
                    "parent_district_name",
                    "child_district_name",
                    "parent_lgd_gp_code",
                    "parent_gp_name",
                    "child_lgd_gp_code",
                    "child_gp_name",
                ],
                dropna=False,
            )["village_code"]
            .nunique()
            .reset_index(name="n_villages_moved")
        )
        edges = edges.merge(parent_sizes, on="parent_lgd_gp_code", how="left")
        edges = edges.merge(child_sizes, on="child_lgd_gp_code", how="left")
        edges["share_of_parent"] = (edges["n_villages_moved"] / edges["n_parent_villages"]).round(4)
        edges["share_of_child"] = (edges["n_villages_moved"] / edges["n_child_villages"]).round(4)
        edges["from_year"] = y0
        edges["to_year"] = y1
        edges["is_new_child_gp"] = ~edges["child_lgd_gp_code"].isin(existing_parents)

        same_gp = edges["parent_lgd_gp_code"] == edges["child_lgd_gp_code"]
        exact_1_to_1 = (
            same_gp
            & (edges["n_villages_moved"] == edges["n_parent_villages"])
            & (edges["n_villages_moved"] == edges["n_child_villages"])
        )
        edges["transition_type"] = "reassigned_to_existing_gp"
        edges.loc[edges["is_new_child_gp"], "transition_type"] = "split_to_new_gp"
        edges.loc[same_gp & ~exact_1_to_1, "transition_type"] = "same_gp_boundary_changed"
        edges.loc[exact_1_to_1, "transition_type"] = "unchanged"

        all_edges.append(edges)

    return pd.concat(all_edges, ignore_index=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lgd-2026-dir", type=Path, default=DEFAULT_LGD_2026_DIR)
    args = parser.parse_args()

    t0 = time.time()
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    frames: list[pd.DataFrame] = []
    for year, gp_name, blk_name in ANNUAL_ARCHIVES:
        t_y = time.time()
        df_y = load_archive_year(year, ARCHIVE_DIR / gp_name, ARCHIVE_DIR / blk_name)
        print(
            f"Loaded {year} ({df_y['snapshot_date'].iloc[0]}): {len(df_y):,} rows | "
            f"{df_y['lgd_gp_code'].nunique():,} GPs | {df_y['village_code'].nunique():,} villages "
            f"({time.time() - t_y:.1f}s)",
            flush=True,
        )
        frames.append(df_y)

    t_26 = time.time()
    df_26 = load_2026_snapshot(args.lgd_2026_dir)
    print(
        f"Loaded 2026 ({df_26['snapshot_date'].iloc[0]}): {len(df_26):,} rows | "
        f"{df_26['lgd_gp_code'].nunique():,} GPs | {df_26['village_code'].nunique():,} villages "
        f"({time.time() - t_26:.1f}s)",
        flush=True,
    )
    frames.append(df_26)

    panel = pd.concat(frames, ignore_index=True)
    panel["year"] = panel["year"].astype("int16")
    panel_path = RELEASE_DIR / "village_gp_panel.parquet"
    panel.to_parquet(panel_path, index=False)
    print(
        f"\nWrote {panel_path} ({len(panel):,} rows, {panel_path.stat().st_size / 1e6:.1f} MB)",
        flush=True,
    )

    summary = (
        panel.groupby(["year", "snapshot_date", "state_code", "state_name"], dropna=False)
        .agg(
            n_rows=("village_code", "size"),
            n_villages=("village_code", "nunique"),
            n_gps=("lgd_gp_code", "nunique"),
            n_blocks=("block_code", "nunique"),
        )
        .reset_index()
        .sort_values(["state_code", "year"])
    )
    summary.to_csv(RELEASE_DIR / "panel_summary.csv", index=False)

    transitions = build_lineage_transitions(panel)
    trans_path = RELEASE_DIR / "gp_lineage_transitions.parquet"
    transitions.to_parquet(trans_path, index=False)
    trans_mb = trans_path.stat().st_size / 1e6
    print(
        f"Wrote {trans_path} ({len(transitions):,} edges, {trans_mb:.1f} MB) "
        f"in {time.time() - t0:.1f}s total",
        flush=True,
    )


if __name__ == "__main__":
    main()
