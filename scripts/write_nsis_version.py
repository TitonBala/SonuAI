"""Generate the small NSIS version include from the single Python version source."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_SOURCE = ROOT / "core" / "version.py"
OUTPUT = ROOT / "version.nsh"


def read_version() -> str:
    tree = ast.parse(VERSION_SOURCE.read_text(encoding="utf-8"), filename=str(VERSION_SOURCE))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__"
            for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            if isinstance(value, str) and len(value.split(".")) == 3 and all(
                part.isdigit() for part in value.split(".")
            ):
                return value
            break
    raise ValueError("core/version.py must define __version__ as a numeric x.y.z string")


def main() -> None:
    version = read_version()
    major, minor, patch = (int(part) for part in version.split("."))
    android_code = major * 10_000 + minor * 100 + patch
    content = (
        "; Generated from core/version.py by scripts/write_nsis_version.py. Do not edit.\n"
        f'!define SONUAI_VERSION "{version}"\n'
        f'!define SONUAI_VERSION_CODE "{android_code}"\n'
    )
    OUTPUT.write_text(content, encoding="utf-8", newline="\n")
    print(f"Generated {OUTPUT.name} for SonuAI {version} (code {android_code}).")


if __name__ == "__main__":
    main()
