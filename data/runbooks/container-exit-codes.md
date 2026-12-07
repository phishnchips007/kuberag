---
id: container-exit-codes
title: Container exit codes - what 0, 1, 126, 127, 137, 139 and 143 mean
category: workloads
keywords: ["exit code", "exit code 1", "exit code 126", "exit code 127", "exit code 137", "exit code 139", "exit code 143", SIGKILL, SIGTERM, SIGSEGV, Completed, Error, terminationMessagePath, lastState.terminated]
sources:
  - https://kubernetes.io/docs/tasks/debug/debug-application/determine-reason-pod-failure/
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/
---
# Container exit codes - what 0, 1, 126, 127, 137, 139 and 143 mean

## Summary
When a container stops, Kubernetes records its exit code and a reason in `status.containerStatuses[].lastState.terminated`. The exit code is the fastest clue to *what kind* of failure happened. Codes from 0 to 125 come from the application itself. 126 and 127 mean the command couldn't run. Codes above 128 mean the process was killed by a signal, where the code is 128 plus the signal number.

## Symptoms
- `kubectl describe pod` shows a section like `Last State: Terminated, Reason: Error, Exit Code: 1`.
- `kubectl get pods` may show `Error`, `Completed`, `OOMKilled` or `CrashLoopBackOff`.
- For Jobs, failed Pods show a non-zero exit code and the Job counts them against its `backoffLimit`.

## How it works
Reading the code:

| Exit code | Meaning | Typical Kubernetes reason | What to check |
|---|---|---|---|
| 0 | Process finished successfully | `Completed` | Was it supposed to keep running? A finished process under `restartPolicy: Always` loops. |
| 1 | General application error | `Error` | Previous logs: an exception, bad config, failed dependency. |
| 2 | Misuse of a shell builtin / bad arguments (convention) | `Error` | Command-line flags and args. |
| 126 | Command found but not executable | `Error` or `ContainerCannotRun` | File permissions, wrong architecture binary, `noexec` mount. |
| 127 | Command not found | `Error` or `ContainerCannotRun` | `command`/`args` in the spec, `PATH`, entrypoint in the image, shell missing in distroless images. |
| 128+n | Killed by signal n | depends | See the signal rows below. |
| 137 | 128+9, SIGKILL | `OOMKilled` or `Error` | If reason is `OOMKilled`: memory limit. Otherwise a forced kill after the grace period, or a kill from outside. |
| 139 | 128+11, SIGSEGV (segmentation fault) | `Error` | Native crash: bad library, incompatible base image or architecture, memory corruption. |
| 143 | 128+15, SIGTERM | `Error` or `Completed` | Graceful shutdown request: Pod deletion, rollout, eviction, scale-down, or a liveness probe failure. Normal during rollouts. |

Important distinctions:
- **137 does not always mean OOM.** It only means SIGKILL. The kubelet sends SIGKILL when a container doesn't stop within its termination grace period (default 30 seconds) after SIGTERM. Confirm with the `Reason` field: only `OOMKilled` means memory.
- **143 is often fine.** It's what a well-behaved app returns when it shuts down after SIGTERM. It's a problem only when nobody asked the Pod to stop, which points to liveness probe failures or eviction.
- Applications can choose any code from 0 to 255; check the app's own documentation for codes it defines.

An application can also write a short explanation to its termination message file (default `/dev/termination-log`, up to 4096 bytes). It appears in `lastState.terminated.message`. With `terminationMessagePolicy: FallbackToLogsOnError`, Kubernetes uses the last lines of the log instead, when the file is empty and the container failed.

## Common causes
- Exit 1: unhandled exception, failed connection to a database at startup, invalid configuration.
- Exit 126/127: wrong `command` in the Pod spec, a script without the executable bit, Windows line endings in a shell script, a binary built for another CPU architecture.
- Exit 137: memory limit (with `OOMKilled`), or an app that ignores SIGTERM and is killed after the grace period.
- Exit 139: incompatible native libraries, for example musl vs glibc mismatches.
- Exit 143: rollout, scale-down, eviction, or the kubelet restarting the container after liveness probe failures.

## Investigation
1. Get the reason and code for every container in the Pod:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .status.containerStatuses[*]}{.name}{"\t"}{.lastState.terminated.reason}{"\t"}{.lastState.terminated.exitCode}{"\n"}{end}'
   ```
   For init containers, use `.status.initContainerStatuses`.
2. Read the termination message and the previous logs:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o go-template='{{range .status.containerStatuses}}{{.lastState.terminated.message}}{{end}}'
   kubectl logs POD_NAME -n NAMESPACE -c CONTAINER_NAME --previous
   ```
3. Check what else happened around the same time (probe failures, evictions, deletions):
   ```bash
   kubectl get events -n NAMESPACE --field-selector involvedObject.name=POD_NAME --sort-by=.lastTimestamp
   ```
4. For 126/127, check the effective command and image entrypoint:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.spec.containers[*].command} {.spec.containers[*].args}'
   ```

## Resolution
- 1: fix the application or config error shown in the logs.
- 126/127: correct the command, add the executable bit, use the right architecture, or install the missing shell/binary.
- 137 with `OOMKilled`: follow `oomkilled`. 137 without it: make the app handle SIGTERM and exit within `terminationGracePeriodSeconds`, or raise the grace period if shutdown legitimately takes longer.
- 139: rebuild with compatible libraries and base image.
- 143 unexpectedly: look for liveness probe failures (`probe-failures`) or evictions (`node-pressure-eviction`).

## Prevention
- Handle SIGTERM in every long-running service and finish in-flight work quickly.
- Use clear, documented exit codes and write a termination message.
- Test images on the same architecture as production nodes.

## Related runbooks
`crashloop`, `oomkilled`, `probe-failures`, `pod-stuck-terminating`, `job-failures`
