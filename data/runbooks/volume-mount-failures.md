---
id: volume-mount-failures
title: Volume mount failures - FailedMount, FailedAttachVolume, Multi-Attach error
category: storage
keywords: [FailedMount, FailedAttachVolume, "Multi-Attach error", "Volume is already exclusively attached to one node", "Unable to attach or mount volumes", "timed out waiting for the condition", ContainerCreating, ReadWriteOnce, VolumeAttachment, "MountVolume.SetUp failed", "configmap not found", "permission denied", fsGroup, "kubernetes.io/pvc-protection"]
sources:
  - https://kubernetes.io/docs/concepts/storage/persistent-volumes/
  - https://kubernetes.io/docs/concepts/storage/storage-classes/
  - https://kubernetes.io/docs/concepts/configuration/secret/
  - https://kubernetes.io/docs/concepts/overview/working-with-objects/finalizers/
---
# Volume mount failures - FailedMount, FailedAttachVolume, Multi-Attach error

## Summary
After a Pod is scheduled, its volumes must be **attached** to the node (for network block storage such as cloud disks), then **mounted** into the Pod. If either step fails, the Pod stays in `ContainerCreating` with `FailedAttachVolume` or `FailedMount` events. The most famous variant is `Multi-Attach error`: a `ReadWriteOnce` disk still attached to another node, usually because the old Pod's node died or the old Pod hasn't released it.

## Symptoms
- `kubectl get pods` shows `ContainerCreating` for minutes.
- `kubectl describe pod` shows events such as:
  - `Multi-Attach error for volume "pvc-..." Volume is already exclusively attached to one node and can't be attached to another`
  - `FailedAttachVolume: AttachVolume.Attach failed for volume ... : rpc error: ...` (driver or cloud error)
  - `FailedMount: Unable to attach or mount volumes: unmounted volumes=[data], unattached volumes=[...]: timed out waiting for the condition`
  - `MountVolume.SetUp failed for volume "config" : configmap "app-config" not found` (or `secret ... not found`)
  - `MountVolume.MountDevice failed ... wrong fs type` or `permission denied`
- The problem often follows a node failure, a StatefulSet Pod moving to a new node, or a rolling update of a single-replica Deployment that uses a RWO volume.

## How it works
- **Access modes** say how many nodes may use a volume. `ReadWriteOnce` (RWO) allows one node at a time (several Pods on that same node may share it). `ReadWriteOncePod` allows exactly one Pod. Block storage is usually RWO, so a new Pod on a different node can't mount the volume until it's detached from the old node.
- Attachment is tracked by `VolumeAttachment` objects and done by the CSI driver's controller. Mounting is done by the kubelet with the CSI node plugin on the node.
- Protection finalizers stop storage being deleted while in use: `kubernetes.io/pvc-protection` on PVCs and `kubernetes.io/pv-protection` on PVs keep them `Terminating` until no Pod uses them.
- ConfigMap and Secret volumes are mounted by the kubelet. A missing object blocks the mount unless the volume source is marked `optional: true`.
- `fsGroup` and `runAsUser` in the Pod's `securityContext` decide file ownership. A volume owned by another user can mount but then cause `permission denied` in the app.

## Common causes
- **Multi-Attach**: the previous node is down or unreachable, so the disk is never detached; or a Deployment with `RollingUpdate` and a RWO volume starts the new Pod on another node before the old one stops.
- CSI driver controller or node plugin not running, or lacking cloud permissions to attach.
- Zone mismatch: a zonal disk can't attach to a node in another zone (see `pvc-pending`, use `WaitForFirstConsumer`).
- The node reached its maximum number of attached volumes.
- ConfigMap/Secret referenced by a volume doesn't exist.
- Filesystem problems: wrong `fsType`, a corrupted filesystem, or permission/ownership issues.

## Investigation
1. Read the exact event:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. For attach problems, see where the volume is attached:
   ```bash
   kubectl get pvc PVC_NAME -n NAMESPACE -o jsonpath='{.spec.volumeName}{"\n"}'
   kubectl get volumeattachment | grep PV_NAME
   ```
   Then check that node's health with `kubectl get node OLD_NODE`.
3. Find any other Pod still using the claim:
   ```bash
   kubectl get pods -n NAMESPACE -o wide | grep -i OLD_POD_PREFIX
   kubectl describe pvc PVC_NAME -n NAMESPACE | grep -i "used by"
   ```
4. Check the CSI driver's controller and node Pods and logs:
   ```bash
   kubectl get pods -A -o wide | grep -i csi
   ```
5. For ConfigMap/Secret mounts, confirm the objects exist in the Pod's namespace.

## Resolution
- **Multi-Attach after a node failure**: recover the old node, or once it's confirmed gone, delete the Node object (or the stale VolumeAttachment, following your driver's guidance) so the volume can detach. Never force a disk to two nodes at once; that risks corrupting data.
- **Rolling updates with RWO volumes**: use `strategy: Recreate` for single-replica Deployments, or use a StatefulSet; or use a RWX-capable storage class if the app supports shared access.
- Fix the CSI driver installation and its cloud permissions.
- Keep Pods in the same zone as their disks, using `WaitForFirstConsumer` and zone-aware scheduling.
- Create the missing ConfigMap/Secret, or mark it `optional: true`.
- Set `fsGroup` so the volume's files are accessible to the container's user.

## Prevention
- Prefer StatefulSets or `Recreate` for workloads that own a RWO volume.
- Monitor VolumeAttachment errors and CSI driver health.
- Test node-failure recovery for stateful workloads.

## Related runbooks
`pvc-pending`, `statefulset-rollout-stuck`, `pod-stuck-terminating`, `pod-sandbox-network-failures`, `create-container-config-error`
