BEGIN;

-- One dated observation per pair and bin, with source assigned only by consensus.
CREATE OR REPLACE VIEW analytics.pair_listen_counts AS
WITH pair_bins AS (
    SELECT analysis_run_id, uid, item_id, source_time_bin,
           CASE WHEN count(is_organic) = count(*) AND min(is_organic) = max(is_organic)
                THEN CASE min(is_organic) WHEN 1 THEN 'organic' WHEN 0 THEN 'recommendation' END
           END AS source
    FROM analytics.event_identity
    WHERE event_type = 'listen' AND uid >= 0 AND item_id >= 0
    GROUP BY analysis_run_id, uid, item_id, source_time_bin
)
SELECT analysis_run_id, uid, item_id,
       count(source_time_bin) AS n_listens,
       count(source_time_bin) FILTER (WHERE source = 'organic') AS n_organic,
       count(source_time_bin) FILTER (WHERE source = 'recommendation') AS n_recommendation,
       count(source_time_bin) FILTER (WHERE source IS NULL) AS n_unresolved_source,
       bool_or(source_time_bin IS NULL) AS has_undated_listen
FROM pair_bins
GROUP BY analysis_run_id, uid, item_id;

-- H1 population and threshold with an additional descriptive measure in seconds.
CREATE OR REPLACE VIEW analytics.first_listen_depth_by_length AS
WITH first_depth AS (
    SELECT f.analysis_run_id, f.uid, f.source, f.is_listen_plus, f.played_ratio_pct,
           CASE WHEN f.source_time_bin < r.cutoff_bin THEN 'early' ELSE 'late' END AS period_key,
           CASE WHEN f.track_length_seconds IS NULL OR f.track_length_seconds <= 0 THEN 'unknown'
                WHEN f.track_length_seconds < 120 THEN 'lt120'
                WHEN f.track_length_seconds < 240 THEN '120_to_lt240'
                ELSE 'ge240' END AS length_segment,
           CASE WHEN f.track_length_seconds > 0
                THEN f.track_length_seconds::numeric * f.played_ratio_pct / 100 END AS played_seconds_est
    FROM analytics.first_listen AS f
    JOIN analytics.analysis_run AS r USING (analysis_run_id)
    WHERE f.is_eligible
)
SELECT analysis_run_id, period_key, length_segment, source,
       count(*) AS n_events, count(DISTINCT uid) AS n_users,
       count(*) FILTER (WHERE is_listen_plus) AS n_listen_plus,
       count(played_seconds_est) AS n_with_seconds,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY played_ratio_pct::double precision) AS median_played_ratio_pct,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY played_seconds_est::double precision) AS median_played_seconds_est
FROM first_depth
GROUP BY analysis_run_id, period_key, length_segment, source;

COMMIT;
