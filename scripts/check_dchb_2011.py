#!/usr/bin/env python3
"""Reproducible audit of Census 2011 DCHB Village Directory GP column fill rate.

Streams the archived official Census 2011 Rajasthan DCHB Excel workbook from the
Wayback Machine and counts non-empty CD Block Name, Gram Panchayat Code, and
Gram Panchayat Name cells across all villages.
"""

import json
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

SOURCE_URL = (
    "https://web.archive.org/web/20220308150833if_/"
    "https://www.censusindia.gov.in/2011census/dchb/DCHB_Village_Release_0800.xlsx"
)
REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_JSON = REPO_ROOT / "data" / "checks" / "dchb_2011_gp_fill_check.json"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def inspect_dchb_xlsx(xlsx_path: Path) -> dict:
    with zipfile.ZipFile(xlsx_path) as z:
        ss: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _, elem in ET.iterparse(f, events=("end",)):
                    if elem.tag == f"{NS}si":
                        ss.append("".join(elem.itertext()))
                        elem.clear()

        n_tot = n_blk = n_gpc = n_gpn = 0
        with z.open("xl/worksheets/sheet1.xml") as f:
            for _, elem in ET.iterparse(f, events=("end",)):
                if elem.tag == f"{NS}row":
                    rnum = int(elem.attrib.get("r", "0"))
                    if rnum >= 2:
                        vals: dict[str, str] = {}
                        for c in elem:
                            ref = c.attrib.get("r", "")
                            col = "".join(ch for ch in ref if ch.isalpha())
                            if col in ("G", "J", "K", "L"):
                                v = c.find(f"{NS}v")
                                if v is not None and v.text is not None:
                                    if c.attrib.get("t") == "s":
                                        vals[col] = ss[int(v.text)].strip()
                                    else:
                                        vals[col] = v.text.strip()
                        if vals.get("G"):
                            n_tot += 1
                            if vals.get("J"):
                                n_blk += 1
                            if vals.get("K"):
                                n_gpc += 1
                            if vals.get("L"):
                                n_gpn += 1
                    elem.clear()

    return {
        "source_url": SOURCE_URL,
        "state_code": "08",
        "state_name": "RAJASTHAN",
        "total_villages": n_tot,
        "cd_block_name_filled": n_blk,
        "gram_panchayat_code_filled": n_gpc,
        "gram_panchayat_name_filled": n_gpn,
        "gram_panchayat_fill_rate": round(n_gpn / max(1, n_tot), 6),
    }


def main() -> None:
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        xlsx = Path(td) / "DCHB_Village_Release_0800.xlsx"
        req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            xlsx.write_bytes(r.read())
        result = inspect_dchb_xlsx(xlsx)
    OUT_JSON.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
