"""Compare album exploration, artist familiarity and audio-cluster feedback."""

import argparse
import json
from collections import Counter, defaultdict
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id, valid_number
from listen_feedback import after, bootstrap, inside, stratum
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_return import HORIZON, LAST_BIN, STRATA, standardized_pp
from yambda_audio_sample import GROUPS

BUCKETS = range(45, 65)
DAY = 86_400
SEED = 20261205
CLUSTERS = 6


def single_labels(path, label):
    file = pq.ParquetFile(path)
    idx = file.schema.names.index("item_id")
    highest = max(file.metadata.row_group(i).column(idx).statistics.max for i in range(file.num_row_groups))
    missing = np.iinfo(np.uint32).max
    low = np.full(highest + 1, missing, dtype=np.uint32)
    high = np.zeros(highest + 1, dtype=np.uint32)
    for batch in file.iter_batches(columns=["item_id", label]):
        items = batch.column("item_id").to_numpy()
        labels = batch.column(label).to_numpy()
        np.minimum.at(low, items, labels)
        np.maximum.at(high, items, labels)
    exact = low == high
    lookup = np.full(highest + 1, -1, dtype=np.int32)
    lookup[~exact & (low != missing)] = -2
    lookup[exact] = low[exact]
    return lookup, {"mapping_rows": file.metadata.num_rows, "sha256": file_digest(path),
                    "catalog_items_single": int(exact.sum()), "catalog_items_multiple": int((lookup == -2).sum())}


def label_for(lookup, item):
    return int(lookup[item]) if item < len(lookup) else -1


def audio_clusters(path):
    with np.load(path) as data:
        vectors, ids = data["embed"], data["item_id"]
    norms = np.linalg.norm(vectors, axis=1)
    keep = np.isfinite(norms) & (norms > 0)
    if not keep.all():
        ids, vectors, norms = ids[keep], vectors[keep], norms[keep]
    vectors /= norms[:, None]
    rng = np.random.default_rng(SEED)
    train = vectors[rng.choice(len(vectors), size=min(20_000, len(vectors)), replace=False)]
    centers = train[rng.choice(len(train), size=CLUSTERS, replace=False)].copy()
    for _ in range(25):
        assigned = np.argmax(train @ centers.T, axis=1)
        for k in range(CLUSTERS):
            subset = train[assigned == k]
            center = subset.mean(axis=0) if len(subset) else train[rng.integers(len(train))]
            centers[k] = center / np.linalg.norm(center)
    lookup = np.full(int(ids.max()) + 1, -1, dtype=np.int8)
    for start in range(0, len(ids), 8192):
        batch = slice(start, start + 8192)
        lookup[ids[batch]] = np.argmax(vectors[batch] @ centers.T, axis=1)
    return lookup, {
        "sample_item_count": len(ids), "dimensions": vectors.shape[1], "row_groups": list(GROUPS),
        "fit_item_count": len(train), "sample_sha256": file_digest(path),
        "tracks_per_cluster": np.bincount(lookup[ids], minlength=CLUSTERS).tolist(),
        "omitted_zero_or_invalid_norm": int((~keep).sum()),
    }


def usable(event):
    _, _, source, ratio, length = event
    return source in (0, 1) and valid_number(ratio) and valid_number(length) and length > 0


def summarize_user(rows, artists, albums, album_sizes, audio, audit):
    pairs = defaultdict(set)
    for _, item, ts, kind, source, ratio, duration in rows:
        audit["input_rows"] += 1
        if valid_id(item) and valid_id(ts) and kind in ("listen", "like", "dislike"):
            old_size = len(pairs[item])
            pairs[item].add((ts, kind, source, ratio, duration))
            audit["duplicate_extra_listen_like_dislike"] += old_size == len(pairs[item])

    album_tracks, first_artist_time, first_items = defaultdict(list), {}, {}
    scores = np.zeros((2, 12, 2, 2), dtype=np.int64)
    sounding = np.zeros((2, CLUSTERS, 2), dtype=np.int64)
    for item, events in pairs.items():
        listens = sorted((event for event in events if event[1] == "listen"), key=itemgetter(0))
        if not listens:
            continue
        first = listens[0]
        ts = first[0]
        tied = len(listens) > 1 and ts == listens[1][0]
        artist, album = label_for(artists, item), label_for(albums, item)
        if artist >= 0:
            first_artist_time[artist] = min(ts, first_artist_time.get(artist, ts))
        if album >= 0:
            album_tracks[album].append((ts, item, first, tied))
        if inside(ts):
            audit["first_listen_candidates"] += 1
            if tied:
                audit["excluded_first_listen_conflict"] += 1
            elif usable(first):
                first_items[item] = first, artist
                if album < 0:
                    audit["first_listen_album_multi" if album == -2 else "first_listen_album_missing"] += 1
            else:
                audit["excluded_invalid_first_listen"] += 1

    for item, (first, artist) in first_items.items():
        ts, _, source, _, duration = first
        audit["valid_first_listens"] += 1
        dislike = int(after(sorted(t for t, kind, *_ in pairs[item] if kind == "dislike"), ts) > 0)
        if artist < 0:
            audit["first_listen_artist_multi" if artist == -2 else "first_listen_artist_missing"] += 1
        else:
            scores[1, stratum(source, duration), int(first_artist_time[artist] == ts)] += (1, dislike)
        cluster = label_for(audio, item)
        if cluster >= 0:
            sounding[source, cluster] += (1, dislike)

    for album, tracks in album_tracks.items():
        tracks.sort(key=itemgetter(0))
        ts, item, first, tied = tracks[0]
        if not CUTOFF <= ts <= LAST_BIN - DAY - HORIZON:
            continue
        audit["first_album_candidates"] += 1
        if album_sizes[album] < 2:
            audit["excluded_album_singleton"] += 1
            continue
        if tied or (len(tracks) > 1 and tracks[1][0] == ts):
            audit["excluded_album_first_bin_conflict"] += 1
            continue
        if not usable(first):
            audit["excluded_album_invalid_anchor"] += 1
            continue
        _, _, source, _, duration = first
        other = tracks[1][0] if len(tracks) > 1 else LAST_BIN + 1
        landmark = ts + DAY
        if other <= landmark:
            audit["excluded_album_other_track_before_landmark"] += 1
            continue
        liked = int(any(ts <= t <= landmark for t, kind, *_ in pairs[item] if kind == "like"))
        index = 2 * stratum(source, duration) + int(album_sizes[album] >= 6)
        scores[0, index, liked] += (1, int(other <= landmark + HORIZON))
    return scores, sounding


def contrast_summary(counts, strata, uncertainty):
    def group(cell):
        n, outcome = map(int, cell)
        return {"n": n, "outcomes": outcome, "share": outcome / n if n else None}

    estimate = float(standardized_pp(counts))
    return {
        "groups": [group(row) for row in counts.sum(axis=0)],
        "standardized_gap_pp": estimate if np.isfinite(estimate) else None, **uncertainty,
        "strata": {name: [group(cell) for cell in row] for name, row in zip(strata, counts, strict=True)},
    }


def experiment(path, artist_file, album_file, audio_sample):
    artists, artist_profile = single_labels(artist_file, "artist_id")
    albums, album_profile = single_labels(album_file, "album_id")
    album_sizes = np.bincount(albums[albums >= 0])
    audio, audio_profile = audio_clusters(audio_sample)
    uid_counts, audit = [], Counter()
    audio_counts = np.zeros((2, CLUSTERS, 2), dtype=np.int64)
    seen = set()
    for uid, rows in groupby(selected_rows(path, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows for each uid")
        seen.add(uid)
        counts, sounding = summarize_user(rows, artists, albums, album_sizes, audio, audit)
        audio_counts += sounding
        if counts.any():
            uid_counts.append(counts)
    values = np.stack(uid_counts)
    album_stats, artist_stats = values.sum(axis=0)
    album_ci, artist_ci = bootstrap(values, seed=SEED)
    album_strata = [f"{key}_{size}" for key in STRATA for size in ("2_to_5", "6plus")]
    return {
        "revision": REVISION, "sha256": FILE_SHA256, "hash_buckets": list(BUCKETS),
        "cohort_users": len(seen), "bootstrap_users": len(values), "cutoff": CUTOFF,
        "horizon_seconds": HORIZON, "landmark_seconds": DAY, "bootstrap_seed": SEED,
        "bootstrap_repeats": REPEATS, "audit": audit, "artist_mapping": artist_profile, "album_mapping": album_profile,
        "album_no_like_like": contrast_summary(album_stats, album_strata, album_ci),
        "artist_familiar_unfamiliar": contrast_summary(artist_stats[:len(STRATA)], STRATA, artist_ci),
        "audio": {**audio_profile, "source_cluster_n_dislikes": dict(zip(
            ("recommendation", "organic"), audio_counts.tolist(), strict=True)),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "album", "audio-sample", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist, args.album, args.audio_sample)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
