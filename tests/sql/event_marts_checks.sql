BEGIN;

INSERT INTO analytics.analysis_run VALUES
    ('10000000-0000-0000-0000-000000000001', 0, 3000000, 4500000, 0),
    ('10000000-0000-0000-0000-000000000002', 0, 3000000, 4500000, 0);

INSERT INTO analytics.run_batch VALUES
    ('10000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000001'),
    ('10000000-0000-0000-0000-000000000001', '20000000-0000-0000-0000-000000000002'),
    ('10000000-0000-0000-0000-000000000002', '20000000-0000-0000-0000-000000000002');

INSERT INTO core.event
SELECT ('20000000-0000-0000-0000-00000000000' || batch)::uuid,
       row_id, uid, item, ts, kind, source, ratio, duration
FROM (VALUES
    (1, 1, 1, 1, 2999995, 'listen', 0, 100, 180),
    (1, 2, 1, 1, 3000005, 'listen', 0, 100, 180),
    (1, 3, 1, 2, 3000000, 'listen', 0, 110, 180),
    (2, 1, 1, 2, 3000000, 'listen', 0, 110, 180),
    (1, 4, 1, 2, 3604800, 'listen', 0, 100, 180),
    (1, 5, 1, 3, 3000000, 'listen', 0, 100, 180),
    (1, 6, 1, 3, 3605000, 'listen', 0, 100, 180),
    (1, 7, 1, 4, 3000000, 'listen', 1, 100, 180),
    (1, 8, 1, 4, 3000000, 'listen', 1, 110, 180),
    (1, 9, 1, 5, 3000005, 'listen', 0, NULL, 180),
    (1, 10, 1, 5, 3000010, 'listen', 0, 100, 180),
    (1, 11, 1, 6, NULL, 'listen', 0, 100, 180),
    (1, 12, 1, 6, 3000005, 'listen', 0, 100, 180),
    (1, 13, 1, 7, 4499995, 'listen', 0, 100, 180),
    (1, 14, 1, 8, 407995, 'listen', 0, 10, 180),
    (1, 15, 1, 9, 408000, 'listen', 0, 10, 180),
    (1, 16, 1, 2, 3000000, 'like', 0, NULL, NULL),
    (2, 2, 1, 2, 3000000, 'like', 0, NULL, NULL),
    (1, 17, 1, 2, 3000050, 'unlike', 0, NULL, NULL),
    (1, 18, 1, 2, 3000050, 'dislike', 0, NULL, NULL),
    (1, 19, 1, 2, 3000050, 'undislike', 0, NULL, NULL),
    (1, 20, 1, 10, 3000000, 'listen', 0, 50, 119),
    (1, 21, 1, 11, 3000000, 'listen', 0, 51, 240),
    (1, 22, 2, 205, 3000000, 'listen', 1, 110, 180),
    (1, 23, 2, 206, 3000000, 'listen', 1, 100, 180),
    (1, 24, 2, 206, 3000005, 'listen', 1, 100, 180)
) AS sample(batch, row_id, uid, item, ts, kind, source, ratio, duration);

INSERT INTO core.event
SELECT '20000000-0000-0000-0000-000000000001', 100 + i, 2, 100 + i,
       2999500, 'listen', 0, 0, 180
FROM generate_series(1, 30) AS fixture(i);

REFRESH MATERIALIZED VIEW bi.track_week_kpi_cache;

DO $checks$
DECLARE
    a CONSTANT uuid := '10000000-0000-0000-0000-000000000001';
    b CONSTANT uuid := '10000000-0000-0000-0000-000000000002';
BEGIN
    IF NOT EXISTS (SELECT 1 FROM analytics.first_listen WHERE analysis_run_id = a AND item_id = 2
                   AND n_raw_first_bin = 2 AND n_distinct_first_bin = 1 AND NOT is_eligible
                   AND is_eligible_after_dedup AND source_row = 3) THEN
        RAISE EXCEPTION 'Cross-batch exact duplicate or provenance';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.first_listen WHERE analysis_run_id = b AND item_id = 2
                   AND n_raw_first_bin = 1 AND is_eligible) THEN
        RAISE EXCEPTION 'Run isolation';
    END IF;
    IF (SELECT count(*) FROM analytics.first_listen WHERE analysis_run_id = a AND NOT is_eligible_after_dedup
        AND ((item_id = 4 AND exclusion_after_dedup = 'conflicting_first_bin')
          OR (item_id = 5 AND exclusion_after_dedup = 'invalid_ratio' AND source_time_bin = 3000005)
          OR (item_id = 6 AND exclusion_after_dedup = 'undated_history'))) <> 3 THEN
        RAISE EXCEPTION 'Exclude ambiguous chronology, keep earliest invalid label';
    END IF;
    IF (SELECT count(*) FROM analytics.first_listen WHERE analysis_run_id = a
        AND ((item_id = 10 AND NOT is_listen_plus) OR (item_id = 11 AND is_listen_plus))) <> 2 THEN
        RAISE EXCEPTION 'Strict Listen+ threshold';
    END IF;
    IF (SELECT count(*) FROM analytics.user_listen_history_30d WHERE analysis_run_id = a
        AND source_time_bin = 3000000 AND has_full_history_30d
        AND ((uid = 1 AND prior_listens_30d = 2 AND seconds_since_previous_listen = 5)
          OR (uid = 2 AND prior_listens_30d = 30 AND seconds_since_previous_listen = 500))) <> 2 THEN
        RAISE EXCEPTION 'History boundary or current-bin leakage';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.activity_by_source WHERE analysis_run_id = a
                   AND source = 'organic' AND activity_group = 'high' AND n_events = 2 AND n_users = 1) THEN
        RAISE EXCEPTION 'Activity source rollup';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.activity_gap WHERE analysis_run_id = a
                   AND contrast_pp IS NULL AND n_matched_users = 0) THEN
        RAISE EXCEPTION 'An incomplete activity comparison should be unknown';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.track_return_7d WHERE analysis_run_id = a AND item_id = 2
                   AND returned_7d AND NOT eligible_under_strict_policy)
       OR NOT EXISTS (SELECT 1 FROM analytics.track_return_7d WHERE analysis_run_id = a AND item_id = 3 AND NOT returned_7d)
       OR EXISTS (SELECT 1 FROM analytics.track_return_7d WHERE analysis_run_id = a AND item_id IN (1, 4, 5, 6, 7)) THEN
        RAISE EXCEPTION 'Return boundary, censoring or first-event eligibility';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.return_gap WHERE analysis_run_id = a
                   AND n_above_100 = 2 AND standardized_gap_pp = 0 AND strict_standardized_gap_pp = -100) THEN
        RAISE EXCEPTION 'Standardization across both sources';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM bi.track_week_kpi WHERE analysis_run_id = a AND item_id = 2
                   AND source = 'recommendation' AND week_key = 4 AND n_listens = 1 AND n_listen_plus = 1
                   AND n_like_events = 1 AND n_unlike_events = 1 AND like_event_balance = 0
                   AND n_dislike_events = 1 AND n_undislike_events = 1 AND NOT is_partial_week) THEN
        RAISE EXCEPTION 'Weekly counters, deduplication or reaction separation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM bi.track_week_kpi WHERE analysis_run_id = a AND item_id = 7 AND is_partial_week)
       OR (SELECT count(*) FROM core.event) <> 56 THEN
        RAISE EXCEPTION 'Incomplete last week or attempt to modify input';
    END IF;
    IF EXISTS (SELECT * FROM bi.track_week_kpi EXCEPT SELECT * FROM bi.track_week_kpi_cache)
       OR EXISTS (SELECT * FROM bi.track_week_kpi_cache EXCEPT SELECT * FROM bi.track_week_kpi) THEN
        RAISE EXCEPTION 'Cached weekly aggregates differ from the live view';
    END IF;
END
$checks$;

INSERT INTO core.event VALUES
    ('20000000-0000-0000-0000-000000000001', 201, 1, 20, 3000000, 'listen', 0, 50, 120),
    ('20000000-0000-0000-0000-000000000001', 202, 1, 20, 3000005, 'listen', 1, NULL, NULL),
    ('20000000-0000-0000-0000-000000000001', 203, 1, 20, 3000010, 'listen', 0, 70, 120),
    ('20000000-0000-0000-0000-000000000001', 204, 1, 20, 3000010, 'listen', 1, 80, 120),
    ('20000000-0000-0000-0000-000000000001', 205, 1, 20, 3000015, 'listen', NULL, 100, 120),
    ('20000000-0000-0000-0000-000000000001', 206, 1, 20, 3000020, 'listen', 1, 100, 120),
    ('20000000-0000-0000-0000-000000000001', 207, 1, 20, 3000020, 'listen', NULL, 110, 120),
    ('20000000-0000-0000-0000-000000000001', 208, 1, 21, NULL, 'listen', 1, 100, 120),
    ('20000000-0000-0000-0000-000000000001', 209, 1, 22, 3000000, 'listen', 1, 51, NULL);

DO $checks$
DECLARE
    a CONSTANT uuid := '10000000-0000-0000-0000-000000000001';
BEGIN
    IF NOT EXISTS (SELECT 1 FROM analytics.pair_listen_counts WHERE analysis_run_id = a AND item_id = 20
                   AND n_listens = 5 AND n_organic = 1 AND n_recommendation = 1 AND n_unresolved_source = 3)
       OR NOT EXISTS (SELECT 1 FROM analytics.pair_listen_counts WHERE analysis_run_id = a AND item_id = 21
                      AND n_listens = 0 AND has_undated_listen)
       OR NOT EXISTS (SELECT 1 FROM analytics.pair_listen_counts WHERE analysis_run_id = a AND item_id = 2
                      AND n_listens = 2 AND n_recommendation = 2)
       OR EXISTS (SELECT 1 FROM analytics.pair_listen_counts
                  WHERE n_listens <> n_organic + n_recommendation + n_unresolved_source) THEN
        RAISE EXCEPTION 'Pair count deduplication, source ambiguity, missing depth or undated history';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM analytics.first_listen_depth_by_length WHERE analysis_run_id = a
                   AND period_key = 'late' AND length_segment = '120_to_lt240' AND source = 'recommendation'
                   AND n_events = 3 AND n_listen_plus = 2 AND median_played_seconds_est = 180)
       OR NOT EXISTS (SELECT 1 FROM analytics.first_listen_depth_by_length WHERE analysis_run_id = a
                      AND period_key = 'late' AND length_segment = 'unknown' AND source = 'organic'
                      AND n_events = 1 AND n_listen_plus = 1 AND n_with_seconds = 0
                      AND median_played_seconds_est IS NULL) THEN
        RAISE EXCEPTION 'Depth segmentation, denominator or unknown seconds';
    END IF;
END
$checks$;

ROLLBACK;
