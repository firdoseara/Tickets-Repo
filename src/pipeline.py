"""
TriagePipeline — batch orchestration.

Loads tickets from a JSON file, runs each through TriageAgent,
saves per-ticket JSON output, and returns a BatchSummary.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn, TimeElapsedColumn

from src.agent import TriageAgent
from src.config import Config
from src.models import BatchSummary, Ticket, TriageResult
import time


class TriagePipeline:
    """Orchestrates batch ticket triage: load → triage → save → summarise."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.agent = TriageAgent(config)

    def run(self, input_path: Path | None = None, verbose: bool = False) -> BatchSummary:
        """
        Run the full triage pipeline on a batch of tickets.

        Args:
            input_path: Path to JSON file containing ticket list.
                        Defaults to data/sample_tickets.json.
            verbose:    Print per-ticket detail panels to terminal.

        Returns:
            BatchSummary with all results and aggregate statistics.
        """
        from src.output import OutputFormatter
        formatter = OutputFormatter(verbose=verbose)

        source = input_path or self.config.sample_tickets_path
        tickets = self._load_tickets(source)
        formatter.print_header(len(tickets), str(source))

        results: List[TriageResult] = []
        pipeline_start = int(__import__("time").time() * 1000)

        with Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
        ) as progress:
            task = progress.add_task("Triaging tickets...", total=len(tickets))

            for ticket in tickets:
                progress.update(task, description=f"[bold blue]Processing {ticket.ticket_id}...")
                result = self.agent.triage(ticket)
                results.append(result)
                self._save_result(result)
                if verbose:
                    formatter.print_ticket_detail(result)
                progress.advance(task)

        total_ms = int(__import__("time").time() * 1000) - pipeline_start
        summary = self._build_summary(results, total_ms)
        self._save_summary(summary)
        formatter.print_summary_table(summary)
        return summary

    def triage_single(self, ticket_data: dict) -> TriageResult:
        """Triage a single ticket dict and save result. Used by CLI `triage` subcommand."""
        ticket = Ticket(**ticket_data)
        result = self.agent.triage(ticket)
        self._save_result(result)
        return result

    # ─── helpers ──────────────────────────────────────────────────────────────

    def _load_tickets(self, path: Path) -> List[Ticket]:
        """Load and validate tickets from a JSON file."""
        if not path.exists():
            raise FileNotFoundError(f"Ticket input file not found: {path}")
        with open(path) as f:
            raw = json.load(f)
        if not isinstance(raw, list):
            raise ValueError(f"Expected a JSON array of tickets in {path}")
        tickets: List[Ticket] = []
        for i, item in enumerate(raw):
            try:
                tickets.append(Ticket(**item))
            except Exception as exc:
                print(f"[WARN] Skipping ticket at index {i}: {exc}")
        return tickets

    def _save_result(self, result: TriageResult) -> None:
        """Write a single TriageResult to outputs/<ticket_id>.json."""
        out_path = self.config.outputs_dir / f"{result.ticket.ticket_id}.json"
        out_path.write_text(
            result.model_dump_json(indent=2, mode="json"),
            encoding="utf-8",
        )

    def _save_summary(self, summary: BatchSummary) -> None:
        """Write the BatchSummary to outputs/summary.json."""
        out_path = self.config.outputs_dir / "summary.json"
        out_path.write_text(
            summary.model_dump_json(indent=2, mode="json"),
            encoding="utf-8",
        )

    def _build_summary(self, results: List[TriageResult], total_ms: int) -> BatchSummary:
        """Aggregate results into a BatchSummary."""
        priority_dist: dict = {}
        category_dist: dict = {}
        escalation_count = 0
        auto_close_count = 0
        total_in = 0
        total_out = 0

        for r in results:
            if r.classification:
                p = r.classification.priority.value
                priority_dist[p] = priority_dist.get(p, 0) + 1
                c = r.classification.category.value
                category_dist[c] = category_dist.get(c, 0) + 1
            if r.escalation and r.escalation.needs_escalation:
                escalation_count += 1
            if r.escalation and r.escalation.auto_close_recommendation:
                auto_close_count += 1
            total_in += r.agent_metadata.total_input_tokens
            total_out += r.agent_metadata.total_output_tokens

        successful = sum(1 for r in results if r.success)
        return BatchSummary(
            total_tickets=len(results),
            successful=successful,
            failed=len(results) - successful,
            processing_time_total_ms=total_ms,
            priority_distribution=priority_dist,
            category_distribution=category_dist,
            escalation_count=escalation_count,
            auto_close_count=auto_close_count,
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            results=results,
        )
