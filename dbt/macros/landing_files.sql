{#- ClickHouse reads the Parquet files of a landing folder with the key in the named
    collection of the product's domain, which sources.yml names as the schema. The
    collection's address ends at the domain's part of the landing zone, so the file name
    starts after the bucket and the domain. No key is in the SQL or in dbt's artifacts. -#}
{% macro landing_files(source_name, table_name) -%}
  {%- set landed = source(source_name, table_name) -%}
  {%- set folder = (landed.identifier | string).split('/')[4:] | join('/') -%}
  s3({{ landed.schema }}, filename = '{{ folder }}/*.parquet', format = 'Parquet')
{%- endmacro %}
