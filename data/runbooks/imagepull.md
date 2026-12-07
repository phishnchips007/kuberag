---
id: imagepull
title: ImagePullBackOff and ErrImagePull - the container image cannot be pulled
category: workloads
keywords: [ImagePullBackOff, ErrImagePull, InvalidImageName, imagePullSecrets, imagePullPolicy, "manifest unknown", "pull access denied", "unauthorized", "docker-registry secret", registry]
sources:
  - https://kubernetes.io/docs/concepts/containers/images/
  - https://kubernetes.io/docs/tasks/debug/debug-application/debug-pods/
---
# ImagePullBackOff and ErrImagePull - the container image cannot be pulled

## Summary
The Pod has been scheduled to a node, but that node cannot download the container image. `ErrImagePull` is the first failed attempt; `ImagePullBackOff` means the kubelet is waiting before retrying, with a growing delay capped at five minutes. The cause is almost always one of three things: the image reference is wrong, the registry needs credentials the Pod doesn't have, or the node can't reach the registry.

## Symptoms
- `kubectl get pods` shows `STATUS: ErrImagePull` or `ImagePullBackOff` and `READY 0/1`. `RESTARTS` stays 0, because the container never started.
- `kubectl describe pod` shows the container `Waiting` with that reason. Events show `Pulling` followed by Warning `Failed` events whose message contains the registry's answer, such as:
  - "manifest unknown" or "not found": the tag or image doesn't exist.
  - "pull access denied", "unauthorized", "authentication required" or HTTP 401/403: credentials are missing or wrong, or the repository is private.
  - "i/o timeout", "no such host", "connection refused": a network or DNS problem between node and registry.
  - "toomanyrequests": the registry rate-limited anonymous or free pulls.
- `InvalidImageName` means the reference itself can't be parsed (for example, uppercase letters or a stray space).

## How it works
An image reference has the form `[registry[:port]/]name[:tag][@digest]`. If you leave out the registry, Docker Hub (`docker.io`) is assumed; if you leave out the tag, `latest` is assumed. So `busybox` becomes `docker.io/library/busybox:latest`. If both a tag and a digest are given, the digest wins.

`imagePullPolicy` decides when the kubelet pulls:
- `IfNotPresent`: pull only if the node doesn't already have the image.
- `Always`: check the registry every time a container starts (cheap if the image is unchanged, because layers are cached).
- `Never`: never pull; the image must already be on the node.

If you don't set it, the default is decided when the object is created: `Always` for the `:latest` tag or no tag, otherwise `IfNotPresent`. It is not recalculated if you later change the image, which is a classic source of "the node is still running the old image".

When pulls fail, the kubelet retries with an increasing delay, up to 300 seconds. Private registries need an `imagePullSecrets` entry naming a Secret of type `kubernetes.io/dockerconfigjson` (or the older `kubernetes.io/dockercfg`) **in the same namespace as the Pod**. Pull secrets can also be attached to the Pod's ServiceAccount, so every Pod using it inherits them.

## Common causes
- Typo in the image name, the repository path or the tag; a tag that was never pushed, or was deleted.
- Built for the wrong CPU architecture (for example an arm64-only image on amd64 nodes): events mention "no matching manifest".
- Private registry with no `imagePullSecrets`, a secret in a different namespace, expired credentials, or a cloud registry token that has expired.
- Node can't reach the registry: firewall, proxy, private network without a route or endpoint, DNS failure.
- Registry rate limits.
- `imagePullPolicy: Never` with the image missing on that node.

## Investigation
1. Read the exact error message in the events:
   ```bash
   kubectl describe pod POD_NAME -n NAMESPACE
   ```
2. Print the exact image reference the Pod uses, character by character:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{range .spec.containers[*]}{.image}{"\n"}{end}'
   ```
3. Check that the tag exists, from a machine with registry access (for example `docker pull IMAGE` or `crane manifest IMAGE`).
4. Check the pull secret:
   ```bash
   kubectl get pod POD_NAME -n NAMESPACE -o jsonpath='{.spec.imagePullSecrets}'
   kubectl get serviceaccount SA_NAME -n NAMESPACE -o yaml
   kubectl get secret SECRET_NAME -n NAMESPACE -o jsonpath='{.type}'
   ```
   The secret must exist in the Pod's namespace and have the dockerconfigjson type. Check that its registry hostname matches the image's registry exactly.
5. If the message points at the network, test from the node (or a debug pod on that node) whether the registry hostname resolves and port 443 is reachable:
   ```bash
   kubectl debug node/NODE_NAME -it --image=busybox -- nslookup REGISTRY_HOST
   ```
6. If several Pods fail on the same nodes only, compare those nodes' network path and architecture with the healthy ones.

## Resolution
- Correct the image reference or push the missing tag, then roll out again.
- Create or refresh the pull secret in the right namespace and reference it:
  ```bash
  kubectl create secret docker-registry REGCRED --docker-server=REGISTRY --docker-username=USER --docker-password=PASSWORD -n NAMESPACE
  ```
  Then add it to the Pod spec's `imagePullSecrets`, or to the ServiceAccount.
- Fix the network path to the registry (proxy settings, firewall rules, private endpoints, DNS).
- For rate limits, authenticate pulls or mirror images into your own registry.
- Kubernetes keeps retrying, so once the cause is fixed the Pod usually starts by itself within the back-off window. Deleting the Pod forces an immediate retry.

## Prevention
- Pin images by immutable tag or digest; avoid `latest` in production.
- Build multi-architecture images if your node pools mix CPU types.
- Mirror third-party images into a registry you control.
- Automate refreshing short-lived registry credentials.

## Related runbooks
`crashloop`, `create-container-config-error`, `deployment-rollout-stuck`, `dns-resolution-failures`
