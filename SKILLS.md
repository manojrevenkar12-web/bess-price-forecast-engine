# SKILLS.md

Repeatable tasks in this repository.

## Add a new month of SMARD data
1. Export the same five categories from smard.de (Downloadcenter, Deutschland/Luxemburg, quarter-hour, CSV) and put them
   with the old ones in the raw folder.
2. `bpfe ingest`. Read `reports/data_audit.json` for new gaps or flat lines.
3. The locked held-out set does not change. New months are a new held-out set: move `split.heldout_from`, write a new
   contract, delete nothing, and run `bpfe heldout` under a new lock.

## Try a new model
1. Add it to `forecast/models.py` with `fit` and `predict` returning quantile columns, and to `predict_bases` and
   `derive` in `lab/study.py` with a label in `LABELS`.
2. Run `bpfe dev` and compare it on revenue per MW, not only MAE. Keep it only if its paired bootstrap interval against
   the current engine excludes zero on dev. Never look at held-out to decide.

## Add a gate check
1. Add the check to `check_day` in `data/quality.py` with the action it implies (`drop_fundamentals` or `drop_d1_prices`).
2. Add the failure it catches to `lab/faults.py` and a test in `tests/test_quality.py` that it is caught, plus the clean
   false-alarm test.
3. Run `bpfe dev`; the fault study shows what the check saves and what its false alarms cost.

## Run the desk locally
1. `POSTGRES_PASSWORD=... docker compose -f deploy/docker-compose.yml up -d postgres grafana`
2. `bpfe stage --store data/store`, then
   `bpfe daily --date 2026-11-01 --until 2026-11-30 --store data/store --sink postgresql://bpfe:...@localhost:5432/bpfe`
3. Open Grafana on http://localhost:3000, dashboard "Battery price forecast desk".
