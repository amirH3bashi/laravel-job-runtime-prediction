#!/usr/bin/env bash
# Live scheduling comparison on a real Laravel worker.
#
# FIFO arm: one queue, arrival order.
# SJF arm : three priority queues consumed in order short,medium,long, the closest approximation to
#           shortest-job-first that stock Laravel supports.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="${APP_DIR:-$HERE/../laravel-app}"
DB="${BENCH_DB:-queuebench}"
PHP="${PHP_BIN:-php}"

cd "$APP"

run_arm() {
  local arm=$1 run=$2
  mysql -u root "$DB" -e "truncate table jobs; truncate table failed_jobs;"

  if [ "$arm" = "sjf" ]; then
    queues="short,medium,long"
  else
    queues="default"
  fi

  "$PHP" artisan bench:dispatch --run="$run" --arm="$arm" --n=180 --seed=7 >/dev/null
  "$PHP" artisan queue:work --queue="$queues" --stop-when-empty --tries=1 --sleep=0 >/dev/null 2>&1
  echo "done $run"
}

for rep in 1 2 3 4 5; do
  if [ $((rep % 2)) -eq 1 ]; then
    run_arm fifo "fifo-r$rep"
    run_arm sjf  "sjf-r$rep"
  else
    run_arm sjf  "sjf-r$rep"
    run_arm fifo "fifo-r$rep"
  fi
done

echo "all batches complete"
