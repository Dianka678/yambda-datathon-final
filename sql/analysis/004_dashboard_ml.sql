BEGIN;

CREATE SCHEMA IF NOT EXISTS ml;

-- The immutable analysis run identifies the input batches. Publish after refresh and validation.
CREATE TABLE IF NOT EXISTS bi.h1_release (
    analysis_run_id uuid PRIMARY KEY REFERENCES analytics.analysis_run,
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE MATERIALIZED VIEW IF NOT EXISTS bi.h1_kpi AS
WITH first_events AS (
    SELECT f.analysis_run_id, f.uid, f.source, f.is_listen_plus, f.played_ratio_pct,
           CASE WHEN f.source_time_bin < r.cutoff_bin THEN 'early' ELSE 'late' END AS period_key,
           CASE WHEN f.track_length_seconds IS NULL OR f.track_length_seconds <= 0 THEN 'unknown'
                WHEN f.track_length_seconds < 120 THEN 'lt120'
                WHEN f.track_length_seconds < 240 THEN '120_to_lt240'
                ELSE 'ge240' END AS length_segment,
           CASE WHEN f.track_length_seconds > 0
                THEN f.track_length_seconds::double precision * f.played_ratio_pct / 100 END AS played_seconds_est
    FROM analytics.first_listen f JOIN analytics.analysis_run r USING (analysis_run_id)
    WHERE f.is_eligible
), slices AS MATERIALIZED (
    SELECT f.analysis_run_id, p.period_key, l.length_segment, f.uid, f.source,
           f.is_listen_plus, f.played_ratio_pct, f.played_seconds_est
    FROM first_events f
    CROSS JOIN LATERAL (VALUES (f.period_key), ('overall')) AS p(period_key)
    CROSS JOIN LATERAL (VALUES (f.length_segment), ('all')) AS l(length_segment)
), source_stats AS (
    SELECT analysis_run_id, period_key, length_segment, source,
           count(*) AS n_events, count(*) FILTER (WHERE is_listen_plus) AS n_listen_plus,
           count(DISTINCT uid) AS n_users, count(played_seconds_est) AS n_with_seconds,
           percentile_cont(.5) WITHIN GROUP (ORDER BY played_ratio_pct::double precision) AS median_ratio_pct,
           percentile_cont(.5) WITHIN GROUP (ORDER BY played_seconds_est) AS median_seconds
    FROM slices GROUP BY analysis_run_id, period_key, length_segment, source
), user_source AS (
    SELECT analysis_run_id, period_key, length_segment, uid, source,
           avg(is_listen_plus::integer) AS listen_plus_rate
    FROM slices GROUP BY analysis_run_id, period_key, length_segment, uid, source
), user_gap AS (
    SELECT analysis_run_id, period_key, length_segment, uid,
           max(listen_plus_rate) FILTER (WHERE source = 'recommendation')
           - max(listen_plus_rate) FILTER (WHERE source = 'organic') AS gap
    FROM user_source GROUP BY analysis_run_id, period_key, length_segment, uid
), scope AS (
    SELECT analysis_run_id, period_key, length_segment, count(*) AS n_users_union,
           count(gap) AS n_paired_users, 100 * avg(gap) AS paired_gap_pp
    FROM user_gap GROUP BY analysis_run_id, period_key, length_segment
)
SELECT * FROM source_stats JOIN scope USING (analysis_run_id, period_key, length_segment)
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS h1_kpi_key
    ON bi.h1_kpi (analysis_run_id, period_key, length_segment, source);

CREATE OR REPLACE FUNCTION bi.check_h1_release() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, bi AS $guard$
BEGIN
    IF NOT coalesce((
        SELECT count(*) = 4 AND bool_and(n_events > 0 AND n_listen_plus BETWEEN 0 AND n_events)
        FROM bi.h1_kpi
        WHERE analysis_run_id = NEW.analysis_run_id AND length_segment = 'all'
          AND period_key IN ('early', 'late') AND source IN ('organic', 'recommendation')
    ), false) THEN
        RAISE EXCEPTION 'H1 release requires verified-shape aggregates for both sources and time windows';
    END IF;
    RETURN NEW;
END
$guard$;

CREATE OR REPLACE TRIGGER guard_h1_release
BEFORE INSERT OR UPDATE ON bi.h1_release
FOR EACH ROW EXECUTE FUNCTION bi.check_h1_release();

CREATE OR REPLACE VIEW bi.h1_dashboard AS
SELECT k.* FROM bi.h1_kpi k JOIN bi.h1_release r USING (analysis_run_id);

-- A previous start may be counted before the prediction bin; playback outcomes are excluded.
CREATE OR REPLACE VIEW ml.h1_training AS
WITH starts AS MATERIALIZED (
    SELECT analysis_run_id, uid, item_id, source_time_bin,
           min(is_organic) = 1 AND max(is_organic) = 1 AND count(is_organic) = count(*) AS organic
    FROM analytics.event_identity
    WHERE event_type = 'listen' AND uid >= 0 AND item_id >= 0 AND source_time_bin IS NOT NULL
    GROUP BY analysis_run_id, uid, item_id, source_time_bin
), user_bins AS (
    SELECT analysis_run_id, uid, source_time_bin, count(*) AS n_starts,
           count(*) FILTER (WHERE organic) AS n_organic
    FROM starts GROUP BY analysis_run_id, uid, source_time_bin
), user_history AS (
    SELECT analysis_run_id, uid, source_time_bin,
           coalesce(sum(n_starts) OVER recent, 0)::bigint AS prior_user_starts_30d,
           (source_time_bin - lag(source_time_bin) OVER chronological) AS seconds_since_user_start,
           coalesce(sum(n_starts) OVER day_window, 0)::bigint AS prior_user_starts_1d,
           count(*) OVER week_window AS prior_active_bins_7d,
           coalesce(sum(n_organic) OVER recent, 0)::bigint AS prior_user_organic_30d
    FROM user_bins
    WINDOW chronological AS (PARTITION BY analysis_run_id, uid ORDER BY source_time_bin),
           recent AS (chronological RANGE BETWEEN 2592000 PRECEDING AND 1 PRECEDING),
           week_window AS (chronological RANGE BETWEEN 604800 PRECEDING AND 1 PRECEDING),
           day_window AS (chronological RANGE BETWEEN 86400 PRECEDING AND 1 PRECEDING)
), item_bins AS (
    SELECT analysis_run_id, item_id, source_time_bin, count(*) AS n_starts
    FROM starts GROUP BY analysis_run_id, item_id, source_time_bin
), item_history AS (
    SELECT analysis_run_id, item_id, source_time_bin,
           coalesce(sum(n_starts) OVER recent, 0)::bigint AS prior_track_starts_30d,
           coalesce(sum(n_starts) OVER week_window, 0)::bigint AS prior_track_starts_7d
    FROM item_bins
    WINDOW chronological AS (PARTITION BY analysis_run_id, item_id ORDER BY source_time_bin),
           recent AS (chronological RANGE BETWEEN 2592000 PRECEDING AND 1 PRECEDING),
           week_window AS (chronological RANGE BETWEEN 604800 PRECEDING AND 1 PRECEDING)
)
SELECT f.analysis_run_id, f.batch_id, f.source_row, f.source_time_bin AS prediction_time_bin,
       f.is_listen_plus::integer AS target, u.prior_user_starts_30d, u.seconds_since_user_start,
       i.prior_track_starts_30d, u.prior_user_starts_1d, u.prior_active_bins_7d,
       u.prior_user_organic_30d, i.prior_track_starts_7d
FROM analytics.first_listen f
JOIN analytics.analysis_run r USING (analysis_run_id)
JOIN user_history u USING (analysis_run_id, uid, source_time_bin)
JOIN item_history i USING (analysis_run_id, item_id, source_time_bin)
WHERE f.is_eligible AND f.source = 'recommendation'
  AND f.source_time_bin >= r.history_start_bin + 2592000;

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dashboard_reader') THEN
        CREATE ROLE dashboard_reader NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ml_reader') THEN
        CREATE ROLE ml_reader NOLOGIN;
    END IF;
END
$roles$;

GRANT USAGE ON SCHEMA bi TO dashboard_reader;
GRANT SELECT ON bi.h1_dashboard TO dashboard_reader;
GRANT USAGE ON SCHEMA ml TO ml_reader;
GRANT SELECT ON ml.h1_training TO ml_reader;

COMMIT;
