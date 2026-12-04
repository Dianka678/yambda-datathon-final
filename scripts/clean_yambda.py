"""Write a local cleaned Parquet snapshot and aggregate cleaning counts."""

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest
from yambda_profile import KINDS, LISTEN, MISSING, encode_rows, last_bin_start, repeated_bin_rows


def cleaning_masks(rows):
    duplicate = np.zeros(len(rows), dtype=bool)
    if len(rows) > 1:
        tied = np.flatnonzero(repeated_bin_rows(rows))
        _, first = np.unique(rows[tied], axis=0, return_index=True)
        duplicate[tied] = True
        duplicate[tied[first]] = False
    uid, item, ts, kind, source, ratio, duration = rows.T
    bad_keys = (uid == MISSING) | (item == MISSING) | (ts == MISSING) | (kind == MISSING) | (source > 1)
    bad_listen_fields = (kind == LISTEN) & ((ratio == MISSING) | (duration == MISSING) | (duration == 0))
    invalid = bad_keys | bad_listen_fields
    return duplicate, invalid


def write_clean_batch(batch, rows, writer, audit, by_kind):
    duplicate, invalid = cleaning_masks(rows)
    keep = ~(duplicate | invalid)
    audit["input_rows"] += len(rows)
    audit["exact_duplicate_extra_rows"] += int(duplicate.sum())
    audit["invalid_rows_after_deduplication"] += int((invalid & ~duplicate).sum())
    audit["output_rows"] += int(keep.sum())
    audit["retained_reactions"] += int((keep & (rows[:, 3] != LISTEN)).sum())
    for index, kind in enumerate(KINDS):
        by_kind[kind] += int((duplicate & (rows[:, 3] == index)).sum())
    if keep.any():
        writer.write_batch(batch.filter(pa.array(keep)))


def clean(path, output, batch_size=262_144):
    parquet = pq.ParquetFile(path)
    audit, by_kind = Counter(), Counter()
    output.mkdir(parents=True)
    temp = output / "multi_event_clean.parquet.part"
    carry = None
    with pq.ParquetWriter(temp, parquet.schema_arrow, compression="zstd") as writer:
        for batch in parquet.iter_batches(batch_size=batch_size):
            if carry is not None:
                batch = pa.Table.from_batches([carry, batch]).combine_chunks().to_batches()[0]
            rows = encode_rows(batch)
            end = last_bin_start(rows)
            write_clean_batch(batch.slice(0, end), rows[:end], writer, audit, by_kind)
            carry = batch.slice(end)
        if carry is not None:
            write_clean_batch(carry, encode_rows(carry), writer, audit, by_kind)
    if pq.ParquetFile(temp).metadata.num_rows != audit["output_rows"]:
        raise ValueError("Written Parquet row count does not match the cleaning audit")
    temp.rename(output / "multi_event_clean.parquet")
    evidence = {"revision": REVISION, "input_sha256": FILE_SHA256, **audit, "duplicates_by_type": by_kind}
    (output / "audit.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True, help="A new local directory")
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    clean(args.input, args.output_dir)


if __name__ == "__main__":
    main()
