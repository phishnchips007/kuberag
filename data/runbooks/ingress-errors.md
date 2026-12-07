---
id: ingress-errors
title: Ingress returns 404, 502 or 503, or has no address
category: networking
keywords: [Ingress, IngressClass, ingressClassName, "404 Not Found", "502 Bad Gateway", "503 Service Temporarily Unavailable", "default backend", pathType, Prefix, Exact, ImplementationSpecific, "ingress controller", "no ADDRESS", TLS, "is-default-class", "Gateway API"]
sources:
  - https://kubernetes.io/docs/concepts/services-networking/ingress/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/
---
# Ingress returns 404, 502 or 503, or has no address

## Summary
An Ingress is only a set of HTTP routing rules. An **Ingress controller** (such as ingress-nginx, Traefik, HAProxy, or a cloud load-balancer controller) reads those rules and does the actual proxying. So Ingress problems come in three layers: no controller is handling this Ingress (no address, nothing happens); the controller handles it but no rule matches (404); or a rule matches but the backend Service has no healthy endpoints, or the wrong port (502/503). Errors come from the controller, so its logs are the best evidence.

## Symptoms
- `kubectl get ingress` shows an empty `ADDRESS` column long after creation.
- `404 Not Found` from the controller's default backend: host or path didn't match any rule.
- `503 Service Unavailable`: the matched backend Service has no ready endpoints.
- `502 Bad Gateway` or `504 Gateway Timeout`: the controller reached a Pod, but the connection failed, was reset or timed out (wrong port, wrong protocol, app crashed, TLS to a plain-HTTP backend).
- TLS errors or the controller's default certificate: the TLS Secret is missing, in the wrong namespace, or doesn't cover the hostname.

## How it works
- **Ingress class**: `spec.ingressClassName` names an IngressClass, which ties the Ingress to one controller. If it's omitted, the cluster's default IngressClass is used (the one annotated `ingressclass.kubernetes.io/is-default-class: "true"`). If more than one class is marked default, new Ingresses without a class are rejected. The old `kubernetes.io/ingress.class` annotation is deprecated.
- **Rules**: each rule has an optional `host` (omit it to match all hosts) and HTTP paths. Every path must set `pathType`:
  - `Exact`: the URL path must match exactly (case-sensitive).
  - `Prefix`: matches by `/`-separated path elements, so `/api` matches `/api` and `/api/v1` but not `/apiv1`.
  - `ImplementationSpecific`: matching is up to the controller.
- **Backends** refer to a Service by `service.name` and `port.number` or `port.name`, in the same namespace as the Ingress.
- `spec.defaultBackend` handles requests that match no rule. If unset, the controller's own default answers, usually with a 404.
- Controller-specific behaviour (rewrites, timeouts, protocols) is set through that controller's annotations. The Ingress API is frozen, and the Kubernetes docs recommend the Gateway API for new work.

## Common causes
- No controller installed, or the Ingress names a class no controller watches, or there's no default class.
- The request's `Host` header doesn't match `rules[].host` (testing by IP address instead of by hostname).
- `pathType: Exact` where a prefix was intended; trailing-slash differences; a controller rewrite annotation missing.
- The backend Service name or port is wrong, the Service is in another namespace, or it has no ready endpoints (see `service-no-endpoints`).
- Backend speaks HTTPS or gRPC while the controller sends plain HTTP (needs a backend-protocol annotation).
- TLS Secret missing, in the wrong namespace, or the wrong type.

## Investigation
1. Inspect the Ingress, its class and its events:
   ```bash
   kubectl get ingress NAME -n NAMESPACE -o wide
   kubectl describe ingress NAME -n NAMESPACE
   kubectl get ingressclass
   ```
   `describe` shows each rule's backend and whether the referenced Service and endpoints were found.
2. Check the controller is running, and read its logs while sending a request:
   ```bash
   kubectl get pods -A -l app.kubernetes.io/name=ingress-nginx
   kubectl logs -n INGRESS_NAMESPACE CONTROLLER_POD --tail=100
   ```
   (Use your controller's labels.) Access logs show which upstream was chosen and its status.
3. Test with the correct Host header:
   ```bash
   curl -v -H 'Host: app.example.com' http://INGRESS_ADDRESS/path
   ```
4. Check the backend Service directly from inside the cluster (see `service-no-endpoints`):
   ```bash
   kubectl get endpointslices -n NAMESPACE -l kubernetes.io/service-name=BACKEND_SERVICE
   ```
5. For TLS, check the Secret: `kubectl get secret TLS_SECRET -n NAMESPACE -o jsonpath='{.type}'` should be `kubernetes.io/tls`.

## Resolution
- Install a controller, or set `ingressClassName` to a class a running controller handles (or mark exactly one class as default).
- Correct `host`, path and `pathType`; add the controller's rewrite annotation if the app expects a different path.
- Point the backend at the right Service and port, and fix its endpoints.
- Configure the backend protocol (HTTPS/gRPC) if the app doesn't speak plain HTTP.
- Create the TLS Secret in the Ingress's namespace, covering the hostname.

## Prevention
- Standardise on one controller and one default IngressClass per cluster.
- Run synthetic HTTP checks against each public hostname.
- Consider the Gateway API for new routing work.

## Related runbooks
`service-no-endpoints`, `dns-resolution-failures`, `probe-failures`, `networkpolicy-blocking`
