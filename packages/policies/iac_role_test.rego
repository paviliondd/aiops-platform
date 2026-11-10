package aiops.iac_role_test

import rego.v1
import data.aiops.iac_role

aws_manifest := {
    "provider": "aws",
    "slug": "private-network",
    "version": "1.0.0",
    "permissions": [
        "ec2:CreateVpc",
        "ec2:DescribeVpcs",
        "ec2:ModifyVpcAttribute",
        "ec2:DeleteVpc",
    ],
}

aws_scope := {
    "tenant": "team-a",
    "environment": "dev",
    "project": "core-net",
    "name": "lab-vpc",
    "account": "111122223333",
    "region": "ap-southeast-1",
}

azure_manifest := {
    "provider": "azure",
    "slug": "private-network",
    "version": "1.0.0",
    "permissions": [
        "Microsoft.Network/virtualNetworks/read",
        "Microsoft.Network/virtualNetworks/write",
        "Microsoft.Network/virtualNetworks/delete",
    ],
}

azure_scope := {
    "tenant": "team-a",
    "environment": "staging",
    "project": "core-net",
    "name": "lab-vnet",
    "subscription_id": "00000000-1111-2222-3333-444444444444",
    "resource_group": "rg-network",
}

gcp_manifest := {
    "provider": "gcp",
    "slug": "private-network",
    "version": "1.0.0",
    "permissions": [
        "compute.networks.create",
        "compute.networks.get",
        "compute.networks.update",
        "compute.networks.delete",
    ],
}

gcp_scope := {
    "tenant": "team-a",
    "environment": "dev",
    "project": "core-net",
    "name": "lab-vpc",
    "project_id": "aiops-sandbox-01",
}

test_allow_distinct_roles_per_template_and_provider if {
    aws_role := iac_role.role with input as {"manifest": aws_manifest, "scope": aws_scope}
    azure_role := iac_role.role with input as {"manifest": azure_manifest, "scope": azure_scope}
    gcp_role := iac_role.role with input as {"manifest": gcp_manifest, "scope": gcp_scope}

    aws_role.role_name == "aiops-team-a-dev-core-net-aws-private-network"
    azure_role.role_name == "aiops-team-a-staging-core-net-azure-private-network"
    gcp_role.role_name == "aiops-team-a-dev-core-net-gcp-private-network"
    aws_role.role_name != azure_role.role_name
    aws_role.role_name != gcp_role.role_name

    iac_role.allow with input as {"manifest": aws_manifest, "scope": aws_scope, "role": aws_role}
    iac_role.allow with input as {"manifest": azure_manifest, "scope": azure_scope, "role": azure_role}
    iac_role.allow with input as {"manifest": gcp_manifest, "scope": gcp_scope, "role": gcp_role}
}

test_deny_wildcard_in_manifest_permissions if {
    bad_manifest := object.union(aws_manifest, {"permissions": ["ec2:CreateVpc", "ec2:*"]})
    not iac_role.role with input as {"manifest": bad_manifest, "scope": aws_scope}
}

test_deny_wildcard_in_role_action_or_resource if {
    generated := iac_role.role with input as {"manifest": aws_manifest, "scope": aws_scope}
    bad_action := json.patch(generated, [{"op": "replace", "path": "/actions/0", "value": "ec2:*"}])
    bad_resource := json.patch(generated, [{"op": "replace", "path": "/resources/0", "value": "arn:aws:ec2:ap-southeast-1:111122223333:vpc/*"}])
    not iac_role.allow with input as {"manifest": aws_manifest, "scope": aws_scope, "role": bad_action}
    not iac_role.allow with input as {"manifest": aws_manifest, "scope": aws_scope, "role": bad_resource}
}

test_deny_cross_template_or_cross_project_role_reuse if {
    generated := iac_role.role with input as {"manifest": aws_manifest, "scope": aws_scope}
    other_scope := object.union(aws_scope, {"project": "other-net"})
    not iac_role.allow with input as {"manifest": aws_manifest, "scope": other_scope, "role": generated}
}

test_deny_production_or_invalid_scope_fields if {
    every patch in [
        {"environment": "production"},
        {"name": "vpc-*"},
        {"account": "123"},
        {"region": "us-gov-west-1"},
    ] {
        not iac_role.role with input as {"manifest": aws_manifest, "scope": object.union(aws_scope, patch)}
    }
}
