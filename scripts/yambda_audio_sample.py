"""Extract a fixed sample from fetched Parquet column ranges or a complete file."""

import argparse
import io
import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

GROUPS = (4, 14, 24)
SOURCE_BYTES = 13_814_230_943


class RangeBackedFile(io.RawIOBase):
    """A seekable Parquet source backed by the footer and selected column ranges."""

    def __init__(self, folder):
        footer = (folder / "embedding-metadata.dat").read_bytes()
        meta = pq.ParquetFile(io.BytesIO(b"PAR1" + footer)).metadata
        self.blocks = [(0, io.BytesIO(b"PAR1"), 4)]
        self.blocks.append((SOURCE_BYTES - len(footer), io.BytesIO(footer), len(footer)))
        for group in GROUPS:
            row_group = meta.row_group(group)
            item, embed = row_group.column(0), row_group.column(1)
            start = item.data_page_offset
            size = embed.data_page_offset - start + embed.total_compressed_size
            path = folder / f"embeddings-{group}.block"
            if path.stat().st_size != size:
                raise ValueError(f"Unexpected byte count for {path.name}: expected {size}")
            self.blocks.append((start, path.open("rb"), size))
        self.position = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        base = {0: 0, 1: self.position, 2: SOURCE_BYTES}[whence]
        self.position = base + offset
        return self.position

    def read(self, size=-1):
        size = SOURCE_BYTES - self.position if size < 0 else min(size, SOURCE_BYTES - self.position)
        stop = self.position + size
        output = bytearray(size)
        for start, file, span in self.blocks:
            low, high = max(start, self.position), min(stop, start + span)
            if low < high:
                file.seek(low - start)
                output[low - self.position:high - self.position] = file.read(high - low)
        self.position = stop
        return bytes(output)

    def close(self):
        for _, file, _ in self.blocks:
            file.close()
        super().close()


def sample(parquet, output, fraction=.5):
    rng = np.random.default_rng(20261205)
    ids, embeddings = [], []
    for group in GROUPS:
        for batch in parquet.iter_batches(row_groups=[group], columns=["item_id", "embed"], batch_size=8192):
            raw = batch.column("embed")
            starts = raw.offsets.to_numpy()
            width = int(starts[1] - starts[0])
            if raw.null_count or not np.all(np.diff(starts) == width):
                raise ValueError("Expected one finite fixed-width vector per row")
            vectors = raw.values.slice(int(starts[0]), len(raw) * width).to_numpy().reshape(-1, width)
            keep = rng.random(len(vectors)) < fraction
            ids.append(batch.column("item_id").to_numpy()[keep])
            embeddings.append(vectors[keep].astype(np.float32))
    item_ids, vectors = np.concatenate(ids), np.concatenate(embeddings)
    if len(np.unique(item_ids)) != len(item_ids) or not np.isfinite(vectors).all():
        raise ValueError("Duplicate item ids or nonfinite audio vectors")
    np.savez(output, item_id=item_ids, embed=vectors)
    print(json.dumps({"row_groups": GROUPS, "items": len(item_ids), "dimensions": vectors.shape[1]}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--input", type=Path)
    inputs.add_argument("--range-folder", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--all-selected-rows", action="store_true", help="Use every row of the three fixed groups")
    args = parser.parse_args()
    fraction = 1 if args.all_selected_rows else .5
    if args.input:
        sample(pq.ParquetFile(args.input), args.output, fraction)
    else:
        with RangeBackedFile(args.range_folder) as source:
            sample(pq.ParquetFile(source), args.output, fraction)


if __name__ == "__main__":
    main()
