package aiops.iac_role

import rego.v1

default allow := false

# Only the exact least-privilege role bundle for the template and scope is allowed,
# and only when neither actions nor resources contain any wildcard '*'.
allow if {
    input.role == role
    no_wildcards(input.role)
}

slug(value) if regex.match("^[a-z][a-z0-9-]{1,46}[a-z0-9]$", value)

no_wildcards(doc) if {
    is_array(doc.actions)
    count(doc.actions) > 0
    every action in doc.actions {
        is_string(action)
        not contains(action, "*")
    }
    is_array(doc.resources)
    count(doc.resources) > 0
    every res in doc.resources {
        is_string(res)
        not contains(res, "*")
    }
}

valid_action("aws", action) if {
    not contains(action, "*")
    regex.match("^[a-z0-9]+:[A-Z][A-Za-z0-9]+$", action)
}

valid_action("azure", action) if {
    not contains(action, "*")
    regex.match("^Microsoft\\.[A-Za-z0-9]+(/[A-Za-z0-9]+)+/(read|write|delete|action)$", action)
}

valid_action("gcp", action) if {
    not contains(action, "*")
    regex.match("^[a-z][a-z0-9]+(\\.[A-Za-z0-9]+){2,}$", action)
}

manifest_ok(manifest) if {
    manifest.provider in {"aws", "azure", "gcp"}
    slug(manifest.slug)
    regex.match("^[0-9]+\\.[0-9]+\\.[0-9]+$", manifest.version)
    is_array(manifest.permissions)
    count(manifest.permissions) > 0
    count(manifest.permissions) <= 50
    every action in manifest.permissions {
        valid_action(manifest.provider, action)
    }
}

common_scope_ok(scope) if {
    slug(scope.tenant)
    slug(scope.project)
    slug(scope.name)
    scope.environment in {"dev", "staging"}
}

target_resource("aws", scope) := sprintf(
    "arn:aws:ec2:%s:%s:vpc/%s",
    [scope.region, scope.account, scope.name],
) if {
    common_scope_ok(scope)
    regex.match("^[0-9]{12}$", scope.account)
    regex.match("^[a-z]{2}(-[a-z]+){1,3}-[1-9][0-9]?$", scope.region)
    not startswith(scope.region, "cn-")
    not startswith(scope.region, "us-gov-")
    not contains(scope.region, "-iso")
}

target_resource("azure", scope) := sprintf(
    "/subscriptions/%s/resourceGroups/%s/providers/Microsoft.Network/virtualNetworks/%s",
    [scope.subscription_id, scope.resource_group, scope.name],
) if {
    common_scope_ok(scope)
    regex.match("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", scope.subscription_id)
    slug(scope.resource_group)
}

target_resource("gcp", scope) := sprintf(
    "//compute.googleapis.com/projects/%s/global/networks/%s",
    [scope.project_id, scope.name],
) if {
    common_scope_ok(scope)
    regex.match("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", scope.project_id)
}

policy_document("aws", role_name, manifest, scope, res) := {
    "Version": "2012-10-17",
    "Statement": [{
        "Sid": replace(role_name, "-", ""),
        "Effect": "Allow",
        "Action": manifest.permissions,
        "Resource": [res],
        "Condition": {
            "StringEquals": {
                "aws:ResourceAccount": scope.account,
                "aws:RequestedRegion": scope.region,
            },
        },
    }],
}

policy_document("azure", role_name, manifest, _scope, res) := {
    "roleName": role_name,
    "description": sprintf("Scoped role for %s/%s@%s", [manifest.provider, manifest.slug, manifest.version]),
    "permissions": [{
        "actions": manifest.permissions,
        "notActions": [],
        "dataActions": [],
        "notDataActions": [],
    }],
    "assignableScopes": [res],
}

policy_document("gcp", role_name, manifest, scope, res) := {
    "name": sprintf("projects/%s/roles/%s", [scope.project_id, replace(role_name, "-", "_")]),
    "title": role_name,
    "stage": "GA",
    "includedPermissions": manifest.permissions,
    "resourceScope": res,
}

role := {
    "role_name": role_name,
    "provider": manifest.provider,
    "template": manifest.slug,
    "version": manifest.version,
    "actions": manifest.permissions,
    "resources": [res],
    "policy_document": doc,
} if {
    manifest := input.manifest
    scope := input.scope
    manifest_ok(manifest)
    res := target_resource(manifest.provider, scope)
    not contains(res, "*")
    role_name := sprintf(
        "aiops-%s-%s-%s-%s-%s",
        [scope.tenant, scope.environment, scope.project, manifest.provider, manifest.slug],
    )
    doc := policy_document(manifest.provider, role_name, manifest, scope, res)
}
