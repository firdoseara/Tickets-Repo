"""
OutputFormatter — Rich terminal display + JSON writing.
"""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from rich.text import Text

from src.models import BatchSummary, TriageResult

console = Console()

PRIORITY_COLORS = {"P1": "bold red", "P2": "orange3", "P3": "yellow", "P4": "dim"}
SENTIMENT_COLORS = {
    "positive": "green", "neutral": "white", "negative": "orange3",
    "frustrated": "yellow", "angry": "bold red",
}


class OutputFormatter:
    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose

    def print_header(self, count: int, source: str) -> None:
        console.print(Panel(
            f"[bold cyan]Ticket Triage Agent[/bold cyan]\n"
            f"Processing [bold]{count}[/bold] tickets from [dim]{source}[/dim]",
            box=box.DOUBLE_EDGE,
        ))

    def print_ticket_detail(self, result: TriageResult) -> None:
        """Print full detail panel for a single ticket (verbose mode)."""
        tid = result.ticket.ticket_id
        status = "[green]OK[/green]" if result.success else "[red]FAILED[/red]"

        lines = [f"[bold]{tid}[/bold]  {status}"]

        if result.classification:
            c = result.classification
            color = PRIORITY_COLORS.get(c.priority.value, "white")
            lines.append(
                f"  Category : {c.category.value}  |  Priority: [{color}]{c.priority.value}[/{color}]"
                f"  (confidence {c.confidence:.0%})"
            )
            lines.append(f"  Reasoning: [dim]{c.reasoning}[/dim]")

        if result.sentiment:
            s = result.sentiment
            sc = SENTIMENT_COLORS.get(s.sentiment.value, "white")
            lines.append(f"  Sentiment: [{sc}]{s.sentiment.value}[/{sc}]  |  Urgency: {s.urgency_score:.0%}")
            if s.escalation_language:
                lines.append("  [bold red]⚠ Escalation language detected[/bold red]")

        if result.routing:
            r = result.routing
            lines.append(f"  Route    : {r.team} → {r.queue}  |  SLA: {r.sla_hours}h  |  Tier: {r.assigned_tier}")

        if result.escalation:
            e = result.escalation
            if e.needs_escalation:
                lines.append(f"  [bold red]ESCALATE → {e.escalation_level}[/bold red]: {e.escalation_reason}")
            if e.flag_tags:
                lines.append(f"  Tags     : {', '.join(e.flag_tags)}")
            if e.auto_close_recommendation:
                lines.append("  [dim]Auto-close recommended[/dim]")

        if result.draft_response:
            d = result.draft_response
            preview = d.body[:200].replace("\n", " ")
            if len(d.body) > 200:
                preview += "…"
            lines.append(f"  Response : [italic]{preview}[/italic]")
            if d.requires_human_review:
                lines.append(f"  [yellow]Human review required: {d.review_reason}[/yellow]")

        if result.failure_reason:
            lines.append(f"  [red]Error: {result.failure_reason}[/red]")

        console.print(Panel("\n".join(lines), box=box.SIMPLE))

    def print_summary_table(self, summary: BatchSummary) -> None:
        """Print the batch summary table."""
        console.print()

        # Stats row
        stats = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
        stats.add_column(style="bold cyan")
        stats.add_column()
        stats.add_row("Tickets processed", str(summary.total_tickets))
        stats.add_row("Successful", f"[green]{summary.successful}[/green]")
        stats.add_row("Failed", f"[red]{summary.failed}[/red]" if summary.failed else "0")
        stats.add_row("Escalations", str(summary.escalation_count))
        stats.add_row("Auto-close", str(summary.auto_close_count))
        stats.add_row("Tokens used", f"{summary.total_input_tokens:,} in / {summary.total_output_tokens:,} out")
        stats.add_row("Total time", f"{summary.processing_time_total_ms / 1000:.1f}s")
        console.print(Panel(stats, title="[bold]Batch Summary[/bold]", box=box.ROUNDED))

        # Per-ticket table
        table = Table(
            title="Triage Results",
            box=box.SIMPLE_HEAD,
            show_lines=False,
            padding=(0, 1),
        )
        table.add_column("Ticket", style="bold")
        table.add_column("Category")
        table.add_column("Priority")
        table.add_column("Sentiment")
        table.add_column("Team")
        table.add_column("SLA")
        table.add_column("Flags")
        table.add_column("Status")

        for r in summary.results:
            tid = r.ticket.ticket_id
            cat = r.classification.category.value if r.classification else "-"
            pri = r.classification.priority.value if r.classification else "-"
            pri_color = PRIORITY_COLORS.get(pri, "white")
            sent = r.sentiment.sentiment.value if r.sentiment else "-"
            sent_color = SENTIMENT_COLORS.get(sent, "white")
            team = r.routing.team if r.routing else "-"
            sla = f"{r.routing.sla_hours}h" if r.routing else "-"
            flags = ", ".join(r.escalation.flag_tags) if r.escalation and r.escalation.flag_tags else ""
            status = "[green]✓[/green]" if r.success else "[red]✗[/red]"

            table.add_row(
                tid,
                cat,
                f"[{pri_color}]{pri}[/{pri_color}]",
                f"[{sent_color}]{sent}[/{sent_color}]",
                team,
                sla,
                f"[yellow]{flags}[/yellow]" if flags else "",
                status,
            )

        console.print(table)
        console.print(
            f"\n[dim]Output saved to: outputs/  "
            f"(per-ticket JSON + summary.json)[/dim]\n"
        )
