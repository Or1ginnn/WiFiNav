"""Recover SIMBED+ real measurements without downloading the entire 8.96 GB archive.

Lamela et al. (2020), https://doi.org/10.5281/zenodo.3713271, CC BY 4.0.
Range offsets, uncompressed lengths and CRCs came from the v1 7z header.
Only parsed/*.cfg, *.waypoints and *.stats are written. No ns-3 output is used.
The receiver experiment selects *_uni.stats only. For 11a this already filters
out *_bi.stats during extraction. The optional cache is read-only.
"""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import sys
from urllib.request import Request, urlopen
import zlib


URL = "https://zenodo.org/api/records/3713271/files/F4Fp_SIMBED+_OC5_Experiment.7z/content"
MANIFEST = Path(__file__).resolve().parents[1] / "configs/data/wifinav_simbed_ranges.json"


def compressed_block(block, cache):
    lo, size = block["offset"], block["size"]
    if cache is not None:
        packed = (cache / f'part{block["index"]}').read_bytes()
    else:
        req = Request(URL, headers={"Range": f"bytes={lo}-{lo + size - 1}"})
        with urlopen(req, timeout=120) as response:
            if response.status != 206:
                raise ValueError("Server did not honor the range request")
            packed = response.read(size + 1)
    if len(packed) != size or hashlib.sha256(packed).hexdigest() != block["sha256"]:
        raise ValueError(f'Compressed block {block["index"]} failed integrity check')
    return packed


def extract(block, target, cache=None):
    raw = lzma.decompress(compressed_block(block, cache), format=lzma.FORMAT_RAW,
                          filters=[{"id": lzma.FILTER_LZMA2, "dict_size": 2**20}])
    for name, start, size, checksum in block["entries"]:
        payload = raw[start:start + size]
        if len(payload) != size or zlib.crc32(payload) != checksum:
            raise ValueError(f"File checksum mismatch for {name}")
        path = (target / name).resolve()
        if target not in path.parents or path.suffix not in {".cfg", ".stats", ".waypoints"}:
            raise ValueError(f"Unexpected output path {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() != payload:
                raise FileExistsError(path)
        else:
            path.write_bytes(payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, help="Read compressed blocks from DIR/partN")
    parser.add_argument("--subset", choices=("a", "ac", "all"), default="all")
    args = parser.parse_args()
    blocks = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if args.subset != "all":
        prefix = {"a": "day/", "ac": "ac/"}[args.subset]
        blocks = [b for b in blocks if b["entries"][0][0].startswith(prefix)]
    size = sum(b["size"] for b in blocks)
    print(f"{len(blocks)} compressed blocks ({size:,} bytes)", file=sys.stderr)
    for block in blocks:
        extract(block, args.output.resolve(), args.cache)
    print(f'Verified {sum(len(b["entries"]) for b in blocks)} files', file=sys.stderr)


if __name__ == "__main__":
    main()
