"""Diagnose first-track dislikes with strictly earlier artist and like history."""

import argparse
import json
from collections import Counter, OrderedDict, defaultdict
from itertools import groupby, islice
from operator import itemgetter
from pathlib import Path

import numpy as np

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest, valid_id
from listen_catalog import contrast_summary, label_for, single_labels, usable
from listen_feedback import after, bootstrap, inside
from listen_research import CUTOFF, REPEATS, selected_rows
from listen_return import HORIZON
from yambda_audio_sample import GROUPS

BUCKETS = range(65, 100)
SEED = 20261206
LENGTHS = ("lt120", "120_to_lt240", "ge240")
ACTIVITY_STRATA = [f"{length}_{activity}" for length in LENGTHS for activity in ("lt100", "ge100")]
AUDIO_STRATA = [f"{length}_{artist}" for length in LENGTHS for artist in ("no_prior_organic", "prior_organic")]


def length_band(seconds):
    return int(seconds >= 120) + int(seconds >= 240)


def load_audio(path):
    with np.load(path) as audio:
        vectors, ids = audio["embed"], audio["item_id"]
    norm = np.sqrt(np.einsum("ij,ij->i", vectors, vectors))
    keep = np.isfinite(norm) & (norm > 0)
    if not keep.all():
        vectors, ids, norm = vectors[keep], ids[keep], norm[keep]
    vectors /= norm[:, None]
    lookup = np.full(int(ids.max()) + 1, -1, dtype=np.int32)
    lookup[ids] = np.arange(len(ids), dtype=np.int32)
    return lookup, vectors


def update_likes(likes, reactions):
    # item_id provides a deterministic order for actions recorded in the same bin.
    for item, (kinds, vector) in sorted(reactions.items()):
        likes.pop(item, None)
        if kinds == {"like"}:
            likes[item] = vector


def profile_similarity(likes, item, vector, vectors):
    earlier = list(islice((likes[track] for track in reversed(likes) if track != item), 3))
    return float(np.clip(np.max(vectors[earlier] @ vectors[vector]), -1, 1)) if len(earlier) == 3 else None


def analyze_user(rows, artists, audio_lookup, vectors, audit):
    timeline, dislikes = [], defaultdict(list)
    for _, item, ts, kind, src, ratio, duration in rows:
        audit["input_rows"] += 1
        if valid_id(item) and valid_id(ts) and kind in ("listen", "like", "unlike", "dislike"):
            timeline.append((item, ts, kind, src, ratio, duration))
            if kind == "dislike":
                dislikes[item].append(ts)

    seen_items, seen_artists, seen_organic = set(), set(), set()
    likes = OrderedDict()
    activity = 0
    source_counts = np.zeros((6, 2, 2), dtype=np.int64)
    artist_counts = np.zeros((6, 3, 2), dtype=np.int64)
    audio_candidates = []
    for ts, bin_rows in groupby(timeline, key=itemgetter(1)):
        listens, reactions = defaultdict(set), {}
        for item, _, kind, src, ratio, duration in bin_rows:
            if kind == "listen":
                listens[item].add((src, ratio, duration))
            elif kind in ("like", "unlike") and (vector := label_for(audio_lookup, item)) >= 0:
                reactions.setdefault(item, (set(), vector))[0].add(kind)

        if inside(ts):
            for item, records in listens.items():
                if item in seen_items:
                    continue
                if len(records) != 1:
                    audit["first_bin_conflicts"] += 1
                    continue
                src, ratio, duration = next(iter(records))
                if not usable((ts, "listen", src, ratio, duration)):
                    audit["invalid_first_listens"] += 1
                    continue
                outcome = int(after(dislikes[item], ts) > 0) if item in dislikes else 0
                length = length_band(duration)
                activity_stratum = 2 * length + int(activity >= 100)
                source_counts[activity_stratum, 1 - src] += (1, outcome)
                if src != 0:
                    continue
                artist = label_for(artists, item)
                if artist < 0:
                    audit["recommended_artist_unmapped_or_multiple"] += 1
                    continue
                organ = artist in seen_organic
                artist_group = 0 if organ else (1 if artist in seen_artists else 2)
                artist_counts[activity_stratum, artist_group] += (1, outcome)
                vector = label_for(audio_lookup, item)
                if vector >= 0:
                    audit["recommended_with_artist_and_embedding"] += 1
                    score = profile_similarity(likes, item, vector, vectors)
                    if score is not None:
                        audio_candidates.append((score, 2 * length + int(organ), outcome))

        seen_items.update(listens)
        for item, records in listens.items():
            artist = label_for(artists, item)
            if artist >= 0:
                seen_artists.add(artist)
                if any(src == 1 for src, _, _ in records):
                    seen_organic.add(artist)
        activity += len(listens)
        if reactions:
            audit["ambiguous_like_state_bins"] += sum(len(kinds) > 1 for kinds, _ in reactions.values())
            update_likes(likes, reactions)
    return source_counts, artist_counts, audio_candidates


def summarize_audio_per_user(candidates):
    scores = np.array([score for user in candidates for score, _, _ in user])
    lower, upper = np.quantile(scores, [1 / 3, 2 / 3])
    cells = np.zeros((len(candidates), 6, 3, 2), dtype=np.int64)
    for user, rows in enumerate(candidates):
        for score, stratum, outcome in rows:
            group = 2 if score <= lower else (0 if score >= upper else 1)
            cells[user, stratum, group] += (1, outcome)
    return cells, [float(lower), float(upper)]


def group_rows(counts, names):
    return {name: {"n": int(n), "dislikes": int(y), "share": float(y / n) if n else None}
            for name, (n, y) in zip(names, counts, strict=True)}


def experiment(events, artist_file, audio_file):
    artists, artist_profile = single_labels(artist_file, "artist_id")
    audio_lookup, vectors = load_audio(audio_file)
    audit, seen = Counter(), set()
    sources, artist_groups, candidates = [], [], []
    for uid, rows in groupby(selected_rows(events, early_only=False, buckets=BUCKETS), key=itemgetter(0)):
        if uid in seen:
            raise ValueError("The pinned input must have contiguous rows by uid")
        seen.add(uid)
        source, artist, audio = analyze_user(rows, artists, audio_lookup, vectors, audit)
        if source.any():
            sources.append(source)
            artist_groups.append(artist)
            candidates.append(audio)
    sources, artist_groups = np.stack(sources), np.stack(artist_groups)
    audio_groups, thresholds = summarize_audio_per_user(candidates)
    contrasts = np.stack((sources, artist_groups[:, :, [0, 2]], audio_groups[:, :, [0, 2]]), axis=1)
    uncertainty = bootstrap(contrasts, seed=SEED)
    source_cells, artist_cells, audio_cells = contrasts.sum(axis=0)
    artists_total, audio_total = artist_groups.sum(axis=(0, 1)), audio_groups.sum(axis=(0, 1))
    return {
        "revision": REVISION, "sha256": FILE_SHA256, "hash_buckets": list(BUCKETS),
        "cutoff": CUTOFF, "horizon_seconds": HORIZON, "bootstrap_repeats": REPEATS, "seed": SEED,
        "cohort_users": len(seen), "eligible_users": len(sources), "audit": dict(audit),
        "artist_mapping": artist_profile,
        "source": contrast_summary(source_cells, ACTIVITY_STRATA, uncertainty[0]),
        "artist_unknown_minus_organic": {
            **contrast_summary(artist_cells, ACTIVITY_STRATA, uncertainty[1]),
            "profile_groups": group_rows(artists_total, ("organic_history", "recommendation_only", "unfamiliar")),
        },
        "audio_low_minus_high": {
            **contrast_summary(audio_cells, AUDIO_STRATA, uncertainty[2]),
            "profile_groups": group_rows(audio_total, ("high_similarity", "middle", "low_similarity")),
            "similarity_terciles": thresholds, "sample_items": len(vectors), "row_groups": GROUPS,
            "sample_sha256": file_digest(audio_file),
            "profile_users": sum(bool(audio) for audio in candidates),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "artist", "audio-sample", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("Input Parquet SHA-256 does not match the pinned revision")
    result = experiment(args.input, args.artist, args.audio_sample)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
