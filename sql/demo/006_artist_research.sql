CREATE SCHEMA IF NOT EXISTS research_artist;
REVOKE ALL ON SCHEMA research_artist FROM PUBLIC;

CREATE TABLE IF NOT EXISTS research_artist.events (
    source_row bigint PRIMARY KEY,
    uid bigint,
    item_id bigint,
    source_time_bin bigint,
    event_type text,
    is_organic smallint,
    played_ratio_pct integer,
    track_length_seconds bigint
);

CREATE TABLE IF NOT EXISTS research_artist.item_artist (
    item_id bigint NOT NULL,
    artist_id bigint NOT NULL
);

CREATE TABLE IF NOT EXISTS research_artist.release (
    revision text PRIMARY KEY,
    event_sha256 text NOT NULL,
    artist_sha256 text NOT NULL,
    event_rows bigint NOT NULL CHECK(event_rows > 0),
    catalog_rows bigint NOT NULL CHECK(catalog_rows > 0)
);

CREATE OR REPLACE VIEW research_artist.artist_single AS
SELECT item_id, min(artist_id) AS artist_id
FROM research_artist.item_artist
GROUP BY item_id
HAVING min(artist_id) = max(artist_id);

CREATE OR REPLACE VIEW research_artist.listen_bins AS
SELECT uid, source_time_bin, min(item_id) AS item_id, min(is_organic) AS is_organic,
       count(*) = 1 AS one_start
FROM (
    SELECT DISTINCT uid, source_time_bin, item_id, is_organic
    FROM research_artist.events
    WHERE event_type = 'listen' AND source_time_bin IS NOT NULL AND item_id >= 0
) starts
GROUP BY uid, source_time_bin;
