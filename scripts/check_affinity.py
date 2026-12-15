#!/usr/bin/env python3
"""Audit startup affinity and sibling busy time. Does not certify host exclusivity."""
import argparse,csv,json,statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);a=p.parse_args()
def stat(s):
    return {int(x.split()[0][3:]):list(map(int,x.split()[1:9])) for x in s.splitlines() if x.split() and x.split()[0].startswith('cpu') and x.split()[0][3:].isdigit()}
def busy(before,after,cpu):
    d=[y-x for x,y in zip(before[cpu],after[cpu])]; total=sum(d)
    return (total-d[3]-d[4])/total*100 if total>0 else None
rows=[]
for f in sorted(a.out.glob('*/[GD][0-9][0-9]/acceptance.json')):
    if not json.loads(f.read_text())['pass']: continue
    d=f.parent;pin=json.loads((d/'pinning.json').read_text()); bounds=json.loads((d/'cpu_stat_bounds.json').read_text()); before=stat(bounds['before']);after=stat(bounds['after']);cpu=pin['benchmark']['expected'][0];siblings=set(pin['reserved_core_cpus'])-{cpu}
    r={'id':d.parent.name,'cell':d.name,'workload_cpu':cpu,'pin_match':pin['benchmark']['match'],'smt_siblings':','.join(map(str,sorted(siblings))),'workload_cpu_busy_pct':busy(before,after,cpu),'max_sibling_busy_pct':max((x for s in siblings if (x:=busy(before,after,s)) is not None),default=None),'worker_affinity':','.join(map(str,pin['worker_affinity'])),'profiler_requested':','.join(map(str,pin['profiler_requested']))}
    rows.append(r)
if not rows: raise SystemExit('No accepted cells')
with (a.out/'affinity_audit.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
vals=[r['max_sibling_busy_pct'] for r in rows if r['max_sibling_busy_pct'] is not None]
print(f'STARTUP PIN MATCH {sum(r["pin_match"] is True for r in rows)}/{len(rows)}')
if vals: print(f'SMT SIBLING BUSY (whole run, not isolated): median={statistics.median(vals):.2f}% max={max(vals):.2f}%')
print('Saved',a.out/'affinity_audit.csv')
