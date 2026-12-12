#!/usr/bin/env python3
"""Read-only per-stream cadence audit. Exclude intervals outside observation prefix."""
import argparse,csv,json,sqlite3,statistics as st,sys
from pathlib import Path
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telemetry import EVENTS,load

def audit(d):
    s=load(d/'summary.json');cell=load(d/'cell.json');lim=s['observation_cutoff_elapsed_ns'];alloc=set(cell['workload_cpus'])
    with sqlite3.connect((d/'profile.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as db:
        session,clock=db.execute('select utcEpochNs,systemClockNs from TARGET_INFO_SESSION_START_TIME').fetchone(); offset=s['start_unix_ns']-session; alt=s['start_monotonic_ns']-clock if clock is not None else None
        if alt is not None and abs(alt-offset)>20_000_000: raise ValueError(f'Clock alignment discrepancy {alt-offset} ns')
        metrics={i:n for i,n in db.execute('select id,name from TARGET_INFO_PERF_METRIC') if n in EVENTS}; comps=dict(db.execute("select componentId,instance from TARGET_INFO_COMPONENT where name='Core'"));streams=defaultdict(list)
        for a,b,c,e,n in db.execute('select start,end,componentId,eventId,count from PERF_EVENT_SOC_OR_CPU_RAW_EVENT where start>=? and end<=? order by start,end',(offset,offset+lim)):
            if c in comps and e in metrics and n is not None and n>=0 and b>a: streams[(comps[c],metrics[e])].append((a-offset,b-offset))
    out=[]
    for cpu in sorted(set(comps.values())|alloc):
        for event in EVENTS:
            pairs=streams.get((cpu,event),[]); cadence=[(b[1]-a[1])/1e6 for a,b in zip(pairs,pairs[1:])]; cadence.sort(); coverage=0;right=0; overlaps=0
            for a,b in pairs:
                if a<right: overlaps+=1
                coverage+=max(0,b-max(a,right));right=max(right,b)
            out.append(dict(id=cell['workload']['id'],cell=d.name,cpu=cpu,allocated=cpu in alloc,event=event,window_s=lim/1e9,samples=len(pairs),hz=len(pairs)*1e9/lim,median_interval_ms=st.median(cadence) if cadence else None,p90_interval_ms=cadence[int(.9*(len(cadence)-1))] if cadence else None,coverage=coverage/lim,overlap_count=overlaps,clock_discrepancy_ns=alt-offset if alt is not None else None))
    return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args();rows=[];errors={}
    for d in sorted(a.out.glob('*/D[0-9][0-9]')):
        if not (d/'acceptance.json').exists() or not load(d/'acceptance.json')['pass']:continue
        try: r=audit(d);rows.extend(r);alloc=[x for x in r if x['allocated']]; print(d.parent.name,d.name,'median_Hz',round(st.median(x['hz'] for x in alloc),2),'min_coverage',round(min(x['coverage'] for x in alloc),3),flush=True)
        except Exception as e: errors[str(d)]=str(e);print('REVIEW',d,e,flush=True)
    if rows:
        with (a.out/'pmu_cadence.csv').open('w',newline='') as f: w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    (a.out/'pmu_audit_errors.json').write_text(json.dumps(errors,indent=2)+'\n'); print('AUDITED STREAMS',len(rows),'ERRORS',len(errors))
if __name__=='__main__':main()
