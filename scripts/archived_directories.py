"""Read the three dated LGD exports preserved by planemad."""

import csv
import hashlib
import shutil
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import pandas as pd

BASE = "https://raw.githubusercontent.com/planemad/india-local-government-directory"
DIRECTORIES = {
    "2020-04-17": (
        "59fa48f8c41aabc8fdb3e83eb27dfed826ad2de7",
        "d6de9fc33f61dc6963edbfe16267a58c8450c1dceacea1b278a48eadfecb8a40",
    ),
    "2020-11-28": (
        "064c7470f8c52207ff2718316c72c5ec6561958f",
        "2700700959a0c6257dbaf7db9aa5a7a156c2af02798407708591d632002e4cd1",
    ),
    "2021-01-11": (
        "a9dbbf9c3da34eac39bda579dd854a7fa16e010b",
        "a4e32ba14bd831950d8ac582c33a2eda801c4d31244c6d0edb074a92f06a6764",
    ),
}
COLUMNS = {
    0: "state_code",
    1: "state_name",
    2: "pc11_state_id",
    3: "district_code",
    4: "district_name",
    6: "subdistrict_code",
    7: "subdistrict_name",
    9: "village_code",
    10: "village_name",
    11: "pc11_village_id",
    12: "lgd_gp_code",
    13: "gp_name",
    17: "block_code",
    18: "block_name",
}


def directory_file(folder: Path, date: str, download: bool) -> Path:
    commit, expected = DIRECTORIES[date]
    extension = "csv" if date == "2020-04-17" else "csv.zip"
    path = folder / f"village-directory.{date}.{extension}"
    src = path
    if download and not path.exists():
        folder.mkdir(exist_ok=True, parents=True)
        src = path.with_suffix(".part")
        url = f"{BASE}/{commit}/village-directory.{extension}"
        with urlopen(url, timeout=120) as response, src.open("wb") as out:
            shutil.copyfileobj(response, out)
    with src.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected LGD directory checksum for {src}")
    if src != path:
        src.replace(path)
    return path


def repair_april(row: list[str]) -> list[str]:
    """April left commas unquoted in village and GP names, including '95, Belur'."""
    positions = [
        i
        for i in range(11, len(row) - 7)
        if row[i] in {row[9].zfill(6), "000000"} and row[i + 1].isdigit()
    ]
    if len(positions) != 1:
        raise ValueError(f"Ambiguous April columns for {row[:10]}")
    i = positions[0]
    return (
        row[:10]
        + [",".join(row[10:i]), *row[i : i + 2], ",".join(row[i + 2 : -5])]
        + row[-5:]
    )


def april_rows(path: Path):
    with path.open(encoding="utf8", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        if len(header) != 19 or header[12] != "Local Body Code":
            raise ValueError("Unexpected April directory header")
        for row in reader:
            if row[-4:-2] == ["", ""]:
                continue
            if row[-4:-2] != ["3", "Village Panchayat"]:
                raise ValueError(f"Unknown local body on line {reader.line_num}")
            if len(row) != 19:
                row = repair_april(row)
            yield [row[i] for i in COLUMNS]


def read_directory(path: Path, date: str) -> pd.DataFrame:
    if path.suffix == ".zip":
        with ZipFile(path) as archive, archive.open("village-directory.csv") as stream:
            data = pd.read_csv(
                stream,
                sep=";" if date == "2021-01-11" else ",",
                dtype=str,
                keep_default_na=False,
            )
        if len(data.columns) != 19 or data.columns[12] != "Local Body Code":
            raise ValueError(f"Unexpected header in {path}")
        data.columns = range(19)
        data = data.loc[
            data[15].eq("3") & data[16].eq("Village Panchayat"), list(COLUMNS)
        ]
        data = data.rename(columns=COLUMNS)
    else:
        data = pd.DataFrame(april_rows(path), columns=list(COLUMNS.values()))
    for col in data:
        data[col] = data[col].str.strip().replace("", pd.NA)
    for col in ["state_code", "village_code", "lgd_gp_code"]:
        if not data[col].str.fullmatch("[1-9][0-9]*", na=False).all():
            raise ValueError(f"Invalid {col} in {path}")
    data["state_name"] = data.state_name.str.upper()
    data["pc11_village_id"] = data.pc11_village_id.str.zfill(6).replace("000000", pd.NA)
    data["pc11_state_id"] = data.pc11_state_id.str.zfill(2).replace("00", pd.NA)
    data["snapshot_date"] = date
    data["source"] = "lgd_planemad"
    data["year"] = int(date[:4])
    return data
