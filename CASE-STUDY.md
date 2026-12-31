# Case study: a rollback-first approach to release governance

**Engineering practice:** independent release validation and operational risk management  
**Public artifact:** a fictional, offline reference implementation, not a reproduction of an employer's system

## The problem

A software release is a collection of interdependent claims. The build must correspond to the intended source revision. The checks must cover the intended scope. A configuration review and an acceptable security finding assessment must refer to the same candidate. A recovery plan must account for the version being replaced. Finally, someone with appropriate authority must decide whether to release.

In enterprise engineering work, I supervised the development and operation of an independent release-validation lab and coordinated the review between development and infrastructure teams. My role was to define the acceptance boundary, review evidence, direct follow-up work, and preserve a separate deployment decision. Rather than equating a passing pipeline with production readiness, I required the team to account for the complete validation scope and recovery evidence.

## Constraints

- Keep validation isolated from production and avoid unnecessary disruption to running services.
- Preserve the ability to recover before making a change.
- Review findings against the specific candidate rather than suppressing whole categories.
- Make missing or skipped evidence visible rather than treat it as a pass.
- Separate development, independent review and operational authorization.
- Keep restricted evidence private and avoid disclosing operational details.

## Design decisions I directed

| Decision | Reason |
|---|---|
| Independent validation environment | Review the candidate without relying solely on its application team's pipeline or changing live systems. |
| Candidate-specific evidence | Prevent evidence for one revision or artifact being mistaken for evidence about another. |
| Complete required-check scope | A passed subset is not the same as a completed readiness review; missing cases remain visible. |
| Narrow, reviewed exceptions | Make the finding, scope, reason and duration explicit so related findings remain subject to review. |
| Restore and rollback rehearsal | Validate recovery and compatibility before release, rather than relying only on a written rollback plan. |
| Separate release authorization | Passing checks are evidence for a decision, not the authority to execute it. |

The design required coordination across engineering and infrastructure. Developers provided revision-specific candidate evidence; an independent validation environment ran checks; infrastructure operators provided deployment and recovery readiness evidence; I supervised review and set the release-approval boundary. Operational details and team-specific implementations are intentionally omitted.

## Generalized architecture

This diagram is a reusable model derived from the engineering approach, not an infrastructure diagram of any private environment.

```mermaid
flowchart TD
    A[Build candidate] --> B[Revision and artifact identity]
    B --> C[Independent isolated validation]
    C --> D[Required tests and configuration review]
    C --> E[Source and artifact security review]
    C --> F[Restore and rollback rehearsal]
    G[Reviewed rollback baseline] --> F
    E --> H[Scoped exception review]
    D --> I[Candidate evidence record]
    H --> I
    F --> I
    I --> J{Required technical checks complete?}
    J -->|No or unknown| K[Hold and investigate]
    J -->|Yes| L[Ready for separate operational review]
    M[Authorized reviewer] --> L
    L --> N{Explicit release decision?}
    N -->|No| K
    N -->|Yes| O[Eligible for controlled release]
```

This pattern has three boundaries: candidate identity, technical validation and release authorization. Each consumes evidence from the preceding boundary, but none substitutes for another. A production implementation would additionally need trusted attestation and appropriately controlled operational credentials.

## Validation and rollback methodology

1. **Identify the candidate.** Record the source revision and exact artifact digest. Treat newly built or changed artifacts as separate candidates requiring evidence.
2. **Check the scope.** Review source, artifact, configuration and required behavioral/security checks in isolation. Distinguish PASS from FAIL, SKIPPED and UNKNOWN; the required scope is only complete if every required check is accounted for.
3. **Review exceptions individually.** Confirm what was reported and how it is identified. Document the reason for acceptance, its scope and expiry. Leave nonmatching or unrelated findings visible.
4. **Validate recovery.** Select a reviewed baseline and confirm its availability. In a real rehearsal, verify that relevant data can be restored and that the prior artifact can run against a compatible recovered state. Assess startup and health before accepting the rollback path.
5. **Reconcile evidence.** If candidate identity, scope, configuration or rollback baseline changes, review the affected evidence again.
6. **Keep release authorization separate.** Present the technical result and any release blockers to the responsible reviewer. Keep deployment outside validation and authorize it through the established operational process.

The actual work established an independent validation process, produced candidate-specific technical results, exercised isolated recovery and rollback checks, and maintained a separate release decision. These are process and validation outcomes rather than claims that every candidate was released or that every future recovery would succeed.

## Tradeoffs

| Tradeoff | Approach |
|---|---|
| Validation speed vs. completeness | Run a predictable required suite before reporting a final result; use explicit partial results when the full scope is unavailable. |
| Exception friction vs. review quality | Bind exceptions narrowly and expire them; accept repeat review rather than silently accumulating broad suppressions. |
| Recovery test effort vs. change risk | Treat a reviewed baseline and rehearsal as part of readiness, even when that means a new candidate cannot inherit old rollback evidence. |
| Independent checks vs. duplicated effort | Reuse reproducible evidence where candidate identity and scope match; preserve independent review of sensitive decisions. |
| Automated checks vs. accountability | Automate technical verification, keep a person accountable for the actual release decision. |

## What I learned

- A green status is meaningful only when the checked scope and candidate identity are known.
- A rollback target must be reviewed as carefully as the candidate. Restore success alone does not establish that a previous application artifact will run correctly.
- The value of an exception mechanism is the ability to explain and re-evaluate a specific exception, not the ability to drive a dashboard to zero.
- Keeping release approval outside a technical pipeline produces a clearer handoff between engineering and operations.

## Reproducible public reference lab

The code in this repository is a newly constructed **synthetic demonstration** of these principles. It uses fictional weather-display artifacts, invented findings, an offline verifier and plain JSON review records. No employer code, internal configuration, production data or restricted evidence is used.

| Principle | Demonstrated by the synthetic lab |
|---|---|
| Candidate-specific evidence | Canonical manifest pin, revision and artifact-digest binding, required-test receipts |
| Complete scope | Expected-test set and pass-only validation; missing or failed case rejection |
| Scoped exceptions | Exact fingerprint, synthetic allowlist rule, reviewer and expiry checks |
| Recovery rehearsal | Candidate/target digest comparison and verification of a fictional reconstructed baseline and health receipt |
| Separate authorization | Technical PASS produces awaiting-approval; a separately bound synthetic review changes the result to simulation eligibility only |

### Independently authored v2 extension

The reference lab now includes durable SQLite review history, candidate supersession, request
idempotency, role-labelled validation/recovery/approval and expiration checks. It also executes
a real backup and isolated recovery of a generated two-row SQLite fixture (including intentional
corruption and missing-row faults). These features are newly implemented portfolio demonstrations;
they do not describe the employer's control plane or production data. See the
[operator runbook](docs/OPERATIONS.md) and [ADR-002](docs/ADR-002.md).

Run the tests and demonstrations using Python's standard library:

```bash
python -B -m unittest discover -s tests -v
python -B demo.py
python -B workflow_demo.py
```

The verified local demo shows a technically green candidate waiting for approval, a separately reviewed candidate eligible for simulation, a tampered bundle blocked and a newly sealed but policy-violating bundle also blocked.

**Limits:** The demo is not a scanner, production deployment system, production or candidate-software recovery test, or authenticated approval system. The implemented SQLite recovery exercise is confined to generated local data. The real-world pattern requires signed or authenticated evidence, independently controlled storage and access, trusted time, genuine recovery rehearsals and operational approval. See the [README](README.md) and [ADR](ADR-001.md).
