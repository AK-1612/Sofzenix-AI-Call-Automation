-- ==============================================================================
-- SOFZENIX PLATFORM - FLYWAY SCHEMA MIGRATION V3
-- Extends AI Call Automation from Excel with:
--   - Campaigns (time windows, rate limits, retry policy, AI script)
--   - Lead enrichment (email, company, remarks, DND opt-out, attempt_count, next_call_at)
--   - AI Call Summaries (requirement, budget, timeline, follow-up/appointment dates, recording_ref)
--   - Scheduled Follow-ups & Retries
--   - DND / Opt-Out Registry
-- ==============================================================================

CREATE TABLE campaigns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    name VARCHAR(200) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'DRAFT',
    start_time VARCHAR(5) NOT NULL DEFAULT '09:00',
    end_time VARCHAR(5) NOT NULL DEFAULT '19:00',
    calls_per_hour INT NOT NULL DEFAULT 30,
    max_attempts INT NOT NULL DEFAULT 3,
    retry_delay_minutes INT NOT NULL DEFAULT 60,
    delay_between_calls_seconds INT NOT NULL DEFAULT 10,
    ai_agent_script TEXT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_campaign_status CHECK (status IN ('DRAFT', 'RUNNING', 'PAUSED', 'COMPLETED'))
);

CREATE INDEX idx_campaigns_org_status ON campaigns(organization_id, status);

ALTER TABLE leads
    ADD COLUMN campaign_id UUID NULL REFERENCES campaigns(id) ON DELETE SET NULL,
    ADD COLUMN email VARCHAR(255) NULL,
    ADD COLUMN company VARCHAR(255) NULL,
    ADD COLUMN remarks TEXT NULL,
    ADD COLUMN is_dnd BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN attempt_count INT NOT NULL DEFAULT 0,
    ADD COLUMN next_call_at TIMESTAMP WITH TIME ZONE NULL,
    ADD COLUMN sales_status VARCHAR(120) NULL;

ALTER TABLE leads DROP CONSTRAINT IF EXISTS chk_lead_call_status;
ALTER TABLE leads ADD CONSTRAINT chk_lead_call_status CHECK (call_status IN (
    'NOT_CALLED', 'CALLING', 'CONNECTED', 'NO_ANSWER', 'BUSY', 'FAILED',
    'INTERESTED', 'NOT_INTERESTED', 'FOLLOW_UP', 'APPOINTMENT', 'CONVERTED',
    'NO_RESPONSE', 'DND_SKIPPED'
));

CREATE INDEX idx_leads_campaign_next_call ON leads(campaign_id, next_call_at) WHERE deleted_at IS NULL AND is_dnd = FALSE;

ALTER TABLE call_results
    ADD COLUMN campaign_id UUID NULL REFERENCES campaigns(id) ON DELETE SET NULL,
    ADD COLUMN attempt_number INT NOT NULL DEFAULT 1,
    ADD COLUMN call_date DATE NULL,
    ADD COLUMN call_time TIME NULL,
    ADD COLUMN ai_summary TEXT NULL,
    ADD COLUMN requirement TEXT NULL,
    ADD COLUMN extracted_budget VARCHAR(100) NULL,
    ADD COLUMN timeline VARCHAR(120) NULL,
    ADD COLUMN follow_up_at TIMESTAMP WITH TIME ZONE NULL,
    ADD COLUMN appointment_at TIMESTAMP WITH TIME ZONE NULL,
    ADD COLUMN sales_status VARCHAR(120) NULL,
    ADD COLUMN recording_ref VARCHAR(500) NULL;

ALTER TABLE call_results DROP CONSTRAINT IF EXISTS chk_call_result_status;
ALTER TABLE call_results ADD CONSTRAINT chk_call_result_status CHECK (call_status IN (
    'NOT_CALLED', 'CALLING', 'CONNECTED', 'NO_ANSWER', 'BUSY', 'FAILED',
    'INTERESTED', 'NOT_INTERESTED', 'FOLLOW_UP', 'APPOINTMENT', 'CONVERTED',
    'NO_RESPONSE', 'DND_SKIPPED'
));

CREATE TABLE scheduled_followups (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    lead_id UUID NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    campaign_id UUID NULL REFERENCES campaigns(id) ON DELETE SET NULL,
    scheduled_for TIMESTAMP WITH TIME ZONE NOT NULL,
    reason TEXT NOT NULL,
    kind VARCHAR(20) NOT NULL DEFAULT 'follow_up',
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_followup_kind CHECK (kind IN ('follow_up', 'retry')),
    CONSTRAINT chk_followup_status CHECK (status IN ('pending', 'completed', 'cancelled'))
);

CREATE INDEX idx_followups_due ON scheduled_followups(status, scheduled_for) WHERE status = 'pending';

CREATE TABLE dnd_registry (
    organization_id UUID NOT NULL,
    mobile VARCHAR(20) NOT NULL,
    reason TEXT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    PRIMARY KEY (organization_id, mobile)
);
