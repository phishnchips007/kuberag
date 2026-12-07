#!/usr/bin/env bash
# Build deployment.zip for the kuberag-ingestion Lambda (python3.13, x86_64).
# Local only: downloads Linux wheels, changes nothing in AWS.
set -euo pipefail

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
build_dir="$project_dir/build"
zip_path="$project_dir/deployment.zip"

rm -rf "$build_dir" "$zip_path"
mkdir -p "$build_dir"

# Runtime dependencies only (no dev tools), pinned to the versions in uv.lock.
uv export --frozen --no-dev --no-hashes --no-emit-project --output-file "$build_dir/requirements.txt" >/dev/null

uv pip install \
  --requirement "$build_dir/requirements.txt" \
  --target "$build_dir" \
  --python-platform x86_64-manylinux2014 \
  --python-version 3.13 \
  --only-binary :all:
rm "$build_dir/requirements.txt"

cp -R "$project_dir/kuberag" "$build_dir/kuberag"
cp "$project_dir/lambda_function.py" "$build_dir/lambda_function.py"
find "$build_dir" -name __pycache__ -type d -prune -exec rm -rf {} +

(cd "$build_dir" && zip -qr "$zip_path" .)
echo "$zip_path"
