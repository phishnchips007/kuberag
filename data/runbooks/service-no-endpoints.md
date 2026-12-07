---
id: service-no-endpoints
title: Service not reachable - no endpoints, selector or targetPort mismatch
category: networking
keywords: [Service, Endpoints, EndpointSlice, "<none>", selector, targetPort, containerPort, "connection refused", "no route to host", kube-proxy, iptables, IPVS, ClusterIP, hairpin, "503 Service Unavailable"]
sources:
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
  - https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/
---
# Service not reachable - no endpoints, selector or targetPort mismatch

## Summary
A Service is a stable name and virtual IP that forwards traffic to ready Pods matching its label selector. When clients can't reach it, the most common reason by far is that the Service has **no ready endpoints**: the selector doesn't match the Pods' labels, or the matching Pods aren't Ready. Next most common is a port mismatch (`targetPort` vs. the port the container actually listens on). Work from the Pods outward to the Service, as the official "Debug Services" guide does.

## Symptoms
- Clients get `connection refused`, timeouts, or `503` from a proxy or Ingress in front of the Service.
- `kubectl get endpointslices -l kubernetes.io/service-name=NAME` lists no addresses, or `kubectl get endpoints NAME` shows `<none>`.
- Calling a Pod IP directly works, but calling the Service doesn't (port or selector problem). Or nothing works (the app itself isn't listening).
- A Pod can't reach its *own* Service IP while other Pods can (hairpin problem).

## How it works
- The Service `spec.selector` is matched against Pod labels in the **same namespace**. The EndpointSlice controller lists each matching Pod's IP, and marks it ready only if the Pod's `Ready` condition is true, which depends on readiness probes.
- `port` is the port the Service listens on; `targetPort` is the port on the Pod. `targetPort` can be a number or a *name* that refers to a named `containerPort`. A number written as a string, or a name that doesn't exist, are classic mistakes. If `targetPort` is omitted, it defaults to `port`.
- `containerPort` in the Pod spec is informational: the app must really listen on that port, on `0.0.0.0` (not only `127.0.0.1`).
- kube-proxy on each node programs iptables or IPVS rules that translate the ClusterIP to endpoint IPs. If kube-proxy isn't running or can't sync, ClusterIPs stop working on that node.
- **Hairpin**: for a Pod to reach itself through its Service, the kubelet's hairpin mode must be `hairpin-veth` or `promiscuous-bridge`.

## Common causes
- Selector typo or label drift (for example `app: web` vs `app: frontend`, or a new version label only on new Pods).
- Pods not Ready: failing readiness probe, crash loops, still starting (see `probe-failures`, `crashloop`).
- `targetPort` doesn't match where the app listens, or uses a port name that isn't defined.
- The app listens on localhost only.
- Service and Pods in different namespaces.
- kube-proxy down or misconfigured on some nodes; or a NetworkPolicy blocking the traffic (see `networkpolicy-blocking`).

## Investigation
1. Does the Service exist, and what does it select?
   ```bash
   kubectl get service NAME -n NAMESPACE -o yaml
   ```
   Note `spec.selector`, `spec.ports[].port`, `targetPort` and `protocol`.
2. Do Pods match the selector, and are they Ready?
   ```bash
   kubectl get pods -n NAMESPACE -l KEY=VALUE -o wide
   ```
3. Are there endpoints?
   ```bash
   kubectl get endpointslices -n NAMESPACE -l kubernetes.io/service-name=NAME -o wide
   ```
   No addresses means the selector matches nothing; addresses that aren't ready mean Pods aren't Ready.
4. Test a Pod directly on its container port, from a temporary debug Pod:
   ```bash
   kubectl run -it --rm --restart=Never debug -n NAMESPACE --image=busybox -- wget -qO- -T 2 http://POD_IP:CONTAINER_PORT/
   ```
5. Test the Service by DNS name and by ClusterIP from the same debug Pod. If the IP works but the name doesn't, see `dns-resolution-failures`.
6. If endpoints exist and Pods answer directly but the ClusterIP doesn't, check kube-proxy:
   ```bash
   kubectl get pods -n kube-system -l k8s-app=kube-proxy -o wide
   kubectl logs -n kube-system -l k8s-app=kube-proxy
   ```
   On the node, `iptables-save | grep SERVICE_NAME` (or `ipvsadm -ln`) should show rules for the Service.

## Resolution
- Fix the selector or the Pod labels so they match.
- Fix readiness so Pods become Ready, or fix the crash.
- Set `targetPort` to the port (or a correctly named port) the app actually listens on; make the app bind to `0.0.0.0`.
- Restart or repair kube-proxy on affected nodes; fix hairpin mode if Pods can't reach themselves.
- Allow the traffic in NetworkPolicies if one isolates the Pods.

## Prevention
- Use the same label set in Deployment templates and Service selectors, generated from one place (Helm/Kustomize).
- Use named ports (`containerPort` name + `targetPort` name) to avoid number mismatches.
- Alert on Services with zero ready endpoints.

## Related runbooks
`dns-resolution-failures`, `ingress-errors`, `networkpolicy-blocking`, `probe-failures`, `crashloop`
