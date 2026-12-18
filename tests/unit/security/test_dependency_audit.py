"""Tests for the dependency-audit gate (audit P0-2 / P1-4).

The gate turns `pip-audit` / `npm audit` JSON into a pass/fail decision with a
time-boxed allowlist: every exception needs an owner, a rationale, the
affected surface and an expiry, so a suppression can never be permanent,
anonymous, or reasonless. The fixtures below are deliberately vulnerable
reports — they prove each gate actually fails.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from src.security.dependency_audit import (
    AllowlistError,
    Finding,
    ReportError,
    evaluate,
    load_allowlist,
    main,
    parse_npm_audit,
    parse_pip_audit,
)

TODAY = date(2026, 11, 2)


def _entry(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "PYSEC-2026-1325",
        "ecosystem": "pypi",
        "package": "ecdsa",
        "owner": "balajirajan@gmail.com",
        "rationale": "ECDSA signing is never used; only HS256 sign and RS256 verify.",
        "surface": "python-jose -> ecdsa (transitive)",
        "compensating_control": "No ECDSA algorithm is accepted at any decode site.",
        "expires": "2027-02-01",
    }
    base.update(overrides)
    return base


def _write(tmp_path: Path, entries: list[dict[str, Any]]) -> Path:
    path = tmp_path / "allowlist.json"
    path.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return path


PIP_REPORT: dict[str, Any] = {
    "dependencies": [
        {"name": "clean", "version": "1.0", "vulns": []},
        {"name": "skipped", "version": "1.0", "skip_reason": "not on PyPI"},
        {
            "name": "ecdsa",
            "version": "0.19.2",
            "vulns": [
                {
                    "id": "PYSEC-2026-1325",
                    "aliases": ["CVE-2024-23342", "GHSA-wj6h-64fc-37mp"],
                    "fix_versions": [],
                    "description": "Minerva timing attack",
                }
            ],
        },
        {
            "name": "pypdf",
            "version": "6.10.2",
            "vulns": [{"id": "GHSA-aaaa-bbbb-cccc", "aliases": [], "fix_versions": ["6.21.4"]}],
        },
    ]
}

NPM_REPORT: dict[str, Any] = {
    "auditReportVersion": 2,
    "vulnerabilities": {
        "next": {
            "name": "next",
            "severity": "critical",
            "via": [
                {
                    "source": 1,
                    "name": "next",
                    "title": "Auth bypass in middleware",
                    "url": "https://github.com/advisories/GHSA-f82v-jwr5-mpqh",
                    "severity": "critical",
                    "range": "<14.2.35",
                },
                {
                    "source": 2,
                    "name": "next",
                    "title": "Minor info leak",
                    "url": "https://github.com/advisories/GHSA-low1-low1-low1",
                    "severity": "low",
                    "range": "<14.2.0",
                },
            ],
        },
        "postcss": {
            "name": "postcss",
            "severity": "high",
            "via": ["next"],
        },
    },
    "metadata": {
        "vulnerabilities": {
            "info": 0,
            "low": 0,
            "moderate": 0,
            "high": 1,
            "critical": 1,
            "total": 2,
        }
    },
}


def test_parse_pip_audit_reports_only_vulnerable_packages_with_all_aliases() -> None:
    findings = parse_pip_audit(PIP_REPORT)

    assert {(f.package, f.version) for f in findings} == {("ecdsa", "0.19.2"), ("pypdf", "6.10.2")}
    ecdsa = next(f for f in findings if f.package == "ecdsa")
    assert ecdsa.ids == frozenset({"PYSEC-2026-1325", "CVE-2024-23342", "GHSA-WJ6H-64FC-37MP"})
    assert ecdsa.ecosystem == "pypi"


def test_parse_npm_audit_keeps_only_high_and_critical_advisories() -> None:
    findings = parse_npm_audit(NPM_REPORT)

    assert [(f.package, f.severity) for f in findings] == [("next", "critical")]
    assert "GHSA-F82V-JWR5-MPQH" in findings[0].ids
    assert findings[0].ecosystem == "npm"


def test_unreviewed_finding_fails_the_gate() -> None:
    result = evaluate(parse_pip_audit(PIP_REPORT), [], today=TODAY)

    assert not result.passed
    assert {f.package for f in result.unreviewed} == {"ecdsa", "pypdf"}


def test_allowlisted_finding_matched_by_alias_passes(tmp_path: Path) -> None:
    allowlist = load_allowlist(
        _write(tmp_path, [_entry(), _entry(id="GHSA-aaaa-bbbb-cccc", package="pypdf")]),
        today=TODAY,
    )

    result = evaluate(parse_pip_audit(PIP_REPORT), allowlist, today=TODAY)

    assert result.passed
    assert result.unreviewed == []


def test_allowlist_entry_for_a_different_package_does_not_suppress(tmp_path: Path) -> None:
    allowlist = load_allowlist(_write(tmp_path, [_entry(package="someone-else")]), today=TODAY)

    result = evaluate(parse_pip_audit(PIP_REPORT), allowlist, today=TODAY)

    assert not result.passed


def test_expired_allowlist_entry_fails_even_though_it_matches(tmp_path: Path) -> None:
    allowlist = load_allowlist(_write(tmp_path, [_entry(expires="2026-11-02")]), today=TODAY)

    result = evaluate(parse_pip_audit(PIP_REPORT), allowlist, today=date(2026, 11, 3))

    assert not result.passed
    assert [f.package for f in result.expired] == ["ecdsa"]


def test_stale_allowlist_entries_are_reported_but_do_not_fail(tmp_path: Path) -> None:
    allowlist = load_allowlist(
        _write(tmp_path, [_entry(id="GHSA-gone-gone-gone", package="gone")]), today=TODAY
    )

    result = evaluate([], allowlist, today=TODAY)

    assert result.passed
    assert [e.id for e in result.stale] == ["GHSA-GONE-GONE-GONE"]


@pytest.mark.parametrize(
    "missing",
    ["id", "package", "owner", "rationale", "surface", "compensating_control", "expires"],
)
def test_allowlist_entry_missing_a_required_field_is_rejected(tmp_path: Path, missing: str) -> None:
    entry = _entry()
    del entry[missing]

    with pytest.raises(AllowlistError, match=missing):
        load_allowlist(_write(tmp_path, [entry]), today=TODAY)


@pytest.mark.parametrize("field", ["owner", "rationale", "surface", "compensating_control"])
def test_allowlist_entry_with_blank_field_is_rejected(tmp_path: Path, field: str) -> None:
    with pytest.raises(AllowlistError, match=field):
        load_allowlist(_write(tmp_path, [_entry(**{field: "   "})]), today=TODAY)


def test_allowlist_entry_already_expired_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(AllowlistError, match="expired"):
        load_allowlist(_write(tmp_path, [_entry(expires="2026-10-01")]), today=TODAY)


def test_allowlist_entry_expiring_too_far_out_is_rejected(tmp_path: Path) -> None:
    """No permanent exceptions: the maximum lifetime is one year."""
    with pytest.raises(AllowlistError, match="365"):
        load_allowlist(_write(tmp_path, [_entry(expires="2028-01-01")]), today=TODAY)


def test_allowlist_entry_with_unparseable_expiry_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(AllowlistError, match="expires"):
        load_allowlist(_write(tmp_path, [_entry(expires="never")]), today=TODAY)


def test_duplicate_allowlist_entries_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(AllowlistError, match="duplicate"):
        load_allowlist(_write(tmp_path, [_entry(), _entry()]), today=TODAY)


def test_cli_exits_nonzero_on_an_unreviewed_vulnerability(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "pip.json"
    report.write_text(json.dumps(PIP_REPORT), encoding="utf-8")
    allowlist = _write(tmp_path, [])
    out = tmp_path / "report.md"

    code = main(["pypi", str(report), "--allowlist", str(allowlist), "--report", str(out)])

    assert code == 1
    assert "ecdsa" in out.read_text(encoding="utf-8")
    assert "UNREVIEWED" in capsys.readouterr().out


def test_cli_exits_zero_when_everything_is_reviewed(tmp_path: Path) -> None:
    report = tmp_path / "pip.json"
    report.write_text(json.dumps(PIP_REPORT), encoding="utf-8")
    allowlist = _write(
        tmp_path,
        [_entry(expires="2027-01-15"), _entry(id="GHSA-aaaa-bbbb-cccc", package="pypdf")],
    )

    code = main(
        ["pypi", str(report), "--allowlist", str(allowlist), "--today", "2026-11-02"],
    )

    assert code == 0


def test_cli_checks_npm_reports_too(tmp_path: Path) -> None:
    report = tmp_path / "npm.json"
    report.write_text(json.dumps(NPM_REPORT), encoding="utf-8")
    allowlist = _write(tmp_path, [])

    assert main(["npm", str(report), "--allowlist", str(allowlist)]) == 1


def test_finding_ids_are_case_normalised() -> None:
    finding = Finding(
        ecosystem="pypi",
        package="x",
        version="1",
        ids=frozenset({"ghsa-abcd-efgh-ijkl"}),
        severity=None,
        title="",
    )

    assert "GHSA-ABCD-EFGH-IJKL" in finding.ids


# ─── Full-tree (development tooling) gate ─────────────────────────────────────
# CI audits the whole npm tree, dev dependencies included, through the same gate
# (ci.yml job `tooling-audit`). These prove a critical or high finding in build or
# test tooling cannot pass silently: not by being dev-only, not by an odd severity
# spelling, and not by npm failing to produce a report at all.

ROOT = Path(__file__).resolve().parents[3]


def _npm(vulns: dict[str, Any], **counts: int) -> dict[str, Any]:
    summary = {"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0, **counts}
    summary["total"] = sum(summary.values())
    return {
        "auditReportVersion": 2,
        "vulnerabilities": vulns,
        "metadata": {"vulnerabilities": summary},
    }


def _advisory(package: str, ghsa: str, severity: str) -> dict[str, Any]:
    return {
        "name": package,
        "severity": severity,
        "isDirect": False,
        "via": [
            {
                "source": 1,
                "name": package,
                "title": f"{package} advisory",
                "url": f"https://github.com/advisories/{ghsa}",
                "severity": severity,
                "range": "<9.9.9",
            }
        ],
        "effects": [],
        "fixAvailable": True,
    }


DEV_TOOLING_REPORT = _npm(
    {
        # Real shapes from the 2026-12-17 inventory: Vite and cross-spawn are dev-only.
        "vite": _advisory("vite", "GHSA-p4f5-76q4-ffq7", "critical"),
        "cross-spawn": _advisory("cross-spawn", "GHSA-w3gc-668g-rf8f", "high"),
        "brace-expansion": _advisory("brace-expansion", "GHSA-q2hr-2g5m-vwhr", "moderate"),
        "eslint": {"name": "eslint", "severity": "high", "via": ["cross-spawn"], "effects": []},
    },
    critical=1,
    high=2,
    moderate=1,
)


def _run_npm(tmp_path: Path, report: object, entries: list[dict[str, Any]]) -> tuple[int, str]:
    path = tmp_path / "npm-full.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    out = tmp_path / "npm-full-report.md"
    code = main(
        [
            "npm",
            str(path),
            "--allowlist",
            str(_write(tmp_path, entries)),
            "--report",
            str(out),
            "--label",
            "npm (full tree, incl. dev)",
            "--today",
            TODAY.isoformat(),
        ]
    )
    return code, out.read_text(encoding="utf-8")


def _npm_entry(package: str, ghsa: str, **overrides: Any) -> dict[str, Any]:
    return _entry(ecosystem="npm", package=package, id=ghsa, **overrides)


def test_dev_only_critical_and_high_findings_fail_without_an_exception(tmp_path: Path) -> None:
    code, report = _run_npm(tmp_path, DEV_TOOLING_REPORT, [])

    assert code == 1
    assert "npm (full tree, incl. dev)" in report
    assert "**Result: FAIL**" in report
    unreviewed = report.split("## UNREVIEWED advisories", 1)[1]
    assert "`vite`" in unreviewed and "[critical]" in unreviewed
    assert "`cross-spawn`" in unreviewed and "[high]" in unreviewed


def test_moderate_and_low_dev_findings_do_not_gate(tmp_path: Path) -> None:
    report = _npm(
        {
            "brace-expansion": _advisory("brace-expansion", "GHSA-q2hr-2g5m-vwhr", "moderate"),
            "minimatch": _advisory("minimatch", "GHSA-3924-r96c-gp9w", "low"),
        },
        moderate=1,
        low=1,
    )

    assert _run_npm(tmp_path, report, [])[0] == 0


def test_one_unexcused_finding_fails_even_when_the_rest_are_excused(tmp_path: Path) -> None:
    code, report = _run_npm(
        tmp_path, DEV_TOOLING_REPORT, [_npm_entry("vite", "GHSA-p4f5-76q4-ffq7")]
    )

    assert code == 1
    assert "`cross-spawn`" in report.split("## UNREVIEWED advisories", 1)[1]


def test_a_dev_finding_passes_only_with_a_complete_unexpired_exception(tmp_path: Path) -> None:
    entries = [
        _npm_entry("vite", "GHSA-p4f5-76q4-ffq7"),
        _npm_entry("cross-spawn", "GHSA-w3gc-668g-rf8f"),
    ]

    code, report = _run_npm(tmp_path, DEV_TOOLING_REPORT, entries)

    assert code == 0
    assert "compensating control:" in report
    expired = [_npm_entry("vite", "GHSA-p4f5-76q4-ffq7", expires="2026-11-01"), entries[1]]
    assert _run_npm(tmp_path, DEV_TOOLING_REPORT, expired)[0] == 2  # rejected at load


@pytest.mark.parametrize("severity", ["HIGH", "Critical", " high "])
def test_severity_spelling_cannot_slip_past_the_gate(tmp_path: Path, severity: str) -> None:
    report = _npm({"vite": _advisory("vite", "GHSA-p4f5-76q4-ffq7", severity)}, critical=1)

    assert _run_npm(tmp_path, report, [])[0] == 1


@pytest.mark.parametrize("severity", ["severe", "", "unknown"])
def test_an_unrecognised_severity_gates_instead_of_being_dropped(
    tmp_path: Path, severity: str
) -> None:
    report = _npm({"vite": _advisory("vite", "GHSA-p4f5-76q4-ffq7", severity)})

    assert _run_npm(tmp_path, report, [])[0] == 1


def _without(report: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in report.items() if k != key}


@pytest.mark.parametrize(
    ("label", "report"),
    [
        # `npm audit` prints this (and exits non-zero) when the registry call fails.
        (
            "npm error object",
            {"error": {"code": "ENOAUDIT", "summary": "audit endpoint returned 503"}},
        ),
        ("empty object", {}),
        ("old report format", {**DEV_TOOLING_REPORT, "auditReportVersion": 1}),
        ("no vulnerabilities", _without(DEV_TOOLING_REPORT, "vulnerabilities")),
        ("no summary", _without(DEV_TOOLING_REPORT, "metadata")),
        ("summary counts findings the report lacks", _npm({}, critical=1)),
        (
            "summary count is not a number",
            {**_npm({}), "metadata": {"vulnerabilities": {"high": "1", "critical": 0}}},
        ),
        ("not a JSON object", ["vite"]),
    ],
)
def test_a_report_the_gate_cannot_trust_is_an_error_not_a_pass(
    tmp_path: Path, label: str, report: object
) -> None:
    code, written = _run_npm(tmp_path, report, [])

    assert code == 2, label
    assert "**Result: ERROR**" in written


def test_invalid_json_is_an_error_not_a_pass(tmp_path: Path) -> None:
    path = tmp_path / "npm.json"
    path.write_text("npm ERR! network timeout", encoding="utf-8")

    assert main(["npm", str(path), "--allowlist", str(_write(tmp_path, []))]) == 2


@pytest.mark.parametrize("report", [{}, {"dependencies": []}, {"dependencies": "x"}])
def test_a_pip_audit_report_that_audited_nothing_is_an_error(
    tmp_path: Path, report: dict[str, Any]
) -> None:
    with pytest.raises(ReportError):
        parse_pip_audit(report)
    path = tmp_path / "pip.json"
    path.write_text(json.dumps(report), encoding="utf-8")

    assert main(["pypi", str(path), "--allowlist", str(_write(tmp_path, []))]) == 2


def test_the_repository_allowlist_meets_the_policy() -> None:
    """Every real exception has owner, reachability, compensating control and expiry."""
    entries = load_allowlist(ROOT / "security" / "audit-allowlist.json", today=date.today())

    assert entries
    for entry in entries:
        assert entry.compensating_control, entry.id
