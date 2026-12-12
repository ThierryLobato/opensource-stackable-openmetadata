{#- The Iceberg REST catalog cannot commit a rename together with a table write,
    so the stock dbt-duckdb swap (build tmp, rename, rename) is replaced by
    drop + create, each in its own transaction. -#}
{% materialization iceberg_table, adapter="duckdb", supported_languages=['sql', 'python'] %}
  {%- set language = model['language'] -%}
  {%- set target_relation = this.incorporate(type='table') -%}
  {%- set existing_relation = load_cached_relation(this) -%}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}

  {% if existing_relation is not none %}
    {% call statement('drop_existing') -%}
      drop table {{ existing_relation }}
    {%- endcall %}
    {{ adapter.commit() }}
  {% endif %}

  {% call statement('main', language=language) -%}
    {{- create_table_as(False, target_relation, compiled_code, language) }}
  {%- endcall %}
  {{ adapter.commit() }}

  {{ run_hooks(post_hooks, inside_transaction=False) }}
  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
