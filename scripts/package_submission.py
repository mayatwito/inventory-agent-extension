"""Build a clean submission archive from explicitly selected project artifacts."""

from __future__ import annotations

import json
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "inventory_agent_extension_submission.zip"
FILES = [
    Path(".python-version"), Path("README.md"), Path("SECURITY_NOTES.md"),
    Path("requirements.txt"), Path("pyproject.toml"), Path("sanity_checks.sql"),
    Path("migrations/versions.md"), Path("notebooks/stage3_inventory_agent_extension.ipynb"),
    Path("scripts/build_stage3_notebook.py"), Path("scripts/package_submission.py"),
    Path("submission/scenario_report.md"), Path("scenarios.md"),
]
FILES += sorted(p.relative_to(ROOT) for p in (ROOT / "prompts").glob("*.md"))
FILES += sorted(p.relative_to(ROOT) for p in (ROOT / "migrations").glob("*.sql"))
FILES += sorted(p.relative_to(ROOT) for p in (ROOT / "inventory_agent").glob("*.py"))
FILES += sorted(p.relative_to(ROOT) for p in (ROOT / "tests").glob("*.py"))
FILES += sorted(p.relative_to(ROOT) for p in (ROOT / "tests").glob("*.sql"))

URI_PASSWORD = re.compile(r"postgres(?:ql)?://[^\s/@]+:[^\s/@]+@", re.I)
JWT_LIKE = re.compile(r"eyJ[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}")


def main() -> None:
    notebook = json.loads((ROOT / "notebooks/stage3_inventory_agent_extension.ipynb").read_text(encoding="utf-8"))
    assert all(not cell.get("outputs") for cell in notebook["cells"] if cell["cell_type"] == "code")
    python_guard = "".join(notebook["cells"][1]["source"])
    install = "".join(notebook["cells"][2]["source"])
    assert "sys.version_info[:2] != (3, 12)" in python_guard
    assert install.startswith("%pip install -q ") and "\n+" not in install

    for relative in FILES:
        content = (ROOT / relative).read_bytes()
        try:
            decoded = content.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if URI_PASSWORD.search(decoded) or JWT_LIKE.search(decoded):
            raise ValueError(f"Credential-like value found in {relative}")
        for match in re.findall(r"sb_secret_[A-Za-z0-9._-]+", decoded):
            if match != "sb_secret_placeholder_only":
                raise ValueError(f"Non-placeholder secret key pattern found in {relative}")

    with ZipFile(ARCHIVE, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for relative in FILES:
            archive.write(ROOT / relative, relative.as_posix())
    with ZipFile(ARCHIVE) as archive:
        names = archive.namelist()
        assert not any(part in {".venv", ".git", "__pycache__", ".pytest_cache", ".mypy_cache"} for n in names for part in Path(n).parts)
        assert "notebooks/stage3_inventory_agent_extension.ipynb" in names
        assert "submission/scenario_report.md" in names
        assert "scenarios.md" in names
        assert any(name.startswith("prompts/") and name.endswith(".md") for name in names)
    print(f"Created {ARCHIVE.name} with {len(FILES)} files; excluded environments, VCS, caches, and secret files.")


if __name__ == "__main__":
    main()
