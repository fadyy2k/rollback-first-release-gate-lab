# Release-review operator runbook

**Scope:** one local review lane, fictional weather-display evidence, no network/deploy capabilities.
The SQLite journal models control-plane behavior. The separate recovery exercise performs an actual
backup and restore of a tiny synthetic SQLite database; it does not restore a production database or
run the candidate software.

## Stage gates and escalation

| Stage | Synthetic actor | Acceptance evidence | Stop/hold condition |
| --- | --- | --- | --- |
| Register | `builder-demo` | independently retained revision + pin | wrong identity, duplicate or superseded pin |
| Validate | `reviewer-demo` | exact candidate evidence; every required case passes | mismatched digest, nonreviewable finding, expired exception |
| Rehearse | `recovery-demo` | fresh validation + independently executed isolated fixture restore, matching digest and healthy row/schema checks | corrupt or incomplete backup; fresh drill required |
| Approve | `operator-demo` | passing prior stages + explicit expiry (max 8h) | evidence changed, stale validation, failed/absent drill |
| Review | independent consumer | current evidence still passes, approved pin active, approval unexpired, audit head agrees | no automatic release; any refusal or unresolved state stays on hold |

A technical result expires after 24 hours. A fresh validation invalidates the previous recovery and
approval steps. A fresh recovery drill invalidates approval. Registering another pin supersedes all
prior state in the lane. A revoked approval is never restored by retrying a previous request.

## Reproduce the complete local scenario

Run from the repository root with Python 3.10+:

```bash
python -B workflow_demo.py
python -B -m unittest discover -s tests -v
```

The scenario creates an isolated temporary workspace, registers a candidate, validates it, runs an
intentionally corrupt-backup rehearsal, verifies approval is refused, repeats with a healthy rehearsal,
records an eight-hour-or-shorter approval, retries the same request ID, checks the resulting state,
checks expiry, revokes, and verifies the audit chain. No persistent output or network request occurs.

## Interface contract

```bash
python -B workflow.py --help
python -B workflow.py --db review.sqlite approve --help
```

Every CLI operation accepts an explicit independent `--expected-head`. Start an empty lane with
64 zeroes; on each **successful** mutating call retain the returned `head` independently of the
database before issuing the next call. The bundled demo demonstrates this sequence without requiring a
manual shell parser.

Mutation requests require a unique `--request-id`, a synthetic actor, UTC timestamp, evidence pin and
revision. A retry with the same request ID and identical normalized fields returns a marked historical
receipt, not a fresh eligibility assessment. A conflicting retry refuses. The expected-head check
precedes idempotency lookup, so a retry with a stale head refuses even if the first request actually
committed. Compare an independently retained checkpoint and recover the latest *trusted* head before
reconciling an ambiguous response; do not blindly accept a new local head.

`status` recomputes the evidence gate and reads the active lane without creating or modifying a
database. Exit 0 means the command succeeded, not that a release is eligible. Consumers must evaluate
the JSON `decision`. Exit 2 means invalid input, policy refusal, or storage failure. A recorded
validation/drill failure is a valid event but is not a passing stage.

## Recovery evidence

The fixture exercise creates a two-row, version-1 database. It captures a digest over schema,
ordered rows and schema version, takes SQLite's backup, then intentionally changes schema and values
on the disposable working copy. It restores into a **separate** temporary database, checks integrity,
schema version, row count and the baseline's logical digest. This verifies a simple actual backup
and restore technique. All fault scenarios work on temporary copies:

- `corrupt-backup`: invalid database bytes; restore is refused.
- `missing-baseline-row`: internally valid SQLite file with missing data; integrity alone is not
  sufficient, logical digest and health checks fail.

A passing drill is bound to the reviewed pin by the journal event, not a claim that the candidate
artifact ran against restored data. That extra compatibility guarantee needs a real test harness.

## Containment and operational tradeoffs

- Stop on stale evidence, clock rollback, corrupt journal, failed rehearsals or head mismatch.
- Preserve the journal and candidate evidence when investigating. Work on independent copies; repair is
  not an in-place edit. There is no automatic rollback to a previously approved candidate.
- Audit hashes are a consistency check, not an authenticated immutable store. A party with database
  write access can rewrite every hash; the externally trusted checkpoint is the detection boundary.
- SQLite gives this single-lane exercise atomic insert/compare-and-swap behavior with short write locks.
  A production control plane needs durable replicated storage, authenticated actors, signed input and
  receipts, a trusted clock, bounded storage and explicit tested disaster recovery.
- The actual production acceptance policy must cover service health, schema compatibility, immutable
  restore sources, real application smoke tests, and an independently approved deployment process.
