# Rollback-first release gate lab

![Visual overview: Rollback-first release governance; 47 unique local test cases; v2 persistent workflow](docs/showcase.svg)

**Start here:** [Engineering case study](CASE-STUDY.md) · [Operator runbook](docs/OPERATIONS.md) · [v2 architecture decision](docs/ADR-002.md)

[Previous verified CI baseline](https://github.com/fadyy2k/rollback-first-release-gate-lab/actions/runs/52964131832) · [Current automated checks](https://github.com/fadyy2k/rollback-first-release-gate-lab/actions/workflows/checks.yml)

## Start here: engineering case study

[**Read the rollback-first release governance case study →**](CASE-STUDY.md)

The case study describes an anonymized, real engineering practice: independent release validation, evidence review and a separate operational decision. It explains the problem, engineering leadership decisions, architecture pattern, validation methodology and tradeoffs.

This repository implements a **new, entirely synthetic reference lab**, not a copy of an enterprise system. It answers a narrow question: can a candidate be considered for release after independently reviewing evidence and a rollback rehearsal? All source, artifacts, findings and people are invented weather-display fixtures. No organization-specific code, data, configuration or real service is represented. No deploy operation exists.

## v2 — Persistent release review and executable recovery drill

This independently authored extension models the *operational control plane*, not only a static
evidence evaluator. Candidate pin + revision remain immutable inputs; a SQLite event ledger models
separate validation, recovery, approval and revocation. A real backup/restore of a generated SQLite
weather fixture demonstrates failure detection, not application-specific or production recovery.

| Capability | What actually runs |
| --- | --- |
| Durable review history | Atomic append with SHA-256 hash-linked records, independent expected-head check, strict request IDs |
| Separate stage ownership | Fixed synthetic role labels; an approval cannot skip validation or a passing recovery drill |
| Idempotency | Exact retry returns historical receipt; reused ID with changed inputs refuses |
| Supersession and freshness | New candidate or validation clears earlier approvals, 24h validation lifetime and max 8h approval lifetime |
| Executed recovery | SQLite backup, mutation, independent restore, logical digest and integrity/health comparisons |
| Fault injection | Corrupt backup, missing baseline row, stale evidence, role mismatch, clock rollback, changed request, truncated history |
| Recheck | Read-only status revalidates pinned evidence and current approval; no release command exists |

```mermaid
flowchart LR
    A[Pin candidate] --> V[Independent validation]
    V --> R[Run local recovery drill]
    R --> O[Separate approval]
    O --> S[Read-only eligibility]
    V --> L[(Hash-linked SQLite journal)]
    R --> L
    O --> L
    L --> S
    X[Externally retained head] --> L
    S -->|Expired or changed evidence| H[Hold]
    S -->|All controls pass| E[Simulation eligible only]
```

**Run it:** `python -B workflow_demo.py`. See the [operator runbook](docs/OPERATIONS.md) for the
state machine, command contracts, evidence and containment rules. The **47 unique local tests**
cover both v1 and v2. CI runs both entry points on two selected Python versions; inspect its current
run rather than assuming the previous baseline proves this revision.

The fixed actor labels are not identities, the clock is provided explicitly for reproducibility,
and SQLite is not a tamper-proof or replicated journal. The external checkpoint must be independently
retained to detect rewritten/truncated history. A successful fixture restore does not imply candidate
compatibility or production recovery success.

## Architecture

```mermaid
flowchart TD
    A[Fixture generator] --> B[Manifest: revision + file digests]
    R[Externally retained evidence pin] --> C[Read-only gate evaluator]
    B --> C
    C --> D{Evidence + policy gates}
    D -->|Fail| F[Blocked]
    D -->|Pass| G[CI green: awaiting approval]
    H[Separate review record] --> I{Exact pin, revision, reviewer, expiry}
    G --> I
    I -->|Invalid| G
    I -->|Valid| J[Eligible for simulation only]
```

## Reproduce

Python 3.10+, no packages, network, accounts or credentials necessary. Run from this directory:

```bash
python -B -m unittest discover -s tests -v
python -B demo.py
python -B workflow_demo.py
```

Expected demo lines:

```text
PASS: AWAITING_APPROVAL (exit 0)
PASS: ELIGIBLE_SIMULATION_ONLY (exit 0)
FAIL: BLOCKED (exit 2)
FAIL: BLOCKED (exit 2)
DEMO PASS: no deployment performed.
```

Or inspect individual evidence:

```bash
PIN=$(python -B fixtures.py .evidence)
python -B gate.py .evidence --pin "$PIN" --revision demo-river-2 --at 2030-01-03T12:00:00Z
```

The fixed date is deliberate: a deterministic sample lets the tests exercise expiration repeatably. Use a trusted wall clock and retain the manifest pin outside the candidate's writable location in an actual system. The CLI exits 0 for green technical checks, never for release authorization; examine its separate release field for the simulated review status.

## What the checks do

- Canonical manifest SHA-256 pinned externally and exact hash verification of every required evidence file.
- Source digest and revision binding for the artifact; test receipt bound to that artifact digest and revision; required case set must be complete, all PASS.
- Exact fixture-only configuration policy; network and debugging disabled.
- Synthetic source findings default to deny. Only a single, exact content fingerprint match for an allowlisted INFO rule can be waived, with candidate revision, independent reviewer, written reason and a maximum seven-day window.
- Compare a rollback receipt's candidate/target digests and reconstructed baseline content; require a passing health receipt. This is a simulated artifact rehearsal, not a real restore.
- Human review record independently binds the exact revision and manifest pin, decision, reviewer and expiry. A blocked CI result cannot become eligible via approval.

See [ADR-001](ADR-001.md) for decisions and limitations. The tests deliberately construct invalid evidence; a green test suite means the rejection paths behave as expected.

## Boundary and future work

The fixture generator creates illustrative receipts rather than running a source scanner, compiling a real artifact, exercising a real service or restoring a database. SHA-256 detects changes only if an external pin is trusted; it is not a signature, access control or trusted timestamp. Approval records are plain JSON, not authenticated identities. This lab does not provide tamper-proof storage, deployment, runtime controls, real rollback proof, or production accreditation. Next steps for a real system would be authenticated builder/test attestations, signed review with RBAC, independently controlled append-only evidence, real staged rollback rehearsal, and separation of deployment credentials from CI.
