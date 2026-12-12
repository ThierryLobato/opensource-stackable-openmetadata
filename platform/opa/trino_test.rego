package trino_test

import data.trino

platform := {
	"groups": {
		"service-account-svc-sales": ["domain-sales-owner"],
		"anna": ["domain-sales-consumer"],
		"bob": ["domain-sales-consumer", "domain-sales-confidential"],
		"carol": ["domain-finance-consumer"],
	},
	"classifications": {"sales__gold": {"customers": {"id": "internal", "name": "confidential"}}},
}

table(user, operation, schema) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": operation, "resource": {"table": {"catalogName": "lake", "schemaName": schema, "tableName": "customers"}}},
}

column(user, name) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": "GetColumnMask", "resource": {"column": {"catalogName": "lake", "schemaName": "sales__gold", "tableName": "customers", "columnName": name}}},
}

allowed(input_) if trino.allow with input as input_ with data.platform as platform

masked(input_) if trino.columnMask with input as input_ with data.platform as platform

test_owner_writes_own_domain if allowed(table("service-account-svc-sales", "InsertIntoTable", "sales__silver"))

test_owner_cannot_write_other_domain if not allowed(table("service-account-svc-sales", "CreateTable", "finance__gold"))

test_consumer_reads_gold if allowed(table("anna", "SelectFromColumns", "sales__gold"))

test_consumer_cannot_read_silver if not allowed(table("anna", "SelectFromColumns", "sales__silver"))

test_consumer_cannot_write if not allowed(table("anna", "DeleteFromTable", "sales__gold"))

test_consumer_of_other_domain_reads_nothing if not allowed(table("carol", "SelectFromColumns", "sales__gold"))

test_unknown_user_does_nothing if not allowed({"context": {"identity": {"user": "mallory"}}, "action": {"operation": "ExecuteQuery"}})

test_confidential_masked_for_consumer if masked(column("anna", "name"))

test_confidential_visible_with_group if not masked(column("bob", "name"))

test_internal_visible_for_consumer if not masked(column("anna", "id"))

test_uncontracted_column_masked_for_consumer if masked(column("bob", "_dlt_id"))

test_owner_sees_everything if not masked(column("service-account-svc-sales", "name"))
