CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'dataset_category') THEN
        CREATE TYPE dataset_category AS ENUM ('observed', 'nowcast', 'forecast', 'reanalysis', 'static');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'dataset_data_type') THEN
        CREATE TYPE dataset_data_type AS ENUM ('raster', 'vector', 'timeseries');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'dataset_access_type') THEN
        CREATE TYPE dataset_access_type AS ENUM ('public', 'key_required', 'restricted');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'variable_priority') THEN
        CREATE TYPE variable_priority AS ENUM ('high', 'medium', 'low');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'asset_type') THEN
        CREATE TYPE asset_type AS ENUM ('raster_cog', 'vector_table', 'api_endpoint');
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS datasets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    provider text NOT NULL,
    category dataset_category NOT NULL,
    data_type dataset_data_type NOT NULL,
    format text NOT NULL,
    license text NOT NULL,
    is_free boolean NOT NULL DEFAULT true,
    access_type dataset_access_type NOT NULL DEFAULT 'public',
    base_url text,
    notes text,
    bbox geometry(Polygon, 4326),
    min_time timestamptz,
    max_time timestamptz,
    time_step_seconds integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS dataset_variables (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id uuid NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    variable_key text NOT NULL,
    display_name text NOT NULL,
    units text NOT NULL,
    priority variable_priority NOT NULL DEFAULT 'medium',
    min_value double precision,
    max_value double precision,
    style_default jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dataset_variables_unique
    ON dataset_variables (dataset_id, variable_key);

CREATE TABLE IF NOT EXISTS dataset_assets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_id uuid NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    variable_key text NOT NULL,
    asset_type asset_type NOT NULL,
    time timestamptz,
    uri text NOT NULL,
    checksum text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_dataset_assets_lookup
    ON dataset_assets (dataset_id, variable_key, time DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_dataset_assets_unique
    ON dataset_assets (dataset_id, variable_key, time, uri);

CREATE TABLE IF NOT EXISTS admin_boundaries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    level integer NOT NULL,
    name text NOT NULL,
    geom geometry(MultiPolygon, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS analytics_cache (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    cache_key text NOT NULL UNIQUE,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz
);
