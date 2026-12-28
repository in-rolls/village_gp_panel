from pathlib import Path

import pandas as pd

from scripts.archived_directories import repair_april
from scripts.build_lgd_panel import clear_conflicts, compare_rosters, roster

REPO_ROOT = Path(__file__).resolve().parents[1]
RELEASE_DIR = REPO_ROOT / "data" / "release"
TRANS_PATH = RELEASE_DIR / "gp_lineage_transitions.parquet"
SUMMARY_PATH = RELEASE_DIR / "panel_summary.csv"
PANEL_PATH = RELEASE_DIR / "village_gp_memberships.parquet"


def test_panel_summary_and_lineage_invariants() -> None:
    assert SUMMARY_PATH.exists()
    assert TRANS_PATH.exists()

    summ = pd.read_csv(SUMMARY_PATH)
    assert sorted(summ["year"].unique().tolist()) == [
        2020,
        2021,
        2022,
        2023,
        2024,
        2025,
        2026,
    ]
    # All state names standardized to uppercase (no RAJASTHAN vs Rajasthan splits).
    assert (summ["state_name"] == summ["state_name"].str.upper()).all()
    assert summ["state_code"].nunique() >= 31

    # Independent cross-check: Rajasthan Nov 2025 delimitation (~+3,266 net GPs in LGD).
    raj = summ[summ["state_code"].astype(str) == "8"].set_index("year")
    assert 11100 <= int(raj.loc[2025, "n_gps"]) <= 11350
    assert 14400 <= int(raj.loc[2026, "n_gps"]) <= 14550
    assert (
        int(raj.loc[2023, "n_blocks"]) == 0
    )  # 2023 LGD portal district-in-block bug nulled out

    trans = pd.read_parquet(TRANS_PATH)
    assert not trans.duplicated(
        [
            "state_code",
            "parent_lgd_gp_code",
            "child_lgd_gp_code",
            "from_date",
            "to_date",
        ]
    ).any()
    assert trans[["from_date", "to_date"]].drop_duplicates().shape[0] == 9
    assert (trans.from_date < trans.to_date).all()
    strict = trans[trans.same_village_set]
    for side in ["parent", "child"]:
        assert strict["n_" + side + "_shared"].eq(0).all()
        assert strict["n_" + side + "_villages"].eq(strict.n_villages_in_common).all()
        assert not strict.duplicated(
            ["from_date", "to_date", "state_code", side + "_lgd_gp_code"]
        ).any()
    assert not strict.from_year.eq(2023).any() and not strict.to_year.eq(2023).any()
    continuing = trans.parent_lgd_gp_code.eq(trans.child_lgd_gp_code)
    assert trans.loc[continuing, "n_villages_moved"].eq(0).all()
    assert trans.loc[~continuing, "n_villages_moved"].gt(0).all()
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
    assert len(df) == 86_918
    keys = ["state_name", "year", "period_role", "district", "block", "village_name"]
    assert df.groupby(keys, dropna=False).gp_name.nunique().gt(1).sum() == 915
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


def test_memberships_and_dated_totals():
    panel = pd.read_parquet(
        PANEL_PATH,
        columns=[
            "snapshot_date",
            "state_code",
            "village_code",
            "lgd_gp_code",
            "gp_name",
        ],
    )
    keys = ["snapshot_date", "state_code", "village_code", "lgd_gp_code"]
    assert not panel.duplicated(keys).any()
    assert not panel[keys].isna().any().any()
    counts = panel.groupby(keys[:2]).agg(
        n_rows=("village_code", "size"),
        n_gps=("lgd_gp_code", "nunique"),
        n_villages=("village_code", "nunique"),
    )
    summary = pd.read_csv(SUMMARY_PATH, dtype={"state_code": str}).set_index(keys[:2])
    pd.testing.assert_frame_equal(
        counts, summary[counts.columns].sort_index(), check_dtype=False
    )
    assert counts.loc[("2020-04-17", "27")].tolist() == [43723, 27877, 43683]
    assert counts.loc[("2020-11-28", "27")].tolist() == [43728, 27881, 43688]
    assert counts.loc[("2021-01-11", "27")].tolist() == [43728, 27884, 43688]
    example = panel[panel.village_code.eq("526131")]
    assert len(example) == 16
    assert set(example.lgd_gp_code) == {"174523", "174548"}
    edges = pd.read_parquet(
        TRANS_PATH, filters=[("parent_lgd_gp_code", "in", ["174523", "174548"])]
    )
    assert len(edges) == 18
    assert edges.parent_lgd_gp_code.eq(edges.child_lgd_gp_code).all()
    assert not edges.same_village_set.any()


def test_quoted_november_confirms_ambiguous_april_number():
    # Compare an unquoted April record to the independently quoted November GP.
    raw = (
        "33,TAMIL NADU,33,584,SALEM,608,5744,Gangavalli,05744,634351,"
        "Belur,634351,227594,95, Belur,000000,3,Village Panchayat,6290,GANGAVALLI"
    )
    assert repair_april(raw.split(","))[12:14] == ["227594", "95, Belur"]
    rows = pd.read_parquet(
        PANEL_PATH, filters=[("village_code", "=", "634351"), ("year", "=", 2020)]
    )
    assert len(rows) == 2
    assert set(zip(rows.lgd_gp_code, rows.gp_name)) == {("227594", "95, Belur")}


def test_ambiguous_block():
    rows = pd.DataFrame(
        {
            "v": ["1", "1", "2", "2"],
            "b": ["6", "7", "7", "7"],
            "name": ["a", "b", "x", "y"],
        }
    )
    clear_conflicts(rows, ["v"], ["b", "name"])
    assert rows.name.isna().all()
    assert rows.b.isna().tolist() == [True, True, False, False]


def test_shared_and_exclusive_villages():
    def frame(pairs):
        return pd.DataFrame(
            pairs, columns=["state_code", "village_code", "lgd_gp_code", "block_code"]
        ).assign(district_code="4", district_name="d", gp_name="g")

    a = frame(
        [
            ("1", "a", "g", "5"),
            ("1", "a", "h", "5"),
            ("1", "b", "g", "5"),
            ("2", "b", "g", "5"),
            ("3", "b", "g", None),
        ]
    )
    b = frame(
        [
            ("1", "a", "h", "5"),
            ("1", "b", "i", "5"),
            ("2", "b", "k", "5"),
            ("3", "b", "k", None),
        ]
    )
    result = compare_rosters(roster(a), roster(b))
    assert len(result) == 4
    assert result.loc[result.same_village_set, "state_code"].tolist() == ["2"]
    partial = result[result.child_lgd_gp_code.eq("i")].iloc[0]
    assert partial.n_villages_moved == 1 and partial.share_of_parent == 0.5
    assert not (
        (result.parent_lgd_gp_code == "g") & (result.child_lgd_gp_code == "h")
    ).any()


def test_2019_roster_counts():
    by_state = pd.read_csv(REPO_ROOT / "data/checks/gp_2019_comparison.csv")
    assert by_state.state_code.is_unique
    assert len(by_state) == 26
    assert (by_state.same_single_block <= by_state.present_in_april).all()
    assert (by_state.present_in_april <= by_state.council_codes).all()
    assert by_state.same_single_block.sum() == 182416


def test_census_id_zero_is_missing_in_every_export():
    from scripts.build_lgd_panel import _pad_census

    ids = _pad_census(pd.Series(["000000", "0", "0.0", "001203", "1203"]), 6)
    assert ids.iloc[:3].isna().all()
    assert ids.iloc[3:].tolist() == ["001203", "001203"]
    panel = pd.read_parquet(PANEL_PATH, columns=["pc11_village_id", "village_code"])
    assert not panel.pc11_village_id.eq("000000").any()
    assert panel.village_code.notna().all()


def test_different_code_pair_counts():
    dates = ["2022-02-05", "2026-12-08"]
    keys = ["state_code", "village_code"]
    waves = [
        pd.read_parquet(
            PANEL_PATH,
            filters=[("snapshot_date", "=", day)],
            columns=keys + ["lgd_gp_code"],
        ).rename(columns={"lgd_gp_code": side})
        for day, side in zip(dates, ["parent", "child"])
    ]
    joined = waves[0].merge(waves[1], on=keys)
    # A shared village yields multiple rows even if just one has different codes.
    exclusive = ~joined.duplicated(keys, keep=False)
    changed = joined.parent.ne(joined.child)
    pairs = ["state_code", "parent", "child"]
    assert len(joined.loc[changed, pairs].drop_duplicates()) == 61_174
    expected = joined.loc[changed & exclusive, pairs].drop_duplicates()
    assert len(expected) == 14_516
    edges = pd.read_parquet(
        TRANS_PATH,
        filters=[("from_date", "=", dates[0]), ("to_date", "=", dates[1])],
        columns=["state_code", "parent_lgd_gp_code", "child_lgd_gp_code"],
    ).rename(columns=lambda name: name.removesuffix("_lgd_gp_code"))
    actual = edges[edges.parent.ne(edges.child)]
    assert not actual.duplicated().any()
    pd.testing.assert_frame_equal(
        expected.sort_values(pairs, ignore_index=True),
        actual.sort_values(pairs, ignore_index=True),
    )
