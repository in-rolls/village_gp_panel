from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_DIR = REPO_ROOT / "data" / "release"
TRANS_PATH = RELEASE_DIR / "gp_lineage_transitions.parquet"
SUMMARY_PATH = RELEASE_DIR / "panel_summary.csv"
PANEL_PATH = RELEASE_DIR / "village_gp_panel.parquet"


def test_panel_summary_and_lineage_invariants() -> None:
    assert SUMMARY_PATH.exists()
    assert TRANS_PATH.exists()

    summ = pd.read_csv(SUMMARY_PATH)
    assert sorted(summ["year"].unique().tolist()) == [2022, 2023, 2024, 2025, 2026]
    # All state names standardized to uppercase (no RAJASTHAN vs Rajasthan splits).
    assert (summ["state_name"] == summ["state_name"].str.upper()).all()
    assert summ["state_code"].nunique() >= 31

    # Independent cross-check: Rajasthan Nov 2025 delimitation (~+3,266 net GPs in LGD).
    raj = summ[summ["state_code"].astype(str) == "8"].set_index("year")
    assert 11100 <= int(raj.loc[2025, "n_gps"]) <= 11350
    assert 14400 <= int(raj.loc[2026, "n_gps"]) <= 14550
    assert int(raj.loc[2023, "n_blocks"]) == 0  # 2023 LGD portal district-in-block bug nulled out

    trans = pd.read_parquet(TRANS_PATH)
    assert len(trans) > 1_400_000
    assert trans["parent_lgd_gp_code"].isna().sum() == 0
    assert trans["child_lgd_gp_code"].isna().sum() == 0
    assert (trans["share_of_parent"].between(0, 1)).all()
    assert (trans["share_of_child"].between(0, 1)).all()

    # Independent cross-check on Tonk (Rajasthan) 2025 -> 2026 split: Dakhiya & Takholi -> Nimola.
    tonk = trans[
        (trans["from_year"] == 2025)
        & (trans["to_year"] == 2026)
        & (trans["state_code"].astype(str) == "8")
        & (trans["child_lgd_gp_code"] == "308772")
    ]
    assert set(tonk["parent_lgd_gp_code"]) >= {"42159", "42196"}


def test_delim_panel_invariants() -> None:
    delim_p = RELEASE_DIR / "village_gp_panel_from_delim.parquet"
    delim_s = RELEASE_DIR / "delim_panel_summary.csv"
    assert delim_p.exists()
    assert delim_s.exists()
    df = pd.read_parquet(delim_p)
    assert len(df) >= 80_000
    assert set(df["state_name"].unique()) >= {"RAJASTHAN", "UTTAR PRADESH", "HARYANA"}
    assert (df["village_name"].fillna("").str.strip() != "").all()
    assert (df["gp_name"].fillna("").str.strip() != "").all()


def test_urban_tables_invariants() -> None:
    urb_dir = RELEASE_DIR / "urban"
    ulbs = pd.read_parquet(urb_dir / "urban_local_bodies.parquet")
    cov = pd.read_parquet(urb_dir / "ulb_village_coverage.parquet")
    trans = pd.read_parquet(urb_dir / "rural_to_urban_transitions.parquet")

    assert len(ulbs) >= 5000
    assert ulbs["ulb_code"].isna().sum() == 0
    assert cov["village_code"].dropna().nunique() >= 20_000
    assert len(trans) >= 20_000
    assert set(trans["transition_type"].unique()) >= {
        "converted_to_new_ulb",
        "merged_into_existing_ulb",
        "reactivated_back_to_rural",
    }


def test_dchb_2011_wave_invariants() -> None:
    dchb_p = RELEASE_DIR / "village_gp_2011_dchb.parquet"
    checks_p = REPO_ROOT / "data" / "checks" / "dchb_2011_state_fill_rates.csv"
    assert dchb_p.exists()
    assert checks_p.exists()
    df = pd.read_parquet(dchb_p)
    assert len(df) >= 250_000
    assert (df["gp_name_2011"].fillna("").str.strip() != "").sum() >= 190_000
    assert df["pc11_state_id"].nunique() >= 13


def test_full_panel_if_present() -> None:
    if not PANEL_PATH.exists():
        return
    panel = pd.read_parquet(
        PANEL_PATH, columns=["year", "state_code", "village_code", "lgd_gp_code"]
    )
    assert len(panel) > 3_100_000
    assert panel["village_code"].isna().sum() == 0
    assert panel["lgd_gp_code"].isna().sum() == 0
