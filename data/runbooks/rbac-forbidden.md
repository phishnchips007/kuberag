---
id: rbac-forbidden
title: RBAC Forbidden - user or ServiceAccount cannot perform an action
category: security
keywords: ["Error from server (Forbidden)", "is forbidden: User", "cannot list resource", "cannot get resource", "in API group", "at the cluster scope", RBAC, Role, ClusterRole, RoleBinding, ClusterRoleBinding, ServiceAccount, "kubectl auth can-i", "system:serviceaccount", "403", escalate, bind]
sources:
  - https://kubernetes.io/docs/reference/access-authn-authz/rbac/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/
---
# RBAC Forbidden - user or ServiceAccount cannot perform an action

## Summary
`Forbidden` means the API server knows who you are but you are not *allowed* to do that action. Kubernetes RBAC (role-based access control) permissions are purely additive: a request is allowed only if some Role or ClusterRole, bound to the caller, grants that exact verb on that exact resource, API group and namespace. The error message itself names all four parts, so it tells you exactly which rule is missing.

## Symptoms
- `kubectl` returns:
  `Error from server (Forbidden): pods is forbidden: User "jane@example.com" cannot list resource "pods" in API group "" in the namespace "prod"`
- A Pod's application logs show HTTP 403 from the API server, with a subject like `system:serviceaccount:NAMESPACE:SA_NAME`. Controllers and operators often fail with "cannot watch resource ..." messages.
- `kubectl debug` fails with a Forbidden error mentioning `pods/ephemeralcontainers`; `kubectl logs` fails mentioning `pods/log`; `kubectl exec` mentions `pods/exec`.
- An attempt to create a Role or RoleBinding fails with a message about escalation, even for an admin of the namespace.

## How it works
- **Role** grants permissions in one namespace; **ClusterRole** is cluster-wide, and can be granted either cluster-wide (via a ClusterRoleBinding) or in a single namespace (via a RoleBinding).
- **RoleBinding** and **ClusterRoleBinding** attach a role to subjects: `User`, `Group` or `ServiceAccount`. A binding's `roleRef` can't be changed; delete and recreate the binding instead.
- Rules list `apiGroups` (`""` is the core group, for Pods, Services, ConfigMaps; `apps` for Deployments), `resources`, optional `resourceNames`, and `verbs` (`get`, `list`, `watch`, `create`, `update`, `patch`, `delete`, ...). **Subresources** are separate resources: `pods/log`, `pods/exec`, `pods/portforward`, `pods/ephemeralcontainers`, `deployments/scale`.
- There are no deny rules. If nothing grants it, it's forbidden.
- **Escalation prevention**: you can only create or update a Role containing permissions you already hold (or you need the `escalate` verb), and only bind a role whose permissions you hold (or you need `bind`). This stops namespace admins granting more than they have.
- ServiceAccounts are named `system:serviceaccount:<namespace>:<name>` in messages. A Pod uses the `default` ServiceAccount of its namespace unless `serviceAccountName` is set.

## Common causes
- A missing RoleBinding for a new user, group or ServiceAccount, or one bound in the wrong namespace.
- A Role in namespace A used for access in namespace B; or a cluster-scoped resource (nodes, namespaces, PVs, CRDs) granted only by a namespaced Role, which can't work.
- The wrong API group in the rule (for example `""` for Deployments instead of `apps`).
- Missing subresource permission (`pods/log`, `pods/exec`).
- The workload runs as the `default` ServiceAccount instead of the one with permissions.
- Identity mapping: a cloud IAM identity mapped to a different Kubernetes user or group than expected.

## Investigation
1. Read the error: it names the subject, verb, resource, API group and namespace (or "at the cluster scope").
2. Ask the API server directly:
   ```bash
   kubectl auth can-i list pods -n prod
   kubectl auth can-i list pods -n prod --as=jane@example.com
   kubectl auth can-i get pods --subresource=log -n prod --as=system:serviceaccount:prod:app
   kubectl auth can-i --list -n prod --as=system:serviceaccount:prod:app
   ```
   (`--as` needs impersonation rights, which cluster admins normally have.)
3. Find which ServiceAccount a Pod uses:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.spec.serviceAccountName}'
   ```
4. Look at bindings that mention the subject, and at the role they reference:
   ```bash
   kubectl get rolebindings,clusterrolebindings -A -o wide | grep SUBJECT_NAME
   kubectl describe role ROLE_NAME -n NAMESPACE
   kubectl describe clusterrole CLUSTERROLE_NAME
   ```
5. Check who you are as the API server sees it (recent kubectl versions): `kubectl auth whoami`.

## Resolution
- Create the narrowest role and binding that grants exactly what the error names:
  ```bash
  kubectl create role pod-reader --verb=get,list,watch --resource=pods -n prod
  kubectl create rolebinding app-pod-reader --role=pod-reader --serviceaccount=prod:app -n prod
  ```
- Use a ClusterRole + ClusterRoleBinding only for cluster-scoped resources or truly cluster-wide needs.
- Add subresources explicitly (`--resource=pods/log`).
- Set `serviceAccountName` on the workload to the account that holds the permissions.
- Apply RBAC as code; `kubectl auth reconcile -f rbac.yaml` reconciles roles and bindings safely.

## Prevention
- Grant least privilege, per ServiceAccount per workload; avoid binding `cluster-admin`.
- Review RBAC in code review, and test it with `kubectl auth can-i` in CI.
- Don't rely on the `default` ServiceAccount for workloads that call the API.

## Related runbooks
`kubectl-api-unreachable`, `admission-webhook-failures`, `pod-security-admission-violations`
