"""
Configuration management.

Loads settings from environment variables (via .env) with sensible defaults.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root (two levels up from this file)
_PROJECT_ROOT = Path(__file__).parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


@dataclass
class Config:
    """All runtime configuration in one place."""

    # Anthropic
    api_key: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    model: str = field(default_factory=lambda: os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6"))
    max_tokens: int = field(
        default_factory=lambda: int(os.environ.get("MAX_TOKENS", "4096"))
    )

    # Paths
    project_root: Path = field(default=_PROJECT_ROOT)
    data_dir: Path = field(default=_PROJECT_ROOT / "data")
    outputs_dir: Path = field(default=_PROJECT_ROOT / "outputs")
    routing_rules_path: Path = field(default=_PROJECT_ROOT / "data" / "routing_rules.json")
    sample_tickets_path: Path = field(default=_PROJECT_ROOT / "data" / "sample_tickets.json")

    # Agent behaviour
    max_agent_iterations: int = 20  # Safety ceiling on agentic loop turns
    retry_attempts: int = 3         # API call retries on transient failures
    retry_delay_seconds: float = 2.0

    def validate(self) -> None:
        """Raise ValueError if required settings are missing."""
        if not self.api_key:
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. "
                "Copy .env.example to .env and add your key."
            )
        self.outputs_dir.mkdir(parents=True, exist_ok=True)

    def fast_mode(self) -> "Config":
        """Return a copy configured to use the faster/cheaper Haiku model."""
        import copy
        cfg = copy.copy(self)
        cfg.model = "claude-haiku-3-5"
        return cfg


# Singleton loaded on first import
_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = Config()
    return _config
