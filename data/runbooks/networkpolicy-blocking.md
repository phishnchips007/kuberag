---
id: networkpolicy-blocking
title: NetworkPolicy blocking traffic between Pods
category: networking
keywords: [NetworkPolicy, "default deny", podSelector, namespaceSelector, policyTypes, Ingress, Egress, ipBlock, "kubernetes.io/metadata.name", "connection timed out", CNI, Calico, Cilium, "DNS egress", "port 53"]
sources:
  - https://kubernetes.io/docs/concepts/services-networking/network-policies/
  - https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/
---
# NetworkPolicy blocking traffic between Pods

## Summary
By default every Pod can talk to every other Pod. As soon as any NetworkPolicy *selects* a Pod for ingress or egress, that Pod is isolated in that direction, and only traffic explicitly allowed by some policy gets through. Traffic that isn't allowed is usually silently dropped, so the symptom is a **timeout**, not "connection refused". Policies only work if the cluster's network plugin (CNI) enforces them.

## Symptoms
- Connections between specific Pods time out, while the same request from elsewhere works.
- Things broke right after a NetworkPolicy was added, often a "default deny" policy.
- DNS lookups suddenly time out in one namespace (egress deny without a DNS exception).
- A policy exists but has no effect at all (the CNI doesn't enforce NetworkPolicy).

## How it works
- **Isolation**: a Pod is isolated for ingress if any policy selects it (`podSelector`) and includes `Ingress` in `policyTypes`; the same applies to egress with `Egress`. A Pod selected by no policy allows everything.
- If `policyTypes` is omitted, `Ingress` is always assumed, and `Egress` only if the policy has egress rules.
- **Policies add up**: the allowed traffic is the union of all policies that select the Pod. There is no "deny" rule; you deny by isolating and not allowing.
- **Both ends must agree**: for Pod A to connect to Pod B, A's egress (if isolated) must allow it *and* B's ingress (if isolated) must allow it. Reply traffic of an allowed connection is allowed automatically.
- `podSelector: {}` selects all Pods in the policy's namespace. A policy is namespaced and selects Pods only in its own namespace.
- In a `from`/`to` entry, `namespaceSelector` and `podSelector` **in the same item** are AND'ed ("these Pods in those namespaces"); as **separate items** they are OR'ed. This one-character YAML difference (a leading `-`) is a common bug.
- Namespaces are selected by label, not name. The automatic label `kubernetes.io/metadata.name: <name>` makes selecting by name possible.
- `ipBlock` is for cluster-external CIDRs; Pod IPs are ephemeral, so use selectors for in-cluster traffic.
- A default-deny egress policy also blocks DNS unless you allow port 53 (UDP and TCP) to the DNS Pods.
- The API cannot express explicit deny, logging of dropped flows, or blocking a node's own traffic; some CNIs offer these as extensions.

## Common causes
- A new default-deny policy without the matching allow rules.
- Missing DNS egress allowance.
- AND/OR confusion between `namespaceSelector` and `podSelector`.
- The source namespace lacks the label the policy selects on.
- Allowed on one side only (egress allowed in A, ingress not allowed in B).
- Wrong port, or a named port that doesn't exist on the target Pods.
- The CNI doesn't support NetworkPolicy, so the expected blocking or allowing never happens.

## Investigation
1. List policies in both the source and destination namespaces:
   ```bash
   kubectl get networkpolicy -n SOURCE_NAMESPACE
   kubectl get networkpolicy -n DEST_NAMESPACE
   kubectl describe networkpolicy NAME -n DEST_NAMESPACE
   ```
   `describe` prints the rules in plain English, which helps spot AND/OR mistakes.
2. Check which policies select each Pod: compare each policy's `podSelector` with the Pod's labels.
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE --show-labels
   kubectl get namespace SOURCE_NAMESPACE --show-labels
   ```
3. Test the exact path from the source Pod (timeouts suggest dropping):
   ```bash
   kubectl exec -it SOURCE_POD -n SOURCE_NAMESPACE -- nc -zv -w 3 DEST_SERVICE.DEST_NAMESPACE 8080
   ```
4. Test DNS separately (`nslookup`), to rule out the DNS-egress case.
5. Use your CNI's tooling for visibility, if available (for example flow logs or policy verdicts).

## Resolution
- Add an allow rule for the needed traffic on **both** sides: egress from the source and ingress to the destination, for the right ports.
- Add a DNS egress rule to every egress-isolating policy:
  ```yaml
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
      podSelector:
        matchLabels:
          k8s-app: kube-dns
    ports:
    - {protocol: UDP, port: 53}
    - {protocol: TCP, port: 53}
  ```
- Fix selector AND/OR structure and namespace labels.
- If policies have no effect, install or enable a CNI that enforces them.

## Prevention
- Roll out default-deny in audit or staging first, with a connectivity test suite.
- Keep standard allow-DNS and allow-monitoring policies in every namespace template.
- Review policies as code, with diagrams of intended flows.

## Related runbooks
`dns-resolution-failures`, `service-no-endpoints`, `ingress-errors`, `pod-sandbox-network-failures`
