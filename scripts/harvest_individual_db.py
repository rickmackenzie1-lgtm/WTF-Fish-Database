name: Build 93 Planetary Lazy-Load Databases (4-Week Self-Chaining & Monthly Delta Matrix)

on:
  schedule:
    # Automated 1st-of-the-Month Delta Upgrade Scrape (02:00 UTC) -> builds DB-89 + refreshes Live Species Radar & 12-Mo Calendars
    - cron: "0 2 1 * *"
  workflow_dispatch:
    inputs:
      target_dbs:
        description: "ALL | ALL_SPATIAL | ALL_BIO | ALL_CALENDARS | ALL_ANTITROLL | ALL_OUTREACH | ALL_HOTSPOTS | ALL_PIONEER | MONTHLY_DELTA | or DB IDs (e.g. DB-01,DB-12,DB-91)"
        required: true
        default: "ALL"
      batch_mode:
        description: "auto_all (drain all 8 global sector batches) | monthly_delta | full | or batch_1..batch_8"
        required: true
        default: "auto_all"
      exclude_private:
        description: "Purge private land & farm dams (retains paid public & pre-booked commercial venues)"
        required: true
        type: boolean
        default: true
      max_jobs_per_wave:
        description: "Wave chunk cap (24 default; <=240 to stay under GitHub's 256-job matrix cap) before auto-chaining next wave"
        required: true
        default: "24"
      auto_chain:
        description: "Automatically baton-pass & dispatch next wave until all selected DBs are DRAINED"
        required: true
        type: boolean
        default: true
      chain_depth:
        description: "Internal self-chaining wave counter (safety cap at 120 waves)"
        required: false
        default: "1"

permissions:
  contents: write
  actions: write

jobs:
  select-matrix:
    runs-on: ubuntu-latest
    outputs:
      has_work: ${{ steps.set-matrix.outputs.has_work }}
      remaining_after_wave: ${{ steps.set-matrix.outputs.remaining_after_wave }}
      total_pending: ${{ steps.set-matrix.outputs.total_pending }}
      effective_target_dbs: ${{ steps.set-matrix.outputs.effective_target_dbs }}
      effective_batch_mode: ${{ steps.set-matrix.outputs.effective_batch_mode }}
      effective_exclude_private: ${{ steps.set-matrix.outputs.effective_exclude_private }}
      matrix: ${{ steps.set-matrix.outputs.matrix }}
    steps:
      - name: Checkout repository for checkpoint inspection
        uses: actions/checkout@v4
        with:
          fetch-depth: 1

      - name: Build wave-chunked job matrix from 93-DB registry & per-shard checkpoints
        id: set-matrix
        shell: python
        env:
          EVENT_NAME: ${{ github.event_name }}
          INPUT_TARGET_DBS: ${{ github.event.inputs.target_dbs }}
          INPUT_BATCH_MODE: ${{ github.event.inputs.batch_mode }}
          INPUT_EXCLUDE_PRIVATE: ${{ github.event.inputs.exclude_private }}
          INPUT_MAX_WAVE: ${{ github.event.inputs.max_jobs_per_wave }}
        run: |
          import json, os
          from pathlib import Path

          event_name = os.environ.get("EVENT_NAME", "").strip()
          if event_name == "schedule":
              raw = "MONTHLY_DELTA"
              batch_mode = "monthly_delta"
              exclude_priv = "true"
              wave_cap = 30
          else:
              raw = (os.environ.get("INPUT_TARGET_DBS") or "ALL").strip().upper()
              batch_mode = (os.environ.get("INPUT_BATCH_MODE") or "auto_all").strip().lower()
              raw_priv = (os.environ.get("INPUT_EXCLUDE_PRIVATE") or "true").strip().lower()
              exclude_priv = "false" if raw_priv == "false" else "true"
              try:
                  wave_cap = max(1, min(240, int((os.environ.get("INPUT_MAX_WAVE") or "24").strip())))
              except ValueError:
                  wave_cap = 24

          bio_core = [f"DB-{i:02d}" for i in range(1, 12)] + [
              "DB-13", "DB-14", "DB-15", "DB-16", "DB-24",
              "DB-50", "DB-51", "DB-52", "DB-53", "DB-54",
              "DB-79", "DB-80", "DB-82", "DB-83", "DB-84", "DB-85"
          ]
          antitroll_packs = ["DB-73", "DB-74", "DB-75", "DB-76", "DB-77", "DB-78", "DB-81"]
          crowd_hotspots = ["DB-38", "DB-39", "DB-40"]
          spatial_core = [
              "DB-12", "DB-17", "DB-18", "DB-19", "DB-20", "DB-21", "DB-22", "DB-23",
              "DB-25", "DB-26", "DB-27", "DB-28", "DB-29", "DB-30", "DB-31", "DB-32",
              "DB-34", "DB-35", "DB-36", "DB-37", "DB-45",
              "DB-61", "DB-62", "DB-63", "DB-64", "DB-65", "DB-66"
          ]
          outreach_broker_clubs = [
              "DB-33", "DB-41", "DB-42", "DB-43", "DB-44", "DB-60", "DB-67", "DB-68", "DB-69"
          ]
          calendar_regs_foundations = [
              "DB-46", "DB-47", "DB-48", "DB-49", "DB-55", "DB-56", "DB-57",
              "DB-58", "DB-59", "DB-70", "DB-71", "DB-72", "DB-86", "DB-87", "DB-88"
          ]
          pioneer_router_delta = ["DB-90", "DB-91", "DB-92", "DB-93", "DB-89"]

          heavy_sharded_dbs = {
              "DB-12", "DB-17", "DB-18", "DB-19", "DB-20", "DB-21", "DB-22", "DB-23",
              "DB-27", "DB-28", "DB-29", "DB-30", "DB-31", "DB-32", "DB-33",
              "DB-34", "DB-35", "DB-36", "DB-37", "DB-41", "DB-42", "DB-43", "DB-44",
              "DB-45", "DB-61", "DB-62", "DB-63", "DB-64", "DB-65", "DB-66",
              "DB-67", "DB-68", "DB-69", "DB-78", "DB-91"
          }

          all_93_ordered = [f"DB-{i:02d}" for i in range(1, 94)]
          valid_93_set = set(all_93_ordered)

          group_map = {
              "ALL": all_93_ordered,
              "ALL_93": all_93_ordered,
              "ALL_SPATIAL": spatial_core + [d for d in outreach_broker_clubs if d != "DB-60"] + ["DB-78", "DB-91"],
              "ALL_BIO": bio_core,
              "ALL_ANTITROLL": antitroll_packs,
              "ALL_HOTSPOTS": crowd_hotspots,
              "ALL_OUTREACH": outreach_broker_clubs,
              "ALL_CALENDARS": calendar_regs_foundations,
              "ALL_PIONEER": pioneer_router_delta,
              "MONTHLY_DELTA": [
                  "DB-51", "DB-46", "DB-47", "DB-48", "DB-49", "DB-55", "DB-56", "DB-57",
                  "DB-58", "DB-70", "DB-71", "DB-72", "DB-86", "DB-87", "DB-88",
                  "DB-91", "DB-92", "DB-89", "DB-90"
              ],
          }

          if raw in group_map:
              selected_dbs = group_map[raw]
          else:
              selected_dbs = [x.strip() for x in raw.split(",") if x.strip()]
              unknown = [d for d in selected_dbs if d not in valid_93_set]
              if unknown:
                  raise ValueError(f"Unknown DB IDs requested: {unknown}. Valid range is DB-01..DB-93.")

          # Read isolated per-shard checkpoint files (zero git rebase conflict design)
          drained_keys = set()
          ckpt_dir = Path("data/packs/_checkpoints")
          if batch_mode == "auto_all" and raw != "MONTHLY_DELTA" and ckpt_dir.exists():
              for cf in ckpt_dir.glob("*.json"):
                  try:
                      meta = json.loads(cf.read_text(encoding="utf-8"))
                      if isinstance(meta, dict) and meta.get("status") == "DRAINED":
                          sk = meta.get("shard_key") or f"{meta.get('db_id')}::{meta.get('region')}"
                          drained_keys.add(sk)
                  except Exception as exc:
                      print(f"Warning: skipping unreadable checkpoint {cf}: {exc}")

          candidates = []
          for db_id in selected_dbs:
              if db_id in heavy_sharded_dbs and batch_mode != "monthly_delta":
                  for reg in ("OC-AS", "NA", "SA-AF", "EU-UK"):
                      shard_key = f"{db_id}::{reg}"
                      if shard_key not in drained_keys:
                          candidates.append({"db_id": db_id, "region": reg, "shard_key": shard_key})
              else:
                  shard_key = f"{db_id}::GLOBAL"
                  if shard_key not in drained_keys:
                      candidates.append({"db_id": db_id, "region": "GLOBAL", "shard_key": shard_key})

          total_pending = len(candidates)
          wave_slice = candidates[:wave_cap]
          remaining_after_wave = max(0, total_pending - len(wave_slice))

          include = []
          for idx, item in enumerate(wave_slice):
              stagger = 5 if (idx % 2 == 0) else 25
              include.append({
                  "db_id": item["db_id"],
                  "region": item["region"],
                  "shard_key": item["shard_key"],
                  "label": f"{item['db_id']} ({item['region']})",
                  "stagger": stagger,
              })

          has_work = "true" if len(include) > 0 else "false"
          matrix_json = json.dumps({"include": include})
          print(f"Total pending shards: {total_pending} | Wave slice: {len(include)} | Remaining after wave: {remaining_after_wave}")

          with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
              fh.write(f"has_work={has_work}\n")
              fh.write(f"total_pending={total_pending}\n")
              fh.write(f"remaining_after_wave={remaining_after_wave}\n")
              fh.write(f"effective_target_dbs={raw}\n")
              fh.write(f"effective_batch_mode={batch_mode}\n")
              fh.write(f"effective_exclude_private={exclude_priv}\n")
              fh.write(f"matrix={matrix_json}\n")

  build-packs:
    needs: select-matrix
    if: needs.select-matrix.outputs.has_work == 'true'
    runs-on: ubuntu-latest
    timeout-minutes: 340
    strategy:
      fail-fast: false
      max-parallel: 2
      matrix: ${{ fromJson(needs.select-matrix.outputs.matrix) }}

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Set up Python 3.12
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install harvester dependencies
        run: |
          python -m pip install --upgrade pip
          pip install requests numpy pillow osmium

      - name: Build, checkpoint & push ${{ matrix.label }} (${{ needs.select-matrix.outputs.effective_batch_mode }})
        env:
          DB_ID: ${{ matrix.db_id }}
          REGION: ${{ matrix.region }}
          SHARD_KEY: ${{ matrix.shard_key }}
          STAGGER_SEC: ${{ matrix.stagger }}
          BATCH_MODE: ${{ needs.select-matrix.outputs.effective_batch_mode }}
          EXCLUDE_PRIVATE: ${{ needs.select-matrix.outputs.effective_exclude_private }}
        run: |
          set -euo pipefail

          echo "=== Staggered slot buffer: waiting ${STAGGER_SEC}s so the 2 active runners do not collide ==="
          sleep "$STAGGER_SEC"

          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

          PRIV_FLAG="--exclude-private"
          if [ "$EXCLUDE_PRIVATE" = "false" ]; then
            PRIV_FLAG=""
          fi

          CKPT_FILE="data/packs/_checkpoints/${DB_ID}_${REGION}.json"

          write_shard_checkpoint() {
            local status_val="$1"
            local last_mode="$2"
            local next_b="${3:-1}"
            local next_p="${4:-1}"
            python - "$CKPT_FILE" "$SHARD_KEY" "$DB_ID" "$REGION" "$status_val" "$last_mode" "$next_b" "$next_p" <<'PYEOF'
          import json, sys
          from datetime import datetime, timezone
          from pathlib import Path

          ckpt_path = Path(sys.argv[1])
          shard_key, db_id, region, status_val, last_mode = sys.argv[2:7]
          next_b, next_p = int(sys.argv[7]), int(sys.argv[8])
          ckpt_path.parent.mkdir(parents=True, exist_ok=True)
          payload = {
              "schema_version": "7.3",
              "shard_key": shard_key,
              "db_id": db_id,
              "region": region,
              "status": status_val,
              "last_mode": last_mode,
              "next_batch": next_b,
              "next_pass": next_p,
              "updated_utc": datetime.now(timezone.utc).isoformat(),
          }
          ckpt_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
          PYEOF
          }

          push_changes() {
            local label="$1"
            local shard_status="${2:-PARTIAL}"
            local next_b="${3:-1}"
            local next_p="${4:-1}"

            write_shard_checkpoint "$shard_status" "$label" "$next_b" "$next_p"

            if [ -z "$(git status --porcelain data/packs)" ]; then
              echo "No changes to commit for ${DB_ID} (${REGION}) [${label}]"
              return 0
            fi

            git add data/packs
            git commit -m "Build ${DB_ID} (${REGION}) [${label} -> ${shard_status}]" || true

            for attempt in 1 2 3 4 5 6 7 8 9 10; do
              git rebase --abort 2>/dev/null || true
              if git fetch origin main && git rebase origin/main && git push origin HEAD:main; then
                echo "Pushed ${DB_ID} (${REGION}) [${label} -> ${shard_status}] cleanly."
                return 0
              fi
              echo "Push retry ${attempt}/10 for ${DB_ID} (${REGION})..."
              git rebase --abort 2>/dev/null || true
              sleep $((attempt * 5))
            done

            echo "Failed to push ${DB_ID} (${REGION}) after 10 attempts."
            return 1
          }

          START_TS=$(date +%s)
          # 300-minute clean soft checkpoint ceiling (60 minutes below GitHub's 360-minute hard job timeout)
          MAX_RUNTIME_SEC=$((300 * 60))

          SINGLE_PASS_DB="false"
          case "$DB_ID" in
            DB-01|DB-02|DB-03|DB-04|DB-05|DB-06|DB-07|DB-08|DB-09|DB-10|DB-11|DB-13|DB-14|DB-15|DB-16|DB-24|DB-38|DB-39|DB-40|DB-46|DB-47|DB-48|DB-49|DB-50|DB-51|DB-52|DB-53|DB-54|DB-55|DB-56|DB-57|DB-58|DB-59|DB-60|DB-70|DB-71|DB-72|DB-73|DB-74|DB-75|DB-76|DB-77|DB-79|DB-80|DB-81|DB-82|DB-83|DB-84|DB-85|DB-86|DB-87|DB-88|DB-89|DB-90|DB-92|DB-93)
              SINGLE_PASS_DB="true"
              ;;
          esac

          if [ "$BATCH_MODE" = "monthly_delta" ]; then
            echo "=== [${DB_ID}] Running 1st-of-Month Delta Refresh ==="
            python scripts/harvest_individual_db.py \
              --db-id "$DB_ID" \
              --region "$REGION" \
              --batch-mode "monthly_delta" \
              $PRIV_FLAG
            push_changes "monthly_delta" "MONTHLY_SYNCED" 1 1
          elif [ "$SINGLE_PASS_DB" = "true" ]; then
            echo "=== [${DB_ID}] Running full single-pass harvest ==="
            python scripts/harvest_individual_db.py \
              --db-id "$DB_ID" \
              --region "GLOBAL" \
              --batch-mode "full" \
              $PRIV_FLAG
            push_changes "full" "DRAINED" 9 1
          elif [ "$BATCH_MODE" = "auto_all" ]; then
            # Read exact resume point (next_batch, next_pass) if a previous 300m wave checkpointed mid-shard
            read -r RESUME_B RESUME_P < <(python - "$CKPT_FILE" <<'PYEOF'
          import json, sys
          from pathlib import Path

          p = Path(sys.argv[1])
          rb, rp = 1, 1
          if p.exists():
              try:
                  d = json.loads(p.read_text(encoding="utf-8"))
                  if d.get("status") != "DRAINED":
                      rb = max(1, min(8, int(d.get("next_batch", 1))))
                      rp = max(1, int(d.get("next_pass", 1)))
              except Exception:
                  pass
          print(f"{rb} {rp}")
          PYEOF
            )
            echo "=== [${DB_ID} (${REGION})] Starting/resuming auto_all from batch_${RESUME_B} pass ${RESUME_P} ==="

            for b in 1 2 3 4 5 6 7 8; do
              if [ "$b" -lt "$RESUME_B" ]; then
                echo "Skipping already-drained batch_${b} for ${DB_ID} (${REGION})"
                continue
              fi

              if [ "$b" -eq "$RESUME_B" ]; then
                p="$RESUME_P"
              else
                p=1
              fi

              while true; do
                NOW_TS=$(date +%s)
                if [ $((NOW_TS - START_TS)) -ge "$MAX_RUNTIME_SEC" ]; then
                  echo "300-minute soft checkpoint reached for ${DB_ID} (${REGION}) at batch_${b} pass ${p}. Saving exact resume cursor, holding 30s cooldown, and exiting 0."
                  push_changes "checkpoint_b${b}_p${p}" "PARTIAL_CHECKPOINT" "$b" "$p"
                  sleep 30
                  exit 0
                fi

                if [ "$p" -eq 1 ]; then
                  MODE="batch_${b}"
                else
                  MODE="batch_${b}_p${p}"
                fi

                LOG_FILE="/tmp/${DB_ID}_${REGION}_${MODE}.log"
                echo "=== [${DB_ID} (${REGION})] Running ${MODE} ==="
                python scripts/harvest_individual_db.py \
                  --db-id "$DB_ID" \
                  --region "$REGION" \
                  --batch-mode "$MODE" \
                  $PRIV_FLAG 2>&1 | tee "$LOG_FILE"

                if grep -q "\[DRAINED\]" "$LOG_FILE"; then
                  echo "=== [${DB_ID} (${REGION})] batch_${b} DRAINED ==="
                  if [ "$b" -lt 8 ]; then
                    push_changes "$MODE" "BATCH_${b}_DRAINED" $((b + 1)) 1
                  else
                    push_changes "$MODE" "DRAINED" 9 1
                  fi
                  break
                else
                  NEXT_P=$((p + 1))
                  if [ "$NEXT_P" -gt 60 ]; then
                    echo "=== [${DB_ID} (${REGION})] batch_${b} hit 60-pass safety cap ==="
                    if [ "$b" -lt 8 ]; then
                      push_changes "$MODE" "BATCH_${b}_CAP60" $((b + 1)) 1
                    else
                      push_changes "$MODE" "DRAINED" 9 1
                    fi
                    break
                  fi
                  push_changes "$MODE" "IN_PROGRESS" "$b" "$NEXT_P"
                  p="$NEXT_P"
                fi
              done
            done
          else
            python scripts/harvest_individual_db.py \
              --db-id "$DB_ID" \
              --region "$REGION" \
              --batch-mode "$BATCH_MODE" \
              $PRIV_FLAG
            push_changes "$BATCH_MODE" "SINGLE_BATCH_DONE" 1 1
          fi

          echo "=== Finished ${DB_ID} (${REGION}). Holding 30-second port & git cooldown before next queued runner starts ==="
          sleep 30

  chain-next-wave:
    needs: [select-matrix, build-packs]
    if: >-
      always() &&
      needs.select-matrix.outputs.has_work == 'true' &&
      github.event_name == 'workflow_dispatch' &&
      (github.event.inputs.auto_chain == true || github.event.inputs.auto_chain == 'true')
    runs-on: ubuntu-latest
    steps:
      - name: Checkout latest main to inspect per-shard checkpoints
        uses: actions/checkout@v4
        with:
          ref: main
          fetch-depth: 1

      - name: Check remaining un-drained shards & baton-pass next wave if needed
        env:
          GH_TOKEN: ${{ secrets.WORKFLOW_CHAIN_PAT || github.token }}
          TARGET_DBS: ${{ needs.select-matrix.outputs.effective_target_dbs }}
          BATCH_MODE: ${{ needs.select-matrix.outputs.effective_batch_mode }}
          EXCLUDE_PRIVATE: ${{ needs.select-matrix.outputs.effective_exclude_private }}
          MAX_WAVE: ${{ github.event.inputs.max_jobs_per_wave || '24' }}
          CUR_DEPTH: ${{ github.event.inputs.chain_depth || '1' }}
        run: |
          set -euo pipefail

          if [ "$BATCH_MODE" != "auto_all" ]; then
            echo "Batch mode is '${BATCH_MODE}' (not auto_all); no continuation wave required."
            exit 0
          fi

          NEXT_DEPTH=$((CUR_DEPTH + 1))
          if [ "$NEXT_DEPTH" -gt 120 ]; then
            echo "Safety ceiling of 120 chained waves reached. Stopping auto-chain cleanly."
            exit 0
          fi

          REMAINING=$(python - "$TARGET_DBS" <<'PYEOF'
          import json, sys
          from pathlib import Path

          raw = sys.argv[1].strip().upper()
          bio_core = [f"DB-{i:02d}" for i in range(1, 12)] + [
              "DB-13", "DB-14", "DB-15", "DB-16", "DB-24",
              "DB-50", "DB-51", "DB-52", "DB-53", "DB-54",
              "DB-79", "DB-80", "DB-82", "DB-83", "DB-84", "DB-85"
          ]
          antitroll_packs = ["DB-73", "DB-74", "DB-75", "DB-76", "DB-77", "DB-78", "DB-81"]
          crowd_hotspots = ["DB-38", "DB-39", "DB-40"]
          spatial_core = [
              "DB-12", "DB-17", "DB-18", "DB-19", "DB-20", "DB-21", "DB-22", "DB-23",
              "DB-25", "DB-26", "DB-27", "DB-28", "DB-29", "DB-30", "DB-31", "DB-32",
              "DB-34", "DB-35", "DB-36", "DB-37", "DB-45",
              "DB-61", "DB-62", "DB-63", "DB-64", "DB-65", "DB-66"
          ]
          outreach_broker_clubs = ["DB-33", "DB-41", "DB-42", "DB-43", "DB-44", "DB-60", "DB-67", "DB-68", "DB-69"]
          calendar_regs_foundations = [
              "DB-46", "DB-47", "DB-48", "DB-49", "DB-55", "DB-56", "DB-57",
              "DB-58", "DB-59", "DB-70", "DB-71", "DB-72", "DB-86", "DB-87", "DB-88"
          ]
          pioneer_router_delta = ["DB-90", "DB-91", "DB-92", "DB-93", "DB-89"]
          heavy_sharded_dbs = {
              "DB-12", "DB-17", "DB-18", "DB-19", "DB-20", "DB-21", "DB-22", "DB-23",
              "DB-27", "DB-28", "DB-29", "DB-30", "DB-31", "DB-32", "DB-33",
              "DB-34", "DB-35", "DB-36", "DB-37", "DB-41", "DB-42", "DB-43", "DB-44",
              "DB-45", "DB-61", "DB-62", "DB-63", "DB-64", "DB-65", "DB-66",
              "DB-67", "DB-68", "DB-69", "DB-78", "DB-91"
          }
          all_93_ordered = [f"DB-{i:02d}" for i in range(1, 94)]
          group_map = {
              "ALL": all_93_ordered,
              "ALL_93": all_93_ordered,
              "ALL_SPATIAL": spatial_core + [d for d in outreach_broker_clubs if d != "DB-60"] + ["DB-78", "DB-91"],
              "ALL_BIO": bio_core,
              "ALL_ANTITROLL": antitroll_packs,
              "ALL_HOTSPOTS": crowd_hotspots,
              "ALL_OUTREACH": outreach_broker_clubs,
              "ALL_CALENDARS": calendar_regs_foundations,
              "ALL_PIONEER": pioneer_router_delta,
          }
          selected = group_map.get(raw, [x.strip() for x in raw.split(",") if x.strip()])

          drained = set()
          ckpt_dir = Path("data/packs/_checkpoints")
          if ckpt_dir.exists():
              for cf in ckpt_dir.glob("*.json"):
                  try:
                      meta = json.loads(cf.read_text(encoding="utf-8"))
                      if isinstance(meta, dict) and meta.get("status") == "DRAINED":
                          sk = meta.get("shard_key") or f"{meta.get('db_id')}::{meta.get('region')}"
                          drained.add(sk)
                  except Exception:
                      pass

          rem = 0
          for db in selected:
              if db in heavy_sharded_dbs:
                  for reg in ("OC-AS", "NA", "SA-AF", "EU-UK"):
                      if f"{db}::{reg}" not in drained:
                          rem += 1
              else:
                  if f"{db}::GLOBAL" not in drained:
                      rem += 1
          print(rem)
          PYEOF
          )

          echo "Remaining un-drained shards across target '${TARGET_DBS}': ${REMAINING}"
          if [ "$REMAINING" -gt 0 ]; then
            echo "Holding 30-second cooldown before dispatching Wave #${NEXT_DEPTH}..."
            sleep 30
            DISPATCHED="false"
            for attempt in 1 2 3 4 5; do
              if gh workflow run build_database.yml \
                --repo "${GITHUB_REPOSITORY}" \
                --ref main \
                -f target_dbs="${TARGET_DBS}" \
                -f batch_mode="${BATCH_MODE}" \
                -f exclude_private="${EXCLUDE_PRIVATE}" \
                -f max_jobs_per_wave="${MAX_WAVE}" \
                -f auto_chain="true" \
                -f chain_depth="${NEXT_DEPTH}"; then
                echo "Dispatched continuation Wave #${NEXT_DEPTH} cleanly."
                DISPATCHED="true"
                break
              fi
              echo "gh workflow run attempt ${attempt}/5 failed; retrying in $((attempt * 6))s..."
              sleep $((attempt * 6))
            done
            if [ "$DISPATCHED" != "true" ]; then
              echo "::warning::Could not auto-dispatch Wave #${NEXT_DEPTH} with default token. Add repo secret WORKFLOW_CHAIN_PAT (Actions: Read/Write) or click Run workflow manually to resume from saved checkpoints."
            fi
          else
            echo "All target shards for '${TARGET_DBS}' are DRAINED. Planetary harvest wave sequence complete!"
          fi
