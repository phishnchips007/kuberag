---
id: job-failures
title: Job failed - BackoffLimitExceeded or DeadlineExceeded
category: workloads
keywords: [Job, BackoffLimitExceeded, DeadlineExceeded, backoffLimit, activeDeadlineSeconds, ttlSecondsAfterFinished, restartPolicy, OnFailure, Never, "Job has reached the specified backoff limit", podFailurePolicy, FailureTarget]
sources:
  - https://kubernetes.io/docs/concepts/workloads/controllers/job/
  - https://kubernetes.io/docs/tasks/debug/debug-application/determine-reason-pod-failure/
---
# Job failed - BackoffLimitExceeded or DeadlineExceeded

## Summary
A Job runs Pods until a set number finish successfully. It retries failures, but only up to `backoffLimit` (default 6) and within `activeDeadlineSeconds` if set. When either limit is hit, the Job is marked `Failed` and is **never retried automatically**. The reason on the Job tells you which limit was hit; the failed Pods' logs and exit codes tell you why the work failed.

## Symptoms
- `kubectl get jobs` shows `COMPLETIONS 0/1` and the Job has stopped creating Pods.
- `kubectl describe job NAME` shows a `Failed` condition with reason `BackoffLimitExceeded` (message along the lines of "Job has reached the specified backoff limit") or `DeadlineExceeded` (it ran longer than `activeDeadlineSeconds`).
- Several Pods with status `Error`, or a single Pod with a high restart count, depending on `restartPolicy`.
- Pods of a successful-but-old Job disappear unexpectedly if `ttlSecondsAfterFinished` cleaned them up.

## How it works
- A Job's Pod template must use `restartPolicy: OnFailure` or `Never`:
  - With `OnFailure`, the kubelet restarts the failed container *in the same Pod*; retries show as restart counts.
  - With `Never`, each failure leaves a failed Pod and the Job controller creates a new Pod. The docs recommend `Never` while debugging, because failed Pods (and their logs) are kept for inspection.
- Retries back off exponentially (10 s, 20 s, 40 s, ...), capped at ten minutes according to the current Job documentation. When the number of retries reaches `backoffLimit`, the Job fails.
- `activeDeadlineSeconds` limits the whole Job's runtime, regardless of retries. When it's reached, running Pods are terminated and the Job fails with reason `DeadlineExceeded`. It takes precedence over `backoffLimit`.
- `podFailurePolicy` can make some exit codes fail the Job immediately (non-retriable bugs), or ignore some failures (such as disruptions) so they don't count.
- Since v1.31 the terminal `Failed`/`Complete` conditions are added only after all Pods have terminated; a `FailureTarget` condition appears earlier.
- `ttlSecondsAfterFinished` deletes a finished Job (and its Pods) after that many seconds. 0 means delete immediately; unset means never.

## Common causes
- The workload itself fails: a bad input, a script error, a missing dependency (exit code 1).
- The Pod is OOMKilled on large inputs (see `oomkilled`).
- Image or config problems before the work starts (see `imagepull`, `create-container-config-error`). These count as failures.
- `activeDeadlineSeconds` set too short for real data volumes.
- With `OnFailure`, the container restarts in place and logs from earlier attempts are lost, which makes the cause hard to find.

## Investigation
1. Read the Job's conditions and events:
   ```bash
   kubectl describe job NAME -n NAMESPACE
   kubectl get job NAME -n NAMESPACE -o jsonpath='{range .status.conditions[*]}{.type}{"\t"}{.reason}{"\t"}{.message}{"\n"}{end}'
   ```
2. List its Pods (the Job controller labels them with the Job name):
   ```bash
   kubectl get pods -n NAMESPACE -l job-name=NAME
   ```
3. Read logs and exit codes of failed Pods:
   ```bash
   kubectl logs jobs/NAME -n NAMESPACE
   kubectl logs POD_NAME -n NAMESPACE --previous
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.status.containerStatuses[*].lastState.terminated}'
   ```
4. Compare `backoffLimit`, `activeDeadlineSeconds` and `restartPolicy` with what the work really needs:
   ```bash
   kubectl get job NAME -n NAMESPACE -o yaml
   ```

## Resolution
- Fix the underlying failure (code, input data, resources), then create the Job again. A failed Job is not restarted; delete it and re-apply, or create a new one with a different name.
- Use `podFailurePolicy` to fail fast on known non-retriable exit codes, and to not count infrastructure disruptions.
- Size `activeDeadlineSeconds` to realistic runtimes, with a margin.
- Set `ttlSecondsAfterFinished` to clean up old Jobs, but long enough to read logs after a failure.

## Prevention
- Make jobs idempotent, so retries are safe.
- Use `restartPolicy: Never` plus a sensible `backoffLimit` so failure evidence is kept.
- Send job outcomes to monitoring; alert on `Failed` conditions.

## Related runbooks
`cronjob-not-running`, `container-exit-codes`, `oomkilled`, `crashloop`, `init-container-failures`
