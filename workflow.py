"""Local release review ledger. Synthetic evidence and decisions only; never deploys."""
import argparse
import json
import re
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

from gate import canonical, sha, verify, when, HEX
from recovery import demonstrate

ZERO = "0" * 64
TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
ACTIONS = {"register", "validate", "drill", "approve", "revoke"}
ROLES = {"register": "builder-demo", "validate": "reviewer-demo",
         "drill": "recovery-demo", "approve": "operator-demo", "revoke": "operator-demo"}
MAX_VALIDATION_AGE = timedelta(hours=24)
MAX_APPROVAL = timedelta(hours=8)


class Refused(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Refused(message)


def stamp(value):
    return when(value).isoformat()


def open_db(path, readonly=False):
    if readonly:
        # Explicit read-only URI: never creates a missing database.
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    else:
        db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        seq INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
        request_hash TEXT NOT NULL, payload TEXT NOT NULL,
        prior_hash TEXT NOT NULL, digest TEXT NOT NULL)""")


def event_digest(seq, request_id, request_hash, payload, previous):
    return sha(canonical({"seq": seq, "request_id": request_id, "request_hash": request_hash,
                          "payload": payload, "prior_hash": previous}))


def load_events(db, expected_head=None):
    previous = ZERO
    values = []
    for row in db.execute("SELECT * FROM events ORDER BY seq"):
        try:
            data = json.loads(row["payload"])
            digest = event_digest(row["seq"], row["request_id"], row["request_hash"], data, previous)
        except (ValueError, TypeError, KeyError):
            raise Refused("invalid audit record") from None
        require(row["seq"] == len(values) + 1 and row["prior_hash"] == previous
                and row["digest"] == digest and canonical(data).decode() == row["payload"],
                "audit chain mismatch")
        values.append({"seq": row["seq"], "request_id": row["request_id"],
                       "request_hash": row["request_hash"], "digest": digest, **data})
        previous = digest
    if expected_head is not None:
        require(previous == expected_head, "audit head does not match retained checkpoint")
    return values, previous


def fold(events):
    state = {}
    for event in events:
        kind = event["action"]
        if kind == "register":
            state = {"pin": event["pin"], "revision": event["revision"],
                     "builder": event["actor"], "registered": event["at"]}
        else:
            require(state.get("pin") == event["pin"], "audit candidate mismatch")
            if kind == "validate":
                state.update(validation=event)
                # Every fresh validation requires a new drill and review.
                state.pop("drill", None)
                state.pop("approval", None)
            elif kind == "drill":
                state.update(drill=event)
                state.pop("approval", None)
            elif kind == "approve":
                state.update(approval=event)
            elif kind == "revoke":
                state.pop("approval", None)
            else:
                raise Refused("unknown audit action")
    return state


def current_gate(bundle, pin, revision, at):
    # Re-read pinned evidence for every operation requiring current eligibility.
    result = verify(bundle, pin, revision, at)
    if result.get("author") != ROLES["register"]:
        result["ci"] = "FAIL"
        result["release"] = "BLOCKED"
        result["checks"]["fixture_builder_identity"] = False
    return result


def freshness(state, at):
    return ("validation" in state and state["validation"]["gate"]["ci"] == "PASS"
            and when(state["validation"]["at"]) <= at
            and at - when(state["validation"]["at"]) <= MAX_VALIDATION_AGE)


def evaluate_state(state, bundle, at):
    if not state:
        return "NO_CANDIDATE"
    if not freshness(state, at):
        return "VALIDATION_REQUIRED"
    if current_gate(bundle, state["pin"], state["revision"], at)["ci"] != "PASS":
        return "EVIDENCE_BLOCKED"
    if state.get("drill", {}).get("recovery", {}).get("result") != "PASS":
        return "RECOVERY_REQUIRED"
    approval = state.get("approval")
    if not approval or not when(approval["at"]) <= at < when(approval["expires"]):
        return "AWAITING_APPROVAL"
    return "ELIGIBLE_SIMULATION_ONLY"


def mutate(db, action, request_id, actor, at, pin, revision, bundle=None,
           expires=None, fault=None, expected_head=None):
    require(action in ACTIONS and ROLES[action] == actor, "role not permitted")
    require(bool(TOKEN.fullmatch(request_id)) and bool(TOKEN.fullmatch(revision))
            and bool(HEX.fullmatch(pin)), "invalid request identity")
    require((expires is not None) == (action == "approve"), "expiry applies to approvals only")
    require(fault is None or (action == "drill" and fault in {"corrupt-backup", "missing-baseline-row"}),
            "fault applies to recovery drill only")
    timestamp = when(at)
    request = {"action": action, "actor": actor, "at": stamp(at), "pin": pin, "revision": revision,
               "expires": stamp(expires) if expires else None, "fault": fault}
    request_hash = sha(canonical(request))
    db.execute("BEGIN IMMEDIATE")
    try:
        init(db)
        events, head = load_events(db, expected_head)
        existing = next((e for e in events if e["request_id"] == request_id), None)
        if existing:
            require(existing["request_hash"] == request_hash, "request ID already used with different input")
            db.commit()
            return {"historical_replay": True, "event": existing, "head": head,
                    "notice": "Historical receipt only; use status for current eligibility."}
        require(not events or timestamp >= when(events[-1]["at"]), "non-monotonic review clock")
        state = fold(events)
        data = dict(request)
        if action == "register":
            require(not any(e["action"] == "register" and e["pin"] == pin for e in events),
                    "pin already registered; superseded evidence cannot be reactivated")
            require(bundle is not None, "bundle required")
            require((gate := current_gate(bundle, pin, revision, timestamp)).get("checks", {}).get("immutable_evidence")
                    is True and gate.get("author") == actor, "candidate pin or revision not verified")
        else:
            require(state and state["pin"] == pin and state["revision"] == revision,
                    "candidate not active")
            if action in {"validate", "drill", "approve"}:
                require(bundle is not None, "bundle required")
                gate = current_gate(bundle, pin, revision, timestamp)
                if action == "validate":
                    data["gate"] = gate
                else:
                    require(freshness(state, timestamp) and gate["ci"] == "PASS",
                            "fresh passing validation and unchanged evidence required")
                    if action == "drill":
                        # This is an independent fixture exercise, not an actual candidate datastore.
                        data["recovery"] = demonstrate(fault)
                    elif action == "approve":
                        require(state.get("drill", {}).get("recovery", {}).get("result") == "PASS",
                                "passing recovery drill required")
                        end = when(expires)
                        require(timestamp < end <= timestamp + MAX_APPROVAL,
                                "approval lifetime must be positive and at most eight hours")
            elif action == "revoke":
                require("approval" in state, "no approval to revoke")
        seq = len(events) + 1
        digest = event_digest(seq, request_id, request_hash, data, head)
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                   (seq, request_id, request_hash, canonical(data).decode(), head, digest))
        db.commit()
        return {"historical_replay": False, "event": {"seq": seq, "digest": digest, **data},
                "head": digest}
    except BaseException:
        db.rollback()
        raise


def inspect(db, bundle, at, expected_head=None):
    events, head = load_events(db, expected_head)
    timestamp = when(at)
    require(not events or timestamp >= when(events[-1]["at"]), "status time precedes latest event")
    state = fold(events)
    return {"candidate": state.get("revision"), "pin": state.get("pin"), "event_count": len(events),
            "head": head, "decision": evaluate_state(state, bundle, timestamp),
            "anchor_verified": expected_head is not None}


def audit(db, expected_head=None):
    events, head = load_events(db, expected_head)
    fold(events)
    return {"chain": "PASS", "event_count": len(events), "head": head,
            "anchor_verified": expected_head is not None, "events": events}


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in sorted(ACTIONS):
        p = sub.add_parser(action)
        for field in ("request-id", "actor", "at", "pin", "revision"):
            p.add_argument("--" + field, required=True)
        if action != "revoke":
            p.add_argument("--bundle", type=Path, required=True)
        if action == "approve":
            p.add_argument("--expires", required=True)
        if action == "drill":
            p.add_argument("--fault", choices=["corrupt-backup", "missing-baseline-row"])
        p.add_argument("--expected-head", required=True)
    p = sub.add_parser("audit")
    p.add_argument("--expected-head", required=True)
    p = sub.add_parser("status")
    p.add_argument("--at", required=True)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--expected-head", required=True)
    args = parser.parse_args()
    try:
        if args.action in {"audit", "status"}:
            with open_db(args.db, readonly=True) as db:
                out = audit(db, args.expected_head) if args.action == "audit" else inspect(
                    db, args.bundle, args.at, args.expected_head)
        else:
            with open_db(args.db) as db:
                out = mutate(db, args.action, args.request_id, args.actor, args.at, args.pin,
                             args.revision, getattr(args, "bundle", None), getattr(args, "expires", None),
                             getattr(args, "fault", None), args.expected_head)
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0
    except Refused as err:
        print(json.dumps({"decision": "REFUSED", "reason": str(err)}))
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError):
        print(json.dumps({"decision": "REFUSED", "reason": "invalid input or ledger unavailable"}))
    return 2


if __name__ == "__main__":
    sys.exit(cli())
