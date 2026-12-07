#!/usr/bin/env bash
# Hardens the live ingestion Lambda. DRY RUN by default: it prints the current state and
# the planned changes, and changes nothing. With --apply it CHANGES AWS (owner approval
# required). Safe to re-run: every step sets a fixed value.
#
#   1. Log retention: CloudWatch keeps the function's logs for 30 days instead of forever.
#   2. Failure queue: S3 invokes the Lambda asynchronously. If ingesting a file still fails
#      after 2 retries (or the event is over an hour old), Lambda sends the event, with the
#      error, to an encrypted SQS queue instead of dropping it. Nothing is lost silently.
#   3. Least privilege: the function's role may send to that one queue, and nothing else new.
#
# Costs: SQS and log storage at this volume are within the AWS free tier.
set -euo pipefail

region=${AWS_REGION:-us-east-1}
function_name=${FUNCTION_NAME:-kuberag-ingestion}
queue_name=${QUEUE_NAME:-kuberag-ingestion-failures}
retention_days=30
apply=false
[[ "${1:-}" == "--apply" ]] && apply=true

log_group="/aws/lambda/$function_name"
role_name=$(aws lambda get-function-configuration --region "$region" --function-name "$function_name" \
  --query Role --output text)
role_name=${role_name##*/}

echo "Current state"
echo "  log retention (days): $(aws logs describe-log-groups --region "$region" \
  --log-group-name-prefix "$log_group" --query 'logGroups[0].retentionInDays' --output text)"
echo "  async retry config:   $(aws lambda get-function-event-invoke-config --region "$region" \
  --function-name "$function_name" --query 'MaximumRetryAttempts' --output text 2>/dev/null || echo 'none (defaults: 2 retries, 6 h, no failure destination)')"
echo "  failure queue:        $(aws sqs get-queue-url --region "$region" --queue-name "$queue_name" \
  --query QueueUrl --output text 2>/dev/null >/dev/null && echo exists || echo 'does not exist')"
echo
echo "Planned changes"
echo "  - set $log_group retention to $retention_days days"
echo "  - create SQS queue $queue_name (SSE-SQS encryption, 14-day message retention)"
echo "  - add inline policy KubeRAG-SendFailures to role $role_name: sqs:SendMessage on that queue only"
echo "  - async invoke config: 2 retries, max event age 1 h, on failure -> $queue_name"

if ! $apply; then
  echo
  echo "Dry run: nothing changed. Re-run with --apply after approval."
  exit 0
fi

echo
echo "Applying..."
aws logs put-retention-policy --region "$region" --log-group-name "$log_group" \
  --retention-in-days "$retention_days"

queue_url=$(aws sqs create-queue --region "$region" --queue-name "$queue_name" \
  --attributes SqsManagedSseEnabled=true,MessageRetentionPeriod=1209600 \
  --query QueueUrl --output text)
queue_arn=$(aws sqs get-queue-attributes --region "$region" --queue-url "$queue_url" \
  --attribute-names QueueArn --query Attributes.QueueArn --output text)

policy_file=$(mktemp)
trap 'rm -f "$policy_file"' EXIT
jq -n --arg queue "$queue_arn" \
  '{Version:"2012-10-17",Statement:[{Effect:"Allow",Action:"sqs:SendMessage",Resource:$queue}]}' \
  >"$policy_file"
aws iam put-role-policy --role-name "$role_name" --policy-name KubeRAG-SendFailures \
  --policy-document "file://$policy_file"

# IAM changes can take a few seconds to reach Lambda's destination check.
for attempt in 1 2 3 4 5; do
  if aws lambda put-function-event-invoke-config --region "$region" \
    --function-name "$function_name" --maximum-retry-attempts 2 \
    --maximum-event-age-in-seconds 3600 \
    --destination-config "{\"OnFailure\":{\"Destination\":\"$queue_arn\"}}" >/dev/null; then
    break
  fi
  [[ $attempt == 5 ]] && exit 1
  sleep $((attempt * 3))
done

echo "Done. Failed ingestions now land in $queue_name; logs expire after $retention_days days."
