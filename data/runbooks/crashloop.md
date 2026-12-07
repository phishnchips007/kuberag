---
id: crashloop
title: CrashLoopBackOff - a container keeps crashing and restarting
category: workloads
keywords: [CrashLoopBackOff, "Back-off restarting failed container", BackOff, restartCount, "kubectl logs --previous", restartPolicy, exit code]
sources:
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/
  - https://kubernetes.io/docs/tasks/debug/debug-application/determine-reason-pod-failure/
---
# CrashLoopBackOff - a container keeps crashing and restarting

## Summary
`CrashLoopBackOff` is not an error. It is a *waiting* state: the container started, exited, and the kubelet is pausing before it starts it again. The real cause is whatever made the container exit, and it is almost always in the previous container's logs, its exit code, or its termination reason. Fix that cause; the back-off clears by itself.

## Symptoms
- `kubectl get pods` shows `STATUS: CrashLoopBackOff` and a `RESTARTS` count that keeps growing, with `READY 0/1`.
- `kubectl describe pod` shows the current state as `Waiting` with reason `CrashLoopBackOff`, and `Last State: Terminated` with a reason (often `Error`, sometimes `OOMKilled` or `Completed`) and an exit code.
- Events include a Warning with reason `BackOff` and the message "Back-off restarting failed container".
- The pod alternates briefly between `Running`, `Error` or `Completed`, and `CrashLoopBackOff`.

## How it works
A Pod's `spec.restartPolicy` defaults to `Always` (other values: `OnFailure`, `Never`). With `Always` or `OnFailure`, the kubelet restarts an exited container, but with an exponential delay: 10 s, 20 s, 40 s, and so on, capped at 300 s (five minutes). If a container then runs cleanly for 10 minutes, the delay resets. While the kubelet is waiting out that delay, the status shows `CrashLoopBackOff`.

Newer kubelets make these timings configurable: a beta feature in v1.35 adds a kubelet setting `maxContainerRestartPeriod` (1 s to 300 s), and an alpha feature starts the delay at 1 s with a 60 s cap. On most clusters the classic 10 s → 300 s behaviour still applies, so do not expect fast retries.

Because the container *did* start, scheduling, image pull and volume mounts already succeeded. That rules out a whole class of problems (see `pod-pending-insufficient-resources`, `imagepull`, `volume-mount-failures`).

## Common causes
- **Application error at startup**: an exception, a missing file, a bad command-line flag, or a dependency (database, API) that isn't reachable. Usually exit code 1.
- **Missing or wrong configuration**: an expected environment variable, ConfigMap value or Secret value is absent or malformed, so the app exits on startup.
- **The process finishes**: the container runs a script or command that completes (exit code 0, reason `Completed`). With `restartPolicy: Always` this loops forever. Long-running services must stay in the foreground; one-off work belongs in a Job.
- **Liveness probe kills it**: a misconfigured or too-strict liveness probe restarts a container that is actually healthy, or still starting (see `probe-failures`).
- **Memory limit exceeded**: `Last State` reason `OOMKilled`, exit code 137 (see `oomkilled`).
- **Wrong command or entrypoint**: exit code 127 (command not found) or 126 (not executable) (see `container-exit-codes`).
- **Permission problems**: the image expects to run as root or write to a read-only filesystem, and a security context prevents it.

## Investigation
1. Read the state, last state and exit code:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
   Look at `Last State: Terminated`, `Reason`, `Exit Code`, `Started`/`Finished` (how long it lived), `Restart Count`, and the Events at the bottom.
2. Read the logs of the container that crashed, not the one currently waiting:
   ```bash
   kubectl logs POD_NAME -n NAMESPACE -c CONTAINER_NAME --previous
   ```
   Without `--previous` you often get an empty log, because the new container hasn't started yet.
3. Check the termination message, if the app writes one (default path `/dev/termination-log`):
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o go-template='{{range .status.containerStatuses}}{{.lastState.terminated.message}}{{end}}'
   ```
   Setting `terminationMessagePolicy: FallbackToLogsOnError` makes Kubernetes use the tail of the log (up to 2048 bytes or 80 lines) when the file is empty and the container failed.
4. Compare what is running with what you meant to run:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o yaml
   ```
   Check `command`, `args`, `env`, `envFrom`, mounted ConfigMaps and Secrets, the probes, resources and `securityContext`.
5. If the logs are empty and the container dies too fast to inspect, debug a copy with a shell and its command overridden, so it stays up:
   ```bash
   kubectl debug POD_NAME -n NAMESPACE -it --copy-to=POD_NAME-debug --container=CONTAINER_NAME -- sh
   ```
6. Look at recent namespace events in time order for related failures (probes, OOM, failing dependencies):
   ```bash
   kubectl get events -n NAMESPACE --sort-by=.lastTimestamp
   ```

## Resolution
- Fix the application or configuration error the previous logs show, then roll out a new version (for a Deployment, `kubectl rollout restart deployment/NAME` after correcting the config).
- If a probe is killing a slow-starting container, add a `startupProbe` or relax the liveness thresholds instead of removing the probe.
- If the reason is `OOMKilled`, follow `oomkilled`. Raising the memory limit without understanding usage only hides a leak.
- If the container exits 0 on purpose, run it as a Job or make the main process run in the foreground.
- Do not assume every CrashLoopBackOff is an OOM problem or a probe problem: the exit code and previous logs decide.

## Prevention
- Make applications log a clear reason to stdout/stderr before exiting, and write a short termination message.
- Validate configuration at startup with a clear error, rather than failing later.
- Use startup probes for slow starters; keep liveness probes cheap and independent of downstream dependencies.
- Alert on restart count increasing, not only on Pod phase.

## Related runbooks
`oomkilled`, `container-exit-codes`, `probe-failures`, `create-container-config-error`, `init-container-failures`, `deployment-rollout-stuck`
