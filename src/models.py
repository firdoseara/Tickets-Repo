"""
Pydantic v2 data models for the ticket triage pipeline.

Defines the full type hierarchy:
  Ticket → (ClassificationResult, SentimentResult, ExtractedEntities,
            RoutingResult, EscalationResult, DraftResponse) → TriageResult → BatchSummary.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ─── Enums ────────────────────────────────────────────────────────────────────


class Priority(str, Enum):
    P1 = "P1"  # Critical: system down, data loss, business-halting, security breach
    P2 = "P2"  # High: major feature broken, significant business impact, no workaround
    P3 = "P3"  # Medium: minor bug with workaround, general support question
    P4 = "P4"  # Low: general inquiry, cosmetic issue, feature request


class Category(str, Enum):
    BILLING = "billing"
    TECHNICAL = "technical"
    ACCOUNT = "account"
    FEATURE_REQUEST = "feature_request"
    COMPLAINT = "complaint"
    SECURITY = "security"
    COMPLIANCE = "compliance"  # GDPR, CCPA, legal data requests
    SPAM = "spam"
    OTHER = "other"


class Sentiment(str, Enum):
    POSITIVE = "positive"
    NEUTRAL = "neutral"
    NEGATIVE = "negative"
    FRUSTRATED = "frustrated"
    ANGRY = "angry"


# ─── Input Model ──────────────────────────────────────────────────────────────


class Ticket(BaseModel):
    """Raw support ticket as received from any ingestion channel."""

    ticket_id: str
    subject: str = ""
    body: str
    customer_email: str
    customer_name: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    channel: Literal["email", "chat", "portal", "api", "phone"] = "email"
    tags: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("body")
    @classmethod
    def body_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Ticket body cannot be empty")
        return v.strip()

    @field_validator("body")
    @classmethod
    def truncate_long_body(cls, v: str) -> str:
        """Protect against extremely large ticket bodies."""
        max_chars = 8000
        if len(v) > max_chars:
            return v[:max_chars] + f"\n[TRUNCATED: {len(v) - max_chars} additional characters omitted]"
        return v

    @field_validator("subject")
    @classmethod
    def default_empty_subject(cls, v: str) -> str:
        """Empty subject is allowed; pipeline will derive one from body."""
        return v.strip()


# ─── Tool Result Models ───────────────────────────────────────────────────────


class ClassificationResult(BaseModel):
    """Output of the classify_ticket tool."""

    category: Category
    subcategory: Optional[str] = None  # e.g. "billing/double-charge"
    priority: Priority
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str  # 1-2 sentence explanation


class SentimentResult(BaseModel):
    """Output of the assess_sentiment tool."""

    sentiment: Sentiment
    tone: str  # "polite", "demanding", "threatening", "desperate", "professional", etc.
    urgency_score: float = Field(ge=0.0, le=1.0)
    key_emotions: List[str] = Field(default_factory=list)
    escalation_language: bool  # True if legal threats, exec mentions, or churn threats detected


class ExtractedEntities(BaseModel):
    """Output of the extract_entities tool."""

    product: Optional[str] = None
    product_version: Optional[str] = None
    error_codes: List[str] = Field(default_factory=list)
    account_id: Optional[str] = None
    order_id: Optional[str] = None
    transaction_id: Optional[str] = None
    mentioned_features: List[str] = Field(default_factory=list)
    affected_environment: Optional[str] = None  # "production", "staging", "development"
    language: str = "en"  # ISO 639-1 language code detected from ticket
    pii_detected: bool = False  # Flag only — never store the PII itself


class RoutingResult(BaseModel):
    """Output of the route_ticket tool."""

    team: str
    queue: str
    sla_hours: int
    assigned_tier: Literal["T1", "T2", "T3", "T4"]
    routing_reason: str
    suggested_assignee_type: Optional[str] = None  # "billing-specialist", "security-analyst"


class EscalationResult(BaseModel):
    """Output of the flag_escalation tool."""

    needs_escalation: bool
    escalation_reason: Optional[str] = None
    escalation_level: Optional[
        Literal["supervisor", "manager", "legal", "security", "executive"]
    ] = None
    flag_tags: List[str] = Field(default_factory=list)
    # Valid tags: "vip", "legal-risk", "churn-risk", "abuse", "security-incident",
    #             "data-breach", "repeat-contact", "media-risk", "regulatory", "spam"
    auto_close_recommendation: bool = False


class DraftResponse(BaseModel):
    """Output of the generate_response tool."""

    subject: str
    body: str  # May use {customer_name} placeholder
    tone: Literal["formal", "empathetic", "technical", "apologetic", "informational"]
    estimated_resolution_time: Optional[str] = None  # e.g. "within 2 hours"
    requires_human_review: bool = False
    review_reason: Optional[str] = None


# ─── Execution Metadata ───────────────────────────────────────────────────────


class AgentMetadata(BaseModel):
    """Tracks agent execution statistics for observability."""

    iterations: int
    tool_calls_made: List[str]
    model_used: str
    processing_time_ms: int
    total_input_tokens: int
    total_output_tokens: int
    errors_encountered: List[str] = Field(default_factory=list)


# ─── Final Assembled Result ───────────────────────────────────────────────────


class TriageResult(BaseModel):
    """Complete triage output for a single ticket."""

    ticket: Ticket
    classification: Optional[ClassificationResult] = None
    sentiment: Optional[SentimentResult] = None
    entities: Optional[ExtractedEntities] = None
    routing: Optional[RoutingResult] = None
    escalation: Optional[EscalationResult] = None
    draft_response: Optional[DraftResponse] = None
    agent_metadata: AgentMetadata
    processed_at: datetime = Field(default_factory=datetime.utcnow)
    success: bool = True
    failure_reason: Optional[str] = None


# ─── Batch Summary ────────────────────────────────────────────────────────────


class BatchSummary(BaseModel):
    """Aggregate statistics for a batch triage run."""

    total_tickets: int
    successful: int
    failed: int
    processing_time_total_ms: int
    priority_distribution: Dict[str, int] = Field(default_factory=dict)
    category_distribution: Dict[str, int] = Field(default_factory=dict)
    escalation_count: int = 0
    auto_close_count: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    results: List[TriageResult] = Field(default_factory=list)
