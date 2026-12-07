---
id: init-container-failures
title: Init container failures - Pod stuck in Init:Error, Init:CrashLoopBackOff or Init:0/N
category: workloads
keywords: [initContainers, "Init:Error", "Init:CrashLoopBackOff", "Init:0/1", "Init:0/2", PodInitializing, initContainerStatuses, "Initialized=False", "wait-for", sidecar]
sources:
  - https://kubernetes.io/docs/concepts/workloads/pods/init-containers/
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/
---
# Init container failures - Pod stuck in Init:Error, Init:CrashLoopBackOff or Init:0/N

## Summary
Init containers run before the app containers, one at a time, and each must finish successfully before the next starts. If one fails or never finishes, the app containers never start and the Pod stays in an `Init:` status. Because the main container never ran, its logs are empty. You must read the *init container's* logs by naming it.

## Symptoms
- `kubectl get pods` shows `Init:0/2` (zero of two init containers done), `Init:Error`, `Init:CrashLoopBackOff`, or `PodInitializing` for a long time.
- `kubectl describe pod` shows an `Init Containers:` section with one container `Waiting` or `Terminated` with a non-zero exit code. The Pod condition `Initialized` is `False`, and the Pod phase is `Pending`.
- `kubectl logs POD_NAME` returns an error or nothing, because by default it reads the (unstarted) app container.

## How it works
- Init containers are listed in `spec.initContainers` and run strictly in order. App containers start only after all of them have succeeded.
- If an init container fails and the Pod's `restartPolicy` is `Always` or `OnFailure`, the kubelet retries it with back-off, which shows as `Init:CrashLoopBackOff`. With `restartPolicy: Never`, an init failure fails the whole Pod.
- Init containers don't support `lifecycle`, `livenessProbe`, `readinessProbe` or `startupProbe`. A readiness probe on one is rejected at validation.
- For scheduling, the Pod's effective request is the larger of the biggest single init container request and the sum of app container requests. An init container with a large request can stop a Pod from being scheduled.
- Native **sidecars** are declared as init containers with their own `restartPolicy: Always`. They start in order but keep running alongside the app, instead of having to finish.
- Status for each init container is in `.status.initContainerStatuses`.

## Common causes
- A "wait for dependency" init container (for example a loop running `nslookup my-database` or `until nc -z db 5432`) that never succeeds, because the dependency's Service doesn't exist, has no endpoints, is in another namespace, or a NetworkPolicy blocks it.
- Database migrations in an init container that fail (bad migration, locked schema, wrong credentials).
- Missing ConfigMap/Secret or volume used only by the init container.
- Image pull problems for the init container image (shows `Init:ImagePullBackOff`).
- The init container exits non-zero due to a script error, or is OOMKilled because its memory limit is tiny.

## Investigation
1. Find which init container is stuck, and how it ended:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .status.initContainerStatuses[*]}{.name}{"\t"}{.ready}{"\t"}{.state}{"\n"}{end}'
   ```
2. Read that init container's logs (add `--previous` if it has restarted):
   ```bash
   kubectl logs POD_NAME -n NAMESPACE -c INIT_CONTAINER_NAME
   kubectl logs POD_NAME -n NAMESPACE -c INIT_CONTAINER_NAME --previous
   ```
3. If it waits for a dependency, test that dependency from a debug pod in the same namespace: DNS name, Service endpoints, port (see `service-no-endpoints`, `dns-resolution-failures`, `networkpolicy-blocking`).
4. Check its image, command, env, volumes and resources in `kubectl get pod POD_NAME -n NAMESPACE -o yaml` under `initContainers`.

## Resolution
- Fix the dependency the init container is waiting for, or point it at the right name (`service.namespace.svc.cluster.local` for other namespaces).
- Fix the failing migration or script, then let the controller create a new Pod.
- Give wait loops a timeout and a clear log message, so a stuck init is visible.
- For long-running helpers (proxies, log shippers), use native sidecars (`restartPolicy: Always` on the init container) instead of ordinary init containers.
- Consider `activeDeadlineSeconds` on Jobs so failing init containers don't retry forever.

## Prevention
- Keep init containers small, single-purpose and idempotent; they may run more than once.
- Log progress from wait loops.
- Prefer apps that retry dependencies themselves over hard init-time gates, where possible.

## Related runbooks
`crashloop`, `service-no-endpoints`, `dns-resolution-failures`, `networkpolicy-blocking`, `create-container-config-error`, `imagepull`
