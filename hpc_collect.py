#!/usr/bin/env python3
"""CPU HPC pilot: time-bounded, no quota, pinned workload, same-host G/D."""
import argparse,csv,json,os,platform,random,resource,shutil,signal,statistics as st,subprocess,sys,time
from pathlib import Path
from telemetry import dump,load,sha,cginfo,node_extra,inspect_db,netdata,topology,proc_sample,cmdout
ROOT=Path(__file__).resolve().parent
MANIFEST=ROOT/'configs/workloads.json'

def configs(): return load(MANIFEST)['workloads']
def cpus_for(n):
    first=[]; rest=[]; seen=set()
    for x in topology():
        key=(x['physical_package_id'],x['core_id'])
        (rest if key in seen else first).append(x['cpu']);seen.add(key)
    cpus=(first+rest)[:n]
    if len(cpus)!=n or (n<=8 and len(first)<n): raise RuntimeError('Insufficient CPU topology')
    return cpus

def binary(w): return ROOT/'bin'/('bt.'+w['size']+'.x' if w['algorithm']=='npb_bt' else 'hpc')
def select(a):
    rows=configs(); selected=[w for w in rows if not a.only or w['id'] in a.only]
    if a.only and set(a.only)!={w['id'] for w in selected}: raise ValueError('Unknown workload ID')
    return selected

def timing_rows(p):
    with p.open() as f: rows=[{k:int(v) for k,v in x.items()} for x in csv.DictReader(f)]
    assert rows and all(x['iteration_id']==i+1 and x['end_monotonic_ns']-x['start_monotonic_ns']==x['duration_ns']>0 and x['warmup_flag']==int(i<3) for i,x in enumerate(rows)), 'Invalid iteration log'
    assert all(a['end_monotonic_ns']<=b['start_monotonic_ns'] for a,b in zip(rows,rows[1:])), 'Overlapping iteration log'
    return rows

def worker(a):
    d=a.out; cell=load(d/'cell.json');w=cell['workload'];cpus=cell['workload_cpus'];mode=cell['mode'];sec=cell['seconds']
    if not set(cpus)<=os.sched_getaffinity(0): raise RuntimeError('CPU affinity unavailable')
    if not cell.get('calibration'):
        assert cginfo()['cpu.max'].split()[0]=='max', 'Unexpected CPU quota'
    env=os.environ.copy(); env.update(OMP_NUM_THREADS=str(w['threads']),OMP_DYNAMIC='FALSE',OMP_PROC_BIND='close',OMP_PLACES='threads',HPC_ITER_LOG=str(d/'iterations.csv'))
    # Avoid inherited GNU/Intel affinity controls overriding explicit taskset/OpenMP policy.
    for key in ('GOMP_CPU_AFFINITY','KMP_AFFINITY','KMP_HW_SUBSET','OMP_THREAD_LIMIT'): env.pop(key,None)
    cmd=['taskset','-c',','.join(map(str,cpus)),str(binary(w))]
    if w['algorithm']!='npb_bt': cmd += [w['algorithm'],str(w['size']),'1000000']
    t0=time.monotonic_ns();utc=time.time_ns();deadline=t0+int(sec*1e9);env['HPC_DEADLINE_NS']=str(deadline)
    dump(d/'launch_info.json',{'command':cmd,'omp':{k:env[k] for k in ('OMP_NUM_THREADS','OMP_DYNAMIC','OMP_PROC_BIND','OMP_PLACES')},'deadline_monotonic_ns':deadline,'start_monotonic_ns':t0,'start_unix_ns':utc,'cgroup':cginfo()})
    rows=0;node_rows=0;killed=False
    with (d/'workload.log').open('w') as log:
        p=subprocess.Popen(cmd,cwd=d,env=env,stdout=log,stderr=subprocess.STDOUT)
        if mode=='D':
            with (d/'process_metrics.csv').open('w',newline='') as f,(d/'node_metrics.jsonl').open('w') as nf:
                wr=csv.writer(f);wr.writerow(['unix_ns','elapsed_ns','utime_ticks','stime_ticks','minor_faults','major_faults','threads','rss_bytes','vmhwm_bytes','main_thread_voluntary_ctxsw','main_thread_involuntary_ctxsw']);next_node=0
                while p.poll() is None:
                    now=time.monotonic_ns();el=now-t0;u=time.time_ns()
                    if now>deadline+180*10**9: p.kill();killed=True;break
                    s=proc_sample(p.pid)
                    if s is not None: wr.writerow([u,el,*s]);rows+=1
                    if now>=next_node: nf.write(json.dumps({'unix_ns':u,'elapsed_ns':el,'cgroup':cginfo(),'node':node_extra()})+'\n');node_rows+=1;next_node=now+10**9
                    time.sleep(.1)
                rc=p.wait()
        else:
            try: rc=p.wait(timeout=sec+180)
            except subprocess.TimeoutExpired: p.kill();rc=p.wait();killed=True
    end=time.monotonic_ns();u1=time.time_ns();ru=resource.getrusage(resource.RUSAGE_CHILDREN)
    try: its=timing_rows(d/'iterations.csv')
    except Exception as e: its=[];print('ITERATION LOG ERROR',e,flush=True)
    valid=[x for x in its if not x['warmup_flag'] and x['start_monotonic_ns']>=t0 and x['end_monotonic_ns']<=deadline]
    vals=[x['duration_ns']/1e9 for x in valid]
    # NPB may stop at a complete iteration before native benchmark verification.
    text=(d/'workload.log').read_text(errors='replace'); partial='HPC_DEADLINE_REACHED' in text
    if w['algorithm']=='npb_bt':
        import re
        verified=bool(re.search(r'verification\s*(?:=\s*)?successful',text,re.I))
        numerical_ok=partial or verified
        numerical_status='bounded_no_official_verification' if partial else ('official_verified' if verified else 'verification_missing_or_failed')
    else: numerical_ok='HPC_CHECK' in text and f'HPC_THREADS {w["threads"]}' in text; numerical_status='finite_or_bounded_sanity_only'
    ok=rc==0 and bool(its) and not killed and numerical_ok
    med=st.median(vals) if vals else None; cv=st.stdev(vals)/st.mean(vals) if len(vals)>1 else None
    # Direct timestamps are reference measurements; stability not guaranteed.
    summary=dict(workload=w,mode=mode,status='complete' if ok else 'failed',returncode=rc,forced_kill=killed,start_monotonic_ns=t0,end_monotonic_ns=end,start_unix_ns=utc,end_unix_ns=u1,wall_s=(end-t0)/1e9,deadline_monotonic_ns=deadline,observation_cutoff_elapsed_ns=min(end-t0,int(sec*1e9)),iteration_count=len(its),postwarm_complete_within_window=len(vals),median_iteration_s=med,iteration_cv=cv,numerical_status=numerical_status,process_rows=rows,node_rows=node_rows,cpu_time_s=ru.ru_utime+ru.ru_stime,peak_rss_bytes=ru.ru_maxrss*1024,clock_ticks_per_sec=os.sysconf('SC_CLK_TCK'),warnings=(['fewer_than_5_postwarm_iterations'] if len(vals)<5 else [])+(['iteration_cv_above_5_percent'] if cv is not None and cv>.05 else []))
    dump(d/'summary.json',summary);return 0 if ok else 1

def summarize(a):
    out=a.out.resolve(); rows=[]; expected={(w['id'],f'{m}{i:02d}') for w in configs() for m,n in [('G',3),('D',2)] for i in range(1,n+1)}
    for p in sorted(out.glob('*/[GD][0-9][0-9]/acceptance.json')):
        r=load(p);rows.append(dict(id=p.parent.parent.name,cell=p.parent.name,**r))
    got={(r['id'],r['cell']) for r in rows if r['pass']}; dump(out/'collection_summary.json',{'attempted':len(rows),'passed':sum(r['pass'] for r in rows),'formal_expected':len(expected),'formal_missing':sorted(expected-got),'cells':rows})
    print(f'PASS {sum(r["pass"] for r in rows)} / {len(rows)} attempted; {len(expected&got)} / {len(expected)} formal cell IDs (calibration is not formal data)',flush=True)
    with (out/'cell_metrics.csv').open('w',newline='') as f:
        cols=['id','cell','pass','mode','wall_s','iteration_count','median_iteration_s','iteration_cv','numerical_status','warnings','pmu_rows']; wr=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');wr.writeheader();wr.writerows(rows)

def run(a):
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=True);nsys=os.environ.get('NSYS_BIN') or shutil.which('nsys');cal=a.action=='calibrate'; selected=select(a)
    if not cal:
        assert nsys and os.geteuid()!=0,'Use collect.sh as normal user'
        assert Path('/proc/sys/kernel/perf_event_paranoid').read_text().strip() in ('0','-1')
    # Freeze all binaries used by the full collection, even when --only is supplied.
    relevant=selected if cal else configs(); bins={str(binary(w).relative_to(ROOT)):sha(binary(w)) for w in relevant}
    cfg={'protocol':'pre6g_cpu_hpc_v1','host':platform.node(),'manifest_sha256':sha(MANIFEST),'code_sha256':sha(Path(__file__)),'telemetry_sha256':sha(ROOT/'telemetry.py'),'binaries':bins,'nsys':nsys,'pmu_interval_ms':1,'pmu_events':'0,1,2,3,4,5,6','ground_seconds':a.ground_seconds,'dry_seconds':a.dry_seconds,'ground_repeats':a.ground_repeats,'dry_repeats':a.dry_repeats,'seed':a.seed,'netdata':a.netdata,'calibration':cal,'cpus':sorted(os.sched_getaffinity(0))}
    if (out/'run_config.json').exists(): assert load(out/'run_config.json')==cfg,'Run config mismatch; use a new output path'
    else: dump(out/'run_config.json',cfg);dump(out/'environment.json',{'topology':topology(),'commands':[cmdout(c) for c in [['lscpu'],['free','-h'],['g++','--version'],['gfortran','--version']]+([[nsys,'--version']] if nsys else [])]})
    random.Random(a.seed).shuffle(selected)
    for w in selected:
        cpus=cpus_for(w['threads']);allcpu=cfg['cpus']
        for m,n,sec in [('G',a.ground_repeats,a.ground_seconds),('D',a.dry_repeats,a.dry_seconds)]:
            for i in range(1,n+1):
                d=out/w['id']/f'{m}{i:02d}';done=d/'acceptance.json'
                if done.exists() and load(done).get('pass'): print('SKIP',d.relative_to(out),flush=True);continue
                if d.exists(): d.rename(d.with_name(d.name+f'.failed_{time.time_ns()}'))
                d.mkdir(parents=True);dump(d/'cell.json',{'workload':w,'mode':m,'repeat':i,'seconds':sec,'workload_cpus':cpus,'profiler_cpus':allcpu,'calibration':cal})
                inner=[sys.executable,str(Path(__file__).resolve()),'_worker','--out',str(d)]
                if m=='D': inner=[nsys,'profile','--force-overwrite=true','--trace=none','--sample=none','--cpuctxsw=process-tree','--show-source-info=false','--export=sqlite','-o',str(d/'profile'),'--event-sample=system-wide','--cpu-core-events=0,1,2,3,4,5,6','--event-sampling-interval=1']+inner
                command=inner if cal else ['sudo','-n','systemd-run','--unit=pre6g-hpc-'+str(time.time_ns()),'--wait','--pipe','--collect','--uid='+str(os.getuid()),'--working-directory='+str(ROOT),'--property=CPUAccounting=yes','--property=AllowedCPUs='+','.join(map(str,allcpu)),'--setenv=HOME='+str(Path.home()),'--setenv=DEBUGINFOD_URLS=']+inner
                dump(d/'launcher.json',{'command':command});start=time.monotonic()
                with (d/'launcher.log').open('w') as f: rc=subprocess.run(command,stdout=f,stderr=subprocess.STDOUT).returncode
                s=load(d/'summary.json') if (d/'summary.json').exists() else {};ok=rc==0 and s.get('status')=='complete';info={}
                if m=='D' and ok:
                    try:
                        info=inspect_db(d/'profile.sqlite',cpus);dump(d/'pmu_inventory.json',info);ok=info['pass_check'] and (d/'profile.nsys-rep').stat().st_size>0 and s['process_rows']>0
                    except Exception as e: info={'error':str(e)};ok=False
                    if a.netdata: netdata(d,s,a.netdata)
                result={'pass':bool(ok),'mode':m,'returncode':rc,'wall_s':s.get('wall_s'),'iteration_count':s.get('iteration_count'),'median_iteration_s':s.get('median_iteration_s'),'iteration_cv':s.get('iteration_cv'),'warnings':s.get('warnings',[]),'numerical_status':s.get('numerical_status'),'pmu_rows':info.get('raw_rows'),'pmu_error':info.get('error'),'launcher_wall_s':time.monotonic()-start}
                dump(done,result);print(w['id'],m,i,json.dumps(result),flush=True)
                if not ok: raise SystemExit(f'Cell failed: {d}; inspect workload.log/launcher.log; same command resumes')
                time.sleep(a.cooldown)
    summarize(a)

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='action',required=True)
    for name in ('run','calibrate'):
        q=sub.add_parser(name);q.add_argument('--out',type=Path,required=True);q.add_argument('--only',nargs='+');q.add_argument('--ground-seconds',type=float,default=8 if name=='calibrate' else 60);q.add_argument('--dry-seconds',type=float,default=35);q.add_argument('--ground-repeats',type=int,default=1 if name=='calibrate' else 3);q.add_argument('--dry-repeats',type=int,default=0 if name=='calibrate' else 2);q.add_argument('--cooldown',type=float,default=1 if name=='calibrate' else 3);q.add_argument('--seed',type=int,default=20261212);q.add_argument('--netdata',default='http://127.0.0.1:19999');q.set_defaults(fn=run)
    q=sub.add_parser('_worker');q.add_argument('--out',type=Path,required=True);q.set_defaults(fn=worker)
    q=sub.add_parser('summary');q.add_argument('--out',type=Path,required=True);q.set_defaults(fn=summarize)
    q=sub.add_parser('plan');q.set_defaults(fn=lambda a:print(json.dumps(configs(),indent=2)))
    a=p.parse_args();return a.fn(a) or 0
if __name__=='__main__':sys.exit(main())
