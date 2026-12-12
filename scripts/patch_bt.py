"""Fail closed if the NASA main time-step loop differs from expected source."""
import re,sys
from pathlib import Path
root=Path(sys.argv[1]); paths=list((root/'BT').glob('bt.f*'))
paths=[p for p in paths if p.suffix.lower() in ('.f','.f90','.f95')]
assert len(paths)==1,paths
p=paths[0]; text=p.read_text(); assert 'hpc_begin' not in text
# Timing surrounds only the measured ADI call, never the initial warm-up ADI.
loops=list(re.finditer(r'^\s*do\s+step\s*=\s*1\s*,\s*niter\b[^\n]*',text,re.I|re.M)); assert len(loops)==1,'Expected exactly one DO STEP=1,NITER loop'
pos=loops[0].end(); calls=list(re.finditer(r'^([ \t]*)call\s+adi\s*(?:\(\s*\))?[ \t]*(?:!.*)?$',text[pos:],re.I|re.M)); assert len(calls)==1,'Expected one measured ADI call after loop start'
m=calls[0]; s=pos+m.start(); e=pos+m.end(); indent=m.group(1) or '      '
# Hook uses C CLOCK_MONOTONIC, stdout benchmark output remains unchanged until deadline.
p.write_text(text[:s]+indent+'call hpc_begin()\n'+text[s:e]+'\n'+indent+'call hpc_end(step)'+text[e:]); print('PATCHED',p)
