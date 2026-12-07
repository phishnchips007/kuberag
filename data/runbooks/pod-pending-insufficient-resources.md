---
id: pod-pending-insufficient-resources
title: Pod Pending - FailedScheduling, insufficient CPU or memory
category: scheduling
keywords: [Pending, FailedScheduling, "Insufficient cpu", "Insufficient memory", "0/3 nodes are available", "didn't have free ports", hostPort, requests, Allocatable, "cluster autoscaler", PodScheduled, Unschedulable, "Too many pods"]
sources:
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/
  - https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
  - https://kubernetes.io/docs/concepts/workloads/pods/init-containers/
---
# Pod Pending - FailedScheduling, insufficient CPU or memory

## Summary
A Pod is `Pending` with a `FailedScheduling` event when the scheduler can't find a node with enough unreserved CPU, memory, Pod slots or ports. The scheduler works from **requests**, not actual usage. A node can look idle in `kubectl top` and still be "full" because its capacity is already promised to other Pods. The event message tells you exactly which resource ran out on how many nodes.

## Symptoms
- `kubectl get pods` shows `STATUS: Pending` with no node assigned (`NODE <none>` in `-o wide`).
- `kubectl describe pod` shows the condition `PodScheduled=False` with reason `Unschedulable`, and an event like:
  `Warning FailedScheduling ... 0/3 nodes are available: 1 node(s) had untolerated taint ..., 2 Insufficient memory. preemption: 0/3 nodes are available: 3 No preemption victims found for incoming pod.`
- Variants: `Insufficient cpu`, `Insufficient memory`, `Insufficient ephemeral-storage`, `Too many pods` (node Pod limit reached), `node(s) didn't have free ports for the requested pod ports` (hostPort conflict).
- Other reasons in the same message (taints, affinity, volume binding) are covered by `pod-pending-taints-affinity` and `pvc-pending`.

## How it works
- For each node, the scheduler compares the Pod's requests with the node's **Allocatable** (capacity minus system reservations) minus the requests of Pods already on it.
- A Pod's effective request includes init containers: the larger of the biggest init container request and the sum of app container requests (plus Pod overhead, if any).
- A container with a limit but no request gets a request equal to its limit, which can make Pods much "bigger" than expected.
- `hostPort` ties a Pod to nodes where that port is free, so you can run at most one such Pod per node. Prefer a Service.
- The event lists how many nodes failed each check. Nodes can fail different checks.
- If a cluster autoscaler is installed, it adds nodes for Pending Pods, but only if a node group could fit them. A Pod bigger than any node type will stay Pending.
- Higher-priority Pods can preempt lower-priority ones; the "preemption:" part of the message explains why that didn't help.

## Common causes
- Requests set too high (copied defaults, or limit-only specs turned into large requests).
- The cluster is genuinely full; the autoscaler is missing, at its maximum, or can't provision the instance type.
- One very large Pod that no single node can fit, even though total free capacity is enough.
- Resources fragmented across nodes.
- hostPort conflicts, or the node's max-pods limit reached (also limited by IP addresses on some cloud CNIs).

## Investigation
1. Read the scheduler's reason:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   kubectl get events -n NAMESPACE --field-selector reason=FailedScheduling
   ```
2. See what the Pod asks for:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .spec.initContainers[*]}init {.name}{"\t"}{.resources.requests}{"\n"}{end}{range .spec.containers[*]}{.name}{"\t"}{.resources.requests}{"\n"}{end}'
   ```
3. See how much is already requested on each node:
   ```bash
   kubectl describe nodes | grep -A8 "Allocated resources"
   kubectl get nodes -o custom-columns=NAME:.metadata.name,CPU:.status.allocatable.cpu,MEM:.status.allocatable.memory,PODS:.status.allocatable.pods
   ```
4. If a cluster autoscaler runs, check its status and logs for why it didn't scale up.

## Resolution
- Right-size requests to measured usage (keeps scheduling honest and saves money).
- Add capacity: scale the node group, raise the autoscaler maximum, or add a node type large enough for the Pod.
- Split very large Pods, or schedule them on a dedicated larger node pool.
- Replace `hostPort` with a Service.
- Use PriorityClasses so critical workloads can preempt less important ones.

## Prevention
- Monitor the gap between requested and used resources per namespace.
- Keep autoscaler limits and node types reviewed against the largest workloads.
- Apply LimitRange defaults so Pods without requests don't get surprising values (see `resource-quota-exceeded`).

## Related runbooks
`pod-pending-taints-affinity`, `pvc-pending`, `resource-quota-exceeded`, `hpa-not-scaling`, `node-pressure-eviction`
