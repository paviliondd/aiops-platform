package aiops.authz

import rego.v1

# Chinh sach mac dinh TU CHOI. Truy van: POST /v1/data/aiops/authz/decision
#
# Dau vao (input):
#   domain       : "k8s" | "terraform"
#   environment  : "dev" | "staging" | "production"
#   action       : { type, kind, namespace, name, replicas, ... }   (k8s)
#                  { type: "plan" | "apply" | "destroy" }           (terraform)
#
# Dau ra: { "allow": bool, "reasons": [ma ly do tu choi...] }
#
# LUU Y VIET LUAT: khong dung `not <bieu thuc co the undefined> in <tap>` vi khi truong thieu,
# bieu thuc undefined va luat bi bo qua (=> vo tinh cho qua). Luon dinh nghia dieu kien HOP LE
# duoi dang luat duong (vd. env_known) roi `not env_known`.

known_domains := {"k8s", "terraform"}

known_environments := {"dev", "staging", "production"}

allowed_k8s_actions := {"patch_resource", "rollout_restart", "scale", "rollout_undo"}

allowed_workload_kinds := {"Deployment", "StatefulSet", "DaemonSet"}

# Khong bao gio duoc dung toi, du hanh dong hop le ve cu phap
forbidden_resource_kinds := {
	"Namespace", "PersistentVolume", "PersistentVolumeClaim", "Secret", "Node",
	"ClusterRole", "ClusterRoleBinding", "Role", "RoleBinding", "ServiceAccount",
}

protected_namespaces := {"kube-system", "kube-public", "kube-node-lease"}

allowed_terraform_actions := {"plan", "apply", "destroy"}

default allow := false

allow if count(deny) == 0

# ---------------------------------------------------------------- dieu kien hop le (luat duong)
domain_known if input.domain in known_domains

env_known if lower(input.environment) in known_environments

is_production if lower(input.environment) == "production"

has_action_type if input.action.type

k8s_action_ok if input.action.type in allowed_k8s_actions

kind_ok if input.action.kind in allowed_workload_kinds

kind_forbidden if input.action.kind in forbidden_resource_kinds

terraform_action_ok if input.action.type in allowed_terraform_actions

is_k8s if input.domain == "k8s"

is_terraform if input.domain == "terraform"

# ---------------------------------------------------------------- chung
deny contains "unknown_domain" if not domain_known

deny contains "unknown_environment" if not env_known

deny contains "missing_action" if not has_action_type

# ---------------------------------------------------------------- K8s
deny contains "action_not_allowed" if {
	is_k8s
	has_action_type
	not k8s_action_ok
}

deny contains "forbidden_resource_kind" if {
	is_k8s
	kind_forbidden
}

deny contains "resource_kind_not_allowed" if {
	is_k8s
	not kind_ok
	not kind_forbidden
}

deny contains "missing_namespace" if {
	is_k8s
	not input.action.namespace
}

deny contains "protected_namespace" if {
	is_k8s
	input.action.namespace in protected_namespaces
}

deny contains "secret_access_forbidden" if {
	is_k8s
	input.action.type in {"read_secret", "get_secret", "list_secrets"}
}

deny contains "scale_to_zero_in_production" if {
	is_k8s
	input.action.type == "scale"
	input.action.replicas == 0
	is_production
}

# ---------------------------------------------------------------- Terraform
deny contains "terraform_action_not_allowed" if {
	is_terraform
	has_action_type
	not terraform_action_ok
}

deny contains "terraform_destroy_in_production" if {
	is_terraform
	input.action.type == "destroy"
	is_production
}

# ---------------------------------------------------------------- dau ra
reasons := sort([r | some r in deny])

decision := {"allow": allow, "reasons": reasons}
