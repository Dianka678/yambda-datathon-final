BEGIN;

CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS core.load_batch (
    batch_id uuid PRIMARY KEY,
    data_revision text NOT NULL,
    source_sha256 text NOT NULL,
    sample_rule text NOT NULL,
    n_rows bigint NOT NULL CHECK (n_rows > 0),
    loaded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS analytics.analysis_run (
    analysis_run_id uuid PRIMARY KEY,
    history_start_bin bigint NOT NULL,
    cutoff_bin bigint NOT NULL,
    last_observed_bin bigint NOT NULL,
    week_anchor bigint NOT NULL,
    CHECK (history_start_bin >= 0 AND history_start_bin <= cutoff_bin AND cutoff_bin <= last_observed_bin)
);

CREATE TABLE IF NOT EXISTS analytics.run_batch (
    analysis_run_id uuid NOT NULL REFERENCES analytics.analysis_run,
    batch_id uuid NOT NULL REFERENCES core.load_batch,
    PRIMARY KEY (analysis_run_id, batch_id)
);

-- Typed source at the original row grain. Exact copies and nullable source fields remain available.
CREATE TABLE IF NOT EXISTS core.event (
    batch_id uuid NOT NULL REFERENCES core.load_batch,
    source_row bigint NOT NULL CHECK (source_row >= 0),
    uid bigint,
    item_id bigint,
    source_time_bin bigint CHECK (source_time_bin >= 0),
    event_type text,
    is_organic smallint,
    played_ratio_pct integer,
    track_length_seconds bigint,
    PRIMARY KEY (batch_id, source_row)
);

COMMIT;
