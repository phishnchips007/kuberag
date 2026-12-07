# OOMKilled — Container Memory Troubleshooting
Source: https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/

## Symptoms
A container terminates with reason OOMKilled, often with exit code 137. The Pod may restart repeatedly.

## Cause
The container exceeded its memory limit. Exit code 137 alone does not prove OOMKilled; confirm the termination reason.

## Investigation
Run `kubectl describe pod POD_NAME -n NAMESPACE` and inspect Last State, Reason, Exit Code, restart count, and events.
Run `kubectl top pod POD_NAME -n NAMESPACE` to inspect current memory usage if metrics are available.
Run `kubectl logs POD_NAME -n NAMESPACE --previous` to inspect logs from the previous container instance.

## Resolution
Investigate memory leaks or workload spikes. Review resource requests and limits, and adjust them based on measured requirements.
