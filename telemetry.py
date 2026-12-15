import json, hashlib, os, sqlite3, urllib.request, urllib.parse
from pathlib import Path
EVENTS={'Reference Cycles':'ref_cycles','CPU Cycles':'cycles','Instructions Retired':'instructions','Cache Misses':'cache_misses','Cache References':'cache_refs','Branch Misses':'branch_misses','Branch Instructions':'branches'}
def dump(p,o):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True); t=p.with_suffix(p.suffix+'.tmp'); t.write_text(json.dumps(o,indent=2,ensure_ascii=False,allow_nan=False)+'\n'); t.replace(p)

def load(p): return json.loads(Path(p).read_text())

def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for x in iter(lambda:f.read(2**20),b''): h.update(x)
    return h.hexdigest()

def cgpath(): return Path('/sys/fs/cgroup')/Path('/proc/self/cgroup').read_text().strip().split(':',2)[2].lstrip('/')

def read(p):
    try: return Path(p).read_text().strip()
    except OSError: return None

def cginfo():
    p=cgpath(); return {'path':str(p),**{n:read(p/n) for n in ['cpuset.cpus','cpuset.cpus.effective','cpu.max','cpu.stat','cpu.pressure','memory.current','memory.peak']},'affinity':sorted(os.sched_getaffinity(0))}

def node_extra():
    return {'cpu_pressure':read('/proc/pressure/cpu'),'memory_pressure':read('/proc/pressure/memory'),'cpu_stat':read('/proc/stat'),'frequency_khz':{str(c):read(f'/sys/devices/system/cpu/cpu{c}/cpufreq/scaling_cur_freq') for c in sorted(int(p.name[3:]) for p in Path('/sys/devices/system/cpu').glob('cpu[0-9]*') if p.name[3:].isdigit())}}

def inspect_db(p,expected):
    with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        meta={r['id']:r['name'] for r in db.execute('select id,name from TARGET_INFO_PERF_METRIC')}; comps={r['componentId']:r['instance'] for r in db.execute("select componentId,instance from TARGET_INFO_COMPONENT where name='Core'")}
        coverage=[dict(r) for r in db.execute('select eventId,componentId,count(*) n,count(count) valid,min(count) minimum,max(count) maximum,avg(end-start) interval_ns from PERF_EVENT_SOC_OR_CPU_RAW_EVENT group by eventId,componentId')]
        valid={(meta.get(r['eventId']),comps.get(r['componentId'])) for r in coverage if r['valid']==r['n'] and r['n']>0 and r['minimum']>=0 and r['interval_ns']>0}
        missing=[(m,c) for m in EVENTS for c in expected if (m,c) not in valid]
        diag=[dict(r) for r in db.execute('select severity,text from DIAGNOSTIC_EVENT')]
        return dict(metrics=meta,components=comps,coverage=coverage,missing_allocated=missing,diagnostics=diag,pass_check=not missing,raw_rows=sum(r['n'] for r in coverage))

def get_json(url):
    with urllib.request.urlopen(url,timeout=3) as r: return json.load(r)

def netdata(out,s,url):
    if not url: return
    report={'base_url':url,'charts':{},'errors':{}}
    try:
        charts=get_json(url.rstrip('/')+'/api/v1/charts')['charts']; ids=[k for k in charts if k in ['system.cpu','system.ram','system.load','system.io','system.swap','system.uptime'] or k.startswith(('cpu.cpu','cpu.cpufreq','cpu.pressure','system.cpu_pressure','sensors.'))]
        after=s['start_unix_ns']//10**9-2; before=s['end_unix_ns']//10**9+1
        for k in ids:
            try: report['charts'][k]=get_json(url.rstrip('/')+'/api/v1/data?'+urllib.parse.urlencode(dict(chart=k,after=after,before=before,points=max(1,before-after+1),group='average',format='json')))
            except Exception as e: report['errors'][k]=str(e)
    except Exception as e: report['errors']['discovery']=str(e)
    dump(out/'netdata.json',report)

import subprocess
def cmdout(cmd):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45)
        return {'argv': cmd, 'returncode': r.returncode, 'output': r.stdout}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {'argv': cmd, 'error': str(e)}

def topology():
    out=[]
    for c in sorted(os.sched_getaffinity(0)):
        p=Path(f'/sys/devices/system/cpu/cpu{c}/topology')
        row={'cpu':c}
        for k in ['physical_package_id','core_id','core_type','thread_siblings_list']:
            try: row[k]=(p/k).read_text().strip()
            except OSError: pass
        out.append(row)
    return out

def proc_sample(pid):
    try:
        s=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        st={}
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if ':' in line:
                k,v=line.split(':',1); st[k]=v.strip()
        return [int(s[11]),int(s[12]),int(s[7]),int(s[9]),int(s[17]),int(s[21])*os.sysconf('SC_PAGE_SIZE'),int(st.get('VmHWM','0 kB').split()[0])*1024,int(st.get('voluntary_ctxt_switches','0')),int(st.get('nonvoluntary_ctxt_switches','0'))]
    except (OSError,ValueError,IndexError): return None
