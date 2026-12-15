#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# == 2 && $1 == --out ]] || { echo 'Usage: bash scripts/package.sh --out runs/NAME'; exit 2; }
OUT=$(realpath --relative-to="$PWD" "$2")
[[ $OUT == runs/* && -d $OUT ]] || { echo 'Output must be under runs/'; exit 2; }
python3 hpc_collect.py summary --out "$OUT"
python3 scripts/audit_pmu.py --out "$OUT"
python3 scripts/check_affinity.py --out "$OUT"
python3 - "$OUT" <<'PY'
import json,sys,csv
from pathlib import Path
p=Path(sys.argv[1]);s=json.loads((p/'collection_summary.json').read_text());cfg=json.loads((p/'run_config.json').read_text())
assert not cfg['calibration'] and cfg['ground_repeats']==3 and cfg['dry_repeats']==2
assert s['formal_expected']==55 and s['passed']==55 and not s['formal_missing'],s['formal_missing']
assert len(list(p.glob('*/D[0-9][0-9]/profile.sqlite')))==22
assert len(list(p.glob('*/[GD][0-9][0-9]/iterations.csv')))==55
assert not json.loads((p/'pmu_audit_errors.json').read_text())
with (p/'pmu_cadence.csv').open() as f: rows=list(csv.DictReader(f))
assert len(rows)==22*len(cfg['cpus'])*7 and all(int(r['samples'])>0 for r in rows),'PMU stream count or samples mismatch'
with (p/'affinity_audit.csv').open() as f: rows=list(csv.DictReader(f))
assert len(rows)==55 and all(r['pin_match']=='True' for r in rows)
print('PACKAGE VALIDATION PASS')
PY
mkdir -p exports logs
git rev-parse HEAD > logs/git_commit.txt
name="$(basename "$OUT")_CPU_HPC_V3_1.tar.gz"
tar -czf "exports/$name" README.md collect.sh hpc_collect.py telemetry.py configs scripts workloads bin third_party/NPB3.4.4.tar.gz third_party/NPB3.4.4.sha256 "$OUT" logs docs
(cd exports && sha256sum "$name" > "$name.sha256")
ls -lh "exports/$name"*
