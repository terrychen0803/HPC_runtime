# CPU HPC Runtime Prediction — Pilot V1 (2026-12-12)

Pre-6G CPU Scientific Computing representative workloads. Same-device, same-resource stable iteration time prediction from short hardware-only dry runs. CPU only; no GPU acceleration, no CPU quota, no cross-device prediction claim. The previous FFmpeg datasets are separate controls.

This release reproduces the RTX3090 worker protocol, including the GCC/Fortran Class C build fix. On that worker the user reported 180/180 formal cells, 72 SQLite profiles, 180 timing files, 8064 audited streams, zero audit exceptions. Other nodes are not yet validated; do not infer actual sampling rate from the requested interval.

## 1. Workload matrix

| Family | Problem sizes | Threads | Config IDs |
| --- | --- | --- | --- |
| N-body (direct all-pairs, softened gravity, leapfrog) | 2048, 4096, 8192, 16384 particles | 4, 8, 16 | NB01–NB12 |
| Jacobi (2D five-point stencil, double buffer, fixed boundaries) | 1024², 2048², 4096², 8192² | 4, 8, 16 | JC01–JC12 |
| NASA NPB-BT 3.4.4 OpenMP | W, A, B, C | 4, 8, 16 | BT01–BT12 |

All FP64, fixed seed 20261212 where applicable. See [JSON manifest](configs/workloads.json), [CSV](configs/workloads.csv) and [research protocol](docs/protocol.md). IDs are ordered by size, then threads. Freeze the matrix for each dataset; group all threads of a given algorithm/size in the same train/test fold.

## 2. Deploy on a new Linux worker

```bash
git clone https://github.com/terrychen0803/HPC_runtime.git
cd HPC_runtime
git rev-parse HEAD
sudo apt-get update
sudo apt-get install -y build-essential gfortran curl python3 util-linux
export NSYS_BIN="$(command -v nsys)"
"$NSYS_BIN" --version
lscpu -e=CPU,CORE,SOCKET,ONLINE
free -h
df -h .
uptime
sudo "$NSYS_BIN" profile --cpu-core-events=help
```

Use Ubuntu/Linux x86-64 with systemd, cgroup v2, sudo, taskset and a working Nsight Systems CPU PMU collector. RTX3090 used Nsight Systems 2026.5.1.161 and GCC/GFortran 13.3.0. Check the seven PMU events and simultaneous-counter availability before collecting. If nsys is not on PATH, set NSYS_BIN to its absolute location, e.g. /usr/local/bin/nsys. Netdata is optional; default is localhost:19999. Do not run concurrently with other workloads on the same node. The profiler is system-wide, so background services can affect data.

The full matrix requires at least eight distinct physical cores and 16 available logical CPUs. CPU selection is dynamic: one logical CPU per physical core first, then siblings; on CPUs with at least 16 physical cores, T16 can use 16 physical cores rather than SMT. Record the actual topology. On hybrid CPUs this policy does not force a particular core type. A node with fewer cores requires a separately documented matrix or subset. Do not assume the Intel PMU event interface or x86-specific build flags work on ARM/GB10.

## 3. Build on each node

```bash
mkdir -p logs
set -o pipefail
bash scripts/build.sh 2>&1 | tee logs/build.log
sha256sum -c bin/SHA256SUMS
```

This builds N-body and Jacobi locally and downloads the official NASA NPB3.4.4 archive from https://www.nas.nasa.gov/software/npb.html (if offline, place the official archive at third_party/NPB3.4.4.tar.gz). The original archive is retained with its locally calculated SHA256; the patch is applied in a fresh extraction. Class W/A/B/C all use -mcmodel=medium -mlarge-data-threshold=1048576 for Fortran compilation and linking, resolving the section conflict observed for Class C on GCC 13.3. Build locally because -march=native depends on the node. Never rebuild during a resumable formal run. No third-party source archives or compiled binaries are tracked in Git.

## 4. Calibration and formal smoke

```bash
python3 hpc_collect.py calibrate --only NB07 JC07 BT01 BT04 --out runs/calibration_smoke
cat runs/calibration_smoke/cell_metrics.csv
python3 hpc_collect.py calibrate --out runs/calibration_all
cat runs/calibration_all/cell_metrics.csv
```

Calibration: 8-second cap, one unprofiled run per configuration; not formal data. All 36 passed on RTX3090. On other nodes verify duration, iteration count and numerical status. Preserve short or variable workloads; high CV is a warning, not a collection failure.

```bash
NODE="$(hostname -s)"
OUT="runs/${NODE}_HPC_V1"
bash collect.sh --only NB10 JC10 BT07 --out "$OUT" 2>&1 | tee logs/formal_smoke.log
python3 scripts/audit_pmu.py --out "$OUT"
```

Smoke is 15 formal cells (9 G, 6 D). Inspect the audit for exceptions, actual cadence and coverage. A 1 ms setting is nominal; lower effective rates are expected. On RTX3090 the smoke was around 193–198 Hz. The same output directory/settings must be used for formal resume.

## 5. Full collection and acceptance

```bash
set -o pipefail
NODE="$(hostname -s)"
OUT="runs/${NODE}_HPC_V1"
bash collect.sh --out "$OUT" 2>&1 | tee -a logs/formal_full.log
python3 hpc_collect.py summary --out "$OUT"
python3 scripts/audit_pmu.py --out "$OUT" | tee logs/pmu_audit_full.log
find "$OUT" -path '*/D[0-9][0-9]/profile.sqlite' | wc -l
find "$OUT" -path '*/*/iterations.csv' | wc -l
cat /proc/sys/kernel/perf_event_paranoid
du -sh "$OUT"
```

Expected: 180/180 formal cells, 108 G + 72 D, 72 SQLite profiles, 180 timing files, no audit exceptions. Stream count depends on the CPUs enumerated by the profiler (8064 on a 16-logical-CPU worker: 72 × 16 × 7). Inspect pmu_cadence.csv for missing or low-coverage streams even if ERRORS=0. Successful cells are skipped on resume; failed cells are archived and retried. Run config, code and binary hashes must match. Do not overwrite another node's dataset. Use a normal account with sudo, not sudo bash collect.sh. PMU permissions are temporarily changed to 0 and restored at normal exit or INT/TERM; SIGKILL/power loss may prevent restoration. Verify afterward.

If Netdata is unavailable, optionally use --netdata '' from the first formal smoke and every resumed collection. Do not change the option mid-run. If an extremely short BT run lacks a process sample or PMU trace on a faster node, keep the failed evidence and review before changing the protocol. Do not synthesize missing data.

## 6. Export for offline analysis

```bash
NODE="$(hostname -s)"
OUT="runs/${NODE}_HPC_V1"
mkdir -p exports
git rev-parse HEAD > "$OUT/git_commit.txt"
ARCHIVE="exports/${NODE}_CPU_HPC_V1.tar.gz"
tar -czf "$ARCHIVE" README.md docs configs scripts workloads collect.sh hpc_collect.py telemetry.py bin third_party/NPB3.4.4.tar.gz third_party/NPB3.4.4.sha256 "$OUT" runs/calibration_smoke runs/calibration_all logs
(cd exports && sha256sum "${NODE}_CPU_HPC_V1.tar.gz" > "${NODE}_CPU_HPC_V1.tar.gz.sha256")
```

Transfer archive + checksum to the authorized analysis host; verify SHA256 there. Do not commit raw traces, host logs, binaries, external source archive or credentials. Git is for source, configuration and documentation; datasets remain separate.

## 7. Analysis

Use raw PMU intervals, process/node telemetry, independent G iteration labels, and D iteration timestamps only for offline oracle/period validation. Hardware-only inputs must exclude application timing, algorithm ID and problem size. Compare 2/5/10/20/30-second causal prefixes only if available; no padding or upsampling claims. Preserve the difference between nominal 1 ms and actual sample cadence. See [protocol and limitations](docs/protocol.md) and [RTX3090 validation record](docs/rtx3090-validation.md).
