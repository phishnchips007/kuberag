---
id: configmap-secret-not-updating
title: Changed ConfigMap or Secret not picked up by running Pods
category: workloads
keywords: [ConfigMap, Secret, subPath, "environment variables not updated", envFrom, "kubectl rollout restart", immutable, "configMapAndSecretChangeDetectionStrategy", "projected volume", "config reload", "stale config"]
sources:
  - https://kubernetes.io/docs/concepts/configuration/configmap/
  - https://kubernetes.io/docs/concepts/configuration/secret/
  - https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
---
# Changed ConfigMap or Secret not picked up by running Pods

## Summary
You updated a ConfigMap or Secret, but the application still uses the old value. Whether a running Pod ever sees the change depends on *how* it consumes it. Environment variables are read once, at container start, and never change. Mounted volumes update eventually, after a delay. `subPath` mounts never update. Even when files do update, the application must notice and reload them.

## Symptoms
- `kubectl get configmap NAME -o yaml` shows the new value, but the app behaves as before.
- `kubectl exec POD -- env` shows old values.
- Files in a mounted volume change after a minute or so, but the app doesn't reload.
- Some Pods use new config and some old: the ones restarted since the change have the new value.
- An attempt to edit the object fails because it was created with `immutable: true`.

## How it works
- **Environment variables** (`env.valueFrom` or `envFrom`): resolved when the container starts. A ConfigMap change does not update them; the container must be restarted.
- **Volume mounts**: the kubelet periodically syncs mounted ConfigMap and Secret volumes, so files update *eventually*. The delay is the kubelet sync period plus its cache delay (by default the kubelet uses a watch to detect changes, via `configMapAndSecretChangeDetectionStrategy: Watch`). Updates are applied atomically through a symlink swap (`..data`), which some file watchers don't notice.
- **subPath mounts**: a single file mounted with `subPath` is copied in at start and **never** receives updates.
- **Immutable** ConfigMaps/Secrets (`immutable: true`, stable since v1.21) can't be changed and the flag can't be reverted. You must create a new object (with a new name) and point Pods at it. The upside is less load on the API server and no accidental changes.
- Size limit: 1 MiB per object.

## Common causes
- Config consumed as environment variables, with no restart after the change.
- `subPath` mounts.
- The application reads config only at startup, or its file watcher ignores symlink swaps.
- The change was applied in the wrong namespace or to a differently named object (for example generators that add a content hash to the name, while the old Pods still reference the old name).
- GitOps tooling reverted the manual change.

## Investigation
1. Confirm the object really has the new value, in the right namespace:
   ```bash
   kubectl get configmap NAME -n NAMESPACE -o yaml
   ```
2. See how the Pod consumes it:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o yaml | grep -nE -B2 -A6 'configMap|secret|subPath'
   ```
3. Compare what the container sees:
   ```bash
   kubectl exec POD_NAME -n NAMESPACE -- env | grep KEY_NAME
   kubectl exec POD_NAME -n NAMESPACE -- cat /path/to/mounted/file
   ```
4. Check when the Pod started, compared with when the config changed (`kubectl get pod -o jsonpath='{.status.startTime}'`).

## Resolution
- Restart the workload so new Pods read the new values. This is a rolling, zero-downtime restart for a Deployment:
  ```bash
  kubectl rollout restart deployment/NAME -n NAMESPACE
  ```
- Replace `subPath` mounts with whole-directory mounts if live updates are needed.
- Make the app reload config on file change (watch the directory, not the file), or on a signal.
- Use versioned or hash-suffixed ConfigMap names (Kustomize `configMapGenerator`, Helm checksum annotations), so a config change changes the Pod template and triggers a rollout automatically.

## Prevention
- Treat config changes like code changes: version them and roll them out.
- Use immutable, versioned ConfigMaps for configuration that shouldn't change in place.
- Document for each app whether it hot-reloads or needs a restart.

## Related runbooks
`create-container-config-error`, `deployment-rollout-stuck`, `volume-mount-failures`
