---
id: statefulset-rollout-stuck
title: StatefulSet rollout or scale-up stuck
category: workloads
keywords: [StatefulSet, OrderedReady, podManagementPolicy, Parallel, partition, "updateStrategy", OnDelete, "forced rollback", volumeClaimTemplates, persistentVolumeClaimRetentionPolicy, "headless Service", "ordinal", "web-0"]
sources:
  - https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/
  - https://kubernetes.io/docs/concepts/storage/persistent-volumes/
---
# StatefulSet rollout or scale-up stuck

## Summary
StatefulSets give each Pod a stable name (`web-0`, `web-1`, ...) and its own persistent volume, and by default they create, update and delete Pods strictly in order, one at a time. That ordering is what makes them safe for databases. It's also why one unhealthy Pod blocks everything after it. A StatefulSet that was updated to a broken template can stay stuck *even after you fix the template*, until the broken Pod is deleted by hand.

## Symptoms
- Scaling up stops at one ordinal: `web-0` and `web-1` are Running, `web-2` is Pending or CrashLoopBackOff, and `web-3` is never created.
- A rolling update replaces the highest ordinal and then makes no further progress; `kubectl rollout status statefulset/NAME` waits forever.
- `kubectl get statefulset NAME` shows `READY 2/3` and the `currentRevision` and `updateRevision` in its status stay different.
- Reverting the template to the previous good version doesn't heal the broken Pod.

## How it works
- `podManagementPolicy` defaults to `OrderedReady`: Pods are created in order 0..N-1 and removed in reverse, and each must be Running and Ready before the next step. `Parallel` launches and terminates all Pods at once (it affects scaling, not updates).
- `updateStrategy` defaults to `RollingUpdate`. Pods are updated from the highest ordinal down, one at a time, waiting for each to become Ready. With `partition: N`, only Pods with ordinal ≥ N are updated, which allows canary updates. `OnDelete` updates a Pod only when you delete it.
- **Forced rollback**: with `RollingUpdate` and `OrderedReady`, if an update produces a Pod that never becomes Ready, the controller waits forever. The official guidance is to revert the template *and then delete the Pods that were created from the bad template*, so they're recreated from the good one.
- Each Pod gets PVCs from `volumeClaimTemplates`. They aren't deleted when a Pod is replaced. `persistentVolumeClaimRetentionPolicy` (`whenDeleted`, `whenScaled`) defaults to `Retain`.
- A headless Service (`clusterIP: None`) provides each Pod's stable DNS name.

## Common causes
- A bad image, config or probe in the new template (see `crashloop`, `probe-failures`).
- A new ordinal's PVC can't bind: no capacity, wrong StorageClass, or a zone mismatch (see `pvc-pending`).
- A volume still attached to a node that died, so the recreated Pod can't mount it (`Multi-Attach error`; see `volume-mount-failures`).
- The previous Pod is stuck `Terminating` on an unreachable node; the StatefulSet won't create a new Pod with the same name until the old one is gone (see `pod-stuck-terminating`).
- Application-level clustering: a new member can't join (for example quorum, wrong peer DNS name).

## Investigation
1. Status and revisions:
   ```bash
   kubectl get statefulset NAME -n NAMESPACE -o wide
   kubectl describe statefulset NAME -n NAMESPACE
   kubectl get statefulset NAME -n NAMESPACE -o jsonpath='{.status.currentRevision}{" -> "}{.status.updateRevision}{"\n"}'
   ```
2. Find the first non-ready ordinal and diagnose it:
   ```bash
   kubectl get pods -n NAMESPACE -l app=APP_LABEL -o wide
   kubectl describe pod NAME-2 -n NAMESPACE
   kubectl logs NAME-2 -n NAMESPACE --previous
   ```
3. Check its volume claim:
   ```bash
   kubectl get pvc -n NAMESPACE
   kubectl describe pvc DATA-NAME-2 -n NAMESPACE
   ```
4. Check the update strategy and partition:
   ```bash
   kubectl get statefulset NAME -n NAMESPACE -o jsonpath='{.spec.updateStrategy}{"\n"}{.spec.podManagementPolicy}{"\n"}'
   ```

## Resolution
- Fix the template (or roll back with `kubectl rollout undo statefulset/NAME --to-revision=N`), **then delete the broken Pods** so they're recreated from the corrected template:
  ```bash
  kubectl delete pod NAME-2 -n NAMESPACE
  ```
- Fix storage binding or attachment problems for the blocked ordinal.
- If the old Pod is stuck on a dead node, recover or remove that node. Force-deleting a StatefulSet Pod risks two copies with the same identity writing to the same volume; do it only when you're certain the old container is dead.
- Use `partition` to roll out to one replica first, next time.

## Prevention
- Canary StatefulSet updates with `partition`.
- Test new versions' readiness and data migrations on a single replica.
- Monitor PVC binding and storage capacity per zone.

## Related runbooks
`pvc-pending`, `volume-mount-failures`, `pod-stuck-terminating`, `crashloop`, `deployment-rollout-stuck`
