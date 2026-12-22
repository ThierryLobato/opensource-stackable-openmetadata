# What a Trino user may do, decided from the groups the identity provider puts them in.
#
# data.platform.groups            user name -> group names, loaded by the access sync
# data.platform.classifications   schema -> table -> column -> classification, from the contracts
# data.platform.row_filters       schema -> table -> column rows are filtered on, from the contracts
# data.platform.broken            schema -> table prefixes of products whose definition does not load
# data.platform.landing_bucket    the bucket the landing zone is in
# data.platform.synced_at_ns      when the access sync wrote this data
# data.platform.valid_ns          how long the data counts after that
#
# Without that data, or once it is too old, nobody is in any group, so everything is refused:
# an access sync that has stopped must not leave yesterday's rights standing.
package trino

import data.platform

default allow := false

user := input.context.identity.user

default groups := []

groups := object.get(platform, ["groups", user], []) if fresh

fresh if time.now_ns() - object.get(platform, "synced_at_ns", 0) < object.get(platform, "valid_ns", 0)

operation := input.action.operation

resource := input.action.resource

# The lake holds the products that write Iceberg; domains write there. The warehouse holds
# the products on Postgres and `clickhouse` those on ClickHouse, which people read here and
# domains write in the engine itself. The rules for reading, masking and filtering are the
# same for all three.
lake := "lake"

governed := {lake, "warehouse", "clickhouse"}

# The landing zone as tables, for the products on Trino to build bronze from.
landing := "landing"

masked_classifications := {"confidential", "restricted"}

# ---- who is what -----------------------------------------------------------------

# A schema belongs to a domain only if it is exactly <domain>__<layer>.
layers := {"bronze", "silver", "gold"}

parts(schema) := found if {
	found := split(schema, "__")
	count(found) == 2
	found[1] in layers
}

domain_of(schema) := parts(schema)[0]

layer_of(schema) := parts(schema)[1]

owns(schema) if sprintf("domain-%s-owner", [domain_of(schema)]) in groups

reads_gold(schema) if {
	layer_of(schema) == "gold"
	sprintf("domain-%s-consumer", [domain_of(schema)]) in groups
}

# The identity a domain's contract tests run as. It has to see what the contract
# describes, so nothing is masked or filtered for it, in its own domain only.
tests(schema) if {
	layer_of(schema) == "gold"
	sprintf("domain-%s-tester", [domain_of(schema)]) in groups
}

reads_gold(schema) if tests(schema)

can_read(schema) if owns(schema)

can_read(schema) if reads_gold(schema)

# The catalog's own description of what exists; its rows are filtered by the rules below.
can_read("information_schema")

can_describe(schema) if can_read(schema)

can_describe(schema) if {
	contains(schema, "__")
	"platform-reader-metadata" in groups
}

# ---- operations ------------------------------------------------------------------

allow if {
	count(groups) > 0
	operation in {"ExecuteQuery", "FilterCatalogs", "SetSystemSessionProperty"}
}

# Functions of a catalog read tables on their own: table_changes returns a table's rows
# without its column masks and row filters, and the query function of the warehouse and of
# ClickHouse passes SQL straight to the server. Nobody needs them, so only functions from elsewhere, the built-in
# ones, are open.
allow if {
	count(groups) > 0
	operation in {"ExecuteFunction", "FilterFunctions"}
	not object.get(resource, ["function", "catalogName"], "") in (governed | {landing})
}

allow if {
	count(groups) > 0
	operation in {"AccessCatalog", "ShowSchemas", "SetCatalogSessionProperty"}
	object.get(resource, ["catalog", "name"], object.get(resource, ["catalogSessionProperty", "catalogName"], "")) in governed
}

allow if {
	operation in {"FilterSchemas", "ShowTables", "ShowFunctions"}
	resource.schema.catalogName in governed
	can_describe(resource.schema.schemaName)
}

allow if {
	operation in {"FilterTables", "ShowColumns", "FilterColumns", "ShowCreateTable"}
	resource.table.catalogName in governed
	can_describe(resource.table.schemaName)
}

allow if {
	operation == "SelectFromColumns"
	resource.table.catalogName in governed
	can_read(resource.table.schemaName)
	not describes_storage(resource.table)
}

# Iceberg's metadata tables, such as "orders$files" and "orders$partitions", tell how many
# rows a table holds and between which values, whatever the reader may see of the table.
allow if {
	operation == "SelectFromColumns"
	resource.table.catalogName in governed
	owns(resource.table.schemaName)
}

describes_storage(table) if contains(table.tableName, "$")

# Clients such as dbt look up comments and properties in the system catalog. Only its
# descriptive schemas are open, and only to identities that are in some group.
system_schemas := {"metadata", "jdbc"}

allow if {
	count(groups) > 0
	operation in {"AccessCatalog", "ShowSchemas"}
	resource.catalog.name == "system"
}

allow if {
	count(groups) > 0
	operation in {"FilterSchemas", "ShowTables"}
	resource.schema.catalogName == "system"
	resource.schema.schemaName in system_schemas
}

allow if {
	count(groups) > 0
	operation in {"FilterTables", "ShowColumns", "FilterColumns", "SelectFromColumns"}
	resource.table.catalogName == "system"
	resource.table.schemaName in system_schemas
}

write_operations := {
	"CreateTable", "DropTable", "RenameTable", "InsertIntoTable", "DeleteFromTable", "TruncateTable",
	"UpdateTableColumns", "AddColumn", "DropColumn", "AlterColumn", "RenameColumn",
	"SetTableProperties", "SetTableComment", "SetColumnComment", "ExecuteTableProcedure",
	"CreateView", "DropView", "RenameView", "CreateViewWithSelectFromColumns",
}

allow if {
	operation in write_operations
	resource.table.catalogName == lake
	owns(resource.table.schemaName)
	target_is_own
}

target_is_own if not input.action.targetResource

target_is_own if {
	input.action.targetResource.table.catalogName == lake
	owns(input.action.targetResource.table.schemaName)
}

# ---- the landing zone ------------------------------------------------------------

# A product on Trino declares a table over its own landing folder and reads it. Only the
# owners of a domain do so, in the schema named after the domain, and only over a folder
# in that domain's part of the landing zone. Nothing can be written through such a table:
# the catalog itself is read-only.
owns_landing(schema) if sprintf("domain-%s-owner", [schema]) in groups

allow if {
	count(groups) > 0
	operation in {"AccessCatalog", "ShowSchemas"}
	resource.catalog.name == landing
}

allow if {
	operation in {"CreateSchema", "FilterSchemas", "ShowTables"}
	resource.schema.catalogName == landing
	owns_landing(resource.schema.schemaName)
}

allow if {
	operation in {"DropTable", "FilterTables", "ShowColumns", "FilterColumns", "SelectFromColumns"}
	resource.table.catalogName == landing
	owns_landing(resource.table.schemaName)
}

allow if {
	operation == "CreateTable"
	resource.table.catalogName == landing
	owns_landing(resource.table.schemaName)
	startswith(
		resource.table.properties.external_location,
		sprintf("s3://%s/%s/", [platform.landing_bucket, resource.table.schemaName]),
	)
}

# Everyone sees and stops only their own queries.
allow if {
	operation in {"ViewQueryOwnedBy", "FilterViewQueryOwnedBy", "KillQueryOwnedBy"}
	resource.user.user == user
}

# ---- column masks ----------------------------------------------------------------

# A consumer sees a column only if the contract offers it: unclassified columns are not
# part of the contract, and confidential or restricted ones need the matching group.
columnMask := {"expression": "NULL"} if {
	column := resource.column
	column.catalogName in governed
	contains(column.schemaName, "__")
	not owns(column.schemaName)
	not tests(column.schemaName)
	not offered(column)
}

classification(column) := object.get(
	platform,
	["classifications", column.schemaName, column.tableName, column.columnName],
	"",
)

offered(column) if classification(column) in {"public", "internal"}

offered(column) if {
	classification(column) in masked_classifications
	sprintf("domain-%s-%s", [domain_of(column.schemaName), classification(column)]) in groups
}

# ---- batched requests ------------------------------------------------------------

# Trino may ask about many resources at once; Stackable configures it to. Each answer is
# the rule above, applied per resource.
batch contains index if {
	operation != "FilterColumns"
	some index, one in input.action.filterResources
	allow with input.action.resource as one
}

# Columns come as one table with a list of names; the answer counts the names.
batch contains index if {
	operation == "FilterColumns"
	table := input.action.filterResources[0].table
	some index, name in table.columns
	one := {"table": object.union(object.remove(table, ["columns"]), {"columnName": name})}
	allow with input.action.resource as one
}

batchColumnMasks contains {"index": index, "viewExpression": mask} if {
	some index, one in input.action.filterResources
	mask := columnMask with input.action.resource as one
}

# ---- row filters -----------------------------------------------------------------

# Where a contract names a filter column, a consumer sees the rows whose value they hold a
# group for: domain-<domain>-<column>-<value>. The value "all" lifts the filter; without
# any such group there are no rows.
rowFilters contains {"expression": expression} if {
	table := resource.table
	table.catalogName in governed
	filter_column := platform.row_filters[table.schemaName][table.tableName]
	not owns(table.schemaName)
	not tests(table.schemaName)
	prefix := sprintf("domain-%s-%s-", [domain_of(table.schemaName), filter_column])
	values := {trim_prefix(group, prefix) | some group in groups; startswith(group, prefix)}
	not "all" in values
	expression := row_expression(filter_column, values)
}

# A product whose definition does not load has no row filter above. Its rows are for the
# owner only until it loads again.
rowFilters contains {"expression": "false"} if {
	table := resource.table
	table.catalogName in governed
	not owns(table.schemaName)
	some prefix in object.get(platform, ["broken", table.schemaName], [])
	startswith(table.tableName, prefix)
}

row_expression(_, values) := "false" if count(values) == 0

row_expression(filter_column, values) := expression if {
	count(values) > 0
	quoted := sort([sprintf("'%s'", [replace(value, "'", "''")]) | some value in values])
	expression := sprintf("CAST(\"%s\" AS varchar) IN (%s)", [filter_column, concat(", ", quoted)])
}
