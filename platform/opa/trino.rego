# What a Trino user may do, decided from the groups the identity provider puts them in.
#
# data.platform.groups            user name -> group names, loaded by the access sync
# data.platform.classifications   schema -> table -> column -> classification, from the contracts
#
# Without that data nobody is in any group, so everything is refused.
package trino

import data.platform

default allow := false

user := input.context.identity.user

groups := object.get(platform, ["groups", user], [])

operation := input.action.operation

resource := input.action.resource

catalog := "lake"

masked_classifications := {"confidential", "restricted"}

# ---- who is what -----------------------------------------------------------------

domain_of(schema) := split(schema, "__")[0]

layer_of(schema) := split(schema, "__")[1]

owns(schema) if sprintf("domain-%s-owner", [domain_of(schema)]) in groups

reads_gold(schema) if {
	layer_of(schema) == "gold"
	sprintf("domain-%s-consumer", [domain_of(schema)]) in groups
}

reads_gold(schema) if {
	layer_of(schema) == "gold"
	"platform-reader-gold" in groups
}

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
	operation in {"ExecuteQuery", "FilterCatalogs", "ExecuteFunction", "FilterFunctions", "SetSystemSessionProperty"}
}

allow if {
	count(groups) > 0
	operation in {"AccessCatalog", "ShowSchemas", "SetCatalogSessionProperty"}
	object.get(resource, ["catalog", "name"], object.get(resource, ["catalogSessionProperty", "catalogName"], "")) == catalog
}

allow if {
	operation in {"FilterSchemas", "ShowTables", "ShowFunctions"}
	resource.schema.catalogName == catalog
	can_describe(resource.schema.schemaName)
}

allow if {
	operation in {"FilterTables", "ShowColumns", "FilterColumns", "ShowCreateTable"}
	resource.table.catalogName == catalog
	can_describe(resource.table.schemaName)
}

allow if {
	operation == "SelectFromColumns"
	resource.table.catalogName == catalog
	can_read(resource.table.schemaName)
}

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
	resource.table.catalogName == catalog
	owns(resource.table.schemaName)
	target_is_own
}

target_is_own if not input.action.targetResource

target_is_own if {
	input.action.targetResource.table.catalogName == catalog
	owns(input.action.targetResource.table.schemaName)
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
	column.catalogName == catalog
	contains(column.schemaName, "__")
	not owns(column.schemaName)
	not "platform-reader-gold" in groups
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
