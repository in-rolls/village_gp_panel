# All-India Village-to-Gram-Panchayat Panel (`village_gp_panel`)

Annual all-India `(state, district, block, village, year) → Gram Panchayat`
panel and derived `parent_lgd_gp_code → child_lgd_gp_code` lineage
transitions built from archived Local Government Directory (LGD) snapshots.

## Why this exists

Live LGD (`lgdirectory.gov.in`) overwrites a village's Gram Panchayat code
whenever a state splits, merges, or reorganizes GPs, and LGD's transaction log
does not record `parent_gp → child_gp` edges. Diffing annual LGD `gp_mapping`
snapshots on `village_code` recovers the exact historical village-to-GP panel
and exact parent→child GP village weights across all of India with zero OCR.

## Release Tables

| File | Scope | Description |
| --- | --- | --- |
| `data/release/village_gp_panel.parquet` *(local build, ~84 MB, gitignored)* | **3,193,738 rows** (`2022`–`2026`, 31 rural states/UTs, ~622K villages/yr) | One row per `(state_code, village_code, year, lgd_gp_code)` with district, subdistrict, block, and Census 2011 village codes |
| [`data/release/gp_lineage_transitions.parquet`](data/release/gp_lineage_transitions.parquet) | **1,532,961 edges** (`2022→2023`, `2023→2024`, `2024→2025`, `2025→2026`, `2022→2026`) | Derived `parent_lgd_gp_code → child_lgd_gp_code` crosswalk with `n_villages_moved`, `share_of_parent`, `share_of_child`, and `transition_type` |
| [`data/release/village_gp_panel_from_delim.parquet`](data/release/village_gp_panel_from_delim.parquet) | **86,918 village-GP-year rows** (Rajasthan 2014/2025/2026, UP 2020/2025, Haryana 2015–2025) | Alternate `(state, district, block, village, year) → GP` panel built directly from official state Gazette delimitation repos via [`scripts/build_delim_panel.py`](scripts/build_delim_panel.py) |
| [`data/release/village_gp_2011_dchb.parquet`](data/release/village_gp_2011_dchb.parquet) | **271,847 villages across 13 states** (`195,880` with populated 2011 GP names) | Historical 2011 Census DCHB `(district, cd_block, pc11_village_id) → gp_name_2011` baseline via [`scripts/build_dchb_2011_wave.py`](scripts/build_dchb_2011_wave.py) (fill rates per state logged in [`data/checks/dchb_2011_state_fill_rates.csv`](data/checks/dchb_2011_state_fill_rates.csv)) |
| [`data/release/delim_panel_summary.csv`](data/release/delim_panel_summary.csv) | State × year × period | Village and GP counts for the Gazette-based delimitation panel |
| [`data/release/panel_summary.csv`](data/release/panel_summary.csv) | State × year | Village, GP, and block counts per state and LGD snapshot |
| [`data/release/urban/urban_local_bodies.parquet`](data/release/urban/urban_local_bodies.parquet) | **5,050 active ULBs** (Dec 2026 LGD) | Isolated urban roster (Municipal Corporations, Municipalities, Nagar Panchayats) |
| [`data/release/urban/ulb_village_coverage.parquet`](data/release/urban/ulb_village_coverage.parquet) | **35,416 rows** (`24,396` distinct villages) | Villages/land regions covered by ULBs, joinable on `village_code` |
| [`data/release/urban/rural_to_urban_transitions.parquet`](data/release/urban/rural_to_urban_transitions.parquet) | **21,586 events** (2011–2026) | Isolated rural→urban conversions, ULB mergers (with `FULL`/`PART` extent), and urban→rural reactivations via [`scripts/build_urban_panel.py`](scripts/build_urban_panel.py) |

### Data quality notes

- **2023 block export bug (upstream LGD):** In early 2023 (`Jan`–`May 2023`),
  LGD's `villages_by_blocks` export populated `Block Code` with `District Code`
  nationwide. `scripts/build_lgd_panel.py` detects this automatically
  (`block_code == district_code` on >90% of rows) and sets `block_code` /
  `block_name` to `NA` for `year = 2023` rather than silently storing district
  codes as blocks.
- **Independent validation (Rajasthan Nov 2025 delimitation):** Diffing
  `Jan 2025` vs. `Dec 2026` LGD independently yields `+3,266` net Rajasthan GPs
  (`11,194 → 14,460`, `3,327` new split-child GPs), matching our separate
  Devanagari Gazette OCR extraction (`+3,325` net) in
  `in-rolls/local_elections_delimitation_rajasthan`.

## Usage

```python
import pandas as pd

# Exact parent -> child GP crosswalk with village-share weights
trans = pd.read_parquet("data/release/gp_lineage_transitions.parquet")
raj_25_26 = trans[
    (trans["state_code"] == "8")
    & (trans["from_year"] == 2025)
    & (trans["to_year"] == 2026)
]
print(raj_25_26["transition_type"].value_counts())
```

## Rebuild & Test

```bash
# Download 2022-2025 LGD archives from ramSeraph/opendata (lgd-archive) into data/raw/lgd_archive/
python3 scripts/build_lgd_panel.py
pytest -q
```

## Data Sources & Verified Constraints

- **2022–2026 LGD archives (`ramSeraph/opendata` `lgd-archive` + `lgd-parquet-latest`):** Complete all-India rural coverage (~622K villages/yr, ~255K–259K GPs/yr, exact `village_code` and `lgd_gp_code`). Constraint: early-2023 LGD `villages_by_blocks` overwrote `Block Code` with `District Code` nationwide (nulled out cleanly for `year = 2023`).
- **2011 Census DCHB (`DCHB_Village_Release_*.xlsx` on Wayback Machine):** Checked Rajasthan (`DCHB_Village_Release_0800.xlsx`, 83.3 MB, 44,672 villages) — `CD Block Name` is 100.0% filled, **but `Gram Panchayat Code` and `Gram Panchayat Name` are 0.0% filled (`0 / 44,672`)**. Not usable for 2011 village→GP mapping.
- **SHRUG `antyodaya_shrid.dta`:** Aggregates to `shrid2` and drops `gp_code`. Raw Mission Antyodaya 2019/2020 village tables (with `village_code` + `gp_code`) are needed for a 2019–2020 all-India wave.
- **Pre-2022 state-level maps:** Sourced from official state Gazette delimitation notifications (`in-rolls/local_elections_delimitation_rajasthan`, `in-rolls/local_elections_delimitation_telangana`, and additional state repos as acquired).
