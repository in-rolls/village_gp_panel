"""Compare the 2019 polygon attributes with the first LGD membership file."""

import hashlib
import shutil
from pathlib import Path
from urllib.request import urlopen

import pandas as pd
import pyogrio

DATA = Path(__file__).resolve().parents[1] / "data"
BASE = (
    "https://raw.githubusercontent.com/justinelliotmeyers/"
    "official_india_gram_panchayat_2019_v2011/"
    "83ef702ba0895accbe7ca2c3014639ecccfee9b5"
)
KEY = ["state_code", "lgd_gp_code"]


def attributes(filename, expected):
    path = DATA / "raw" / "gp_2019" / filename
    path.parent.mkdir(exist_ok=True, parents=True)
    if not path.exists():
        with urlopen(f"{BASE}/{filename}", timeout=90) as src, path.open("wb") as out:
            shutil.copyfileobj(src, out)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch in {filename}")
    # A council can have several polygons. Keep the original DBF feature ID.
    table = pyogrio.read_dataframe(
        f"/vsizip/{path}/{path.stem}", read_geometry=False, fid_as_index=True
    )
    table.columns = table.columns.str.lower()
    if not table.stcode11.eq(filename.split("_")[1]).all():
        raise ValueError(f"Unexpected Census state code in {filename}")
    table["source_file"] = filename
    return table.rename_axis("feature_id").reset_index()


def compare(raw, april):
    # Use only positive codes. The 2019 state is the printed Census state.
    # Keep it literal, including undivided Andhra Pradesh.
    rows = raw[raw.gpcode.str.fullmatch("[1-9][0-9]*", na=False)].copy()
    rows["state_code"] = rows.stcode11.str.lstrip("0")
    rows["lgd_gp_code"] = rows.gpcode
    rows["block_code"] = rows.blklgdcode.where(rows.blklgdcode.ne("0"))
    codes = rows.groupby(KEY).block_code.nunique(dropna=False)
    current = april.groupby(KEY).block_code.nunique(dropna=False)
    first = rows[KEY + ["block_code"]].drop_duplicates()
    second = april[KEY + ["block_code"]].drop_duplicates()
    # Do not count a single agreeing polygon inside an ambiguous council.
    unique = first.drop_duplicates(KEY, keep=False).dropna()
    other = second.drop_duplicates(KEY, keep=False).dropna()
    same = unique.merge(other, on=KEY + ["block_code"], validate="1:1")
    results = codes.rename("block_values").to_frame()
    results["multiple_blocks_or_missing"] = ~codes.index.isin(
        unique.set_index(KEY).index
    )
    results["present_in_april"] = codes.index.isin(current.index)
    results["same_single_block"] = codes.index.isin(same.set_index(KEY).index)
    return results.groupby("state_code").agg(
        council_codes=("block_values", "size"),
        multiple_blocks_or_missing=("multiple_blocks_or_missing", "sum"),
        present_in_april=("present_in_april", "sum"),
        same_single_block=("same_single_block", "sum"),
    )


def main():
    manifest = DATA / "checks" / "gp_2019.sha256"
    frames = [
        attributes(name, digest)
        for digest, name in (line.split() for line in manifest.read_text().splitlines())
    ]
    raw = pd.concat(frames, ignore_index=True)
    raw.to_parquet(DATA / "raw" / "gp_2019" / "attributes.parquet", index=False)
    april = pd.read_parquet(
        DATA / "release" / "village_gp_memberships.parquet",
        filters=[("snapshot_date", "=", "2020-04-17")],
    )
    counts = compare(raw, april)
    counts.to_csv(DATA / "checks" / "gp_2019_comparison.csv")
    print(counts.sum())


if __name__ == "__main__":
    main()
