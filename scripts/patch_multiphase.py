#!/usr/bin/env python3
"""Add outer-iteration timing to SP, LU and MG. Fail closed on unexpected NPB source.
The reference NPB 3.4 OpenMP loop structure was inspected; actual 3.4.4 archive is
checked at installation. Only instrumentation is added, no numerical statements changed.
"""
import re, sys, difflib
from pathlib import Path

root = Path(sys.argv[1]); logdir = Path(sys.argv[2]); logdir.mkdir(parents=True, exist_ok=True)

def one(pattern, text, label):
    matches = list(re.finditer(pattern, text, re.I | re.M))
    if len(matches) != 1:
        raise RuntimeError(f'{label}: expected exactly one match, found {len(matches)}')
    return matches[0]

def codepath(alg, stem):
    paths = [p for p in (root/alg.upper()).iterdir() if p.is_file() and p.stem.lower()==stem and p.suffix.lower() in ('.f90','.f95')]
    if len(paths)!=1: raise RuntimeError(f'{alg}: unexpected source paths {paths}')
    return paths[0]

def insert(s, positions):
    for pos, content in sorted(positions, reverse=True): s = s[:pos] + content + s[pos:]
    return s

def record(p, original, patched):
    assert original != patched and 'hpc_begin' not in original.lower() and 'hpc_end' not in original.lower()
    p.write_text(patched)
    (logdir/(p.parent.name.lower()+'.patch.diff')).write_text(''.join(difflib.unified_diff(original.splitlines(True), patched.splitlines(True), fromfile=str(p.relative_to(root)), tofile=str(p.relative_to(root)))))
    print('PATCHED',p,flush=True)

# SP: measure only the actual ADI calls in the timed time-step loop, not startup ADI.
p=codepath('sp','sp'); s=p.read_text()
m=one(r'^[ \t]*do[ \t]+step[ \t]*=[ \t]*1[ \t]*,[ \t]*niter\b[^\n]*$',s,'SP outer loop')
end=one(r'^[ \t]*call[ \t]+timer_stop[ \t]*\([ \t]*1[ \t]*\)[ \t]*(?:!.*)?$',s[m.end():],'SP timed loop end')
body=s[m.end():m.end()+end.start()]
a=one(r'^[ \t]*call[ \t]+adi[ \t]*(?:\([ \t]*\))?[ \t]*(?:!.*)?$',body,'SP measured ADI')
record(p,s,insert(s,[(m.end()+a.start(),'          call hpc_begin()\n'),(m.end()+a.end(),'\n          call hpc_end(step)')]))

# LU: ssor(1) is a native warm-up in the driver. Record only ssor(itmax).
# The end hook is after residual/norm computation and before the convergence
# branch, so early convergence never loses the last completed iteration.
main=codepath('lu','lu').read_text()
one(r'^[ \t]*call[ \t]+ssor[ \t]*\([ \t]*1[ \t]*\)[ \t]*(?:!.*)?$',main,'LU native warm-up')
one(r'^[ \t]*call[ \t]+ssor[ \t]*\([ \t]*itmax[ \t]*\)[ \t]*(?:!.*)?$',main,'LU main SSOR')
p=codepath('lu','ssor');s=p.read_text()
m=one(r'^[ \t]*do[ \t]+istep[ \t]*=[ \t]*1[ \t]*,[ \t]*niter\b[^\n]*$',s,'LU SSOR loop')
body=s[m.end():]
a=one(r'^[ \t]*!\$omp[ \t]+parallel\b[^\n]*$',body,'LU main parallel region')
b=one(r'^[ \t]*if[ \t]*\([ \t]*\([ \t]*rsdnm[ \t]*\([ \t]*1[ \t]*\)[ \t]*\.lt\.[ \t]*tolrsd[ \t]*\([ \t]*1[ \t]*\)[^\n]*$',body,'LU convergence check')
assert a.start()<b.start(),'LU convergence precedes compute'
segment=body[a.start():b.start()]
one(r'^[ \t]*!\$omp[ \t]+end[ \t]+parallel\b[^\n]*$',segment,'LU parallel end')
one(r'^[ \t]*call[ \t]+rhs[ \t]*(?:\([ \t]*\))?[ \t]*(?:!.*)?$',segment,'LU residual update')
record(p,s,insert(s,[(m.end()+a.start(),'         if (niter .gt. 1) call hpc_begin()\n'),(m.end()+b.start(),'         if (niter .gt. 1) call hpc_end(istep)\n')]))

# MG: one work unit is a full V-cycle PLUS the subsequent finest-level residual.
# Restrict matching to the actual timed outer loop (not startup or inner mg3p).
p=codepath('mg','mg');s=p.read_text()
m=one(r'^[ \t]*do[ \t]+it[ \t]*=[ \t]*1[ \t]*,[ \t]*nit\b[^\n]*$',s,'MG timed loop')
body=s[m.end():]; close=re.search(r'^[ \t]*end[ \t]*do\b[^\n]*$',body,re.I|re.M)
assert close is not None,'MG outer end missing'
body=body[:close.start()]
a=one(r'^[ \t]*call[ \t]+mg3p[ \t]*\([^\n]*\)[ \t]*(?:!.*)?$',body,'MG V-cycle call')
b=one(r'^[ \t]*call[ \t]+resid[ \t]*\([^\n]*\)[ \t]*(?:!.*)?$',body,'MG residual call')
assert a.start()<b.start(),'MG residual precedes V-cycle'
record(p,s,insert(s,[(m.end()+a.start(),'         call hpc_begin()\n'),(m.end()+b.end(),'\n         call hpc_end(it)')]))
print('SP/LU/MG instrumentation: PASS',flush=True)
