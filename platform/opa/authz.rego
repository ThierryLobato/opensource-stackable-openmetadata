# Who may talk to the policy engine itself.
package system.authz

default allow := false

# Trino asks for decisions. Asking changes nothing.
allow if {
	input.method == "POST"
	array.slice(input.path, 0, 3) == ["v1", "data", "trino"]
}

allow if input.path == ["health"]

# Everything else, such as loading who is in which group, needs the sync's token.
allow if {
	token := opa.runtime().env.OPA_ADMIN_TOKEN
	token != ""
	input.identity == token
}
