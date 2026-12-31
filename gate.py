"""Offline synthetic release evidence evaluator. No deployment capability."""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FILES = {"source.txt", "artifact.json", "config.json", "tests.json",
         "findings.json", "exceptions.json", "baseline.json", "rollback.json"}
REQUIRED_TESTS = {"format", "startup", "compatibility", "health"}
REVIEWABLE = {"LAB-STYLE-NOTE"}
HEX = re.compile(r"[0-9a-f]{64}\Z")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def parse_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    def reject_constant(value):
        raise ValueError("non-finite JSON number")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant)


def read_regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("regular file required")
    # Bound input size, even when a file grows after its initial size check.
    with path.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("oversized evidence file")
    return data


def json_load(path):
    return parse_json(read_regular(path))


def fingerprint(finding):
    return sha(canonical({k: finding[k] for k in ("rule", "file", "content", "severity")}))


def when(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamps require an offset")
    return dt.astimezone(timezone.utc)


def verify(bundle, expected_pin, expected_revision, at, approval=None):
    out = {"ci": "FAIL", "release": "BLOCKED", "checks": {}, "waived": []}
    def check(name, value):
        out["checks"][name] = bool(value)
        return bool(value)

    try:
        if bundle.is_symlink() or not bundle.is_dir():
            raise ValueError("regular bundle directory required")
        manifest = json_load(bundle / "manifest.json")
        pin = sha(canonical(manifest))
        out["evidence_pin"] = pin
        valid = (type(manifest["schema"]) is int and manifest["schema"] == 1 and manifest["revision"] == expected_revision
                 and isinstance(expected_pin, str) and HEX.fullmatch(expected_pin)
                 and pin == expected_pin and set(manifest["files"]) == FILES)
        if not check("immutable_evidence", valid):
            return out
        out["author"] = manifest["author"]
        contents = {}
        for filename, digest in manifest["files"].items():
            path = bundle / filename
            try:
                contents[filename] = read_regular(path)
            except (OSError, ValueError):
                check("file_digests", False)
                return out
            if sha(contents[filename]) != digest:
                check("file_digests", False)
                return out
        check("file_digests", True)
        def load(name):
            return parse_json(contents[name])
        artifact = load("artifact.json")
        revision = manifest["revision"]
        digest = manifest["files"]["artifact.json"]
        check("revision_source_binding",
              artifact["revision"] == revision and
              artifact["source_sha256"] == manifest["files"]["source.txt"])
        config = load("config.json")
        check("configuration",
              config == {"mode": "simulation", "network": False, "debug": False})
        tests = load("tests.json")
        check("test_manifest",
              tests["revision"] == revision and tests["artifact_sha256"] == digest
              and set(tests["cases"]) == REQUIRED_TESTS
              and all(result == "PASS" for result in tests["cases"].values()))

        findings = load("findings.json")
        exceptions = load("exceptions.json")
        unwaived = []
        for finding in findings:
            fp = fingerprint(finding)
            matches = [e for e in exceptions if
                       e["fingerprint"] == fp and e["rule"] == finding["rule"] and
                       e["revision"] == revision and e["reviewer"] != manifest["author"] and
                       bool(e["reason"].strip()) and
                       when(e["issued_at"]) <= at < when(e["expires_at"]) and
                       (when(e["expires_at"]) - when(e["issued_at"])).total_seconds() <= 7*86400]
            if finding["rule"] in REVIEWABLE and finding["severity"] == "INFO" and len(matches) == 1:
                out["waived"].append(fp)
            else:
                unwaived.append(fp)
        check("source_findings", not unwaived)
        out["unwaived"] = unwaived

        baseline = load("baseline.json")
        rollback = load("rollback.json")
        baseline_digest = manifest["files"]["baseline.json"]
        # Fixture-only reconstruction: verify actual restored content against baseline.
        check("rollback_rehearsal",
              baseline["revision"] != revision
              and rollback["from_sha256"] == digest
              and rollback["target_sha256"] == baseline_digest
              and rollback["restored"] == baseline
              and sha(canonical(rollback["restored"])) == sha(canonical(baseline))
              and rollback["health"] == "PASS")
        if not all(out["checks"].values()):
            return out
        out["ci"] = "PASS"
        out["release"] = "AWAITING_APPROVAL"
        if approval is not None:
            # Reviewer's identity is synthetic. In production require signed/authenticated approval.
            valid = (approval["decision"] == "APPROVE" and approval["revision"] == revision
                     and approval["evidence_pin"] == pin and approval["reviewer"] != manifest["author"]
                     and bool(approval["reviewer"].strip())
                     and when(approval["issued_at"]) <= at < when(approval["expires_at"]))
            out["approval_valid"] = bool(valid)
            if valid:
                out["release"] = "ELIGIBLE_SIMULATION_ONLY"
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as err:
        out["error"] = f"invalid evidence: {type(err).__name__}"
        out["ci"] = "FAIL"
        out["release"] = "BLOCKED"
        return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--pin", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--at", required=True, help="Explicit review timestamp with UTC offset")
    parser.add_argument("--approval", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.bundle, args.pin, args.revision, when(args.at),
                        json_load(args.approval) if args.approval else None)
    except (OSError, ValueError, TypeError):
        print('{"ci":"FAIL","release":"BLOCKED","error":"invalid input"}')
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ci"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
