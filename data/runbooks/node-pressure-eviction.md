---
id: node-pressure-eviction
title: Pods Evicted - node memory, disk or PID pressure
category: scheduling
keywords: [Evicted, "The node was low on resource", MemoryPressure, DiskPressure, PIDPressure, "memory.available", "nodefs.available", "imagefs.available", "eviction threshold", "ephemeral-storage", "QoS class", BestEffort, "node.kubernetes.io/disk-pressure"]
sources:
  - https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/
  - https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/
  - https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
---
# Pods Evicted - node memory, disk or PID pressure

## Summary
When a node runs short of memory, disk space, inodes or process IDs, the kubelet protects the node by **evicting** Pods: it stops them and marks them `Failed` with reason `Evicted`. This is a node-level problem, different from a single container being OOMKilled at its own limit. Which Pods go first depends on their QoS class, priority, and how far their usage exceeds their requests.

## Symptoms
- `kubectl get pods` shows Pods with `STATUS: Evicted` (phase `Failed`), often many at once on the same node.
- `kubectl describe pod` shows `Reason: Evicted` and a message such as `The node was low on resource: memory. Container app was using 1.2Gi, request is 256Mi.` or `The node was low on resource: ephemeral-storage.`
- The node reports a condition `MemoryPressure`, `DiskPressure` or `PIDPressure` = `True`, and carries a matching taint such as `node.kubernetes.io/disk-pressure:NoSchedule`, so new Pods avoid it.
- Controllers recreate the Pods elsewhere; the evicted Pod objects remain until cleaned up.

## How it works
- The kubelet watches eviction signals: `memory.available`, `nodefs.available` and `nodefs.inodesFree` (the node's main filesystem: kubelet data, logs, emptyDir), `imagefs.available` and `imagefs.inodesFree` (container images and writable layers), and `pid.available`.
- **Default hard thresholds** on Linux: `memory.available<100Mi`, `nodefs.available<10%`, `imagefs.available<15%`, `nodefs.inodesFree<5%`, `imagefs.inodesFree<5%`. Hard thresholds act immediately, with no grace period. Soft thresholds need a grace period. If you set any threshold yourself, the other defaults are not inherited unless the kubelet is configured to merge them.
- Thresholds are checked every 10 seconds by default. Node conditions update on the status interval (default 10 s), and `eviction-pressure-transition-period` (default 5 minutes) stops conditions flapping.
- **Who is evicted first** (memory and disk): Pods whose usage exceeds their requests, ordered by Pod priority and then by how far usage exceeds requests. `BestEffort` Pods (no requests) are therefore usually first, and `Guaranteed` Pods last. For PID and inode pressure, priority is used.
- Node-pressure eviction ignores PodDisruptionBudgets and the Pod's `terminationGracePeriodSeconds` for hard thresholds.
- Before evicting for disk pressure, the kubelet first tries to reclaim space by deleting dead containers and unused images.
- Separately from the kubelet, the kernel OOM killer can still kill processes if memory runs out faster than the kubelet reacts. The OOM score adjustment favours killing `BestEffort` (1000) and protects `Guaranteed` (-997).

## Common causes
- Pods without memory requests (BestEffort/Burstable) using far more than they reserved, so the node is overcommitted.
- Logs filling the node disk: very chatty containers, or log rotation not working.
- `emptyDir` volumes and container writable layers growing without `ephemeral-storage` limits.
- Too many or too large images on small node disks.
- Fork bombs or process leaks exhausting PIDs.

## Investigation
1. Find evicted Pods and their messages:
   ```bash
   kubectl get pods -A --field-selector=status.phase=Failed
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. Check the node's conditions, taints and allocations:
   ```bash
   kubectl describe node NODE_NAME
   ```
   Look at `Conditions` (MemoryPressure, DiskPressure, PIDPressure) and recent events (`EvictionThresholdMet`, `FreeDiskSpaceFailed`, image garbage collection).
3. Identify the heaviest consumers:
   ```bash
   kubectl top pods -A --sort-by=memory
   ```
   For disk, inspect the node: `kubectl debug node/NODE_NAME -it --image=busybox` and run `df -h /host` and `du` on `/host/var/log/pods` and the container runtime's directory.
4. Check the QoS class of evicted Pods:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.status.qosClass}'
   ```

## Resolution
- Set memory requests (and limits) close to real usage, so the scheduler doesn't overcommit nodes.
- Add `ephemeral-storage` requests and limits, and size `emptyDir` with `sizeLimit`.
- Fix log volume and rotation; send logs off-node.
- Use larger node disks or prune images.
- Give critical workloads the `Guaranteed` QoS class and a higher PriorityClass.
- Clean up old evicted Pod objects:
  ```bash
  kubectl delete pods -n NAMESPACE --field-selector=status.phase=Failed
  ```

## Prevention
- Alert on node pressure conditions and on free memory/disk approaching eviction thresholds.
- Enforce default requests with LimitRanges (see `resource-quota-exceeded`).
- Review kubelet `system-reserved`/`kube-reserved` so system daemons have room.

## Related runbooks
`oomkilled`, `pod-pending-taints-affinity`, `node-not-ready`, `resource-quota-exceeded`
