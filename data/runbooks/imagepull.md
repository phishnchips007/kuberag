# ImagePullBackOff — Container Image Retrieval Failure
Source: https://kubernetes.io/docs/concepts/containers/images/

## Symptoms
The Pod cannot start its container because Kubernetes cannot retrieve the specified image.

## Possible Causes
Incorrect image name or tag, missing registry credentials, unavailable registry, or network connectivity problems.

## Investigation
Run `kubectl describe pod POD_NAME -n NAMESPACE` and inspect the Events section for image pull errors.
Verify the image repository and tag.
For private registries, check imagePullSecrets and registry access.

## Resolution
Correct the image reference, configure appropriate registry credentials, or resolve connectivity issues. Kubernetes retries failed image pulls with increasing delays.
