"""
TriageAgent — the core agentic loop.

Uses Claude with tool_use to process a single ticket through the full
6-step triage pipeline. Each tool result feeds back into the conversation
so Claude can make informed decisions at each step.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List

import anthropic

from src.config import Config
from src.models import (
    AgentMetadata,
    ClassificationResult,
    DraftResponse,
    EscalationResult,
    ExtractedEntities,
    RoutingResult,
    SentimentResult,
    Ticket,
    TriageResult,
)
from src.tools import TOOL_SCHEMAS, dispatch_tool

SYSTEM_PROMPT = """You are an expert support ticket triage agent. Your job is to process each support ticket through a precise 6-step pipeline using the tools provided.

## Mandatory Tool Calling Order

You MUST call all 6 tools in this exact order for every ticket:

1. classify_ticket    — Determine category and priority (P1-P4)
2. assess_sentiment   — Analyse emotional tone and urgency
3. extract_entities   — Pull structured data (IDs, error codes, language, PII flag)
4. route_ticket       — Assign team, queue, SLA, and support tier
5. flag_escalation    — Check escalation triggers and apply flag tags
6. generate_response  — Draft the customer-facing reply

Never skip a step. Never call tools out of order. Each step's output informs the next.

## Key Principles

- **Accuracy over speed**: Read the full ticket carefully before classifying.
- **Err toward higher priority**: When uncertain between P2 and P3, choose P2.
- **Detect language**: Always identify the ticket language in extract_entities.
- **PII safety**: If you see credit card numbers, SSNs, passwords — flag pii_detected=True, never repeat the values.
- **Spam**: If the ticket is clearly spam or phishing, classify as spam/P4, flag 'abuse', recommend auto-close, and write no real response.
- **Non-English tickets**: Respond in the same language as the ticket in generate_response.

After all 6 tools complete, output a brief plain-text summary of the triage result (2-3 sentences).
"""


class TriageAgent:
    """Runs the agentic triage loop for a single ticket."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.client = anthropic.Anthropic(api_key=config.api_key)

    def triage(self, ticket: Ticket) -> TriageResult:
        """
        Process one ticket through the full 6-step agentic pipeline.

        Returns a TriageResult regardless of success/failure — partial results
        are preserved so the pipeline can continue with other tickets.
        """
        start_ms = int(time.time() * 1000)
        messages: List[Dict[str, Any]] = [
            {
                "role": "user",
                "content": self._build_user_message(ticket),
            }
        ]

        # Accumulated intermediate results
        classification: ClassificationResult | None = None
        sentiment: SentimentResult | None = None
        entities: ExtractedEntities | None = None
        routing: RoutingResult | None = None
        escalation: EscalationResult | None = None
        draft_response: DraftResponse | None = None

        tool_calls_made: List[str] = []
        total_input_tokens = 0
        total_output_tokens = 0
        errors: List[str] = []
        iterations = 0

        try:
            while iterations < self.config.max_agent_iterations:
                iterations += 1

                response = self._call_api_with_retry(messages)
                total_input_tokens += response.usage.input_tokens
                total_output_tokens += response.usage.output_tokens

                # Collect tool uses from this response
                tool_uses = [b for b in response.content if b.type == "tool_use"]
                text_blocks = [b for b in response.content if b.type == "text"]

                # Append assistant turn
                messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "end_turn":
                    # Claude is done — no more tool calls
                    break

                if response.stop_reason == "tool_use":
                    # Process each tool call and collect results
                    tool_results = []
                    for tool_use in tool_uses:
                        tool_name = tool_use.name
                        tool_input = tool_use.input
                        tool_calls_made.append(tool_name)

                        raw_result = dispatch_tool(tool_name, tool_input)
                        result_dict = json.loads(raw_result)

                        # Hydrate intermediate models from successful tool calls
                        if result_dict.get("status") == "ok":
                            if tool_name == "classify_ticket":
                                classification = ClassificationResult(**result_dict["classification"])
                            elif tool_name == "assess_sentiment":
                                sentiment = SentimentResult(**result_dict["sentiment"])
                            elif tool_name == "extract_entities":
                                entities = ExtractedEntities(**result_dict["entities"])
                            elif tool_name == "route_ticket":
                                routing = RoutingResult(**result_dict["routing"])
                            elif tool_name == "flag_escalation":
                                escalation = EscalationResult(**result_dict["escalation"])
                            elif tool_name == "generate_response":
                                draft_response = DraftResponse(**result_dict["draft_response"])
                        else:
                            errors.append(f"{tool_name}: {result_dict.get('message', 'unknown error')}")

                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": tool_use.id,
                            "content": raw_result,
                        })

                    messages.append({"role": "user", "content": tool_results})
                    continue

                # Any other stop reason — break safely
                break

        except Exception as exc:
            errors.append(f"Agent loop error: {exc}")
            success = False
            failure_reason = str(exc)
        else:
            success = len(errors) == 0 or (
                # Partial success: if we at least got classification, consider it successful
                classification is not None
            )
            failure_reason = "; ".join(errors) if errors else None

        elapsed_ms = int(time.time() * 1000) - start_ms

        return TriageResult(
            ticket=ticket,
            classification=classification,
            sentiment=sentiment,
            entities=entities,
            routing=routing,
            escalation=escalation,
            draft_response=draft_response,
            agent_metadata=AgentMetadata(
                iterations=iterations,
                tool_calls_made=tool_calls_made,
                model_used=self.config.model,
                processing_time_ms=elapsed_ms,
                total_input_tokens=total_input_tokens,
                total_output_tokens=total_output_tokens,
                errors_encountered=errors,
            ),
            success=success,
            failure_reason=failure_reason,
        )

    # ─── Private helpers ──────────────────────────────────────────────────────

    def _build_user_message(self, ticket: Ticket) -> str:
        """Format a ticket into the user message Claude will receive."""
        subject = ticket.subject or "(no subject)"
        name = ticket.customer_name or "Customer"
        lines = [
            f"## Support Ticket: {ticket.ticket_id}",
            f"**From:** {name} <{ticket.customer_email}>",
            f"**Channel:** {ticket.channel}",
            f"**Submitted:** {ticket.created_at.strftime('%Y-%m-%d %H:%M UTC')}",
            f"**Subject:** {subject}",
            "",
            "**Body:**",
            ticket.body,
        ]
        if ticket.tags:
            lines.append(f"\n**Tags:** {', '.join(ticket.tags)}")
        if ticket.metadata:
            lines.append(f"**Metadata:** {json.dumps(ticket.metadata)}")
        lines.append(
            "\n---\nPlease triage this ticket now using all 6 tools in order."
        )
        return "\n".join(lines)

    def _call_api_with_retry(self, messages: List[Dict[str, Any]]) -> Any:
        """Call the Anthropic API with exponential-backoff retries."""
        import time as _time

        last_exc: Exception | None = None
        for attempt in range(self.config.retry_attempts):
            try:
                return self.client.messages.create(
                    model=self.config.model,
                    max_tokens=self.config.max_tokens,
                    system=SYSTEM_PROMPT,
                    tools=TOOL_SCHEMAS,
                    messages=messages,
                )
            except (anthropic.RateLimitError, anthropic.APIStatusError) as exc:
                last_exc = exc
                if attempt < self.config.retry_attempts - 1:
                    delay = self.config.retry_delay_seconds * (2 ** attempt)
                    _time.sleep(delay)
        raise last_exc  # type: ignore[misc]
