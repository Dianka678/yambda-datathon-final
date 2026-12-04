-- psql -X -v run_id=... -f sql/demo/h1_user_reach.sql
WITH users AS (
    SELECT source, uid, bool_or(is_listen_plus) AS any_plus
    FROM analytics.first_listen f JOIN analytics.analysis_run r USING (analysis_run_id)
    WHERE analysis_run_id = :'run_id' AND is_eligible AND source_time_bin >= cutoff_bin
    GROUP BY source, uid
), counts AS (
    SELECT source, count(*) AS n_users, count(*) FILTER (WHERE any_plus) AS n_users_with_listen_plus
    FROM users GROUP BY source
)
SELECT jsonb_build_object('analysis_run_id', :'run_id', 'period', 'late',
       'sources', jsonb_object_agg(source, jsonb_build_object('n_users', n_users,
                                               'n_users_with_listen_plus', n_users_with_listen_plus)))
FROM counts;
