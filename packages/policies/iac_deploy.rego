package aiops.iac_deploy

import rego.v1

default allow := false

# Checklist 5.4: Block terraform destroy in production, over-budget plans, and public resources.
allow if {
    input.environment in {"dev", "staging", "production"}
    is_number(input.estimated_cents)
    is_number(input.budget_cents)
    input.estimated_cents > 0
    input.estimated_cents <= input.budget_cents
    is_array(input.resource_changes)
    count(input.resource_changes) > 0
    count(input.resource_changes) <= 50
    not has_production_destroy
    not has_public_exposure
}

has_production_destroy if {
    input.environment == "production"
    some rc in input.resource_changes
    "delete" in rc.actions
}

has_public_exposure if {
    some rc in input.resource_changes
    after := object.get(rc, "after", {})
    public_attribute(rc.type, after)
}

public_attribute(_type, after) if {
    object.get(after, "publicly_accessible", false) == true
}

public_attribute(_type, after) if {
    object.get(after, "associate_public_ip_address", false) == true
}

public_attribute(_type, after) if {
    object.get(after, "map_public_ip_on_launch", false) == true
}

public_attribute(_type, after) if {
    some rule in object.get(after, "ingress", [])
    "0.0.0.0/0" in object.get(rule, "cidr_blocks", [])
}

public_attribute("google_compute_firewall", after) if {
    object.get(after, "direction", "INGRESS") == "INGRESS"
    count(object.get(after, "allow", [])) > 0
    "0.0.0.0/0" in object.get(after, "source_ranges", [])
}
