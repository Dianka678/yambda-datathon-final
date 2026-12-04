"""Load the pinned artist research cohort without changing the H1 release."""

import argparse
import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from d0_parquet_audit import FILE_SHA256, REVISION, file_digest
from listen_dislike_diagnostics import BUCKETS
from listen_research import CUTOFF, selected_rows
from listen_return import LAST_BIN

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_EVENTS = 16_751_879


def catalog_subset(path, items):
    file = pq.ParquetFile(path)
    keys = pa.array(sorted(items), type=file.schema_arrow.field("item_id").type)
    for batch in file.iter_batches(columns=["item_id", "artist_id"]):
        selected = batch.filter(pc.is_in(batch.column("item_id"), value_set=keys))
        yield from zip(*(column.to_pylist() for column in selected.columns), strict=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("input", "artist", "output"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--psql", default="psql")
    args = parser.parse_args()
    study = json.loads((ROOT / "reports/experiments/switch-followup.json").read_text(encoding="utf-8"))
    artist_sha = file_digest(args.artist)
    if file_digest(args.input) != FILE_SHA256 or artist_sha != study["artist_sha256"]:
        parser.error("The inputs differ from the published switch study")
    psql = [args.psql, "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1", "-d", "yambda_demo"]
    psql += ["-v", f"cutoff={CUTOFF}", "-v", f"last_bin={LAST_BIN}"]

    def execute(sql):
        return subprocess.run(psql, input=sql, text=True, capture_output=True, check=True).stdout.strip()

    subprocess.run([*psql, "-f", str(ROOT / "sql/demo/006_artist_research.sql")], check=True)
    if execute("SELECT count(*) FROM research_artist.release;") == "0":
        print("Preparing the full listening and reaction histories of the artist research cohort", flush=True)
        with tempfile.TemporaryFile() as stream:
            writer = io.TextIOWrapper(stream, encoding="utf-8", newline="")
            writer.write("BEGIN;\nSELECT pg_advisory_xact_lock(hashtext('yambda_artist_research_import'));\n"
                         "\\copy research_artist.events FROM STDIN WITH (FORMAT csv)\n")
            records = csv.writer(writer, lineterminator="\n")
            items = set()
            event_rows = 0
            for row in selected_rows(args.input, early_only=False, buckets=BUCKETS, with_source_row=True):
                records.writerow(row)
                items.add(row[2])
                event_rows += 1
            if event_rows != EXPECTED_EVENTS:
                raise ValueError(f"Artist cohort expected {EXPECTED_EVENTS} events, found {event_rows}")
            writer.write("\\.\n\\copy research_artist.item_artist FROM STDIN WITH (FORMAT csv)\n")
            catalog_rows = 0
            for row in catalog_subset(args.artist, items - {None}):
                records.writerow(row)
                catalog_rows += 1
            writer.write("\\.\nINSERT INTO research_artist.release VALUES (:'revision', :'event_sha', :'artist_sha', "
                         ":event_rows, :catalog_rows);\nCOMMIT;\n")
            writer.flush()
            writer.detach()
            stream.seek(0)
            flags = []
            for key, value in {"revision": REVISION, "event_sha": FILE_SHA256, "artist_sha": artist_sha,
                               "event_rows": event_rows, "catalog_rows": catalog_rows}.items():
                flags += ["-v", f"{key}={value}"]
            print(f"Importing {event_rows:,} events and {catalog_rows:,} catalog links with COPY", flush=True)
            subprocess.run([*psql, *flags], stdin=stream, check=True)
    execute("CREATE INDEX IF NOT EXISTS research_events_user_time ON research_artist.events (uid, source_time_bin)"
            " WHERE event_type = 'listen'; ANALYZE research_artist.events; ANALYZE research_artist.item_artist;")
    audit = json.loads(execute("SELECT json_build_object('event_rows', (SELECT count(*) FROM research_artist.events),"
                               "'catalog_rows', (SELECT count(*) FROM research_artist.item_artist),"
                               "'release', (SELECT row_to_json(r) FROM research_artist.release r));"))
    if (audit["event_rows"] != EXPECTED_EVENTS or audit["catalog_rows"] != audit["release"]["catalog_rows"]
            or audit["release"]["event_sha256"] != FILE_SHA256 or audit["release"]["artist_sha256"] != artist_sha):
        raise ValueError("PostgreSQL artist cohort failed version and row-count checks")
    print("Checking the switch population directly in SQL", flush=True)
    check = json.loads(subprocess.run(
        [*psql, "-f", str(ROOT / "sql/demo/artist_switch_count.sql")], text=True, capture_output=True, check=True,
    ).stdout)
    if check != {"switches": study["switches"], "listeners": study["users"]}:
        raise ValueError(f"SQL switch population does not reconcile: {check}")
    audit["switch_population"] = check
    args.output.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(f"Verified {check['switches']:,} switches in PostgreSQL", flush=True)


if __name__ == "__main__":
    main()
