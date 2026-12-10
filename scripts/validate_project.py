#!/usr/bin/env python3
"""Basic integrity checks for the Golden Generation SACCO static site."""
from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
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
        "admin-login.html": 'var PORTAL="admin"',
    }
    for filename, marker in expected_portals.items():
        content = (ROOT / filename).read_text(encoding="utf-8")
        if marker not in content:
            errors.append(f"Portal marker missing or changed in {filename}")
        if "<html" not in content.lower() or "</html>" not in content.lower():
            errors.append(f"HTML document boundary missing in {filename}")
        if re.search(r"service[_-]?role", content, re.IGNORECASE):
            errors.append(f"Potential service-role credential reference found in {filename}; investigate before deployment")

    home = (ROOT / "index.html").read_text(encoding="utf-8")
    for route in ("/member-login.html", "/staff-login.html", "/admin-login.html"):
        if route not in home:
            errors.append(f"Homepage does not link to {route}")

if errors:
    print("VALIDATION FAILED:")
    for error in errors:
        print(f" - {error}")
    sys.exit(1)

print("Validation passed: required pages, portal markers, homepage routes and Vercel configuration are present.")
print("Note: this is a structural check, not a full browser, security or financial-logic test.")
