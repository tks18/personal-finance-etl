"""Bounded period derivation for configured Vault document sources."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from personal_finance_etl.config.settings import DocumentPeriodSettings

__all__ = ["CanonicalPeriod", "derive_period"]

_TOKEN_REGEX_MAP: dict[str, str] = {
    "year": r"(?P<year>\d{4})",
    "month": r"(?P<month>\d{1,2})",
    "financial_year": r"(?P<financial_year>\d{4}-\d{2,4})",
    "assessment_year": r"(?P<assessment_year>\d{4}-\d{2,4})",
    "date": r"(?P<date>\d{4}-\d{2}-\d{2})",
    "start_date": r"(?P<start_date>\d{4}-\d{2}-\d{2})",
    "end_date": r"(?P<end_date>\d{4}-\d{2}-\d{2})",
}


@dataclass(frozen=True, slots=True)
class CanonicalPeriod:
    """Canonical period fields persisted on ``cp_documents``."""

    document_date: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    calendar_year: int | None = None
    financial_year: str | None = None
    assessment_year: str | None = None


def _compile_token_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a bounded token pattern into a regex without exposing a general regex DSL."""
    parts: list[str] = []
    last_idx = 0
    for match in re.finditer(r"\{([^{}]+)\}", pattern):
        parts.append(re.escape(pattern[last_idx : match.start()]))
        token = match.group(1)
        if token not in _TOKEN_REGEX_MAP:
            raise ValueError(f"Unsupported period token: '{token}'.")
        parts.append(_TOKEN_REGEX_MAP[token])
        last_idx = match.end()
    parts.append(re.escape(pattern[last_idx:]))
    return re.compile("".join(parts))


def _normalize_fy(raw: str) -> str | None:
    """Normalize FY/AY strings like '2024-25' or '2024-2025' to 'YYYY-YY'."""
    m = re.fullmatch(r"(\d{4})-(\d{2,4})", raw)
    if not m:
        return None
    start_y = int(m.group(1))
    end_part = m.group(2)
    end_y = int(end_part) if len(end_part) == 4 else (start_y // 100) * 100 + int(end_part)
    if end_y != start_y + 1:
        return None
    return f"{start_y}-{str(end_y)[-2:]}"


def _build_period_from_groups(kind: str, groups: dict[str, str]) -> CanonicalPeriod:
    """Map extracted token groups to a ``CanonicalPeriod`` for ``kind``."""
    try:
        if kind == "single_date" and "date" in groups:
            d = date.fromisoformat(groups["date"])
            return CanonicalPeriod(
                document_date=d.isoformat(),
                period_start=d.isoformat(),
                period_end=d.isoformat(),
                calendar_year=d.year,
            )
        if kind == "month" and "year" in groups and "month" in groups:
            y = int(groups["year"])
            m = int(groups["month"])
            last_day = calendar.monthrange(y, m)[1]
            return CanonicalPeriod(
                period_start=date(y, m, 1).isoformat(),
                period_end=date(y, m, last_day).isoformat(),
                calendar_year=y,
            )
        if kind == "calendar_year" and "year" in groups:
            y = int(groups["year"])
            return CanonicalPeriod(
                period_start=date(y, 1, 1).isoformat(),
                period_end=date(y, 12, 31).isoformat(),
                calendar_year=y,
            )
        if kind == "financial_year" and "financial_year" in groups:
            fy = _normalize_fy(groups["financial_year"])
            if fy is None:
                return CanonicalPeriod()
            start_y = int(fy[:4])
            return CanonicalPeriod(
                period_start=date(start_y, 4, 1).isoformat(),
                period_end=date(start_y + 1, 3, 31).isoformat(),
                financial_year=fy,
            )
        if kind == "assessment_year" and "assessment_year" in groups:
            ay = _normalize_fy(groups["assessment_year"])
            if ay is None:
                return CanonicalPeriod()
            start_y = int(ay[:4])
            return CanonicalPeriod(
                period_start=date(start_y, 4, 1).isoformat(),
                period_end=date(start_y + 1, 3, 31).isoformat(),
                assessment_year=ay,
            )
        if kind == "date_range" and "start_date" in groups and "end_date" in groups:
            s = date.fromisoformat(groups["start_date"])
            e = date.fromisoformat(groups["end_date"])
            if s > e:
                return CanonicalPeriod()
            return CanonicalPeriod(
                period_start=s.isoformat(),
                period_end=e.isoformat(),
                calendar_year=s.year if s.year == e.year else None,
            )
    except ValueError:
        return CanonicalPeriod()
    return CanonicalPeriod()


def derive_period(
    period_cfg: DocumentPeriodSettings | None,
    relative_path: str,
    file_name: str,
) -> CanonicalPeriod:
    """Derive canonical period fields from configured source rules.

    Non-matching files return an empty ``CanonicalPeriod`` without raising.
    """
    if period_cfg is None or period_cfg.kind == "none":
        return CanonicalPeriod()

    if period_cfg.source == "fixed":
        val = (period_cfg.fixed_value or "").strip()
        if not val:
            return CanonicalPeriod()
        key_map = {
            "single_date": "date",
            "calendar_year": "year",
            "financial_year": "financial_year",
            "assessment_year": "assessment_year",
        }
        if period_cfg.kind in key_map:
            return _build_period_from_groups(period_cfg.kind, {key_map[period_cfg.kind]: val})
        if period_cfg.kind == "month" and re.fullmatch(r"\d{4}-\d{1,2}", val):
            y, m = val.split("-", 1)
            return _build_period_from_groups("month", {"year": y, "month": m})
        if period_cfg.kind == "date_range" and ".." in val:
            s, e = val.split("..", 1)
            return _build_period_from_groups(
                "date_range", {"start_date": s.strip(), "end_date": e.strip()}
            )
        return CanonicalPeriod()

    if not period_cfg.pattern:
        return CanonicalPeriod()

    target = relative_path if period_cfg.source == "path" else file_name
    compiled = _compile_token_pattern(period_cfg.pattern)
    match = compiled.search(target)
    if not match:
        return CanonicalPeriod()
    return _build_period_from_groups(period_cfg.kind, match.groupdict())
