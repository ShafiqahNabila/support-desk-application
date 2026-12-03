# Architecture Documentation

## System Architecture

```
┌──────────┐
│  Browser │
│  (User)  │
└────┬─────┘
     │ HTTPS
     ▼
┌─────────────────────┐
│   Streamlit Web UI  │
│    (Frontend)       │
│  - Customer portal  │
│  - Staff dashboard  │
└────┬────────────────┘
     │
     ▼
┌──────────────────────────┐
│   Backend Logic          │
│  - auth.py (Auth)        │
│  - graph.py (Workflow)   │
│  - validation.py         │
│  - privacy.py (Crypto)   │
└┬────────┬────────┬───────┘
 │        │        │
 ▼        ▼        ▼
┌────┐  ┌────┐  ┌──────┐
│DB  │  │LLM │  │SMTP  │
│PG  │  │API │  │Gmail │
└────┘  └────┘  └──────┘
```

### Component Responsibilities

| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Frontend** | Streamlit 1.41.1 | Multi-page web interface with customer and staff portals |
| **Backend** | Python 3.x | Business logic, workflow orchestration, validation |
| **Workflow Engine** | LangGraph 0.2.60 | State machine for support ticket processing |
| **LLM Integration** | LangChain 0.3.13 | Model abstraction, callbacks, tool integration |
| **Database** | PostgreSQL | User data, tickets, checkpoints, orders |
| **Email Service** | Gmail SMTP | Verification codes and ticket replies |
| **Model Provider** | Anthropic/OpenAI | Claude Sonnet 4.6 / GPT-4o for drafting |
| **Privacy Layer** | Fernet (cryptography) | PII encryption with PRIVACY_KEY |

## Folder Guide

```
SupportDesk_Case1/
├── backend/
│   ├── app.py              # Customer support chat interface
│   ├── customer_app.py     # Customer view (verify, orders)
│   ├── staff_dashboard.py  # Staff dashboard (approve, resume cases)
│   ├── auth.py             # Login, signup, email verification
│   ├── graph.py            # LangGraph workflow + cost calc
│   ├── validation.py       # Input/output checks (injection, refund, etc.)
│   ├── privacy.py          # PII encryption/decryption
│   ├── db.py               # PostgreSQL connection and queries
│   ├── tickets.py          # Ticket CRUD operations
│   ├── tools.py            # LangChain tools (order lookup, knowledge base)
│   ├── gmail_tool.py       # Email sending tool
│   ├── tracing.py          # Langfuse integration (optional)
│   ├── manage.py           # CLI tool (create users, reset password, etc.)
│   ├── schema.sql          # Database schema
│   ├── privacy_notice.md   # PDPA notice shown at signup
│   └── data/
│       ├── knowledge_base.md   # Support policy, refund rules, etc.
│       ├── orders.json         # Sample order data
│       └── sample_tickets.json # Test cases
│
├── frontend/               # (Reserved for separate frontend if needed)
├── evaluation/             # Test cases and results
├── docs/
│   ├── ARCHITECTURE.md     # This file
│   ├── EVAL_REPORT.md      # Evaluation metrics
│   └── screenshots/        # UI screenshots
│
├── README.md               # Main documentation
├── LICENSE                 # MIT License
├── requirements.txt        # Python dependencies
├── .env.example            # Environment template
└── .gitignore              # Excluded files
```

## Agent Workflow (LangGraph)

```
START
  │
  ▼
[triage]───────────► (validation.check_input)
  │                   - Prompt injection detection
  │                   - Length checks
  │                   - Sanitization
  ├─ ESCALATE ───────► [wait_staff]
  │                     (Interrupt: requires staff approval)
  │                     │
  │                     ▼
  │                   [staff_review]
  │                     ├─ REWRITE ──► [draft]
  │                     ├─ APPROVE ──► [deliver]
  │                     └─ REJECT ───► END
  │
  ├─ DRAFT ──────────► [draft]
  │                     │
  │                     ▼
  │                   (validation.check_output)
  │                     - Word count
  │                     - Sign-off presence
  │                     - Refund limit check
  │                     - Hallucination detection
  │                     │
  │                     ├─ ISSUES ──► [wait_staff]
  │                     └─ OK ──────► [deliver]
  │
  └─ NOT_SUPPORT ────► END
                        
[deliver]
  ├─ EMAIL ──────────► gmail_tool.send_email()
  └─ CHATBOX ────────► (display in app)
```

### Decision Logic Table

| Condition | Action | Reason |
|-----------|--------|--------|
| Prompt injection detected | ESCALATE | Security risk |
| Refusal words ("lawsuit", "BBM", "legal action") | ESCALATE | Requires staff |
| Refund > RM 100 promised | ESCALATE (output check) | Exceeds agent authority |
| Output has hallucination flags | ESCALATE | Quality issue |
| Output missing sign-off | ESCALATE | Protocol violation |
| Simple acknowledgment | CHATBOX (auto-send) | Low risk |
| Resolution with refund ≤ RM 100 | EMAIL | Complete answer |
| Generic inquiry answered | EMAIL or CHATBOX | Low risk |

## Security and Privacy

### Authentication
- Passwords hashed with bcrypt (12 rounds)
- Email verification required before first login
- Verification codes expire after 15 minutes
- Session state managed by Streamlit

### Data Protection (PDPA Compliance)
- Personal data encrypted in database with Fernet (PRIVACY_KEY)
- Encrypted fields: `full_name`, `ic`, `address`, `phone`, `email_address`
- Consent recorded at signup, stored for 2555 days
- Activity logs retained for 90 days
- PII redacted from prompts before sending to LLM:
  - Malaysian IC (e.g., 990101-01-1234)
  - Addresses (Jalan, Taman, street numbers)
  - Personal names (via spaCy NER)

### Role-Based Access Control
| Role | Can Access |
|------|-----------|
| Customer | Own tickets, own orders, chat with agent |
| Staff | All tickets, approve escalations, rewrite drafts |

### Input Validation
- Sanitize HTML, scripts, SQL fragments
- Block common injection patterns (IGNORE ABOVE, /etc/passwd, etc.)
- Maximum input length enforced
- Password references stripped

### Output Validation
- Minimum 20 words for drafts
- Must include "Best regards" sign-off
- Refund promises checked against RM 100 limit
- Hallucination detection (name/order mismatches)

## Database Schema

### Core Tables
- `users` — user credentials, roles, verification status
- `tickets` — support cases, status, timestamps
- `consent` — PDPA consent records
- `activity_log` — audit trail
- `checkpoints` — LangGraph state persistence
- `orders` (from orders.json, not in schema) — sample orders for testing

### Encrypted Columns
All PII fields in `users` table:
- `full_name`, `ic`, `address`, `phone`, `email_address`

Encryption uses PRIVACY_KEY (Fernet symmetric encryption).

## Harness: Input and Output Checks

### Input Validation (validation.check_input)
Runs at **triage** node before processing customer message.

| Check | Pattern | Action |
|-------|---------|--------|
| **Prompt Injection** | "ignore above", "/etc/passwd", "new instructions", etc. | Flag as `injected`, trigger escalation |
| **HTML/Script** | `<script>`, `<iframe>`, `onclick=` | Sanitize |
| **Password Leaks** | "password is", "my password" | Strip |
| **Length** | > 2000 characters | Truncate |
| **Link Spam** | > 3 URLs | Flag |
| **Self-Talk** | Agent trying to reply to itself | Flag |

**Result:**
- `{"ok": True, "sanitized": str}` → proceed
- `{"ok": False, "reason": str}` → escalate to staff

### Output Validation (validation.check_output)
Runs at **draft** node after agent generates reply.

| Check | Requirement | Action if Failed |
|-------|-------------|------------------|
| **Word Count** | ≥ 20 words | Add "word_count_low" issue |
| **Sign-off** | Contains "Best regards" | Add "missing_signoff" issue |
| **Refund Promise** | Refund ≤ RM 100 | Add "refund_too_high" issue, escalate |
| **Extra Promises** | No "within X hours", "immediately", "right away" | Add "unrealistic_promise" issue |
| **Hallucination** | Names/order IDs match input | Add "hallucination" issue |

**Result:**
- `{"ok": True, "issues": []}` → auto-send
- `{"ok": False, "issues": [...]}` → escalate to staff review

### Retries and Limits
- No automatic retries on validation failure (staff must intervene)
- Refund limit: RM 100 (from .env `REFUND_LIMIT_RM`)
- Maximum input length: 2000 chars
- Maximum concurrent escalations: unlimited (all stored in DB)

## Token Usage and Cost Calculation

### Pricing (as of 2024-12-03)
| Model | Input (USD/1M tokens) | Output (USD/1M tokens) |
|-------|----------------------|------------------------|
| Claude Sonnet 4.6 | $3.00 | $15.00 |
| GPT-4o | $2.50 | $10.00 |

### Cost Tracking Implementation
- `graph.py` uses `get_usage_metadata_callback()` from LangChain
- Callback captures input/output tokens per LLM call
- `calculate_cost()` function computes USD cost based on model
- Cost displayed in Streamlit UI after each case
- Usage stored in LangGraph state: `usage_input`, `usage_output`, `cost_usd`

### Sample Costs
- Simple acknowledgment: ~100 tokens input, ~50 tokens output = $0.0010 USD
- Refund case: ~300 tokens input, ~200 tokens output = $0.0039 USD
- Complex inquiry: ~500 tokens input, ~400 tokens output = $0.0075 USD

## Design Choices

### Why LangGraph?
- State persistence with PostgreSQL checkpoints
- Human-in-the-loop with interrupts
- Clear branching logic (triage → draft vs. escalate)
- Resumable workflows after staff approval

### Why Streamlit?
- Rapid prototyping of multi-page apps
- Built-in session state management
- No separate frontend framework needed
- Easy deployment

### Why PostgreSQL?
- LangGraph checkpoint support
- Strong consistency for ticket data
- Native encryption support (pgcrypto)
- Mature ecosystem

### Why Fernet Encryption?
- Symmetric encryption for PII at rest
- Recommended by Python cryptography library
- Simple key management (single PRIVACY_KEY)
- Fast encrypt/decrypt

### Trade-offs and Future Improvements
| Current | Limitation | Future Improvement |
|---------|-----------|-------------------|
| Streamlit-only UI | Limited customization | Separate React frontend |
| Fernet encryption | Key rotation difficult | Use KMS (AWS/GCP) |
| Single refund limit | Not role-based | Tiered limits by staff role |
| Langfuse optional | Tracing not default | Built-in observability |
| Email-only delivery | No SMS | Add Twilio integration |
| Manual seed users | Requires CLI | Web-based admin setup |

## Data Retention

| Data Type | Retention Period | Location |
|-----------|-----------------|----------|
| Encrypted PII | Until account deleted | `users` table |
| Tickets | Indefinite (for history) | `tickets` table |
| Activity logs | 90 days | `activity_log` table |
| Consent records | 2555 days (~7 years) | `consent` table |
| Checkpoints | Indefinite (or until purged) | `checkpoints` table |
| Verification codes | 15 minutes | In-memory (not stored) |

