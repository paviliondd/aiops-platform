package aiops.iac_plan_test

import rego.v1
import data.aiops.iac_plan.allow

change := {
    "mode": "managed",
    "type": "aws_vpc",
    "change": {"actions": ["create"], "after": {"cidr_block": "10.24.0.0/16"}, "after_unknown": {"id": true}},
}

sample := {"plan": {
    "format_version": "1.2", "errored": false, "applyable": true, "complete": true,
    "resource_changes": [change],
}}

test_allow_private_network if allow with input as sample

test_deny_replacement if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/resource_changes/0/change/actions", "value": ["delete", "create"]}])
    not allow with input as candidate
}

test_deny_nonprivate_cidr if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/resource_changes/0/change/after/cidr_block", "value": "8.8.0.0/16"}])
    not allow with input as candidate
}

test_deny_unknown_cidr if {
    candidate := json.patch(sample, [{"op": "add", "path": "/plan/resource_changes/0/change/after_unknown/cidr_block", "value": true}])
    not allow with input as candidate
}

test_deny_unapproved_type if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/resource_changes/0/type", "value": "aws_instance"}])
    not allow with input as candidate
}

test_deny_incomplete_plan if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/complete", "value": false}])
    not allow with input as candidate
}

test_deny_missing_plan if not allow with input as {}
