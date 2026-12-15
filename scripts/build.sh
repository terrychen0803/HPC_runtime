#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
[[ $(uname -m) == x86_64 ]] || { echo "Reference build is x86_64 only; ARM needs a separate validated port"; exit 1; }
if [[ -d runs ]] && [[ -n $(find runs -name run_config.json -print -quit) ]]; then
    echo "Formal dataset exists; refuse rebuild in this directory"; exit 1
fi
mkdir -p bin third_party logs/build_patches logs/smoke
archive="$ROOT/third_party/NPB3.4.4.tar.gz"
if [[ ! -s "$archive" ]]; then
    if [[ -n ${NPB_ARCHIVE:-} ]]; then
        cp "$NPB_ARCHIVE" "$archive.part"
    else
        curl -fL --retry 2 https://www.nas.nasa.gov/assets/npb/NPB3.4.4.tar.gz -o "$archive.part"
    fi
    mv "$archive.part" "$archive"
fi
if [[ -f third_party/NPB3.4.4.sha256 ]]; then sha256sum -c third_party/NPB3.4.4.sha256; fi
sha256sum third_party/NPB3.4.4.tar.gz > third_party/NPB3.4.4.sha256
cc -O3 -c workloads/timing.c -o bin/timing.o
work=$(mktemp -d "$ROOT/third_party/build.XXXXXX")
tar -xzf "$archive" -C "$work"
mapfile -t dirs < <(find "$work" -type d -name NPB3.4-OMP)
[[ ${#dirs[@]} == 1 ]] || { echo 'NPB OpenMP source not found'; exit 1; }
npb=${dirs[0]}
python3 scripts/patch_bt.py "$npb"
python3 scripts/patch_multiphase.py "$npb" "$ROOT/logs/build_patches"
cp "$npb/config/make.def.template" "$npb/config/make.def"
flags='-O3 -march=native -fopenmp -mcmodel=medium -mlarge-data-threshold=1048576'
linkflags="-O3 -fopenmp -mcmodel=medium -mlarge-data-threshold=1048576 $ROOT/bin/timing.o"
for spec in bt:S bt:A bt:B bt:C sp:S lu:S mg:S sp:A sp:B sp:C lu:A lu:B lu:C mg:B mg:C; do
    alg=${spec%:*}; cls=${spec#*:}
    echo "===== BUILD ${alg}.${cls} ====="
    make -C "$npb" clean
    make -C "$npb" "$alg" CLASS="$cls" F77=gfortran FC=gfortran FLINK=gfortran FFLAGS="$flags" FLINKFLAGS="$linkflags" F_LIB='-lm'
    cp "$npb/bin/$alg.$cls.x" "bin/$alg.$cls.x"
done
# Make the same source and build options inspectable later.
printf '%s\n' "$npb" > third_party/build_source_path.txt
printf 'FFLAGS=%s\nFLINKFLAGS=%s\n' "$flags" "$linkflags" > logs/build_flags.txt
sha256sum bin/{bt.S,bt.A,bt.B,bt.C,sp.A,sp.B,sp.C,lu.A,lu.B,lu.C,mg.B,mg.C,sp.S,lu.S,mg.S}.x > bin/SHA256SUMS
sha256sum -c bin/SHA256SUMS
python3 scripts/smoke_new.py ${WORKLOAD_CPU:+--cpu "$WORKLOAD_CPU"}
echo '===== BUILD + NEW ALGORITHM SMOKE PASS ====='
