---
id: pod-stuck-terminating
title: Pod stuck in Terminating
category: workloads
keywords: [Terminating, finalizers, deletionTimestamp, terminationGracePeriodSeconds, "--grace-period=0 --force", preStop, SIGTERM, "node unreachable", "kubectl delete pod --force"]
sources:
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/concepts/overview/working-with-objects/finalizers/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
  - https://kubernetes.io/docs/concepts/architecture/nodes/
---
# Pod stuck in Terminating

## Summary
A Pod shows `Terminating` from the moment it's deleted until the kubelet confirms its containers have stopped and every finalizer has been removed. A few seconds to `terminationGracePeriodSeconds` (default 30 s) is normal. Stuck for many minutes means one of three things: the node running it is gone or unhealthy, a finalizer is never being removed, or shutdown hooks are hanging.

## Symptoms
- `kubectl get pods` shows `STATUS: Terminating` for much longer than the grace period.
- `kubectl get pod POD_NAME -o yaml` shows `metadata.deletionTimestamp` set, and possibly `metadata.finalizers` listing one or more entries.
- The node the Pod was on may be `NotReady` or missing from `kubectl get nodes`.
- A StatefulSet replacement Pod doesn't appear, because the old Pod with the same name still exists.

## How it works
Graceful deletion:
1. The API server sets `deletionTimestamp` and marks the Pod as terminating. Endpoints controllers stop sending it Service traffic.
2. The kubelet runs any `preStop` hook, then sends SIGTERM to the containers.
3. If they're still running when the grace period (default 30 seconds) runs out, the kubelet sends SIGKILL.
4. The kubelet reports the Pod as stopped, and the API object is removed **once its finalizer list is empty**.

**Finalizers** are keys in `metadata.finalizers` that tell the API server "don't delete this object until a controller has done its cleanup." When an object with finalizers is deleted, the API server sets `deletionTimestamp`, answers with HTTP 202, and leaves the object in Terminating. After `deletionTimestamp` is set, finalizers can be removed but not added, and the deletion can't be cancelled.

**Unreachable nodes**: if the node is down, nobody is left to confirm the containers stopped, so the Pod object waits. The control plane deliberately does not assume they stopped, because on a network partition they might still be running.

## Common causes
- The node is `NotReady`, shut down, or partitioned from the control plane (see `node-not-ready`).
- A finalizer owned by a controller that is broken, uninstalled or failing (custom operators, service meshes, storage drivers).
- A `preStop` hook or an application that hangs on shutdown, combined with a very long `terminationGracePeriodSeconds`.
- The container runtime on the node is stuck (for example on an unresponsive storage mount).
- A validating or mutating admission webhook rejecting the updates that would remove the finalizer.

## Investigation
1. Inspect the object:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.metadata.deletionTimestamp}{"\n"}{.metadata.finalizers}{"\n"}{.spec.nodeName}{"\n"}{.spec.terminationGracePeriodSeconds}{"\n"}'
   ```
2. Check the node it ran on:
   ```bash
   kubectl get node NODE_NAME
   kubectl describe node NODE_NAME
   ```
3. If there are finalizers, find which controller owns each one (its name usually reveals it), and check that controller's Pods and logs.
4. Check events and the kubelet's view:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
   On the node, the kubelet logs (for example `journalctl -u kubelet`) show whether it's trying to stop the containers.
5. Look for webhooks that intercept Pod updates:
   ```bash
   kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
   ```

## Resolution
- **Node problem**: recover the node, and the kubelet completes the deletion. If the node is permanently gone, delete the Node object; Pods bound to it are then cleaned up.
- **Broken finalizer controller**: fix or restore that controller so it finishes its cleanup. Removing a finalizer by hand should be the last resort, used only once you understand what cleanup it guards (for example detaching storage) and have done it yourself:
  ```bash
  kubectl patch pod POD_NAME -n NAMESPACE --type=merge -p '{"metadata":{"finalizers":null}}'
  ```
- **Slow shutdown**: fix the `preStop` hook or the app's SIGTERM handling; set a realistic grace period.
- **Force delete** removes only the API object, immediately, without confirming the containers stopped:
  ```bash
  kubectl delete pod POD_NAME -n NAMESPACE --grace-period=0 --force
  ```
  This is risky for StatefulSets: if the old container is still running on a partitioned node, two Pods with the same identity may run and write to the same storage. Only do it when you know the old container is dead.

## Prevention
- Handle SIGTERM promptly; keep `preStop` hooks short.
- Monitor controllers that own finalizers, and uninstall operators cleanly (remove their custom resources first).
- Alert on Pods in Terminating longer than a few minutes.

## Related runbooks
`node-not-ready`, `namespace-stuck-terminating`, `statefulset-rollout-stuck`, `admission-webhook-failures`, `volume-mount-failures`
