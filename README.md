# Pre6G CPU HPC — formal V3.1 multi-phase collection

**Only supported collection version: V3.1.** Replaces V1/V2 and original V3 manifest. 11 configurations, 55 formal cells, 33 G and 22 D. MG B is replaced with `MG_B_T1_I300` (256³, 300 continuous V-cycles, no restart or artificial delay). Other ten configurations and iteration boundaries match V3. No raw datasets or prediction model are distributed here.

## Requirements

Ubuntu/Linux x86_64 host, cgroup v2/systemd, normal user with sudo, unrestricted online CPU affinity, at least two physical cores, enough RAM/disk for C classes and profiling. Nsight Systems reference **2026.5.1.161**. ARM/GB10 and different PMU semantics require separate validation. Existing services, SMT and governor are not changed. PMU permission is temporarily changed by collect.sh and restored on normal exit or INT/TERM; do not run concurrent collectors, and check restoration after interruption. 

```bash
sudo apt-get install -y build-essential gfortran curl git python3 util-linux tmux
mkdir -p ~/RTchen; cd ~/RTchen
git clone https://github.com/terrychen0803/HPC_runtime.git
cd HPC_runtime
mkdir -p logs
set -o pipefail
bash scripts/build.sh 2>&1 | tee logs/build.log
export NSYS_BIN="$(command -v nsys)"
python3 scripts/preflight.py
```

Build downloads official NASA NPB 3.4.4 or uses `NPB_ARCHIVE=/absolute/path/NPB3.4.4.tar.gz bash scripts/build.sh`. Records archive SHA256, compiler flags, binary hashes, smoke logs and source patch diffs. If using existing archive, check its hash against the 3090 reference. Build performs official Class S verification of BT/SP/LU/MG. Do not rebuild in a directory with runs. The automatic CPU selection prefers logical CPU 2 if available, otherwise a non-boot CPU with its whole SMT sibling group available. Use `--workload-cpu N` consistently if overriding. It does not guarantee exclusive core allocation.

## Formal collection

Start with MG I300 (five formal cells; no extra calibration needed). Only proceed if successful. Check available memory before C classes. The same output path resumes completed cells, but changes to binaries, manifest, code, caps, CPU selection or other run configuration require a new output path.

```bash
OUT="runs/$(hostname -s)_HPC_FORMAL_V3_1"
bash collect.sh --only MG_B_T1_I300 --out "$OUT" 2>&1 | tee -a logs/formal.log
# Inspect MG custom_mg_check.json and actual D observation duration before full run.
bash collect.sh --out "$OUT" 2>&1 | tee -a logs/formal.log
python3 hpc_collect.py summary --out "$OUT"
python3 scripts/audit_pmu.py --out "$OUT"
python3 scripts/check_affinity.py --out "$OUT"
bash scripts/package.sh --out "$OUT"
```

Expected 55/55 formal cells, 22 SQLite profiles, 55 iteration logs, 22 × online logical CPUs × 7 PMU streams. CPU2/10 on i9-11900 is an example, not a fixed topology requirement. Default G/D caps 60/35 s, 3/2 repeats. MG I300 must actually finish 300 iterations and have a finite final residual; a deadline stop is rejected, not falsely treated as fully verified. On slower nodes, use longer caps only in a new, explicitly labeled protocol/output directory and keep the primary prediction prefix fixed at 10 s. On fast nodes a natural completion shorter than 10 s is recorded as `observation_under_10s`; do not silently lengthen or pad data. Standard tasks may end naturally or at a completed iteration after the cap; only native successful verification is official. See [protocol](docs/protocol.md) and [deployment](docs/deployment.md).

## Evidence and limitations

Original 3090 V3: 55 planned cells, SP/LU/MG passed Class S smoke and BT A completed official verification; Phase 1 verified 35/35, 1568 PMU streams, 35/35 startup pin matches. User reported exploratory M3h 20/22 hits, 3.99% conditional MAPE; two original MG B prefixes too short. This is not independent generalization evidence. V3.1 I300 and cross-node deployment require new on-target validation. Collection success does not imply stable iteration label, a usable 10 s prefix, or prediction success. Preserve original V3 datasets offline.

NASA NAS Parallel Benchmarks: https://www.nas.nasa.gov/software/npb.html ; https://www.nas.nasa.gov/software/npb_problem_sizes.html . The official source archive is downloaded, not committed to this repository.
