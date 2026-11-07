package aiops.authz_test

import rego.v1

import data.aiops.authz

k8s(action, env) := {"domain": "k8s", "environment": env, "action": action}

restart(ns) := {"type": "rollout_restart", "kind": "Deployment", "namespace": ns, "name": "web"}

# ---------------- cho phep (hanh dong hop le)
test_allow_restart_staging if authz.allow with input as k8s(restart("shop"), "staging")

test_allow_restart_production if authz.allow with input as k8s(restart("shop"), "production")

test_allow_scale_up_production if authz.allow with input as k8s({"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 3}, "production")

test_allow_scale_zero_in_dev if authz.allow with input as k8s({"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 0}, "dev")

test_allow_patch if authz.allow with input as k8s({"type": "patch_resource", "kind": "StatefulSet", "namespace": "db", "name": "pg"}, "staging")

test_allow_terraform_plan_in_production if authz.allow with input as {"domain": "terraform", "environment": "production", "action": {"type": "plan"}}

test_allow_terraform_destroy_in_dev if authz.allow with input as {"domain": "terraform", "environment": "dev", "action": {"type": "destroy"}}

# ---------------- tu choi: action ngoai allowlist
test_deny_unknown_action if {
	d := authz.decision with input as k8s({"type": "delete_namespace", "kind": "Namespace", "namespace": "shop", "name": "x"}, "dev")
	not d.allow
	"action_not_allowed" in d.reasons
}

test_deny_exec_action if {
	d := authz.decision with input as k8s({"type": "exec", "kind": "Deployment", "namespace": "shop", "name": "web"}, "dev")
	not d.allow
	"action_not_allowed" in d.reasons
}

# ---------------- tu choi: namespace / PV / secret
test_deny_namespace_kind if {
	d := authz.decision with input as k8s({"type": "rollout_restart", "kind": "Namespace", "namespace": "shop", "name": "x"}, "dev")
	not d.allow
	"forbidden_resource_kind" in d.reasons
}

test_deny_persistent_volume_kind if {
	d := authz.decision with input as k8s({"type": "patch_resource", "kind": "PersistentVolume", "namespace": "shop", "name": "pv1"}, "dev")
	not d.allow
	"forbidden_resource_kind" in d.reasons
}

test_deny_secret_kind if {
	d := authz.decision with input as k8s({"type": "patch_resource", "kind": "Secret", "namespace": "shop", "name": "s"}, "dev")
	not d.allow
	"forbidden_resource_kind" in d.reasons
}

test_deny_read_secret_action if {
	d := authz.decision with input as k8s({"type": "read_secret", "kind": "Deployment", "namespace": "shop", "name": "web"}, "dev")
	not d.allow
	"secret_access_forbidden" in d.reasons
}

test_deny_kind_not_in_allowlist if {
	d := authz.decision with input as k8s({"type": "rollout_restart", "kind": "Pod", "namespace": "shop", "name": "p"}, "dev")
	not d.allow
	"resource_kind_not_allowed" in d.reasons
}

test_deny_kube_system if {
	d := authz.decision with input as k8s(restart("kube-system"), "staging")
	not d.allow
	"protected_namespace" in d.reasons
}

test_deny_kube_public if {
	d := authz.decision with input as k8s(restart("kube-public"), "dev")
	not d.allow
	"protected_namespace" in d.reasons
}

# ---------------- tu choi: production
test_deny_scale_zero_in_production if {
	d := authz.decision with input as k8s({"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 0}, "production")
	not d.allow
	"scale_to_zero_in_production" in d.reasons
}

test_deny_scale_zero_in_production_case_insensitive if {
	d := authz.decision with input as k8s({"type": "scale", "kind": "Deployment", "namespace": "shop", "name": "web", "replicas": 0}, "Production")
	not d.allow
	"scale_to_zero_in_production" in d.reasons
}

test_deny_terraform_destroy_in_production if {
	d := authz.decision with input as {"domain": "terraform", "environment": "production", "action": {"type": "destroy"}}
	not d.allow
	"terraform_destroy_in_production" in d.reasons
}

test_deny_terraform_unknown_action if {
	d := authz.decision with input as {"domain": "terraform", "environment": "dev", "action": {"type": "import"}}
	not d.allow
	"terraform_action_not_allowed" in d.reasons
}

# ---------------- mac dinh tu choi
test_deny_unknown_domain if {
	d := authz.decision with input as {"domain": "shell", "environment": "dev", "action": {"type": "rollout_restart"}}
	not d.allow
	"unknown_domain" in d.reasons
}

test_deny_unknown_environment if {
	d := authz.decision with input as k8s(restart("shop"), "prod-eu")
	not d.allow
	"unknown_environment" in d.reasons
}

test_deny_missing_environment if {
	d := authz.decision with input as {"domain": "k8s", "action": restart("shop")}
	not d.allow
	"unknown_environment" in d.reasons
}

test_deny_missing_kind if {
	d := authz.decision with input as k8s({"type": "scale", "namespace": "shop", "name": "web", "replicas": 2}, "dev")
	not d.allow
	"resource_kind_not_allowed" in d.reasons
}

test_deny_missing_namespace if {
	d := authz.decision with input as k8s({"type": "rollout_restart", "kind": "Deployment", "name": "web"}, "dev")
	not d.allow
	"missing_namespace" in d.reasons
}

test_deny_missing_domain if {
	d := authz.decision with input as {"environment": "dev", "action": restart("shop")}
	not d.allow
	"unknown_domain" in d.reasons
}

test_deny_terraform_missing_action_type if {
	d := authz.decision with input as {"domain": "terraform", "environment": "dev", "action": {}}
	not d.allow
}

test_deny_non_string_environment if {
	d := authz.decision with input as k8s(restart("shop"), 5)
	not d.allow
}

test_deny_empty_input if {
	d := authz.decision with input as {}
	not d.allow
}

test_deny_missing_action if {
	d := authz.decision with input as {"domain": "k8s", "environment": "dev"}
	not d.allow
	"missing_action" in d.reasons
}

test_multiple_reasons_are_reported if {
	d := authz.decision with input as k8s({"type": "scale", "kind": "Deployment", "namespace": "kube-system", "name": "x", "replicas": 0}, "production")
	count(d.reasons) == 2
}
