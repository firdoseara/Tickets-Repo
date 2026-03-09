# Ticket Triage Automation

An agentic support ticket triage pipeline powered by Claude. Automatically classifies, routes, and drafts responses for support tickets using a 6-step AI agent.

## Workflow

![Workflow Outline](Workflow-outline.png)

## What It Does

| Step | Action | Output |
|------|--------|--------|
| 1 | Classify | Category + Priority (P1–P4) |
| 2 | Assess sentiment | Tone, urgency score, escalation language |
| 3 | Extract entities | Product, error codes, account IDs, language, PII flag |
| 4 | Route | Team, queue, SLA hours, support tier |
| 5 | Flag escalation | Escalation level + flag tags (legal-risk, vip, etc.) |
| 6 | Draft response | Customer-ready reply with appropriate tone |

## Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure API key
cp .env.example .env
# Edit .env and set ANTHROPIC_API_KEY=your_key_here
```

## Usage

```bash
# Process the 15 sample tickets
python main.py run

# Process your own ticket file
python main.py run --input path/to/tickets.json

# Verbose mode (shows detail panel per ticket)
python main.py run --verbose

# Fast/cheap mode (uses claude-haiku-3-5)
python main.py run --fast

# Triage a single ticket from the CLI
python main.py triage \
  --id TKT-999 \
  --subject "Login broken" \
  --body "I cannot log in since this morning. Getting error 401." \
  --email "user@company.com"
```

## Output

Results are saved to `outputs/`:
- `outputs/<ticket_id>.json` — full triage result per ticket
- `outputs/summary.json` — batch summary with statistics

### Example Output Structure

```json
{
  "ticket": { "ticket_id": "TKT-001", "subject": "...", "body": "..." },
  "classification": { "category": "technical", "priority": "P1", "confidence": 0.97 },
  "sentiment": { "sentiment": "angry", "urgency_score": 0.95, "escalation_language": true },
  "entities": { "account_id": "ACC-123", "error_codes": ["5432"], "language": "en" },
  "routing": { "team": "escalation_team", "queue": "tech-critical", "sla_hours": 1 },
  "escalation": { "needs_escalation": true, "escalation_level": "manager", "flag_tags": ["vip"] },
  "draft_response": { "subject": "Re: ...", "body": "Dear {customer_name}...", "tone": "apologetic" }
}
```

## Project Structure

```
├── main.py                  # CLI entry point
├── CLAUDE.md                # Agent instructions for Claude
├── requirements.txt
├── .env.example
├── src/
│   ├── agent.py             # Agentic loop (Claude + tool_use)
│   ├── pipeline.py          # Batch orchestration
│   ├── tools.py             # Tool schemas + handlers
│   ├── models.py            # Pydantic data models
│   ├── config.py            # Configuration
│   └── output.py            # Rich terminal display
├── data/
│   ├── sample_tickets.json  # 15 diverse sample tickets
│   └── routing_rules.json   # Team/queue/SLA configuration
└── outputs/                 # Generated results (gitignored)
```

## Sample Tickets Included

The 15 sample tickets cover all categories and edge cases:

| Ticket | Scenario |
|--------|---------|
| TKT-001 | P1 production database outage (enterprise) |
| TKT-002 | Billing dispute with legal threats |
| TKT-003 | Account lockout |
| TKT-004 | Security breach / GDPR concern |
| TKT-005 | API rate limit feature request |
| TKT-006 | Payment failed but charged |
| TKT-007 | Bug: corrupted CSV exports |
| TKT-008 | SSO setup question |
| TKT-009 | Feature request: dark mode |
| TKT-010 | GDPR data deletion request (German) |
| TKT-011 | Empty subject line ticket |
| TKT-012 | Invoice correction request |
| TKT-013 | Spam / phishing ticket |
| TKT-014 | API 500 errors (enterprise, intermittent) |
| TKT-015 | Positive compliment / feedback |

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | required | Your Anthropic API key |
| `CLAUDE_MODEL` | `claude-sonnet-4-6` | Model to use |
| `MAX_TOKENS` | `4096` | Max tokens per API call |
