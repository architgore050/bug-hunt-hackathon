"""Event-level leaderboard policy.

The stage ``leaderboard_mode`` config still shapes published snapshots, but
the event config carries the owner-level decision about whether the
participant board is open for every round:

    {"leaderboard": {"always_visible": true}}

When the flag is on, standings are visible for any stage/round while verdicts,
matched bug codes and per-submission feedback remain gated by the release
markers (``results_published_at`` / ``feedback_released``). The flag is
server-owned event configuration, never client input.
"""

from __future__ import annotations


def always_visible(event_config: dict | None) -> bool:
    """True when the event keeps the participant leaderboard open all rounds.

    Defaults to False: an event that does not opt in keeps the publication
    gate (stage released/final AND results_published_at set).
    """
    board = (event_config or {}).get("leaderboard")
    if not isinstance(board, dict):
        return False
    return board.get("always_visible") is True
