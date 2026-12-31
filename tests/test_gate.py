import copy
import json
import tempfile
import unittest
from pathlib import Path

from fixtures import AT, REVISION, generate, seal, write
from gate import fingerprint, json_load, verify, when


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name) / "bundle"
        self.pin = generate(self.bundle)

    def run_gate(self, **kwargs):
        return verify(self.bundle, kwargs.get("pin", self.pin),
                      kwargs.get("revision", REVISION), when(AT), kwargs.get("approval"))

    def change(self, name, fn):
        obj = json_load(self.bundle / name)
        fn(obj)
        write(self.bundle / name, obj)
        self.pin = seal(self.bundle)  # Simulate new evidence receipt, test policy not file tamper.

    def test_green_ci_requires_human(self):
        out = self.run_gate()
        self.assertEqual((out["ci"], out["release"]), ("PASS", "AWAITING_APPROVAL"))
        self.assertEqual(len(out["waived"]), 1)

    def approve(self):
        return {"decision":"APPROVE", "reviewer":"operator-demo", "revision": REVISION,
                "evidence_pin":self.pin, "issued_at":"2030-01-02T00:00:00Z",
                "expires_at":"2030-01-04T00:00:00Z"}

    def test_valid_review_simulation_only(self):
        self.assertEqual(self.run_gate(approval=self.approve())["release"],
                         "ELIGIBLE_SIMULATION_ONLY")

    def test_stale_approval(self):
        a = self.approve()
        a["evidence_pin"] = "0" * 64
        self.assertEqual(self.run_gate(approval=a)["release"], "AWAITING_APPROVAL")

    def test_self_approval(self):
        a = self.approve()
        a["reviewer"] = "builder-demo"
        self.assertFalse(self.run_gate(approval=a)["approval_valid"])

    def test_expired_approval(self):
        a = self.approve()
        a["expires_at"] = AT
        self.assertFalse(self.run_gate(approval=a)["approval_valid"])

    def test_tampered_file(self):
        (self.bundle / "source.txt").write_text("changed")
        self.assertFalse(self.run_gate()["checks"]["file_digests"])

    def test_reseal_does_not_preserve_pin(self):
        (self.bundle / "source.txt").write_text("changed")
        seal(self.bundle)
        self.assertFalse(self.run_gate()["checks"]["immutable_evidence"])

    def test_wrong_revision(self):
        self.assertEqual(self.run_gate(revision="wrong")["ci"], "FAIL")

    def test_debug_enabled(self):
        self.change("config.json", lambda x: x.update(debug=True))
        self.assertFalse(self.run_gate()["checks"]["configuration"])

    def test_missing_test_case(self):
        self.change("tests.json", lambda x: x["cases"].pop("health"))
        self.assertFalse(self.run_gate()["checks"]["test_manifest"])

    def test_failed_case(self):
        self.change("tests.json", lambda x: x["cases"].update(health="FAIL"))
        self.assertFalse(self.run_gate()["checks"]["test_manifest"])

    def test_wrong_artifact_test_binding(self):
        self.change("tests.json", lambda x: x.update(artifact_sha256="0"*64))
        self.assertFalse(self.run_gate()["checks"]["test_manifest"])

    def test_expired_exception(self):
        self.change("exceptions.json", lambda x: x[0].update(expires_at=AT))
        self.assertFalse(self.run_gate()["checks"]["source_findings"])

    def test_fingerprint_mismatch(self):
        self.change("findings.json", lambda x: x[0].update(content="New annotation"))
        self.assertFalse(self.run_gate()["checks"]["source_findings"])

    def test_non_allowlisted_severity_not_waived(self):
        self.change("findings.json", lambda x: x[0].update(severity="HIGH"))
        fp = fingerprint(json_load(self.bundle / "findings.json")[0])
        self.change("exceptions.json", lambda x: x[0].update(fingerprint=fp))
        self.assertFalse(self.run_gate()["checks"]["source_findings"])

    def test_too_long_exception(self):
        self.change("exceptions.json", lambda x: x[0].update(expires_at="2030-02-01T00:00:00Z"))
        self.assertFalse(self.run_gate()["checks"]["source_findings"])

    def test_rollback_restored_payload_mismatch(self):
        self.change("rollback.json", lambda x: x["restored"].update(label="different"))
        self.assertFalse(self.run_gate()["checks"]["rollback_rehearsal"])

    def test_rollback_health_fail(self):
        self.change("rollback.json", lambda x: x.update(health="FAIL"))
        self.assertEqual(self.run_gate(approval=self.approve())["release"], "BLOCKED")

    def test_malformed_json(self):
        (self.bundle / "config.json").write_text("{")
        self.pin = seal(self.bundle)
        self.assertEqual(self.run_gate()["ci"], "FAIL")


if __name__ == "__main__":
    unittest.main()
