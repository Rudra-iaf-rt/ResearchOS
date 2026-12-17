"""Deterministic contradiction and difference analysis across retrieved sources."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from app.assistant.service import Evidence, terms

ALLOWED_CLASSIFICATIONS = (
    "contradiction",
    "methodology_difference",
    "population_difference",
    "measurement_difference",
    "condition_difference",
    "definition_difference",
)
DIFFERENCE_CLASSIFICATIONS = frozenset(ALLOWED_CLASSIFICATIONS[1:])

_NO_RESOLUTION = "Sources differ; ResearchOS does not infer a resolution."

_STOP = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "with",
    "by",
    "from",
    "as",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "that",
    "this",
    "these",
    "those",
    "it",
    "its",
    "their",
    "there",
    "here",
    "we",
    "they",
    "our",
    "has",
    "have",
    "had",
    "can",
    "may",
    "might",
    "will",
    "would",
    "could",
    "should",
    "also",
    "into",
    "than",
    "then",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "what",
    "while",
    "between",
    "among",
    "using",
    "used",
    "use",
    "per",
    "not",
    "no",
    "never",
    "none",
    "cannot",
    "without",
    "did",
    "does",
    "do",
    "failed",
    "fail",
    "unable",
    "neither",
    "nor",
    "however",
    "although",
    "though",
}

_NEGATION = re.compile(
    r"\b(?:not|no|never|none|neither|nor|cannot|can't|did\s+not|does\s+not|do\s+not|"
    r"was\s+not|were\s+not|is\s+not|are\s+not|without|failed\s+to|unable\s+to)\b",
    re.I,
)

_OPPOSITE_PAIRS: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (
        re.compile(r"\bincreas(?:e|ed|es|ing)\b", re.I),
        re.compile(r"\bdecreas(?:e|ed|es|ing)\b", re.I),
    ),
    (re.compile(r"\bhigher\b", re.I), re.compile(r"\blower\b", re.I)),
    (re.compile(r"\bfaster\b", re.I), re.compile(r"\bslower\b", re.I)),
    (re.compile(r"\bimproved?\b", re.I), re.compile(r"\bworsen(?:ed|s)?\b", re.I)),
    (
        re.compile(r"\bincreased\b|\brose\b|\bhigher\b", re.I),
        re.compile(r"\breduced\b|\bfell\b|\blower\b", re.I),
    ),
    (re.compile(r"\bpositive(?:ly)?\b", re.I), re.compile(r"\bnegative(?:ly)?\b", re.I)),
    (re.compile(r"\beffective\b", re.I), re.compile(r"\bineffective\b", re.I)),
    (re.compile(r"\bsignificant(?:ly)?\b", re.I), re.compile(r"\bnot\s+significant\b", re.I)),
    (
        re.compile(r"\bsupport(?:s|ed|ing)?\b", re.I),
        re.compile(
            r"\bcontradict(?:s|ed|ing)?\b|\brefut(?:e|ed|es|ing)\b", re.I
        ),
    ),
    (re.compile(r"\bsafe(?:ly)?\b", re.I), re.compile(r"\bunsafe\b", re.I)),
    (re.compile(r"\bprevent(?:ed|s|ing)?\b", re.I), re.compile(r"\benabl(?:e|ed|es|ing)\b", re.I)),
    (re.compile(r"\baccept(?:ed|s|ing)?\b", re.I), re.compile(r"\breject(?:ed|s|ing)?\b", re.I)),
)

_UNIT_ALIASES = {
    "megahertz": "mhz",
    "mhz": "mhz",
    "gigahertz": "ghz",
    "ghz": "ghz",
    "kilohertz": "khz",
    "khz": "khz",
    "hertz": "hz",
    "hz": "hz",
    "gram": "g",
    "grams": "g",
    "g": "g",
    "kilogram": "kg",
    "kilograms": "kg",
    "kg": "kg",
    "milligram": "mg",
    "milligrams": "mg",
    "mg": "mg",
    "milliliter": "ml",
    "milliliters": "ml",
    "ml": "ml",
    "liter": "l",
    "liters": "l",
    "l": "l",
    "millimeter": "mm",
    "millimeters": "mm",
    "mm": "mm",
    "centimeter": "cm",
    "centimeters": "cm",
    "cm": "cm",
    "meter": "m",
    "meters": "m",
    "m": "m",
    "kilometer": "km",
    "kilometers": "km",
    "km": "km",
    "second": "s",
    "seconds": "s",
    "s": "s",
    "minute": "min",
    "minutes": "min",
    "min": "min",
    "hour": "h",
    "hours": "h",
    "h": "h",
    "day": "d",
    "days": "d",
    "d": "d",
    "percent": "%",
    "%": "%",
    "celsius": "c",
    "°c": "c",
    "c": "c",
    "kelvin": "k",
    "k": "k",
    "kpa": "kpa",
    "mpa": "mpa",
    "pa": "pa",
    "volts": "v",
    "volt": "v",
    "v": "v",
    "watts": "w",
    "watt": "w",
    "w": "w",
    "rpm": "rpm",
    "joules": "j",
    "joule": "j",
    "j": "j",
    "mmol": "mmol",
    "mol": "mol",
}
_UNIT_PATTERN = "|".join(
    sorted((re.escape(unit) for unit in _UNIT_ALIASES), key=len, reverse=True)
)
_NUMBER = re.compile(
    rf"(?<![\w.])(\d+(?:\.\d+)?)\s*({_UNIT_PATTERN})(?![\w])",
    re.I,
)

_QUALIFIER_CUES: dict[str, tuple[str, ...]] = {
    "population_difference": (
        "mice",
        "mouse",
        "rats",
        "rat",
        "humans",
        "human",
        "patients",
        "patient",
        "adults",
        "adult",
        "children",
        "child",
        "infants",
        "elderly",
        "students",
        "participants",
        "animals",
        "men",
        "women",
        "healthy volunteers",
        "inpatients",
        "outpatients",
        "species",
    ),
    "methodology_difference": (
        "randomized",
        "randomised",
        "double-blind",
        "single-blind",
        "retrospective",
        "prospective",
        "observational",
        "longitudinal",
        "cross-sectional",
        "survey",
        "interviews",
        "interview",
        "simulation",
        "case study",
        "case-series",
        "cohort",
        "meta-analysis",
        "systematic review",
        "controlled trial",
        "randomized controlled trial",
        "rct",
        "qualitative",
        "quantitative",
        "laboratory experiment",
        "field experiment",
    ),
    "measurement_difference": (
        "self-reported",
        "self reported",
        "questionnaire",
        "assay",
        "sensor",
        "measured",
        "estimated",
        "calibrated",
        "spectrometry",
        "chromatography",
        "elisa",
        "pcr",
        "microscopy",
        "simulated",
        "calculated",
    ),
    "condition_difference": (
        "in vitro",
        "in vivo",
        "acidic",
        "alkaline",
        "anaerobic",
        "aerobic",
        "high temperature",
        "low temperature",
        "room temperature",
        "high dose",
        "low dose",
        "high concentration",
        "low concentration",
        "under pressure",
        "sea level",
        "hypoxic",
        "normoxic",
        "fasting",
        "fed state",
        "daytime",
        "nighttime",
    ),
    "definition_difference": (
        "defined as",
        "definition",
        "criteria",
        "classified as",
        "threshold",
        "operationalized",
        "operationalised",
        "measured as",
        "considered",
    ),
}
_QUALIFIER_ORDER = (
    "population_difference",
    "methodology_difference",
    "measurement_difference",
    "condition_difference",
    "definition_difference",
)


@dataclass(frozen=True)
class ConflictSide:
    passage_id: str
    document_id: str
    title: str
    page: int
    section: str
    excerpt: str
    ref: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "passageId": self.passage_id,
            "documentId": self.document_id,
            "title": self.title,
            "page": self.page,
            "section": self.section,
            "excerpt": self.excerpt,
            "ref": self.ref,
        }


@dataclass(frozen=True)
class EvidenceConflict:
    classification: str
    summary: str
    explanation: str
    sides: tuple[ConflictSide, ...]

    @property
    def contradiction(self) -> bool:
        return self.classification == "contradiction"

    @property
    def resolution(self) -> None:
        return None

    def to_dict(self, refs: dict[str, str] | None = None) -> dict[str, object]:
        sides = []
        for side in self.sides:
            data = side.to_dict()
            if refs and side.passage_id in refs:
                data["ref"] = refs[side.passage_id]
            sides.append(data)
        return {
            "classification": self.classification,
            "contradiction": self.contradiction,
            "summary": self.summary,
            "explanation": self.explanation,
            "resolved": False,
            "resolution": None,
            "sides": sides,
        }


@dataclass(frozen=True)
class _Sentence:
    source: Evidence
    text: str
    tokens: frozenset[str]
    qualifiers: dict[str, tuple[str, ...]]
    numbers: tuple[tuple[float, str], ...]


def _sentence_pieces(text: str) -> list[str]:
    pieces = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text)]
    result: list[str] = []
    for piece in pieces:
        if len(piece) < 12:
            continue
        result.append(piece[:700])
    return result


def _content_tokens(text: str) -> frozenset[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9'-]*", text.casefold())
    result = {word for word in words if len(word) >= 3 and word not in _STOP}
    # Drop unit words so unit text alone does not look like shared subject matter.
    return frozenset(word for word in result if word not in _UNIT_ALIASES)


def _qualifiers(text: str) -> dict[str, tuple[str, ...]]:
    lowered = text.casefold()
    found: dict[str, tuple[str, ...]] = {}
    for classification in _QUALIFIER_ORDER:
        cues = tuple(
            cue
            for cue in _QUALIFIER_CUES[classification]
            if re.search(rf"(?<![\w-]){re.escape(cue)}(?![\w-])", lowered)
        )
        # "randomized controlled trial" also triggers "randomized"; keep both but
        # compare as a set so equivalent wording still matches.
        if cues:
            found[classification] = tuple(sorted(set(cues)))
    return found


def _numbers(text: str) -> tuple[tuple[float, str], ...]:
    found: list[tuple[float, str]] = []
    for match in _NUMBER.finditer(text):
        try:
            value = float(match.group(1))
        except ValueError:
            continue
        unit = _UNIT_ALIASES.get(match.group(2).casefold())
        if unit:
            found.append((value, unit))
    return tuple(found)


def _sentence(source: Evidence, text: str) -> _Sentence:
    return _Sentence(
        source=source,
        text=text,
        tokens=_content_tokens(text),
        qualifiers=_qualifiers(text),
        numbers=_numbers(text),
    )


def _difference_classification(left: _Sentence, right: _Sentence) -> str | None:
    if not left.qualifiers or not right.qualifiers:
        return None
    if left.qualifiers == right.qualifiers:
        return None
    for category in _QUALIFIER_ORDER:
        left_cues = left.qualifiers.get(category)
        right_cues = right.qualifiers.get(category)
        if left_cues != right_cues and (left_cues or right_cues):
            return category
    return None


def _has_opposite(left: str, right: str) -> bool:
    for first, second in _OPPOSITE_PAIRS:
        if (first.search(left) and second.search(right)) or (
            second.search(left) and first.search(right)
        ):
            return True
    return False


def _shared(left: _Sentence, right: _Sentence) -> int:
    return len(left.tokens & right.tokens)


def _format_number(value: float, unit: str) -> str:
    rendered = f"{value:g}"
    return f"{rendered} {unit}".strip() if unit != "%" else f"{rendered}%"


def _side(sentence: _Sentence, refs: dict[str, str] | None = None) -> ConflictSide:
    return ConflictSide(
        passage_id=str(sentence.source.passage_id),
        document_id=str(sentence.source.document_id),
        title=sentence.source.title,
        page=sentence.source.page,
        section=sentence.source.section,
        excerpt=sentence.text,
        ref=refs.get(str(sentence.source.passage_id)) if refs else None,
    )


def _classify_pair(left: _Sentence, right: _Sentence) -> tuple[str, str, str] | None:
    if left.source.document_id == right.source.document_id:
        return None
    if left.text.casefold() == right.text.casefold():
        return None
    shared = _shared(left, right)
    if shared == 0:
        return None
    difference = _difference_classification(left, right)
    if difference is not None and shared >= 2:
        cue_words = sorted(
            set((left.qualifiers.get(difference) or ()) + (right.qualifiers.get(difference) or ()))
        )
        return (
            difference,
            f"Sources differ in {difference.split('_')[0]} context ({', '.join(cue_words[:4])}).",
            f"Sources differ in {difference.replace('_', ' ')}; this is not treated as a direct "
            "contradiction.",
        )
    negation_mismatch = bool(_NEGATION.search(left.text)) != bool(_NEGATION.search(right.text))
    opposite = _has_opposite(left.text, right.text)
    if shared >= 2 and (negation_mismatch or opposite):
        return (
            "contradiction",
            "Sources report opposite or negated findings.",
            _NO_RESOLUTION,
        )
    if left.numbers and right.numbers:
        for left_value, left_unit in left.numbers:
            for right_value, right_unit in right.numbers:
                if left_unit != right_unit:
                    continue
                if abs(left_value - right_value) <= 1e-9:
                    continue
                if shared >= 1:
                    return (
                        "contradiction",
                        f"Sources disagree: {_format_number(left_value, left_unit)} vs "
                        f"{_format_number(right_value, right_unit)}.",
                        _NO_RESOLUTION,
                    )
    return None


def analyze_conflicts(evidence: tuple[Evidence, ...] | list[Evidence]) -> list[EvidenceConflict]:
    """Find deterministic contradictions and qualifier differences across documents."""
    sentences: list[_Sentence] = []
    for source in evidence:
        for piece in _sentence_pieces(source.text):
            sentences.append(_sentence(source, piece))
    conflicts: list[EvidenceConflict] = []
    seen: set[tuple[str, str, str, str]] = set()
    for left, right in combinations(sentences, 2):
        classified = _classify_pair(left, right)
        if classified is None:
            continue
        classification, summary, explanation = classified
        side_a = _side(left)
        side_b = _side(right)
        key = (
            classification,
            side_a.document_id,
            side_a.excerpt.casefold(),
            side_b.excerpt.casefold(),
        )
        reverse_key = (
            classification,
            side_b.document_id,
            side_b.excerpt.casefold(),
            side_a.excerpt.casefold(),
        )
        if key in seen or reverse_key in seen:
            continue
        seen.add(key)
        conflicts.append(
            EvidenceConflict(
                classification=classification,
                summary=summary,
                explanation=explanation,
                sides=(side_a, side_b),
            )
        )
        if len(conflicts) >= 8:
            break
    return conflicts


def conflict_pair_key(conflict: dict[str, Any] | EvidenceConflict) -> frozenset[str]:
    if isinstance(conflict, EvidenceConflict):
        return frozenset(side.passage_id for side in conflict.sides)
    sides = conflict.get("sides")
    passages: set[str] = set()
    if isinstance(sides, list):
        for side in sides:
            if isinstance(side, dict) and side.get("passageId"):
                passages.add(str(side["passageId"]))
    return frozenset(passages)


def shared_query_terms(text: str) -> set[str]:
    """Exposed helper for tests/metrics."""
    return terms(text)


__all__ = [
    "ALLOWED_CLASSIFICATIONS",
    "DIFFERENCE_CLASSIFICATIONS",
    "ConflictSide",
    "EvidenceConflict",
    "analyze_conflicts",
    "conflict_pair_key",
    "shared_query_terms",
]
