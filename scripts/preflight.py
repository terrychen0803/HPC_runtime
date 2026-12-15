#!/usr/bin/env python3
"""Read-only environment check; PMU semantic validation occurs in each SQLite export."""
import argparse,json,os,platform,shutil,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hpc_collect import affinity_plan,ROOT
from telemetry import cmdout,topology,dump
p=argparse.ArgumentParser();p.add_argument('--workload-cpu',type=int);p.add_argument('--profiler-affinity',choices=['housekeeping','all'],default='housekeeping');a=p.parse_args()
assert platform.machine()=='x86_64','Reference collector validated on x86_64 only; ARM needs separate port'
assert Path('/sys/fs/cgroup/cgroup.controllers').exists(),'cgroup v2 required'
assert os.geteuid()!=0,'Run as normal user'
for c in ('taskset','systemd-run','sudo','gfortran','git','make','cc'): assert shutil.which(c),f'Missing {c}'
nsys=os.environ.get('NSYS_BIN') or shutil.which('nsys');assert nsys,'Nsight Systems not found'
version=cmdout([nsys,'--version']);assert version.get('returncode')==0,version
helpout=cmdout([nsys,'profile','--cpu-core-events=help']);assert helpout.get('returncode')==0,helpout
report={'affinity':affinity_plan(a),'topology':topology(),'nsys':version,'pmu_event_help':helpout,'lscpu':cmdout(['lscpu']),'memory':cmdout(['free','-h'])}
dump(ROOT/'logs/preflight.json',report)
print(json.dumps(report,indent=2));print('Review PMU IDs 0..6 against reference event names; D SQLite acceptance checks every expected name on each online CPU.')
if '2026.5.1.161' not in version.get('output',''): print('WARNING: Nsight version differs from RTX3090 reference; record separately for comparison.')
print('PREFLIGHT PASS (environment only; no PMU profile performed)')
