"""Architecture guardrail tests (TR-ARC-02, TR-ARC-05, TR-AI-01, ADR-7)."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

ALLOWED_GROUND_TRUTH_FILES = {
    "backend/sim/ground_truth.py",
    "backend/sim/main.py",
    "scripts/build_cached_verdicts.py",
    "scripts/evaluate_verdicts.py",
    "backend/tests/architecture/test_architecture.py",
}

FORBIDDEN_EDGE_IMPORTS = {
    "openai",
    "anthropic",
    "google.genai",
    "google.generativeai",
    "litellm",
    "langchain",
    "llama_index",
}


def _iter_python_files(root: Path) -> list[Path]:
    excluded = {".venv", "venv", "node_modules", ".next", "__pycache__", ".git"}
    results: list[Path] = []
    for path in root.rglob("*.py"):
        if any(part in excluded for part in path.parts):
            continue
        results.append(path)
    return results


def _extract_imports(source: str) -> set[str]:
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


def test_ground_truth_isolation() -> None:
    """TR-ARC-05 / FR-SIM-09: No module outside the allowed list may touch ground_truth.db or import sim.ground_truth."""
    violations: list[str] = []
    for py_file in _iter_python_files(REPO_ROOT):
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        if rel in ALLOWED_GROUND_TRUTH_FILES:
            continue
        text = py_file.read_text(encoding="utf-8")
        if "ground_truth.db" in text:
            violations.append(f"{rel} references ground_truth.db")
        for imp in _extract_imports(text):
            if (
                imp == "sim.ground_truth"
                or imp.endswith(".ground_truth")
                or "sim.ground_truth" in imp
            ):
                violations.append(f"{rel} imports {imp}")
    assert not violations, "Ground-truth isolation violations:\n" + "\n".join(violations)


def test_edge_never_imports_trial_or_llm() -> None:
    """TR-AI-01 / TR-ARC-02: Nothing in backend/edge/ may import backend/app/trial or any LLM SDK."""
    edge_dir = REPO_ROOT / "backend" / "edge"
    violations: list[str] = []
    for py_file in _iter_python_files(edge_dir):
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        text = py_file.read_text(encoding="utf-8")
        for imp in _extract_imports(text):
            if "app.trial" in imp or imp.startswith("trial"):
                violations.append(f"{rel} imports trial module {imp}")
            top = imp.split(".")[0]
            if top in FORBIDDEN_EDGE_IMPORTS or imp in FORBIDDEN_EDGE_IMPORTS:
                violations.append(f"{rel} imports LLM SDK {imp}")
    assert not violations, "Edge LLM isolation violations:\n" + "\n".join(violations)
