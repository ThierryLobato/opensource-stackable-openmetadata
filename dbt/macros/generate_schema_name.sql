{#- Models live in models/<domain>/<product>/<layer>/ and land in the schema
    <domain>__<layer>, so access can be granted per domain and per layer. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if node.resource_type == 'model' and node.fqn | length >= 5 -%}
        {{ node.fqn[1] }}__{{ node.fqn[3] }}
    {%- elif custom_schema_name -%}
        {{ custom_schema_name | trim }}
    {%- else -%}
        {{ target.schema }}
    {%- endif -%}
{%- endmacro %}
