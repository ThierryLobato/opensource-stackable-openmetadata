{#- Trino reads tables, not files: a landing folder becomes a table in the catalog `landing`,
    with the columns and the folder that sources.yml names. It is declared again on every
    run, so a column added there is read from the next run on. Dropping the declaration
    leaves the files where they are. -#}
{% macro landing_table(source_name, table_name) -%}
  landing.{{ source(source_name, table_name).include(database=false) }}
{%- endmacro %}

{% macro declare_landing_table(source_name, table_name) %}
  {%- if execute -%}
    {%- set relation = landing_table(source_name, table_name) | trim -%}
    {%- set declared = graph.sources.values()
        | selectattr('source_name', 'equalto', source_name)
        | selectattr('name', 'equalto', table_name) | first -%}
    {%- set columns = [] -%}
    {%- for column in declared.columns.values() -%}
      {%- do columns.append(adapter.quote(column.name) ~ ' ' ~ column.data_type) -%}
    {%- endfor -%}
    {%- do run_query('CREATE SCHEMA IF NOT EXISTS landing.' ~ adapter.quote(declared.schema)) -%}
    {%- do run_query('DROP TABLE IF EXISTS ' ~ relation) -%}
    {%- do run_query(
        'CREATE TABLE ' ~ relation ~ ' (' ~ columns | join(', ') ~ ") WITH (external_location = '"
        ~ declared.meta.location ~ "', format = 'PARQUET')"
    ) -%}
  {%- endif -%}
  SELECT 1
{% endmacro %}
