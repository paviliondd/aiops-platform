package aiops.iac_plan

import rego.v1

default allow := false

# This policy accepts only the three network types in the initial catalog.
network_types := {"aws_vpc", "azurerm_virtual_network", "google_compute_network"}
safe_actions := {["no-op"], ["create"], ["update"]}

allow if {
    input.plan.errored == false
    input.plan.complete == true
    input.plan.applyable == true
    regex.match("^1\\.[0-9]+$", input.plan.format_version)
    is_array(input.plan.resource_changes)
    count(input.plan.resource_changes) > 0
    count(input.plan.resource_changes) <= 20
    every entry in input.plan.resource_changes {
        safe_change(entry)
    }
}

safe_change(entry) if {
    entry.mode == "managed"
    entry.type in network_types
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
