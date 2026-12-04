"""Load the pinned H1 cohort into a dedicated PostgreSQL demo database."""

import argparse
import csv
import io
import json
import subprocess
import tempfile
from pathlib import Path

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN


ROOT = Path(__file__).resolve().parents[1]
RUN_ID = "68fb7cc7-bea4-4dcf-9945-a8551fd6e7f0"
BATCH_ID = "533263bf-4631-483c-beed-676baa8c0852"
EXPECTED_ROWS = 590_351
MIGRATIONS = (
    "sql/demo/001_schema.sql",
    "sql/analysis/001_event_marts.sql",
    "sql/analysis/002_weekly_cache.sql",
    "sql/analysis/003_pair_listens_and_depth.sql",
)

LOAD_SQL = r"""
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('yambda_demo_h1_import'));
INSERT INTO core.load_batch (batch_id, data_revision, source_sha256, sample_rule, n_rows)
VALUES (:'batch_id', :'revision', :'source_sha', 'SHA256(uid) modulo 100 = 0', :expected_rows)
ON CONFLICT (batch_id) DO NOTHING;
INSERT INTO analytics.analysis_run VALUES (:'run_id', 0, :cutoff, :last_bin, 0)
ON CONFLICT (analysis_run_id) DO NOTHING;
INSERT INTO analytics.run_batch VALUES (:'run_id', :'batch_id') ON CONFLICT DO NOTHING;
CREATE TEMP TABLE load_events (LIKE core.event) ON COMMIT DROP;
\copy load_events FROM STDIN WITH (FORMAT csv)
"""

COMMIT_SQL = r"""\.
INSERT INTO core.event SELECT * FROM load_events
ON CONFLICT (batch_id, source_row) DO NOTHING;
SELECT count(*) = :expected_rows AS row_count_ok
FROM core.event WHERE batch_id = :'batch_id' \gset
\if :row_count_ok
COMMIT;
\else
ROLLBACK;
-- ON_ERROR_STOP makes a failed import visible to the caller.
SELECT 1 / 0;
\endif
ANALYZE core.event;
REFRESH MATERIALIZED VIEW bi.track_week_kpi_cache;
"""

VERIFY_SQL = """
SELECT json_build_object(
    'server_version', current_setting('server_version'),
    'analysis_run_id', run.analysis_run_id,
    'revision', batch.data_revision,
    'source_sha256', batch.source_sha256,
    'sample_rule', batch.sample_rule,
    'input_rows', (SELECT count(*) FROM core.event WHERE batch_id = batch.batch_id),
    'h1', (SELECT json_agg(v ORDER BY v.period_key, v.source)
           FROM analytics.listen_plus_by_source v WHERE v.analysis_run_id = run.analysis_run_id),
    'paired', (SELECT json_agg(v ORDER BY v.period_key)
               FROM analytics.listen_plus_paired v WHERE v.analysis_run_id = run.analysis_run_id),
    'depth', (SELECT json_agg(v ORDER BY v.period_key, v.length_segment, v.source)
              FROM analytics.first_listen_depth_by_length v WHERE v.analysis_run_id = run.analysis_run_id),
    'pair_counts', (SELECT json_build_object('pairs', count(*),
                       'repeat_pairs', count(*) FILTER (WHERE n_listens > 1),
                       'both_sources', count(*) FILTER (WHERE n_organic > 0 AND n_recommendation > 0),
                       'dated_listens', sum(n_listens), 'organic', sum(n_organic),
                       'recommendation', sum(n_recommendation), 'unresolved', sum(n_unresolved_source))
                    FROM analytics.pair_listen_counts v WHERE v.analysis_run_id = run.analysis_run_id)
)
FROM analytics.analysis_run run JOIN analytics.run_batch USING (analysis_run_id)
JOIN core.load_batch batch USING (batch_id)
WHERE run.analysis_run_id = :'run_id' AND batch.batch_id = :'batch_id';
"""


def verify(evidence):
    expected = json.loads((ROOT / "reports/experiments/late.json").read_text(encoding="utf-8"))
    if evidence["input_rows"] != EXPECTED_ROWS:
        raise ValueError("Unexpected row count in the demo database")
    for row in evidence["h1"]:
        expected_group = expected[row["period_key"]]["groups"][row["source"]]
        for sql_name, report_name in (("n_events", "n"), ("n_listen_plus", "l"), ("n_users", "users")):
            if row[sql_name] != expected_group[report_name]:
                raise ValueError(f"H1 does not match: {row['period_key']}, {row['source']}, {sql_name}")
    if len(evidence["h1"]) != 4 or len(evidence["paired"]) != 2:
        raise ValueError("Missing H1 groups or paired comparisons")
    for row in evidence["paired"]:
        reference = expected[row["period_key"]]
        if (row["n_users_union"] != reference["union_users"]
                or row["n_paired_users"] != reference["paired_users"]
                or abs(row["mean_diff_pp"] - reference["paired_diff_pp"]) > 1e-8):
            raise ValueError(f"Paired H1 does not match: {row['period_key']}")
    pair = evidence["pair_counts"]
    if pair["dated_listens"] != pair["organic"] + pair["recommendation"] + pair["unresolved"]:
        raise ValueError("Pair counters do not reconcile")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--psql", default="psql")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if file_digest(args.input) != FILE_SHA256:
        parser.error("The Parquet SHA-256 differs from the pinned Yambda input")

    psql = [args.psql, "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-d", "yambda_demo"]
    for key, value in {"run_id": RUN_ID, "batch_id": BATCH_ID, "revision": REVISION,
                       "source_sha": FILE_SHA256, "cutoff": CUTOFF, "last_bin": LAST_BIN,
                       "expected_rows": EXPECTED_ROWS}.items():
        psql += ["-v", f"{key}={value}"]
    with tempfile.TemporaryFile() as stream:
        writer = io.TextIOWrapper(stream, encoding="utf-8", newline="", write_through=False)
        try:
            writer.write(LOAD_SQL)
            export = csv.writer(writer, lineterminator="\n")
            n_rows = 0
            for row in selected_rows(args.input, early_only=False, with_source_row=True):
                export.writerow((BATCH_ID, *row))
                n_rows += 1
            writer.write(COMMIT_SQL)
            writer.flush()
        finally:
            writer.detach()
        if n_rows != EXPECTED_ROWS:
            raise ValueError(f"Expected {EXPECTED_ROWS} rows in cohort, found {n_rows}")
        for migration in MIGRATIONS:
            subprocess.run([*psql, "-f", str(ROOT / migration)], check=True)
        stream.seek(0)
        subprocess.run(psql, stdin=stream, check=True)

    result = subprocess.run(psql, input=VERIFY_SQL, text=True, capture_output=True, check=True)
    evidence = json.loads(result.stdout)
    verify(evidence)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"PostgreSQL {evidence['server_version']}: {n_rows:,} rows, H1 and pair counters verified")


if __name__ == "__main__":
    main()
