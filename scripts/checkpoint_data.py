"""Publish verified PostgreSQL aggregates and export a separate local ML snapshot."""

import argparse
import csv
import io
import json
import subprocess
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from load_demo_postgres import ROOT, RUN_ID


REPORTS = ROOT / "reports/experiments"
FEATURE_RUN = "h1-start-history-multiscale-v2"
METRIC_VERSION = "h1-strict-first-listen-v1"
FEATURES = ("prior_user_starts_30d", "prior_track_starts_30d", "seconds_since_user_start",
            "prior_user_starts_1d", "prior_active_bins_7d", "prior_user_organic_30d", "prior_track_starts_7d")
SELECT_KPIS = """
SELECT coalesce(json_agg(k ORDER BY period_key, length_segment, source), '[]'::json)
FROM {relation} k WHERE analysis_run_id = :'run_id';
"""
SELECT_FEATURES = """
COPY (
    SELECT prediction_time_bin, target, prior_user_starts_30d,
           prior_track_starts_30d, seconds_since_user_start, prior_user_starts_1d,
           prior_active_bins_7d, prior_user_organic_30d, prior_track_starts_7d
    FROM ml.h1_training WHERE analysis_run_id = :'run_id'
    ORDER BY prediction_time_bin, source_row
) TO STDOUT WITH (FORMAT csv, HEADER true);
"""


def read_report(name):
    return json.loads((REPORTS / f"{name}.json").read_text(encoding="utf-8"))


def query(command, sql):
    return subprocess.run(command, input=sql, encoding="utf-8", capture_output=True, check=True).stdout


def verify_dashboard(rows):
    by_key = {(r["period_key"], r["length_segment"], r["source"]): r for r in rows}
    h1 = read_report("late")
    for period in ("early", "late"):
        for source, expected in h1[period]["groups"].items():
            row = by_key[period, "all", source]
            assert (row["n_events"], row["n_listen_plus"], row["n_users"]) == (
                expected["n"], expected["l"], expected["users"])
            assert row["n_users_union"] == h1[period]["union_users"]
            assert row["n_paired_users"] == h1[period]["paired_users"]
            assert abs(row["paired_gap_pp"] - h1[period]["paired_diff_pp"]) < 1e-9
    for expected in read_report("postgres-demo-h1")["depth"]:
        key = expected["period_key"], expected["length_segment"], expected["source"]
        row = by_key[key]
        for field in ("n_events", "n_users", "n_listen_plus", "n_with_seconds"):
            assert row[field] == expected[field]
        assert row["median_seconds"] == expected["median_played_seconds_est"]


def publish(command, directory):
    current = json.loads(query(command, "REFRESH MATERIALIZED VIEW bi.h1_kpi;\n"
                              + SELECT_KPIS.format(relation="bi.h1_kpi")))
    verify_dashboard(current)
    query(command, "INSERT INTO bi.h1_release (analysis_run_id) VALUES (:'run_id') ON CONFLICT DO NOTHING;")
    reader = "BEGIN; SET LOCAL ROLE dashboard_reader;\n" + SELECT_KPIS.format(relation="bi.h1_dashboard") + "\nCOMMIT;"
    published = json.loads(query(command, reader))
    if published != current:
        raise ValueError("Published dashboard differs from the verified cache")
    artist = read_report("weekly-adaptation")["quality_by_artist_history"]
    slot = read_report("artist-slot")
    data = {
        "analysis_run_id": RUN_ID, "metric_version": METRIC_VERSION,
        "data_revision": read_report("late")["revision"],
        "cohort": "SHA256(uid) mod 100 = 0", "cutoff": read_report("late")["cutoff"],
        "rows": published,
        "h16": {"lift_pp": artist["paired_familiar_minus_other_pp"], "ci": artist["ci95_pp"],
                "users": artist["paired_users"]},
        "h19": {"days": slot["days"], "lift_pp": slot["equal_user_delta_pp"], "ci": slot["ci95_pp"],
                "baseline_pct": 100 * slot["policies"]["length_baseline"]["days_with_fresh_artist"] / slot["days"],
                "one_slot_pct": 100 * slot["policies"]["one_slot"]["days_with_fresh_artist"] / slot["days"]},
    }
    directory.mkdir(parents=True, exist_ok=True)
    # A JS data file allows the checked page to also open directly from disk.
    json_text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    (directory / "data.js").write_text(f"window.YAMBDA_RELEASE = {json_text};\n", encoding="utf-8")
    print(f"Published {len(published)} dashboard rows for {RUN_ID}", flush=True)


def export_features(command, destination):
    fields = ("prediction_time_bin", "target", *FEATURES)
    output = query(command, "BEGIN; SET LOCAL ROLE ml_reader;\n" + SELECT_FEATURES + "\nCOMMIT;")
    columns = {name: [] for name in fields}
    for row in csv.DictReader(io.StringIO(output)):
        for name in fields:
            columns[name].append(int(row[name]) if row[name] else None)
    table = pa.table({name: pa.array(values, type=pa.int64()) for name, values in columns.items()})
    if not table.num_rows:
        raise ValueError("The selected run contains no ML observations")
    table = table.replace_schema_metadata({"analysis_run_id": RUN_ID, "feature_run_id": FEATURE_RUN})
    destination.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, destination)
    print(f"Exported {table.num_rows} examples to the local ML snapshot", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--psql", default="psql")
    parser.add_argument("--dashboard", type=Path, default=ROOT / "dashboard")
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/ml/h1-features.parquet")
    args = parser.parse_args()
    command = [args.psql, "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-v", f"run_id={RUN_ID}", "-d", "yambda_demo"]
    subprocess.run([*command, "-f", str(ROOT / "sql/analysis/004_dashboard_ml.sql")], check=True)
    publish(command, args.dashboard)
    export_features(command, args.snapshot)


if __name__ == "__main__":
    main()
