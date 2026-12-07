---
id: admission-webhook-failures
title: Admission webhook failures - "failed calling webhook" blocks creates and updates
category: security
keywords: ["failed calling webhook", "Internal error occurred", "context deadline exceeded", "no endpoints available for service", "admission webhook denied the request", ValidatingWebhookConfiguration, MutatingWebhookConfiguration, failurePolicy, Fail, Ignore, timeoutSeconds, namespaceSelector, objectSelector, "x509: certificate signed by unknown authority", caBundle]
sources:
  - https://kubernetes.io/docs/reference/access-authn-authz/extensible-admission-controllers/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
---
# Admission webhook failures - "failed calling webhook" blocks creates and updates

## Summary
Admission webhooks are HTTPS services the API server calls before saving an object, either to change it (mutating) or to approve or reject it (validating). Policy engines, service meshes, certificate managers and many operators install them. If a webhook is down, slow or misconfigured and its `failurePolicy` is `Fail`, the API server rejects every request it matches. Deployments, Pods or even whole namespaces suddenly can't be created or updated, often with errors that point at the webhook, not your manifest.

## Symptoms
- `kubectl apply` or controllers fail with messages such as:
  - `Internal error occurred: failed calling webhook "validate.example.com": failed to call webhook: Post "https://my-webhook.my-ns.svc:443/validate?timeout=10s": context deadline exceeded`
  - `... no endpoints available for service "my-webhook"`
  - `... x509: certificate signed by unknown authority`
  - `admission webhook "policy.example.com" denied the request: <policy message>` (the webhook worked, and rejected the object on purpose)
- Deployments stop creating Pods: the ReplicaSet shows `FailedCreate` events quoting the webhook error.
- After uninstalling a tool, creates keep failing because its webhook configuration was left behind.
- Pods stay `Terminating` because a webhook rejects the updates that remove finalizers.

## How it works
- `MutatingWebhookConfiguration` and `ValidatingWebhookConfiguration` objects (cluster-scoped) list webhooks with `rules` (which operations and resources), `clientConfig` (a Service, or a URL, and a `caBundle` to verify its TLS certificate), `namespaceSelector`, `objectSelector`, `matchConditions` (CEL expressions), `sideEffects` and `admissionReviewVersions`.
- `failurePolicy`: `Fail` (fail closed: the request is rejected if the webhook can't be called or errors; this is the default for `admissionregistration.k8s.io/v1`) or `Ignore` (fail open: the request proceeds).
- `timeoutSeconds` defaults to 10 seconds; a timeout is handled according to `failurePolicy`. The docs recommend short timeouts.
- `namespaceSelector` decides which namespaces a webhook applies to, by the namespace's labels. Excluding system namespaces avoids a webhook blocking the very components it depends on.
- If a webhook's own Pods are blocked by that webhook (for example after all of them restart), you get a **deadlock**: the webhook can't come back because creating its Pods requires calling it.
- A "denied the request" message means the webhook answered normally and enforced policy; that's a policy finding, not an outage.

## Common causes
- The webhook's Deployment is down, has no ready endpoints, or is crash-looping.
- A NetworkPolicy or firewall blocks the API server from reaching the webhook Service (common on managed clusters with private control planes, where specific ports must be opened).
- An expired or rotated webhook TLS certificate, or a `caBundle` that doesn't match.
- A tool uninstalled without removing its webhook configurations.
- A slow webhook exceeding `timeoutSeconds` under load.
- A self-deadlock: webhook Pods that require their own webhook to be created.

## Investigation
1. Read the full error: the webhook name and the reason (timeout, no endpoints, x509, denied).
2. Find the configuration:
   ```bash
   kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
   kubectl get validatingwebhookconfiguration NAME -o yaml
   ```
   Note `clientConfig.service`, `failurePolicy`, `timeoutSeconds`, `namespaceSelector` and `rules`.
3. Check the backing Service and Pods:
   ```bash
   kubectl get pods,svc,endpointslices -n WEBHOOK_NAMESPACE
   kubectl logs -n WEBHOOK_NAMESPACE WEBHOOK_POD
   ```
4. For TLS errors, compare the serving certificate with the `caBundle` (and check any cert-manager `Certificate` resource that manages it).
5. For "denied the request", read the policy message, then review the object against that policy.

## Resolution
- Restore the webhook service (fix its Pods, endpoints, network path or certificates).
- Remove configurations left behind by uninstalled tools:
  ```bash
  kubectl delete validatingwebhookconfiguration NAME
  ```
  Only do this for webhooks you've confirmed are orphaned, because deleting a live policy webhook silently disables that policy.
- Break a deadlock: temporarily set `failurePolicy: Ignore`, or exclude the webhook's own namespace with `namespaceSelector`, let its Pods start, then restore the setting.
- Set realistic `timeoutSeconds`, and scale the webhook for load.
- For policy denials, change the manifest to comply, or request a documented exception.

## Prevention
- Exclude `kube-system` and the webhook's own namespace with `namespaceSelector`.
- Run webhooks with multiple replicas and PodDisruptionBudgets.
- Choose `failurePolicy` deliberately: `Fail` for security-critical policy, `Ignore` for convenience mutations.
- Monitor webhook latency and error rates; remove webhooks as part of uninstall procedures.

## Related runbooks
`pod-security-admission-violations`, `rbac-forbidden`, `pod-stuck-terminating`, `deployment-rollout-stuck`, `namespace-stuck-terminating`
