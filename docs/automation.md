# Automation

## Recurring schedules

Use Python 3.9+ with system time zone data. Start with a trusted [saved task](headless.md#persistent-tasks).
All examples use the same local Core environment as task creation.

```sh
hr schedule create "$id" --daily 09:00 --zone Europe/Helsinki --missed once --approval
hr schedule list
hr schedule approve "$schedule_id" "$next_ms"
hr schedule tick --limit 2
hr schedule serve --limit 2
```

Choose one schedule per task. Replace daily and zone with `--every 3600`
for seconds from creation. Daily schedules skip nonexistent local times
and use the first occurrence of repeated times. Default zone is UTC.
Approval is optional and applies only to the exact next timestamp.

Run tick from an external timer or run serve in the foreground under a
supervisor. Serve checks once a second. Ctrl-C stops dispatch. No service is
installed. `hr schedule pause ID` clears approval. Resume starts a fresh
interval and remove deletes the schedule. Neither stops active processes.

After a full missed period, default skip advances to the next future
occurrence. Once coalesces missed runs into one attempt. Capacity defers
dispatch. A busy task or launch error consumes the occurrence. Check
last_result and task history. The limit covers active and uncertain
scheduled processes in this ledger. Manual launches are separate.
Use consistent limits across runners. A per-ledger lock serializes ticks.

Each command except serve is also an API method named schedule.ACTION.
See `hr capabilities` for field names. Times are Unix milliseconds.
