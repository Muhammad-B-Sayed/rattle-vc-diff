# Short copy and literal tests

These two byte streams exercise small ADD/COPY pairs and short consecutive
ADDs. The file adapters map both inputs before calling the unmodified decoders.
Each process writes a fresh file. The runner checks every output digest, pins
one CPU, rotates the order, and excludes one warmup per program.
All three programs read the same inputs from tmpfs.

Use the [library build](../library/README.md) with Zig enabled to populate
the input cache. Use Zig 0.16.0 and GCC with one LTO worker.

```sh
mkdir -p build/v02/short/encodings
cp benchmarks/library/{zaza,libzaza}.zig build/v02/short/
cp benchmarks/short/file.c build/v02/short/
cp build/v02/library-cache/{boolean.h,retro_common_api.h,xdelta.zig} build/v02/short/
cp build/v02/library-cache/encoding_vcdiff.{h,c} build/v02/short/encodings/
(
  cd build/v02/short
  zig build-obj -j1 -O ReleaseFast -lc --dep libzaza -Mroot=zaza.zig -Mlibzaza=libzaza.zig -femit-bin=zaza.o
  gcc -O3 -flto=1 -DZAZA file.c zaza.o -o zaza
  gcc -O3 -flto=1 -I. file.c encodings/encoding_vcdiff.c -o retroarch
)
python3 -B benchmarks/short/run.py --rattle build/v02/verified/scalar \
  --zaza build/v02/short/zaza --retroarch build/v02/short/retroarch \
  --timer build/v02/time-one --output build/v02/short-results
```
