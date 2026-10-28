"""Local checks via eyot-backend/.venv/bin/python; no CI/CD or external service."""

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(require_tracked=False):
    errors = []
    backend = tomllib.loads((ROOT / "eyot-backend/pyproject.toml").read_text())["project"]["version"]
    portal = json.loads((ROOT / "eyot-portal/package.json").read_text())["version"]
    host = json.loads((ROOT / "eyot-instance-host/package.json").read_text())["version"]
    host_lock = json.loads((ROOT / "eyot-instance-host/package-lock.json").read_text())
    display = re.search(r"APP_VERSION = ['\"]([^'\"]+)", (ROOT / "eyot-portal/src/lib/version.ts").read_text())[1]
    lock = tomllib.loads((ROOT / "eyot-backend/uv.lock").read_text())
    locked_backend = next(row["version"] for row in lock["package"] if row["name"] == "eyot-backend")
    versions = [portal, host, host_lock["version"], host_lock["packages"][""]["version"], display, locked_backend]
    if any(version != backend for version in versions):
        errors.append("Product versions differ")
    for name in ("README.md", "RELEASE_NOTES.md", "docs/lifecycle-delivery-hardening.md", "docs/capabilities.md"):
        if backend not in (ROOT / name).read_text():
            errors.append(f"Current version absent: {name}")
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    if not {".omo/", ".github/"}.issubset(ignored):
        errors.append("User's ignored planning/CI directory rules changed")
    tracked = set(subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines())
    if any(name.startswith((".omo/", ".github/")) for name in tracked):
        errors.append("Local planning/CI directories must remain untracked")
    moved = json.loads((ROOT / "docs/specs/moved-documents.json").read_text())["documents"]
    canonical = [row["to"] for row in moved] + [
        "docs/capabilities.md", "docs/plans/0-5-9-lifecycle-delivery-hardening.md", "docs/lifecycle.md"]
    verification = json.loads((ROOT / "docs/capability-verification.json").read_text())
    if verification["version"] != backend:
        errors.append("Capability matrix version differs")
    for row in verification["checks"]:
        for name in [row["spec"], *row["sources"], *row["tests"], *row["evidence"]]:
            if not (ROOT / name).is_file() or (require_tracked and name not in tracked):
                errors.append(f"Capability {row['id']} has missing/untracked evidence: {name}")
    for name in canonical:
        if not (ROOT / name).is_file():
            errors.append(f"Canonical document missing: {name}")
        if require_tracked and name not in tracked:
            errors.append(f"Canonical document not tracked: {name}")
    documents = list((ROOT / "docs").glob("*.md"))
    documents += [ROOT / name for name in canonical]
    for path in documents:
        body = re.sub(r"```[^\n]*\n.*?```", "", path.read_text(), flags=re.DOTALL)
        for target in re.findall(r"\]\(([^)]+)\)", body):
            target = target.split("#", 1)[0]
            if not target or target.startswith(("http:", "https:", "mailto:", "/")):
                continue
            actual = (path.parent / target).resolve()
            if not actual.exists():
                errors.append(f"Broken link: {path.relative_to(ROOT)} -> {target}")
            if str(actual).startswith(str(ROOT / ".omo") + "/"):
                errors.append(f"Persistent document depends on ignored content: {path.relative_to(ROOT)}")
    return {"version": backend, "canonical_documents": len(canonical),
            "capabilities": len(verification["checks"]), "errors": errors}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracked", action="store_true")
    result = check(parser.parse_args().tracked)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(bool(result["errors"]))
