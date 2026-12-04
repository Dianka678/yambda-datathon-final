BEGIN;

CREATE SCHEMA IF NOT EXISTS bi;

-- Scope the complete observed history by version and explicitly selected import batches.
CREATE OR REPLACE VIEW analytics.event_identity AS
WITH ranked AS (
    SELECT rb.analysis_run_id, e.batch_id, e.source_row, e.uid, e.item_id, e.source_time_bin,
           e.event_type, e.is_organic, e.played_ratio_pct, e.track_length_seconds,
           count(*) OVER same_event AS raw_copies,
           row_number() OVER (same_event ORDER BY e.batch_id, e.source_row) AS copy_number
    FROM analytics.run_batch AS rb
    JOIN analytics.analysis_run AS r USING (analysis_run_id)
    JOIN core.event AS e USING (batch_id)
    WHERE e.source_time_bin IS NULL
       OR e.source_time_bin BETWEEN r.history_start_bin AND r.last_observed_bin
    WINDOW same_event AS (
        PARTITION BY rb.analysis_run_id, e.uid, e.item_id, e.source_time_bin, e.event_type,
                     e.is_organic, e.played_ratio_pct, e.track_length_seconds
    )
)
SELECT analysis_run_id, batch_id, source_row, uid, item_id, source_time_bin, event_type,
       is_organic, played_ratio_pct, track_length_seconds, raw_copies
FROM ranked
WHERE copy_number = 1;

CREATE OR REPLACE VIEW analytics.listen_clean AS
SELECT analysis_run_id, uid, item_id, source_time_bin,
       CASE is_organic WHEN 0 THEN 'recommendation' WHEN 1 THEN 'organic' END AS source,
       played_ratio_pct, track_length_seconds,
       played_ratio_pct > 50 AS is_listen_plus,
       CASE
           WHEN played_ratio_pct = 0 THEN 'zero'
           WHEN played_ratio_pct <= 5 THEN '1_to_5'
           WHEN played_ratio_pct <= 50 THEN '6_to_50'
           WHEN played_ratio_pct < 100 THEN '51_to_99'
           WHEN played_ratio_pct = 100 THEN 'exact_100'
           ELSE 'above_100'
       END AS playback_segment,
       CASE WHEN track_length_seconds < 120 THEN 'lt120'
            WHEN track_length_seconds < 240 THEN '120_to_lt240'
            ELSE 'ge240' END AS length_segment
FROM analytics.event_identity
WHERE event_type = 'listen'
  AND uid >= 0 AND item_id >= 0 AND source_time_bin >= 0 AND is_organic IN (0, 1)
  AND played_ratio_pct >= 0 AND track_length_seconds > 0;

CREATE OR REPLACE VIEW analytics.reaction_clean AS
SELECT analysis_run_id, uid, item_id, source_time_bin,
       CASE is_organic WHEN 0 THEN 'recommendation' WHEN 1 THEN 'organic' END AS source,
       event_type AS reaction_type
FROM analytics.event_identity
WHERE event_type IN ('like', 'unlike', 'dislike', 'undislike')
  AND uid >= 0 AND item_id >= 0 AND source_time_bin >= 0 AND is_organic IN (0, 1);

-- One row per track in a user's time bin, including ambiguous or undated history.
CREATE OR REPLACE VIEW analytics.listen_bin AS
SELECT analysis_run_id, uid, item_id, source_time_bin,
       count(*) AS distinct_events, sum(raw_copies)::bigint AS raw_events,
       min(is_organic) AS is_organic,
       min(played_ratio_pct) AS played_ratio_pct,
       min(track_length_seconds) AS track_length_seconds,
       min(batch_id::text)::uuid AS batch_id, min(source_row) AS source_row
FROM analytics.event_identity
WHERE event_type = 'listen' AND uid >= 0 AND item_id >= 0
GROUP BY analysis_run_id, uid, item_id, source_time_bin;

CREATE OR REPLACE VIEW analytics.first_listen AS
WITH chronologies AS (
    SELECT *,
           row_number() OVER (pair ORDER BY source_time_bin NULLS LAST) AS time_rank,
           lead(source_time_bin) OVER (pair ORDER BY source_time_bin NULLS LAST) AS next_listen_bin,
           bool_or(source_time_bin IS NULL) OVER pair AS has_undated
    FROM analytics.listen_bin
    WINDOW pair AS (PARTITION BY analysis_run_id, uid, item_id)
),
first_events AS (
    SELECT *,
           CASE
               WHEN has_undated THEN 'undated_history'
               WHEN distinct_events > 1 THEN 'conflicting_first_bin'
               WHEN is_organic IS NULL OR is_organic NOT IN (0, 1) THEN 'unknown_source'
               WHEN played_ratio_pct IS NULL OR played_ratio_pct < 0 THEN 'invalid_ratio'
           END AS exclusion_after_dedup
    FROM chronologies
    WHERE time_rank = 1
)
SELECT analysis_run_id, uid, item_id, source_time_bin,
       CASE WHEN distinct_events = 1
            THEN CASE is_organic WHEN 0 THEN 'recommendation' WHEN 1 THEN 'organic' END
       END AS source,
       CASE WHEN distinct_events = 1 THEN played_ratio_pct END AS played_ratio_pct,
       CASE WHEN distinct_events = 1 THEN track_length_seconds END AS track_length_seconds,
       exclusion_after_dedup IS NULL AND raw_events = 1 AS is_eligible,
       CASE WHEN has_undated THEN 'undated_history'
            WHEN raw_events > 1 THEN 'tied_first_bin'
            ELSE exclusion_after_dedup END AS exclusion_reason,
       CASE WHEN exclusion_after_dedup IS NULL AND raw_events = 1
            THEN played_ratio_pct > 50 END AS is_listen_plus,
       CASE WHEN distinct_events = 1 AND NOT has_undated THEN batch_id END AS batch_id,
       CASE WHEN distinct_events = 1 AND NOT has_undated THEN source_row END AS source_row,
       raw_events AS n_raw_first_bin, distinct_events AS n_distinct_first_bin,
       exclusion_after_dedup IS NULL AS is_eligible_after_dedup,
       exclusion_after_dedup, next_listen_bin
FROM first_events;

-- H1. Retain the frozen R1 strict tie rule for direct comparison with R2.
CREATE OR REPLACE VIEW analytics.listen_plus_by_user AS
SELECT f.analysis_run_id,
       CASE WHEN f.source_time_bin < r.cutoff_bin THEN 'early' ELSE 'late' END AS period_key,
       f.uid, f.source, count(*) AS n_events,
       count(*) FILTER (WHERE f.is_listen_plus) AS n_listen_plus
FROM analytics.first_listen AS f
JOIN analytics.analysis_run AS r USING (analysis_run_id)
WHERE f.is_eligible
GROUP BY f.analysis_run_id, period_key, f.uid, f.source;

CREATE OR REPLACE VIEW analytics.listen_plus_by_source AS
SELECT analysis_run_id, period_key, source,
       sum(n_events)::bigint AS n_events, sum(n_listen_plus)::bigint AS n_listen_plus,
       count(*) AS n_users
FROM analytics.listen_plus_by_user
GROUP BY analysis_run_id, period_key, source;

CREATE OR REPLACE VIEW analytics.listen_plus_paired AS
WITH rates AS (
    SELECT analysis_run_id, period_key, uid, source, n_listen_plus::numeric / n_events AS share
    FROM analytics.listen_plus_by_user
),
user_gaps AS (
    SELECT analysis_run_id, period_key, uid, count(*) = 2 AS paired,
           max(share) FILTER (WHERE source = 'recommendation')
           - max(share) FILTER (WHERE source = 'organic') AS gap
    FROM rates
    GROUP BY analysis_run_id, period_key, uid
)
SELECT analysis_run_id, period_key, count(*) AS n_users_union,
       count(*) FILTER (WHERE paired) AS n_paired_users,
       100 * avg(gap) AS mean_diff_pp
FROM user_gaps
GROUP BY analysis_run_id, period_key;

-- H2. One historical observation per user, track and bin. Exclude the whole current bin.
CREATE OR REPLACE VIEW analytics.user_listen_history_30d AS
WITH counts AS (
    SELECT analysis_run_id, uid, source_time_bin, count(*) AS n_tracks_in_bin
    FROM analytics.listen_bin
    WHERE source_time_bin >= 0
    GROUP BY analysis_run_id, uid, source_time_bin
),
history AS (
    SELECT analysis_run_id, uid, source_time_bin,
           coalesce(sum(n_tracks_in_bin) OVER (
               user_bins RANGE BETWEEN 2592000 PRECEDING AND 1 PRECEDING
           ), 0)::bigint AS prior_listens_30d,
           source_time_bin - lag(source_time_bin) OVER user_bins AS bins_since_previous_listen
    FROM counts
    WINDOW user_bins AS (PARTITION BY analysis_run_id, uid ORDER BY source_time_bin)
)
SELECT h.*, h.source_time_bin >= r.history_start_bin + 2592000 AS has_full_history_30d,
       h.bins_since_previous_listen AS seconds_since_previous_listen
FROM history AS h
JOIN analytics.analysis_run AS r USING (analysis_run_id);

CREATE OR REPLACE VIEW analytics.activity_by_user AS
SELECT f.analysis_run_id, f.uid, f.source,
       CASE WHEN h.prior_listens_30d < 30 THEN 'low' ELSE 'high' END AS activity_group,
       count(*) AS n_events, count(*) FILTER (WHERE f.is_listen_plus) AS n_listen_plus
FROM analytics.first_listen AS f
JOIN analytics.analysis_run AS r USING (analysis_run_id)
JOIN analytics.user_listen_history_30d AS h USING (analysis_run_id, uid, source_time_bin)
WHERE f.is_eligible AND f.source_time_bin >= r.cutoff_bin AND h.has_full_history_30d
GROUP BY f.analysis_run_id, f.uid, f.source, activity_group;

CREATE OR REPLACE VIEW analytics.activity_by_source AS
SELECT analysis_run_id, source, activity_group,
       sum(n_events)::bigint AS n_events, sum(n_listen_plus)::bigint AS n_listen_plus,
       count(*) AS n_users
FROM analytics.activity_by_user
GROUP BY analysis_run_id, source, activity_group;

CREATE OR REPLACE VIEW analytics.activity_gap AS
WITH rates AS (
    SELECT analysis_run_id, uid, source, activity_group,
           sum(n_listen_plus)::numeric / sum(n_events) AS share
    FROM analytics.activity_by_user
    GROUP BY GROUPING SETS (
        (analysis_run_id, uid, source, activity_group),
        (analysis_run_id, source, activity_group)
    )
),
gaps AS (
    SELECT analysis_run_id, uid,
           100 * (max(share) FILTER (WHERE source = 'recommendation' AND activity_group = 'low')
                - max(share) FILTER (WHERE source = 'organic' AND activity_group = 'low')) AS low_gap_pp,
           100 * (max(share) FILTER (WHERE source = 'recommendation' AND activity_group = 'high')
                - max(share) FILTER (WHERE source = 'organic' AND activity_group = 'high')) AS high_gap_pp
    FROM rates
    GROUP BY analysis_run_id, uid
)
SELECT analysis_run_id,
       max(low_gap_pp) FILTER (WHERE uid IS NULL) AS low_gap_pp,
       max(high_gap_pp) FILTER (WHERE uid IS NULL) AS high_gap_pp,
       max(high_gap_pp - low_gap_pp) FILTER (WHERE uid IS NULL) AS contrast_pp,
       count(high_gap_pp - low_gap_pp) FILTER (WHERE uid IS NOT NULL) AS n_matched_users,
       avg(high_gap_pp - low_gap_pp) FILTER (WHERE uid IS NOT NULL) AS matched_contrast_pp
FROM gaps
GROUP BY analysis_run_id;

-- H3. Put the future outcome in a separate research relation.
CREATE OR REPLACE VIEW analytics.track_return_7d AS
SELECT f.analysis_run_id, f.uid, f.item_id, f.source, f.source_time_bin,
       CASE WHEN f.track_length_seconds < 120 THEN 'lt120'
            WHEN f.track_length_seconds < 240 THEN '120_to_lt240'
            ELSE 'ge240' END AS length_segment,
       CASE WHEN f.played_ratio_pct = 100 THEN 'exact_100' ELSE 'above_100' END AS playback_group,
       coalesce(f.next_listen_bin <= f.source_time_bin + 604800, false) AS returned_7d,
       f.is_eligible AS eligible_under_strict_policy
FROM analytics.first_listen AS f
JOIN analytics.analysis_run AS r USING (analysis_run_id)
WHERE f.is_eligible_after_dedup AND f.track_length_seconds > 0 AND f.played_ratio_pct >= 100
  AND f.source_time_bin BETWEEN r.cutoff_bin AND r.last_observed_bin - 604800;

CREATE OR REPLACE VIEW analytics.return_by_user AS
SELECT analysis_run_id, uid, source, length_segment, playback_group,
       count(*) AS n_pairs, count(*) FILTER (WHERE returned_7d) AS n_returns,
       count(*) FILTER (WHERE eligible_under_strict_policy) AS n_strict_pairs,
       count(*) FILTER (WHERE returned_7d AND eligible_under_strict_policy) AS n_strict_returns
FROM analytics.track_return_7d
GROUP BY analysis_run_id, uid, source, length_segment, playback_group;

CREATE OR REPLACE VIEW analytics.return_by_stratum AS
SELECT analysis_run_id, source, length_segment, playback_group,
       sum(n_pairs)::bigint AS n_pairs, sum(n_returns)::bigint AS n_returns,
       sum(n_strict_pairs)::bigint AS n_strict_pairs, sum(n_strict_returns)::bigint AS n_strict_returns,
       count(*) AS n_users
FROM analytics.return_by_user
GROUP BY analysis_run_id, source, length_segment, playback_group;

CREATE OR REPLACE VIEW analytics.return_gap AS
WITH rates AS (
    SELECT analysis_run_id, source, length_segment,
           coalesce(max(n_pairs) FILTER (WHERE playback_group = 'above_100'), 0) AS exposed_n,
           max(n_returns::numeric / nullif(n_pairs, 0)) FILTER (WHERE playback_group = 'above_100')
           - max(n_returns::numeric / nullif(n_pairs, 0)) FILTER (WHERE playback_group = 'exact_100') AS gap,
           coalesce(max(n_strict_pairs) FILTER (WHERE playback_group = 'above_100'), 0) AS strict_exposed_n,
           max(n_strict_returns::numeric / nullif(n_strict_pairs, 0)) FILTER (WHERE playback_group = 'above_100')
           - max(n_strict_returns::numeric / nullif(n_strict_pairs, 0)) FILTER (WHERE playback_group = 'exact_100') AS strict_gap
    FROM analytics.return_by_stratum
    GROUP BY analysis_run_id, source, length_segment
)
SELECT analysis_run_id, sum(exposed_n)::bigint AS n_above_100,
       CASE WHEN count(*) FILTER (WHERE exposed_n > 0 AND gap IS NULL) = 0
            THEN 100 * sum(exposed_n * gap) / nullif(sum(exposed_n), 0)
       END AS standardized_gap_pp,
       CASE WHEN count(*) FILTER (WHERE strict_exposed_n > 0 AND strict_gap IS NULL) = 0
            THEN 100 * sum(strict_exposed_n * strict_gap) / nullif(sum(strict_exposed_n), 0)
       END AS strict_standardized_gap_pp
FROM rates
GROUP BY analysis_run_id;

-- Weekly totals use one row per event. Combining the branches cannot multiply events.
CREATE OR REPLACE VIEW bi.track_week_kpi AS
WITH clean_events AS (
    SELECT analysis_run_id, item_id, source, source_time_bin, 'listen' AS event_kind,
           is_listen_plus, playback_segment
    FROM analytics.listen_clean
    UNION ALL
    SELECT analysis_run_id, item_id, source, source_time_bin, reaction_type, NULL, NULL
    FROM analytics.reaction_clean
),
events_by_week AS (
    SELECT e.*, floor((e.source_time_bin - r.week_anchor)::numeric / 604800)::bigint AS week_key
    FROM clean_events AS e
    JOIN analytics.analysis_run AS r USING (analysis_run_id)
),
counters AS (
    SELECT analysis_run_id, item_id, source, week_key,
           count(*) FILTER (WHERE event_kind = 'listen') AS n_listens,
           count(*) FILTER (WHERE is_listen_plus) AS n_listen_plus,
           count(*) FILTER (WHERE playback_segment = 'zero') AS n_played_zero,
           count(*) FILTER (WHERE playback_segment = 'exact_100') AS n_played_exact_100,
           count(*) FILTER (WHERE playback_segment = 'above_100') AS n_played_above_100,
           count(*) FILTER (WHERE event_kind = 'like') AS n_like_events,
           count(*) FILTER (WHERE event_kind = 'unlike') AS n_unlike_events,
           count(*) FILTER (WHERE event_kind = 'dislike') AS n_dislike_events,
           count(*) FILTER (WHERE event_kind = 'undislike') AS n_undislike_events
    FROM events_by_week
    GROUP BY analysis_run_id, item_id, source, week_key
)
SELECT c.*, c.n_like_events - c.n_unlike_events AS like_event_balance,
       r.week_anchor + c.week_key * 604800 AS week_start_bin,
       r.week_anchor + (c.week_key + 1) * 604800 AS week_end_bin_exclusive,
       r.week_anchor + c.week_key * 604800 < r.history_start_bin
       OR r.week_anchor + (c.week_key + 1) * 604800 > r.last_observed_bin + 5 AS is_partial_week
FROM counters AS c
JOIN analytics.analysis_run AS r USING (analysis_run_id);

COMMIT;
