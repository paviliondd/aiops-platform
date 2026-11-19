package aiops.iac_deploy_test

import rego.v1
import data.aiops.iac_deploy

valid_input := {
    "environment": "production",
    "estimated_cents": 2500,
    "budget_cents": 5000,
    "resource_changes": [
        {
            "type": "aws_vpc",
            "actions": ["create"],
            "after": {"cidr_block": "10.24.0.0/16", "publicly_accessible": false},
        }
    ],
}

test_allow_compliant_private_plan_within_budget if {
    iac_deploy.allow with input as valid_input
}

test_deny_destroy_in_production if {
    destroy_prod := json.patch(valid_input, [{"op": "replace", "path": "/resource_changes/0/actions", "value": ["delete"]}])
    not iac_deploy.allow with input as destroy_prod
}

test_allow_destroy_in_dev_sandbox if {
    destroy_dev := object.union(valid_input, {
        "environment": "dev",
        "resource_changes": [{"type": "aws_vpc", "actions": ["delete"], "after": {}}],
    })
    iac_deploy.allow with input as destroy_dev
}

test_deny_instance_or_plan_exceeding_budget if {
    over_budget := object.union(valid_input, {"estimated_cents": 5001, "budget_cents": 5000})
    not iac_deploy.allow with input as over_budget
}

test_deny_public_resources if {
    public_rds := json.patch(valid_input, [{"op": "replace", "path": "/resource_changes/0/after/publicly_accessible", "value": true}])
    public_ec2 := json.patch(valid_input, [{"op": "add", "path": "/resource_changes/0/after/associate_public_ip_address", "value": true}])
    public_sg := json.patch(valid_input, [{"op": "add", "path": "/resource_changes/0/after/ingress", "value": [{"cidr_blocks": ["0.0.0.0/0"]}]}])
    not iac_deploy.allow with input as public_rds
    not iac_deploy.allow with input as public_ec2
    not iac_deploy.allow with input as public_sg
}
