# Backlog-Full Skip Condition — Findings

## Location

- **File**: `src/crazypumpkin/scheduler/scheduler.py`
- **Threshold constant**: line 27 (`_MAX_PLANNED_BACKLOG = 50`)
- **Guard condition**: lines 152–162

## Exact Condition Expression

```python
planned_count = sum(
    1 for t in store.tasks.values() if t.status == TaskStatus.PLANNED
)
if planned_count >= _MAX_PLANNED_BACKLOG:
```

## Variable Name

- **`_MAX_PLANNED_BACKLOG`** — module-level constant (line 27)

## Current Threshold Value

- **50** (raised from an earlier value of 20, per commit `86ac241`)

## Scope / Role Gating

- **Blanket** — the guard is **not** role-based or name-based.
  It fires inside `_process_product()` which runs for every configured product.
  It counts **all** tasks in the store with `TaskStatus.PLANNED`, regardless of
  which agent (CEO, Victor, StrategyAgent, etc.) created or owns them.
  When triggered it returns `{"tasks_processed": 0, "skipped": "backlog_full"}`
  and skips the entire scheduling cycle for that product.

## store.py

`store.py` contains no backlog threshold or skip guard of its own. The only
threshold-style check in `store.py` is `is_low_success_rate()` (lines 124-137),
which gates on agent success rate, not backlog size.
