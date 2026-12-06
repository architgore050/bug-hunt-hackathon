"""Deterministic report matching engine (spec 13.2).

Pure function of (report, ground truth revision, rule set, existing claims).
Records all feature values so every decision is explainable and replayable
(DAT-05). Auto-accept is conservative: borderline cases go to review (EVA-01,
INT-11). The engine never sees or needs hidden test inputs.

Score components per award unit (event config, frozen at publication):
  functional_test  - hidden functional tests of the repaired app (organizer
                     offline evaluation; recorded via the admin API in v1, see
                     ADR-019)
  code_review      - reviewer rubric (configurable percentage, required by the
                     product owner; see SCORING_MODEL.md)
  evidence_report  - report quality/evidence completeness
  ai_assessment    - optional, disabled by default (DEC-13)
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

# MANUAL-REVALIDATION (REM-013): decide/decide_multi are deterministic given
# (report, candidates, rule_set, already_awarded_units) but auto-accept needs a
# measured blind-validation precision gate (labelled corpus, authoring/validation
# split) before production trust; evaluation provenance (matcher_version,
# ruleset hash, feature vector) is not persisted here.

CATEGORIES_FAMILIES: dict[str, list[str]] = {
    "logic": ["logic", "error_handling", "other"],
    "input_validation": ["input_validation", "logic", "other"],
    "authentication_authorization": ["authentication_authorization", "other"],
    "injection": ["injection", "input_validation"],
    "cryptography": ["cryptography", "other"],
    "resource_handling": ["resource_handling", "logic"],
    "concurrency": ["concurrency", "logic"],
    "error_handling": ["error_handling", "logic"],
    "configuration": ["configuration", "other"],
    "integration_api_contract": ["integration_api_contract", "logic"],
    "data_handling": ["data_handling", "logic", "input_validation"],
    "other": ["other"],
}


@dataclass
class GtLocation:
    file_path: str
    line_start: int
    line_end: int
    is_primary: bool = True


@dataclass
class GtBugView:
    """The evaluator's view of one ground-truth bug (award unit).

    ``title``/``explanation`` are organizer-facing context carried only for
    the LLM prompt (llm_scoring); the deterministic matcher never reads them.
    """

    bug_id: str
    code: str
    points: float
    category: str
    severity: str
    root_cause_group: str
    aliases: list[tuple[str, float]] = field(default_factory=list)
    locations: list[GtLocation] = field(default_factory=list)
    title: str = ""
    explanation: str = ""


@dataclass
class MatchFeatures:
    location_score: float = 0.0
    location_coverage: float = 0.0
    category_score: float = 0.0
    alias_evidence: float = 0.0
    span: int = 0
    distance: int | None = None


@dataclass
class MatchDecision:
    outcome: str  # accept_full | accept_partial | reject_invalid | needs_review
    bug: GtBugView | None
    features: MatchFeatures
    explanation: str


def rule_set_hash(rule_set: dict) -> str:
    canonical = json.dumps(rule_set, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def _normalize(text: str) -> str:
    """Lowercase, split identifier boundaries, and collapse punctuation.

    Splitting camelCase and letter/digit boundaries makes ``normalizeSubject``
    and ``normalize_subject`` normalize to the same token stream, and lets
    ``line2`` match an alias written ``line 2``. Hyphens, dots and underscores
    already collapse to spaces.
    """
    raw = text or ""
    raw = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", raw)
    raw = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", raw)
    raw = re.sub(r"([A-Za-z])([0-9])", r"\1 \2", raw)
    raw = re.sub(r"([0-9])([A-Za-z])", r"\1 \2", raw)
    return re.sub(r"[^a-z0-9\s]", " ", raw.lower()).strip()


def _location_distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    """Line distance between two ranges: 0 if overlapping."""
    a0, a1 = a
    b0, b1 = b
    if a1 < b0:
        return b0 - a1
    if b1 < a0:
        return a0 - b1
    return 0


def location_score(report_range: tuple[int, int], loc: GtLocation, tolerance: int) -> float:
    dist = _location_distance(report_range, (loc.line_start, loc.line_end))
    if dist == 0:
        return 1.0
    if dist <= tolerance:
        return 1.0
    window = 10 - tolerance
    if window <= 0:
        return 0.0
    return max(0.0, 1.0 - (dist - tolerance) / window)


def _credible(features: MatchFeatures, *, require_coverage: bool = False) -> bool:
    """Whether a candidate has enough evidence to act on without a human.

    Used to gate the duplicate shortcut: a report in the same file as an
    already-awarded unit must not be swallowed as a duplicate when it carries
    no real location or alias evidence (it may be a valid unplanted finding).
    """
    if require_coverage and features.location_coverage < 0.5:
        return False
    return features.location_score >= 0.5 or features.alias_evidence >= 0.2


def _alias_hit(alias_norm: str, text_n: str) -> bool:
    """Whole-token match (F-B-05): an alias must not match inside a longer word."""
    if not alias_norm:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(alias_norm)}(?![a-z0-9])", text_n) is not None


def alias_evidence(report_text: str, aliases: list[tuple[str, float]]) -> float:
    text_n = _normalize(report_text)
    if not aliases:
        return 0.0
    total_weight = sum(w for _, w in aliases) or 1.0
    hit = sum(w for kw, w in aliases if _alias_hit(_normalize(kw), text_n))
    return hit / total_weight


def decide(
    report: dict,
    candidates: list[GtBugView],
    rule_set: dict,
    already_awarded_units: set[str],
) -> MatchDecision:
    """Match one report against candidate bugs (spec 13.2). Deterministic."""
    tol = int(rule_set.get("location_tolerance_lines", 2))
    max_span = int(rule_set.get("max_span", 25))
    min_desc = int(rule_set.get("min_description_chars", 40))
    file_path = report.get("file_path") or ""
    ls = int(report.get("line_start") or 0)
    le = int(report.get("line_end") or 0)
    # Interpretation tolerance: a report that supplies only line_start (or an
    # inverted range from a legacy payload) is treated as the single line it
    # names, not as a range ending 10+ lines before it.
    if ls and le < ls:
        le = ls
    span = max(0, le - ls + 1)
    # The title is part of the report a participant wrote; matching only the
    # description dropped the identifier a terse report puts in its title.
    # Thinness stays measured on description + evidence (the documented
    # structural rule), so a title cannot rescue a one-word report.
    desc_body = (report.get("description") or "") + " " + (report.get("evidence") or "")
    desc = (report.get("title") or "") + " " + desc_body
    cat = report.get("category") or ""

    # Structural rejection first: objective conditions only (architecture 11.1)
    if span > max_span:
        return MatchDecision("reject_invalid", None, MatchFeatures(span=span), "span exceeds max_span")
    if not file_path:
        return MatchDecision("reject_invalid", None, MatchFeatures(span=span), "missing file_path")

    scored: list[tuple[float, float, float, GtBugView, MatchFeatures]] = []
    for bug in candidates:
        feats = MatchFeatures(span=span)
        best_loc = 0.0
        best_dist: int | None = None
        for loc in bug.locations:
            if loc.file_path != file_path:
                # root-cause group: another symptom in a different file can still score
                # via alias evidence; location score only counts same-file proximity.
                continue
            s = location_score((ls, le), loc, tol)
            d = _location_distance((ls, le), (loc.line_start, loc.line_end))
            if s > best_loc or best_dist is None:
                best_loc, best_dist = s, d
        feats.location_score = best_loc
        feats.distance = best_dist
        fam = CATEGORIES_FAMILIES.get(cat, [])
        if cat and bug.category == cat:
            feats.category_score = 1.0
        elif bug.category in fam:
            feats.category_score = 0.6
        feats.alias_evidence = alias_evidence(desc, bug.aliases)
        combined = feats.location_score * max(
            feats.category_score, feats.alias_evidence * 0.5 + feats.category_score * 0.5
        )
        scored.append((combined, feats.location_score, feats.category_score, bug, feats))

    if not scored:
        # plausible but unmatched -> human review, never auto-penalize (INT-02)
        if len(desc.strip()) >= min_desc:
            return MatchDecision(
                "needs_review",
                None,
                MatchFeatures(span=span),
                "no candidate in same file; plausible report routed to review",
            )
        return MatchDecision("reject_invalid", None, MatchFeatures(span=span), "unmatched and too thin to review")

    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    combined, L, C, bug, feats = scored[0]

    # The duplicate shortcut only applies when the report really points at the
    # awarded unit. With zero evidence it used to swallow an unrelated report
    # (for example a valid unplanted finding in the same file) as a duplicate,
    # leaving it without review or credit.
    if bug.code in already_awarded_units and _credible(feats):
        return MatchDecision("duplicate", bug, feats, f"award unit {bug.code} already claimed")

    auto_full = L >= 0.9 and C >= 0.6 and feats.alias_evidence >= 0.2
    auto_partial = L >= 0.9 and C == 0

    if auto_full:
        return MatchDecision("accept_full", bug, feats, "location, category and alias evidence aligned")
    if auto_partial:
        return MatchDecision(
            "accept_partial", bug, feats, "location aligned; category unconfirmed, routed for confirmation"
        )
    if L == 0 and feats.alias_evidence == 0 and len(desc_body.strip()) < min_desc:
        return MatchDecision("reject_invalid", None, feats, "no location or alias evidence and description too short")
    if not _credible(feats):
        # No candidate has real evidence. Keep the submission reviewable as a
        # possible unplanted finding instead of naming an arbitrary bug.
        return MatchDecision(
            "needs_review",
            None,
            feats,
            "no credible candidate; possible unplanted finding routed to human review",
        )
    return MatchDecision("needs_review", bug, feats, "borderline match routed to human review")


def decide_multi(
    locations: list[dict],
    report_text: str,
    category: str,
    candidates: list[GtBugView],
    rule_set: dict,
    already_awarded_units: set[str],
    *,
    report_title: str = "",
) -> MatchDecision:
    """Match one multi-location report (Level 2) against candidate bugs.

    The report carries an ordered list of (file_path, line_start, line_end)
    locations for a single bug. Deterministic and explainable like decide():
    the location score is the mean, over the report's locations, of the best
    same-file location score against the candidate's location set. Category
    and alias evidence gate exactly like the single-location path.
    """
    tol = int(rule_set.get("location_tolerance_lines", 2))
    max_span = int(rule_set.get("max_span", 25))
    min_desc = int(rule_set.get("min_description_chars", 40))

    if not locations:
        return MatchDecision("reject_invalid", None, MatchFeatures(), "no locations supplied")
    if not candidates:
        return MatchDecision("needs_review", None, MatchFeatures(), "no ground-truth candidates available")

    def _range(loc: dict) -> tuple[int, int]:
        ls = int(loc.get("line_start", 0) or 0)
        le = int(loc.get("line_end", 0) or 0)
        if ls and le < ls:
            le = ls
        return ls, le

    span_violation = any(le - ls + 1 > max_span for ls, le in (_range(loc) for loc in locations))
    if span_violation:
        return MatchDecision("reject_invalid", None, MatchFeatures(), "a location span exceeds max_span")

    scored: list[tuple[float, float, float, GtBugView, MatchFeatures]] = []
    for bug in candidates:
        feats = MatchFeatures()
        per_location: list[float] = []
        matched_locations: set[int] = set()
        for loc in locations:
            ls, le = _range(loc)
            file_path = str(loc.get("file_path", ""))
            best = 0.0
            best_index = None
            for index, gt_loc in enumerate(bug.locations):
                if gt_loc.file_path != file_path:
                    continue
                score = location_score((ls, le), gt_loc, tol)
                if score > best:
                    best = score
                    best_index = index
            per_location.append(best)
            if best_index is not None:
                matched_locations.add(best_index)
        feats.location_score = sum(per_location) / len(per_location) if per_location else 0.0
        feats.location_coverage = len(matched_locations) / len(bug.locations) if bug.locations else 0.0
        fam = CATEGORIES_FAMILIES.get(category, [])
        if category and bug.category == category:
            feats.category_score = 1.0
        elif bug.category in fam:
            feats.category_score = 0.6
        feats.alias_evidence = alias_evidence(f"{report_title} {report_text}".strip(), bug.aliases)
        combined = feats.location_score * max(
            feats.category_score, feats.alias_evidence * 0.5 + feats.category_score * 0.5
        )
        scored.append((combined, feats.location_score, feats.category_score, bug, feats))

    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    combined, L, C, bug, feats = scored[0]

    if bug.code in already_awarded_units and _credible(feats, require_coverage=True):
        return MatchDecision("duplicate", bug, feats, f"award unit {bug.code} already claimed")

    auto_full = L >= 0.9 and feats.location_coverage >= 0.9 and C >= 0.6 and feats.alias_evidence >= 0.2
    auto_partial = L >= 0.9 and feats.location_coverage >= 0.9 and C == 0
    if auto_full:
        return MatchDecision("accept_full", bug, feats, "multi-location evidence aligned")
    if auto_partial:
        return MatchDecision("accept_partial", bug, feats, "locations aligned; category unconfirmed")
    if L == 0 and feats.alias_evidence == 0 and len(report_text.strip()) < min_desc:
        return MatchDecision("reject_invalid", None, feats, "no location or alias evidence and description too short")
    if not _credible(feats):
        return MatchDecision(
            "needs_review",
            None,
            feats,
            "no credible candidate; possible unplanted finding routed to human review",
        )
    return MatchDecision("needs_review", bug, feats, "borderline multi-location match routed to human review")
