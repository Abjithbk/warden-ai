package warden.remediation

import rego.v1

# Shared test data (mirrors protected.json)
fixtures := {
	"protected_namespaces": ["kube-system", "monitoring", "warden-system"],
	"allowed_namespaces": ["warden-demo"],
	"min_replicas": {"checkoutservice": 2},
	"default_min_replicas": 1,
	"max_replicas": {"checkoutservice": 5},
	"default_max_replicas": 5,
	"max_scale_step": 2,
	"min_confidence": 0.7,
}

restart_in(ns, conf) := {"action": "restart", "namespace": ns, "target": "checkoutservice", "confidence": conf}

scale_to(cur, want) := {
	"action": "scale", "namespace": "warden-demo", "target": "checkoutservice",
	"current_replicas": cur, "desired_replicas": want,
}

test_deny_protected_namespace if {
	not allow with input as restart_in("kube-system", 0.9) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_warden_own_namespace if {
	not allow with input as restart_in("warden-system", 0.9) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_namespace_not_in_allowlist if {
	not allow with input as restart_in("default", 0.9) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_missing_namespace if {
	not allow with input as {"action": "restart", "target": "checkoutservice"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_empty_target if {
	not allow with input as {"action": "restart", "namespace": "warden-demo", "target": ""} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_allow_confident_restart_is_low_risk if {
	d := decision with input as restart_in("warden-demo", 0.9) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "low"
}

test_unconfident_restart_needs_human if {
	d := decision with input as restart_in("warden-demo", 0.5) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "high"
}

test_restart_without_confidence_needs_human if {
	d := decision with input as {"action": "restart", "namespace": "warden-demo", "target": "checkoutservice"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "high"
}

test_deny_scale_below_min if {
	not allow with input as scale_to(2, 1) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_allow_scale_at_min if {
	allow with input as scale_to(3, 2) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_scale_above_max if {
	not allow with input as scale_to(3, 6) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_small_scale_up_is_low_risk if {
	d := decision with input as scale_to(2, 4) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "low"
}

test_big_scale_up_needs_human if {
	d := decision with input as scale_to(2, 5) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "high"
}

test_scale_down_needs_human if {
	d := decision with input as scale_to(4, 3) with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "high"
}

test_rollback_is_always_high_risk if {
	d := decision with input as {"action": "rollback", "namespace": "warden-demo", "target": "checkoutservice"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "high"
}

test_deny_unsupported_action if {
	not allow with input as {"action": "delete_everything", "namespace": "warden-demo", "target": "x"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_escalate_is_allowed_and_low if {
	d := decision with input as {"action": "escalate", "namespace": "warden-demo", "target": "checkoutservice"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "low"
}

test_escalate_in_protected_namespace_is_fine if {
	allow with input as {"action": "escalate", "namespace": "monitoring", "target": "prometheus"} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_scale_missing_desired_replicas if {
	not allow with input as {"action": "scale", "namespace": "warden-demo", "target": "checkoutservice", "current_replicas": 2} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_deny_scale_missing_current_replicas if {
	not allow with input as {"action": "scale", "namespace": "warden-demo", "target": "checkoutservice", "desired_replicas": 3} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}

test_empty_allowlist_denies_everything if {
	not allow with input as restart_in("warden-demo", 0.9) with data.allowed_namespaces as [] with data.protected_namespaces as []
}

test_delete_pod_confident_is_low_risk if {
	d := decision with input as {"action": "delete_pod", "namespace": "warden-demo", "target": "checkoutservice-abc", "confidence": 0.9} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
	d.allow
	d.risk == "low"
}

test_delete_pod_in_protected_namespace_denied if {
	not allow with input as {"action": "delete_pod", "namespace": "warden-system", "target": "opa-x", "confidence": 0.9} with data.protected_namespaces as fixtures.protected_namespaces with data.allowed_namespaces as fixtures.allowed_namespaces with data.min_replicas as fixtures.min_replicas with data.default_min_replicas as fixtures.default_min_replicas with data.max_replicas as fixtures.max_replicas with data.default_max_replicas as fixtures.default_max_replicas with data.max_scale_step as fixtures.max_scale_step with data.min_confidence as fixtures.min_confidence
}
