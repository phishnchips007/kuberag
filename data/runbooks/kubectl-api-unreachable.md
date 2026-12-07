---
id: kubectl-api-unreachable
title: kubectl cannot reach the API server - connection refused, x509, Unauthorized
category: cluster
keywords: ["The connection to the server", "was refused - did you specify the right host or port", "localhost:8080", "x509: certificate signed by unknown authority", "x509: certificate has expired", "error: You must be logged in to the server (Unauthorized)", kubeconfig, KUBECONFIG, "current-context", "kubectl config", "Unable to connect to the server", "i/o timeout", kube-apiserver, etcd]
sources:
  - https://kubernetes.io/docs/tasks/debug/debug-cluster/
  - https://kubernetes.io/docs/tasks/administer-cluster/kubeadm/kubeadm-certs/
  - https://kubernetes.io/docs/reference/access-authn-authz/rbac/
---
# kubectl cannot reach the API server - connection refused, x509, Unauthorized

## Summary
Every `kubectl` command talks to the Kubernetes API server, using the cluster address and credentials in your **kubeconfig** file. When it fails before getting any answer about your resources, the problem is in one of four layers: kubectl is pointed at the wrong place, the network path is blocked, TLS can't be verified, or the server doesn't accept your credentials. The exact wording of the error tells you which layer.

## Symptoms
- `The connection to the server localhost:8080 was refused - did you specify the right host or port?`: kubectl found **no kubeconfig at all** and fell back to its default.
- `The connection to the server 10.0.0.1:6443 was refused`: something answered at that address, but nothing is listening on the API port (API server down).
- `Unable to connect to the server: dial tcp ...: i/o timeout`: the network path is blocked (VPN, firewall, private endpoint, security group).
- `Unable to connect to the server: x509: certificate signed by unknown authority`: the CA in your kubeconfig doesn't match the server's certificate.
- `x509: certificate has expired or is not yet valid`: a server or client certificate has expired, or the clock is wrong.
- `error: You must be logged in to the server (Unauthorized)`: you reached the server, but your credentials (token, client certificate, cloud login) are invalid or expired.
- `Error from server (Forbidden)`: you're authenticated but not allowed; that's an RBAC problem (see `rbac-forbidden`).

## How it works
- The kubeconfig (default `~/.kube/config`, or files listed in the `KUBECONFIG` environment variable) defines **clusters** (server URL and CA certificate), **users** (credentials) and **contexts** (a cluster + user + default namespace). `current-context` chooses which one kubectl uses.
- Managed clusters often use an exec plugin in the kubeconfig to fetch short-lived tokens (for example from the cloud CLI). If that CLI isn't logged in, you get `Unauthorized` or an exec plugin error.
- The API server itself depends on etcd. If the API server can't reach its storage, it won't start. Running Pods keep running when the API server is down, but nothing can be changed.
- kubeadm clusters issue certificates valid for one year by default. If they're not renewed (control plane upgrades renew them), the API server's certificates and the admin kubeconfig's client certificate expire (see `certificate-expiry`).

## Common causes
- No kubeconfig, the wrong `KUBECONFIG`, or the wrong `current-context`.
- VPN disconnected; the cluster endpoint is private; your IP isn't in the allowed list.
- The cloud login behind the exec plugin has expired.
- Kubeconfig copied from an old cluster (stale CA or server address after a rebuild).
- Expired certificates on self-managed clusters.
- API server down: a failing static Pod, etcd problems, the control plane node down.

## Investigation
1. Which cluster and user is kubectl using?
   ```bash
   kubectl config current-context
   kubectl config view --minify
   echo "$KUBECONFIG"
   ```
   (`--minify` shows only the active context; secrets are redacted.)
2. Get more detail about the failing request:
   ```bash
   kubectl get --raw /readyz -v=6
   ```
3. Test reachability and TLS separately:
   ```bash
   curl -k https://API_SERVER_HOST:6443/readyz
   ```
   A timeout means network; a TLS or certificate error means the certificate layer; a `401` from curl is expected (no credentials) and proves the server is up.
4. For managed clusters, refresh credentials with your cloud CLI's login and kubeconfig update command.
5. For self-managed control planes, on a control plane node:
   ```bash
   kubeadm certs check-expiration
   crictl ps | grep kube-apiserver
   ```
   Then check the API server and etcd container logs.

## Resolution
- Point kubectl at the right file and context: `kubectl config use-context NAME`, or set `KUBECONFIG`.
- Reconnect the VPN, or add your network to the API endpoint's allow list.
- Log in to the cloud CLI again and regenerate the kubeconfig entry.
- Replace a stale CA or server address with a fresh kubeconfig from the cluster provider.
- Renew expired certificates (see `certificate-expiry`).
- Restore the API server or etcd (control plane runbooks, backups).

## Prevention
- Keep one kubeconfig per cluster, with clear context names; avoid copying files between clusters.
- Monitor API server availability and certificate expiry.
- Keep etcd backups for self-managed clusters.

## Related runbooks
`certificate-expiry`, `rbac-forbidden`, `node-not-ready`
