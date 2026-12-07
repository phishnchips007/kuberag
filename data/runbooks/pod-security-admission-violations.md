---
id: pod-security-admission-violations
title: Pod Security Admission - pods rejected for violating baseline or restricted
category: security
keywords: ["violates PodSecurity", "pod-security.kubernetes.io/enforce", restricted, baseline, privileged, "allowPrivilegeEscalation != false", "runAsNonRoot != true", "seccompProfile", "unrestricted capabilities", hostPath, hostNetwork, "Warning: would violate PodSecurity", "Pod Security Standards"]
sources:
  - https://kubernetes.io/docs/concepts/security/pod-security-admission/
  - https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
---
# Pod Security Admission - pods rejected for violating baseline or restricted

## Summary
Pod Security Admission is a built-in admission controller (stable since v1.25) that checks Pods against the Pod Security Standards (`privileged`, `baseline`, `restricted`) chosen for each namespace through labels. In `enforce` mode, a Pod that violates the level is rejected. A Deployment applies fine, but its Pods are never created, so the failure shows up on the ReplicaSet as `FailedCreate`, with a precise list of which fields broke which rule.

## Symptoms
- Creating a Pod directly fails with:
  `Error from server (Forbidden): error when creating "pod.yaml": pods "app" is forbidden: violates PodSecurity "restricted:latest": allowPrivilegeEscalation != false (container "app" must set securityContext.allowPrivilegeEscalation=false), unrestricted capabilities (container "app" must set securityContext.capabilities.drop=["ALL"]), runAsNonRoot != true (pod or container "app" must set securityContext.runAsNonRoot=true), seccompProfile (pod or container "app" must set securityContext.seccompProfile.type to "RuntimeDefault" or "Localhost")`
- `kubectl apply` of a Deployment succeeds but prints `Warning: would violate PodSecurity "restricted:latest": ...` (from `warn` mode), and the Deployment has 0 available replicas.
- `kubectl describe rs` shows `FailedCreate` events with the same "violates PodSecurity" message.
- Audit logs carry pod-security annotations (from `audit` mode) even though Pods run.

## How it works
- Namespaces opt in with labels of the form `pod-security.kubernetes.io/<MODE>: <LEVEL>`:
  - modes: `enforce` (reject violating Pods), `audit` (allow, but annotate the audit log event), `warn` (allow, but return a warning to the user);
  - levels: `privileged` (no restrictions), `baseline` (blocks known privilege escalations such as `privileged: true`, `hostNetwork`, `hostPID`, `hostPath` volumes, added dangerous capabilities), `restricted` (baseline plus hardening: run as non-root, drop all capabilities, `allowPrivilegeEscalation: false`, a seccomp profile, limited volume types).
- Each mode can use a different level, and `pod-security.kubernetes.io/<MODE>-version` pins the rules to a Kubernetes minor version (or `latest`).
- `audit` and `warn` also check workload resources (Deployments, Jobs, ...), which is why you see warnings at apply time; `enforce` checks only the Pods themselves, which is why the rejection appears later, on the controller.
- Exemptions (by username, RuntimeClass or namespace) are configured in the admission controller configuration, not by labels. The docs warn against exempting controller ServiceAccounts, because that would exempt every Pod they create.
- Updates to a running Pod that only change certain fields (most metadata, `activeDeadlineSeconds`, tolerations) aren't re-checked.

## Common causes
- A namespace switched to `enforce: restricted` (or `baseline`) while existing manifests lack security settings.
- Third-party charts that run as root, need `hostPath`, `hostNetwork` or extra capabilities (monitoring agents, CNI, storage drivers).
- Images that only work as root (bind to port 80, write to `/`).
- Init containers or sidecars injected without compliant settings.

## Investigation
1. See the namespace's levels:
   ```bash
   kubectl get namespace NAMESPACE --show-labels
   ```
2. Read the exact violations from the controller's events:
   ```bash
   kubectl describe rs NEW_RS_NAME -n NAMESPACE
   kubectl get events -n NAMESPACE --field-selector reason=FailedCreate
   ```
3. Test a manifest, or a level change, without applying it, using server-side dry run:
   ```bash
   kubectl apply -f deployment.yaml --dry-run=server
   kubectl label --dry-run=server --overwrite namespace NAMESPACE pod-security.kubernetes.io/enforce=restricted
   ```
   The second command lists existing Pods that would violate the new level.
4. Inspect the Pod template's `securityContext` (Pod-level and per container, including init containers).

## Resolution
- Make the workload compliant. A typical `restricted`-compliant container sets:
  ```yaml
  securityContext:
    runAsNonRoot: true
    allowPrivilegeEscalation: false
    capabilities:
      drop: ["ALL"]
    seccompProfile:
      type: RuntimeDefault
  ```
  plus an image that runs as a non-root user and listens on a port above 1024.
- Run genuinely privileged system components in a dedicated namespace labelled `privileged` (or `baseline`), with tight RBAC around it.
- Roll out stricter levels gradually: `warn` and `audit` first, fix the findings, then `enforce`.

## Prevention
- Label every namespace explicitly, with `enforce` and a pinned version.
- Add the restricted security context to your service templates by default.
- Check manifests in CI with server-side dry runs, or a policy tool.

## Related runbooks
`admission-webhook-failures`, `rbac-forbidden`, `deployment-rollout-stuck`, `resource-quota-exceeded`
