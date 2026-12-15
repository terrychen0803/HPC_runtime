# Deployment notes

Use a new clone (or `git pull --ff-only` only in a clean source checkout with no old run configs). Preserve all original V1/V2/V3 data and build folders. Reference is the RTX3090 i9-11900; no GPU is needed for the CPU workloads. Set `NSYS_BIN` to the actual executable; preflight prints version and event help. Run on an unrestricted host, not inside a CPU-limited pod. Compare help IDs 0–6 to the reference PMU names; SQLite validation is mandatory. Different Nsight versions, CPU architectures and hybrid core types must be recorded and evaluated separately. GB10/ARM is not certified by this x86 build. 

First run MG I300; if it exceeds 35 s, retain failed evidence, do not call it a successful complete run. Recollect in a new directory with longer G/D caps if needed (record deviation). If it completes under 10 s, retain the observation warning and report prediction coverage honestly. A finite residual alone does not establish correctness. Compare early/middle/late time and residual across G/D; verify frozen M3h on new traces. 

For interruption, check `cat /proc/sys/kernel/perf_event_paranoid`; restore the prior value only with permission if trap could not run. `package.sh` checks the full expected cell matrix, PMU counts and startup pin audit, includes sources, build metadata, source archive and selected runs. It does not delete or modify previous datasets.
