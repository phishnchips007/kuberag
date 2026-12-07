---
id: node-not-ready
title: Node NotReady - kubelet stopped posting status
category: nodes
keywords: [NotReady, "Ready=Unknown", "Kubelet stopped posting node status", "NodeStatusUnknown", kubelet, containerd, "container runtime is down", "PLEG is not healthy", Lease, kube-node-lease, "node.kubernetes.io/unreachable", "node.kubernetes.io/not-ready", "node-monitor-grace-period", journalctl]
sources:
  - https://kubernetes.io/docs/concepts/architecture/nodes/
  - https://kubernetes.io/docs/tasks/debug/debug-cluster/
  - https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/
---
# Node NotReady - kubelet stopped posting status

## Summary
A node is `NotReady` when its `Ready` condition is `False` (the kubelet is running but reports a problem, such as the container runtime or network plugin being down) or `Unknown` (the control plane hasn't heard from the kubelet at all). After about five minutes, Pods on the node are evicted and recreated elsewhere. First decide which of the two it is: a sick kubelet, or a node the control plane can't reach.

## Symptoms
- `kubectl get nodes` shows `STATUS: NotReady`.
- `kubectl describe node` shows `Ready` as `False` with a message (for example "container runtime network not ready" or "PLEG is not healthy"), or `Unknown` with "Kubelet stopped posting node status." and reason `NodeStatusUnknown`.
- Taints appear automatically: `node.kubernetes.io/not-ready` (Ready=False) or `node.kubernetes.io/unreachable` (Ready=Unknown), with `NoSchedule` and `NoExecute` effects.
- Pods on the node show `Terminating` or `Unknown` and are replaced on other nodes after about five minutes.

## How it works
- The kubelet reports node health in two ways: by updating the Node object's `.status`, and by renewing a **Lease** object in the `kube-node-lease` namespace as a lightweight heartbeat.
- The node controller (in kube-controller-manager) checks node health every 5 seconds by default (`--node-monitor-period`). If heartbeats stop for the grace period, it sets the `Ready` condition to `Unknown`.
- It then taints the node. Pods automatically tolerate `not-ready` and `unreachable` for 300 seconds (`tolerationSeconds`), so they're evicted about **five minutes** after the problem starts. DaemonSet Pods tolerate these taints indefinitely.
- Evictions are rate-limited (default 0.1 nodes per second) and slowed further when a large share of a zone is unhealthy (`--unhealthy-zone-threshold`, default 0.55), because mass failure usually means a network problem, not dead nodes. If every zone is unhealthy, evictions stop completely.
- Pods on an unreachable node aren't confirmed dead, so their objects stay `Terminating` until the node returns or is removed (see `pod-stuck-terminating`).

## Common causes
- **Kubelet down or crashing**: bad configuration after an upgrade, expired kubelet client certificate (see `certificate-expiry`), the OS out of memory.
- **Container runtime down** (containerd/CRI-O), giving messages like "container runtime is down" or PLEG (Pod Lifecycle Event Generator) health errors when the runtime responds too slowly.
- **Network plugin not ready** on the node (see `pod-sandbox-network-failures`).
- **Resource exhaustion**: memory, disk or PID pressure severe enough to stall the kubelet (see `node-pressure-eviction`).
- **Node gone or unreachable**: instance terminated, kernel panic, network partition, security groups or firewall changed between the node and the API server.

## Investigation
1. Read conditions, taints and events:
   ```bash
   kubectl get nodes -o wide
   kubectl describe node NODE_NAME
   ```
   Note whether `Ready` is `False` (kubelet talking, reporting a problem) or `Unknown` (silence), and the `LastHeartbeatTime`.
2. Check the node's heartbeat lease:
   ```bash
   kubectl get lease NODE_NAME -n kube-node-lease -o yaml
   ```
3. Check the machine itself, in your cloud console or hypervisor: is it running, is its status check passing?
4. On the node (SSH, or a cloud serial console), check the kubelet and the runtime:
   ```bash
   systemctl status kubelet
   journalctl -u kubelet --since "30 min ago"
   systemctl status containerd
   ```
   On older setups, kubelet logs may be in `/var/log/kubelet.log`.
5. Check disk, memory and PIDs on the node (`df -h`, `free -m`), and network reachability from the node to the API server endpoint.
6. `kubectl cluster-info dump` collects a broad snapshot if you need to share evidence.

## Resolution
- Restart or fix the kubelet or container runtime; correct broken configuration; renew certificates.
- Free disk space or memory, and fix whatever filled it.
- Restore network connectivity between the node and the control plane.
- If the node is unrecoverable, cordon and drain it if possible, delete the Node object, and let the node group replace it:
  ```bash
  kubectl cordon NODE_NAME
  kubectl drain NODE_NAME --ignore-daemonsets --delete-emptydir-data
  kubectl delete node NODE_NAME
  ```
- If many nodes went NotReady at once, suspect the control plane or the network before individual nodes.

## Prevention
- Use managed node groups with health checks and automatic replacement.
- Monitor kubelet and runtime health, node pressure, and certificate expiry.
- Run multiple replicas spread across nodes and zones, so one node failing doesn't take down a service.

## Related runbooks
`pod-stuck-terminating`, `node-pressure-eviction`, `pod-sandbox-network-failures`, `certificate-expiry`, `pod-pending-taints-affinity`
