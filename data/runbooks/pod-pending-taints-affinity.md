---
id: pod-pending-taints-affinity
title: Pod Pending - untolerated taints, nodeSelector or affinity rules
category: scheduling
keywords: [taint, toleration, NoSchedule, NoExecute, PreferNoSchedule, "untolerated taint", "didn't match Pod's node affinity/selector", nodeSelector, nodeAffinity, podAntiAffinity, topologyKey, "node.kubernetes.io/unschedulable", cordon, "didn't match pod anti-affinity rules"]
sources:
  - https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/
  - https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/
---
# Pod Pending - untolerated taints, nodeSelector or affinity rules

## Summary
Sometimes nodes have plenty of CPU and memory but the Pod is still `Pending`, because placement *rules* exclude every node. Taints repel Pods that don't tolerate them. `nodeSelector` and node affinity require node labels. Pod anti-affinity forbids sharing a node or zone with matching Pods. The `FailedScheduling` event names which rule ruled out each node.

## Symptoms
- `FailedScheduling` events such as:
  - `0/5 nodes are available: 3 node(s) had untolerated taint {dedicated: gpu}, 2 node(s) didn't match Pod's node affinity/selector.`
  - `... node(s) didn't match pod anti-affinity rules`
  - `... node(s) were unschedulable` (cordoned nodes)
  - `... node(s) had untolerated taint {node.kubernetes.io/not-ready: }` (unhealthy nodes)
- Pods schedule fine on one cluster or node pool but not another.
- After draining or cordoning nodes, replacement Pods have nowhere to go.

## How it works
**Taints and tolerations**
- A taint on a node has a key, an optional value and an effect:
  - `NoSchedule`: new Pods without a matching toleration are not scheduled there.
  - `PreferNoSchedule`: the scheduler tries to avoid the node (a soft preference).
  - `NoExecute`: also evicts running Pods that don't tolerate it. A toleration's `tolerationSeconds` limits how long a Pod can stay.
- A toleration matches when key and effect match. The operator defaults to `Equal` (the values must match); `Exists` ignores the value.
- Kubernetes adds built-in taints for node problems: `node.kubernetes.io/not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable` and `unschedulable` (cordoned). Pods automatically get a 300-second toleration for `not-ready` and `unreachable`, so they stay five minutes after a node failure before being evicted.
- Setting `spec.nodeName` directly bypasses the scheduler and taints.

**Node selection**
- `nodeSelector`: the node must have every listed label.
- Node affinity `requiredDuringSchedulingIgnoredDuringExecution` is a hard rule; `preferred...` is soft (weights 1–100). Several `nodeSelectorTerms` are OR'ed; the `matchExpressions` inside one term are AND'ed. If both `nodeSelector` and node affinity are set, both must match.
- Operators: `In`, `NotIn`, `Exists`, `DoesNotExist`, and `Gt`/`Lt` for numbers (node affinity only).
- Inter-pod (anti-)affinity needs a `topologyKey` (such as `kubernetes.io/hostname` or `topology.kubernetes.io/zone`), and nodes must carry that label. A *required* anti-affinity with more replicas than nodes or zones leaves the extra replicas Pending forever.

## Common causes
- Dedicated node pools (GPU, system, spot) tainted, while the workload has no matching toleration.
- Labels changed or missing on new nodes (for example after a node pool upgrade), so `nodeSelector` no longer matches.
- Required anti-affinity "one per node" with replicas > schedulable nodes.
- Nodes cordoned for maintenance (`node.kubernetes.io/unschedulable`) and never uncordoned.
- Nodes unhealthy, carrying not-ready or pressure taints (see `node-not-ready`, `node-pressure-eviction`).
- Zone-restricted volumes combined with zone affinity that points elsewhere (see `pvc-pending`).

## Investigation
1. Read the full scheduler message:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. See taints and labels on nodes:
   ```bash
   kubectl get nodes -o custom-columns=NAME:.metadata.name,TAINTS:.spec.taints,UNSCHEDULABLE:.spec.unschedulable
   kubectl get nodes --show-labels
   ```
3. See the Pod's placement rules:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.spec.nodeSelector}{"\n"}{.spec.affinity}{"\n"}{.spec.tolerations}{"\n"}'
   ```
4. Count candidate nodes yourself: which nodes have the required labels, *and* are untainted or tolerated, *and* satisfy anti-affinity?

## Resolution
- Add the right toleration to the workload, or remove a taint that shouldn't be there:
  ```bash
  kubectl taint nodes NODE_NAME KEY=VALUE:NoSchedule-
  ```
- Fix node labels, or relax `nodeSelector`/required affinity into `preferred` rules.
- Use `topologySpreadConstraints` or preferred anti-affinity instead of required anti-affinity when replicas may exceed nodes.
- Uncordon nodes after maintenance: `kubectl uncordon NODE_NAME`.
- Fix unhealthy nodes so their automatic taints are removed.

## Prevention
- Manage taints and labels through node pool configuration, not by hand.
- Document which tolerations each dedicated pool requires.
- Prefer soft rules unless a hard rule is truly needed.

## Related runbooks
`pod-pending-insufficient-resources`, `pvc-pending`, `node-not-ready`, `node-pressure-eviction`
