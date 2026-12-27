package trino_test

import data.trino

platform := {
	"groups": {
		"service-account-svc-sales": ["domain-sales-owner"],
		"service-account-svc-sales-test": ["domain-sales-tester"],
		"anna": ["domain-sales-consumer"],
		"bob": ["domain-sales-consumer", "domain-sales-confidential"],
		"carol": ["domain-finance-consumer"],
	},
	"classifications": {"sales__gold": {"customers": {"id": "internal", "name": "confidential"}}},
	"row_filters": {"sales__gold": {"orders": "store_id"}},
	"broken": {"sales__gold": ["returns__"]},
	"landing_bucket": "landing",
	"synced_at_ns": time.now_ns(),
	"valid_ns": 600000000000,
}

orders(user) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": "GetRowFilters", "resource": {"table": {"catalogName": "lake", "schemaName": "sales__gold", "tableName": "orders"}}},
}

filters(user, groups) := found if {
	found := trino.rowFilters with input as orders(user) with data.platform as object.union(platform, {"groups": {user: groups}})
}

test_consumer_without_row_group_sees_no_rows if filters("anna", ["domain-sales-consumer"]) == {{"expression": "false"}}

test_consumer_sees_rows_of_own_values if {
	groups := ["domain-sales-consumer", "domain-sales-store_id-b", "domain-sales-store_id-a"]
	filters("anna", groups) == {{"expression": "CAST(\"store_id\" AS varchar) IN ('a', 'b')"}}
}

test_row_group_all_lifts_the_filter if count(filters("anna", ["domain-sales-consumer", "domain-sales-store_id-all"])) == 0

test_owner_and_tester_see_all_rows if {
	count(filters("erin", ["domain-sales-owner"])) == 0
	count(filters("service-account-svc-sales-test", ["domain-sales-tester"])) == 0
}

test_tester_of_other_domain_sees_no_rows if filters("service-account-svc-finance-test", ["domain-finance-tester"]) == {{"expression": "false"}}

test_row_value_cannot_break_out_of_the_filter if {
	groups := ["domain-sales-consumer", "domain-sales-store_id-x' OR '1'='1"]
	filters("anna", groups) == {{"expression": "CAST(\"store_id\" AS varchar) IN ('x'' OR ''1''=''1')"}}
}

test_table_without_filter_is_not_filtered if {
	other := object.union(orders("anna"), {"action": {"resource": {"table": {"tableName": "customers"}}}})
	count(trino.rowFilters) == 0 with input as other with data.platform as platform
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

test_tester_sees_everything_in_own_gold if {
	allowed(table("service-account-svc-sales-test", "SelectFromColumns", "sales__gold"))
	not masked(column("service-account-svc-sales-test", "name"))
}

test_tester_reads_no_other_layer_or_domain if {
	not allowed(table("service-account-svc-sales-test", "SelectFromColumns", "sales__silver"))
	not allowed(table("service-account-svc-sales-test", "SelectFromColumns", "finance__gold"))
}

test_tester_cannot_write if not allowed(table("service-account-svc-sales-test", "InsertIntoTable", "sales__gold"))

customer_column(name) := {"column": {"catalogName": "lake", "schemaName": "sales__gold", "tableName": "customers", "columnName": name}}

test_batched_masks_match_single_masks if {
	request := {
		"context": {"identity": {"user": "anna"}},
		"action": {"operation": "GetColumnMask", "filterResources": [customer_column("id"), customer_column("name")]},
	}
	found := trino.batchColumnMasks with input as request with data.platform as platform
	found == {{"index": 1, "viewExpression": {"expression": "NULL"}}}
}

customers_in(schema) := {"table": {"catalogName": "lake", "schemaName": schema, "tableName": "customers"}}

test_batched_filter_keeps_only_allowed_resources if {
	request := {
		"context": {"identity": {"user": "anna"}},
		"action": {"operation": "FilterTables", "filterResources": [customers_in("finance__gold"), customers_in("sales__gold")]},
	}
	found := trino.batch with input as request with data.platform as platform
	found == {1}
}

test_batched_column_filter_answers_per_column if {
	request := {
		"context": {"identity": {"user": "anna"}},
		"action": {"operation": "FilterColumns", "filterResources": [{"table": {"catalogName": "lake", "schemaName": "sales__gold", "tableName": "customers", "columns": ["id", "name", "other"]}}]},
	}
	found := trino.batch with input as request with data.platform as platform
	found == {0, 1, 2}
}

function(user, catalog_name, name) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": "ExecuteFunction", "resource": {"function": {"catalogName": catalog_name, "schemaName": "system", "functionName": name}}},
}

test_built_in_functions_are_open if {
	allowed(function("anna", "system", "lower"))
	allowed({"context": {"identity": {"user": "anna"}}, "action": {"operation": "ExecuteFunction", "resource": {"function": {"functionName": "lower"}}}})
}

test_functions_of_the_lake_are_closed_to_everyone if {
	not allowed(function("anna", "lake", "table_changes"))
	not allowed(function("service-account-svc-sales", "lake", "table_changes"))
}

named(user, operation, schema, name) := object.union(table(user, operation, schema), {"action": {"resource": {"table": {"tableName": name}}}})

test_metadata_tables_are_for_the_owner_only if {
	allowed(named("service-account-svc-sales", "SelectFromColumns", "sales__gold", "orders$files"))
	not allowed(named("anna", "SelectFromColumns", "sales__gold", "orders$files"))
	not allowed(named("bob", "SelectFromColumns", "sales__gold", "orders$partitions"))
	not allowed(named("service-account-svc-sales-test", "SelectFromColumns", "sales__gold", "orders$snapshots"))
}

test_schema_must_be_exactly_domain_and_layer if {
	not allowed(table("anna", "SelectFromColumns", "sales__gold__extra"))
	not allowed(table("service-account-svc-sales", "CreateTable", "sales__gold__extra"))
	not allowed(table("service-account-svc-sales", "CreateTable", "sales__platinum"))
	not allowed(table("service-account-svc-sales", "CreateTable", "sales"))
	masked(object.union(column("service-account-svc-sales", "name"), {"action": {"resource": {"column": {"schemaName": "sales__gold__extra"}}}}))
}

test_information_schema_is_readable_but_lists_only_what_one_may_describe if {
	allowed(table("carol", "SelectFromColumns", "information_schema"))
	not allowed(table("carol", "FilterTables", "sales__gold"))
	allowed(table("anna", "FilterTables", "sales__gold"))
	not allowed(table("anna", "FilterTables", "sales__silver"))
}

system_table(user, operation, schema) := object.union(table(user, operation, schema), {"action": {"resource": {"table": {"catalogName": "system"}}}})

test_system_catalog_opens_only_its_descriptive_schemas if {
	allowed(system_table("anna", "SelectFromColumns", "metadata"))
	allowed(system_table("anna", "SelectFromColumns", "jdbc"))
	not allowed(system_table("anna", "SelectFromColumns", "runtime"))
	not allowed(system_table("mallory", "SelectFromColumns", "metadata"))
}

test_view_needs_ownership_of_its_schema if {
	allowed(table("service-account-svc-sales", "CreateViewWithSelectFromColumns", "sales__gold"))
	not allowed(table("service-account-svc-sales", "CreateViewWithSelectFromColumns", "finance__gold"))
	not allowed(table("anna", "CreateView", "sales__gold"))
}

renamed(user, target) := object.union(table(user, "RenameTable", "sales__gold"), {"action": {"targetResource": {"table": {"catalogName": "lake", "schemaName": target, "tableName": "customers"}}}})

test_table_cannot_be_renamed_into_another_domain if {
	allowed(renamed("service-account-svc-sales", "sales__silver"))
	not allowed(renamed("service-account-svc-sales", "finance__gold"))
}

test_user_without_a_domain_group_reads_nothing if {
	nobody := {"groups": {"gina": ["some-other-group"]}}
	not trino.allow with input as table("gina", "SelectFromColumns", "sales__gold") with data.platform as object.union(platform, nobody)
	not trino.allow with input as table("gina", "FilterTables", "sales__gold") with data.platform as object.union(platform, nobody)
}

unnamed_operations := {"CreateSchema", "DropSchema", "ImpersonateUser", "ExecuteProcedure", "CreateCatalog", "SetSchemaAuthorization", "GrantTablePrivilege", "WriteSystemInformation", "ReadSystemInformation", "KillQueryOwnedBy"}

by_owner(operation) := {
	"context": {"identity": {"user": "service-account-svc-sales"}},
	"action": {"operation": operation, "resource": {"schema": {"catalogName": "lake", "schemaName": "sales__gold"}, "catalog": {"name": "lake"}, "user": {"user": "anna"}}},
}

test_operations_nobody_named_are_refused if {
	every operation in unnamed_operations {
		not allowed(by_owner(operation))
	}
}

stale := object.union(platform, {"synced_at_ns": time.now_ns() - 601000000000})

test_data_that_is_too_old_counts_as_no_data if {
	not trino.allow with input as table("service-account-svc-sales", "SelectFromColumns", "sales__gold") with data.platform as stale
	not trino.allow with input as table("anna", "SelectFromColumns", "sales__gold") with data.platform as stale
	not trino.allow with input as {"context": {"identity": {"user": "anna"}}, "action": {"operation": "ExecuteQuery"}} with data.platform as stale
	trino.columnMask with input as column("bob", "name") with data.platform as stale
	trino.rowFilters == {{"expression": "false"}} with input as orders("bob") with data.platform as object.union(stale, {"groups": {"bob": ["domain-sales-consumer", "domain-sales-store_id-all"]}})
}

test_data_without_a_time_counts_as_no_data if {
	undated := object.remove(platform, ["synced_at_ns"])
	not trino.allow with input as table("anna", "SelectFromColumns", "sales__gold") with data.platform as undated
}

broken_table(user) := object.union(orders(user), {"action": {"resource": {"table": {"tableName": "returns__fct_returns"}}}})

test_product_that_does_not_load_shows_consumers_no_rows if {
	trino.rowFilters == {{"expression": "false"}} with input as broken_table("anna") with data.platform as platform
	count(trino.rowFilters) == 0 with input as broken_table("service-account-svc-sales") with data.platform as platform
}

# ---- the stores beside the lake ----------------------------------------------------

stores := {"warehouse", "clickhouse"}

store_table(store, user, operation, schema) := object.union(
	table(user, operation, schema),
	{"action": {"resource": {"table": {"catalogName": store}}}},
)

decided(request) if trino.allow with input as request with data.platform as platform

test_consumer_reads_gold_in_every_store if {
	every store in stores {
		decided(store_table(store, "anna", "SelectFromColumns", "sales__gold"))
	}
}

test_consumer_of_other_domain_reads_nothing_in_any_store if {
	every store in stores {
		not decided(store_table(store, "carol", "SelectFromColumns", "sales__gold"))
	}
}

test_nobody_writes_a_store_through_trino if {
	every store in stores {
		not decided(store_table(store, "service-account-svc-sales", "CreateTable", "sales__gold"))
		not decided(store_table(store, "service-account-svc-sales", "InsertIntoTable", "sales__gold"))
	}
}

test_confidential_column_is_masked_in_every_store if {
	every store in stores {
		masked := {"context": {"identity": {"user": "anna"}}, "action": {"operation": "GetColumnMask", "resource": {"column": {
			"catalogName": store, "schemaName": "sales__gold",
			"tableName": "customers", "columnName": "name",
		}}}}
		trino.columnMask == {"expression": "NULL"} with input as masked with data.platform as platform
	}
}

test_functions_of_a_catalog_are_closed if {
	every catalog in stores | {"lake", "landing"} {
		not decided({
			"context": {"identity": {"user": "service-account-svc-sales"}},
			"action": {"operation": "ExecuteFunction", "resource": {"function": {"catalogName": catalog, "schemaName": "system", "functionName": "query"}}},
		})
	}
}

# ---- the landing zone ------------------------------------------------------------

landing_table(user, operation, location) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": operation, "resource": {"table": {
		"catalogName": "landing", "schemaName": "sales", "tableName": "stores__stores",
		"properties": {"external_location": location, "format": "PARQUET"},
	}}},
}

test_owner_declares_and_reads_a_table_over_own_landing_folder if {
	decided(landing_table("service-account-svc-sales", "CreateTable", "s3://landing/sales/stores/stores"))
	decided(landing_table("service-account-svc-sales", "SelectFromColumns", ""))
	decided(landing_table("service-account-svc-sales", "DropTable", ""))
}

test_owner_cannot_declare_a_table_over_another_domains_folder if {
	not decided(landing_table("service-account-svc-sales", "CreateTable", "s3://landing/finance/ledger/entries"))
	not decided(landing_table("service-account-svc-sales", "CreateTable", "s3://lake/sales/anything"))
	not decided(landing_table("service-account-svc-sales", "CreateTable", "s3://landing/salesforce/x"))
}

test_consumers_and_other_domains_do_not_reach_landing if {
	not decided(landing_table("anna", "SelectFromColumns", ""))
	not decided(landing_table("carol", "SelectFromColumns", ""))
	not decided(landing_table("anna", "CreateTable", "s3://landing/sales/stores/stores"))
}

test_nothing_is_written_through_a_landing_table if not decided(landing_table("service-account-svc-sales", "InsertIntoTable", ""))

# ---- a batch answers as the single requests do -----------------------------------

people := {"service-account-svc-sales", "service-account-svc-sales-test", "anna", "bob", "carol", "mallory"}

listed_tables := [{"table": {"catalogName": catalog, "schemaName": schema, "tableName": "customers"}} |
	some catalog in ["lake", "warehouse", "clickhouse", "landing", "system"]
	some schema in ["sales__gold", "sales__silver", "finance__gold", "sales__gold__extra", "sales", "metadata", "information_schema"]
]

listed_schemas := [{"schema": object.remove(listed.table, ["tableName"])} | some listed in listed_tables]

# information_schema is listed for anyone, with or without a group; its rows are what is filtered.
data_tables := [listed | some listed in listed_tables; listed.table.schemaName != "information_schema"]

data_schemas := [listed | some listed in listed_schemas; listed.schema.schemaName != "information_schema"]

listed_catalogs := [{"catalog": {"name": name}} | some name in ["lake", "warehouse", "clickhouse", "landing", "system", "other"]]

listed_columns := [{"column": {"catalogName": catalog, "schemaName": schema, "tableName": "customers", "columnName": name}} |
	some catalog in ["lake", "warehouse", "clickhouse", "landing"]
	some schema in ["sales__gold", "sales__silver", "finance__gold", "sales__gold__extra"]
	some name in ["id", "name", "_dlt_id"]
]

together(user, operation, resources) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": operation, "filterResources": resources},
}

alone(user, operation, resource) := {
	"context": {"identity": {"user": user}},
	"action": {"operation": operation, "resource": resource},
}

batched(user, operation, resources, known) := found if {
	found := trino.batch with input as together(user, operation, resources) with data.platform as known
}

one_by_one(user, operation, resources, known) := {index |
	some index, resource in resources
	trino.allow with input as alone(user, operation, resource) with data.platform as known
}

masks_batched(user, columns, known) := found if {
	found := trino.batchColumnMasks with input as together(user, "GetColumnMask", columns) with data.platform as known
}

masks_one_by_one(user, columns, known) := {{"index": index, "viewExpression": mask} |
	some index, resource in columns
	mask := trino.columnMask with input as alone(user, "GetColumnMask", resource) with data.platform as known
}

test_batch_allows_exactly_what_single_requests_allow if {
	filtered := {"FilterTables": listed_tables, "FilterSchemas": listed_schemas, "FilterCatalogs": listed_catalogs}
	every user in people {
		every operation, resources in filtered {
			batched(user, operation, resources, platform) == one_by_one(user, operation, resources, platform)
		}
	}
	some_tables := batched("anna", "FilterTables", listed_tables, platform)
	count(some_tables) > 0
	count(some_tables) < count(listed_tables)
}

test_batch_of_columns_allows_exactly_what_single_requests_allow if {
	names := ["id", "name", "_dlt_id"]
	every user in people {
		every listed in listed_tables {
			asked := [{"table": object.union(listed.table, {"columns": names})}]
			each := [{"table": object.union(listed.table, {"columns": [name]})} | some name in names]
			batched(user, "FilterColumns", asked, platform) == one_by_one(user, "FilterColumns", each, platform)
		}
	}
}

test_batch_masks_exactly_what_single_requests_mask if {
	every user in people {
		masks_batched(user, listed_columns, platform) == masks_one_by_one(user, listed_columns, platform)
	}
	some_masks := masks_batched("anna", listed_columns, platform)
	count(some_masks) > 0
	count(some_masks) < count(listed_columns)
}

test_batch_on_data_that_is_too_old_allows_nothing if {
	filtered := {"FilterTables": data_tables, "FilterSchemas": data_schemas, "FilterCatalogs": listed_catalogs}
	every user in people {
		every operation, resources in filtered {
			count(batched(user, operation, resources, stale)) == 0
		}
		count(batched(user, "FilterColumns", columns_of("sales__gold", ["id", "name"]), stale)) == 0
	}
}

test_batch_on_data_that_is_too_old_masks_as_single_requests_do if {
	every user in people {
		masks_batched(user, listed_columns, stale) == masks_one_by_one(user, listed_columns, stale)
	}

	# The owner and the holder of the group lose what their groups gave.
	every user in {"service-account-svc-sales", "bob"} {
		masks_batched(user, [customer_column("id"), customer_column("name"), customer_column("_dlt_id")], stale) == {
			{"index": 1, "viewExpression": {"expression": "NULL"}},
			{"index": 2, "viewExpression": {"expression": "NULL"}},
		}
	}
}

test_batch_without_resources_allows_and_masks_nothing if {
	every operation in {"FilterTables", "FilterSchemas", "FilterCatalogs", "FilterColumns"} {
		unasked := {"context": {"identity": {"user": "service-account-svc-sales"}}, "action": {"operation": operation}}
		count(trino.batch) == 0 with input as unasked with data.platform as platform
		count(batched("service-account-svc-sales", operation, [], platform)) == 0
	}
	unasked := {"context": {"identity": {"user": "anna"}}, "action": {"operation": "GetColumnMask"}}
	count(trino.batchColumnMasks) == 0 with input as unasked with data.platform as platform
	count(masks_batched("anna", [], platform)) == 0
}

columns_of(schema, columns) := [{"table": {"catalogName": "lake", "schemaName": schema, "tableName": "customers", "columns": columns}}]

test_batch_of_columns_is_empty_where_the_table_may_not_be_described if {
	count(batched("carol", "FilterColumns", columns_of("sales__gold", ["id", "name"]), platform)) == 0
	count(batched("anna", "FilterColumns", columns_of("sales__silver", ["id", "name"]), platform)) == 0
	count(batched("anna", "FilterColumns", columns_of("sales__gold", []), platform)) == 0
	without_columns := [{"table": {"catalogName": "lake", "schemaName": "sales__gold", "tableName": "customers"}}]
	count(batched("anna", "FilterColumns", without_columns, platform)) == 0
}

test_unknown_user_gets_nothing_from_a_batch if {
	filtered := {"FilterTables": data_tables, "FilterSchemas": data_schemas, "FilterCatalogs": listed_catalogs}
	every operation, resources in filtered {
		count(batched("mallory", operation, resources, platform)) == 0
	}
	masks_batched("mallory", [customer_column("id"), customer_column("name"), customer_column("_dlt_id")], platform) == {
		{"index": 1, "viewExpression": {"expression": "NULL"}},
		{"index": 2, "viewExpression": {"expression": "NULL"}},
	}
}

test_batch_masks_nothing_for_owner_and_tester if {
	every user in {"service-account-svc-sales", "service-account-svc-sales-test"} {
		count(masks_batched(user, [customer_column("id"), customer_column("name"), customer_column("_dlt_id")], platform)) == 0
	}
}

test_batch_masks_a_confidential_column_in_every_store if {
	every store in stores {
		columns := [{"column": {"catalogName": store, "schemaName": "sales__gold", "tableName": "customers", "columnName": name}} | some name in ["id", "name"]]
		masks_batched("anna", columns, platform) == {{"index": 1, "viewExpression": {"expression": "NULL"}}}
		count(masks_batched("bob", columns, platform)) == 0
	}
}
