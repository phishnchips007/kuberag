---
id: cronjob-not-running
title: CronJob not running, running twice, or skipping schedules
category: workloads
keywords: [CronJob, concurrencyPolicy, Forbid, Replace, Allow, startingDeadlineSeconds, TooManyMissedTimes, "too many missed start times", suspend, timeZone, CRON_TZ, successfulJobsHistoryLimit, failedJobsHistoryLimit, schedule]
sources:
  - https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/
  - https://kubernetes.io/docs/concepts/workloads/controllers/job/
---
# CronJob not running, running twice, or skipping schedules

## Summary
A CronJob creates a Job on a schedule. When "the cron didn't run", the cause is usually one of: the CronJob is suspended, the schedule is in a different time zone than you think, the concurrency policy skipped a run because the last one was still going, the run was later than `startingDeadlineSeconds` allows, or the controller gave up after more than 100 missed schedules. If Jobs *were* created but failed, that's a Job problem (see `job-failures`).

## Symptoms
- `kubectl get cronjob NAME` shows a `LAST SCHEDULE` far in the past, or `SUSPEND: True`.
- No new Jobs appear at the expected time; or two Jobs run at once; or runs happen an hour off.
- Event with reason `TooManyMissedTimes` and the message "too many missed start times. Set or decrease .spec.startingDeadlineSeconds or check clock skew".
- Old Jobs disappear (history limits), so you can't see past failures.

## How it works
- `schedule` uses standard cron syntax. `timeZone` (stable since v1.27) takes an IANA name such as `Europe/London`. Without it, the schedule is interpreted in the kube-controller-manager's local time zone, which on managed clusters is usually UTC. Putting `CRON_TZ=` or `TZ=` inside `schedule` is not supported; the API rejects it.
- `concurrencyPolicy`:
  - `Allow` (default): runs can overlap.
  - `Forbid`: if the previous Job is still running, the new run is **skipped**.
  - `Replace`: the running Job is replaced by the new one.
- `startingDeadlineSeconds`: if a run can't start within this many seconds of its scheduled time (controller down, Forbid conflict), it counts as missed. Values below 10 seconds may cause runs to never be scheduled, because the controller checks every 10 seconds.
- Missed-schedule rule: if more than 100 schedules were missed, the controller logs `TooManyMissedTimes` and starts a Job only for the most recent one. When `startingDeadlineSeconds` is set, only misses inside that window are counted.
- `suspend: true` stops new runs; schedules missed while suspended count as missed.
- `successfulJobsHistoryLimit` (default 3) and `failedJobsHistoryLimit` (default 1) control how many finished Jobs are kept.
- CronJob names longer than 52 characters fail, because 11 characters are appended to create Job names.

## Common causes
- Suspended during maintenance and never resumed.
- Time zone confusion: the expected time is local, the cluster runs UTC.
- `Forbid` + a long-running Job silently skips runs.
- The control plane was unavailable around the scheduled time, and `startingDeadlineSeconds` is too short.
- Clock skew on control plane nodes.
- Jobs are created but immediately fail (image, config, quota), which looks like "not running" (see `job-failures`, `resource-quota-exceeded`).

## Investigation
1. State of the CronJob:
   ```bash
   kubectl get cronjob NAME -n NAMESPACE
   kubectl describe cronjob NAME -n NAMESPACE
   kubectl get cronjob NAME -n NAMESPACE -o jsonpath='{.spec.schedule}{"\t"}{.spec.timeZone}{"\t"}{.spec.suspend}{"\t"}{.spec.concurrencyPolicy}{"\t"}{.spec.startingDeadlineSeconds}{"\n"}'
   ```
2. Look at Jobs it created (they carry an owner reference; newer versions also add the annotation `batch.kubernetes.io/cronjob-scheduled-timestamp`):
   ```bash
   kubectl get jobs -n NAMESPACE --sort-by=.metadata.creationTimestamp
   ```
3. Check events for `TooManyMissedTimes` or creation errors:
   ```bash
   kubectl get events -n NAMESPACE --field-selector involvedObject.name=NAME
   ```
4. Trigger a manual run, to separate "schedule problem" from "job problem":
   ```bash
   kubectl create job --from=cronjob/NAME NAME-manual-1 -n NAMESPACE
   ```

## Resolution
- Resume with `kubectl patch cronjob NAME -n NAMESPACE -p '{"spec":{"suspend":false}}'`.
- Set `timeZone` explicitly rather than relying on the controller's local zone.
- Choose the right `concurrencyPolicy`: `Forbid` for jobs that must not overlap, and make sure they finish well within the interval.
- Set `startingDeadlineSeconds` to a sensible window (for example a few minutes) to recover from short control-plane outages, and to stop `TooManyMissedTimes`.
- If Jobs are created but fail, follow `job-failures`.
- Raise `failedJobsHistoryLimit` while debugging, so failures stay visible.

## Prevention
- Alert when a CronJob's last successful run is older than expected (`status.lastSuccessfulTime`).
- Keep job runtimes well below the schedule interval.
- Document the intended time zone in the manifest.

## Related runbooks
`job-failures`, `resource-quota-exceeded`, `container-exit-codes`
