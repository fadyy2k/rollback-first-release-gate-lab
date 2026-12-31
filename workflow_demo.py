"""Exercise the public CLI on an isolated synthetic fixture; no deployment."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from fixtures import generate, REVISION

START = "2030-01-03T12:00:00Z"


def main():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        bundle = path / "evidence"
        pin = generate(bundle)
        db = path / "audit.sqlite"
        engine = Path(__file__).with_name("workflow.py")
        head = "0" * 64

        def invoke(action, request_id=None, actor=None, at=START, *, extra=(), expected=0):
            nonlocal head
            args = [sys.executable, "-B", str(engine), "--db", str(db), action,
                    "--expected-head", head]
            if action != "audit":
                args += ["--at", at, "--bundle", str(bundle)]
            if request_id:
                args += ["--request-id", request_id, "--actor", actor,
                         "--pin", pin, "--revision", REVISION]
            if action == "revoke":
                pos = args.index("--bundle")
                del args[pos:pos+2]
            result = subprocess.run(args + list(extra), capture_output=True, text=True)
            assert result.returncode == expected, result.stdout + result.stderr
            output = json.loads(result.stdout)
            head = output.get("head", head)
            print(action.upper(), output.get("decision") or
                  output.get("chain") or output.get("event", {}).get("recovery", {}).get("result")
                  or ("IDEMPOTENT" if output.get("historical_replay") else "RECORDED"))
            return output

        invoke("register", "reg-1", "builder-demo")
        invoke("validate", "val-1", "reviewer-demo")
        status = invoke("status")
        assert status["decision"] == "RECOVERY_REQUIRED"
        invoke("drill", "drill-1", "recovery-demo", extra=("--fault", "corrupt-backup"))
        invoke("approve", "approve-early", "operator-demo",
               extra=("--expires", "2030-01-03T13:00:00Z"), expected=2)
        invoke("drill", "drill-2", "recovery-demo")
        invoke("approve", "approve-1", "operator-demo", extra=("--expires", "2030-01-03T13:00:00Z"))
        assert invoke("approve", "approve-1", "operator-demo",
                      extra=("--expires", "2030-01-03T13:00:00Z"))["historical_replay"]
        assert invoke("status")["decision"] == "ELIGIBLE_SIMULATION_ONLY"
        assert invoke("status", at="2030-01-03T13:00:00Z")["decision"] == "AWAITING_APPROVAL"
        invoke("revoke", "revoke-1", "operator-demo", at="2030-01-03T13:00:00Z")
        assert invoke("status", at="2030-01-03T13:00:00Z")["decision"] == "AWAITING_APPROVAL"
        assert invoke("audit")["event_count"] == 6
        print("WORKFLOW DEMO PASS: isolated fixture only; no deployment.")


if __name__ == "__main__":
    main()
