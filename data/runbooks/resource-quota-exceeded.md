---
id: resource-quota-exceeded
title: Pod creation forbidden - ResourceQuota exceeded or LimitRange violation
category: scheduling
keywords: [ResourceQuota, LimitRange, "exceeded quota", "forbidden", "must specify limits", "must specify requests", "403 Forbidden", FailedCreate, ReplicaFailure, "count/pods", "requests.cpu", "limits.memory", "must be less than or equal to"]
sources:
  - https://kubernetes.io/docs/concepts/policy/resource-quotas/
  - https://kubernetes.io/docs/concepts/policy/limit-range/
  - https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
---
# Pod creation forbidden - ResourceQuota exceeded or LimitRange violation

## Summary
ResourceQuotas cap the total resources and object counts a namespace may use. LimitRanges set per-container or per-Pod minimums, maximums and defaults. Both are enforced at **admission**, when an object is created, so a violating Pod is rejected outright with `403 Forbidden`: it never even becomes Pending. When a controller (Deployment, Job) creates the Pod, the error lands on the ReplicaSet or Job, not on any Pod, which is why it's easy to miss.

## Symptoms
- A Deployment has fewer Pods than desired, with **no** Pending Pods. `kubectl describe deployment` shows the condition `ReplicaFailure` with reason `FailedCreate`.
- `kubectl describe rs NAME` shows events like:
  `Error creating: pods "web-7d9f-abcde" is forbidden: exceeded quota: compute-resources, requested: requests.memory=512Mi, used: requests.memory=3.8Gi, limited: requests.memory=4Gi`
- With a quota on CPU/memory, Pods without requests or limits are rejected with a message saying they must specify them.
- LimitRange violations look like: `forbidden: maximum memory usage per Container is 1Gi, but limit is 2Gi`, or `spec.containers[0].resources.requests: Invalid value: "700m": must be less than or equal to cpu limit`.
- `kubectl apply` of a bare Pod fails immediately with `Error from server (Forbidden)`.

## How it works
**ResourceQuota**
- Limits sums per namespace: compute (`requests.cpu`, `requests.memory`, `limits.cpu`, `limits.memory`), storage (`requests.storage`, PVC counts, per StorageClass), and object counts (`count/pods`, `count/deployments.apps`, `services`, and so on).
- If a quota covers CPU or memory, **every new Pod must declare** requests or limits for those resources (unless a LimitRange supplies defaults).
- The `pods` count includes only non-terminal Pods (not Failed or Succeeded).
- Scopes (`BestEffort`, `NotBestEffort`, `Terminating`, `NotTerminating`, `PriorityClass`) narrow which Pods a quota applies to.
- Changing a quota doesn't affect Pods already running.

**LimitRange**
- Applies to `Container`, `Pod` or `PersistentVolumeClaim`, with `min`, `max`, `default` (limit), `defaultRequest` and `maxLimitRequestRatio`.
- Defaults are injected at admission into Pods that don't set them. They're not checked for consistency: a default limit lower than an explicit request produces an invalid Pod.
- With several LimitRanges in one namespace, which default applies is not deterministic.
- Like quotas, changes affect only new Pods.

## Common causes
- The namespace has grown to its quota; rollouts with `maxSurge` need temporary extra room.
- Pods without requests/limits in a namespace with a compute quota and no LimitRange defaults.
- A container's limits above the LimitRange `max`, or requests above limits.
- Object-count quotas (`count/pods`, services, PVCs) reached by leftovers such as completed Jobs, old ReplicaSets or orphaned PVCs.

## Investigation
1. See quota usage against limits:
   ```bash
   kubectl get resourcequota -n NAMESPACE
   kubectl describe resourcequota -n NAMESPACE
   ```
2. See LimitRanges and their defaults:
   ```bash
   kubectl get limitrange -n NAMESPACE
   kubectl describe limitrange -n NAMESPACE
   ```
3. Find the rejection message on the controller:
   ```bash
   kubectl describe deployment NAME -n NAMESPACE
   kubectl describe rs NEW_RS_NAME -n NAMESPACE
   kubectl get events -n NAMESPACE --field-selector reason=FailedCreate
   ```
4. Compare the Pod template's requests and limits with the quota headroom and the LimitRange bounds.

## Resolution
- Free quota: delete unused workloads, old Jobs and orphaned PVCs; right-size requests.
- Ask the namespace owner or platform team to raise the quota, if the growth is legitimate.
- Add requests and limits to the Pod template, or add a LimitRange with sensible `defaultRequest` and `default`.
- Fix limits that exceed the LimitRange `max`, or requests greater than limits.
- For rollouts, keep enough headroom for the surge, or lower `maxSurge`.

## Prevention
- Alert when a quota's used/hard ratio goes above about 80%.
- Pair every compute quota with a LimitRange that supplies defaults.
- Clean up finished Jobs with `ttlSecondsAfterFinished`.

## Related runbooks
`deployment-rollout-stuck`, `pod-pending-insufficient-resources`, `job-failures`, `hpa-not-scaling`, `pvc-pending`
