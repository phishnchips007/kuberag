---
id: cpu-throttling
title: CPU throttling - slow responses and timeouts below the CPU limit
category: workloads
keywords: ["CPU throttling", "resources.limits.cpu", "CFS quota", "cpu.cfs_quota_us", nr_throttled, container_cpu_cfs_throttled_periods_total, latency, millicores, "500m", "QoS class", Burstable, Guaranteed]
sources:
  - https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
  - https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
---
# CPU throttling - slow responses and timeouts below the CPU limit

## Summary
A CPU limit is a hard ceiling enforced by *throttling*, not by killing. When a container uses its CPU allowance early in a scheduling period, the kernel pauses it until the next period. The container stays alive but gets slow: latency spikes, timeouts, failed health probes. This often happens even when average CPU usage looks well below the limit, because the limit is enforced over short periods (typically 100 ms), not averages.

## Symptoms
- Tail latency (p99) is high and erratic while average CPU usage in dashboards looks moderate.
- Liveness or readiness probes time out intermittently (`Liveness probe failed: ... context deadline exceeded`), which can lead to restarts.
- The metric `container_cpu_cfs_throttled_periods_total` (from cAdvisor/kubelet) rises quickly, and the share of throttled periods is high.
- Startup is slow for runtimes that use bursts of CPU when starting (JVM JIT, interpreters).
- No OOMKilled, no crash, no events. CPU overuse never kills a container.

## How it works
- `resources.requests.cpu` tells the scheduler how much CPU to reserve and sets the container's relative *share* when CPU is contended.
- `resources.limits.cpu` is enforced through the Linux CFS (Completely Fair Scheduler) bandwidth controller: per period (commonly 100 ms) the container may use at most `limit × period` of CPU time. With a limit of `500m` that's 50 ms per 100 ms. A multi-threaded app can burn that 50 ms in 12.5 ms on four cores, and then sit throttled for the remaining 87.5 ms.
- CPU is measured in cores: `1` = one vCPU, `250m` = a quarter of one.
- Memory is different: going over the memory limit kills a process (see `oomkilled`). Going over the CPU limit only slows it.
- QoS class follows from requests and limits: `Guaranteed` when every container's requests equal its limits for CPU and memory, `Burstable` when some requests are set, `BestEffort` when none are.

## Common causes
- CPU limits set close to average usage, leaving no room for bursts.
- Multi-threaded runtimes (JVM, Go, Node.js worker pools) sizing thread pools from the node's core count rather than the container's limit, which exhausts the quota quickly.
- Garbage collection bursts.
- Probes with a 1 s timeout on endpoints that do real work.
- Sidecars sharing the node but not the container. Each container has its own limit, so a sidecar with a tiny limit is throttled too.

## Investigation
1. Compare usage, requests and limits:
   ```bash
   kubectl top pod POD_NAME -n NAMESPACE --containers
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .spec.containers[*]}{.name}{"\t"}{.resources}{"\n"}{end}'
   ```
   `kubectl top` shows averages, which hide throttling.
2. Check throttling metrics in your monitoring: the ratio of `container_cpu_cfs_throttled_periods_total` to `container_cpu_cfs_periods_total` per container. A high ratio during latency spikes confirms throttling.
3. From inside the container (cgroup v2), read the counters directly:
   ```bash
   kubectl exec POD_NAME -n NAMESPACE -- cat /sys/fs/cgroup/cpu.stat
   ```
   Look at `nr_periods`, `nr_throttled` and `throttled_usec`.
4. Correlate probe failures and slow requests with throttling spikes.

## Resolution
- Raise the CPU limit, or remove it for latency-sensitive services while keeping a realistic request. Many teams keep memory limits but drop CPU limits, relying on requests for fair sharing. Agree a policy with your platform team, because LimitRanges or policies may require limits.
- Size thread pools and runtime settings to the container's CPU allowance (for example JVM active processor count, Go's `GOMAXPROCS`).
- Increase probe `timeoutSeconds` so short throttling doesn't trigger restarts (see `probe-failures`).
- Scale out (more replicas) instead of pushing each replica to its limit (see `hpa-not-scaling`).

## Prevention
- Monitor the throttled-period ratio, not just CPU usage.
- Set requests from measured usage; set limits (if any) with burst headroom.
- Load-test with production-like limits.

## Related runbooks
`probe-failures`, `oomkilled`, `hpa-not-scaling`, `resource-quota-exceeded`
