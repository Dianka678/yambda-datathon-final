-- Run only in an empty scratch database. These tables stand in for D1.
CREATE SCHEMA core;
CREATE SCHEMA analytics;

CREATE TABLE analytics.analysis_run (
    analysis_run_id uuid PRIMARY KEY,
    history_start_bin bigint NOT NULL,
    cutoff_bin bigint NOT NULL,
    last_observed_bin bigint NOT NULL,
    week_anchor bigint NOT NULL,
    CHECK (history_start_bin >= 0 AND history_start_bin <= cutoff_bin AND cutoff_bin <= last_observed_bin)
);

CREATE TABLE analytics.run_batch (
    analysis_run_id uuid NOT NULL REFERENCES analytics.analysis_run,
    batch_id uuid NOT NULL,
    PRIMARY KEY (analysis_run_id, batch_id)
);

CREATE TABLE core.event (
    batch_id uuid NOT NULL,
    source_row bigint NOT NULL,
    uid bigint,
    item_id bigint,
    source_time_bin bigint,
    event_type text,
    is_organic smallint,
    played_ratio_pct integer,
    track_length_seconds bigint,
    PRIMARY KEY (batch_id, source_row),
    CHECK (source_time_bin >= 0)
);
