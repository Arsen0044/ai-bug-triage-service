-- AI Bug Triage Service — PostgreSQL 16 + pgvector schema (Section 2.4, Table 2.2)

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Incidents table: stores normalized Sentry events, LLM decisions, and 1536-dim embeddings
CREATE TABLE IF NOT EXISTS incidents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sentry_issue_id VARCHAR(128) NOT NULL UNIQUE,
    project_slug VARCHAR(128) NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    stack_trace TEXT NOT NULL,
    stack_frames JSONB NOT NULL DEFAULT '[]'::jsonb,
    environment VARCHAR(64) NOT NULL DEFAULT 'production',
    release VARCHAR(128),
    n_users INTEGER NOT NULL DEFAULT 1,
    category VARCHAR(32),
    severity VARCHAR(16),
    severity_score DOUBLE PRECISION,
    priority_score DOUBLE PRECISION,
    confidence DOUBLE PRECISION,
    hybrid_similarity DOUBLE PRECISION,
    root_cause_summary TEXT,
    suggested_component VARCHAR(255),
    recommended_actions JSONB,
    embedding VECTOR(1536),
    status VARCHAR(32) NOT NULL DEFAULT 'Ingested',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents (status);
CREATE INDEX IF NOT EXISTS idx_incidents_project_slug ON incidents (project_slug);
CREATE INDEX IF NOT EXISTS idx_incidents_created_at ON incidents (created_at DESC);
-- HNSW index for fast cosine distance (<=>) nearest-neighbor search
CREATE INDEX IF NOT EXISTS idx_incidents_embedding_hnsw
    ON incidents USING hnsw (embedding vector_cosine_ops);

-- 2. Task mappings table: links Sentry incidents to Asana tasks
CREATE TABLE IF NOT EXISTS task_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    asana_task_gid VARCHAR(128) NOT NULL,
    assignee_email VARCHAR(255) NOT NULL,
    sync_status VARCHAR(32) NOT NULL DEFAULT 'synced',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_task_mappings_incident_id ON task_mappings (incident_id);
CREATE INDEX IF NOT EXISTS idx_task_mappings_asana_gid ON task_mappings (asana_task_gid);

-- 3. Routing rules table: configurable ownership, backups, and confidence thresholds (Table 2.4)
CREATE TABLE IF NOT EXISTS routing_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_slug VARCHAR(128) NOT NULL,
    component_pattern TEXT NOT NULL,
    default_assignee VARCHAR(255) NOT NULL,
    backup_assignee VARCHAR(255) NOT NULL,
    confidence_threshold DOUBLE PRECISION NOT NULL DEFAULT 0.80,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (project_slug, component_pattern)
);

-- Seed routing rules from Table 2.4 of the thesis
INSERT INTO routing_rules (project_slug, component_pattern, default_assignee, backup_assignee, confidence_threshold, is_active)
VALUES
    ('billing-core', 'payments/*, stripe/*', 'o.koval@company.com', 'd.melnyk@company.com', 0.85, TRUE),
    ('auth-service', 'oauth/*, jwt/*', 'i.shevchuk@company.com', 'o.koval@company.com', 0.90, TRUE),
    ('web-frontend', 'src/checkout/*', 'a.bondar@company.com', 'm.tkach@company.com', 0.75, TRUE),
    ('analytics-etl', 'pipelines/sync/*', 'd.melnyk@company.com', 'i.shevchuk@company.com', 0.80, TRUE)
ON CONFLICT (project_slug, component_pattern) DO NOTHING;
