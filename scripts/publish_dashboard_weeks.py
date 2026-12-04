"""Refresh and export weekly H1 data for the already published dashboard release."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess

from checkpoint_data import ROOT, RUN_ID, query, read_report


def taste_result():
    result = read_report("temporary-taste")["matched"]["organic"]
    combined = result["combined"]
    return {"rare": combined["rare_day1_day2_pct"], "habitual": combined["habitual_day1_day2_pct"],
            "users": combined["users"], "late_users": result["late"]["users"],
            "drop_difference_pp": combined["rare_minus_habitual_drop_pp"], "ci95_pp": combined["ci95_pp"]}


def verify(weeks, kpis):
    by_slice = defaultdict(lambda: [0, 0])
    for row in weeks:
        aggregate = by_slice[row["period_key"], row["length_segment"], row["source"]]
        aggregate[0] += row["n_events"]
        aggregate[1] += row["n_listen_plus"]
    expected = {(r["period_key"], r["length_segment"], r["source"]): [r["n_events"], r["n_listen_plus"]] for r in kpis}
    if not expected or dict(by_slice) != expected:
        raise ValueError("Weekly counts do not match the dashboard denominators and numerators")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--psql", default="psql")
    parser.add_argument("--output", type=Path, default=ROOT / "dashboard/weeks.js")
    args = parser.parse_args()
    command = [args.psql, "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-v", f"run_id={RUN_ID}", "-d", "yambda_demo"]
    subprocess.run([*command, "-f", str(ROOT / "sql/analysis/005_dashboard_weeks.sql")], check=True)
    query(command, "REFRESH MATERIALIZED VIEW bi.h1_weekly;")
    sql = """
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL ROLE dashboard_reader;
SELECT json_build_object('analysis_run_id', :'run_id', 'rows', (
    SELECT coalesce(json_agg(w ORDER BY period_key, length_segment, week_index, source), '[]'::json)
    FROM bi.h1_dashboard_weekly w WHERE analysis_run_id = :'run_id'
), 'kpis', (
    SELECT coalesce(json_agg(k), '[]'::json)
    FROM bi.h1_dashboard k WHERE analysis_run_id = :'run_id'
));
COMMIT;
"""
    release = json.loads(query(command, sql))
    kpis = release.pop("kpis")
    verify(release["rows"], kpis)
    release["taste"] = taste_result()
    args.output.write_text(f"window.YAMBDA_WEEKS = {json.dumps(release, separators=(',', ':'))};\n", encoding="utf-8")
    print(f"Verified {len(release['rows'])} weekly cells against {len(kpis)} dashboard totals")


if __name__ == "__main__":
    main()
