"""Interpretation-robustness matrix for the deterministic matcher.

Each row is one way a legitimate student report can differ from the stored
ground truth: a line offset, a wider or narrower range, a secondary file, a
different spelling of an alias, a category from the same family, or a defect
that is real but has no ground-truth entry at all.

The pinned outcome is what the pipeline does today. "needs_review" is a
SUCCESS for tolerance: a human decides, and the report is never auto-penalized.
"accept_full" additionally requires location, category and alias evidence, so
the vague-report rows below prove the anti-gaming gate still holds. Only the
structural rows (oversized span, missing file, thin unmatched text) reject.
"""

from __future__ import annotations

import pytest
from app.matching import GtBugView, GtLocation, decide, decide_multi

RULES = {"max_span": 25, "location_tolerance_lines": 2, "min_description_chars": 20}

ALIASES = [("wrong row", 1.0), ("off by one", 0.8), ("row mismatch", 0.6)]


def _bug(*, aliases=None, category: str = "logic") -> GtBugView:
    return GtBugView(
        bug_id="bug-id",
        code="TEST-BUG",
        points=30,
        category=category,
        severity="high",
        root_cause_group="test-group",
        aliases=aliases if aliases is not None else list(ALIASES),
        locations=[
            GtLocation("src/handler.py", 10, 12, True),
            GtLocation("src/query.py", 30, 32, False),
        ],
    )


def _report(**overrides) -> dict:
    report = {
        "file_path": "src/handler.py",
        "line_start": 10,
        "line_end": 12,
        "category": "logic",
        "title": "Unexpected behavior in handler",
        "description": "The wrong row identifier is passed to the query.",
        "evidence": "",
    }
    report.update(overrides)
    return report


# (scenario, report overrides, expected outcome)
SINGLE_MATRIX = [
    ("exact anchor", {}, "accept_full"),
    ("line offset inside tolerance", {"line_start": 12, "line_end": 14}, "accept_full"),
    ("line offset at range edge", {"line_start": 14, "line_end": 16}, "accept_full"),
    ("line offset beyond tolerance", {"line_start": 15, "line_end": 17}, "needs_review"),
    ("line offset far away", {"line_start": 24, "line_end": 26}, "needs_review"),
    ("range encloses anchor", {"line_start": 8, "line_end": 16}, "accept_full"),
    ("single line inside anchor", {"line_start": 11, "line_end": 11}, "accept_full"),
    ("range just before anchor", {"line_start": 5, "line_end": 7}, "needs_review"),
    ("secondary ground-truth file", {"file_path": "src/query.py", "line_start": 31, "line_end": 33}, "accept_full"),
    ("other file, alias text", {"file_path": "src/other.py"}, "needs_review"),
    (
        "other file, no alias",
        {
            "file_path": "src/other.py",
            "description": "The request writes through an identifier that belongs to a different record.",
        },
        "needs_review",
    ),
    (
        "category in the same family",
        {"category": "error_handling", "description": "The request writes through a different record identifier."},
        "needs_review",
    ),
    (
        "category outside the family",
        {"category": "injection", "description": "The request writes through a different record identifier."},
        "accept_partial",
    ),
    (
        "semantic paraphrase, no alias",
        {"description": "The identifier used to fetch the note is taken from a different record entirely."},
        "needs_review",
    ),
    (
        "vague report at the exact anchor",
        {"description": "There is a bug on this line, please check it."},
        "needs_review",
    ),
    (
        "vague report at the exact anchor, long",
        {"description": "Something looks wrong around here and I think the values are mixed up somewhere."},
        "needs_review",
    ),
    (
        "thin unmatched text",
        {"file_path": "src/other.py", "title": "", "description": "broken", "evidence": ""},
        "reject_invalid",
    ),
    ("span over the cap", {"line_start": 1, "line_end": 30}, "reject_invalid"),
    ("missing file", {"file_path": ""}, "reject_invalid"),
]


@pytest.mark.parametrize(("scenario", "overrides", "expected"), SINGLE_MATRIX, ids=[row[0] for row in SINGLE_MATRIX])
def test_single_location_interpretation_matrix(scenario, overrides, expected):
    decision = decide(_report(**overrides), [_bug()], RULES, set())
    assert decision.outcome == expected, f"{scenario}: {decision}"
    if expected == "reject_invalid":
        assert decision.bug is None
    # A plausible report is never auto-penalized for being an interpretation.
    if expected == "needs_review":
        assert decision.outcome != "reject_invalid"


def test_no_candidates_routes_a_plausible_report_to_review():
    decision = decide(_report(file_path="src/unknown.py"), [], RULES, set())
    assert decision.outcome == "needs_review"
    assert decision.bug is None


def test_awarded_unit_is_duplicate_only_when_the_report_is_credible():
    exact = decide(_report(), [_bug()], RULES, {"TEST-BUG"})
    assert exact.outcome == "duplicate"

    unrelated = decide(
        _report(line_start=90, line_end=92, description="x" * 40, category="other", title=""),
        [_bug()],
        RULES,
        {"TEST-BUG"},
    )
    # Same file as an already-awarded unit but zero evidence: this may be a
    # real unplanted finding, so it goes to review instead of being swallowed.
    assert unrelated.outcome == "needs_review"
    assert unrelated.bug is None


def test_zero_evidence_candidate_is_not_named_as_the_match():
    decision = decide(
        _report(file_path="src/handler.py", line_start=90, line_end=92, description="x" * 40, title=""),
        [_bug()],
        RULES,
        set(),
    )
    assert decision.outcome == "needs_review"
    assert decision.bug is None
    assert decision.features.location_score == 0.0
    assert decision.features.alias_evidence == 0.0


def test_camel_case_and_punctuation_variants_hit_the_same_alias():
    bug = _bug(aliases=[("normalize subject", 1.0)])
    for text in (
        "normalizeSubject drops the label",
        "normalize_subject drops the label",
        "normalize-subject drops the label",
    ):
        decision = decide(_report(description=text), [bug], RULES, set())
        assert decision.outcome == "accept_full", text
        assert decision.features.alias_evidence == 1.0


def test_title_participates_in_alias_matching():
    bug = _bug(aliases=[("sql injection", 1.0)])
    decision = decide(
        _report(title="SQL injection in search", description="The query is built unsafely."),
        [bug],
        RULES,
        set(),
    )
    assert decision.outcome == "accept_full"
    assert decision.features.alias_evidence == 1.0


def test_acronym_camel_case_hits_the_spaced_alias():
    bug = _bug(aliases=[("sql injection", 1.0)])
    for text in ("SQLInjection reaches the filter", "sql_injection reaches the filter"):
        decision = decide(_report(description=text), [bug], RULES, set())
        assert decision.outcome == "accept_full", text
        assert decision.features.alias_evidence == 1.0


def test_single_line_report_without_line_end_is_treated_as_that_line():
    # Legacy payload: only line_start is present. It should score as the line
    # it names, not as a range ending ten lines earlier.
    decision = decide(_report(line_start=10, line_end=0), [_bug()], RULES, set())
    assert decision.outcome == "accept_full"
    assert decision.features.location_score == 1.0


def test_vague_report_never_earns_a_full_accept_even_with_exact_location():
    for text in (
        "There is a bug here.",
        "Something is wrong with this code, please look at it.",
        "This line looks suspicious and probably has a mistake.",
    ):
        decision = decide(_report(description=text, title=""), [_bug()], RULES, set())
        assert decision.outcome != "accept_full", text


MULTI_MATRIX = [
    (
        "both canonical locations",
        [
            {"file_path": "src/handler.py", "line_start": 10, "line_end": 12},
            {"file_path": "src/query.py", "line_start": 30, "line_end": 32},
        ],
        "accept_full",
    ),
    (
        "both locations offset inside tolerance",
        [
            {"file_path": "src/handler.py", "line_start": 12, "line_end": 14},
            {"file_path": "src/query.py", "line_start": 32, "line_end": 34},
        ],
        "accept_full",
    ),
    (
        "one canonical location only",
        [
            {"file_path": "src/handler.py", "line_start": 10, "line_end": 12},
            {"file_path": "src/other.py", "line_start": 1, "line_end": 2},
        ],
        "needs_review",
    ),
    (
        "same location repeated",
        [
            {"file_path": "src/handler.py", "line_start": 10, "line_end": 12},
            {"file_path": "src/handler.py", "line_start": 10, "line_end": 12},
        ],
        "needs_review",
    ),
    (
        "no location evidence",
        [{"file_path": "src/other.py", "line_start": 1, "line_end": 2}],
        "needs_review",
    ),
]


@pytest.mark.parametrize(("scenario", "locations", "expected"), MULTI_MATRIX, ids=[row[0] for row in MULTI_MATRIX])
def test_multi_location_interpretation_matrix(scenario, locations, expected):
    decision = decide_multi(locations, "wrong row mismatch", "logic", [_bug()], RULES, set())
    assert decision.outcome == expected, f"{scenario}: {decision}"


def test_multi_location_awarded_unit_is_duplicate_only_with_credible_coverage():
    both = [
        {"file_path": "src/handler.py", "line_start": 10, "line_end": 12},
        {"file_path": "src/query.py", "line_start": 30, "line_end": 32},
    ]
    assert decide_multi(both, "wrong row mismatch", "logic", [_bug()], RULES, {"TEST-BUG"}).outcome == "duplicate"

    weak = [{"file_path": "src/other.py", "line_start": 1, "line_end": 2}]
    decision = decide_multi(weak, "x" * 40, "other", [_bug()], RULES, {"TEST-BUG"})
    assert decision.outcome == "needs_review"
    assert decision.bug is None


def test_multi_location_no_candidates_is_review_not_reject():
    decision = decide_multi(
        [{"file_path": "src/handler.py", "line_start": 10, "line_end": 12}],
        "wrong row",
        "logic",
        [],
        RULES,
        set(),
    )
    assert decision.outcome == "needs_review"
    assert decision.bug is None
