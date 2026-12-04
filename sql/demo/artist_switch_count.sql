-- Reconcile the PostgreSQL input with the Python study population.
WITH binned AS (
    SELECT b.uid, b.source_time_bin, b.is_organic,
           CASE WHEN b.one_start THEN a.artist_id END AS artist_id
    FROM research_artist.listen_bins b
    LEFT JOIN research_artist.artist_single a ON a.item_id = b.item_id
), previous_start AS (
    SELECT b.*, lag(artist_id) OVER w AS previous_artist,
           lag(source_time_bin) OVER w AS previous_time
    FROM binned b
    WINDOW w AS (PARTITION BY uid ORDER BY source_time_bin)
), switches AS (
    SELECT DISTINCT ON (uid, source_time_bin / 86400) uid, source_time_bin
    FROM previous_start
    WHERE source_time_bin BETWEEN :cutoff AND :last_bin - 86400
      AND source_time_bin - previous_time <= 86400
      AND is_organic = 1 AND artist_id <> previous_artist
    ORDER BY uid, source_time_bin / 86400, source_time_bin
)
SELECT json_build_object('switches', count(*), 'listeners', count(DISTINCT uid)) FROM switches;
