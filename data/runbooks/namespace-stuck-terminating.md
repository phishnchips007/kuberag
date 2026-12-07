---
id: namespace-stuck-terminating
title: Namespace stuck in Terminating
category: cluster
keywords: [namespace, Terminating, finalizers, "spec.finalizers", kubernetes, NamespaceDeletionDiscoveryFailure, NamespaceDeletionContentFailure, NamespaceContentRemaining, NamespaceFinalizersRemaining, APIService, "False (MissingEndpoints)", "custom resources", CRD, "kubectl api-resources"]
sources:
  - https://kubernetes.io/docs/concepts/overview/working-with-objects/finalizers/
  - https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
---
# Namespace stuck in Terminating

## Summary
Deleting a namespace deletes everything inside it first. The namespace stays `Terminating` until every object in it is gone, including custom resources whose own finalizers must be cleared by their operators. It gets stuck when Kubernetes can't list some resource type (usually an API service that is down), or when some object inside has a finalizer that no controller will ever remove. The namespace's own status conditions say which.

## Symptoms
- `kubectl get namespace` shows `STATUS: Terminating` for a long time.
- `kubectl get namespace NAME -o yaml` shows `deletionTimestamp`, `spec.finalizers: [kubernetes]`, and `status.conditions` such as:
  - `NamespaceDeletionDiscoveryFailure`: "Discovery failed for some groups ... the server is currently unable to handle the request" (an aggregated API is down);
  - `NamespaceContentRemaining`: "Some resources are remaining: certificates.cert-manager.io has 2 resource instances";
  - `NamespaceFinalizersRemaining`: "Some content in the namespace has finalizers remaining: example.com/cleanup in 2 resource instances".
- Recreating a namespace with the same name fails while the old one is terminating.

## How it works
- A namespace has a special `spec.finalizers` entry, `kubernetes`. The namespace controller removes it only after it has deleted every namespaced object of every API type.
- To do that, it must *discover* every resource type in the cluster. If any API group can't be listed (typically an aggregated `APIService` whose backing Service is gone), the controller can't be sure the namespace is empty, so it waits.
- Objects inside the namespace can carry their own finalizers (domain-qualified names like `example.com/finalizer`). When deleted, they're marked with a `deletionTimestamp` and remain until their controller finishes cleanup and removes the finalizer. If the operator was already uninstalled, or was in the same namespace and got deleted first, nobody removes it.
- Once set, a deletion can't be cancelled, and finalizers can be removed but not added.

## Common causes
- An `APIService` (for example `v1beta1.metrics.k8s.io`, or a custom aggregated API) shows `Available=False`, so discovery fails.
- Custom resources whose operator was uninstalled before the resources, or was deleted along with the namespace.
- Objects whose finalizers depend on external systems that are unreachable (cloud load balancers, DNS records, storage volumes).
- Webhooks rejecting the updates that would remove finalizers (see `admission-webhook-failures`).

## Investigation
1. Read the namespace conditions:
   ```bash
   kubectl get namespace NAME -o jsonpath='{range .status.conditions[*]}{.type}{": "}{.message}{"\n"}{end}'
   ```
2. Look for unavailable API services:
   ```bash
   kubectl get apiservices | grep -v True
   ```
3. List everything still in the namespace, across all resource types:
   ```bash
   kubectl api-resources --verbs=list --namespaced -o name | xargs -n 1 kubectl get --show-kind --ignore-not-found -n NAME
   ```
4. For leftover objects, inspect their finalizers and find the controller that owns them:
   ```bash
   kubectl get RESOURCE OBJECT -n NAME -o jsonpath='{.metadata.finalizers}'
   ```

## Resolution
- **Discovery failure**: restore the API service's backend, or delete an `APIService` that belongs to software you've removed:
  ```bash
  kubectl delete apiservice v1beta1.example.com
  ```
- **Remaining custom resources**: reinstall or restart the operator so it can finish cleanup, then let deletion complete. In future, delete custom resources before uninstalling their operator.
- **Last resort**: remove a stuck object's finalizers by hand, only once you've confirmed the external cleanup it guards (load balancers, volumes, DNS records) is done or not needed:
  ```bash
  kubectl patch RESOURCE OBJECT -n NAME --type=merge -p '{"metadata":{"finalizers":null}}'
  ```
- Avoid forcing the namespace's own `kubernetes` finalizer off through the `/finalize` subresource unless you're certain nothing remains; otherwise orphaned objects and external resources are left behind with no namespace.

## Prevention
- Uninstall in order: custom resources first, then the operator, then CRDs and API services.
- Don't run an operator in the same namespace as the resources it finalizes, if that namespace will be deleted.
- Monitor `APIService` availability.

## Related runbooks
`pod-stuck-terminating`, `admission-webhook-failures`, `hpa-not-scaling`
