"""Create deterministic, entirely invented release evidence."""
import argparse
from pathlib import Path
from gate import FILES, canonical, fingerprint, json_load, sha

REVISION = "demo-river-2"
AT = "2030-01-03T12:00:00Z"

def write(path, obj):
    path.write_bytes(canonical(obj) + b"\n")


def seal(bundle):
    manifest = {"schema": 1, "revision": REVISION, "author": "builder-demo",
                "files": {name: sha((bundle / name).read_bytes()) for name in sorted(FILES)}}
    write(bundle / "manifest.json", manifest)
    return sha(canonical(manifest))


def generate(bundle):
    bundle.mkdir(parents=True, exist_ok=False)
    (bundle / "source.txt").write_text("Synthetic weather display: clear skies\n", encoding="utf-8")
    write(bundle / "artifact.json", {"revision": REVISION,
          "source_sha256": sha((bundle / "source.txt").read_bytes()), "label": "weather-display"})
    digest = sha((bundle / "artifact.json").read_bytes())
    write(bundle / "config.json", {"mode": "simulation", "network": False, "debug": False})
    write(bundle / "tests.json", {"revision": REVISION, "artifact_sha256": digest,
            "cases": {k: "PASS" for k in ("format", "startup", "compatibility", "health")}})
    finding = {"rule": "LAB-STYLE-NOTE", "severity": "INFO", "file": "source.txt",
               "content": "Synthetic weather display: clear skies"}
    write(bundle / "findings.json", [finding])
    write(bundle / "exceptions.json", [{"fingerprint": fingerprint(finding),
            "rule": finding["rule"], "revision": REVISION, "reviewer": "reviewer-demo",
            "reason": "Fixture-only style annotation", "issued_at": "2030-01-01T00:00:00Z",
            "expires_at": "2030-01-05T00:00:00Z"}])
    baseline = {"revision": "demo-river-1", "label": "weather-display", "schema": 1}
    write(bundle / "baseline.json", baseline)
    write(bundle / "rollback.json", {"from_sha256": digest,
          "target_sha256": sha((bundle / "baseline.json").read_bytes()),
          "restored": baseline, "health": "PASS"})
    return seal(bundle)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    args = p.parse_args()
    print(generate(args.bundle))
