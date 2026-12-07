---
id: hpa-not-scaling
title: HorizontalPodAutoscaler not scaling - targets show <unknown>
category: workloads
keywords: [HorizontalPodAutoscaler, HPA, "<unknown>", "metrics-server", "metrics.k8s.io", FailedGetResourceMetric, "missing request for cpu", "unable to get metrics", stabilizationWindowSeconds, tolerance, "kubectl top", "kubectl get hpa", minReplicas, maxReplicas, ScalingLimited]
sources:
  - https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/
  - https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
  - https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
---
# HorizontalPodAutoscaler not scaling - targets show <unknown>

## Summary
An HPA changes a workload's replica count based on metrics. If it can't read metrics, it shows `<unknown>` targets and does nothing. If it can read them, it may still not scale because of tolerance, stabilization windows, min/max bounds, or because pods have no resource requests to compute utilization against. Work out whether the problem is **no metrics**, **metrics but no decision**, or **decision but no new Pods**.

## Symptoms
- `kubectl get hpa` shows `TARGETS <unknown>/70%` (no metrics), or a real value that is clearly above target while `REPLICAS` doesn't change.
- `kubectl describe hpa NAME` shows conditions such as `AbleToScale`, `ScalingActive` (False means it can't compute a recommendation) and `ScalingLimited` (True means min/max bounds are capping it), and Warning events like `FailedGetResourceMetric` with messages such as "unable to get metrics for resource cpu" or "missing request for cpu".
- Replica count flaps up and down, or scales down only after several minutes.
- The HPA raises replicas but new Pods stay Pending (a capacity problem, not an HPA problem).

## How it works
- Resource metrics (CPU, memory) come from the `metrics.k8s.io` API, usually served by **Metrics Server**, which is installed separately. Custom and external metrics come from `custom.metrics.k8s.io` and `external.metrics.k8s.io` adapters.
- The algorithm: `desiredReplicas = ceil(currentReplicas × currentMetricValue / desiredMetricValue)`. If the ratio is within the **tolerance** (default 0.1, so ±10%), nothing happens.
- **Utilization targets are a percentage of the container's resource request.** If any container in the Pod has no request for that resource, utilization can't be computed and the HPA takes no action for that metric.
- The controller runs every 15 seconds by default. Scale-down uses a **stabilization window of 300 seconds** by default, so it scales down only to the highest recommendation of the last five minutes. Scale-up has no window by default; the default scale-up policy allows doubling, or adding 4 Pods, per 15 seconds, whichever is larger.
- Pods that aren't Ready yet are treated carefully for CPU (an initial readiness delay of 30 s and a CPU initialization period of 5 minutes), so startup spikes don't trigger scaling.
- If one metric is unavailable and another suggests scaling down, the HPA skips scale-down; scale-up can still happen.

## Common causes
- Metrics Server not installed, not running, or its APIService unavailable (TLS or network problems between the API server and Metrics Server).
- Containers without `resources.requests.cpu` (or memory) while the HPA uses a utilization target. This includes sidecars without requests.
- The workload's own `spec.replicas` keeps being re-applied by CI/GitOps, fighting the HPA.
- `maxReplicas` reached (`ScalingLimited`), or `minReplicas` holds replicas up.
- Expectation mismatch: scale-down waiting out the 5-minute window, or load within the 10% tolerance.
- New replicas can't be scheduled (see `pod-pending-insufficient-resources`) or are blocked by quota (see `resource-quota-exceeded`).

## Investigation
1. HPA state, conditions and events:
   ```bash
   kubectl get hpa -n NAMESPACE
   kubectl describe hpa NAME -n NAMESPACE
   ```
2. Is the metrics pipeline working?
   ```bash
   kubectl get apiservices v1beta1.metrics.k8s.io
   kubectl top pods -n NAMESPACE
   kubectl get pods -n kube-system -l k8s-app=metrics-server
   kubectl logs -n kube-system -l k8s-app=metrics-server
   ```
   `kubectl top` failing with "Metrics API not available" points to Metrics Server.
3. Do all containers have requests?
   ```bash
   kubectl get deployment NAME -n NAMESPACE -o jsonpath='{range .spec.template.spec.containers[*]}{.name}{"\t"}{.resources.requests}{"\n"}{end}'
   ```
4. Is something else setting replicas? Check the Deployment's change history and your GitOps tool for a hard-coded `replicas` field.
5. If replicas went up but Pods are Pending, switch to `pod-pending-insufficient-resources`.

## Resolution
- Install or repair Metrics Server (check its APIService shows `Available=True`).
- Add CPU/memory requests to every container that the utilization metric covers.
- Remove `spec.replicas` from manifests managed alongside an HPA.
- Adjust `minReplicas`/`maxReplicas`, or tune `behavior` (stabilization windows and policies) if scaling is too slow or flaps.
- Make sure the cluster (or cluster autoscaler) can add capacity for the extra Pods.

## Prevention
- Always define requests for autoscaled workloads.
- Alert on HPA `ScalingActive=False` and on `ScalingLimited=True` for long periods.
- Load-test scaling behaviour before relying on it.

## Related runbooks
`cpu-throttling`, `pod-pending-insufficient-resources`, `resource-quota-exceeded`, `deployment-rollout-stuck`
