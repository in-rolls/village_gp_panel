# Village membership in gram panchayats across India

Which gram panchayat (GP) listed a village on a given date? Eight archived
Local Government Directory (LGD) snapshots give 5,128,195 village–GP
memberships. The earliest is April 17, 2020. A village can appear under
several GPs. Dates identify the archived observations. A change between
two observations does not date a legal boundary change.

| File | Scope | Description |
| --- | --- | --- |
| [Village memberships](data/release/village_gp_memberships.parquet) | 2020–2026, 8 dates | One row per `snapshot_date, state_code, village_code, lgd_gp_code` |
| [Council overlaps](data/release/gp_lineage_transitions.parquet) | 2,332,681 council pairs over nine comparisons | Seven successive intervals plus April 2020 and February 2022 to December 2026 |
| [`data/release/village_gp_panel_from_delim.parquet`](data/release/village_gp_panel_from_delim.parquet) | **86,918 village-GP-year rows** (Rajasthan 2014/2025/2026, UP 2020/2025, Haryana 2015–2025) | Village and GP names before and after delimitation built directly from official state Gazette delimitation repos via [`scripts/build_delim_panel.py`](scripts/build_delim_panel.py) |
| [`data/release/village_gp_2011_dchb.parquet`](data/release/village_gp_2011_dchb.parquet) | **271,847 villages across 13 states** (`195,880` with populated 2011 GP names) | Historical 2011 Census DCHB `(district, cd_block, pc11_village_id) → gp_name_2011` baseline via [`scripts/build_dchb_2011_wave.py`](scripts/build_dchb_2011_wave.py) (fill rates per state logged in [`data/checks/dchb_2011_state_fill_rates.csv`](data/checks/dchb_2011_state_fill_rates.csv)) |
| [`data/release/delim_panel_summary.csv`](data/release/delim_panel_summary.csv) | State × year × period | Counts of distinct village and GP names in each group |
| [`data/release/panel_summary.csv`](data/release/panel_summary.csv) | State × snapshot | Village, GP, and block counts per state and LGD snapshot |
| [`data/release/urban/urban_local_bodies.parquet`](data/release/urban/urban_local_bodies.parquet) | **5,050 active ULBs** (Dec 2026 LGD) | Isolated urban roster (Municipal Corporations, Municipalities, Nagar Panchayats) |
| [`data/release/urban/ulb_village_coverage.parquet`](data/release/urban/ulb_village_coverage.parquet) | **35,416 rows** (`24,396` distinct villages) | Villages/land regions covered by ULBs, joinable on `village_code` |
| [`data/release/urban/rural_to_urban_transitions.parquet`](data/release/urban/rural_to_urban_transitions.parquet) | **21,586 events** (2011–2026) | Isolated rural→urban conversions, ULB mergers (with `FULL`/`PART` extent), and urban→rural reactivations via [`scripts/build_urban_panel.py`](scripts/build_urban_panel.py) |

## Choosing a date and matching councils

Use the last observed directory on or before an election, within its state.
Keep the date and age of that observation. Leave earlier elections unlinked
by this method. Grouping by year mixes two 2020 directories. April has 32
state or territory codes. Codes 25 and 26 appear separately then, and the
combined territory appears under 38 from November. Comparisons never cross
state codes, so they omit that transition.

| Directory | Memberships | Distinct villages | Distinct GPs |
| --- | ---: | ---: | ---: |
| 2020-04-17 | 643,434 | 627,555 | 255,103 |
| 2020-11-28 | 645,622 | 629,537 | 255,439 |
| 2021-01-11 | 645,401 | 629,466 | 255,403 |
| 2022-02-05 | 638,713 | 622,531 | 255,079 |
| 2023-02-28 | 638,497 | 622,210 | 255,259 |
| 2024-01-31 | 637,585 | 621,124 | 254,985 |
| 2025-01-31 | 638,868 | 622,010 | 255,348 |
| 2026-12-08 | 640,075 | 622,925 | 258,775 |

```python
import pandas as pd

panel = pd.read_parquet("data/release/village_gp_memberships.parquet")
state = panel[panel.state_code.eq("27")]
date = state.loc[state.snapshot_date.le("2021-01-15"), "snapshot_date"].max()
roll = state[state.snapshot_date.eq(date)]
print(date, roll.village_code.nunique(), roll.lgd_gp_code.nunique())
# 2021-01-11 43688 27884

links = pd.read_parquet("data/release/gp_lineage_transitions.parquet")
strict = links[links.from_date.eq("2021-01-11")
               & links.to_date.eq("2022-02-05") & links.same_village_set]
```

Use `same_village_set` **before name similarity** when both sources independently
identify constituent villages. It requires identical, nonempty village ID sets,
every village exclusive to one GP at both dates, and a single known, matching
district and block across all members. A changed GP code with the same set
deserves review. This cannot validate the original name link from an election
that lacks village IDs. Two lists derived from the same assigned GP code would
agree by construction.

### Reading the columns

- Memberships carry LGD codes and printed names for state, district,
  subdistrict, block, village and GP. IDs are strings. State names are uppercase,
  `year` is an integer and `snapshot_date` an ISO date string. `source` identifies
  the input series. `pc11_state_id` and `pc11_village_id` are padded Census
  fields. All-zero Census IDs are missing. From 2022 the state field is derived from LGD state code and may
  differ from historical Census geography. Missing or disputed geography
  stays null. The January 2023 block file repeated district codes across
  India, so neither interval touching that observation has strict matches.
- The summary counts distinct villages, GPs and blocks, membership rows,
  rows involving shared villages and rows with known district and block.
  The panel excludes entries without a positive GP code or village ID.
- Overlaps are keyed by state, `from_date`, `to_date` and the parent and child
  GP codes. Parent means earlier. The state name comes from the earlier date.
  GP and district names and district and block codes are null when inconsistent
  within a roster. `n_parent_villages` and `n_child_villages` use full rosters.
  The corresponding `*_shared` fields count villages also listed by another GP.
- `n_villages_in_common` counts continuing memberships for a constant GP code.
  For different codes it counts only villages exclusive at both dates.
  `n_villages_moved` is zero for the same code and the exclusive count otherwise.
  Divide the common count by each full roster for `share_of_parent` and
  `share_of_child` (four decimal places). Shares can sum to less than one.
  Pairs without qualifying overlap are absent. Use the membership file to
  find councils with no counterpart.
- `transition_type` distinguishes `unchanged` (same code and recorded set),
  `same_code_changed_membership` and `different_code_overlap`.
  `is_new_child_gp` means that code was absent in the state's earlier file.
  An overlap alone establishes neither a merger nor a split.

For example, Maharashtra village 526131 appears under **both** 174523 and
174548 on all eight dates. Matching on village alone created a transfer
in each direction. Both continuing memberships now survive without those
cross-links.

For February 2022 to December 2026, the [old comparison](https://github.com/in-rolls/village_gp_panel/blob/13b5464910a76ba7ecd083081b0e3582de93ca44/scripts/build_lgd_panel.py#L348-L366)
had 61,179 rows with different GP codes. Five Rajasthan pairs each appeared
twice under different child district names. Counting each parent and child
code pair once within a state gives **61,174 distinct pairs** nationwide.
Requiring at least one village exclusive to its GP on both dates leaves
**14,516 pairs**. The old labels and weights should not be combined with
this release.

## Using the Gazette records

Keep `period_role` with the year. Haryana lists the affected villages on
each side of a split, so the earlier rows need not cover the entire parent
GP. In Rajasthan the 2026 rows represent the post-delimitation side of
the 2025 notifications. District names use Latin script in the 2014 table
and Hindi in the later table.

Even within a period, 915 combinations of state, year, district, block
and village name list more than one GP name. Check the source before
assigning a single council. Two villages can share a name.

## Sources and checks

- India's [Local Government Directory](https://lgdirectory.gov.in/) is the
  primary source. Thanks to [planemad](https://github.com/planemad/india-local-government-directory)
  for preserving the [April](https://github.com/planemad/india-local-government-directory/commit/af95bb68),
  [November](https://github.com/planemad/india-local-government-directory/commit/064c7470)
  and [January](https://github.com/planemad/india-local-government-directory/commit/a9dbbf9c)
  directories. April's CSV bytes match the April 17 Git LFS pointer. January's
  member date and commit description agree. The [reader](scripts/archived_directories.py)
  pins the exact downloads. It selects Village Panchayat (type 3) and restores
  commas in 254 April membership rows using the unique Census-code and
  GP-code positions. For example, November confirms that `95, Belur` is
  a name and 227594 its code. Repeated memberships are counted once.
  April had 1,952 repeated pairs with conflicting district codes.
- [ramSeraph's LGD archive](https://github.com/ramSeraph/opendata/releases/tag/lgd-archive)
  supplies 2022–2025. Use the last substantial dated file inside each
  monthly archive, with January block files even for the two February
  observations. December 2026 uses the two pinned [LGD Parquets](data/checks/lgd_2026.sha256)
  from the sibling [lgd repository](https://github.com/in-rolls/lgd).
- [October 2019 council comparison](data/checks/gp_2019_comparison.csv).
  [Justin Elliot Meyers](https://github.com/justinelliotmeyers/official_india_gram_panchayat_2019_v2011/tree/83ef702ba0895accbe7ca2c3014639ecccfee9b5)
  preserved 26 state and territory polygon attribute files on October 24.
  The reference date of the underlying geography is uncertain. Among 253,108
  polygon rows, 12 have GP code zero. Of 211,945 distinct positive GP codes
  within printed Census states, 203,923 occur under the same state code in
  April and 182,416 have one unambiguous matching block. The comparison
  leaves historical state codes as printed. It excludes no council because
  of a missing name. GP 245252 reads Kallale in 2019 and Man in April,
  with Kallale listed as one village. No village IDs appear in the polygon
  attributes. The [archived LGD form](https://web.archive.org/web/20191112210242/https://lgdirectory.gov.in/downloadDirectory.do)
  offers a village download by POST. We could verify the form only.
- The 2011 Census handbooks and state gazettes above provide separate
  historical evidence. Their names and dates have different meanings from
  the LGD observations.

## Rebuild

Use Python 3.11+, pandas, PyArrow and 7-Zip. To regenerate the summary and
overlaps from the included memberships and run the checks, use

```sh
python -m scripts.build_lgd_panel --from-panel
python -m pytest -q
```

To rebuild from raw data, place the eight 7z files listed in
[the archive checksums](data/checks/lgd_archive.sha256) in
`data/raw/lgd_archive/` and the two 2026 inputs in `../lgd/data/raw/lgd/`.
The first command downloads any missing 2020–2021 files and checks their
hashes. The optional 2019 check uses Pyogrio to read the DBF attribute tables
and keeps the source archives and feature IDs under `data/raw/gp_2019/`.

```sh
python -m scripts.build_lgd_panel --download-early
(cd data/raw/lgd_archive && shasum -a 256 -c ../../checks/lgd_archive.sha256)
(cd ../lgd/data/raw/lgd && shasum -a 256 -c ../../../../village_gp_panel/data/checks/lgd_2026.sha256)
uv run --no-project --with geopandas,pyogrio,pyarrow python scripts/check_gp_2019.py
```
