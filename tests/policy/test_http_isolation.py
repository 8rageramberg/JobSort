"""CLAUDE.md: no module other than PolicyHttpClient may use the network."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ALLOWED = ROOT / "src" / "jobbsorterer" / "http" / "policy_client.py"
FORBIDDEN = {"httpx", "requests", "aiohttp", "urllib3", "http.client", "socket"}
FORBIDDEN_FROM = {"urllib.request"}


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


def test_only_policy_client_imports_network_libraries() -> None:
    offenders = []
    for base in ("src", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            if path == ALLOWED:
                continue
            bad = {
                i
                for i in _imports(path)
                if i.split(".")[0] in FORBIDDEN
                or i in FORBIDDEN
                or i in FORBIDDEN_FROM
                or i.startswith("urllib.request")
            }
            if bad:
                offenders.append(f"{path.relative_to(ROOT)}: {sorted(bad)}")
    assert not offenders, offenders


def test_the_scan_actually_finds_the_guard() -> None:
    assert "httpx" in _imports(ALLOWED)
