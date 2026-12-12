#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p bin third_party
ROOT=$PWD
cc -O3 -c workloads/timing.c -o bin/timing.o
g++ -O3 -march=native -fopenmp -std=c++17 workloads/hpc.cpp bin/timing.o -o bin/hpc
if [[ ${1:-} == --local-only ]]; then exit 0; fi
archive=third_party/NPB3.4.4.tar.gz
if [[ ! -f $archive ]]; then
  curl -fL --retry 2 https://www.nas.nasa.gov/assets/npb/NPB3.4.4.tar.gz -o "$archive.part"
  mv "$archive.part" "$archive"
fi
sha256sum "$archive" > third_party/NPB3.4.4.sha256
# Fresh extraction each build; leave original archive intact.
work=$(mktemp -d "$ROOT/third_party/build.XXXXXX")
tar -xzf "$archive" -C "$work"
mapfile -t dirs < <(find "$work" -type d -name NPB3.4-OMP)
[[ ${#dirs[@]} == 1 ]] || { echo 'NPB OpenMP source not found'; exit 1; }
npb=${dirs[0]}
python3 scripts/patch_bt.py "$npb"
cp "$npb/config/make.def.template" "$npb/config/make.def"
for cls in W A B C; do
  make -C "$npb" clean
  make -C "$npb" bt CLASS="$cls" \
    F77=gfortran FC=gfortran FLINK=gfortran \
    FFLAGS='-O3 -march=native -fopenmp -mcmodel=medium -mlarge-data-threshold=1048576' \
    FLINKFLAGS="-O3 -fopenmp -mcmodel=medium -mlarge-data-threshold=1048576 $ROOT/bin/timing.o" \
    F_LIB='-lm'
  cp "$npb/bin/bt.$cls.x" "bin/bt.$cls.x"
done
sha256sum bin/hpc bin/bt.*.x > bin/SHA256SUMS
printf '%s\n' "$npb" > third_party/build_source_path.txt
