#!/usr/bin/env python3
import argparse,csv,os,re,subprocess,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--cpu',type=int,default=None);a=p.parse_args()
root=Path(__file__).resolve().parents[1]
if a.cpu is None: a.cpu=2 if 2 in os.sched_getaffinity(0) else min(os.sched_getaffinity(0))
assert a.cpu in os.sched_getaffinity(0),'CPU unavailable'
for alg in ('bt','sp','lu','mg'):
    d=root/'logs/smoke'/f'{alg}_S';d.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy()
    for k in ('GOMP_CPU_AFFINITY','KMP_AFFINITY','KMP_HW_SUBSET'): env.pop(k,None)
    env.update(OMP_NUM_THREADS='1',OMP_THREAD_LIMIT='1',OMP_DYNAMIC='FALSE',OMP_PROC_BIND='close',OMP_PLACES='threads',HPC_ITER_LOG=str(d/'iterations.csv'),HPC_DEADLINE_NS=str(time.monotonic_ns()+180*10**9))
    with (d/'workload.log').open('w') as f:
        r=subprocess.run(['taskset','-c',str(a.cpu),str(root/'bin'/f'{alg}.S.x')],cwd=d,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=190)
    text=(d/'workload.log').read_text(errors='replace')
    assert r.returncode==0 and 'HPC_DEADLINE_REACHED' not in text and re.search(r'verification\s*(?:=\s*)?successful',text,re.I),f'{alg} numerical verification failed: {d}'
    with (d/'iterations.csv').open() as f: rows=list(csv.DictReader(f))
    assert rows and all(int(x['iteration_id'])==i+1 and int(x['end_monotonic_ns'])-int(x['start_monotonic_ns'])==int(x['duration_ns'])>0 and int(x['warmup_flag'])==int(i<3) for i,x in enumerate(rows)),f'{alg} timing log invalid'
    assert all(int(x['end_monotonic_ns'])<=int(y['start_monotonic_ns']) for x,y in zip(rows,rows[1:])),f'{alg} timing overlap'
    print(f'{alg.upper()} Class S: official verification PASS; {len(rows)} timed iterations',flush=True)
