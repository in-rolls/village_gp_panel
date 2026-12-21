#!/usr/bin/env python3
"""Build isolated urban local body (ULB) and rural-to-urban transition tables
under data/release/urban/, cleanly separated from the rural village-GP panel.

Outputs under data/release/urban/:
- urban_local_bodies.parquet         (5,050 active ULBs from Dec 2026 LGD)
- ulb_village_coverage.parquet       (ULB -> village_code coverage rows, joinable to rural panel)
- rural_to_urban_transitions.parquet (parsed 'Convert PRI to ULB' GP -> ULB events with FULL/PART
                                      flags + 2011-2026 LGD changes.parquet ULB log)
"""

import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
ULB_RAW_DIR = REPO_ROOT / "data" / "raw" / "lgd_ulb"
LGD_RAW_DIR = REPO_ROOT.parent / "lgd" / "data" / "raw" / "lgd"
OUT_DIR = REPO_ROOT / "data" / "release" / "urban"

PRI_TO_ULB_RE = re.compile(
    r"RLBs?:(?P<rlbs>.+?),\s*Is\s+Merged\s+with\s+"
    r"(?P<target_kind>newly\s+created|the\s+Existing|Existing)\s+"
    r"ULB:(?P<ulb>.+?)\.?\s*$",
    re.I,
)
RLB_ITEM_RE = re.compile(r"([^,()]+?)\s*\((FULL|PART)\)", re.I)


def _clean_code(s: pd.Series) -> pd.Series:
    out = s.astype(str).str.strip().str.replace(r"\.0$", "", regex=True)
    return out.where(~out.isin(["", "nan", "None", "<NA>"]), pd.NA)


def build_ulbs() -> pd.DataFrame:
    p = sorted(ULB_RAW_DIR.glob("urban_local_bodies.*.parquet"))[-1]
    raw = pd.read_parquet(p)
    df = pd.DataFrame(
        {
            "ulb_code": _clean_code(raw["local_body_code"]),
            "ulb_version": pd.to_numeric(raw["local_body_version"], errors="coerce").astype(
                "Int64"
            ),
            "ulb_name": raw["local_body_name"].astype(str).str.strip(),
            "ulb_name_local": raw["local_body_name_local"].astype(str).str.strip(),
            "ulb_type_code": _clean_code(raw["local_body_type_code"]),
            "pc11_town_code": _clean_code(raw["local_body_census_2011_code"]),
            "state_code": _clean_code(raw["state_code"]),
            "state_name": raw["state_name"].astype(str).str.strip().str.upper(),
        }
    )
    return df.drop_duplicates(subset=["ulb_code"]).reset_index(drop=True)


def build_ulb_coverage() -> pd.DataFrame:
    p = sorted(ULB_RAW_DIR.glob("statewise_ulbs_coverage.*.parquet"))[-1]
    raw = pd.read_parquet(p)
    df = pd.DataFrame(
        {
            "ulb_code": _clean_code(raw["local_body_code"]),
            "ulb_name": raw["local_body_name"].astype(str).str.strip(),
            "state_name": raw["state_name"].astype(str).str.strip().str.upper(),
            "district_code": _clean_code(raw["district_code"]),
            "district_name": raw["district_name"].astype(str).str.strip(),
            "subdistrict_code": _clean_code(raw["subdistrict_code"]),
            "subdistrict_name": raw["subdistrict_name"].astype(str).str.strip(),
            "village_code": _clean_code(raw["village_code"]).replace("0", pd.NA),
            "village_name": raw["village_name"].astype(str).str.strip(),
            "pc11_town_code": _clean_code(raw["local_body_census_2011_code"]),
        }
    )
    return df.drop_duplicates().reset_index(drop=True)


def build_rural_to_urban_transitions() -> pd.DataFrame:
    tx_p = sorted(LGD_RAW_DIR.glob("transactions.*.parquet"))[-1]
    ch_p = sorted(LGD_RAW_DIR.glob("changes.*.parquet"))[-1]
    tx = pd.read_parquet(tx_p)
    ch = pd.read_parquet(ch_p)

    # 1. Parse explicit GP -> ULB rows from transactions.parquet ('Convert PRI to ULB').
    conv = tx[tx["operation_name"] == "Convert PRI to ULB"]
    tx_rows: list[dict] = []
    for r in conv.itertuples(index=False):
        desc = str(r.description or "").strip()
        m = PRI_TO_ULB_RE.search(desc)
        if not m:
            continue
        t_kind = (
            "converted_to_new_ulb"
            if "new" in m.group("target_kind").lower()
            else "merged_into_existing_ulb"
        )
        ulb_name = m.group("ulb").strip()
        for gp_m in RLB_ITEM_RE.finditer(m.group("rlbs")):
            tx_rows.append(
                {
                    "source": "lgd_transactions",
                    "event_date": str(r.transaction_date)[:10],
                    "state_code": str(r.state_code).strip(),
                    "state_name": str(r.state_name or "").strip().upper(),
                    "lgd_gp_code": pd.NA,
                    "gp_name": gp_m.group(1).strip(),
                    "absorption_extent": gp_m.group(2).upper(),
                    "target_ulb_name": ulb_name,
                    "transition_type": t_kind,
                }
            )

    # 2. Extract 2011-2026 ULB conversion/merger/reactivation events from changes.parquet.
    keep_ops = {
        "Merged into Existing Ulb": "merged_into_existing_ulb",
        "Converted into New Ulb": "converted_to_new_ulb",
        "Reactivate Village Panchayat merged into ULB.": "reactivated_back_to_rural",
    }
    ch_sub = ch[ch["operation_name"].isin(keep_ops.keys())].copy()
    ch_df = pd.DataFrame(
        {
            "source": "lgd_changes",
            "event_date": ch_sub["report_date"].astype(str).str[:10],
            "state_code": pd.NA,
            "state_name": pd.NA,
            "lgd_gp_code": _clean_code(ch_sub["entity_code"]),
            "gp_name": ch_sub["entity_name"].astype(str).str.strip(),
            "absorption_extent": pd.NA,
            "target_ulb_name": pd.NA,
            "transition_type": ch_sub["operation_name"].map(keep_ops),
        }
    )

    out = pd.concat([pd.DataFrame(tx_rows), ch_df], ignore_index=True)
    return out.drop_duplicates().reset_index(drop=True)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ulbs = build_ulbs()
    cov = build_ulb_coverage()
    trans = build_rural_to_urban_transitions()

    ulbs.to_parquet(OUT_DIR / "urban_local_bodies.parquet", index=False)
    cov.to_parquet(OUT_DIR / "ulb_village_coverage.parquet", index=False)
    trans.to_parquet(OUT_DIR / "rural_to_urban_transitions.parquet", index=False)

    n_v_cov = cov["village_code"].dropna().nunique()
    print(f"Wrote urban_local_bodies.parquet         : {len(ulbs):,} active ULBs")
    print(
        f"Wrote ulb_village_coverage.parquet       : {len(cov):,} rows "
        f"({n_v_cov:,} distinct villages covered by ULBs)"
    )
    print(f"Wrote rural_to_urban_transitions.parquet : {len(trans):,} events")
    print("\nTransitions by source x transition_type:")
    print(trans.groupby(["source", "transition_type"]).size().to_string())


if __name__ == "__main__":
    main()
