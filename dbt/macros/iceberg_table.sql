{#- DuckDB cannot replace an Iceberg table in one statement, nor drop and create one in
    one transaction, and the REST catalog cannot commit a rename together with a table
    write. So the table is built aside and swapped in once that has worked: a build that
    fails leaves the table as it was. Between the drop and the rename, two calls to the
    catalog, the table does not exist. The suffix is `BUILDING` in vend/naming.py. -#}
{% materialization iceberg_table, adapter="duckdb", supported_languages=['sql', 'python'] %}
  {%- set language = model['language'] -%}
  {%- set target_relation = this.incorporate(type='table') -%}
  {%- set existing_relation = load_cached_relation(this) -%}
  {%- set building_relation = api.Relation.create(
        database=this.database, schema=this.schema,
        identifier=this.identifier ~ '__dbt_tmp', type='table') -%}

  {{ run_hooks(pre_hooks, inside_transaction=False) }}

  {#- What a run that was broken off halfway left behind. -#}
  {% if adapter.get_relation(this.database, this.schema, building_relation.identifier) is not none %}
    {% call statement('drop_leftover') -%}
      drop table {{ building_relation }}
    {%- endcall %}
    {{ adapter.commit() }}
  {% endif %}

  {% call statement('main', language=language) -%}
    {{- create_table_as(False, building_relation, compiled_code, language) }}
  {%- endcall %}
  {{ adapter.commit() }}

  {% if existing_relation is not none %}
    {% call statement('drop_existing') -%}
      drop table {{ existing_relation }}
    {%- endcall %}
    {{ adapter.commit() }}
  {% endif %}

  {% call statement('swap_in') -%}
    alter table {{ building_relation }} rename to {{ target_relation.identifier }}
  {%- endcall %}
  {{ adapter.commit() }}

  {{ run_hooks(post_hooks, inside_transaction=False) }}
  {{ return({'relations': [target_relation]}) }}
{% endmaterialization %}
