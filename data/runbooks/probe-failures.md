---
id: probe-failures
title: Liveness, readiness and startup probe failures
category: workloads
keywords: [livenessProbe, readinessProbe, startupProbe, Unhealthy, "Liveness probe failed", "Readiness probe failed", "Startup probe failed", failureThreshold, periodSeconds, timeoutSeconds, initialDelaySeconds, "0/1 Running", "connection refused", "context deadline exceeded"]
sources:
  - https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/
---
# Liveness, readiness and startup probe failures

## Summary
Probes are health checks the kubelet runs against each container. Their failures look very different depending on the probe type. A failing **liveness** probe *restarts* the container. A failing **readiness** probe leaves it running but *removes it from Service traffic*. A failing **startup** probe kills the container if it never finishes starting. Most probe incidents are either a probe that is too strict for a slow app, or a probe that checks something the container doesn't control.

## Symptoms
- Events with reason `Unhealthy` and messages like `Liveness probe failed: HTTP probe failed with statuscode: 500`, `Readiness probe failed: Get "http://10.0.1.5:8080/healthz": context deadline exceeded`, or `dial tcp ...: connect: connection refused`.
- **Liveness failing**: `RESTARTS` increases; the event "Container X failed liveness probe, will be restarted"; often `CrashLoopBackOff`. Last state may show exit code 143 or 137.
- **Readiness failing**: the Pod is `Running` but `READY 0/1`; the Service has no endpoints for it, so clients see 503s or connection errors (see `service-no-endpoints`). Rollouts stall because new Pods never become available (see `deployment-rollout-stuck`).
- **Startup failing**: the container is restarted before it ever becomes ready, and liveness/readiness never run.

## How it works
Probe mechanisms:
- `httpGet`: any status from 200 to 399 is success.
- `tcpSocket`: success if a TCP connection opens.
- `exec`: runs a command in the container; exit 0 is success.
- `grpc`: uses the standard gRPC Health Checking Protocol.

Timing fields: `initialDelaySeconds`, `periodSeconds`, `timeoutSeconds` (default 1 second), `successThreshold` and `failureThreshold`. Commonly used defaults are a 10-second period and a failure threshold of 3, so liveness typically restarts a container after about 30 seconds of consecutive failures. Check your version's API reference for exact defaults.

The **startup probe** exists for slow starters. While it runs, liveness and readiness are disabled. The official example uses `failureThreshold: 30` with `periodSeconds: 10`, giving the app up to 300 seconds to start, without making the liveness probe lenient for the rest of its life. If the startup probe never succeeds, the container is killed and handled according to `restartPolicy`.

Readiness feeds the Pod's `Ready` condition, which controls whether the Pod's IP is listed in its Service's EndpointSlices as ready.

## Common causes
- The app takes longer to start (JIT warm-up, migrations, cache loading) than the liveness probe allows, so it's killed in a loop.
- `timeoutSeconds: 1` is too short for an endpoint that does real work, especially under CPU throttling (see `cpu-throttling`).
- The probe hits the wrong port, path or scheme (HTTP vs HTTPS), or the app listens only on `127.0.0.1` while the kubelet probes the Pod IP.
- The liveness endpoint checks downstream dependencies (database, other services). When a dependency blips, every replica restarts at once, which is a cascading failure.
- `exec` probes that use tools missing from a minimal image.
- Readiness intentionally failing during overload or startup, which is correct, but with nothing else able to take traffic.

## Investigation
1. See which probe fails, and its message:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
   Look at the `Liveness:`, `Readiness:`, `Startup:` lines (they show the delay, timeout, period and thresholds) and the `Unhealthy` events.
2. Reproduce the probe from inside the Pod's network, against the Pod IP and port:
   ```bash
   kubectl exec -it POD_NAME -n NAMESPACE -- wget -qO- -T 2 http://localhost:PORT/PATH
   kubectl debug -it POD_NAME -n NAMESPACE --image=busybox --target=CONTAINER_NAME -- wget -qO- -T 2 http://POD_IP:PORT/PATH
   ```
   Time it: an endpoint that sometimes takes 1.5 s fails a 1 s timeout.
3. Compare the app's real startup time (from its logs) with `initialDelaySeconds + failureThreshold × periodSeconds`.
4. Check whether restarts line up with CPU throttling or dependency outages in your monitoring.
5. For readiness, see whether the Pod is listed as ready in its Service:
   ```bash
   kubectl get endpointslices -n NAMESPACE -l kubernetes.io/service-name=SERVICE_NAME -o wide
   ```

## Resolution
- Slow startup: add a `startupProbe` sized to the worst-case startup, instead of a huge `initialDelaySeconds` on liveness.
- Raise `timeoutSeconds` and/or `failureThreshold` to tolerate realistic latency.
- Fix the port, path or scheme; make the app listen on `0.0.0.0` or the Pod IP.
- Make liveness check only "is this process stuck?", not dependencies. Put dependency checks in readiness, if anywhere.
- Prefer `httpGet` or `grpc` over `exec` probes that need tools in the image.

## Prevention
- Give every service separate, cheap `/livez` and `/readyz` endpoints.
- Load-test probe endpoints under CPU limits.
- Review probe settings whenever startup behaviour changes (new migrations, bigger caches).

## Related runbooks
`crashloop`, `service-no-endpoints`, `deployment-rollout-stuck`, `cpu-throttling`, `container-exit-codes`
