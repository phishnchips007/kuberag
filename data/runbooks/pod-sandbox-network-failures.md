---
id: pod-sandbox-network-failures
title: Pod stuck in ContainerCreating - FailedCreatePodSandBox and CNI errors
category: networking
keywords: [ContainerCreating, FailedCreatePodSandBox, "failed to set up sandbox container", "network plugin is not ready", "cni config uninitialized", CNI, "failed to allocate", "no IP addresses available", NetworkUnavailable, "node.kubernetes.io/network-unavailable", PodReadyToStartContainers, aws-node, calico, cilium]
sources:
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
  - https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/
  - https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/
  - https://kubernetes.io/docs/tasks/debug/debug-cluster/
---
# Pod stuck in ContainerCreating - FailedCreatePodSandBox and CNI errors

## Summary
Before any container in a Pod starts, the container runtime creates a **sandbox**: the Pod's network namespace, with an IP address assigned by the cluster's network plugin (CNI). If the CNI isn't installed, isn't ready on that node, or has run out of IP addresses, the sandbox fails and the Pod stays in `ContainerCreating`. The event `FailedCreatePodSandBox` is the signature. The other big cause of a long `ContainerCreating` is volumes that can't mount; see `volume-mount-failures`.

## Symptoms
- `kubectl get pods` shows `ContainerCreating` for minutes; the problem may affect only Pods on certain nodes.
- `kubectl describe pod` shows Warning events like:
  - `FailedCreatePodSandBox ... failed to setup network for sandbox ...: plugin type="..." failed (add): ...`
  - `... network plugin is not ready: cni config uninitialized`
  - `... failed to allocate for range 0: no IP addresses available in range set` or cloud CNI errors about exhausted IPs or ENIs.
- The Pod condition `PodReadyToStartContainers` (formerly `PodHasNetwork`) is `False`.
- Nodes show `Ready=False` with a message about the network plugin, or carry the taint `node.kubernetes.io/network-unavailable`.

## How it works
- The kubelet asks the runtime to create the sandbox; the runtime calls the CNI plugin configured on the node (config in `/etc/cni/net.d/`, binaries usually in `/opt/cni/bin/`). The CNI attaches the Pod to the network and allocates an IP via its IPAM (address management).
- Most CNIs run as a DaemonSet (for example `calico-node`, `cilium`, `aws-node`, `kube-flannel`). Until that agent is healthy on a node, the node's network isn't ready, and Pods there can't get sandboxes.
- IP capacity is finite: per-node Pod CIDRs (for example a /24 gives about 250 addresses), or on cloud CNIs that use VPC addresses, the number of network interfaces and IPs an instance type supports, and the subnet's free addresses.
- The `PodReadyToStartContainers` condition becomes `True` once the sandbox and networking are set up.

## Common causes
- A new cluster or new node where the CNI DaemonSet hasn't been installed, or its Pod is crashing on that node.
- CNI version incompatible with the Kubernetes version after an upgrade.
- IP exhaustion: node Pod CIDR full, VPC subnet out of addresses, or the instance type's per-node IP limit reached.
- Stale CNI state after a crash, leaking IP allocations.
- Security tooling or kernel settings interfering with network namespace creation.

## Investigation
1. Read the sandbox error:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. Find the node, and check whether only that node is affected:
   ```bash
   kubectl get pods -A -o wide --field-selector spec.nodeName=NODE_NAME | grep -v Running
   kubectl describe node NODE_NAME
   ```
   Look at the `Ready` condition message, `NetworkUnavailable`, and taints.
3. Check the CNI agent Pod on that node:
   ```bash
   kubectl get pods -n kube-system -o wide | grep NODE_NAME
   kubectl logs -n kube-system CNI_POD_ON_THAT_NODE
   ```
4. Check IP capacity: the node's `spec.podCIDR`, the number of Pods on the node vs. its allocatable `pods`, and for cloud CNIs the subnet's free IPs.
5. On the node, inspect the runtime and kubelet logs and the CNI config directory (`journalctl -u kubelet`, `journalctl -u containerd`, `ls /etc/cni/net.d`).

## Resolution
- Install the CNI, or repair its DaemonSet Pod on the affected node (often a restart of that Pod recovers it).
- Upgrade the CNI to a version that supports the cluster version.
- Relieve IP exhaustion: larger Pod CIDRs or subnets, prefix delegation where the cloud CNI supports it, fewer Pods per node, or instance types with more IP capacity.
- Cordon and drain a node whose CNI state is corrupted, then replace it.

## Prevention
- Treat the CNI as a critical, version-pinned add-on, upgraded together with the cluster.
- Monitor free IPs per subnet/node and CNI agent health.
- Plan Pod CIDR and subnet sizes for peak Pod density.

## Related runbooks
`volume-mount-failures`, `node-not-ready`, `networkpolicy-blocking`, `pod-pending-insufficient-resources`
