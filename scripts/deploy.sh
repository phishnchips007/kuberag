#!/usr/bin/env bash
# CHANGES AWS: rewrites the Lambda role's secrets policy, uploads new code and
# resets the function configuration. Run only after the owner approves a redeploy.
set -euo pipefail

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
function_name=${FUNCTION_NAME:-kuberag-ingestion}

if [[ -z "${OPENAI_API_KEY_SECRET_ID:-}" || -z "${DATABASE_URL_SECRET_ID:-}" ]]; then
  echo "Set OPENAI_API_KEY_SECRET_ID and DATABASE_URL_SECRET_ID to existing AWS Secrets Manager secret names or ARNs." >&2
  exit 2
fi

role_arn=$(aws lambda get-function-configuration --function-name "$function_name" --query Role --output text)
role_name=${role_arn##*/}
openai_secret_arn=$(aws secretsmanager describe-secret --secret-id "$OPENAI_API_KEY_SECRET_ID" --query ARN --output text)
database_secret_arn=$(aws secretsmanager describe-secret --secret-id "$DATABASE_URL_SECRET_ID" --query ARN --output text)
policy_file=$(mktemp)
trap 'rm -f "$policy_file"' EXIT
jq -n \
  --arg openai "$openai_secret_arn" \
  --arg database "$database_secret_arn" \
  '{Version:"2012-10-17",Statement:[{Effect:"Allow",Action:"secretsmanager:GetSecretValue",Resource:[$openai,$database]}]}' \
  >"$policy_file"
aws iam put-role-policy \
  --role-name "$role_name" \
  --policy-name KubeRAG-ReadApplicationSecrets \
  --policy-document "file://$policy_file"

"$project_dir/scripts/build_lambda.sh"

aws lambda update-function-code \
  --function-name "$function_name" \
  --zip-file "fileb://$project_dir/deployment.zip" >/dev/null
aws lambda wait function-updated --function-name "$function_name"

aws lambda update-function-configuration \
  --function-name "$function_name" \
  --timeout 30 \
  --memory-size 512 \
  --environment "Variables={RUNBOOK_BUCKET=kuberag-runbooks-01,RUNBOOK_PREFIX=runbooks/,RUNBOOK_TABLE=runbook_chunks,OPENAI_EMBEDDING_MODEL=text-embedding-3-small,OPENAI_EMBEDDING_DIMENSIONS=1536,OPENAI_ANSWER_MODEL=${OPENAI_ANSWER_MODEL:-gpt-4.1-mini},OPENAI_API_KEY_SECRET_ID=$OPENAI_API_KEY_SECRET_ID,DATABASE_URL_SECRET_ID=$DATABASE_URL_SECRET_ID}" >/dev/null
aws lambda wait function-updated --function-name "$function_name"

echo "Deployed $function_name with secret references; no secret values were written to the package."
