BEGIN;

-- Optional cache for the frequently read weekly dashboard aggregate.
CREATE MATERIALIZED VIEW IF NOT EXISTS bi.track_week_kpi_cache AS
SELECT * FROM bi.track_week_kpi
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS track_week_kpi_cache_key
    ON bi.track_week_kpi_cache (analysis_run_id, item_id, week_key, source);

CREATE INDEX IF NOT EXISTS track_week_kpi_cache_period
    ON bi.track_week_kpi_cache (analysis_run_id, week_key, source);

COMMIT;
