import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fixtures import generate, seal, write, REVISION
from gate import canonical, json_load, sha
from recovery import demonstrate
from workflow import ZERO, Refused, open_db, mutate, inspect, audit

AT = "2030-01-03T12:00:00Z"
EXPIRY = "2030-01-03T13:00:00Z"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bundle = self.root / "evidence"
        self.pin = generate(self.bundle)
        self.path = self.root / "ledger.sqlite"
        self.db = open_db(self.path)
        self.addCleanup(self.db.close)
        self.head = ZERO

    def operation(self, action, id, actor=None, at=AT, **kwargs):
        actor = actor or {"register": "builder-demo", "validate": "reviewer-demo",
                          "drill": "recovery-demo", "approve": "operator-demo",
                          "revoke": "operator-demo"}[action]
        result = mutate(self.db, action, id, actor, at, self.pin, REVISION,
                        self.bundle, expected_head=self.head, **kwargs)
        self.head = result["head"]
        return result

    def register(self):
        return self.operation("register", "register")

    def validated(self):
        self.register()
        return self.operation("validate", "validate")

    def ready(self):
        self.validated()
        return self.operation("drill", "drill")

    def approve(self, **kwargs):
        self.ready()
        return self.operation("approve", "approve", expires=EXPIRY, **kwargs)

    def decision(self, at=AT):
        return inspect(self.db, self.bundle, at, self.head)["decision"]

    def test_candidate_only_requires_validation(self):
        self.register()
        self.assertEqual(self.decision(), "VALIDATION_REQUIRED")

    def test_no_green_to_direct_approval(self):
        self.validated()
        self.assertEqual(self.decision(), "RECOVERY_REQUIRED")
        with self.assertRaisesRegex(Refused, "passing recovery"):
            self.operation("approve", "approve", expires=EXPIRY)
        self.assertEqual(audit(self.db, self.head)["event_count"], 2)

    def test_ready_requires_separate_approval(self):
        self.ready()
        self.assertEqual(self.decision(), "AWAITING_APPROVAL")

    def test_approved_is_simulation_only(self):
        self.approve()
        self.assertEqual(self.decision(), "ELIGIBLE_SIMULATION_ONLY")

    def test_receipt_expires_at_boundary(self):
        self.approve()
        self.assertEqual(self.decision(EXPIRY), "AWAITING_APPROVAL")

    def test_revoke(self):
        self.approve()
        self.operation("revoke", "revoke")
        self.assertEqual(self.decision(), "AWAITING_APPROVAL")

    def test_role_enforced(self):
        self.ready()
        with self.assertRaisesRegex(Refused, "role not permitted"):
            self.operation("approve", "approve", actor="builder-demo", expires=EXPIRY)

    def test_approval_lifetime_bounded(self):
        self.ready()
        with self.assertRaisesRegex(Refused, "at most eight"):
            self.operation("approve", "approve", expires="2030-01-04T12:00:00Z")

    def test_idempotent_retry_no_append(self):
        first = self.approve()
        second = self.operation("approve", "approve", expires=EXPIRY)
        self.assertTrue(second["historical_replay"])
        self.assertEqual(first["event"]["digest"], second["event"]["digest"])
        self.assertEqual(audit(self.db, self.head)["event_count"], 4)

    def test_retry_conflict(self):
        self.approve()
        with self.assertRaisesRegex(Refused, "request ID"):
            self.operation("approve", "approve", expires="2030-01-03T14:00:00Z")
        self.assertEqual(audit(self.db, self.head)["event_count"], 4)

    def test_retry_after_revoke_remains_historical(self):
        self.approve()
        self.operation("revoke", "revoke")
        receipt = self.operation("approve", "approve", expires=EXPIRY)
        self.assertTrue(receipt["historical_replay"])
        self.assertEqual(self.decision(), "AWAITING_APPROVAL")

    def test_recovery_corruption_prevents_approval(self):
        self.validated()
        result = self.operation("drill", "corrupt", fault="corrupt-backup")
        self.assertEqual(result["event"]["recovery"]["result"], "FAIL")
        with self.assertRaises(Refused):
            self.operation("approve", "approve", expires=EXPIRY)

    def test_recovery_mismatched_logical_rows(self):
        self.validated()
        result = self.operation("drill", "row-loss", fault="missing-baseline-row")
        record = result["event"]["recovery"]
        self.assertEqual(record["result"], "FAIL")
        self.assertNotEqual(record["baseline_sha256"], record["restored_sha256"])
        self.assertEqual(self.decision(), "RECOVERY_REQUIRED")

    def test_successful_drill_is_real_sqlite_restore(self):
        record = demonstrate()
        self.assertEqual(record["result"], "PASS")
        self.assertTrue(record["changed_state"] and record["restored_health"])
        self.assertEqual(record["baseline_sha256"], record["restored_sha256"])

    def test_new_validation_invalidates_drill_and_approval(self):
        self.approve()
        self.operation("validate", "revalidate")
        self.assertEqual(self.decision(), "RECOVERY_REQUIRED")

    def test_new_drill_invalidates_approval(self):
        self.approve()
        self.operation("drill", "redrill")
        self.assertEqual(self.decision(), "AWAITING_APPROVAL")

    def test_tamper_after_approval(self):
        self.approve()
        (self.bundle / "source.txt").write_text("tampered")
        self.assertEqual(self.decision(), "EVIDENCE_BLOCKED")

    def test_freshness(self):
        self.ready()
        self.assertEqual(self.decision("2030-01-04T12:00:01Z"), "VALIDATION_REQUIRED")

    def test_backward_clock_refused(self):
        self.register()
        with self.assertRaisesRegex(Refused, "non-monotonic"):
            self.operation("validate", "validate", at="2030-01-03T11:00:00Z")

    def test_supersession_invalidates_review(self):
        self.approve()
        old_pin = self.pin
        obj = json_load(self.bundle / "rollback.json")
        obj["extra_fixture_note"] = "new evidence"
        write(self.bundle / "rollback.json", obj)
        self.pin = seal(self.bundle)
        self.operation("register", "candidate-two")
        self.assertEqual(self.decision(), "VALIDATION_REQUIRED")
        with self.assertRaisesRegex(Refused, "candidate not active"):
            mutate(self.db, "validate", "stale", "reviewer-demo", AT,
                   old_pin, REVISION, self.bundle, expected_head=self.head)

    def test_same_pin_cannot_register_again(self):
        self.register()
        with self.assertRaisesRegex(Refused, "pin already"):
            self.operation("register", "other")

    def test_audit_tamper_detected(self):
        self.approve()
        self.db.execute("UPDATE events SET payload='{}' WHERE seq=2")
        self.db.commit()
        with self.assertRaisesRegex(Refused, "chain mismatch"):
            audit(self.db, self.head)

    def test_truncation_detected_by_external_anchor(self):
        self.approve()
        self.db.execute("DELETE FROM events WHERE seq=4")
        self.db.commit()
        with self.assertRaisesRegex(Refused, "retained checkpoint"):
            audit(self.db, self.head)
        self.assertEqual(audit(self.db)["event_count"], 3)  # local chain alone insufficient

    def test_expected_head_conflict_blocks_write(self):
        self.register()
        with self.assertRaisesRegex(Refused, "retained checkpoint"):
            mutate(self.db, "validate", "stale", "reviewer-demo", AT,
                   self.pin, REVISION, self.bundle, expected_head=ZERO)

    def test_reopen_preserves_state(self):
        self.approve()
        with open_db(self.path, readonly=True) as reopened:
            self.assertEqual(inspect(reopened, self.bundle, AT, self.head)["decision"],
                             "ELIGIBLE_SIMULATION_ONLY")

    def test_missing_db_read_only_does_not_create(self):
        p = self.root / "does-not-exist.sqlite"
        with self.assertRaises(sqlite3.OperationalError):
            open_db(p, readonly=True)
        self.assertFalse(p.exists())

    def test_manifest_symlink_rejected(self):
        manifest = self.bundle / "manifest.json"
        moved = self.root / "manifest-copy.json"
        manifest.rename(moved)
        manifest.symlink_to(moved)
        with self.assertRaisesRegex(Refused, "pin or revision"):
            self.register()

    def test_oversized_evidence_blocks(self):
        self.approve()
        (self.bundle / "source.txt").write_bytes(b"x" * (1024 * 1024 + 1))
        self.assertEqual(self.decision(), "EVIDENCE_BLOCKED")


if __name__ == "__main__":
    unittest.main()
