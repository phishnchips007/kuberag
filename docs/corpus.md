# Runbook corpus

`data/runbooks/` holds the documents KubeRAG retrieves from. They are original runbooks, written for this project. Facts, defaults and commands come from the official Kubernetes documentation (CC BY 4.0), which is cited in each file's `sources`.

Documentation pages were read in December 2026, when Kubernetes was around v1.35–v1.37. Defaults can change between versions, so each runbook says so where a value is version-sensitive.

## Why the corpus looks like this

The corpus is designed to make retrieval measurable, not only to be helpful:

- **Confusable neighbours on purpose.** OOMKilled vs. exit codes vs. CrashLoopBackOff; Pending for resources vs. taints vs. an unbound PVC; Service with no endpoints vs. DNS vs. Ingress. A retriever that only matches the topic will mix these up. The evaluation measures whether it does.
- **Exact strings.** Error messages, event reasons and flag names (`ProgressDeadlineExceeded`, `TooManyMissedTimes`, `Multi-Attach error`) are the kind of keyword that pure vector search can miss and keyword search catches. This is what the hybrid-search comparison tests.
- **Long enough to chunk.** Each runbook is several hundred words, so chunk size and overlap actually matter.

## Runbook format

```markdown
---
id: <filename without .md>
title: <one line>
category: workloads | scheduling | networking | storage | nodes | security | cluster
keywords: [exact error strings and terms people search for]
sources:
  - https://kubernetes.io/docs/...
---
# Title
## Summary
## Symptoms
## How it works
## Common causes
## Investigation
## Resolution
## Prevention
## Related runbooks
```

`tests/test_corpus.py` checks every file follows this format, cites at least one kubernetes.io source, and has unique ids.

## Source pages consulted

| Area | Pages |
|---|---|
| Debugging | [Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/), [Debug Running Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/), [Determine the Reason for Pod Failure](https://kubernetes.io/docs/tasks/debug/debug-application/determine-reason-pod-failure/), [Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/), [Troubleshooting Clusters](https://kubernetes.io/docs/tasks/debug/debug-cluster/) |
| Pods | [Pod Lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/), [Init Containers](https://kubernetes.io/docs/concepts/workloads/pods/init-containers/), [Images](https://kubernetes.io/docs/concepts/containers/images/), [Probes](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/) |
| Resources | [Resource Management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/), [Assign Memory Resources](https://kubernetes.io/docs/tasks/configure-pod-container/assign-memory-resource/), [Resource Quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/), [Limit Ranges](https://kubernetes.io/docs/concepts/policy/limit-range/) |
| Scheduling | [Node-pressure Eviction](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/), [Taints and Tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/), [Assigning Pods to Nodes](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/) |
| Controllers | [Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/), [StatefulSets](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/), [Jobs](https://kubernetes.io/docs/concepts/workloads/controllers/job/), [CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/), [HPA](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/) |
| Config | [ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/), [Secrets](https://kubernetes.io/docs/concepts/configuration/secret/), [Finalizers](https://kubernetes.io/docs/concepts/overview/working-with-objects/finalizers/) |
| Networking | [DNS debugging](https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/), [Ingress](https://kubernetes.io/docs/concepts/services-networking/ingress/), [Network Policies](https://kubernetes.io/docs/concepts/services-networking/network-policies/) |
| Storage | [Persistent Volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/), [Storage Classes](https://kubernetes.io/docs/concepts/storage/storage-classes/) |
| Nodes & cluster | [Nodes](https://kubernetes.io/docs/concepts/architecture/nodes/), [kubeadm certificates](https://kubernetes.io/docs/tasks/administer-cluster/kubeadm/kubeadm-certs/) |
| Security | [RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/), [Dynamic Admission Control](https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/), [Pod Security Admission](https://kubernetes.io/docs/concepts/security/pod-security-admission/) |
