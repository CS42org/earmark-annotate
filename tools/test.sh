#!/usr/bin/env bash
# Runs the server tests in parallel: three processes per file (nine for phase9), twelve at once.  Usage: tools/test.sh [phase1 phase2 ...]
# To test with PostgreSQL:  APM_TEST_PG=postgresql+psycopg://user:password@127.0.0.1:5432 tools/test.sh
cd "$(dirname "$0")/../server" || exit 1
H="${APM_HOME:-$(cat ../tools/home.txt 2>/dev/null || echo "$PWD/../.home")}"  # the working folder, kept out of the project
for p in "$H/venv/Scripts/python.exe" "$H/venv/bin/python" python; do PY="${APM_PYTHON:-$p}"; [ -e "$PY" ] && break; done
export APM_REAL_MODELS="${APM_REAL_MODELS:-$H/models}"
export PYTHONDONTWRITEBYTECODE=1
want=("$@"); [ $# -eq 0 ] && want=($(ls tests/test_*.py | sed 's/.*test_//;s/\.py//'))
out=$(mktemp -d)
for n in "${want[@]}"; do parts=3; [ "$n" = phase9 ] && parts=9; for k in $(seq $parts); do
  while (( $(jobs -rp | wc -l) >= 12 )); do sleep 0.2; done
  (APM_PART=$k/$parts "$PY" -m pytest -q -p no:cacheprovider "tests/test_$n.py" >"$out/$n-$k" 2>&1; echo $? >"$out/$n-$k.code") &
done; done
wait
fail=0
for f in "$out"/*.code; do f="${f%.code}"; if [ "$(cat "$f.code")" = 0 ]; then echo "$(basename "$f"): $(tail -1 "$f")"; else fail=1; echo "== $(basename "$f")"; tail -60 "$f"; fi; done
rm -r "$out"; exit $fail
