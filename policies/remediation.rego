package warden.remediation

import rego.v1

# Default decision: deny unless explicitly allowed
default allow := false

# Default risk: high unless explicitly marked low
default risk := "high"

# --- Action classes -------------------------------------------------
# mutating actions change the cluster; notify actions only hand off to a human
mutating_actions := {"restart", "scale", "rollback", "delete_pod"}

notify_actions := {"escalate", "no_action"}

is_mutating if input.action in mutating_actions

# --- Tunables (read from protected.json, safe fallbacks if missing) --
default min_replicas_map := {}

min_replicas_map := data.min_replicas

default fallback_min := 1

fallback_min := data.default_min_replicas

default max_replicas_map := {}

max_replicas_map := data.max_replicas

default fallback_max := 5

fallback_max := data.default_max_replicas

default max_scale_step := 2

max_scale_step := data.max_scale_step

default min_confidence := 0.7

min_confidence := data.min_confidence

min_replicas_for(target) := object.get(min_replicas_map, target, fallback_min)

max_replicas_for(target) := object.get(max_replicas_map, target, fallback_max)

# --- Deny rules -------------------------------------------------

# Every request needs action, namespace and target (empty counts as missing)
missing(field) if not input[field]

missing(field) if input[field] == ""

deny contains msg if {
	some field in ["action", "namespace", "target"]
	missing(field)
	msg := sprintf("missing required field '%s'", [field])
}

# Deny any action type we don't explicitly recognize
deny contains msg if {
	input.action
	not input.action in (mutating_actions | notify_actions)
	msg := sprintf("unsupported action '%v'", [input.action])
}

# Deny any cluster-changing action in a protected namespace
deny contains msg if {
	is_mutating
	input.namespace in data.protected_namespaces
	msg := sprintf("namespace '%s' is protected", [input.namespace])
}

# Deny any cluster-changing action outside the allowlist (fails closed if list missing)
deny contains msg if {
	is_mutating
	input.namespace
	not input.namespace in data.allowed_namespaces
	msg := sprintf("namespace '%s' is not in the allowed namespaces", [input.namespace])
}

# Deny scale-down actions that would drop below the configured minimum
deny contains msg if {
	input.action == "scale"
	target_min := min_replicas_for(input.target)
	input.desired_replicas < target_min
	msg := sprintf("desired_replicas %d below min_replicas %d for '%s'", [input.desired_replicas, target_min, input.target])
}

# Deny scale-up above the hard ceiling
deny contains msg if {
	input.action == "scale"
	target_max := max_replicas_for(input.target)
	input.desired_replicas > target_max
	msg := sprintf("desired_replicas %d above max_replicas %d for '%s'", [input.desired_replicas, target_max, input.target])
}

# Deny scale requests missing required replica fields
deny contains msg if {
	input.action == "scale"
	not input.current_replicas
	msg := "scale action missing required field 'current_replicas'"
}

deny contains msg if {
	input.action == "scale"
	not input.desired_replicas
	msg := "scale action missing required field 'desired_replicas'"
}

# --- Allow logic --------------------------------------------------

allow if {
	count(deny) == 0
}

# --- Risk classification -----------------------------------------

confident if input.confidence >= min_confidence

# Restarts (rollout or single pod) are low risk when allowed AND the agent is confident
risk := "low" if {
	allow
	input.action in {"restart", "delete_pod"}
	confident
}

# Small scale-ups are low risk; scale-downs and big jumps need a human
risk := "low" if {
	allow
	input.action == "scale"
	input.desired_replicas >= input.current_replicas
	input.desired_replicas - input.current_replicas <= max_scale_step
}

# Handing off to a human changes nothing in the cluster
risk := "low" if {
	allow
	input.action in notify_actions
}

# Rollbacks are treated as high risk regardless (always require approval)
risk := "high" if {
	input.action == "rollback"
}

# --- Final decision object exposed to the caller -------------------

decision := {
	"allow": allow,
	"risk": risk,
	"reasons": deny,
}
