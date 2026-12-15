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

def binary(w):
    assert w['algorithm'] in ('npb_bt','npb_sp','npb_lu','npb_mg')
    return ROOT/'bin'/(w['algorithm'][4:]+'.'+w['size']+'.x')

def expand_cpulist(spec):
    result=set()
    for part in spec.split(','):
        a,*b=part.split('-');result.update(range(int(a),int(b[0])+1) if b else [int(a)])
    return result

def affinity_plan(a):
    allcpu=set(os.sched_getaffinity(0));cpu=a.workload_cpu
    online=expand_cpulist(Path('/sys/devices/system/cpu/online').read_text().strip())
    assert allcpu==online, 'Use an unrestricted host shell with all online CPUs available'
    if cpu is None:
        # Prefer the previously validated CPU 2 when available; otherwise choose
        # a non-boot logical CPU on a complete physical core, deterministically.
        candidates=([2] if 2 in allcpu else [])+sorted(allcpu-{0,2})+([0] if 0 in allcpu else [])
        cpu=next((c for c in candidates if (sib:=expand_cpulist(Path(f'/sys/devices/system/cpu/cpu{c}/topology/thread_siblings_list').read_text().strip()))<=allcpu and allcpu-sib),None)
        assert cpu is not None, 'No suitable workload CPU and housekeeping core' 
    assert cpu in allcpu, 'Requested workload CPU unavailable'
    sib=expand_cpulist(Path(f'/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list').read_text().strip())
    assert sib<=allcpu, 'Launch collector from unrestricted node shell; SMT siblings not all available'
    house=sorted(allcpu-sib);assert house,'No housekeeping CPU'
    return dict(workload_cpus=[cpu],reserved_core_cpus=sorted(sib),housekeeping_cpus=house,profiler_cpus=house if a.profiler_affinity=='housekeeping' else sorted(allcpu),profiler_affinity=a.profiler_affinity,cpus=sorted(allcpu),isolation='own_process_affinity_only_not_host_exclusive')

def cpu_arg(cpus): return ','.join(map(str,cpus))

def ancestor_affinities():
    result=[];pid=os.getpid()
    for _ in range(12):
        try:
            fields=dict(line.split(':',1) for line in Path(f'/proc/{pid}/status').read_text().splitlines() if ':' in line)
            result.append({'pid':pid,'name':fields.get('Name','').strip(),'allowed_list':fields.get('Cpus_allowed_list','').strip()})
            pid=int(fields['PPid']);
            if pid<=1: break
        except (OSError,KeyError,ValueError): break
    return result

def verify_pin(p, expected, exe):
    # taskset may not have exec'ed benchmark yet; check actual executable first.
    until=time.monotonic()+1
    while p.poll() is None and time.monotonic()<until:
        try:
            if Path(f'/proc/{p.pid}/exe').resolve(strict=True)==exe.resolve():
                actual=sorted(os.sched_getaffinity(p.pid))
                return dict(observed=True,actual=actual,expected=expected,match=actual==expected)
        except (FileNotFoundError,ProcessLookupError): pass
        time.sleep(.002)
    return dict(observed=False,expected=expected,match=None)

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
    cg = cginfo()
    effective = cg.get('cpuset.cpus.effective')
    if not effective:
        root = Path('/sys/fs/cgroup')
        current = Path(cg['path']).resolve()
        while current == root or root in current.parents:
            candidate = current / 'cpuset.cpus.effective'
            if candidate.is_file():
                value = candidate.read_text().strip()
                if value:
                    effective = value
                    break
            if current == root:
                break
            current = current.parent
    if not effective:
        raise RuntimeError('Cannot determine effective cgroup CPUs')
    assert set(cpus)<=expand_cpulist(effective), 'Workload CPU excluded by cgroup: '+effective
    assert set(os.sched_getaffinity(0))<=set(cell['housekeeping_cpus']), 'Worker not on housekeeping CPUs'
    if not cell.get('calibration'):
        assert cginfo()['cpu.max'].split()[0]=='max', 'Unexpected CPU quota'
    env=os.environ.copy(); env.update(OMP_NUM_THREADS=str(w['threads']),OMP_DYNAMIC='FALSE',OMP_PROC_BIND='close',OMP_PLACES='threads',HPC_ITER_LOG=str(d/'iterations.csv'))
    # Avoid inherited GNU/Intel affinity controls overriding explicit taskset/OpenMP policy.
    for key in ('GOMP_CPU_AFFINITY','KMP_AFFINITY','KMP_HW_SUBSET'): env.pop(key,None)
    env['OMP_THREAD_LIMIT']='1'
    cmd=['taskset','-c',','.join(map(str,cpus)),str(binary(w))]
    if w.get('custom_iterations') is not None:
        assert w['algorithm']=='npb_mg' and w['size']=='B' and w['grid']==256
        assert w['custom_iterations']==300
        (d/'mg.input').write_text('8\n256 256 256\n300\n0 0 0 0 0 0 0 0\n')
    cpu_stat_before=Path('/proc/stat').read_text()
    t0=time.monotonic_ns();utc=time.time_ns();deadline=t0+int(sec*1e9);env['HPC_DEADLINE_NS']=str(deadline)
    dump(d/'launch_info.json',{'command':cmd,'omp':{k:env[k] for k in ('OMP_NUM_THREADS','OMP_DYNAMIC','OMP_PROC_BIND','OMP_PLACES','OMP_THREAD_LIMIT')},'deadline_monotonic_ns':deadline,'start_monotonic_ns':t0,'start_unix_ns':utc,'cgroup':cginfo()})
    rows=0;node_rows=0;killed=False
    with (d/'workload.log').open('w') as log:
        p=subprocess.Popen(cmd,cwd=d,env=env,stdout=log,stderr=subprocess.STDOUT)
        pin=verify_pin(p,cpus,binary(w))
        dump(d/'pinning.json',{'benchmark':pin,'worker_affinity':sorted(os.sched_getaffinity(0)),'profiler_requested':cell['profiler_cpus'],'ancestor_affinities':ancestor_affinities(),'reserved_core_cpus':cell['reserved_core_cpus']})
        if pin['match'] is False: p.kill();killed=True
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
    dump(d/'cpu_stat_bounds.json',{'before':cpu_stat_before,'after':Path('/proc/stat').read_text()})
    try: its=timing_rows(d/'iterations.csv')
    except Exception as e: its=[];print('ITERATION LOG ERROR',e,flush=True)
    valid=[x for x in its if not x['warmup_flag'] and x['start_monotonic_ns']>=t0 and x['end_monotonic_ns']<=deadline]
    vals=[x['duration_ns']/1e9 for x in valid]
    # NPB may stop at a complete iteration before native benchmark verification.
    text=(d/'workload.log').read_text(errors='replace'); partial='HPC_DEADLINE_REACHED' in text
    if w.get('custom_iterations') is not None:
        import math,re
        matches=re.findall(r'(?im)^\s*L2\s+Norm\s+is\s+(\S+)',text)
        try:
            norm=float(matches[-1].replace('D','E').replace('d','e'))
        except (IndexError,ValueError):
            norm=None
        finite=norm is not None and math.isfinite(norm) and norm>=0
        custom_class='NO VERIFICATION PERFORMED' in text.upper()
        numerical_ok=(not partial and len(its)==w['custom_iterations'] and finite and custom_class)
        numerical_status='custom_finite_residual_sanity_only' if numerical_ok else ('custom_deadline_bounded_incomplete' if partial else 'custom_sanity_failed')
        dump(d/'custom_mg_check.json',{'expected_iterations':w['custom_iterations'],'actual_iterations':len(its),'final_l2_norm':norm if finite else None,'finite_nonnegative':finite,'custom_verification_message':custom_class,'deadline_bounded':partial,'sanity_pass':numerical_ok})
    elif w['algorithm'].startswith('npb_'):
        import re
        verified=bool(re.search(r'verification\s*(?:=\s*)?successful',text,re.I))
        numerical_ok=partial or verified
        numerical_status='bounded_no_official_verification' if partial else ('official_verified' if verified else 'verification_missing_or_failed')
    else: numerical_ok='HPC_CHECK' in text and f'HPC_THREADS {w["threads"]}' in text; numerical_status='finite_or_bounded_sanity_only'
    ok=rc==0 and bool(its) and not killed and numerical_ok and pin['match'] is True
    med=st.median(vals) if vals else None; cv=st.stdev(vals)/st.mean(vals) if len(vals)>1 else None
    # Direct timestamps are reference measurements; stability not guaranteed.
    summary=dict(workload=w,mode=mode,status='complete' if ok else 'failed',returncode=rc,forced_kill=killed,start_monotonic_ns=t0,end_monotonic_ns=end,start_unix_ns=utc,end_unix_ns=u1,wall_s=(end-t0)/1e9,deadline_monotonic_ns=deadline,observation_cutoff_elapsed_ns=min(end-t0,int(sec*1e9)),iteration_count=len(its),postwarm_complete_within_window=len(vals),median_iteration_s=med,iteration_cv=cv,numerical_status=numerical_status,process_rows=rows,node_rows=node_rows,cpu_time_s=ru.ru_utime+ru.ru_stime,peak_rss_bytes=ru.ru_maxrss*1024,clock_ticks_per_sec=os.sysconf('SC_CLK_TCK'),warnings=(['fewer_than_5_postwarm_iterations'] if len(vals)<5 else [])+(['iteration_cv_above_5_percent'] if cv is not None and cv>.05 else []))
    if mode=='D' and summary['observation_cutoff_elapsed_ns']<10*10**9:
        summary['warnings'].append('observation_under_10s')
    dump(d/'summary.json',summary);return 0 if ok else 1

def summarize(a):
    out=a.out.resolve(); rows=[]; cfg=load(out/'run_config.json'); cal=cfg.get('calibration',False); ids=set(cfg.get('calibration_ids') or [w['id'] for w in configs()]); expected={(wid,f'{m}{i:02d}') for wid in ids for m,n in [('G',cfg['ground_repeats']),('D',cfg['dry_repeats'])] for i in range(1,n+1)}
    for p in sorted(out.glob('*/[GD][0-9][0-9]/acceptance.json')):
        r=load(p);rows.append(dict(id=p.parent.parent.name,cell=p.parent.name,**r))
    got={(r['id'],r['cell']) for r in rows if r['pass']}; dump(out/'collection_summary.json',{'attempted':len(rows),'passed':sum(r['pass'] for r in rows),'formal_expected':len(expected),'formal_missing':sorted(expected-got),'cells':rows})
    label='calibration' if cal else 'formal'; print(f'PASS {sum(r["pass"] for r in rows)} / {len(rows)} attempted; {len(expected&got)} / {len(expected)} {label} cell IDs',flush=True)
    with (out/'cell_metrics.csv').open('w',newline='') as f:
        cols=['id','cell','pass','mode','wall_s','iteration_count','median_iteration_s','iteration_cv','numerical_status','warnings','pmu_rows']; wr=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');wr.writeheader();wr.writerows(rows)

def run(a):
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=True);nsys=os.environ.get('NSYS_BIN') or shutil.which('nsys');cal=a.action=='calibrate'; selected=select(a)
    if not cal:
        assert nsys and os.geteuid()!=0,'Use collect.sh as normal user'
        assert Path('/proc/sys/kernel/perf_event_paranoid').read_text().strip() in ('0','-1')
    # Freeze all binaries used by the full collection, even when --only is supplied.
    relevant=selected if cal else configs(); bins={str(binary(w).relative_to(ROOT)):sha(binary(w)) for w in relevant}
    cfg={'protocol':'pre6g_cpu_hpc_v3_1_multiphase','host':platform.node(),'manifest_sha256':sha(MANIFEST),'code_sha256':sha(Path(__file__)),'telemetry_sha256':sha(ROOT/'telemetry.py'),'binaries':bins,'nsys':nsys,'nsys_version':cmdout([nsys,'--version']).get('output') if nsys else None,'pmu_interval_ms':1,'pmu_events':'0,1,2,3,4,5,6','ground_seconds':a.ground_seconds,'dry_seconds':a.dry_seconds,'ground_repeats':a.ground_repeats,'dry_repeats':a.dry_repeats,'seed':a.seed,'netdata':a.netdata,'calibration':cal,'calibration_ids':sorted(w['id'] for w in selected) if cal else None,**affinity_plan(a)}
    cfg['git_commit']=cmdout(['git','-C',str(ROOT),'rev-parse','HEAD']).get('output','').strip() if (ROOT/'.git').exists() else None
    if (ROOT/'third_party/NPB3.4.4.tar.gz').exists(): cfg['npb_archive_sha256']=sha(ROOT/'third_party/NPB3.4.4.tar.gz')
    if (out/'run_config.json').exists(): assert load(out/'run_config.json')==cfg,'Run config mismatch; use a new output path'
    else: dump(out/'run_config.json',cfg);dump(out/'environment.json',{'topology':topology(),'commands':[cmdout(c) for c in [['lscpu'],['free','-h'],['g++','--version'],['gfortran','--version']]+([[nsys,'--version']] if nsys else [])]})
    print('AFFINITY PLAN',json.dumps({k:cfg[k] for k in ('workload_cpus','reserved_core_cpus','housekeeping_cpus','profiler_cpus')}),flush=True)
    os.sched_setaffinity(0,cfg['housekeeping_cpus'])
    random.Random(a.seed).shuffle(selected)
    for w in selected:
        assert w['threads']==1;cpus=cfg['workload_cpus'];allcpu=cfg['cpus']
        for m,n,sec in [('G',a.ground_repeats,a.ground_seconds),('D',a.dry_repeats,a.dry_seconds)]:
            for i in range(1,n+1):
                d=out/w['id']/f'{m}{i:02d}';done=d/'acceptance.json'
                if done.exists() and load(done).get('pass'): print('SKIP',d.relative_to(out),flush=True);continue
                if d.exists(): d.rename(d.with_name(d.name+f'.failed_{time.time_ns()}'))
                d.mkdir(parents=True);dump(d/'cell.json',{'workload':w,'mode':m,'repeat':i,'seconds':sec,'workload_cpus':cpus,'profiler_cpus':cfg['profiler_cpus'],'reserved_core_cpus':cfg['reserved_core_cpus'],'housekeeping_cpus':cfg['housekeeping_cpus'],'calibration':cal})
                inner=['taskset','-c',cpu_arg(cfg['housekeeping_cpus']),sys.executable,str(Path(__file__).resolve()),'_worker','--out',str(d)]
                if m=='D': inner=['taskset','-c',cpu_arg(cfg['profiler_cpus']),nsys,'profile','--force-overwrite=true','--trace=none','--sample=none','--cpuctxsw=process-tree','--show-source-info=false','--export=sqlite','-o',str(d/'profile'),'--event-sample=system-wide','--cpu-core-events=0,1,2,3,4,5,6','--event-sampling-interval=1']+inner
                command=inner if cal else ['sudo','-n','systemd-run','--unit=pre6g-hpc-'+str(time.time_ns()),'--wait','--pipe','--collect','--uid='+str(os.getuid()),'--working-directory='+str(ROOT),'--property=CPUAccounting=yes','--property=AllowedCPUs='+','.join(map(str,allcpu)),'--setenv=HOME='+str(Path.home()),'--setenv=DEBUGINFOD_URLS=']+inner
                dump(d/'launcher.json',{'command':command});start=time.monotonic()
                with (d/'launcher.log').open('w') as f: rc=subprocess.run(command,stdout=f,stderr=subprocess.STDOUT).returncode
                s=load(d/'summary.json') if (d/'summary.json').exists() else {};ok=rc==0 and s.get('status')=='complete';info={}
                if m=='D' and ok:
                    try:
                        info=inspect_db(d/'profile.sqlite',allcpu);dump(d/'pmu_inventory.json',info);ok=info['pass_check'] and (d/'profile.nsys-rep').stat().st_size>0 and s['process_rows']>0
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
        q=sub.add_parser(name);q.add_argument('--out',type=Path,required=True);q.add_argument('--workload-cpu',type=int,default=None);q.add_argument('--profiler-affinity',choices=['housekeeping','all'],default='housekeeping');q.add_argument('--only',nargs='+');q.add_argument('--ground-seconds',type=float,default=8 if name=='calibrate' else 60);q.add_argument('--dry-seconds',type=float,default=35);q.add_argument('--ground-repeats',type=int,default=1 if name=='calibrate' else 3);q.add_argument('--dry-repeats',type=int,default=0 if name=='calibrate' else 2);q.add_argument('--cooldown',type=float,default=1 if name=='calibrate' else 3);q.add_argument('--seed',type=int,default=20261212);q.add_argument('--netdata',default='http://127.0.0.1:19999');q.set_defaults(fn=run)
    q=sub.add_parser('_worker');q.add_argument('--out',type=Path,required=True);q.set_defaults(fn=worker)
    q=sub.add_parser('summary');q.add_argument('--out',type=Path,required=True);q.set_defaults(fn=summarize)
    q=sub.add_parser('plan');q.set_defaults(fn=lambda a:print(json.dumps(configs(),indent=2)))
    a=p.parse_args();return a.fn(a) or 0
if __name__=='__main__':sys.exit(main())
