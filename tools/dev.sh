#!/usr/bin/env bash
# Build and test driver. Runs on Linux; from Windows use `tools/w <args>` (goes through WSL).
#   dev.sh build            build/libturboimg.so + header + python ABI table
#   dev.sh check | test [blood test args]
#   dev.sh py ARGS...       python with turboimg importable
#   dev.sh oracle [pytest args]     our kernels against real Pillow
#   dev.sh pillow [pytest args]     upstream Pillow tests against turboimg
#   dev.sh bench ARGS...    benchmarks, one at a time machine-wide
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
    blood build turboimg --emit cdylib --emit-header build/turboimg.h -o build/libturboimg.so "$@"
    python3 tools/genabi.py build/turboimg.h bindings/python/turboimg/_abi.py bindings/node/lib/abi.json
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
  bench) exec flock /tmp/turboimg-bench.lock "$PY" "$@" ;;
  blood) exec blood "$@" ;;
  sh) exec bash "$@" ;;
  *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
