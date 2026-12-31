"""Run two review scenarios via the CLI; assert real exit status and decisions."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from fixtures import AT, REVISION, generate, seal, write
from gate import json_load


def main():
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "evidence"
        pin = generate(bundle)

        def evaluate(approval=None):
            command = [sys.executable, "-B", str(Path(__file__).with_name("gate.py")),
                       str(bundle), "--pin", pin, "--revision", REVISION, "--at", AT]
            if approval:
                command += ["--approval", str(approval)]
            run = subprocess.run(command, capture_output=True, text=True, check=False)
            result = json.loads(run.stdout)
            print(f'{result["ci"]}: {result["release"]} (exit {run.returncode})')
            return run.returncode, result["release"]

        assert evaluate() == (0, "AWAITING_APPROVAL")
        approval = Path(tmp) / "approval.json"
        write(approval, {"decision": "APPROVE", "reviewer": "operator-demo", "revision":REVISION,
                         "evidence_pin":pin, "issued_at":"2030-01-02T00:00:00Z",
                         "expires_at":"2030-01-04T00:00:00Z"})
        assert evaluate(approval) == (0, "ELIGIBLE_SIMULATION_ONLY")
        config = json_load(bundle / "config.json")
        config["debug"] = True
        write(bundle / "config.json", config)
        assert evaluate() == (2, "BLOCKED")  # Tamper against trusted pin.
        pin = seal(bundle)
        assert evaluate() == (2, "BLOCKED")  # Even newly sealed evidence fails policy.
        print("DEMO PASS: no deployment performed.")


if __name__ == "__main__":
    main()
