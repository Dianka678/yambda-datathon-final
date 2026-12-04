BEGIN;

DO $check$
BEGIN
    IF NOT has_table_privilege('dashboard_reader', 'bi.h1_dashboard', 'SELECT')
       OR has_table_privilege('dashboard_reader', 'core.event', 'SELECT')
       OR has_table_privilege('dashboard_reader', 'ml.h1_training', 'SELECT')
       OR has_table_privilege('dashboard_reader', 'bi.h1_release', 'INSERT')
       OR NOT has_table_privilege('ml_reader', 'ml.h1_training', 'SELECT')
       OR has_table_privilege('ml_reader', 'core.event', 'SELECT')
       OR has_table_privilege('ml_reader', 'bi.h1_dashboard', 'SELECT') THEN
        RAISE EXCEPTION 'Dashboard and ML permissions are not isolated';
    END IF;
    BEGIN
        INSERT INTO bi.h1_release (analysis_run_id) VALUES ('00000000-0000-0000-0000-000000000001');
        RAISE EXCEPTION USING ERRCODE = 'assert_failure', MESSAGE = 'Publication trigger accepted an empty run';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'H1 release requires%' THEN
            RAISE;
        END IF;
    END;
END
$check$;

INSERT INTO core.load_batch (batch_id, data_revision, source_sha256, sample_rule, n_rows)
VALUES ('00000000-0000-0000-0000-000000000002', 'test', 'test', 'test', 6);
INSERT INTO analytics.analysis_run VALUES ('00000000-0000-0000-0000-000000000001', 0, 3000000, 4000000, 0);
INSERT INTO analytics.run_batch VALUES ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002');
INSERT INTO core.event (batch_id, source_row, uid, item_id, source_time_bin, event_type, is_organic, played_ratio_pct, track_length_seconds)
SELECT '00000000-0000-0000-0000-000000000002', v.id, v.uid, v.item, v.t, 'listen', v.organic, 75, 160
FROM (VALUES (1, 1, 2, 2999995, 1), (2, 2, 1, 2999995, 1), (3, 1, 1, 3000000, 0),
             (4, 1, 3, 3000000, 1), (5, 3, 1, 3000000, 1), (6, 1, 4, 3000005, 1)) AS v(id, uid, item, t, organic);

DO $check$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM ml.h1_training WHERE analysis_run_id = '00000000-0000-0000-0000-000000000001'
          AND source_row = 3 AND target = 1 AND prior_user_starts_30d = 1 AND prior_user_starts_1d = 1
          AND prior_active_bins_7d = 1 AND prior_track_starts_30d = 1 AND prior_track_starts_7d = 1
          AND prior_user_organic_30d = 1 AND seconds_since_user_start = 5
    ) THEN
        RAISE EXCEPTION 'Feature window includes the prediction bin or misses its history';
    END IF;
END
$check$;

ROLLBACK;
