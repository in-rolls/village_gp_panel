#!/usr/bin/env python3
"""Politely sweep Census 2011 DCHB Village Directory Excel workbooks archived
on the Wayback Machine across major rural Indian states.

For every state:
- Records exact CD Block Name, Gram Panchayat Code, and Gram Panchayat Name
  fill rates in data/checks/dchb_2011_state_fill_rates.csv (with source URL).
- Extracts all populated (state, district, subdistrict, cd_block, pc11_village_id)
  -> (gp_code_2011, gp_name_2011) rows into data/release/village_gp_2011_dchb.parquet.
"""

import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKS_CSV = REPO_ROOT / "data" / "checks" / "dchb_2011_state_fill_rates.csv"
OUT_PARQUET = REPO_ROOT / "data" / "release" / "village_gp_2011_dchb.parquet"
PART_DIR = REPO_ROOT / "data" / "raw" / "dchb_2011_parts"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

PRIORITY_STATES = [
    ("32", "KERALA"),
    ("06", "HARYANA"),
    ("03", "PUNJAB"),
    ("02", "HIMACHAL PRADESH"),
    ("05", "UTTARAKHAND"),
    ("33", "TAMIL NADU"),
    ("24", "GUJARAT"),
    ("29", "KARNATAKA"),
    ("28", "ANDHRA PRADESH"),
    ("19", "WEST BENGAL"),
    ("27", "MAHARASHTRA"),
    ("21", "ODISHA"),
    ("10", "BIHAR"),
    ("20", "JHARKHAND"),
    ("22", "CHHATTISGARH"),
    ("18", "ASSAM"),
    ("23", "MADHYA PRADESH"),
    ("09", "UTTAR PRADESH"),
    ("08", "RAJASTHAN"),
]


def parse_dchb_xlsx(
    xlsx_path: Path, state_code: str, state_name: str, source_url: str
) -> tuple[dict, pd.DataFrame]:
    rows: list[dict] = []
    n_tot = n_blk = n_gpc = n_gpn = 0
    with zipfile.ZipFile(xlsx_path) as z:
        ss: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _, el in ET.iterparse(f, events=("end",)):
                    if el.tag == f"{NS}si":
                        ss.append("".join(el.itertext()))
                        el.clear()
        with z.open("xl/worksheets/sheet1.xml") as f:
            for _, el in ET.iterparse(f, events=("end",)):
                if el.tag == f"{NS}row" and int(el.attrib.get("r", "0")) >= 2:
                    vals: dict[str, str] = {}
                    for c in el:
                        col = "".join(ch for ch in c.attrib.get("r", "") if ch.isalpha())
                        if col in ("C", "D", "E", "F", "G", "H", "I", "J", "K", "L"):
                            v = c.find(f"{NS}v")
                            if v is not None and v.text is not None:
                                vals[col] = (
                                    ss[int(v.text)].strip()
                                    if c.attrib.get("t") == "s"
                                    else v.text.strip()
                                )
                    vcode = vals.get("G", "")
                    if vcode:
                        n_tot += 1
                        blk_name = vals.get("J", "")
                        gp_code = vals.get("K", "")
                        gp_name = vals.get("L", "")
                        if blk_name:
                            n_blk += 1
                        if gp_code:
                            n_gpc += 1
                        if gp_name:
                            n_gpn += 1
                        if gp_name or blk_name:
                            rows.append(
                                {
                                    "year": 2011,
                                    "pc11_state_id": state_code.zfill(2),
                                    "state_name": state_name,
                                    "pc11_district_id": vals.get("C", "").zfill(3),
                                    "district_name": vals.get("D", ""),
                                    "pc11_subdistrict_id": vals.get("E", "").zfill(5),
                                    "subdistrict_name": vals.get("F", ""),
                                    "cd_block_code": vals.get("I", ""),
                                    "cd_block_name": blk_name,
                                    "pc11_village_id": vcode.zfill(6),
                                    "village_name": vals.get("H", ""),
                                    "gp_code_2011": gp_code,
                                    "gp_name_2011": gp_name,
                                }
                            )
                    el.clear()

    meta = {
        "pc11_state_id": state_code.zfill(2),
        "state_name": state_name,
        "source_url": source_url,
        "total_villages": n_tot,
        "cd_block_name_filled": n_blk,
        "cd_block_fill_pct": round(100 * n_blk / max(1, n_tot), 2),
        "gp_code_filled": n_gpc,
        "gp_name_filled": n_gpn,
        "gp_name_fill_pct": round(100 * n_gpn / max(1, n_tot), 2),
    }
    return meta, pd.DataFrame(rows)


def download_with_backoff(url: str, dest: Path, max_tries: int = 4) -> bool:
    for attempt in range(max_tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                dest.write_bytes(r.read())
            return True
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 10 * (attempt + 1)
                print(f"    429 rate-limited, sleeping {wait}s...", flush=True)
                time.sleep(wait)
            else:
                print(f"    HTTP {e.code} on {url}", flush=True)
                return False
        except Exception as e:
            print(f"    Error {e}, retrying...", flush=True)
            time.sleep(5)
    return False


def main() -> None:
    CHECKS_CSV.parent.mkdir(parents=True, exist_ok=True)
    PART_DIR.mkdir(parents=True, exist_ok=True)
    OUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)

    metas: list[dict] = []
    if CHECKS_CSV.exists():
        existing = pd.read_csv(CHECKS_CSV, dtype={"pc11_state_id": str})
        done_states = set(existing["pc11_state_id"].str.zfill(2))
        metas = existing.to_dict("records")
    else:
        done_states = set()

    for code, name in PRIORITY_STATES:
        part_p = PART_DIR / f"dchb_2011_{code}.parquet"
        if code in done_states and part_p.exists():
            print(f"[cached] {code} {name}", flush=True)
            continue
        url = (
            f"https://web.archive.org/web/20220308if_/"
            f"https://www.censusindia.gov.in/2011census/dchb/DCHB_Village_Release_{code}00.xlsx"
        )
        print(f"Fetching {code} {name}...", flush=True)
        with tempfile.TemporaryDirectory() as td:
            xlsx = Path(td) / f"{code}00.xlsx"
            if not download_with_backoff(url, xlsx):
                continue
            meta, df = parse_dchb_xlsx(xlsx, code, name, url)
            df.to_parquet(part_p, index=False)
            metas = [m for m in metas if str(m["pc11_state_id"]).zfill(2) != code]
            metas.append(meta)
            pd.DataFrame(metas).sort_values("pc11_state_id").to_csv(CHECKS_CSV, index=False)
            blk_p = meta["cd_block_fill_pct"]
            gp_p = meta["gp_name_fill_pct"]
            print(
                f"  {code} {name:18s}: villages={meta['total_villages']:6,} | "
                f"block={blk_p:5.1f}% | gp_name={gp_p:5.1f}%",
                flush=True,
            )
        time.sleep(4)

    # Combine all populated parts into data/release/village_gp_2011_dchb.parquet
    parts = [pd.read_parquet(p) for p in sorted(PART_DIR.glob("dchb_2011_*.parquet"))]
    if parts:
        combined = pd.concat(parts, ignore_index=True)
        combined.to_parquet(OUT_PARQUET, index=False)
        n_gp = (combined["gp_name_2011"].fillna("").str.strip() != "").sum()
        print(
            f"\nWrote {OUT_PARQUET}: {len(combined):,} villages across {len(parts)} states "
            f"({n_gp:,} with non-empty 2011 Gram Panchayat Name)",
            flush=True,
        )


if __name__ == "__main__":
    main()
