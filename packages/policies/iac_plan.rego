package aiops.iac_plan

import rego.v1

default allow := false

# Each catalog resource is bound to its registry provider.
network_providers := {
    "aws_vpc": "registry.terraform.io/hashicorp/aws",
    "aws_default_security_group": "registry.terraform.io/hashicorp/aws",
    "aws_flow_log": "registry.terraform.io/hashicorp/aws",
    "aws_instance": "registry.terraform.io/hashicorp/aws",
    "aws_db_instance": "registry.terraform.io/hashicorp/aws",
    "azurerm_virtual_network": "registry.terraform.io/hashicorp/azurerm",
    "azurerm_linux_virtual_machine": "registry.terraform.io/hashicorp/azurerm",
    "azurerm_postgresql_flexible_server": "registry.terraform.io/hashicorp/azurerm",
    "google_compute_network": "registry.terraform.io/hashicorp/google",
    "google_compute_firewall": "registry.terraform.io/hashicorp/google",
    "google_compute_instance": "registry.terraform.io/hashicorp/google",
    "google_sql_database_instance": "registry.terraform.io/hashicorp/google",
}
safe_actions := {["no-op"], ["create"], ["update"]}

allow if {
    input.plan.errored == false
    input.plan.complete == true
    input.plan.applyable == true
    regex.match("^1\\.[0-9]+$", input.plan.format_version)
    safe_configuration(input.plan.configuration.root_module)
    is_array(input.plan.resource_changes)
    count(input.plan.resource_changes) > 0
    count(input.plan.resource_changes) <= 20
    every entry in input.plan.resource_changes {
        safe_change(entry)
    }
}

safe_configuration(root) if {
    object.get(root, "module_calls", {}) == {}
    is_array(root.resources)
    count(root.resources) > 0
    every resource in root.resources {
        resource.mode == "managed"
        input.plan.configuration.provider_config[resource.provider_config_key].full_name == network_providers[resource.type]
        object.get(resource, "provisioners", []) == []
    }
}

safe_change(entry) if {
    entry.mode == "managed"
    entry.provider_name == network_providers[entry.type]
    not entry.module_address
    not entry.previous_address
    not entry.deposed
    not entry.change.importing
    entry.change.actions in safe_actions
    is_object(entry.change.after)
    private_network(entry.type, entry.change.after, entry.change.after_unknown)
}

private_cidr(cidr) if {
    some private in {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"}
    parts := split(cidr, "/")
    count(parts) == 2
    prefix := to_number(parts[1])
    prefix >= 16
    prefix <= 28
    net.cidr_contains(private, cidr)
}

private_network("aws_vpc", values, unknown) if {
    object.get(unknown, "cidr_block", false) == false
    private_cidr(values.cidr_block)
}

private_network("azurerm_virtual_network", values, unknown) if {
    object.get(unknown, "address_space", false) == false
    count(values.address_space) == 1
    private_cidr(values.address_space[0])
}

private_network("google_compute_network", values, unknown) if {
    object.get(unknown, "auto_create_subnetworks", false) == false
    values.auto_create_subnetworks == false
}

private_network("aws_default_security_group", values, unknown) if {
    object.get(unknown, "ingress", false) == false
    object.get(unknown, "egress", false) == false
    object.get(values, "ingress", []) == []
    object.get(values, "egress", []) == []
}

private_network("aws_flow_log", values, unknown) if {
    object.get(unknown, "traffic_type", false) == false
    object.get(unknown, "log_destination_type", false) == false
    values.traffic_type == "ALL"
    values.log_destination_type == "s3"
}

private_network("google_compute_firewall", values, unknown) if {
    object.get(unknown, "direction", false) == false
    values.direction == "INGRESS"
    object.get(values, "allow", []) == []
    count(object.get(values, "deny", [])) > 0
}

private_network("aws_instance", values, unknown) if {
    object.get(unknown, "associate_public_ip_address", false) == false
    values.associate_public_ip_address == false
}

private_network("aws_db_instance", values, unknown) if {
    object.get(unknown, "publicly_accessible", false) == false
    values.publicly_accessible == false
    values.storage_encrypted == true
}

private_network("azurerm_linux_virtual_machine", values, unknown) if {
    object.get(unknown, "disable_password_authentication", false) == false
    values.disable_password_authentication == true
}

private_network("azurerm_postgresql_flexible_server", values, unknown) if {
    object.get(unknown, "public_network_access_enabled", false) == false
    values.public_network_access_enabled == false
}

private_network("google_compute_instance", values, _unknown) if {
    every nic in object.get(values, "network_interface", []) {
        object.get(nic, "access_config", []) == []
    }
}

private_network("google_sql_database_instance", values, _unknown) if {
    every setting in object.get(values, "settings", []) {
        every ip_cfg in object.get(setting, "ip_configuration", []) {
            object.get(ip_cfg, "ipv4_enabled", false) == false
        }
    }
}
