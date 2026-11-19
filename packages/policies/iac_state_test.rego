package aiops.iac_state_test

import rego.v1
import data.aiops.iac_state

scope := {
    "account": "111122223333",
    "region": "ap-southeast-2",
    "bucket": "example-state",
    "tenant": "team",
    "project": "network",
    "template": "private-network",
    "environment": "dev",
    "kms_key": "arn:aws:kms:ap-southeast-2:111122223333:key/00000000-0000-0000-0000-000000000000",
}

test_render_exact_state_lock_and_kms_scope if {
    result := iac_state.bundle with input as {"scope": scope}
    result.backend.key == "aiops/team/dev/network/aws/private-network/terraform.tfstate"
    result.backend.use_lockfile == true
    result.backend.encrypt == true
    result.backend.allowed_account_ids == [scope.account]
    delete_statements := [s | some s in result.policy.Statement; "s3:DeleteObject" in s.Action]
    count(delete_statements) == 1
    delete_statements[0].Resource == ["arn:aws:s3:::example-state/aiops/team/dev/network/aws/private-network/terraform.tfstate.tflock"]
    put_statements := [s | some s in result.policy.Statement; "s3:PutObject" in s.Action]
    count(put_statements) == 1
    put_statements[0].Condition.StringEquals["s3:x-amz-server-side-encryption"] == "aws:kms"
    put_statements[0].Condition.StringEquals["s3:x-amz-server-side-encryption-aws-kms-key-id"] == scope.kms_key
    iac_state.allow with input as {"scope": scope, "policy": result.policy}
}

test_deny_wildcard_action if {
    generated := iac_state.policy with input as {"scope": scope}
    candidate := json.patch(generated, [{"op": "replace", "path": "/Statement/0/Action/0", "value": "s3:*"}])
    not iac_state.allow with input as {"scope": scope, "policy": candidate}
}

test_deny_wildcard_resource if {
    generated := iac_state.policy with input as {"scope": scope}
    candidate := json.patch(generated, [{"op": "replace", "path": "/Statement/1/Resource/0", "value": "arn:aws:s3:::example-state/*"}])
    not iac_state.allow with input as {"scope": scope, "policy": candidate}
}

test_deny_invalid_scope if {
    every patch in [
        {"project": "../other"}, {"tenant": "*"}, {"bucket": "example-*"}, {"environment": "production"},
        {"region": "us-west-2"}, {"account": "222233334444"},
    ] {
        not iac_state.bundle with input as {"scope": object.union(scope, patch)}
    }
}

test_deny_unencrypted_write if {
    generated := iac_state.policy with input as {"scope": scope}
    candidate := json.patch(generated, [{"op": "remove", "path": "/Statement/2/Condition"}])
    not iac_state.allow with input as {"scope": scope, "policy": candidate}
}

test_policy_from_another_project_is_denied if {
    other := object.union(scope, {"project": "other-network"})
    generated := iac_state.policy with input as {"scope": other}
    not iac_state.allow with input as {"scope": scope, "policy": generated}
}
