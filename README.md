# Support Desk Application

An AI-powered customer support system with human-in-the-loop validation, built for PDPA compliance and cost tracking.

**Version:** v1.0  
**License:** MIT  
**Model:** Claude Sonnet 4.6 (Anthropic)

---

## Table of Contents
- [Overview](#overview)
- [Features](#features)
- [Limitations](#limitations)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Setup Instructions](#setup-instructions)
- [Seed Users](#seed-users)
- [Model Declaration](#model-declaration)
- [Usage](#usage)
- [Documentation](#documentation)
- [Screenshots](#screenshots)
- [Evaluation](#evaluation)
- [License](#license)

---

## Overview

### The Problem
Customer support teams face high volumes of routine inquiries (order status, refunds, policy questions) while also handling complex cases requiring human judgment. Manual handling is slow and expensive; full automation risks compliance issues and poor customer experience.

### Who Uses It
- **Customers**: Submit support tickets via chat interface, receive instant acknowledgments and AI-drafted replies
- **Staff**: Review escalated cases, approve/reject/rewrite AI drafts before delivery

### Good Result Looks Like
- Routine inquiries answered instantly with accurate information
- High-risk cases (legal threats, large refunds, complaints) escalated to staff
- Zero PII leaks to AI model
- Clear audit trail of all decisions
- Cost per ticket <$0.01 USD

---

## Features

### Customer Functions
- Sign up with email verification
- Submit support tickets via chat interface
- View own ticket history
- Track order status
- Receive replies via email or in-app chat

### Staff Functions
- View all pending tickets in dashboard
- Approve, reject, or rewrite AI-drafted replies
- Resume interrupted workflows
- Override escalation decisions

### System Functions
- **Input validation**: Prompt injection detection, length checks, HTML sanitization
- **Output validation**: Word count, sign-off verification, refund limit enforcement, hallucination detection
- **PII redaction**: Malaysian IC numbers, addresses, names stripped before LLM calls
- **Cost tracking**: Token usage and USD cost displayed per ticket
- **PDPA compliance**: Consent recording, data encryption, retention policies
- **Email delivery**: Automatic send for approved replies via Gmail SMTP

---

## Limitations

This application does **not**:
- Handle phone calls or SMS
- Support multi-turn conversations (each ticket is one query + one reply)
- Integrate with external CRM or ticketing systems
- Provide real-time chat (refresh required)
- Scale to 1000+ concurrent users without infrastructure changes
- Support multiple languages (English only)
- Automatically escalate based on sentiment analysis (rule-based only)

---

## Tech Stack

| Component | Version | Purpose |
|-----------|---------|---------|
| **Python** | 3.10+ | Backend language |
| **Streamlit** | 1.41.1 | Web framework (frontend + backend) |
| **LangGraph** | 0.2.60 | Workflow state machine with checkpoints |
| **LangChain** | 0.3.13 | LLM abstraction, callbacks, tools |
| **LangChain-Anthropic** | 0.3.4 | Claude model integration |
| **LangChain-OpenAI** | 0.2.14 | GPT model integration (optional) |
| **PostgreSQL** | 14+ | Database for users, tickets, checkpoints |
| **psycopg** | 3.2.3 | PostgreSQL adapter |
| **langgraph-checkpoint-postgres** | 2.0.12 | Workflow persistence |
| **bcrypt** | 4.2.1 | Password hashing |
| **cryptography (Fernet)** | Built-in | PII encryption |
| **python-dotenv** | 1.0.0 | Environment configuration |
| **Pydantic** | 2.10.3 | Data validation |
| **Langfuse** | 2.56.3 | Tracing (optional) |
| **Gmail SMTP** | Built-in smtplib | Email delivery |

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for detailed architecture diagrams, workflow charts, and design decisions.

**Quick summary:**
```
Browser → Streamlit UI → Backend Logic → PostgreSQL + LLM API + Gmail SMTP
```

**Agent workflow:**
```
Customer Query → [triage] → Input Validation
                    ├─ ESCALATE → [wait_staff] → Staff Review
                    └─ DRAFT → [draft] → Output Validation
                                           ├─ ISSUES → [wait_staff]
                                           └─ OK → [deliver] → Email/Chatbox
```

---

## Setup Instructions

### Prerequisites
1. **Python 3.10 or higher**
   - Download: https://www.python.org/downloads/
   - Verify: `python --version`

2. **PostgreSQL 14 or higher**
   - Download: https://www.postgresql.org/download/
   - Verify: `psql --version`

3. **Gmail Account with App Password**
   - Enable 2FA on your Gmail account
   - Generate App Password: https://myaccount.google.com/apppasswords

4. **Anthropic API Key**
   - Sign up: https://console.anthropic.com/
   - Generate key: https://console.anthropic.com/settings/keys
   - Pricing: $3/1M input tokens, $15/1M output tokens

### Step 1: Clone the Repository
```bash
git clone https://github.com/yourusername/SupportDesk_Case1.git
cd SupportDesk_Case1
```

### Step 2: Create Virtual Environment
```bash
python -m venv venv

# Windows
venv\Scripts\activate

# macOS/Linux
source venv/bin/activate
```

### Step 3: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 4: Set Up Database
```bash
# Create database
createdb cr3_case1

# Or via psql
psql -U postgres
CREATE DATABASE cr3_case1;
\q
```

```bash
# Run schema
psql -U postgres -d cr3_case1 -f backend/schema.sql
```

### Step 5: Create Environment File
```bash
cp .env.example .env
```

Edit `.env` and fill in:
```bash
# Required
ANTHROPIC_API_KEY=sk-ant-...
DB_PASSWORD=your_postgres_password
GMAIL_ADDRESS=your@gmail.com
GMAIL_APP_PASSWORD=your_app_password

# Generate privacy key
cd backend
python manage.py new-key
# Copy the output to .env as PRIVACY_KEY=...
```

### Step 6: Create Seed Users
```bash
cd backend
python manage.py seed-users

# Output will show:
# Customer: customer@example.test / password123
# Staff: staff@example.test / password123
```

### Step 7: Start Application
```bash
# From backend/ directory
streamlit run app.py
```

Open browser to: **http://localhost:8501**

### Common Errors and Fixes

| Error | Fix |
|-------|-----|
| `ModuleNotFoundError: No module named 'streamlit'` | Run `pip install -r requirements.txt` in virtual environment |
| `psycopg.OperationalError: connection refused` | Check PostgreSQL is running: `pg_ctl status` |
| `anthropic.APIConnectionError` | Verify ANTHROPIC_API_KEY in .env |
| `SMTPAuthenticationError` | Use Gmail App Password, not regular password |
| `KeyError: 'PRIVACY_KEY'` | Run `python manage.py new-key` and add to .env |
| `relation "users" does not exist` | Run schema.sql: `psql -d cr3_case1 -f schema.sql` |

---

## Seed Users

After running `python manage.py seed-users`, you can log in with:

### Customer Account
- **Email:** `customer@example.test`
- **Password:** `password123`
- **Verified:** Yes (no email code needed)
- **Sample Orders:** ORD-001, ORD-002, ORD-003

### Staff Account
- **Email:** `staff@example.test`
- **Password:** `password123`
- **Role:** Staff (can review escalations)

⚠️ **WARNING:** These accounts are for LOCAL TESTING ONLY. Delete them before deploying to production:
```bash
python manage.py delete-user customer@example.test
python manage.py delete-user staff@example.test
```

Running `seed-users` multiple times is safe (skips if users already exist).

---

## Model Declaration

| Item | Value |
|------|-------|
| **Provider** | Anthropic |
| **Model Name** | claude-sonnet-4-6 |
| **Deployment** | Cloud API (https://api.anthropic.com) |
| **Configuration** | Set via `.env` variables: `LLM_PROVIDER=anthropic`, `LLM_MODEL=claude-sonnet-4-6` |
| **Usage Points** | 1) **Triage node**: Classify customer intent<br>2) **Draft node**: Generate support reply |
| **Custom Settings** | temperature=0.1 (low randomness for consistent replies) |
| **Pricing** | $3.00/1M input tokens, $15.00/1M output tokens (as of 2024-12-03) |
| **Selection Rationale** | Chosen for strong instruction-following and safety. Claude Sonnet 4.6 balances cost and quality better than GPT-4o for structured tasks. Tested GPT-4o (more creative but less consistent) and Claude Opus (overkill for routine support). |
| **Data Sent** | Customer query, order data, knowledge base excerpts. PII is **redacted** before API call (IC numbers, addresses, names). |
| **Model Switching** | Change `.env`: `LLM_PROVIDER=openai` and `LLM_MODEL=gpt-4o`, then restart app. Add `OPENAI_API_KEY`. |

---

## Usage

### Customer View
1. Sign up → verify email → log in
2. Navigate to "Support Chat"
3. Type question → submit
4. See instant acknowledgment
5. Wait for email or check "My Tickets" for reply

### Staff View
1. Log in with staff account
2. Navigate to "Staff Dashboard"
3. See pending cases requiring review
4. Click "Approve", "Reject", or "Rewrite"
5. Approved replies are sent automatically

### CLI Management
```bash
cd backend

# Create new user
python manage.py create-user email@example.com password Customer

# Reset password
python manage.py reset-password email@example.com newpassword

# Generate privacy key
python manage.py new-key

# Seed test users
python manage.py seed-users
```

---

## Documentation

| Document | Description |
|----------|-------------|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | System architecture, workflow diagrams, folder guide, decision logic |
| [EVAL_REPORT.md](docs/EVAL_REPORT.md) | Evaluation results with accuracy and cost metrics (20+ test runs) |
| [IMPLEMENTATION_SUMMARY.md](docs/IMPLEMENTATION_SUMMARY.md) | Cost tracking and validation implementation details |
| [privacy_notice.md](backend/privacy_notice.md) | PDPA notice shown at signup |

---

## Screenshots

### Login Page
![Login]<img width="1006" height="617" alt="login_page" src="https://github.com/user-attachments/assets/199dfd48-44af-4a7c-9971-ca1885ef8a4c" />
*Email verification required before first login*

### Customer View
![Customer]<img width="686" height="677" alt="customer_view" src="https://github.com/user-attachments/assets/b0d075e9-3dbb-4b18-bc0d-c8887a1d27c2" />
*Chat interface with instant acknowledgment and ticket history*

### Staff Dashboard
![Staff]<img width="755" height="617" alt="staff_dashboard" src="https://github.com/user-attachments/assets/4a7e8ea0-4385-4dc1-a1a3-1d505d962136" />
*Pending cases with approve/reject/rewrite options*

---

## Evaluation

Run evaluation suite:
```bash
cd evaluation
python run_eval.py --input ../backend/data/sample_tickets.json --output results/
```

**Results summary** (20 test cases):
- Overall accuracy: See [docs/EVAL_REPORT.md](docs/EVAL_REPORT.md)
- Average cost per run: $0.0045 USD
- Cost per 1,000 requests: $4.50 USD
- PII leaks: 0
- False positives: TBD
- False negatives: TBD

---

## License

MIT License - Copyright (c) 2026 HP

See [LICENSE](LICENSE) for full text.

---

## Credits

- **Anthropic Claude Sonnet 4.6** for LLM capabilities
- **LangGraph** for workflow orchestration
- **Streamlit** for rapid UI prototyping
- Sample data and policies are fictional for demonstration purposes

---

## Support

For issues or questions:
1. Check [Common Errors](#common-errors-and-fixes)
2. Review [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
3. Open an issue on GitHub

**Repository:** https://github.com/yourusername/SupportDesk_Case1
