-- OpenOntology L2 storage engine (PostgreSQL 16) -- v4 Code-First Production Architecture.
--
-- 5 pure ontology tables (registry, objects, links, action runs, overlay)
-- plus the physical write gate, with native PostgreSQL 16:
--   * JSONB document storage (properties_json, security_tags_json, patch_json,
--     spec_json, params_json, read_versions_json, object_diff_json)
--   * Declarative LIST partitioning on ontology_objects (by object_type)
--   * Declarative RANGE time partitioning on ontology_action_runs (by executed_at)
--   * Inherited PL/pgSQL BEFORE write-gate triggers, cross-partition run_id
--     uniqueness guard, and append-only action_runs DELETE protection.

-- ---------------------------------------------------------------------------
-- 0. Physical write gate
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_write_gate (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    is_open INTEGER NOT NULL DEFAULT 0 CHECK (is_open IN (0, 1))
);

INSERT INTO ontology_write_gate (id, is_open)
VALUES (1, 0)
ON CONFLICT (id) DO NOTHING;

-- ---------------------------------------------------------------------------
-- 1. Declarative registry (object types, object properties, functions, actions)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_registry (
    kind       TEXT  NOT NULL,
    name       TEXT  NOT NULL,
    spec_json  JSONB NOT NULL,
    updated_at TEXT  NOT NULL,
    PRIMARY KEY (kind, name)
);

-- ---------------------------------------------------------------------------
-- 2. Objects (JSONB + PARTITION BY LIST (object_type))
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_objects (
    object_type        TEXT    NOT NULL,
    object_id          TEXT    NOT NULL,
    title              TEXT,
    properties_json    JSONB   NOT NULL,
    version            INTEGER NOT NULL DEFAULT 1,
    security_tags_json JSONB   NOT NULL DEFAULT '[]'::jsonb,
    content_hash       TEXT    NOT NULL,
    updated_at         TEXT    NOT NULL,
    PRIMARY KEY (object_type, object_id)
) PARTITION BY LIST (object_type);

CREATE INDEX IF NOT EXISTS idx_objects_type ON ontology_objects (object_type);
CREATE INDEX IF NOT EXISTS idx_objects_hash ON ontology_objects (content_hash);

-- ---------------------------------------------------------------------------
-- 3. Links
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_links (
    link_type   TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id   TEXT NOT NULL,
    PRIMARY KEY (link_type, source_type, source_id, target_type, target_id)
);

CREATE INDEX IF NOT EXISTS idx_links_source
    ON ontology_links (link_type, source_type, source_id);
CREATE INDEX IF NOT EXISTS idx_links_target
    ON ontology_links (link_type, target_type, target_id);

-- ---------------------------------------------------------------------------
-- 4. Action runs (append-only audit ledger, JSONB + PARTITION BY RANGE (executed_at))
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_action_runs (
    run_id             TEXT  NOT NULL,
    action_type        TEXT  NOT NULL,
    actor_id           TEXT  NOT NULL,
    actor_role         TEXT  NOT NULL,
    params_json        JSONB NOT NULL,
    status             TEXT  NOT NULL
                       CHECK (status IN ('COMMITTED', 'REVERTED', 'REJECTED')),
    read_versions_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    object_diff_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
    approved_by        TEXT,
    reverted_by_run_id TEXT,
    executed_at        TEXT  NOT NULL,
    error_code         TEXT,
    error_message      TEXT,
    PRIMARY KEY (executed_at, run_id)
) PARTITION BY RANGE (executed_at);

CREATE INDEX IF NOT EXISTS idx_runs_run_id ON ontology_action_runs (run_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON ontology_action_runs (status);
CREATE INDEX IF NOT EXISTS idx_runs_action ON ontology_action_runs (action_type);

-- ---------------------------------------------------------------------------
-- 5. Ontology overlay (field-level ownership patches over source-backed rows)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ontology_overlay (
    object_type TEXT  NOT NULL,
    object_id   TEXT  NOT NULL,
    patch_json  JSONB NOT NULL,
    updated_at  TEXT  NOT NULL,
    PRIMARY KEY (object_type, object_id)
);

-- ---------------------------------------------------------------------------
-- 6. Physical PL/pgSQL governance triggers (automatically inherited by partitions)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION _oo_enforce_write_gate()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    gate_open INTEGER;
BEGIN
    EXECUTE format('SELECT is_open FROM %I.ontology_write_gate WHERE id = 1', TG_TABLE_SCHEMA)
        INTO gate_open;
    IF gate_open IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'GOVERNANCE_VIOLATION: direct % on % is blocked (write gate closed)',
            TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'P0001';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION _oo_enforce_action_run_write()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
DECLARE
    gate_open INTEGER;
    dup_exists BOOLEAN;
BEGIN
    EXECUTE format('SELECT is_open FROM %I.ontology_write_gate WHERE id = 1', TG_TABLE_SCHEMA)
        INTO gate_open;
    IF gate_open IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'GOVERNANCE_VIOLATION: direct % on % is blocked (write gate closed)',
            TG_OP, TG_TABLE_NAME
            USING ERRCODE = 'P0001';
    END IF;
    IF TG_OP = 'INSERT' THEN
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.ontology_action_runs WHERE run_id = $1)', TG_TABLE_SCHEMA)
            INTO dup_exists USING NEW.run_id;
        IF dup_exists THEN
            RAISE EXCEPTION 'duplicate key value violates unique constraint "ontology_action_runs_run_id_key": %',
                NEW.run_id
                USING ERRCODE = '23505';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION _oo_forbid_action_runs_delete()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'GOVERNANCE_VIOLATION: ontology_action_runs is append-only; DELETE is forbidden'
        USING ERRCODE = 'P0001';
END;
$$;

CREATE OR REPLACE TRIGGER trg_objects_guard
BEFORE INSERT OR UPDATE OR DELETE ON ontology_objects
FOR EACH ROW EXECUTE FUNCTION _oo_enforce_write_gate();

CREATE OR REPLACE TRIGGER trg_links_guard
BEFORE INSERT OR UPDATE OR DELETE ON ontology_links
FOR EACH ROW EXECUTE FUNCTION _oo_enforce_write_gate();

CREATE OR REPLACE TRIGGER trg_overlay_guard
BEFORE INSERT OR UPDATE OR DELETE ON ontology_overlay
FOR EACH ROW EXECUTE FUNCTION _oo_enforce_write_gate();

CREATE OR REPLACE TRIGGER trg_registry_guard
BEFORE INSERT OR UPDATE OR DELETE ON ontology_registry
FOR EACH ROW EXECUTE FUNCTION _oo_enforce_write_gate();

CREATE OR REPLACE TRIGGER trg_action_runs_guard_write
BEFORE INSERT OR UPDATE ON ontology_action_runs
FOR EACH ROW EXECUTE FUNCTION _oo_enforce_action_run_write();

CREATE OR REPLACE TRIGGER trg_action_runs_guard_delete
BEFORE DELETE ON ontology_action_runs
FOR EACH ROW EXECUTE FUNCTION _oo_forbid_action_runs_delete();
