"""Black-box audit of D0. Requires PyArrow 22 and Python 3.11+."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
COLUMNS = ['uid', 'item_id', 'timestamp', 'event_type', 'is_organic',
           'played_ratio_pct', 'track_length_seconds']
REV = 'eb2b2586d41846153dfb8d0fd7f63e9509fb5b21'
DIGEST = 'b92f6c97277a554c8a7d6cfea900eca51639fd53a3e6c4fa58b82e35fd35804d'
REC, ORG = 'recommendation', 'organic'
SOURCES = [REC, ORG, 'unknown', 'source_conflict', 'undated_only', 'all']
SEGMENTS = ['lt120', '120_to_lt240', 'ge240', 'zero_or_unknown']
KEYS = {'summary': ['source'], 'time_windows': ['start_inclusive', 'end_exclusive', 'source'],
        'length_segments': ['source', 'length_segment'], 'exclusions': ['scope', 'source', 'metric']}
TABLES = list(KEYS)
checks = []


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check(run, key, expected, actual):
    equal = expected == actual
    if isinstance(expected, float) and isinstance(actual, (float, int)):
        equal = math.isclose(expected, actual, rel_tol=1e-12, abs_tol=1e-10)
    checks.append((run, key, expected, actual, 'PASS' if equal else 'FAIL'))


def decode(value):
    if value == '':
        return None
    for parse in (int, float):
        try:
            return parse(value)
        except ValueError:
            pass
    return value


def outputs(folder, run):
    tables = {}
    for table, keys in KEYS.items():
        with (folder / (table + '.csv')).open() as stream:
            rows = list(csv.DictReader(stream))
        keyed = {tuple(decode(row[k]) for k in keys): {k: decode(v) for k, v in row.items()} for row in rows}
        check(run, table + '/unique_keys', len(rows), len(keyed))
        tables[table] = keyed
    return tables


def fixture(path, reverse):
    with (HERE / 'fixture.csv').open() as stream:
        rows = [{k: (r[k] if k == 'event_type' else int(r[k])) if r[k] else None
                 for k in COLUMNS} for r in csv.DictReader(stream)]
    pq.write_table(pa.Table.from_pylist(rows[::-1] if reverse else rows), path, row_group_size=3)


def manual(run, tables, cohort):
    # Hand tally from labelled fixture; frozen before running either implementation.
    for src, counts in {REC:(8,5,2,3,2,2), ORG:(12,6,2,4,2,2),
                        'unknown':(2,2,2,0,0,0), 'source_conflict':(0,1,1,0,0,0),
                        'undated_only':(0,1,1,0,0,0), 'all':(22,15,8,7,4,3)}.items():
        for name, n in zip(['listen_rows','candidate_pairs','excluded_pairs','N','L','eligible_users'], counts):
            check(run, f'hand/summary/{src}/{name}', n, tables['summary'].get((src,), {}).get(name,'MISSING'))
    for k, n in {'sampled_rows':29, 'early_sampled_rows':24,'late_sampled_rows':3,
                 'sampled_users':4,'early_sampled_users':3,'sampled_undated_listen_rows':2,
                 'early_invalid_uid_rows':1,'early_invalid_item_rows':1,'early_unknown_event_type_rows':1}.items():
        check(run, 'hand/cohort/'+k, n, cohort.get(k,'MISSING'))
    totals = {'duplicate_extra_rows':2, 'ratio_above_100_rows':1, 'ratio_missing_rows':1,
              'source_invalid_rows':1,'source_missing_rows':1,'length_zero_rows':1,'length_missing_rows':3,
              'paired_users':1, 'union_users':3,'paired_mean_diff_pp':-50.0,'event_diff_pp':100/6}
    for k, n in totals.items():
        check(run, 'hand/all/'+k, n, tables['summary'].get(('all',), {}).get(k,'MISSING'))
    for metric, n in {'exact_only_tie':1,'nonidentical_tie':2,'source_conflict':1,'ratio_conflict':1,
                      'undated_history':1,'first_missing_ratio':1,'first_unknown_source':2}.items():
        row = tables['exclusions'].get(('dated_first_pairs','all',metric), {})
        check(run, 'hand/reason/'+metric, (n,14), (row.get('numerator'),row.get('denominator')))
    for lo, hi, n, l in [(0,10,2,0),(10,20,3,2),(20,30,2,2)]:
        row = tables['time_windows'].get((lo,hi,'all'), {})
        check(run, f'hand/window/{lo}/{hi}', (n,l), (row.get('N'),row.get('L')))


def load_cohort(path, cutoff, db):
    data = ds.dataset(path, format='parquet')
    if set(data.schema.names) != set(COLUMNS):
        raise ValueError('Oracle expects the seven declared source fields for exact duplicate checks.')
    users = set()
    for batch in data.to_batches(columns=['uid']):
        users.update(u for u in pc.unique(batch.column(0)).to_pylist() if u is not None and u>=0)
    cohort = sorted(u for u in users if int(hashlib.sha256(str(u).encode('ascii')).hexdigest(),16)%100==0)
    chosen = ds.field('uid').isin(pa.array(cohort, type=data.schema.field('uid').type))
    t = ds.field('timestamp')
    early = (t>=0) & (t<cutoff)
    valid_uid = (ds.field('uid')>=0) & ds.field('uid').is_valid()
    counts = dict(users=len(users), sampled_users=len(cohort), sampled_rows=data.count_rows(filter=chosen),
                  late_sampled_rows=data.count_rows(filter=chosen & (t>=cutoff)),
                  early_invalid_uid_rows=data.count_rows(filter=early & ~valid_uid))
    db.execute('CREATE TABLE raw(uid,item,t,kind,flag,ratio,seconds)')
    for batch in data.to_batches(columns=COLUMNS, filter=chosen & ((t<cutoff) | t.is_null())):
        db.executemany('INSERT INTO raw VALUES (?,?,?,?,?,?,?)', zip(*(c.to_pylist() for c in batch.columns)))
    counts.update(db.execute("""SELECT COUNT(*) early_sampled_rows, COUNT(DISTINCT uid) early_sampled_users,
        COUNT(*) FILTER (WHERE item IS NULL OR item<0) early_invalid_item_rows,
        COUNT(*) FILTER (WHERE kind IS NULL OR kind NOT IN ('listen','like','dislike','unlike','undislike'))
        early_unknown_event_type_rows FROM raw WHERE t>=0""").fetchone())
    counts['sampled_undated_listen_rows'] = db.execute(
        "SELECT COUNT(*) FROM raw WHERE (t IS NULL OR t<0) AND kind='listen'").fetchone()[0]
    db.executescript((HERE / 'oracle.sql').read_text())
    return counts


def proportion(a,b):
    return a/b if b else None


def compare(run, tables, table, key, metrics):
    row = tables[table].get(key, {})
    for k, n in metrics.items():
        check(run, '/'.join(map(str,(table,*key,k))), n, row.get(k,'MISSING'))


def audit_slice(db, run, tables, table, key, src, lo=None, hi=None, segment=None):
    # Each query evaluates the requested grain directly, including distinct-user reach.
    filters, params = [], []
    if src != 'all':
        filters.append('src=?')
        params.append(src)
    if lo is not None:
        filters.append('t>=? AND t<?')
        params.extend([lo,hi])
    if segment is not None:
        filters.append('seg=?')
        params.append(segment)
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    def one(query):
        return dict(db.execute(query+where,params).fetchone())
    ev = one("""SELECT TOTAL(copies) listen_rows, TOTAL(copies) FILTER (WHERE ratio>=0) ratio_known_rows,
        TOTAL(copies) FILTER (WHERE ratio IS NULL) ratio_missing_rows,
        TOTAL(copies) FILTER (WHERE ratio>100) ratio_above_100_rows,
        TOTAL(copies) FILTER (WHERE seconds=0) length_zero_rows,
        TOTAL(copies) FILTER (WHERE seconds IS NULL) length_missing_rows,
        TOTAL(copies) FILTER (WHERE flag IS NULL) source_missing_rows,
        TOTAL(copies) FILTER (WHERE flag NOT IN (0,1)) source_invalid_rows,
        TOTAL(copies-1) duplicate_extra_rows, TOTAL(copies) FILTER (WHERE item IS NULL OR item<0) invalid_item_rows
        FROM copies""")
    pairs = one("""SELECT COUNT(*) candidate_pairs, COUNT(t) first_pairs, COUNT(*)-COUNT(t) undated_only_pairs,
        COUNT(*) FILTER (WHERE nrows>1) tied_first_pairs, COUNT(*) FILTER (WHERE eligible=0) excluded_pairs,
        COUNT(*) FILTER (WHERE eligible=1) N, COUNT(*) FILTER (WHERE eligible=1 AND ratio>50) L,
        COUNT(DISTINCT uid) FILTER (WHERE eligible=1) eligible_users FROM pairs""")
    metrics = {**ev, **pairs, 'L_over_N':proportion(pairs['L'],pairs['N']),
               'excluded_over_candidates':proportion(pairs['excluded_pairs'],pairs['candidate_pairs'])}
    if src=='all':
        per_user = db.execute("""SELECT uid,
            AVG(CASE WHEN eligible=1 AND src='recommendation' THEN ratio>50 END) pr,
            AVG(CASE WHEN eligible=1 AND src='organic' THEN ratio>50 END) po FROM pairs"""
            +where+' GROUP BY uid HAVING pr IS NOT NULL AND po IS NOT NULL',params).fetchall()
        metrics.update(union_users=pairs['eligible_users'], paired_users=len(per_user),
                       paired_mean_diff_pp=proportion(sum(100*(r['pr']-r['po']) for r in per_user),len(per_user)))
        rates = one("""SELECT AVG(CASE WHEN src='recommendation' AND eligible THEN ratio>50 END) pr,
            AVG(CASE WHEN src='organic' AND eligible THEN ratio>50 END) po FROM pairs""")
        metrics['event_diff_pp'] = None if None in rates.values() else 100*(rates['pr']-rates['po'])
    if table=='time_windows':
        fields = ['N','L','L_over_N','eligible_users','listen_rows','first_pairs','undated_only_pairs',
                  'excluded_pairs','tied_first_pairs']
        if src=='all':
            fields.extend(['union_users','paired_users','paired_mean_diff_pp','event_diff_pp','event_rows'])
            metrics['event_rows'] = db.execute('SELECT COUNT(*) FROM raw WHERE t>=? AND t<?',(lo,hi)).fetchone()[0]
    elif table=='length_segments':
        fields = ['N','L','L_over_N','eligible_users','listen_rows','length_missing_rows','length_zero_rows',
                  'ratio_missing_rows','ratio_missing_over_listen_rows','length_missing_over_listen_rows']
        for field in ['ratio_missing','length_missing']:
            metrics[field+'_over_listen_rows'] = proportion(ev[field+'_rows'],ev['listen_rows'])
    else:
        fields = metrics.keys()
    compare(run,tables,table,key,{k:metrics[k] for k in fields})
    if table!='summary':
        return
    def reason(scope, name, n, base, d):
        compare(run,tables,'exclusions',(scope,src,name),
                dict(numerator=n, denominator=d, denominator_metric=base, share=proportion(n,d),
                     unit='rows' if scope=='early_listen' else 'pairs'))
    if src in [REC,ORG,'unknown']:
        for name, n in ev.items():
            if name=='listen_rows':
                continue
            base = 'ratio_known_rows' if name=='ratio_above_100_rows' else 'listen_rows'
            reason('early_listen',name,n,base,ev[base])
    if src=='all':
        reason('early_listen','unknown_source',ev['source_invalid_rows']+ev['source_missing_rows'],
               'listen_rows',ev['listen_rows'])
    rules = {'exact_only_tie':'nrows>1 AND variants=1', 'nonidentical_tie':'variants>1',
             'source_conflict':'flags>1','ratio_conflict':'ratios>1','other_conflict':'lengths>1',
             'undated_history':'undated=1','first_missing_ratio':'nrows=1 AND ratio IS NULL',
             'first_unknown_source':"nrows=1 AND src='unknown'",'first_invalid_ratio':'nrows=1 AND ratio<0',
             'excluded_pairs':'eligible=0'}
    flags = one('SELECT '+','.join(f'COUNT(*) FILTER (WHERE t IS NOT NULL AND {rule}) AS {name}'
                                   for name,rule in rules.items())+' FROM pairs')
    for name, n in flags.items():
        reason('dated_first_pairs',name,n,'first_pairs',pairs['first_pairs'])
    for name in ['undated_only_pairs','excluded_pairs']:
        reason('candidate_pairs',name,pairs[name],'candidate_pairs',pairs['candidate_pairs'])


def examine(run, path, cutoff, edges, output, is_fixture):
    tables = outputs(output,run)
    manifest = json.loads((output/'manifest.json').read_text())
    counts = manifest['cohort_counts']
    if is_fixture:
        manual(run,tables,counts)
    with sqlite3.connect(':memory:') as db:
        db.row_factory = sqlite3.Row
        independent_counts = load_cohort(path,cutoff,db)
        for name, n in independent_counts.items():
            check(run,'cohort/'+name,n,counts.get(name,'MISSING'))
        for src in SOURCES:
            audit_slice(db,run,tables,'summary',(src,),src)
        window_keys = [(lo,hi,src) for lo,hi in zip(edges,edges[1:]) for src in SOURCES if src!='undated_only']
        segment_keys = [(s,g) for s in (REC,ORG,'unknown') for g in SEGMENTS]
        for table, keys in [('summary',[(s,) for s in SOURCES]),('time_windows',window_keys),
                            ('length_segments',segment_keys)]:
            check(run,table+'/expected_keys',sorted(keys),sorted(tables[table]))
        for lo,hi,src in window_keys:
            audit_slice(db,run,tables,'time_windows',(lo,hi,src),src,lo,hi)
        for src,seg in segment_keys:
            audit_slice(db,run,tables,'length_segments',(src,seg),src,segment=seg)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--implementation', type=Path, required=True)
    parser.add_argument('--real', type=Path, help='Pinned multi_event.parquet')
    parser.add_argument('--reference', type=Path, help='Published reports/d0 directory')
    parser.add_argument('--results', type=Path, required=True)
    args = parser.parse_args()
    if args.reference and not args.real:
        parser.error('--reference requires --real')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        runs = ['fixture','fixture_reversed'] + (['yambda'] if args.real else [])
        for run in runs:
            synthetic = run!='yambda'
            path = root/(run+'.parquet') if synthetic else args.real
            if synthetic:
                fixture(path,run=='fixture_reversed')
            fingerprint = digest(path)
            if not synthetic and fingerprint!=DIGEST:
                raise ValueError('Input differs from the pinned Yambda file')
            cutoff = 30 if synthetic else 22100000
            edges = [0,cutoff//3,cutoff*2//3,cutoff]
            output = root/run
            cmd = [sys.executable,str(args.implementation),'--input',str(path),'--revision',
                   '0'*40 if synthetic else REV,'--expected-sha256',fingerprint,'--cutoff',str(cutoff),
                   '--cohort','1','--batch-size', {'fixture':'2','fixture_reversed':'7','yambda':'65536'}[run],
                   '--output',str(output)]
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            examine(run,path,cutoff,edges,output,synthetic)
            if run=='fixture_reversed' or (not synthetic and args.reference):
                ref = root/'fixture' if synthetic else args.reference
                for name in TABLES:
                    filename = name+'.csv'
                    check(run,'byte_sha256/'+filename,digest(ref/filename),digest(output/filename))
    with args.results.open('w',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['run','check','expected','actual','status'])
        writer.writerows(checks)
    for run in runs:
        group = [row for row in checks if row[0]==run]
        failures = [r for r in group if r[-1]=='FAIL']
        print(f'{run}: {len(group)-len(failures)} PASS, {len(failures)} FAIL')
        for failure in failures[:20]:
            print(failure)
    return int(any(r[-1]=='FAIL' for r in checks))


if __name__=='__main__':
    sys.exit(main())
