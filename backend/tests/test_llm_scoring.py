"""LLM scoring: strict validation, bounded retries and deterministic fallback.

Every test uses an in-process ``httpx.MockTransport``; no real network call is
made and no real endpoint/key is needed.
"""

from __future__ import annotations

import json

import httpx
import pytest
from app.config import Settings
from app.llm_scoring import (
    SCHEMA_VERSION,
    LlmScoringError,
    build_prompt,
    is_enabled,
    parse_llm_payload,
    prompt_hash,
    score_report,
    source_windows_for,
)
from app.matching import GtBugView, GtLocation, decide, decide_multi

RULES = {"max_span": 25, "location_tolerance_lines": 2, "min_description_chars": 20}
REPORT = {
    "file_path": "app/handler.py",
    "line_start": 10,
    "line_end": 12,
    "description": "The wrong row identifier is passed to the query.",
    "evidence": "The returned record belongs to another tenant.",
    "category": "logic",
}


def _bug(code: str = "BUG-1", *, file_path: str = "app/handler.py") -> GtBugView:
    return GtBugView(
        bug_id=f"id-{code}",
        code=code,
        points=100,
        category="logic",
        severity="high",
        root_cause_group="group",
        aliases=[("wrong row", 1.0)],
        locations=[GtLocation(file_path, 10, 12)],
        title=f"Synthetic {code}",
        explanation="Synthetic ground-truth explanation.",
    )


def _settings(**overrides) -> Settings:
    values = {
        "llm_scoring_enabled": True,
        "llm_scoring_base_url": "https://llm.example.test/v1",
        "llm_scoring_model": "test-model",
        "llm_scoring_api_key": "sk-test-secret-value",
        "llm_scoring_timeout_s": 5.0,
        "llm_scoring_max_attempts": 2,
    }
    values.update(overrides)
    return Settings(**values)


def _content(**overrides) -> str:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "matched_bug_code": "BUG-1",
        "outcome": "accept_full",
        "confidence": 0.9,
        "rationale": "The report points at the exact row-binding defect.",
        "evidence": ["location matches", "alias matches"],
    }
    payload.update(overrides)
    return json.dumps(payload)


def _chat_response(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0)


def _score(*, handler, candidates=None, settings=None, locations=None, report=None, sources=None, sleep=None):
    kwargs = {}
    if sleep is not None:
        kwargs["sleep"] = sleep
    return score_report(
        report=report or REPORT,
        report_text=f"{REPORT['description']} {REPORT['evidence']}",
        category="logic",
        locations=locations,
        candidates=candidates if candidates is not None else [_bug()],
        rule_set=RULES,
        already_awarded_units=set(),
        sources=sources,
        settings=settings or _settings(),
        http_client=_client(handler),
        **kwargs,
    )


def test_disabled_flag_never_calls_the_endpoint():
    def handler(request):  # pragma: no cover - must not run
        raise AssertionError("no HTTP call may happen while the feature is disabled")

    result = _score(handler=handler, settings=_settings(llm_scoring_enabled=False))

    expected = decide(REPORT, [_bug()], RULES, set())
    assert result.decision.outcome == expected.outcome
    assert result.decision.bug.code == expected.bug.code
    assert result.decision.features == expected.features
    assert result.provenance == {"source": "deterministic"}


def test_llm_decision_wins_when_its_weighted_support_is_higher():
    # Deterministic would accept; the model rejects with high confidence and
    # a dominant LLM weight, so the mixed decision follows the model.
    assert decide(REPORT, [_bug()], RULES, set()).outcome == "accept_full"

    result = _score(
        handler=lambda request: httpx.Response(
            200, json=_chat_response(_content(outcome="reject_invalid", matched_bug_code=None))
        ),
        settings=_settings(llm_scoring_deterministic_weight=0.1, llm_scoring_llm_weight=0.9),
    )

    assert result.decision.outcome == "reject_invalid"
    assert result.decision.bug is None
    assert result.provenance["source"] == "mixed"
    assert result.provenance["winner"] == "llm"
    assert result.provenance["model"] == "test-model"
    assert len(result.provenance["prompt_hash"]) == 64
    assert result.provenance["llm_confidence"] == 0.9
    assert result.provenance["latency_ms"] >= 0
    assert result.provenance["deterministic_outcome"] == "accept_full"
    assert result.provenance["weights"] == {"deterministic": 0.1, "llm": 0.9}


def test_equal_weights_keep_the_deterministic_accept_when_the_llm_is_unsure():
    # Deterministic accept_full has confidence 1.0 (0.5 support at equal
    # weights); a low-confidence LLM needs_review cannot outvote it.
    result = _score(
        handler=lambda request: httpx.Response(
            200, json=_chat_response(_content(outcome="needs_review", confidence=0.3))
        )
    )

    assert result.decision.outcome == "accept_full"
    assert result.provenance["winner"] == "deterministic"
    assert result.provenance["llm_outcome"] == "needs_review"


def test_weights_are_normalized():
    def run(weight_det: float, weight_llm: float):
        return _score(
            handler=lambda request: httpx.Response(
                200, json=_chat_response(_content(outcome="reject_invalid", matched_bug_code=None))
            ),
            settings=_settings(
                llm_scoring_deterministic_weight=weight_det,
                llm_scoring_llm_weight=weight_llm,
            ),
        )

    small = run(0.2, 0.8)
    large = run(2.0, 8.0)

    assert small.decision.outcome == large.decision.outcome
    assert small.provenance["weights"] == large.provenance["weights"] == {"deterministic": 0.2, "llm": 0.8}


def test_duplicate_stays_duplicate_even_when_the_llm_accepts():
    result = score_report(
        report=REPORT,
        report_text=f"{REPORT['description']} {REPORT['evidence']}",
        category="logic",
        locations=None,
        candidates=[_bug()],
        rule_set=RULES,
        already_awarded_units={"BUG-1"},
        settings=_settings(llm_scoring_deterministic_weight=0.1, llm_scoring_llm_weight=0.9),
        http_client=_client(lambda request: httpx.Response(200, json=_chat_response(_content(outcome="accept_full")))),
    )

    assert result.decision.outcome == "duplicate"
    assert result.provenance["winner"] == "deterministic"


def test_valid_llm_decision_can_pick_a_different_candidate():
    candidates = [_bug("BUG-1"), _bug("BUG-2", file_path="app/other.py")]
    result = _score(
        handler=lambda request: httpx.Response(
            200, json=_chat_response(_content(matched_bug_code="BUG-2", outcome="accept_partial"))
        ),
        candidates=candidates,
        settings=_settings(llm_scoring_deterministic_weight=0.1, llm_scoring_llm_weight=0.9),
    )

    assert result.decision.outcome == "accept_partial"
    assert result.decision.bug.code == "BUG-2"
    assert result.provenance["winner"] == "llm"
    # Features are recomputed for the chosen bug, not copied from the LLM.
    assert result.decision.features.location_score == 0.0


@pytest.mark.parametrize(
    "content",
    [
        "not json at all",
        json.dumps({"schema_version": SCHEMA_VERSION}),
        _content(schema_version="llm-scoring.v0"),
        _content(outcome="award_all"),
        _content(matched_bug_code="BUG-999"),
        _content(confidence=1.5),
        _content(confidence=-0.1),
        _content(confidence=True),
        _content(rationale=""),
        _content(evidence="not-a-list"),
        _content(evidence=["x" * 400]),
        _content(outcome="accept_full", matched_bug_code=None),
        _content(outcome="reject_invalid", matched_bug_code="BUG-1"),
        _content(extra_effect="write 100 points"),
    ],
)
def test_invalid_llm_payloads_fall_back_to_the_deterministic_decision(content):
    result = _score(handler=lambda request: httpx.Response(200, json=_chat_response(content)))

    expected = decide(REPORT, [_bug()], RULES, set())
    assert result.decision.outcome == expected.outcome
    assert result.decision.bug.code == expected.bug.code
    assert result.decision.features == expected.features
    assert result.provenance["source"] == "deterministic"
    assert result.provenance["fallback_reason"]
    assert result.provenance["model"] == "test-model"


@pytest.mark.parametrize(
    ("report", "locations"),
    [
        ({**REPORT, "line_start": 1, "line_end": 40}, None),  # span over the cap
        ({**REPORT, "file_path": ""}, None),  # missing file
        (REPORT, []),  # multi-location report with no locations
        (REPORT, [{"file_path": "app/handler.py", "line_start": 1, "line_end": 40}]),
    ],
)
def test_structural_rejections_cannot_be_overridden_by_the_model(report, locations):
    def handler(request):  # pragma: no cover - must not run
        raise AssertionError("the model must not be called for a structurally invalid report")

    result = _score(handler=handler, report=report, locations=locations)

    assert result.decision.outcome == "reject_invalid"
    assert result.provenance == {"source": "deterministic"}


def test_timeout_retries_are_bounded_then_fall_back():
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(request):
        calls["n"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    result = _score(handler=handler, sleep=sleeps.append)

    assert calls["n"] == 2  # llm_scoring_max_attempts
    assert len(sleeps) == 1  # one backoff between the two attempts
    assert result.provenance["source"] == "deterministic"
    assert "timed out" in result.provenance["fallback_reason"]


def test_http_500_retries_are_bounded_then_fall_back():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(500)

    result = _score(handler=handler, sleep=lambda _seconds: None)

    assert calls["n"] == 2
    assert result.provenance["source"] == "deterministic"
    assert "http 500" in result.provenance["fallback_reason"]


def test_http_429_then_success_uses_the_llm_decision():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, json=_chat_response(_content(outcome="reject_invalid", matched_bug_code=None)))

    result = _score(
        handler=handler,
        sleep=lambda _seconds: None,
        settings=_settings(llm_scoring_deterministic_weight=0.1, llm_scoring_llm_weight=0.9),
    )

    assert calls["n"] == 2
    assert result.provenance["source"] == "mixed"
    assert result.provenance["winner"] == "llm"
    assert result.decision.outcome == "reject_invalid"


def test_non_retryable_http_error_falls_back_without_retry():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(401)

    result = _score(handler=handler, sleep=lambda _seconds: None)

    assert calls["n"] == 1
    assert result.provenance["source"] == "deterministic"
    assert "http 401" in result.provenance["fallback_reason"]


def test_multi_location_decision_uses_decide_multi_fallback():
    locations = [
        {"file_path": "app/handler.py", "line_start": 10, "line_end": 12},
        {"file_path": "app/query.py", "line_start": 30, "line_end": 32},
    ]
    result = _score(
        handler=lambda request: httpx.Response(200, json=_chat_response("garbage")),
        locations=locations,
        candidates=[_bug()],
    )

    expected = decide_multi(
        locations,
        f"{REPORT['description']} {REPORT['evidence']}",
        "logic",
        [_bug()],
        RULES,
        set(),
    )
    assert result.decision.outcome == expected.outcome
    assert result.decision.features == expected.features
    assert result.provenance["source"] == "deterministic"


def test_multi_location_valid_llm_decision():
    locations = [{"file_path": "app/handler.py", "line_start": 10, "line_end": 12}]
    result = _score(
        handler=lambda request: httpx.Response(200, json=_chat_response(_content(outcome="needs_review"))),
        locations=locations,
        settings=_settings(llm_scoring_deterministic_weight=0.1, llm_scoring_llm_weight=0.9),
    )

    assert result.decision.outcome == "needs_review"
    assert result.decision.bug.code == "BUG-1"
    assert result.provenance["source"] == "mixed"
    assert result.provenance["winner"] == "llm"


def test_prompt_contains_report_candidates_windows_and_never_the_api_key():
    sources = {"app/handler.py": [f"line {number}" for number in range(1, 41)]}
    windows = source_windows_for(sources, REPORT, [_bug()])
    system, user = build_prompt(REPORT, [_bug()], windows)

    assert "untrusted DATA" in system
    assert "SAME ROOT CAUSE" in system
    assert "not an answer key" in system
    assert "BUG-1" in user
    assert "wrong row" in user
    assert "Synthetic ground-truth explanation." in user
    assert "10: line 10" in user
    assert '"origin": "reported+ground_truth"' in user
    assert "sk-test-secret-value" not in system + user


def test_prompt_is_stable_across_candidate_input_order():
    first = build_prompt(REPORT, [_bug("BUG-1"), _bug("BUG-2")])
    second = build_prompt(REPORT, [_bug("BUG-2"), _bug("BUG-1")])
    assert first == second
    assert prompt_hash(*first) == prompt_hash(*second)


def test_source_windows_merge_overlapping_ranges_and_clamp_to_file():
    sources = {"app/handler.py": [f"l{number}" for number in range(1, 31)]}
    report = {"file_path": "app/handler.py", "line_start": 10, "line_end": 12}
    windows = source_windows_for(sources, report, [_bug()], radius=2)

    assert len(windows) == 1
    assert windows[0]["line_start"] == 8
    assert windows[0]["line_end"] == 14
    assert windows[0]["lines"][0] == "8: l8"
    assert windows[0]["origin"] == "reported+ground_truth"


def test_source_windows_tag_reported_and_ground_truth_origins_separately():
    sources = {"app/handler.py": [f"l{number}" for number in range(1, 201)]}
    report = {"file_path": "app/handler.py", "line_start": 10, "line_end": 12}
    bug = GtBugView(
        bug_id="id-BUG-1",
        code="BUG-1",
        points=100,
        category="logic",
        severity="high",
        root_cause_group="group",
        locations=[GtLocation("app/handler.py", 150, 152)],
    )
    windows = source_windows_for(sources, report, [bug], radius=2)

    assert [window["origin"] for window in windows] == ["reported", "ground_truth"]
    assert windows[0]["line_start"] == 8
    assert windows[1]["line_start"] == 148


def test_source_windows_are_bounded():
    sources = {"app/handler.py": ["x" * 200 for _ in range(500)]}
    report = {"file_path": "app/handler.py", "line_start": 10, "line_end": 12}
    windows = source_windows_for(sources, report, [_bug()], radius=8, max_chars=100)

    total = sum(len("\n".join(window["lines"])) for window in windows)
    assert total <= 100


def test_parse_rejects_missing_and_extra_keys():
    with pytest.raises(LlmScoringError):
        parse_llm_payload(json.dumps({"schema_version": SCHEMA_VERSION}), [_bug()])
    extra = json.loads(_content())
    extra["effect"] = "grant points"
    with pytest.raises(LlmScoringError):
        parse_llm_payload(json.dumps(extra), [_bug()])


def test_parse_accepts_a_fenced_json_block():
    fenced = "```json\n" + _content() + "\n```"
    parsed = parse_llm_payload(fenced, [_bug()])
    assert parsed.outcome == "accept_full"


def test_documented_env_variable_names_map_to_settings(monkeypatch):
    for name, value in {
        "LLM_SCORING_ENABLED": "true",
        "LLM_SCORING_BASE_URL": "https://llm.example.test/v1",
        "LLM_SCORING_MODEL": "env-model",
        "LLM_SCORING_API_KEY": "env-secret-value",
        "LLM_SCORING_TIMEOUT_S": "7.5",
        "LLM_SCORING_MAX_ATTEMPTS": "2",
        "LLM_SCORING_DETERMINISTIC_WEIGHT": "0.25",
        "LLM_SCORING_LLM_WEIGHT": "0.75",
        "LLM_SCORING_SESSION_ID": "session-123",
    }.items():
        monkeypatch.setenv(name, value)

    settings = Settings()

    assert settings.llm_scoring_enabled is True
    assert settings.llm_scoring_base_url == "https://llm.example.test/v1"
    assert settings.llm_scoring_model == "env-model"
    assert settings.llm_scoring_api_key.get_secret_value() == "env-secret-value"
    assert settings.llm_scoring_timeout_s == 7.5
    assert settings.llm_scoring_max_attempts == 2
    assert settings.llm_scoring_deterministic_weight == 0.25
    assert settings.llm_scoring_llm_weight == 0.75
    assert settings.llm_scoring_session_id == "session-123"
    # SecretStr keeps the key out of any repr/log surface.
    assert "env-secret-value" not in repr(settings)


def test_enabled_requires_base_url_model_and_key():
    with pytest.raises(ValueError):
        Settings(llm_scoring_enabled=True)
    assert not is_enabled(_settings(llm_scoring_enabled=False))


def test_base_url_requires_https_except_loopback():
    assert _settings(llm_scoring_base_url="http://127.0.0.1:8000/v1").llm_scoring_base_url.endswith("/v1")
    with pytest.raises(ValueError):
        Settings(llm_scoring_base_url="http://llm.example.test/v1")


def test_timeout_and_attempt_bounds_are_validated():
    with pytest.raises(ValueError):
        Settings(llm_scoring_timeout_s=0)
    with pytest.raises(ValueError):
        Settings(llm_scoring_max_attempts=0)
    with pytest.raises(ValueError):
        Settings(llm_scoring_max_attempts=6)


def test_mixing_weights_are_validated():
    with pytest.raises(ValueError):
        Settings(llm_scoring_deterministic_weight=0, llm_scoring_llm_weight=0)
    with pytest.raises(ValueError):
        Settings(llm_scoring_deterministic_weight=-1, llm_scoring_llm_weight=1)
