package aiops.iac_plan_test

import rego.v1
import data.aiops.iac_plan.allow

change := {
    "mode": "managed",
    "type": "aws_vpc",
    "provider_name": "registry.terraform.io/hashicorp/aws",
    "change": {"actions": ["create"], "after": {"cidr_block": "10.24.0.0/16"}, "after_unknown": {"id": true}},
}

sample := {"plan": {
    "format_version": "1.2", "errored": false, "applyable": true, "complete": true,
    "configuration": {
        "provider_config": {"aws": {"full_name": "registry.terraform.io/hashicorp/aws"}},
        "root_module": {"resources": [{"type": "aws_vpc", "mode": "managed", "provider_config_key": "aws"}]},
    },
    "resource_changes": [change],
}}

test_allow_private_network if allow with input as sample

test_deny_provisioner_on_allowed_resource if {
    candidate := json.patch(sample, [{"op": "add", "path": "/plan/configuration/root_module/resources/0/provisioners",
        "value": [{"type": "local-exec"}]}])
    not allow with input as candidate
}

test_deny_child_module_even_without_changes if {
    candidate := json.patch(sample, [{"op": "add", "path": "/plan/configuration/root_module/module_calls",
        "value": {"child": {"source": "./child"}}}])
    not allow with input as candidate
}

test_deny_missing_configuration if {
    candidate := json.patch(sample, [{"op": "remove", "path": "/plan/configuration"}])
    not allow with input as candidate
}

test_deny_substituted_provider if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/configuration/provider_config/aws/full_name",
        "value": "registry.terraform.io/unapproved/aws"}])
    not allow with input as candidate
}

test_deny_substituted_provider_for_change if {
    candidate := json.patch(sample, [{"op": "replace", "path": "/plan/resource_changes/0/provider_name",
        "value": "registry.terraform.io/unapproved/aws"}])
    not allow with input as candidate
}

test_deny_unapproved_configuration_resource_even_without_changes if {
    candidate := json.patch(sample, [{"op": "add", "path": "/plan/configuration/root_module/resources/-",
        "value": {"type": "terraform_data", "mode": "managed"}}])
    not allow with input as candidate
}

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

test_allow_hardened_aws_network_bundle if {
    bundle := {"plan": {
        "format_version": "1.2", "errored": false, "applyable": true, "complete": true,
        "configuration": {
            "provider_config": {"aws": {"full_name": "registry.terraform.io/hashicorp/aws"}},
            "root_module": {"resources": [
                {"type": "aws_vpc", "mode": "managed", "provider_config_key": "aws"},
                {"type": "aws_default_security_group", "mode": "managed", "provider_config_key": "aws"},
                {"type": "aws_flow_log", "mode": "managed", "provider_config_key": "aws"},
            ]},
        },
        "resource_changes": [
            change,
            {
                "mode": "managed",
                "type": "aws_default_security_group",
                "provider_name": "registry.terraform.io/hashicorp/aws",
                "change": {"actions": ["create"], "after": {"ingress": [], "egress": []}, "after_unknown": {"id": true}},
            },
            {
                "mode": "managed",
                "type": "aws_flow_log",
                "provider_name": "registry.terraform.io/hashicorp/aws",
                "change": {"actions": ["create"], "after": {"traffic_type": "ALL", "log_destination_type": "s3"}, "after_unknown": {"id": true}},
            },
        ],
    }}
    allow with input as bundle
}

test_deny_permissive_default_security_group if {
    bad_sg := {"plan": {
        "format_version": "1.2", "errored": false, "applyable": true, "complete": true,
        "configuration": {
            "provider_config": {"aws": {"full_name": "registry.terraform.io/hashicorp/aws"}},
            "root_module": {"resources": [
                {"type": "aws_default_security_group", "mode": "managed", "provider_config_key": "aws"},
            ]},
        },
        "resource_changes": [{
            "mode": "managed",
            "type": "aws_default_security_group",
            "provider_name": "registry.terraform.io/hashicorp/aws",
            "change": {"actions": ["create"], "after": {"ingress": [{"cidr_blocks": ["0.0.0.0/0"]}], "egress": []}, "after_unknown": {}},
        }],
    }}
    not allow with input as bad_sg
}
