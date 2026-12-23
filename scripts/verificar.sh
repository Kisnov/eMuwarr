#!/usr/bin/env bash
# One command to check the repo before a push.
#
#   scripts/verificar.sh --rapid    ruff (E9,F), tsc, the i18n tests and the architecture guards (~1 min)
#   scripts/verificar.sh --complet  everything CI runs: backend, Uploadrr and frontend suites (~6 min on 4 cores)
#
# --rapid is what the opt-in pre-push hook runs (`git config core.hooksPath .githooks`). It skips a part whose tools
# are not installed (no ruff, no frontend/node_modules) with a warning instead of failing, so the hook never blocks a
# push on a machine that was never set up; --complet fails instead. Backend tests need Linux (hardlinks, mediainfo,
# mkvtoolnix): see “Local checks” in docs/verification.md.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 2

modo="${1:---rapid}"
case "$modo" in
  --rapid|--complet) ;;
  -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
  *) echo "Uso: scripts/verificar.sh [--rapid|--complet]" >&2; exit 2 ;;
esac

python_bin="${PYTHON:-}"
if [ -z "$python_bin" ]; then
  # The one with the app's dependencies: in the cloud `python` has them and the system's `python3` doesn't.
  for candidato in python3 python; do
    if "$candidato" -c 'import fastapi' >/dev/null 2>&1; then python_bin="$candidato"; break; fi
  done
  if [ -z "$python_bin" ]; then
    if python3 -c 'import sys' >/dev/null 2>&1; then python_bin=python3; else python_bin=python; fi
  fi
fi

fallos=()
saltados=()

paso() {  # paso <name> <command…>: runs it, remembers a failure, never stops the run
  local nombre="$1"; shift
  printf '\n==> %s\n' "$nombre"
  local inicio=$SECONDS
  if "$@"; then
    printf '    ok (%ss)\n' "$((SECONDS - inicio))"
  else
    printf '    FALLA (%ss)\n' "$((SECONDS - inicio))"
    fallos+=("$nombre")
  fi
}

falta() {  # falta <name> <reason>: a missing tool skips in --rapid and fails in --complet
  if [ "$modo" = "--rapid" ]; then
    printf '\n==> %s: saltado (%s)\n' "$1" "$2"
    saltados+=("$1")
  else
    printf '\n==> %s: FALLA (%s)\n' "$1" "$2"
    fallos+=("$1")
  fi
}

tiene_python_mod() { "$python_bin" -c "import $1" >/dev/null 2>&1; }

ruff_bin=""
if command -v ruff >/dev/null 2>&1; then
  ruff_bin="ruff"
elif tiene_python_mod ruff; then
  ruff_bin="$python_bin -m ruff"
fi

# Ruff: what CI checks (syntax errors and pyflakes), app and Uploadrr.
if [ -n "$ruff_bin" ]; then
  paso "ruff (E9,F)" $ruff_bin check --select E9,F --quiet .
  paso "ruff uploadrr (E9,F)" $ruff_bin check --select E9,F --quiet uploadrr/src uploadrr/upload.py
  paso "ruff uploadrr tests" $ruff_bin check --select E9,F63,F7,F82 --quiet uploadrr/tests
else
  falta "ruff" "pip install ruff==0.17.3"
fi

if [ "$modo" = "--rapid" ]; then
  # The tests that catch what agents and reviews keep missing: i18n entries and the architecture guards.
  guardas=(
    tests/test_i18n*.py
    tests/test_una_sola_puerta_a_settings.py
    tests/test_web_no_habla_sql.py
    tests/test_copias_frontend.py
    tests/test_frontend_anillo_foco.py
    tests/test_dependencia_legacy.py
    tests/test_complete_trackers.py
    tests/test_tracker_special_cases.py
    tests/test_tracker_definition.py
    tests/test_limitador_compartido.py
    tests/test_cliente_unit3d.py
    tests/test_web_abre_la_base.py
    tests/test_logs_en_espanol.py
    tests/test_nombres_en_comprensiones.py
  )
  if tiene_python_mod pytest && tiene_python_mod fastapi; then
    paso "pytest i18n y guardas" "$python_bin" -m pytest -q -p no:cacheprovider "${guardas[@]}"
  else
    falta "pytest i18n y guardas" "pip install -c constraints.txt -e \".[web,dev]\""
  fi
  if [ -d frontend/node_modules ]; then
    paso "tsc" bash -c 'cd frontend && npx --no-install tsc --noEmit'
    paso "vitest i18n" bash -c 'cd frontend && npx --no-install vitest run src/i18n'
  else
    falta "frontend (tsc, vitest i18n)" "cd frontend && npm ci"
  fi
else
  # The same coverage floors as ci.yml: 78 % for the app, 55 % for Uploadrr. One process per core, as in CI,
  # if pytest-xdist is installed.
  procesos=""
  if tiene_python_mod xdist; then procesos="-n logical"; fi
  if tiene_python_mod pytest && tiene_python_mod pytest_cov && tiene_python_mod fastapi; then
    paso "pytest backend" "$python_bin" -m pytest tests -q $procesos -p no:cacheprovider --ignore=tests/browser --cov=emuwarez_uploadrr \
      --cov-report= --cov-fail-under=78
  else
    falta "pytest backend" "pip install -c constraints.txt -e \".[web,dev]\""
  fi
  if tiene_python_mod pytest && tiene_python_mod pytest_cov && (cd uploadrr && "$python_bin" -c 'import yaml' >/dev/null 2>&1); then
    paso "compileall uploadrr" bash -c "cd uploadrr && $python_bin -m compileall -q ."
    paso "pytest uploadrr" bash -c "cd uploadrr && $python_bin -m pytest tests -q $procesos -p no:cacheprovider --cov=src --cov-report= --cov-fail-under=55"
  else
    falta "pytest uploadrr" "cd uploadrr && pip install -r requirements.txt pytest pytest-cov pytest-xdist"
  fi
  if [ -d frontend/node_modules ]; then
    paso "tsc" bash -c 'cd frontend && npx --no-install tsc --noEmit'
    paso "eslint" bash -c 'cd frontend && npm run --silent lint'
    paso "vitest" bash -c 'cd frontend && npx --no-install vitest run'
    paso "vite build" bash -c 'cd frontend && npx --no-install vite build --logLevel warn'
    if tiene_python_mod playwright; then  # after the build, which is what the browser opens
      paso "browser" "$python_bin" -m pytest tests/browser -q $procesos -p no:cacheprovider
    else
      falta "browser" "pip install -c constraints.txt -e \".[web,dev,browser]\""
    fi
  else
    falta "frontend" "cd frontend && npm ci"
  fi
fi

echo
if [ ${#saltados[@]} -gt 0 ]; then
  echo "Saltado: ${saltados[*]}"
fi
if [ ${#fallos[@]} -gt 0 ]; then
  echo "Falla: ${fallos[*]}"
  exit 1
fi
echo "Todo bien ($modo)."
