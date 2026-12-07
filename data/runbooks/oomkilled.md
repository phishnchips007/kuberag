---
id: oomkilled
title: OOMKilled - a container was killed for exceeding its memory limit
category: workloads
keywords: [OOMKilled, "exit code 137", OOMKilling, "memory limit", "out of memory", cgroup, "resources.limits.memory", "kubectl top"]
sources:
  - https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
  - https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/
  - https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/
---
# OOMKilled - a container was killed for exceeding its memory limit

## Summary
A container is `OOMKilled` when it uses more memory than its limit allows and the Linux kernel's out-of-memory (OOM) killer ends it. Unlike CPU, memory cannot be throttled: when a container goes over its memory limit, a process gets killed. The fix is to find out *why* memory grew (real need, spike, or leak), then set requests and limits from measured usage.

## Symptoms
- `kubectl get pods` briefly shows `STATUS: OOMKilled`, then usually `CrashLoopBackOff` as the container restarts.
- `kubectl describe pod` shows `Last State: Terminated`, `Reason: OOMKilled`, `Exit Code: 137`.
- In `kubectl get pod -o yaml`, `status.containerStatuses[].lastState.terminated` has `reason: OOMKilled` and `exitCode: 137`.
- Pod events show `BackOff` ("Back-off restarting failed container"). The node may record a Warning event with reason `OOMKilling`.
- The application log simply stops: the kernel kills with SIGKILL, so the app gets no chance to log or clean up.

## How it works
Each container can set `resources.requests.memory` and `resources.limits.memory`:

- The **request** is what the scheduler reserves when choosing a node.
- The **limit** is enforced by the container runtime through Linux cgroups. If the processes in the container use more memory than the limit, the kernel's OOM killer kills a process in that cgroup.

If the killed process is the container's main process (PID 1), the container stops and, if the restart policy allows, it is restarted. If a limit is set without a request, the request defaults to the limit.

The official example shows this directly: a container with a 100 Mi limit that tries to allocate 250 MB is shown as `OOMKilled` with exit code 137, then restarts repeatedly.

**Exit code 137 alone is not proof of OOM.** 137 is 128 + 9, meaning "killed by SIGKILL". It also happens when the kubelet force-kills a container after its grace period, or a liveness probe failure leads to a kill that doesn't finish in time. Always confirm `Reason: OOMKilled`.

**Container OOM vs. node memory pressure eviction.** These are different. Container OOM is about one container's own limit. Node-pressure *eviction* happens when the whole node runs low on memory (default hard threshold `memory.available<100Mi` on Linux). The kubelet then evicts whole Pods, which show `Status: Failed`, `Reason: Evicted`. See `node-pressure-eviction`.

## Common causes
- Limit set too low for the workload's normal peak (for example, JVM or Node.js heap settings larger than the container limit).
- A memory leak: usage grows steadily over hours or days until the limit is hit.
- Load spikes: large requests, big files or batch sizes temporarily need more memory.
- Runtimes that don't see the container limit, or use memory outside the heap (thread stacks, native buffers, page cache in tmpfs `emptyDir` with `medium: Memory`, which counts against the container's memory).
- Several processes in one container sharing the same limit.

## Investigation
1. Confirm the reason and exit code:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
   Check `Last State`, `Reason`, `Exit Code`, `Restart Count` and the Events.
2. See the configured requests and limits:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .spec.containers[*]}{.name}{"\t"}{.resources}{"\n"}{end}'
   ```
3. See current usage, if Metrics Server is installed:
   ```bash
   kubectl top pod POD_NAME -n NAMESPACE --containers
   ```
   Compare usage with the limit. Watch it over time, or use your monitoring system, to tell a leak (steady climb) from a spike.
4. Read the logs of the killed container, to see what it was doing just before:
   ```bash
   kubectl logs POD_NAME -n NAMESPACE -c CONTAINER_NAME --previous
   ```
5. Check the node, to rule out node-level pressure and see how full it is:
   ```bash
   kubectl describe node NODE_NAME
   ```
   Look at the `MemoryPressure` condition and the "Allocated resources" section.
6. For runtime-managed memory (JVM, Node.js, Go), check that heap limits are set below the container limit, leaving headroom for non-heap memory.

## Resolution
- If the workload genuinely needs more memory, raise `limits.memory` (and usually `requests.memory`) based on observed peak usage plus headroom, then roll out.
- If memory grows without bound, treat it as a leak: capture heap profiles or dumps and fix the code. Raising the limit only delays the next kill.
- Tune runtime settings so the heap fits inside the limit (for example, a JVM max heap as a percentage of the container memory).
- Reduce peak usage: smaller batch sizes, streaming instead of loading whole files, limits on concurrent requests.
- For critical workloads, setting requests equal to limits gives the Pod the `Guaranteed` QoS class, which also makes it the last to be evicted under node memory pressure.

## Prevention
- Set memory requests from real usage data, and alert when usage approaches the limit.
- Load-test with realistic data sizes before production.
- Watch restart counts and `OOMKilled` reasons in monitoring.
- Use a LimitRange to give sensible default requests and limits in each namespace (see `resource-quota-exceeded`).

## Related runbooks
`crashloop`, `container-exit-codes`, `node-pressure-eviction`, `cpu-throttling`, `resource-quota-exceeded`
