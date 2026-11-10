package aiops.iac_budget_test

import rego.v1
import data.aiops.iac_budget.allow

test_allow_at_budget if allow with input as {"estimated_cents": 150, "budget_cents": 150}

test_deny_over_budget if not allow with input as {"estimated_cents": 151, "budget_cents": 150}

test_deny_invalid_estimate if {
    every estimate in [null, -1, 1.5, "150"] {
        not allow with input as {"estimated_cents": estimate, "budget_cents": 150}
    }
}

test_deny_missing_budget if not allow with input as {"estimated_cents": 0}
