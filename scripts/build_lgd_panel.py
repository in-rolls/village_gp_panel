"""Build dated LGD memberships and compare recorded village sets across India."""

import argparse
import re
import subprocess
import tempfile
from pathlib import Path

import pandas as pd

if __package__:
    from .archived_directories import DIRECTORIES, directory_file, read_directory
else:
    from archived_directories import DIRECTORIES, directory_file, read_directory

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
    if not m or int(m[3]) != fallback_year:
        raise ValueError(f"Unexpected LGD member date in {csv_name}")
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
    return f"{yr}-{months[mon_str.lower()]}-{day}"


def _clean_code(s: pd.Series) -> pd.Series:
    out = s.astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    return out.where(~out.isin(["", "nan", "None", "<NA>"]), pd.NA)


def _pad_census(s: pd.Series, width: int) -> pd.Series:
    cleaned = _clean_code(s)
    digits = cleaned.where(cleaned.str.fullmatch(r"\d+"), pd.NA)
    nonzero = digits.mask(digits.str.fullmatch("0+", na=False))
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
            "state_code": _clean_code(
                gp_raw[_first_col(gp_raw, ["State Code", "state_code"])]
            ),
            "state_name": gp_raw[
                _first_col(
                    gp_raw, ["State Name", "State Name (In English)", "state_name"]
                )
            ]
            .astype(str)
            .str.strip()
            .str.upper(),
            "district_code": _clean_code(
                gp_raw[_first_col(gp_raw, ["District Code", "district_code"])]
            ),
            "district_name": gp_raw[
                _first_col(
                    gp_raw,
                    ["District Name (In English)", "District Name", "district_name"],
                )
            ].str.strip(),
            "subdistrict_code": _clean_code(
                gp_raw[
                    _first_col(
                        gp_raw,
                        ["Sub District Code", "Subdistrict Code", "subdistrict_code"],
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
                _first_col(
                    gp_raw,
                    ["Village Name (In English)", "Village Name", "village_name"],
                )
            ].str.strip(),
            "pc11_village_id": _pad_census(
                gp_raw[
                    _first_col(
                        gp_raw, ["Village Census Code 2011", "village_census_2011_code"]
                    )
                ],
                6,
            ),
            "lgd_gp_code": _clean_code(
                gp_raw[
                    _first_col(
                        gp_raw, ["Local Body Code", "Localbody Code", "local_body_code"]
                    )
                ]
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

    # A village with inconsistent block records cannot support an exact match.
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
    return attach_blocks(gp, blk_raw, v_col, bc_col, bn_col)


VILLAGE = ["state_code", "village_code"]
MEMBERSHIP = [*VILLAGE, "lgd_gp_code"]
COUNCIL = ["state_code", "lgd_gp_code"]


def clear_conflicts(frame, keys, columns):
    """Keep the membership when its geography is disputed. Never pick the first code."""
    repeated = frame.duplicated(keys, keep=False)
    if repeated.any():
        groups = frame.loc[repeated].groupby(keys)
        conflict = groups[columns[0]].transform("nunique", dropna=False).gt(1)
        frame.loc[conflict[conflict].index, columns] = pd.NA
        if len(columns) > 1:
            labels = groups[columns[1]].transform("nunique", dropna=False).gt(1)
            frame.loc[labels[labels].index, columns[1]] = pd.NA


def memberships(data):
    frame = data[PANEL_COLS].dropna(subset=MEMBERSHIP).copy()
    frame = frame[frame.lgd_gp_code.ne("0")].copy()
    for level in ["district", "subdistrict", "block"]:
        clear_conflicts(frame, VILLAGE, [level + "_code", level + "_name"])
    frame = frame.drop_duplicates()
    if frame.duplicated(MEMBERSHIP).any():
        raise ValueError("Conflicting descriptions of the same village and GP")
    return frame


def attach_blocks(gp, raw, village, code, name):
    state = _first_col(raw, ["State Code", "state_code"])
    district = _first_col(raw, ["District Code", "district_code"])
    blocks = pd.DataFrame(
        {
            "state_code": _clean_code(raw[state]),
            "village_code": _clean_code(raw[village]),
            "block_code": _clean_code(raw[code]),
            "block_name": raw[name].str.strip(),
        }
    ).dropna(subset=VILLAGE)
    # The January 2023 export copied district codes into the block field.
    district_codes = _clean_code(raw.loc[blocks.index, district])
    valid = blocks.block_code.notna() & district_codes.notna()
    if valid.any() and blocks.block_code[valid].eq(district_codes[valid]).mean() > 0.90:
        blocks = blocks.iloc[:0]
    clear_conflicts(blocks, VILLAGE, ["block_code", "block_name"])
    return memberships(
        gp.merge(blocks.drop_duplicates(), on=VILLAGE, how="left", validate="m:1")
    )


def load_2026_snapshot(lgd_2026_dir: Path) -> pd.DataFrame:
    gp_files = sorted(lgd_2026_dir.glob("gp_mapping.2026-12-08.*.parquet"))
    blk_files = sorted(lgd_2026_dir.glob("villages_by_blocks.2026-12-08.*.parquet"))
    if len(gp_files) != 1 or len(blk_files) != 1:
        raise FileNotFoundError(
            f"Expected one December 8 export of each type in {lgd_2026_dir}"
        )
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
    return attach_blocks(gp, blk_raw, "village_code", "block_code", "block_name")


def build_panel(lgd_dir, download):
    for date in DIRECTORIES:
        path = directory_file(ARCHIVE_DIR, date, download)
        yield memberships(read_directory(path, date))
    for year, gp, blocks in ANNUAL_ARCHIVES:
        yield load_archive_year(year, ARCHIVE_DIR / gp, ARCHIVE_DIR / blocks)
    yield load_2026_snapshot(lgd_dir)


def write_panel(lgd_dir, download, output):
    frames = []
    for frame in build_panel(lgd_dir, download):
        print(frame.snapshot_date.iloc[0], len(frame), flush=True)
        frames.append(frame)
    panel = pd.concat(frames, ignore_index=True)
    panel["year"] = panel["year"].astype("int16")
    panel.to_parquet(output, compression="zstd", compression_level=10, index=False)
    return panel


def roster(frame):
    """Describe each GP once, even if member villages have different locations."""
    rows = frame[MEMBERSHIP].copy()
    if rows.duplicated().any() or rows.isna().any().any():
        raise ValueError("Expected unique, complete state-village-GP memberships")
    rows["shared"] = rows.duplicated(VILLAGE, keep=False)
    groups = frame.groupby(COUNCIL, sort=False)
    stats = groups.size().rename("villages").to_frame()
    stats["shared"] = rows.groupby(COUNCIL, sort=False).shared.sum()
    for col in ["district_code", "block_code", "district_name", "gp_name"]:
        values = groups[col]
        stats[col] = values.first().where(values.nunique(dropna=False).eq(1))
    return rows, stats


def compare_rosters(first, second):
    a, parents = first
    b, children = second
    # Shared villages can document continuing membership in a given GP.
    # Joining them on village alone would invent all pairwise transfers.
    stable = a[MEMBERSHIP].merge(b[MEMBERSHIP], on=MEMBERSHIP)
    stable = stable.rename(columns={"lgd_gp_code": "parent_lgd_gp_code"})
    stable["child_lgd_gp_code"] = stable.parent_lgd_gp_code
    unique = a.loc[~a.shared, MEMBERSHIP].merge(
        b.loc[~b.shared, MEMBERSHIP], on=VILLAGE, validate="1:1", suffixes=("_a", "_b")
    )
    changed = unique[unique.lgd_gp_code_a.ne(unique.lgd_gp_code_b)].rename(
        columns={
            "lgd_gp_code_a": "parent_lgd_gp_code",
            "lgd_gp_code_b": "child_lgd_gp_code",
        }
    )
    keys = ["state_code", "parent_lgd_gp_code", "child_lgd_gp_code"]
    edges = (
        pd.concat([stable, changed])
        .groupby(keys)
        .size()
        .reset_index(name="n_villages_in_common")
    )
    common = edges.n_villages_in_common
    full = pd.Series(True, index=edges.index)
    for side, stats in [("parent", parents), ("child", children)]:
        fields = stats.add_prefix(side + "_").rename(
            columns={
                side + "_villages": "n_" + side + "_villages",
                side + "_shared": "n_" + side + "_shared",
            }
        )
        edges = edges.join(
            fields, on=["state_code", side + "_lgd_gp_code"], validate="m:1"
        )
        size = edges["n_" + side + "_villages"]
        full &= common.eq(size)
        edges["share_of_" + side] = (common / size).round(4)
    same = edges.parent_lgd_gp_code.eq(edges.child_lgd_gp_code)
    edges["n_villages_moved"] = common.where(~same, 0)
    edges["is_new_child_gp"] = ~pd.MultiIndex.from_frame(
        edges[["state_code", "child_lgd_gp_code"]]
    ).isin(parents.index)
    edges["same_village_set"] = (
        full
        & edges.n_parent_shared.eq(0)
        & edges.n_child_shared.eq(0)
        & edges.parent_district_code.eq(edges.child_district_code)
        & edges.parent_block_code.eq(edges.child_block_code)
        & edges.parent_district_code.notna()
        & edges.parent_block_code.notna()
    ).fillna(False)
    edges["transition_type"] = "different_code_overlap"
    edges.loc[same & ~full, "transition_type"] = "same_code_changed_membership"
    edges.loc[same & full, "transition_type"] = "unchanged"
    return edges


def build_lineage_transitions(panel):
    dates = sorted(panel.snapshot_date.unique())
    pairs = list(zip(dates, dates[1:]))
    for start in [dates[0], "2022-02-05"]:
        if start in dates[:-2] and (start, dates[-1]) not in pairs:
            pairs.append((start, dates[-1]))
    snapshots = {date: roster(frame) for date, frame in panel.groupby("snapshot_date")}
    names = (
        panel.drop_duplicates(["snapshot_date", "state_code"])
        .set_index(["snapshot_date", "state_code"])
        .state_name
    )
    for old, new in pairs:
        edges = compare_rosters(snapshots[old], snapshots[new])
        edges["from_date"], edges["to_date"] = old, new
        edges["from_year"], edges["to_year"] = int(old[:4]), int(new[:4])
        edges["state_name"] = edges.state_code.map(names.loc[old])
        print(old, new, len(edges), int(edges.same_village_set.sum()), flush=True)
        yield edges


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lgd-2026-dir", type=Path, default=DEFAULT_LGD_2026_DIR)
    parser.add_argument("--download-early", action="store_true")
    parser.add_argument(
        "--from-panel", action="store_true", help="Reuse the dated memberships"
    )
    args = parser.parse_args()
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    path = RELEASE_DIR / "village_gp_memberships.parquet"
    if args.from_panel:
        panel = pd.read_parquet(path)
    else:
        panel = write_panel(args.lgd_2026_dir, args.download_early, path)
    panel["shared"] = panel.duplicated(["snapshot_date", *VILLAGE], keep=False)
    summary = (
        panel.groupby(
            ["year", "snapshot_date", "state_code", "state_name"], dropna=False
        )
        .agg(
            n_rows=("village_code", "size"),
            n_villages=("village_code", "nunique"),
            n_gps=("lgd_gp_code", "nunique"),
            n_blocks=("block_code", "nunique"),
            n_shared_memberships=("shared", "sum"),
            n_with_district=("district_code", "count"),
            n_with_block=("block_code", "count"),
        )
        .reset_index()
        .sort_values(["state_code", "snapshot_date"])
    )
    summary.to_csv(RELEASE_DIR / "panel_summary.csv", index=False)
    transitions = pd.concat(build_lineage_transitions(panel), ignore_index=True)
    transitions.to_parquet(
        RELEASE_DIR / "gp_lineage_transitions.parquet",
        index=False,
        compression="zstd",
        compression_level=10,
    )


if __name__ == "__main__":
    main()
