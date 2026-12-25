#!/usr/bin/env python3
"""Structural and inline-JavaScript checks for the Golden Generation SACCO site."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if HERE.name == "scripts" else HERE
REQUIRED = [
    "index.html",
    "member-login.html",
    "staff-login.html",
    "admin-login.html",
    "vercel.json",
]
errors = []

for name in REQUIRED:
    if not (ROOT / name).is_file():
        errors.append(f"Missing required file: {name}")

if not errors:
    try:
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        if not isinstance(config, dict) or "headers" not in config:
            errors.append("vercel.json is missing its headers configuration")
    except Exception as exc:
        errors.append(f"vercel.json is not valid JSON: {exc}")

    expected_portals = {
        "member-login.html": 'var PORTAL="member"',
        "staff-login.html": 'var PORTAL="staff"',
    }
    for filename, marker in expected_portals.items():
        content = (ROOT / filename).read_text(encoding="utf-8")
        if marker not in content:
            errors.append(f"Portal marker missing or changed in {filename}")
        if "<html" not in content.lower() or "</html>" not in content.lower():
            errors.append(f"HTML document boundary missing in {filename}")
        if re.search(r"(?<![A-Za-z0-9])service[_-]role(?![A-Za-z0-9])", content, re.IGNORECASE):
            errors.append(f"Potential service-role credential reference found in {filename}; investigate before deployment")

    admin = (ROOT / "admin-login.html").read_text(encoding="utf-8").lower()
    if "/staff-login.html" not in admin or "location.replace" not in admin:
        errors.append("Administrator legacy route must redirect to the shared staff login")

    home = (ROOT / "index.html").read_text(encoding="utf-8")
    for route in ("/member-login.html", "/staff-login.html"):
        if route not in home:
            errors.append(f"Homepage does not link to {route}")
    if "/admin-login.html" in home:
        errors.append("Homepage must not expose a separate administrator login option")

    node = shutil.which("node")
    if not node:
        errors.append("Node.js is required to validate inline JavaScript syntax")
    else:
        for filename in ("index.html", "member-login.html", "staff-login.html", "admin-login.html"):
            content = (ROOT / filename).read_text(encoding="utf-8")
            for index, match in enumerate(re.finditer(r"<script\b([^>]*)>([\s\S]*?)</script\s*>", content, re.IGNORECASE), start=1):
                attrs, source = match.group(1), match.group(2)
                if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE) or not source.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as temp:
                    temp.write(source)
                    temp_path = Path(temp.name)
                try:
                    result = subprocess.run([node, "--check", str(temp_path)], capture_output=True, text=True)
                    if result.returncode:
                        errors.append(f"JavaScript syntax error in {filename}, inline script {index}: {(result.stderr or result.stdout).strip()}")
                finally:
                    temp_path.unlink(missing_ok=True)

if errors:
    print("VALIDATION FAILED:")
    for error in errors:
        print(f" - {error}")
    sys.exit(1)

print("Validation passed: required pages, shared staff login routing, homepage routes, Vercel configuration and inline JavaScript syntax.")
print("Note: this is a structural check, not a full browser, security or financial-logic test.")
