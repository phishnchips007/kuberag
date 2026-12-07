---
id: create-container-config-error
title: CreateContainerConfigError - a referenced ConfigMap, Secret or key is missing
category: workloads
keywords: [CreateContainerConfigError, "configmap not found", "secret not found", "couldn't find key", configMapKeyRef, secretKeyRef, envFrom, optional, CreateContainerError]
sources:
  - https://kubernetes.io/docs/concepts/configuration/configmap/
  - https://kubernetes.io/docs/concepts/configuration/secret/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
---
# CreateContainerConfigError - a referenced ConfigMap, Secret or key is missing

## Summary
The image pulled fine, but the kubelet could not build the container's configuration, so the container is never created. The usual reason is that the Pod refers to a ConfigMap or Secret (or a key inside one) that doesn't exist in the Pod's namespace. Because the container never ran, there are no application logs: the answer is in the Pod's events.

## Symptoms
- `kubectl get pods` shows `STATUS: CreateContainerConfigError` and `READY 0/1`. `RESTARTS` stays 0.
- `kubectl describe pod` shows the container `Waiting` with reason `CreateContainerConfigError`, and Warning events with messages such as:
  - `configmap "app-config" not found`
  - `secret "db-credentials" not found`
  - `couldn't find key DATABASE_URL in Secret NAMESPACE/db-credentials`
- `kubectl logs` returns nothing useful, because no container exists yet.
- A related status, `CreateContainerError`, means the runtime itself refused to create the container (for example a bad command, a name conflict, or a mount problem). Check its event message; the investigation below still applies.

## How it works
A container can read configuration from ConfigMaps and Secrets in three ways:
- one environment variable from one key (`env[].valueFrom.configMapKeyRef` / `secretKeyRef`);
- all keys as environment variables (`envFrom`);
- files in a mounted volume.

References are resolved by name **in the Pod's own namespace**. If a required Secret is missing, none of the Pod's containers start: the kubelet keeps retrying and records an event each time. If the Secret exists but the referenced key doesn't, the container also fails to start. A reference can be marked `optional: true`, in which case a missing object or key is simply skipped.

Missing ConfigMaps and Secrets used as *volumes* show up differently: the Pod sits in `ContainerCreating` with `FailedMount` events (see `volume-mount-failures`).

Other ConfigMap behaviours worth knowing:
- Keys that are not valid environment variable names are skipped when used with `envFrom`; the Pod still starts, and an event notes the invalid keys.
- ConfigMaps and Secrets are limited to 1 MiB each.

## Common causes
- The ConfigMap or Secret was never created in this namespace (for example it exists in `default` but the app runs in `prod`).
- A typo in the object name or the key name; keys are case-sensitive.
- Deployment order: the app was applied before its config (common with CI pipelines or Helm/Kustomize changes that rename objects).
- A Secret managed by an external operator (External Secrets, Sealed Secrets, a CSI driver) failed to sync, so it doesn't exist yet.
- An object was renamed, for example by a generator adding a hash suffix, while the Pod spec still uses the old name.

## Investigation
1. Read the exact message:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. List what the Pod references:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o yaml | grep -nE -A3 'configMapKeyRef|secretKeyRef|configMapRef|secretRef'
   ```
3. Check the objects exist in the same namespace, and list their keys:
   ```bash
   kubectl get configmap,secret -n NAMESPACE
   kubectl describe configmap CONFIGMAP_NAME -n NAMESPACE
   kubectl get secret SECRET_NAME -n NAMESPACE -o jsonpath='{.data}' | tr ',' '\n' | cut -d: -f1
   ```
   The last command lists key names only. Avoid printing secret values into terminals or tickets.
4. If an operator creates the Secret, check that operator's custom resource status and logs for sync errors.

## Resolution
- Create the missing ConfigMap or Secret in the Pod's namespace, or fix the name or key in the Pod template, then let the controller recreate the Pod (or run `kubectl rollout restart deployment/NAME`).
- If the value is genuinely optional, mark the reference `optional: true` so a missing value doesn't block startup.
- Order deployments so configuration is applied before workloads.
- Fix the upstream secret sync if an operator manages the Secret.

## Prevention
- Keep configuration and workload manifests together in the same release, so they ship together.
- Validate manifests in CI (for example render Helm/Kustomize and check that every referenced object exists).
- Have the application validate its own configuration and fail with a clear message, instead of relying only on Kubernetes references.

## Related runbooks
`configmap-secret-not-updating`, `crashloop`, `volume-mount-failures`, `imagepull`
