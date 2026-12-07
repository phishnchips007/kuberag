---
id: dns-resolution-failures
title: DNS resolution failures inside the cluster - CoreDNS, resolv.conf, ndots
category: networking
keywords: [DNS, CoreDNS, kube-dns, "nslookup", "can't resolve", "Name or service not known", "no such host", "SERVFAIL", resolv.conf, ndots, "search domains", "cluster.local", dnsutils, dnsPolicy, "i/o timeout", "53/UDP"]
sources:
  - https://kubernetes.io/docs/tasks/administer-cluster/dns-debugging-resolution/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/
  - https://kubernetes.io/docs/concepts/services-networking/network-policies/
---
# DNS resolution failures inside the cluster - CoreDNS, resolv.conf, ndots

## Summary
Pods find Services by name through the cluster DNS server, CoreDNS, which sits behind a Service usually called `kube-dns` in `kube-system`. If names don't resolve, either the Pod is asking the wrong server or the wrong name, the DNS server isn't healthy or reachable, or the name really doesn't exist (often because the Service is in another namespace). Test from a Pod with DNS tools first; that splits "DNS is broken" from "this name is wrong".

## Symptoms
- App errors such as `getaddrinfo ENOTFOUND`, `no such host`, `Name or service not known`, `could not translate host name`, or `dial udp 10.96.0.10:53: i/o timeout`.
- `nslookup kubernetes.default` from a Pod fails with `can't resolve 'kubernetes.default'` or times out.
- Internal names fail but IP addresses work; or internal names work and external names fail (or the other way round).
- DNS is slow: lookups take seconds, or fail intermittently under load.

## How it works
- Each Pod's `/etc/resolv.conf` (with the default `dnsPolicy: ClusterFirst`) contains:
  - `nameserver`: the cluster DNS Service IP (the kubelet's `--cluster-dns`);
  - `search`: `<namespace>.svc.cluster.local svc.cluster.local cluster.local` plus any node search domains;
  - `options ndots:5`.
- A short name like `api` is tried with each search suffix, so it resolves to `api.<own-namespace>.svc.cluster.local`. **A name without a namespace only finds Services in the Pod's own namespace.** For other namespaces, use `service.namespace` (or the full `service.namespace.svc.cluster.local`).
- With `ndots:5`, any name with fewer than five dots is first tried with every search domain before being sent as-is. External names like `api.example.com` therefore cause several extra lookups. Adding a trailing dot (`api.example.com.`) skips the search list.
- CoreDNS needs RBAC permission to list and watch Services, EndpointSlices, Pods and Namespaces; without it, cluster names fail (for example SERVFAIL for `cluster.local.`).
- Known pitfalls from the official guide: a node using the systemd-resolved stub (`127.0.0.53`) can create a forwarding loop, so the kubelet should point `--resolv-conf` at `/run/systemd/resolve/resolv.conf`. glibc uses at most three nameservers. Old Alpine/musl images (before Alpine 3.18) lack TCP fallback for large responses.

## Common causes
- The wrong name or namespace (`db` instead of `db.data`), or the Service doesn't exist (see `service-no-endpoints`).
- CoreDNS Pods crashing, not ready, or overloaded; the `kube-dns` Service having no endpoints.
- A default-deny **egress** NetworkPolicy that forgets to allow port 53 to CoreDNS (see `networkpolicy-blocking`).
- Upstream DNS problems (external names fail, cluster names work).
- A custom `dnsPolicy`/`dnsConfig`, or `hostNetwork: true` without `dnsPolicy: ClusterFirstWithHostNet`.
- High query volume from `ndots:5` lookups, overwhelming CoreDNS or conntrack.

## Investigation
1. Start a DNS test Pod (the official guide's `dnsutils`), then test:
   ```bash
   kubectl apply -f https://k8s.io/examples/admin/dns/dnsutils.yaml
   kubectl exec -i -t dnsutils -- nslookup kubernetes.default
   kubectl exec -i -t dnsutils -- cat /etc/resolv.conf
   ```
   To test from the app's namespace, run the same image there.
2. Check CoreDNS is running and its logs:
   ```bash
   kubectl get pods -n kube-system -l k8s-app=kube-dns
   kubectl logs -n kube-system -l k8s-app=kube-dns
   ```
3. Check the DNS Service and its endpoints:
   ```bash
   kubectl get svc -n kube-system kube-dns
   kubectl get endpointslice -n kube-system -l kubernetes.io/service-name=kube-dns
   ```
   It should expose `53/UDP` and `53/TCP` and have ready endpoints.
4. Test the exact failing name, both short and fully qualified, and an external name:
   ```bash
   kubectl exec -it dnsutils -- nslookup my-svc.my-namespace.svc.cluster.local
   kubectl exec -it dnsutils -- nslookup example.com
   ```
5. Check NetworkPolicies in the client's namespace for egress rules that don't allow DNS.
6. To see the queries CoreDNS receives, add the `log` plugin to the `coredns` ConfigMap in `kube-system` (it takes a minute or two to reload), then read the logs.

## Resolution
- Use the right name: `service.namespace` across namespaces.
- Restore CoreDNS (fix crashes, scale replicas for load, fix its RBAC).
- Allow UDP and TCP port 53 egress to the DNS Pods in NetworkPolicies.
- Fix upstream forwarding in the CoreDNS `forward` configuration, or the node resolv.conf loop.
- Reduce lookup volume: use fully qualified names with a trailing dot for external hosts, or lower `ndots` in `dnsConfig.options` for the Pods that need it. Consider NodeLocal DNSCache for large clusters.

## Prevention
- Monitor CoreDNS latency, error rates and Pod restarts.
- Include a DNS egress rule in every default-deny NetworkPolicy template.
- Use maintained base images.

## Related runbooks
`service-no-endpoints`, `networkpolicy-blocking`, `ingress-errors`, `init-container-failures`
