BEGIN;

CREATE MATERIALIZED VIEW IF NOT EXISTS bi.h1_weekly AS
WITH first_events AS (
    SELECT f.analysis_run_id, f.uid, f.source, f.is_listen_plus,
           floor((f.source_time_bin - r.week_anchor)::numeric / 604800)::bigint AS week_index,
           CASE WHEN f.source_time_bin < r.cutoff_bin THEN 'early' ELSE 'late' END AS period_key,
           CASE WHEN f.track_length_seconds IS NULL OR f.track_length_seconds <= 0 THEN 'unknown'
                WHEN f.track_length_seconds < 120 THEN 'lt120'
                WHEN f.track_length_seconds < 240 THEN '120_to_lt240'
                ELSE 'ge240' END AS length_segment
    FROM analytics.first_listen f JOIN analytics.analysis_run r USING (analysis_run_id)
    WHERE f.is_eligible
), slices AS (
    SELECT f.analysis_run_id, f.week_index, p.period_key, l.length_segment, f.uid, f.source, f.is_listen_plus
    FROM first_events f
    CROSS JOIN LATERAL (VALUES (f.period_key), ('overall')) AS p(period_key)
    CROSS JOIN LATERAL (VALUES (f.length_segment), ('all')) AS l(length_segment)
), counts AS (
    SELECT analysis_run_id, period_key, length_segment, week_index, source,
           count(*) AS n_events, count(*) FILTER (WHERE is_listen_plus) AS n_listen_plus,
           count(DISTINCT uid) AS n_users
    FROM slices GROUP BY analysis_run_id, period_key, length_segment, week_index, source
)
SELECT c.*,
       (r.week_anchor + c.week_index * 604800 < greatest(r.history_start_bin,
           CASE WHEN c.period_key = 'late' THEN r.cutoff_bin ELSE r.history_start_bin END)
        OR r.week_anchor + (c.week_index + 1) * 604800 > least(r.last_observed_bin + 5,
           CASE WHEN c.period_key = 'early' THEN r.cutoff_bin ELSE r.last_observed_bin + 5 END)) AS is_partial_week
FROM counts c JOIN analytics.analysis_run r USING (analysis_run_id)
WITH NO DATA;

CREATE UNIQUE INDEX IF NOT EXISTS h1_weekly_key
    ON bi.h1_weekly (analysis_run_id, period_key, length_segment, week_index, source);

CREATE OR REPLACE VIEW bi.h1_dashboard_weekly AS
SELECT k.* FROM bi.h1_weekly k JOIN bi.h1_release r USING (analysis_run_id);

GRANT SELECT ON bi.h1_dashboard_weekly TO dashboard_reader;

COMMIT;
