-- STEP 2: the tables. Safe to run again.
-- No account, no password, no IC number, no name, no chat messages. E-mail addresses are kept only as a keyed
-- fingerprint (HMAC). A chat is known by a random reference until the customer verifies an order.

-- one-time codes that prove the person can read the e-mail address on the order
CREATE TABLE IF NOT EXISTS challenges (
    id              text PRIMARY KEY,
    email_hash      text NOT NULL,
    order_id        text,                                -- empty when the details did not match an order
    code_hash       text NOT NULL,
    tries           int NOT NULL DEFAULT 0,
    used            boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS challenges_by_email ON challenges (email_hash, created_at);

-- the exact wording a person saw, saved once per version
CREATE TABLE IF NOT EXISTS notices (
    version         text PRIMARY KEY,
    body            text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- proof that the notice was shown at the first chat and a choice was made
CREATE TABLE IF NOT EXISTS acknowledgements (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_ref     text NOT NULL,                       -- random, one per chat
    email_hash      text,                                -- filled in after the order is verified
    order_id        text,
    notice_version  text NOT NULL REFERENCES notices(version),
    language        text NOT NULL CHECK (language IN ('en', 'ms')),
    recorded_at     timestamptz NOT NULL DEFAULT now()
);

-- consent records (Regulations 2013, reg 3: recorded, maintained, and the business must be able to prove it)
CREATE TABLE IF NOT EXISTS consents (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_ref     text NOT NULL,
    email_hash      text,
    order_id        text,
    purpose         text NOT NULL CHECK (purpose = 'ai_chat'),
    notice_version  text NOT NULL REFERENCES notices(version),
    language        text NOT NULL CHECK (language IN ('en', 'ms')),
    given_at        timestamptz NOT NULL DEFAULT now(),
    withdrawn_at    timestamptz
);

CREATE INDEX IF NOT EXISTS consents_by_session ON consents (session_ref, id);
CREATE INDEX IF NOT EXISTS consents_by_email ON consents (email_hash);

-- who did what, and when: for security checks and for investigating a data breach
CREATE TABLE IF NOT EXISTS access_log (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_hash      text NOT NULL,
    order_id        text,
    event           text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS log_by_email ON access_log (email_hash, created_at);

-- user accounts: email is stored only as a keyed fingerprint (HMAC)
CREATE TABLE IF NOT EXISTS users (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_hash      text NOT NULL UNIQUE,
    password_hash   text NOT NULL,
    role            text NOT NULL CHECK (role IN ('customer', 'emp')),
    is_active       boolean NOT NULL DEFAULT true,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    last_login      timestamptz
);

CREATE INDEX IF NOT EXISTS users_by_email ON users (email_hash);
CREATE INDEX IF NOT EXISTS users_by_role ON users (role) WHERE is_active = true;

-- password reset tokens: two-step verification (code sent to email, then new password form)
CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash      text NOT NULL UNIQUE,
    code_hash       text NOT NULL,
    tries           int NOT NULL DEFAULT 0,
    used            boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL                -- 30 minutes from creation
);

CREATE INDEX IF NOT EXISTS reset_tokens_by_user ON password_reset_tokens (user_id, created_at);
CREATE INDEX IF NOT EXISTS reset_tokens_by_token ON password_reset_tokens (token_hash) WHERE used = false;

-- login attempts: for rate limiting enforcement (1 attempt per 1 minute)
CREATE TABLE IF NOT EXISTS login_attempts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email_hash      text NOT NULL,
    attempt_time    timestamptz NOT NULL DEFAULT now(),
    success         boolean NOT NULL,
    ip_address      text
);

CREATE INDEX IF NOT EXISTS login_attempts_by_email ON login_attempts (email_hash, attempt_time);
CREATE INDEX IF NOT EXISTS login_attempts_recent ON login_attempts (attempt_time);


-- ============================================================
-- SUPPORT TICKET MANAGEMENT
-- ============================================================

-- Main support ticket record
CREATE TABLE IF NOT EXISTS support_tickets (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_ref          text NOT NULL UNIQUE,
    session_ref         text NOT NULL,
    email_hash          text NOT NULL,
    order_id            text NOT NULL,
    thread_id           text NOT NULL UNIQUE,
    category            text NOT NULL DEFAULT 'other',
    urgency             text NOT NULL DEFAULT 'medium',
    summary             text NOT NULL,
    status              text NOT NULL DEFAULT 'open'
                        CHECK (status IN (
                            'open',
                            'in_progress',
                            'pending_approval',
                            'resolved',
                            'rejected',
                            'escalated'
                        )),
    assigned_to         bigint REFERENCES users(id),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    resolved_at         timestamptz
);

CREATE INDEX IF NOT EXISTS tickets_by_status
    ON support_tickets (status, created_at);

CREATE INDEX IF NOT EXISTS tickets_by_email
    ON support_tickets (email_hash, created_at);

CREATE INDEX IF NOT EXISTS tickets_by_assignee
    ON support_tickets (assigned_to, status);

CREATE INDEX IF NOT EXISTS tickets_by_order
    ON support_tickets (order_id, created_at);


-- Ticket activity and communication history
CREATE TABLE IF NOT EXISTS ticket_events (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id           bigint NOT NULL
                        REFERENCES support_tickets(id) ON DELETE CASCADE,
    event_type          text NOT NULL,
    description         text,
    actor_user_id       bigint REFERENCES users(id),
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ticket_events_by_ticket
    ON ticket_events (ticket_id, created_at);


-- Staff approval and rejection history
CREATE TABLE IF NOT EXISTS ticket_approvals (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id           bigint NOT NULL
                        REFERENCES support_tickets(id) ON DELETE CASCADE,
    reviewer_id         bigint NOT NULL REFERENCES users(id),
    decision            text NOT NULL
                        CHECK (decision IN ('approved', 'edited', 'rejected')),
    review_note         text,
    edited_reply        text,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ticket_approvals_by_ticket
    ON ticket_approvals (ticket_id, created_at);

CREATE INDEX IF NOT EXISTS ticket_approvals_by_reviewer
    ON ticket_approvals (reviewer_id, created_at);

-- Prevent duplicate active tickets for the same session and order
CREATE UNIQUE INDEX IF NOT EXISTS one_active_ticket_per_session_order
    ON support_tickets (session_ref, order_id)
    WHERE status IN (
        'open',
        'in_progress',
        'pending_approval',
        'escalated'
    );

