"""Run every rule, then combine their effects into one verdict."""

import enum
from collections.abc import Sequence
from dataclasses import dataclass

from app.evaluation.criteria import Criteria
from app.evaluation.rules import RULES, Effect, Finding, Rule, Severity
from app.evaluation.trace import Trace

# Increase this when a change could give an existing trace a different result.
ENGINE_VERSION = 2

# Findings that affect the verdict come first and number about 100 at most, so none is ever cut.
MAX_FINDINGS = 150


class Verdict(enum.StrEnum):
    VERIFIED = "verified"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class Evaluation:
    verdict: Verdict
    reason: str
    findings: tuple[Finding, ...]


def evaluate(trace: Trace, criteria: Criteria | None, rules: Sequence[Rule] = RULES) -> Evaluation:
    """Judge a run. Without criteria, only the general rules can find anything."""
    active = criteria or Criteria()
    findings = [finding for rule in rules for finding in rule(trace, active)]
    verdict, reason = decide(trace, active, findings)
    conflict = conflict_with_claim(trace, active, verdict, findings)
    return Evaluation(verdict, reason, tuple(conflict + shorten_list(findings)))


def shorten_list(findings: list[Finding]) -> list[Finding]:
    """A trace built to cause thousands of findings must not fill the database."""
    left_out = findings[MAX_FINDINGS:]
    if not left_out:
        return findings
    message = f"{len(left_out)} more findings that do not affect the verdict are not listed."
    more = Finding("more_findings", Severity.INFO, Effect.NONE, message, left_out[0].events)
    return [*findings[:MAX_FINDINGS], more]


def decide(trace: Trace, criteria: Criteria, findings: list[Finding]) -> tuple[Verdict, str]:
    """The first matching line wins, so the order below is the policy."""
    effects = {finding.effect for finding in findings}
    if trace.reported_status == "running":
        return Verdict.UNVERIFIED, "The run never reported a result, so its outcome is unknown."
    if trace.reported_status == "failed":
        return Verdict.FAILED, "The agent reported that it failed."
    if Effect.TOO_SLOW in effects:
        return Verdict.FAILED, "The run exceeded its time limit."
    if Effect.CONTRADICTS in effects:
        return Verdict.UNSUPPORTED, "The agent claimed success, but the trace shows otherwise."
    if Effect.UNPROVEN in effects and trace.complete:
        return Verdict.UNSUPPORTED, (
            "The agent claimed success, but the complete trace does not contain the required proof."
        )
    if not trace.complete:
        return Verdict.UNVERIFIED, "Part of the trace is missing, so success cannot be verified."
    if not criteria.requires_proof:
        return Verdict.UNVERIFIED, (
            "The agent claimed success, but no criteria say what would prove it."
        )
    if effects & {Effect.UNKNOWN, Effect.UNPROVEN}:
        return Verdict.UNVERIFIED, "Some of the required proof could not be read."
    return Verdict.VERIFIED, "The trace is complete and contains all the required proof."


def conflict_with_claim(
    trace: Trace, criteria: Criteria, verdict: Verdict, findings: list[Finding]
) -> list[Finding]:
    """Say plainly when the agent's claim and the evidence disagree, in either direction."""
    if verdict is Verdict.UNSUPPORTED:
        causes = [f for f in findings if f.effect in (Effect.CONTRADICTS, Effect.UNPROVEN)]
        events = {ref: None for finding in causes for ref in finding.events}  # without repeats
        rules = ", ".join(dict.fromkeys(finding.rule for finding in causes))
        return [
            Finding(
                "unsupported_claim",
                Severity.ERROR,
                Effect.NONE,  # a consequence of the other findings, not a new reason
                f"The agent reported success, but {len(causes)} finding(s) say it is not"
                f" supported: {rules}.",
                tuple(sorted(events, key=lambda ref: ref.sequence)),
            )
        ]
    proof_found = criteria.requires_proof and trace.complete
    if trace.reported_status == "failed" and proof_found:
        if all(finding.effect is Effect.NONE for finding in findings):
            return [
                Finding(
                    "unexpected_failure_report",
                    Severity.INFO,
                    Effect.NONE,
                    "The agent reported failure, although the trace contains all the required"
                    " proof of success. The criteria may be too weak, or the agent too cautious.",
                    trace.events[-1:],
                )
            ]
    return []
