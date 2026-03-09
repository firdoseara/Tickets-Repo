#!/usr/bin/env python3
"""
Ticket Triage Automation — CLI entry point.

Usage:
  python main.py run                                  # Process sample tickets
  python main.py run --input tickets.json             # Custom input file
  python main.py run --fast                           # Use Haiku model (faster/cheaper)
  python main.py run --verbose                        # Show per-ticket panels
  python main.py triage --id TKT-001 --subject "..." --body "..." --email "user@co.com"
"""

import argparse
import sys
from pathlib import Path

from rich.console import Console

console = Console()


def cmd_run(args: argparse.Namespace) -> int:
    """Batch-process tickets from a JSON file."""
    from src.config import get_config
    from src.pipeline import TriagePipeline

    cfg = get_config()
    try:
        cfg.validate()
    except ValueError as e:
        console.print(f"[bold red]Configuration error:[/bold red] {e}")
        return 1

    if args.fast:
        cfg = cfg.fast_mode()
        console.print("[dim]Fast mode: using claude-haiku-3-5[/dim]")

    input_path = Path(args.input) if args.input else None
    pipeline = TriagePipeline(cfg)

    try:
        pipeline.run(input_path=input_path, verbose=args.verbose)
        return 0
    except FileNotFoundError as e:
        console.print(f"[bold red]File not found:[/bold red] {e}")
        return 1
    except Exception as e:
        console.print(f"[bold red]Pipeline error:[/bold red] {e}")
        return 1


def cmd_triage(args: argparse.Namespace) -> int:
    """Triage a single ticket provided via CLI flags."""
    from src.config import get_config
    from src.pipeline import TriagePipeline
    from src.output import OutputFormatter

    cfg = get_config()
    try:
        cfg.validate()
    except ValueError as e:
        console.print(f"[bold red]Configuration error:[/bold red] {e}")
        return 1

    pipeline = TriagePipeline(cfg)
    formatter = OutputFormatter(verbose=True)

    ticket_data = {
        "ticket_id": args.id,
        "subject": args.subject or "",
        "body": args.body,
        "customer_email": args.email,
        "customer_name": args.name,
        "channel": args.channel,
    }

    try:
        result = pipeline.triage_single(ticket_data)
        formatter.print_ticket_detail(result)
        console.print(f"[dim]Saved to outputs/{args.id}.json[/dim]")
        return 0
    except Exception as e:
        console.print(f"[bold red]Triage error:[/bold red] {e}")
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python main.py",
        description="Agentic support ticket triage pipeline powered by Claude.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # ── run ──────────────────────────────────────────────────────────────────
    run_p = sub.add_parser("run", help="Process a batch of tickets from a JSON file.")
    run_p.add_argument(
        "--input", "-i",
        metavar="PATH",
        help="Path to input JSON file (default: data/sample_tickets.json)",
    )
    run_p.add_argument(
        "--fast",
        action="store_true",
        help="Use claude-haiku-3-5 instead of claude-sonnet-4-6 (faster, less accurate).",
    )
    run_p.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Print detailed panel for each ticket after processing.",
    )
    run_p.set_defaults(func=cmd_run)

    # ── triage ───────────────────────────────────────────────────────────────
    tri_p = sub.add_parser("triage", help="Triage a single ticket from the command line.")
    tri_p.add_argument("--id", required=True, metavar="TICKET_ID", help="Ticket ID, e.g. TKT-001")
    tri_p.add_argument("--subject", default="", metavar="SUBJECT")
    tri_p.add_argument("--body", required=True, metavar="BODY", help="Ticket body text.")
    tri_p.add_argument("--email", required=True, metavar="EMAIL", help="Customer email.")
    tri_p.add_argument("--name", default=None, metavar="NAME", help="Customer name (optional).")
    tri_p.add_argument(
        "--channel",
        default="email",
        choices=["email", "chat", "portal", "api", "phone"],
    )
    tri_p.set_defaults(func=cmd_triage)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
