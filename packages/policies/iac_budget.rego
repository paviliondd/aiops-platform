package aiops.iac_budget

import rego.v1

default allow := false

valid_cents(value) if {
    is_number(value)
    value == floor(value)
    value >= 0
    value <= 100000000000
}

allow if {
    valid_cents(input.estimated_cents)
    valid_cents(input.budget_cents)
    input.estimated_cents <= input.budget_cents
}
