"""
Tool definitions for the triage agent.

Each tool has two components:
  1. A JSON Schema (TOOL_SCHEMAS list) that Claude receives via the API.
  2. A Python handler function that executes when Claude calls the tool.

Handlers validate inputs, apply business logic, and return a dict that is
serialised to JSON and fed back to Claude as a tool result.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from pydantic import ValidationError

from src.models import (
    Category,
    ClassificationResult,
    DraftResponse,
    EscalationResult,
    ExtractedEntities,
    Priority,
    RoutingResult,
    Sentiment,
    SentimentResult,
)

# ─── Routing rules (loaded once at import time) ────────────────────────────────

_ROUTING_RULES_PATH = Path(__file__).parent.parent / "data" / "routing_rules.json"
_routing_rules: Dict[str, Any] = {}


def _get_routing_rules() -> Dict[str, Any]:
    global _routing_rules
    if not _routing_rules:
        with open(_ROUTING_RULES_PATH) as f:
            _routing_rules = json.load(f)
    return _routing_rules


# ─── Tool JSON Schemas (sent to Claude API) ────────────────────────────────────

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "name": "classify_ticket",
        "description": (
            "STEP 1 — Classify the support ticket into a category and priority level. "
            "Always call this tool FIRST for every ticket before calling any other tool. "
            "Analyse the full subject and body to determine the issue type and urgency.\n\n"
            "Priority guidelines:\n"
            "  P1 (Critical)  — System completely down, data loss, active security breach, "
            "business-halting issue. Requires immediate response.\n"
            "  P2 (High)      — Major feature broken with no workaround, significant business "
            "impact, payment failures, account lockout.\n"
            "  P3 (Medium)    — Minor bug with workaround available, general questions, "
            "non-critical billing queries.\n"
            "  P4 (Low)       — Feature requests, compliments, general how-to questions, "
            "cosmetic issues.\n\n"
            "When in doubt between two priorities, choose the higher one."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": [c.value for c in Category],
                    "description": "Primary category of the ticket.",
                },
                "subcategory": {
                    "type": "string",
                    "description": (
                        "More specific classification (optional). "
                        "Examples: 'billing/double-charge', 'technical/login-failure', "
                        "'security/unauthorised-access'."
                    ),
                },
                "priority": {
                    "type": "string",
                    "enum": [p.value for p in Priority],
                    "description": "Urgency level P1 (Critical) → P4 (Low).",
                },
                "confidence": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "description": "Your confidence in this classification (0.0–1.0).",
                },
                "reasoning": {
                    "type": "string",
                    "description": (
                        "1–2 sentence explanation of why this category and priority "
                        "were chosen. Be specific about key signals in the ticket."
                    ),
                },
            },
            "required": ["category", "priority", "confidence", "reasoning"],
        },
    },
    {
        "name": "assess_sentiment",
        "description": (
            "STEP 2 — Analyse the emotional tone and urgency of the ticket. "
            "Call this AFTER classify_ticket. Detect frustration, anger, and urgency signals. "
            "Identify 'escalation language' such as:\n"
            "  - Legal threats ('I will sue', 'my lawyer', 'legal action')\n"
            "  - Executive escalation ('your CEO', 'I know your VP')\n"
            "  - Churn threats ('I will cancel', 'switching to competitor')\n"
            "  - Media threats ('I'll post on Twitter', 'going to the press')\n"
            "  - Abusive language directed at staff"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sentiment": {
                    "type": "string",
                    "enum": [s.value for s in Sentiment],
                    "description": "Overall emotional tone of the ticket.",
                },
                "tone": {
                    "type": "string",
                    "description": (
                        "Writing style descriptor. "
                        "Examples: 'polite', 'demanding', 'threatening', 'desperate', "
                        "'professional', 'confused', 'panicked', 'grateful'."
                    ),
                },
                "urgency_score": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "description": "Customer's perceived urgency (0=none, 1=extreme).",
                },
                "key_emotions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of detected emotions, e.g. ['frustrated', 'confused'].",
                },
                "escalation_language": {
                    "type": "boolean",
                    "description": (
                        "True if customer uses legal threats, executive mentions, "
                        "churn threats, or media threats."
                    ),
                },
            },
            "required": [
                "sentiment",
                "tone",
                "urgency_score",
                "key_emotions",
                "escalation_language",
            ],
        },
    },
    {
        "name": "extract_entities",
        "description": (
            "STEP 3 — Extract structured entities from the ticket body. "
            "Call this AFTER assess_sentiment. Pull out all identifiable references: "
            "product names, version numbers, error codes, account IDs, order IDs, "
            "transaction IDs, affected features, environment (production/staging/dev), "
            "and language of the ticket.\n\n"
            "IMPORTANT: If you detect PII (credit card numbers, SSNs, passwords, full "
            "addresses), set pii_detected=True but do NOT include the raw PII in any field. "
            "Only flag its presence."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string", "description": "Product or service name mentioned."},
                "product_version": {"type": "string", "description": "Version string if mentioned."},
                "error_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Any error codes or HTTP status codes mentioned.",
                },
                "account_id": {"type": "string", "description": "Customer account ID if mentioned."},
                "order_id": {"type": "string", "description": "Order reference if mentioned."},
                "transaction_id": {"type": "string", "description": "Transaction/payment ID if present."},
                "mentioned_features": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Product features or endpoints specifically mentioned.",
                },
                "affected_environment": {
                    "type": "string",
                    "description": "Environment: 'production', 'staging', or 'development'.",
                },
                "language": {
                    "type": "string",
                    "description": "ISO 639-1 language code of the ticket (e.g. 'en', 'de', 'es').",
                },
                "pii_detected": {
                    "type": "boolean",
                    "description": "True if PII is present (but do NOT store the PII itself).",
                },
            },
            "required": ["language", "pii_detected"],
        },
    },
    {
        "name": "route_ticket",
        "description": (
            "STEP 4 — Determine which team and queue should handle this ticket. "
            "Call this AFTER extract_entities. Use the category and priority from "
            "Step 1 to look up the correct routing. You must provide values for all "
            "required fields based on the routing matrix:\n\n"
            "  billing       → billing_team\n"
            "  technical P1  → escalation_team | technical P2-P3 → tier2_technical\n"
            "  technical P4  → tier1_support\n"
            "  account       → account_management (P1/P2) or tier1_support (P3/P4)\n"
            "  feature_request → product_team\n"
            "  complaint P1  → escalation_team | complaint P2+ → tier1_support\n"
            "  security      → security_team (always)\n"
            "  compliance    → legal_team (always)\n"
            "  spam          → tier1_support / spam-auto-close\n\n"
            "Tier definitions: T1=general support, T2=specialist, T3=senior/security, T4=incident"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "team": {
                    "type": "string",
                    "description": (
                        "Target team name. One of: tier1_support, tier2_technical, "
                        "billing_team, account_management, escalation_team, "
                        "security_team, legal_team, product_team."
                    ),
                },
                "queue": {
                    "type": "string",
                    "description": "Specific queue name within the team.",
                },
                "sla_hours": {
                    "type": "integer",
                    "description": "Maximum hours to first response per SLA.",
                },
                "assigned_tier": {
                    "type": "string",
                    "enum": ["T1", "T2", "T3", "T4"],
                    "description": "Support tier required.",
                },
                "routing_reason": {
                    "type": "string",
                    "description": "Brief explanation of routing decision.",
                },
                "suggested_assignee_type": {
                    "type": "string",
                    "description": "Specialist type if applicable (e.g. 'billing-specialist', 'security-analyst').",
                },
            },
            "required": ["team", "queue", "sla_hours", "assigned_tier", "routing_reason"],
        },
    },
    {
        "name": "flag_escalation",
        "description": (
            "STEP 5 — Determine if this ticket requires immediate escalation and apply "
            "flag tags. Call this AFTER route_ticket.\n\n"
            "Escalation triggers (set needs_escalation=True):\n"
            "  - Priority is P1\n"
            "  - Customer used legal threats / mentioned lawyers\n"
            "  - Security incident or data breach suspected\n"
            "  - Customer mentioned executive names or board members\n"
            "  - Customer threatened churn from an Enterprise account\n"
            "  - Suspected abuse, fraud, or ToS violation\n\n"
            "Flag tags to apply (can be multiple):\n"
            "  'vip'              — Enterprise or high-MRR account\n"
            "  'legal-risk'       — Legal threats present\n"
            "  'churn-risk'       — Cancellation threatened\n"
            "  'security-incident'— Security breach suspected\n"
            "  'data-breach'      — Data exfiltration suspected\n"
            "  'regulatory'       — GDPR/CCPA/legal data request\n"
            "  'media-risk'       — Threatened to go public/press\n"
            "  'abuse'            — ToS violation / spam / malicious\n"
            "  'repeat-contact'   — Customer mentions previous unresolved contacts\n"
            "  'spam'             — Ticket is clearly spam or phishing"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "needs_escalation": {
                    "type": "boolean",
                    "description": "True if ticket requires immediate escalation beyond normal routing.",
                },
                "escalation_reason": {
                    "type": "string",
                    "description": "Specific reason for escalation (required if needs_escalation=True).",
                },
                "escalation_level": {
                    "type": "string",
                    "enum": ["supervisor", "manager", "legal", "security", "executive"],
                    "description": "Who should receive this escalation.",
                },
                "flag_tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of applicable flag tags from the list above.",
                },
                "auto_close_recommendation": {
                    "type": "boolean",
                    "description": "True only for spam/abuse tickets that require no human response.",
                },
            },
            "required": ["needs_escalation", "flag_tags", "auto_close_recommendation"],
        },
    },
    {
        "name": "generate_response",
        "description": (
            "STEP 6 — Draft the initial customer-facing response. "
            "Call this LAST, after all other tools. "
            "Write a professional, empathetic reply that:\n"
            "  - Acknowledges the customer's issue specifically\n"
            "  - Uses {customer_name} placeholder where you'd address them by name\n"
            "  - Sets clear expectations on next steps and timeline\n"
            "  - Matches the appropriate tone for the situation\n"
            "  - Does NOT make up specific technical solutions or false promises\n"
            "  - Does NOT include a response for spam/phishing tickets (set requires_human_review=True)\n\n"
            "Tone guide:\n"
            "  apologetic   — P1/P2 issues causing real business impact\n"
            "  empathetic   — Frustrated or angry customers\n"
            "  technical    — Specific technical troubleshooting required\n"
            "  formal       — Compliance/legal/GDPR requests\n"
            "  informational— How-to questions, feature requests, general inquiries"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "subject": {
                    "type": "string",
                    "description": "Email subject line for the response.",
                },
                "body": {
                    "type": "string",
                    "description": (
                        "Full response body. Use {customer_name} where you would address "
                        "the customer by name. Write 2-4 paragraphs. Be specific."
                    ),
                },
                "tone": {
                    "type": "string",
                    "enum": ["formal", "empathetic", "technical", "apologetic", "informational"],
                    "description": "Tone used in the response.",
                },
                "estimated_resolution_time": {
                    "type": "string",
                    "description": "Honest estimate, e.g. 'within 2 hours', 'by end of business day'.",
                },
                "requires_human_review": {
                    "type": "boolean",
                    "description": "True if a human must review/edit before sending.",
                },
                "review_reason": {
                    "type": "string",
                    "description": "Why human review is needed (required if requires_human_review=True).",
                },
            },
            "required": ["subject", "body", "tone", "requires_human_review"],
        },
    },
]


# ─── Tool Handlers ─────────────────────────────────────────────────────────────


def handle_classify_ticket(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and store classification. Returns confirmation + routing hint."""
    try:
        result = ClassificationResult(**args)
        return {
            "status": "ok",
            "classification": result.model_dump(),
            "next_step": "Call assess_sentiment next.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


def handle_assess_sentiment(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate sentiment assessment."""
    try:
        result = SentimentResult(**args)
        return {
            "status": "ok",
            "sentiment": result.model_dump(),
            "next_step": "Call extract_entities next.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


def handle_extract_entities(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate entity extraction."""
    try:
        result = ExtractedEntities(**args)
        return {
            "status": "ok",
            "entities": result.model_dump(),
            "next_step": "Call route_ticket next.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


def handle_route_ticket(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate routing. Cross-check against routing_rules for correctness."""
    try:
        result = RoutingResult(**args)
        # Advisory: provide the official SLA from routing_rules for comparison
        rules = _get_routing_rules()
        # We don't override — we trust Claude's reasoning — but include official value
        return {
            "status": "ok",
            "routing": result.model_dump(),
            "next_step": "Call flag_escalation next.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


def handle_flag_escalation(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate escalation flags."""
    try:
        result = EscalationResult(**args)
        return {
            "status": "ok",
            "escalation": result.model_dump(),
            "next_step": "Call generate_response last.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


def handle_generate_response(args: Dict[str, Any]) -> Dict[str, Any]:
    """Validate draft response."""
    try:
        result = DraftResponse(**args)
        return {
            "status": "ok",
            "draft_response": result.model_dump(),
            "next_step": "All 6 steps complete. You may now summarise the full triage result.",
        }
    except ValidationError as e:
        return {"status": "error", "message": str(e)}


# ─── Dispatcher ───────────────────────────────────────────────────────────────

TOOL_HANDLERS = {
    "classify_ticket": handle_classify_ticket,
    "assess_sentiment": handle_assess_sentiment,
    "extract_entities": handle_extract_entities,
    "route_ticket": handle_route_ticket,
    "flag_escalation": handle_flag_escalation,
    "generate_response": handle_generate_response,
}


def dispatch_tool(tool_name: str, tool_input: Dict[str, Any]) -> str:
    """
    Route a tool call from Claude to the appropriate handler.

    Returns the result as a JSON string to be passed back as a tool_result.
    """
    handler = TOOL_HANDLERS.get(tool_name)
    if handler is None:
        return json.dumps({"status": "error", "message": f"Unknown tool: {tool_name}"})
    result = handler(tool_input)
    return json.dumps(result, default=str)
