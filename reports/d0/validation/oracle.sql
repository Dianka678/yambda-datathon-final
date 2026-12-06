-- raw contains all selected early and undated events. No late outcome is loaded.
CREATE TABLE listens AS
SELECT *, CASE flag WHEN 0 THEN 'recommendation' WHEN 1 THEN 'organic' ELSE 'unknown' END AS src,
       CASE WHEN seconds > 0 AND seconds < 120 THEN 'lt120'
            WHEN seconds >= 120 AND seconds < 240 THEN '120_to_lt240'
            WHEN seconds >= 240 THEN 'ge240' ELSE 'zero_or_unknown' END AS seg
FROM raw WHERE kind='listen';
CREATE TABLE copies AS
SELECT uid,item,t,kind,flag,ratio,seconds,src,seg,COUNT(*) AS copies
FROM listens WHERE t>=0 GROUP BY uid,item,t,kind,flag,ratio,seconds;
CREATE TABLE history AS
SELECT uid,item,MIN(CASE WHEN t>=0 THEN t END) AS first_t,
       MAX(t IS NULL OR t<0) AS undated
FROM listens WHERE item>=0 GROUP BY uid,item;
CREATE INDEX copies_idx ON copies(uid,item,t);
CREATE TABLE minima AS
SELECT h.uid,h.item,h.first_t AS t,h.undated,
       COALESCE(SUM(c.copies),0) AS nrows,COUNT(c.copies) AS variants,
       COUNT(DISTINCT c.flag)+MAX(c.flag IS NULL) AS flags,
       COUNT(DISTINCT c.ratio)+MAX(c.ratio IS NULL) AS ratios,
       COUNT(DISTINCT c.seconds)+MAX(c.seconds IS NULL) AS lengths,
       MIN(c.src) AS single_src,MIN(c.ratio) AS ratio,MIN(c.seg) AS seg
FROM history h LEFT JOIN copies c ON (c.uid,c.item,c.t)=(h.uid,h.item,h.first_t)
GROUP BY h.uid,h.item;
CREATE TABLE pairs AS
SELECT *, CASE WHEN t IS NULL THEN 'undated_only'
               WHEN flags>1 THEN 'source_conflict' ELSE single_src END AS src,
       CASE WHEN nrows=1 AND undated=0 AND single_src IN ('organic','recommendation')
                 AND ratio>=0 THEN 1 ELSE 0 END AS eligible
FROM minima;
