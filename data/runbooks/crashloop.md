# CrashLoopBackOff — Repeated Container Crashes
Source: https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/

## Symptoms
A container repeatedly terminates and Kubernetes delays subsequent restart attempts.

## Possible Causes
Application startup errors, missing configuration, unavailable dependencies, failing startup or liveness probes, or memory exhaustion.

## Investigation
Run `kubectl describe pod POD_NAME -n NAMESPACE` to inspect events, container state, and exit codes.
Run `kubectl logs POD_NAME -n NAMESPACE --previous` to examine the previous container's logs.
Inspect environment variables, mounted configuration, health probes, and resource limits.

## Resolution
Fix the underlying application or configuration failure. If probes are causing restarts, review their configuration. Do not assume every CrashLoopBackOff is an OOM issue.
