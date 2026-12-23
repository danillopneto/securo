#!/usr/bin/env bash
# Run on this machine what .github/workflows/ci.yml runs on GitHub.
#
# The fork does not use GitHub Actions (GitHub disables workflows on forks),
# so this is the check before a merge. From the repository root, on the
# branch to merge, with its work committed:
#
#   ./scripts/ci-local.sh          # quick: only what the branch changed
#   ./scripts/ci-local.sh full     # everything, as GitHub's CI on main
#
# Quick compares HEAD with its merge base on origin/main and, like CI's
# changes.py, skips the areas it did not touch. Within an area, lint and
# type checks cover everything (they are cheap), but tests are only those
# the change can reach: changed backend tests plus those importing a changed
# module, and `vitest --changed` (which follows imports) on the frontend.
# A change to shared ground (core, models, migrations, the income/expense
# filters, test setup, dependencies, CI itself) runs the full suite of that
# area. Only full checks the 60% coverage floor, which needs every test.
#
# Every step runs in a Linux container on the committed HEAD, as on GitHub:
# a Windows checkout has CRLF endings, refuses some file names, and type
# checks against Windows. Needs only Docker and Git. Package caches live in
# Docker volumes (securo-ci-*), so only the first run downloads everything.
# Stops at the first failing step.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
MODE="${1:-quick}"
[[ "$MODE" == quick || "$MODE" == full ]] || { echo "usage: $0 [quick|full]" >&2; exit 2; }
export MSYS_NO_PATHCONV=1

# Kept in step with .github/workflows/ci.yml.
PY_IMAGE="ghcr.io/astral-sh/uv:0.13.15-python3.14-trixie"
NODE_IMAGE="node:22"
PG_IMAGE="pgvector/pgvector:pg16"
NET="securo-ci-local"
PG_NAME="securo-ci-local-pg"
TEST_NAME="securo-ci-local-tests"

step() { printf '\n\033[1;34m== %s\033[0m\n' "$*"; }

cleanup() {
  docker rm -f "$PG_NAME" "$TEST_NAME" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT

if ! git diff --quiet HEAD; then
  echo "Note: uncommitted changes are not checked; only HEAD $(git rev-parse --short HEAD) is." >&2
fi

# --- What to run -------------------------------------------------------------
RUN_REPO=true RUN_BACKEND=true RUN_FRONTEND=true RUN_HELM=true
BACKEND_FULL=true FRONTEND_FULL=true
BASE=""
if [[ "$MODE" == quick ]]; then
  git fetch -q origin main 2>/dev/null || true
  BASE="$(git merge-base origin/main HEAD)"
  mapfile -t CHANGED < <(git diff --name-only --no-renames "$BASE" HEAD)
  if ((${#CHANGED[@]} == 0)); then
    echo "Nothing changed against origin/main."; exit 0
  fi
  RUN_REPO=false RUN_BACKEND=false RUN_FRONTEND=false RUN_HELM=false
  BACKEND_FULL=false FRONTEND_FULL=false
  for f in "${CHANGED[@]}"; do
    case "$f" in
      backend/app/core/*|backend/app/models/*|backend/alembic/*|backend/tests/conftest.py|\
      backend/app/services/_query_filters.py|backend/app/main.py|backend/pyproject.toml|backend/uv.lock|\
      backend/.python-version)
        RUN_BACKEND=true BACKEND_FULL=true ;;
      backend/*) RUN_BACKEND=true ;;
      frontend/src/test/*|frontend/src/main.tsx|frontend/src/App.tsx|frontend/package.json|\
      frontend/package-lock.json|frontend/vite*.ts|frontend/vitest*.ts|frontend/tsconfig*.json)
        RUN_FRONTEND=true FRONTEND_FULL=true ;;
      frontend/*) RUN_FRONTEND=true ;;
      charts/securo/*) RUN_HELM=true ;;
      README.md|AGENTS.md|CONTRIBUTING.md|CODE_OF_CONDUCT.md|SECURITY.md|LICENSE|docs/*.md|docs/*/*.md) ;;
      scripts/ci-local.sh) RUN_REPO=true ;;  # this script: its own run is the test
      *) # CI, scripts and anything shared: everything, as CI does.
        RUN_REPO=true RUN_BACKEND=true RUN_FRONTEND=true RUN_HELM=true
        BACKEND_FULL=true FRONTEND_FULL=true ;;
    esac
  done
  # Docs cite paths (check_doc_paths.py) and migrations form a chain: cheap, so
  # whenever backend or docs change.
  for f in "${CHANGED[@]}"; do
    [[ "$f" == backend/* || "$f" == docs/* || "$f" == AGENTS.md ]] && RUN_REPO=true
  done
  echo "Changed since $(git rev-parse --short "$BASE"): ${#CHANGED[@]} files"
fi

# Backend tests a quick run picks: changed tests, plus tests importing a
# changed module of app/ (by its module name).
BACKEND_TESTS=""
if [[ "$RUN_BACKEND" == true && "$BACKEND_FULL" == false ]]; then
  declare -A picked=()
  for f in "${CHANGED[@]}"; do
    case "$f" in
      backend/tests/*.py)
        [[ -f "$f" ]] && picked["${f#backend/}"]=1 ;;
      backend/app/*.py)
        mod="$(basename "$f" .py)"
        [[ "$mod" == __init__ ]] && mod="$(basename "$(dirname "$f")")"
        while IFS= read -r t; do picked["${t#backend/}"]=1; done < <(
          grep -lE "^\s*(from|import) app(\.[a-z_0-9]+)*\.${mod}\b|^\s*from app(\.[a-z_0-9]+)* import .*\b${mod}\b" \
            backend/tests/*.py backend/tests/*/*.py 2>/dev/null || true)
        ;;
    esac
  done
  BACKEND_TESTS="${!picked[*]}"
  if [[ -z "$BACKEND_TESTS" ]]; then
    echo "No backend test reaches the change; running the full backend suite to be safe."
    BACKEND_FULL=true
  fi
fi

echo "Plan ($MODE): repo=$RUN_REPO backend=$RUN_BACKEND$([[ $RUN_BACKEND == true && $BACKEND_FULL == false ]] && echo ' (affected tests)') frontend=$RUN_FRONTEND$([[ $RUN_FRONTEND == true && $FRONTEND_FULL == false ]] && echo ' (affected tests)') helm=$RUN_HELM"

# --- Helpers -----------------------------------------------------------------
# Run a shell script in a container, on a fresh copy of HEAD at /w.
in_container() {
  local image="$1" script="$2"; shift 2
  git archive --format=tar HEAD |
    docker run --rm -i "$@" "$image" sh -ec "mkdir -p /w && cd /w && tar xf - && $script"
}
# A clone of this repository at /tmp/r on HEAD, for steps that need git
# history. The clone reads the git directory that holds the objects, mounted
# at /repo: in a worktree (.claude/worktrees/<name>) the checkout's .git is a
# file naming a host path the container cannot follow, while the shared git
# directory is a whole repository on its own.
GIT_DIR_HOST="$(cd "$(git rev-parse --git-common-dir)" && pwd)"
HEAD_SHA="$(git rev-parse HEAD)"
CLONE='git config --global --add safe.directory "*"
  git config --global user.email ci@localhost && git config --global user.name ci
  git config --global core.autocrlf false
  git clone -q --no-checkout /repo /tmp/r && cd /tmp/r && git checkout -q '"$HEAD_SHA"

# --- Steps -------------------------------------------------------------------
if [[ "$RUN_REPO" == true ]]; then
  step "Repo checks (changes, fast lane, migration chain, doc paths, installer, nginx)"
  docker run --rm -v "$GIT_DIR_HOST:/repo:ro" python:3.13 sh -ec "$CLONE
    python3 .github/ci/test_changes.py
    python3 backend/scripts/check_migration_chain.py
    python3 .github/ci/check_doc_paths.py
    python3 .github/ci/test_install_sh.py
    python3 .github/ci/test_nginx_conf.py"
  docker run --rm -v "$GIT_DIR_HOST:/repo:ro" "$NODE_IMAGE" sh -ec "$CLONE
    node .github/ci/test_fast_lane.mjs"
fi

if [[ "$RUN_HELM" == true ]]; then
  step "Helm lint and strategy"
  docker run --rm -v "$ROOT/charts:/charts:ro" alpine/helm:3 lint /charts/securo
  # The strategy test renders the chart, so it runs where helm is, with Python added.
  docker run --rm --entrypoint sh -v "$GIT_DIR_HOST:/repo:ro" alpine/helm:3 -ec "apk add -q --no-cache python3 git
    $CLONE
    python3 .github/ci/test_helm_strategy.py"
fi

if [[ "$RUN_BACKEND" == true ]]; then
  step "PostgreSQL for the *_postgres.py tests"
  cleanup
  docker network create "$NET" >/dev/null
  # In memory and without fsync: the tests create and drop a database each,
  # and every DROP DATABASE forces a checkpoint that takes minutes on
  # Docker Desktop's disk. The data is thrown away at the end anyway.
  docker run -d --name "$PG_NAME" --network "$NET" -e POSTGRES_USER=securo_test \
    -e POSTGRES_PASSWORD=securo_test -e POSTGRES_DB=securo_test \
    --tmpfs /var/lib/postgresql/data:rw,size=4g --shm-size=1g "$PG_IMAGE" \
    -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c max_connections=300 >/dev/null
  until docker exec "$PG_NAME" pg_isready -h 127.0.0.1 -U securo_test -d securo_test >/dev/null 2>&1; do sleep 1; done

  if [[ "$BACKEND_FULL" == true ]]; then
    step "Backend lint, type check and every test with coverage (floor 60%)"
    TESTS="--cov=app --cov-report="
    AFTER='uv run --no-sync coverage report --fail-under=60 | tail -1'
  else
    step "Backend lint, type check and the tests the change reaches"
    echo "$BACKEND_TESTS" | tr ' ' '\n' | sort | sed 's/^/  /'
    TESTS="$BACKEND_TESTS"
    AFTER='true'
  fi
  in_container "$PY_IMAGE" "
    cd backend
    export UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/venv
    uv sync --locked --all-extras -q
    uv run --no-sync ruff check .
    uv run --no-sync ty check .
    # The tests run as an ordinary user, as on GitHub. As root, the plugin
    # runner's sandbox switches each plugin to a uid of its own, which can't
    # reach pytest's tmp_path (under /tmp/pytest-of-root, 0700), so every
    # plugin call fails with the plugin's own module not found.
    useradd -m ci && chown -R ci:ci /w
    setpriv --reuid=ci --regid=ci --init-groups env HOME=/home/ci PATH=/venv/bin:\$PATH \
      POSTGRES_TEST_URL=postgresql+asyncpg://securo_test:securo_test@$PG_NAME:5432/securo_test \
      pytest -n auto --dist loadfile -ra -W error -q $TESTS
    $AFTER" \
    --name "$TEST_NAME" --network "$NET" -v securo-ci-uv-cache:/root/.cache/uv
fi

if [[ "$RUN_FRONTEND" == true ]]; then
  # As many workers as GitHub's 4-core runner: with one per core of a large
  # machine, the jsdom tests starve each other and some pass their 5s timeout.
  if [[ "$FRONTEND_FULL" == true ]]; then
    step "Frontend lint, build and every test"
    VITEST="npx vitest run --maxWorkers=4"
  else
    step "Frontend lint, build and the tests the change reaches"
    VITEST="npx vitest run --maxWorkers=4 --changed $BASE --passWithNoTests"
  fi
  # A clone, not an archive: `vitest --changed` reads git.
  docker run --rm -v "$GIT_DIR_HOST:/repo:ro" -v securo-ci-npm-cache:/root/.npm "$NODE_IMAGE" sh -ec "$CLONE
    cd frontend
    npm ci --no-audit --no-fund --loglevel=error
    npm run lint -- --max-warnings=0
    npm run build
    $VITEST"
fi

step "Local CI passed ($MODE)"
