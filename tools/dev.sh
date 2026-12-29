#!/usr/bin/env bash
# Build and test driver. Runs on Linux; from Windows use `tools/w <args>` (goes through WSL).
#   dev.sh build            the Python package in place: the engine without core/sharp (see tools/stage.py)
#   dev.sh check | test [blood test args]
#   dev.sh py ARGS...       python with turboimg importable
#   dev.sh oracle [pytest args]     our kernels against real Pillow
#   dev.sh pillow [pytest args]     upstream Pillow tests against turboimg
#   dev.sh bench ARGS...    benchmarks, one at a time machine-wide
#   dev.sh node-build       the Node package in bindings/node (engine, connector, dist)
#   dev.sh sharp [files]    sharp's own unit tests against the Node package
#   dev.sh node-bench ARGS  benchmarks/sharp_bench.mjs, one at a time machine-wide
#   dev.sh node ARGS...     node with the paths above set
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"
PY="${TI_PYTHON:-$HOME/ti/venv/bin/python}"
export PILLOW_SRC="${PILLOW_SRC:-$HOME/ti/pillow-src}" SHARP_SRC="${SHARP_SRC:-$HOME/ti/sharp-src}"
export PYTHONPATH="$PWD/bindings/python" PYTHONDONTWRITEBYTECODE=1
cmd="${1:-build}"; shift || true
case "$cmd" in
  build)
    mkdir -p build
    root="$PWD"
    python3 tools/stage.py > /dev/null
    (cd build/python-engine && blood build turboimg --emit cdylib --emit-header "$root/build/turboimg.h" -o "$root/build/libturboimg.so" "$@")
    python3 tools/genabi.py build/turboimg.h bindings/python/turboimg/_abi.py -
    "${CC:-clang}" -O2 -Wall -Wextra -shared -fPIC -fvisibility=hidden -fno-strict-aliasing \
      bindings/python/src/connector.c -o build/_connector.abi3.so
    mv build/_connector.abi3.so bindings/python/turboimg/_connector.abi3.so
    cp build/libturboimg.so bindings/python/turboimg/libturboimg.so.new
    mv bindings/python/turboimg/libturboimg.so.new bindings/python/turboimg/libturboimg.so ;;
  check) blood check "$@"; ;;
  test) blood test "$@" ;;
  py) exec "$PY" "$@" ;;
  oracle) [ $# -gt 0 ] || set -- tests/oracle; exec "$PY" -m pytest -q -p no:cacheprovider "$@" ;;
  pillow) exec "$PY" tests/run_pillow_suite.py "$@" ;;
  fb-pillow) TI_FALLBACK=1 exec "$PY" tests/run_pillow_suite.py "$@" ;;
  fb-oracle) [ $# -gt 0 ] || set -- tests/oracle; TI_FALLBACK=1 exec "$PY" -m pytest -q -p no:cacheprovider "$@" ;;
  fb-bench) export TI_FALLBACK=1; exec flock /tmp/turboimg-bench.lock "$PY" "$@" ;;
  node-build)
    mkdir -p build
    blood build turboimg --emit cdylib --emit-header build/turboimg-node.h -o build/libturboimg-node.so "$@"
    python3 tools/genabi.py build/turboimg-node.h - bindings/node/lib/abi.json
    out="bindings/node/build/$(node -p 'process.platform + "-" + process.arch')"
    mkdir -p "$out"
    cc -O2 -Wall -Wextra -shared -fPIC -I"$(dirname "$(readlink -f "$(command -v node)")")/../include/node" \
      -DNAPI_VERSION=8 bindings/node/src/addon.c -o "$out/turboimg.node" -ldl
    cp build/libturboimg-node.so "$out/libturboimg.so.new"
    mv "$out/libturboimg.so.new" "$out/libturboimg.so"
    [ -d bindings/node/node_modules ] || (cd bindings/node && npm install --omit=dev --ignore-scripts --no-package-lock --no-audit --no-fund)
    node bindings/node/scripts/build.mjs ;;
  sharp)
    export SHARP_TEST_MODULES="${SHARP_TEST_MODULES:-$PWD/build/sharp-tests/node_modules}"
    [ -d "$SHARP_TEST_MODULES" ] || npm install --prefix build/sharp-tests --ignore-scripts --no-audit --no-fund \
      @img/colour@1 detect-libc@2 exif-reader@2 icc@4 semver@7 yauzl@3
    exec node tests/run_sharp_suite.mjs "$@" ;;
  node-bench) exec flock /tmp/turboimg-bench.lock node benchmarks/sharp_bench.mjs "$@" ;;
  node) exec node "$@" ;;
  bench) exec flock /tmp/turboimg-bench.lock "$PY" "$@" ;;
  blood) exec blood "$@" ;;
  sh) exec bash "$@" ;;
  *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
