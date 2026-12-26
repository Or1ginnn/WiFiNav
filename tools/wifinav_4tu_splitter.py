"""Extract simultaneous Intel AX210 receive pairs from the 4TU cable experiment.

Source https://doi.org/10.4121/48e1331b-91df-4e1a-906b-b0a0e9d16c74.v4
File single_phases_ch44.zip at
https://data.4tu.nl/file/48e1331b-91df-4e1a-906b-b0a0e9d16c74/a780174c-4cc1-4a24-b762-51f18be1d219

With URL set to the file link above, from an empty scratch directory:
    curl -fL --range 0-240000 --max-filesize 240001 "$URL" -o start44
    curl -fL --range -58720256 --max-filesize 58720256 "$URL" -o last56mb44
    curl -fL --range 0-567279615 --max-filesize 567279616 "$URL" -o head541mb44
    python "$TOOLS/wifinav_4tu_splitter.py" start44 last56mb44 ax210_ch44.npz
    python "$TOOLS/wifinav_4tu_splitter.py" head541mb44 last56mb44 ax210_ch44_first.npz --first
Requires NumPy, PyArrow and pandas for nanosecond precision. TOOLS points to
the project's tools directory. Warmups and single-tone experiments are labeled
separately. Some target indices are outside the 56 exported subcarriers.

The ZIP compresses a single large CSI parquet member. Restore just its verified
prefix or suffix and footer in a sparse temporary file. Read only complete row
groups. The two chains always come from the same source record. No antenna
mapping, absolute phase, equal RF gain or known propagation delay is assumed.
"""
import argparse
import hashlib
from pathlib import Path
import struct
import tempfile
import zlib

import numpy as np


META_BYTES = 240001
FIRST_BYTES = 567279616
LAST_BYTES = 58720256
META_HASH = '9d343b6fe7c4d4f837c84a8742aff5a3666706bf8babd5c0cd00663e4c2da955'
FIRST_HASH = 'bb1e4cb3c85a6f2ac673d95a417a50a857420010fef8b0424acd47409727be3f'
LAST_HASH = '31085fbab3f24174a199ffbb540a0c3f71a9c2e331a6b271a4860cb4ce9e9561'
PARQUET_BYTES = 11271588356
CSI_START = 201877
LAST_GROUPS = (21, 27, 33, 39, 45, 51)
SC = list(range(-28, 0)) + list(range(1, 29))


def checked_range(path, size, digest):
    if path.stat().st_size != size:
        raise ValueError(f'Unexpected byte range length for {path}')
    check = hashlib.sha256()
    with path.open('rb') as src:
        for block in iter(lambda: src.read(1 << 20), b''):
            check.update(block)
    if check.hexdigest() != digest:
        raise ValueError(f'Unexpected byte range hash for {path}')


def recover(head, tail, output, first):
    """Use the known DEFLATE block boundary within this exact verified ZIP suffix."""
    checked_range(head, FIRST_BYTES if first else META_BYTES, FIRST_HASH if first else META_HASH)
    checked_range(tail, LAST_BYTES, LAST_HASH)
    with head.open('rb') as src:
        header = src.read(CSI_START)
        # The second local ZIP header starts at 77, its data at 166.
        n, extra = struct.unpack_from('<HH', header, 77+26)
        start = 77+30+n+extra
        crc, size = struct.unpack_from('<II', header, 77+14)
        metadata = zlib.decompress(header[start:start+size], -15)
        if zlib.crc32(metadata) != crc:
            raise ValueError('Invalid metadata CRC')
        if first:
            decoder = zlib.decompressobj(-15)
            for block in iter(lambda: src.read(1 << 20), b''):
                output.write(decoder.decompress(block))
        else:
            output.write(b'PAR1')
    data = tail.read_bytes()
    # A complete stored block provides the 32 KiB history of all following blocks.
    length, inverse = struct.unpack_from('<HH', data, 6251)
    if length != 32819 or length ^ inverse != 65535:
        raise ValueError('Unexpected ZIP block boundary')
    end = 6255 + length
    decoder = zlib.decompressobj(-15, zdict=data[end-32768:end])
    restored = decoder.decompress(data[end:])
    if not decoder.eof or not restored.endswith(b'PAR1'):
        raise ValueError('Incomplete parquet footer')
    output.seek(PARQUET_BYTES-len(restored))
    output.write(restored)
    output.flush()
    return metadata


def paired(row, meta, group):
    """Reconstruct H[rx, subcarrier] from a single [rx, stream, subcarrier] sample."""
    if (meta['receiver_name'] != 'ax210' or row['meta_id'] != meta['meta_id']
            or meta['channel'] != 44 or meta['bandwidth'] != 20
            or meta['antenna_idxs'] != [0, 1] or meta['stream_idxs'] != [0]
            or meta['subcarrier_idxs'] != SC):
        raise ValueError('Wrong receiver, frequency or chain layout')
    a, p = np.asarray(row['csi_abs']), np.asarray(row['csi_phase'])
    if a.shape != (2, 1, 56) or p.shape != a.shape or not (
            np.isfinite(a).all() and np.isfinite(p).all() and np.all(a >= 0)):
        raise ValueError('Invalid CSI record')
    return dict(csi=(a*np.exp(1j*p))[:, 0], meta_id=row['meta_id'],
                timestamp_ns=row['timestamp'].value, sequence_number=row['sequence_number'],
                antenna_rssi=row['antenna_rssi'], rssi=row['rssi'],
                agc=np.nan if row['agc'] is None else row['agc'], row_group=group,
                warmup=meta['collection_name'].endswith('_warmup'),
                **{k: meta[k] for k in ('collection_name', 'schedule_name', 'rep_nr', 'modified_idx')})


def extract(head, tail, dest, first):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    rows = []
    with tempfile.TemporaryFile(dir=dest.parent) as fp:
        meta = recover(head, tail, fp, first)
        table = pq.ParquetFile(pa.BufferReader(meta)).read(use_threads=False)
        lookup = {r['meta_id']: r for r in table.to_pylist() if r['receiver_name'] == 'ax210'}
        keys = pa.array(list(lookup))
        pf = pq.ParquetFile(fp)
        for i in ((0,) if first else LAST_GROUPS):
            for batch in pf.iter_batches(2048, row_groups=[i], use_threads=False):
                selected = batch.filter(pc.is_in(batch.column('meta_id'), value_set=keys))
                for r in selected.to_pylist():
                    rows.append(paired(r, lookup[r['meta_id']], i))
    expected = 44986 if first else 4491
    if (len(rows) != expected or
            len({(r['meta_id'], r['timestamp_ns'], r['sequence_number']) for r in rows}) != expected):
        raise ValueError('Unexpected frame count or duplicate frame key')
    data = {k: np.array([r[k] for r in rows]) for k in rows[0]}
    if any(v.dtype.hasobject for v in data.values()):
        raise ValueError('Missing or ragged field')
    data.update(subcarrier_idx=np.array(SC), channel=44, bandwidth_mhz=20)
    with dest.open('xb') as out:
        np.savez_compressed(out, **data)
    print(f"{dest}  {len(rows)} frames  {np.unique(data['meta_id']).size} collections")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ['head', 'tail', 'dest']:
        parser.add_argument(key, type=Path)
    parser.add_argument('--first', action='store_true')
    extract(**vars(parser.parse_args()))
