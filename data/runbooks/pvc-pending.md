---
id: pvc-pending
title: PersistentVolumeClaim stuck in Pending
category: storage
keywords: [PersistentVolumeClaim, PVC, Pending, "waiting for first consumer", WaitForFirstConsumer, Immediate, StorageClass, "no persistent volumes available for this claim", ProvisioningFailed, "storageclass.kubernetes.io/is-default-class", "storageClassName", accessModes, ReadWriteOnce, ReadWriteMany, "unbound immediate PersistentVolumeClaims", provisioner, CSI]
sources:
  - https://kubernetes.io/docs/concepts/storage/persistent-volumes/
  - https://kubernetes.io/docs/concepts/storage/storage-classes/
---
# PersistentVolumeClaim stuck in Pending

## Summary
A PersistentVolumeClaim (PVC) is a request for storage. It stays `Pending` until it's bound to a PersistentVolume (PV), either an existing one that matches, or a new one created ("dynamically provisioned") by the StorageClass's provisioner. A Pending PVC is normal with `WaitForFirstConsumer` until a Pod uses it. Otherwise it means no matching PV exists and nothing can provision one. Pods using an unbound claim stay Pending too.

## Symptoms
- `kubectl get pvc` shows `STATUS: Pending` with no `VOLUME`.
- `kubectl describe pvc` shows events such as:
  - `WaitForFirstConsumer: waiting for first consumer to be created before binding` (normal until a Pod is scheduled)
  - `no persistent volumes available for this claim and no storage class is set`
  - `storageclass.storage.k8s.io "fast" not found`
  - `ProvisioningFailed: failed to provision volume with StorageClass ...` followed by a cloud or driver error (quota, unsupported parameters, permissions)
  - `waiting for a volume to be created, either by external provisioner "ebs.csi.aws.com" or manually created by system administrator` for a long time (the provisioner isn't running).
- A Pod using it: `FailedScheduling ... pod has unbound immediate PersistentVolumeClaims`.

## How it works
- **Binding** is one-to-one: one PVC binds one PV whose capacity is at least the request, with compatible access modes, `volumeMode` and StorageClass (and labels, if the claim has a `selector`). If no such PV exists and no provisioner creates one, the claim stays unbound indefinitely. For example, a 100 Gi claim won't bind to any of fifty 50 Gi volumes.
- **StorageClass and defaults**: a PVC without `storageClassName` gets the cluster's default StorageClass (marked `storageclass.kubernetes.io/is-default-class: "true"`), provided the DefaultStorageClass admission plugin is on. A PVC with `storageClassName: ""` explicitly asks for *no* class, so it only binds to pre-created PVs without a class. A claim with a non-empty `selector` can't be dynamically provisioned.
- **volumeBindingMode**: `Immediate` (default) binds and provisions as soon as the PVC is created, before knowing where the Pod will run, which can create a volume in the wrong zone. `WaitForFirstConsumer` waits until a Pod using the claim is scheduled, then provisions in that Pod's zone. With it, Pending-until-used is expected.
- **Access modes**: `ReadWriteOnce` (one node at a time), `ReadOnlyMany`, `ReadWriteMany` (many nodes, needs a driver that supports it, such as NFS-style file storage), `ReadWriteOncePod` (one Pod, CSI only). Asking for RWX from a block-storage class that only supports RWO fails.
- Provisioners (usually CSI drivers) run as controllers in the cluster. If the driver isn't installed or lacks cloud permissions, provisioning never happens.

## Common causes
- No default StorageClass, and the PVC doesn't name one.
- A misspelled or non-existent StorageClass.
- The CSI driver/provisioner isn't installed, or its controller is crashing, or it lacks IAM/cloud permissions.
- Cloud quota or capacity reached for that disk type or zone.
- An access mode the storage can't provide (RWX on block storage).
- Static PVs that don't match the claim's size, class, mode or selector; or a PVC pre-bound by `volumeName` to a PV that's already bound elsewhere.
- `WaitForFirstConsumer` with no Pod yet (not a fault), or a Pod that can't be scheduled for other reasons.

## Investigation
1. Read the claim's events:
   ```bash
   kubectl describe pvc PVC_NAME -n NAMESPACE
   ```
2. Check StorageClasses and which is default:
   ```bash
   kubectl get storageclass
   kubectl get storageclass CLASS_NAME -o yaml
   ```
   Note `provisioner`, `volumeBindingMode`, `parameters` and `allowVolumeExpansion`.
3. Check the provisioner is running:
   ```bash
   kubectl get pods -A | grep -i -E 'csi|provisioner'
   kubectl logs -n kube-system CSI_CONTROLLER_POD -c csi-provisioner
   ```
4. For static provisioning, compare available PVs with the claim:
   ```bash
   kubectl get pv
   ```
5. If it's `WaitForFirstConsumer`, check the Pod that uses it, and why it isn't scheduled (`kubectl describe pod`).

## Resolution
- Set `storageClassName` to a valid class, or mark exactly one class as default.
- Install or fix the CSI driver and its permissions.
- Request an access mode the storage supports, or switch to a file-storage class for RWX.
- Free cloud quota or choose another zone or disk type.
- Create a matching PV for static provisioning, or fix the `volumeName`/`claimRef` pre-binding.
- Prefer `WaitForFirstConsumer` for zonal storage, so volumes are created where the Pod runs.

## Prevention
- Keep exactly one default StorageClass, using `WaitForFirstConsumer` for zonal disks.
- Monitor provisioning failures and storage quotas.
- Use PVC templates from a reviewed chart, rather than hand-written claims.

## Related runbooks
`volume-mount-failures`, `statefulset-rollout-stuck`, `pod-pending-insufficient-resources`, `pod-pending-taints-affinity`, `resource-quota-exceeded`
