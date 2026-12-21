-- The warehouse: where products on Postgres live. Run as the superuser, in the database
-- `warehouse`, on every start; safe to run again.
-- psql variables: bucket, trino_password, catalog_password.

CREATE EXTENSION IF NOT EXISTS pg_parquet;

-- The role that owns the database gives every domain its role and schemas, and nothing else:
-- it may create roles, and manage only the ones it created.
ALTER ROLE warehouse CREATEROLE;
ALTER DATABASE warehouse SET landing.bucket = :'bucket';

SELECT format('CREATE ROLE %I NOLOGIN', name)
FROM (VALUES ('landing_loader')) AS wanted (name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name)\gexec
SELECT format('CREATE ROLE %I LOGIN', name)
FROM (VALUES ('trino_reader'), ('catalog_reader')) AS wanted (name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name)\gexec
ALTER ROLE trino_reader PASSWORD :'trino_password';
ALTER ROLE catalog_reader PASSWORD :'catalog_password';
GRANT CONNECT ON DATABASE warehouse TO trino_reader, catalog_reader;

-- Only the loader reads object storage, and only through the function below.
GRANT parquet_object_store_read TO landing_loader;
-- The owner of the database hands the loader a schema per domain to load into.
GRANT landing_loader TO warehouse WITH ADMIN OPTION;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS landing AUTHORIZATION landing_loader;
-- Each domain's role is let in by the access sync; nobody else has business here.
REVOKE USAGE ON SCHEMA landing FROM PUBLIC;

-- Copies every Parquet file of one landing folder into <domain>__landing.<product>__<resource>
-- and returns the number of rows. The domain is taken from the role that logged in, so a
-- domain cannot name another domain's folder. The table takes every column any file has; a
-- file that lacks one leaves it empty.
CREATE OR REPLACE FUNCTION landing.load(product text, resource text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    domain text := substring(session_user FROM '^domain_(.+)$');
    target_schema text;
    target_table text;
    folder text;
    definition text;
    file record;
    present text;
    loaded bigint;
BEGIN
    IF domain IS NULL THEN
        RAISE EXCEPTION 'only the role of a domain loads landing data, not %', session_user;
    END IF;
    IF product !~ '^[a-z][a-z0-9_]*$' OR resource !~ '^[a-z][a-z0-9_]*$' THEN
        RAISE EXCEPTION 'product and resource are lowercase snake_case names';
    END IF;
    target_schema := domain || '__landing';
    target_table := product || '__' || resource;
    folder := format(
        's3://%s/%s/%s/%s/', current_setting('landing.bucket'), domain, product, resource
    );

    CREATE TEMPORARY TABLE landed_columns ON COMMIT DROP AS
    SELECT
        files.uri,
        described.name,
        CASE
            WHEN described.logical_type = 'DECIMAL'
                THEN format('numeric(%s, %s)', described."precision", described.scale)
            WHEN described.logical_type = 'STRING' THEN 'text'
            WHEN described.logical_type = 'DATE' THEN 'date'
            WHEN described.logical_type = 'TIMESTAMP' THEN 'timestamptz'
            WHEN described.logical_type = 'TIME' THEN 'time'
            WHEN described.type_name = 'BOOLEAN' THEN 'boolean'
            WHEN described.type_name = 'INT32' THEN 'integer'
            WHEN described.type_name = 'INT64' THEN 'bigint'
            WHEN described.type_name = 'FLOAT' THEN 'real'
            WHEN described.type_name = 'DOUBLE' THEN 'double precision'
            WHEN described.type_name = 'INT96' THEN 'timestamp'
            ELSE 'bytea'
        END AS type
    FROM parquet.list(folder || '*.parquet') AS files
    CROSS JOIN LATERAL parquet.schema(files.uri) AS described
    WHERE described.num_children IS NULL;

    IF NOT EXISTS (SELECT FROM landed_columns) THEN
        RAISE EXCEPTION 'no Parquet files in %', folder;
    END IF;

    -- A column keeps the type of the newest file that has it.
    SELECT string_agg(format('%I %s', name, type), ', ' ORDER BY name) INTO definition
    FROM (
        SELECT DISTINCT ON (name) name, type FROM landed_columns ORDER BY name, uri DESC
    ) AS newest;

    EXECUTE format('DROP TABLE IF EXISTS %I.%I', target_schema, target_table);
    EXECUTE format(
        'CREATE TABLE %I.%I (%s, _source_file text)', target_schema, target_table, definition
    );
    FOR file IN SELECT DISTINCT uri FROM landed_columns ORDER BY uri LOOP
        SELECT string_agg(format('%I', name), ', ') INTO present
        FROM landed_columns WHERE uri = file.uri;
        EXECUTE format(
            'ALTER TABLE %I.%I ALTER COLUMN _source_file SET DEFAULT %L',
            target_schema, target_table, file.uri
        );
        EXECUTE format(
            'COPY %I.%I (%s) FROM %L WITH (format parquet, match_by ''name'')',
            target_schema, target_table, present, file.uri
        );
    END LOOP;
    EXECUTE format(
        'ALTER TABLE %I.%I ALTER COLUMN _source_file DROP DEFAULT', target_schema, target_table
    );
    EXECUTE format(
        'GRANT SELECT ON %I.%I TO %I', target_schema, target_table, session_user
    );
    EXECUTE format('SELECT count(*) FROM %I.%I', target_schema, target_table) INTO loaded;
    DROP TABLE landed_columns;
    RETURN loaded;
END;
$$;
ALTER FUNCTION landing.load(text, text) OWNER TO landing_loader;
REVOKE ALL ON FUNCTION landing.load(text, text) FROM PUBLIC;
