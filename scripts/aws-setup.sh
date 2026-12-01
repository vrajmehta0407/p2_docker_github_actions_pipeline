#!/usr/bin/env bash
set -euo pipefail

# Phase 3: AWS infrastructure bootstrap script (ECR + GitHub OIDC + IAM Role + EC2 Profile).
# Fill in your values or pass them as environment variables before running.

AWS_REGION="${AWS_REGION:?Set AWS_REGION (e.g. us-east-1)}"
AWS_ACCOUNT_ID="${AWS_ACCOUNT_ID:?Set AWS_ACCOUNT_ID (12-digit ID)}"
GITHUB_OWNER="${GITHUB_OWNER:?Set GITHUB_OWNER}"
GITHUB_REPO="${GITHUB_REPO:?Set GITHUB_REPO}"
ECR_REPO="${ECR_REPO:-shipyard-app}"
EC2_INSTANCE_ID="${EC2_INSTANCE_ID:?Set EC2_INSTANCE_ID (e.g. i-0123456789abcdef0)}"

echo "1. Creating ECR repository with scan-on-push enabled..."
aws ecr create-repository \
  --repository-name "${ECR_REPO}" \
  --image-scanning-configuration scanOnPush=true \
  --encryption-configuration encryptionType=AES256 \
  --region "${AWS_REGION}" || true

echo "2. Ensuring GitHub OIDC identity provider exists..."
aws iam create-open-id-connect-provider \
  --url "https://token.actions.githubusercontent.com" \
  --client-id-list "sts.amazonaws.com" \
  --thumbprint-list "6938fd4d98bab03faadb97b34396831e3780aea1" || true

cat > /tmp/github-oidc-trust.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::${AWS_ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:${GITHUB_OWNER}/${GITHUB_REPO}:ref:refs/heads/main"
        }
      }
    }
  ]
}
EOF

echo "3. Creating least-privilege GitHub Actions deploy role..."
aws iam create-role \
  --role-name "shipyard-github-deploy-role" \
  --assume-role-policy-document file:///tmp/github-oidc-trust.json || true

cat > /tmp/github-deploy-policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ECRAuth",
      "Effect": "Allow",
      "Action": "ecr:GetAuthorizationToken",
      "Resource": "*"
    },
    {
      "Sid": "ECRPush",
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability",
        "ecr:CompleteLayerUpload",
        "ecr:InitiateLayerUpload",
        "ecr:PutImage",
        "ecr:UploadLayerPart"
      ],
      "Resource": "arn:aws:ecr:${AWS_REGION}:${AWS_ACCOUNT_ID}:repository/${ECR_REPO}"
    },
    {
      "Sid": "SSMDeploy",
      "Effect": "Allow",
      "Action": "ssm:SendCommand",
      "Resource": [
        "arn:aws:ec2:${AWS_REGION}:${AWS_ACCOUNT_ID}:instance/${EC2_INSTANCE_ID}",
        "arn:aws:ssm:${AWS_REGION}::document/AWS-RunShellScript"
      ]
    },
    {
      "Sid": "SSMReadInvocation",
      "Effect": "Allow",
      "Action": "ssm:GetCommandInvocation",
      "Resource": "*"
    }
  ]
}
EOF

aws iam put-role-policy \
  --role-name "shipyard-github-deploy-role" \
  --policy-name "shipyard-github-deploy-policy" \
  --policy-document file:///tmp/github-deploy-policy.json

echo "4. Creating EC2 instance role + profile (ECR pull + SSM core)..."
cat > /tmp/ec2-trust.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": { "Service": "ec2.amazonaws.com" },
      "Action": "sts:AssumeRole"
    }
  ]
}
EOF

aws iam create-role \
  --role-name "shipyard-ec2-instance-role" \
  --assume-role-policy-document file:///tmp/ec2-trust.json || true

aws iam attach-role-policy \
  --role-name "shipyard-ec2-instance-role" \
  --policy-arn "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
aws iam attach-role-policy \
  --role-name "shipyard-ec2-instance-role" \
  --policy-arn "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"

aws iam create-instance-profile --instance-profile-name "shipyard-ec2-profile" || true
aws iam add-role-to-instance-profile \
  --instance-profile-name "shipyard-ec2-profile" \
  --role-name "shipyard-ec2-instance-role" || true

echo "AWS setup complete. Role ARN: arn:aws:iam::${AWS_ACCOUNT_ID}:role/shipyard-github-deploy-role"
