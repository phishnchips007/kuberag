---
id: certificate-expiry
title: Expired cluster certificates - kubeadm control plane and kubelet
category: cluster
keywords: ["x509: certificate has expired or is not yet valid", "kubeadm certs check-expiration", "kubeadm certs renew all", certificateValidityPeriod, "8760h", "87600h", admin.conf, "kubelet-client-current.pem", rotateCertificates, CSR, "kubectl certificate approve", "/etc/kubernetes/pki"]
sources:
  - https://kubernetes.io/docs/tasks/administer-cluster/kubeadm/kubeadm-certs/
  - https://kubernetes.io/docs/tasks/debug/debug-cluster/
---
# Expired cluster certificates - kubeadm control plane and kubelet

## Summary
Kubernetes components talk to each other over mutual TLS, so they all depend on certificates. On kubeadm-built clusters, the control plane's certificates are valid for **one year** by default; the CAs for ten. If a year passes without a control plane upgrade (which renews them) or a manual renewal, the API server, controllers, scheduler and admin kubeconfig start failing with `x509: certificate has expired`. Managed services (EKS, GKE, AKS) handle control plane certificates for you; this runbook is mostly for self-managed clusters.

## Symptoms
- `kubectl` fails with `Unable to connect to the server: x509: certificate has expired or is not yet valid` (see `kubectl-api-unreachable`).
- Control plane static Pods (kube-apiserver, controller-manager, scheduler) crash-loop, and their logs show TLS handshake errors.
- Nodes go `NotReady` because kubelets can't authenticate to the API server (see `node-not-ready`).
- Kubelet serving certificate errors when running `kubectl logs` or `kubectl exec` (the API server can't verify the kubelet), when serving certificate rotation is on but CSRs aren't approved.

## How it works
- kubeadm stores certificates in `/etc/kubernetes/pki`, and embeds client certificates in kubeconfig files such as `admin.conf`, `controller-manager.conf` and `scheduler.conf`.
- Default validity is set in the kubeadm `ClusterConfiguration`: leaf certificates `certificateValidityPeriod: 8760h` (1 year); CA certificates `caCertificateValidityPeriod: 87600h` (10 years).
- `kubeadm upgrade` renews all certificates during control plane upgrades (unless `--certificate-renewal=false` is passed). Clusters upgraded at least yearly rarely hit expiry.
- `kubeadm certs check-expiration` lists certificates and their expiry, including the embedded ones; it omits `kubelet.conf`, because the kubelet rotates its own client certificate.
- **Kubelet client certificates** rotate automatically, stored under `/var/lib/kubelet/pki` (`kubelet-client-current.pem`). Nodes created with kubeadm before v1.17 may still point `kubelet.conf` at an embedded certificate that doesn't rotate, and need a manual fix.
- **Kubelet serving certificates** (`rotateCertificates: true` / server TLS bootstrap) create CertificateSigningRequests that must be approved, by an approver or by hand.

## Common causes
- No control plane upgrade for over a year on a self-managed cluster.
- A one-off renewal that didn't restart the control plane components, so they keep using old certificates in memory.
- An admin kubeconfig copied once to laptops and never refreshed after renewal.
- Old kubeadm nodes with non-rotating kubelet client certificates.
- Pending kubelet serving CSRs that nobody approves.
- Clock skew, making valid certificates look "not yet valid" or expired.

## Investigation
1. On a control plane node, list expiry dates:
   ```bash
   sudo kubeadm certs check-expiration
   ```
2. Inspect a specific certificate:
   ```bash
   sudo openssl x509 -noout -enddate -in /etc/kubernetes/pki/apiserver.crt
   ```
3. Check the control plane containers and their logs:
   ```bash
   sudo crictl ps -a | grep -E 'kube-apiserver|kube-controller|kube-scheduler'
   sudo crictl logs CONTAINER_ID
   ```
4. Check kubelet certificate files and logs on nodes:
   ```bash
   sudo ls -l /var/lib/kubelet/pki/
   journalctl -u kubelet | grep -i certificate
   ```
5. Check for pending CSRs:
   ```bash
   kubectl get csr
   ```
6. Check time sync on the nodes (`timedatectl`).

## Resolution
1. Renew everything on **each** control plane node:
   ```bash
   sudo kubeadm certs renew all
   ```
2. Restart the control plane static Pods so they load the new certificates. The kubeadm docs suggest moving the manifests out of `/etc/kubernetes/manifests/` for about 20 seconds, then moving them back.
3. Refresh your kubeconfig from the renewed admin file:
   ```bash
   sudo cp /etc/kubernetes/admin.conf $HOME/.kube/config
   ```
4. Fix kubelets on old nodes so `kubelet.conf` references `/var/lib/kubelet/pki/kubelet-client-current.pem`, then restart the kubelet.
5. Approve legitimate kubelet serving CSRs: `kubectl certificate approve CSR_NAME`. Check that the CSR really comes from your node before approving.
6. Fix clock skew with NTP.

## Prevention
- Upgrade the control plane at least once a year; Kubernetes minor versions have short support windows anyway.
- Alert 30+ days before any certificate expires.
- Automate serving CSR approval with a trusted approver.

## Related runbooks
`kubectl-api-unreachable`, `node-not-ready`, `rbac-forbidden`
