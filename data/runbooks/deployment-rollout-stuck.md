---
id: deployment-rollout-stuck
title: Deployment rollout stuck - ProgressDeadlineExceeded
category: workloads
keywords: [ProgressDeadlineExceeded, progressDeadlineSeconds, "exceeded its progress deadline", "kubectl rollout status", "kubectl rollout undo", "rollout history", maxUnavailable, maxSurge, ReplicaFailure, FailedCreate, ReplicaSet, "Waiting for deployment"]
sources:
  - https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
  - https://kubernetes.io/docs/concepts/policy/resource-quotas/
---
# Deployment rollout stuck - ProgressDeadlineExceeded

## Summary
A Deployment rolls out a change by creating a new ReplicaSet and shifting Pods to it a few at a time. If the new Pods never become available, the rollout stops making progress. After `progressDeadlineSeconds` (default 600 s, ten minutes) the Deployment reports `ProgressDeadlineExceeded`. Kubernetes does **not** roll back automatically; it keeps the old Pods serving and waits. Your job is to find why the new Pods aren't becoming ready, then fix forward or undo.

## Symptoms
- `kubectl rollout status deployment/NAME` hangs at "Waiting for deployment "NAME" rollout to finish: 1 out of 3 new replicas have been updated...", then exits with code 1 and `error: deployment "NAME" exceeded its progress deadline`.
- `kubectl describe deployment NAME` shows the condition `Progressing` with `Status: False`, `Reason: ProgressDeadlineExceeded`.
- A condition `ReplicaFailure` with reason `FailedCreate` means Pods couldn't even be created (often quota or admission).
- Two ReplicaSets exist with Pods: the old one still serving, the new one with Pods that are Pending, crashing or not ready.

## How it works
- With the default `RollingUpdate` strategy, `maxUnavailable` (default 25%, rounded down) and `maxSurge` (default 25%, rounded up) bound how many Pods may be missing or extra during the update.
- A new Pod counts as *available* once it's Ready (and has stayed Ready for `minReadySeconds`, if set). If new Pods never pass readiness, the rollout can't advance past the surge.
- The progress deadline is only a signal: the controller records the condition and keeps trying. Paused Deployments are not checked against it.
- `revisionHistoryLimit` (default 10) old ReplicaSets are kept for rollback. Setting it to 0 makes rollback impossible.
- If a HorizontalPodAutoscaler manages the Deployment, don't set `spec.replicas` in your manifests, or every `kubectl apply` resets the replica count.

## Common causes
Anything that stops new Pods from becoming Ready:
- Image problems: `ImagePullBackOff` (see `imagepull`).
- Crashes: `CrashLoopBackOff` from a bad build or config (see `crashloop`, `create-container-config-error`).
- Readiness probe failing on the new version (see `probe-failures`).
- Not enough cluster capacity for the surge Pods: Pending with `FailedScheduling` (see `pod-pending-insufficient-resources`).
- ResourceQuota or LimitRange rejections, which show as `ReplicaFailure`/`FailedCreate` (see `resource-quota-exceeded`).
- Admission policy (Pod Security, webhooks) rejecting the new Pod template (see `pod-security-admission-violations`, `admission-webhook-failures`).
- Missing RBAC for the Pod's ServiceAccount, if the app checks permissions at startup.

## Investigation
1. See the rollout state and conditions:
   ```bash
   kubectl rollout status deployment/NAME -n NAMESPACE --timeout=10s
   kubectl describe deployment NAME -n NAMESPACE
   ```
2. Find the new ReplicaSet and look at its events (creation errors appear here, not on the Deployment):
   ```bash
   kubectl get rs -n NAMESPACE -l app=APP_LABEL
   kubectl describe rs NEW_RS_NAME -n NAMESPACE
   ```
3. Look at the new Pods, and diagnose the first unhealthy one with the matching runbook:
   ```bash
   kubectl get pods -n NAMESPACE -l app=APP_LABEL -o wide
   kubectl describe pod NEW_POD_NAME -n NAMESPACE
   ```
4. Compare what changed between revisions:
   ```bash
   kubectl rollout history deployment/NAME -n NAMESPACE
   kubectl rollout history deployment/NAME -n NAMESPACE --revision=N
   ```

## Resolution
- **Fix forward**: correct the image, config or probe and apply again. The new rollout replaces the stuck one.
- **Roll back** to the previous working revision while you investigate:
  ```bash
  kubectl rollout undo deployment/NAME -n NAMESPACE
  kubectl rollout undo deployment/NAME -n NAMESPACE --to-revision=N
  ```
- Free capacity or raise quota if surge Pods can't be scheduled or created; or temporarily lower `maxSurge`.
- Record why each revision changed with the `kubernetes.io/change-cause` annotation (`kubectl annotate deployment/NAME kubernetes.io/change-cause="..."`). The old `--record` flag is deprecated.

## Prevention
- Gate deploys on `kubectl rollout status` with a timeout in CI/CD, and roll back automatically on failure.
- Keep `revisionHistoryLimit` above 0.
- Use realistic readiness probes and `minReadySeconds` so bad versions are caught early.
- Check quota headroom for surge Pods before large rollouts.

## Related runbooks
`crashloop`, `imagepull`, `probe-failures`, `pod-pending-insufficient-resources`, `resource-quota-exceeded`, `hpa-not-scaling`
