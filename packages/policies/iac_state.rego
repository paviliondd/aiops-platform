package aiops.iac_state

import rego.v1

default allow := false

# Only the exact policy for the reviewed scope is accepted.
allow if input.policy == policy

slug(value) if regex.match("^[a-z0-9]([-a-z0-9]{0,46}[a-z0-9])?$", value)

scope_ok(scope) if {
    regex.match("^[0-9]{12}$", scope.account)
    regex.match("^[a-z]{2}(-[a-z]+){1,3}-[1-9][0-9]?$", scope.region)
    not startswith(scope.region, "cn-")
    not startswith(scope.region, "us-gov-")
    not contains(scope.region, "-iso")
    regex.match("^[a-z0-9][-a-z0-9]{1,61}[a-z0-9]$", scope.bucket)
    slug(scope.tenant)
    slug(scope.project)
    slug(scope.template)
    scope.environment in {"dev", "staging"}
    regex.match(
        sprintf("^arn:aws:kms:%s:%s:key/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", [scope.region, scope.account]),
        scope.kms_key,
    )
}

bundle := {"backend": backend, "policy": policy_for_scope} if {
    scope := input.scope
    scope_ok(scope)
    prefix := sprintf("aiops/%s/%s/%s/aws/%s", [scope.tenant, scope.environment, scope.project, scope.template])
    key := concat("/", [prefix, "terraform.tfstate"])
    workspace_prefix := concat("/", [prefix, "workspaces"])
    bucket_arn := concat("", ["arn:aws:s3:::", scope.bucket])
    state_arn := concat("/", [bucket_arn, key])
    lock_arn := concat("", [state_arn, ".tflock"])
    bucket_owner := {"aws:ResourceAccount": scope.account}
    encrypted_put := object.union(bucket_owner, {
        "s3:x-amz-server-side-encryption": "aws:kms",
        "s3:x-amz-server-side-encryption-aws-kms-key-id": scope.kms_key,
    })

    backend := {
        "bucket": scope.bucket,
        "key": key,
        "region": scope.region,
        "encrypt": true,
        "kms_key_id": scope.kms_key,
        "use_lockfile": true,
        "allowed_account_ids": [scope.account],
        "workspace_key_prefix": workspace_prefix,
    }
    policy_for_scope := {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": [bucket_arn],
                "Condition": {"StringEquals": object.union(bucket_owner, {
                    "s3:prefix": [key, concat("", [workspace_prefix, "/"])],
                })},
            },
            {
                "Effect": "Allow", "Action": ["s3:GetObject"], "Resource": [state_arn, lock_arn],
                "Condition": {"StringEquals": bucket_owner},
            },
            {
                "Effect": "Allow", "Action": ["s3:PutObject"], "Resource": [state_arn, lock_arn],
                "Condition": {"StringEquals": encrypted_put},
            },
            {
                "Effect": "Allow", "Action": ["s3:DeleteObject"],
                "Resource": [lock_arn], "Condition": {"StringEquals": bucket_owner},
            },
            {
                "Effect": "Allow", "Action": ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey"],
                "Resource": [scope.kms_key],
                "Condition": {"StringEquals": {
                    "kms:ViaService": sprintf("s3.%s.amazonaws.com", [scope.region]),
                    "kms:CallerAccount": scope.account,
                    "kms:EncryptionContext:aws:s3:arn": [state_arn, lock_arn, bucket_arn],
                }},
            },
        ],
    }
}

policy := bundle.policy
