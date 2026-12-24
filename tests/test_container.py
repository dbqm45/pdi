"""Obraz i compose.yaml (Dockerfile, README „Kontener”): czytane jako tekst i porównane z tym, czego potrzebuje kod."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from pdi import contract

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
EXAMPLE = (ROOT / "deploy" / "compose.env.example").read_text(encoding="utf-8")


def service(name: str) -> str:
    match = re.search(rf"^  {name}:\n((?:    .*\n|\s*\n)+)", COMPOSE, re.M)
    assert match, f"compose.yaml ma usługę {name}"
    return match.group(1)


def test_ct01_image_keeps_the_source_layout_contract_reads() -> None:
    # contract.py czyta <repo>/contract względem własnego pliku: src/ i contract/ obok siebie w /app.
    assert contract.CONTRACT_DIR == ROOT / "contract"
    assert re.search(r"^COPY contract \./contract$", DOCKERFILE, re.M)
    assert re.search(r"^COPY src \./src$", DOCKERFILE, re.M)
    assert "uv sync --locked --no-dev" in DOCKERFILE
    assert "--no-editable" not in DOCKERFILE  # pakiet w site-packages nie znalazłby contract/


def test_ct02_image_runs_unprivileged_with_git_for_the_registry() -> None:
    assert re.search(r"apt-get install .*\bgit\b", DOCKERFILE)
    assert re.search(r"^USER pdi$", DOCKERFILE, re.M)
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["scripts"]
    assert re.search(r'^CMD \["pdi-receiver"\]$', DOCKERFILE, re.M)
    assert {"pdi-receiver", "pdi-mcp", "pdi-console"} <= set(scripts)


def test_ct03_compose_runs_receiver_mcp_and_console_on_one_registry_volume() -> None:
    assert 'command: ["pdi-mcp", "--http"]' in service("mcp")
    assert 'command: ["pdi-console"]' in service("console")
    for name in ("receiver", "mcp", "console"):
        assert "registry:/data/registry" in service(name), name
        assert "PDI_REGISTRY_PATH: /data/registry" in service(name), name
        assert re.search(r'"127\.0\.0\.1:\$\{PDI_[A-Z_]+:-\d+\}:\d+"', service(name)), f"{name}: port tylko na maszynie"
    # Nasłuch na 0.0.0.0 w kontenerze; mcp_auth odmawia go bez publicznego adresu (test_mcp_http mh07c).
    assert "PDI_MCP_LISTEN: 0.0.0.0" in service("mcp")
    assert "PDI_RECEIVER_HOST: 0.0.0.0" in service("receiver")
    assert re.search(r"^PDI_MCP_PUBLIC_URL=$", EXAMPLE, re.M)
    # Konsola: 0.0.0.0 tylko z publicznym adresem i logowaniem przez suitę (console.service_config, DA4 krok 1).
    assert "PDI_CONSOLE_LISTEN: 0.0.0.0" in service("console")
    assert re.search(r"^PDI_CONSOLE_PUBLIC_URL=$", EXAMPLE, re.M)
    assert re.search(r"^PDI_SUITE_CLIENT_SECRET=$", EXAMPLE, re.M)


def test_ct03b_meaning_based_hints_keep_their_model_on_a_volume() -> None:
    # P2b(b): pdi[semantic] w obrazie z CI, model w /data/models (PDI_SEMANTIC_CACHE), włączany PDI_SEMANTIC.
    assert "--extra $PDI_EXTRAS" in DOCKERFILE and "PDI_SEMANTIC_CACHE=/data/models" in DOCKERFILE
    assert "/data/registries" in re.search(r"mkdir -p [^&]+", DOCKERFILE).group(0)  # type: ignore[union-attr]
    assert "/data/models" in re.search(r"mkdir -p [^&]+", DOCKERFILE).group(0)  # type: ignore[union-attr]
    assert "--build-arg PDI_EXTRAS=semantic" in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for name in ("mcp", "console"):
        assert "models:/data/models" in service(name), name
    assert re.search(r"^PDI_SEMANTIC=$", EXAMPLE, re.M)


def test_ct04_secrets_stay_out_of_git_and_the_build_context() -> None:
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignored and ".env.*" in ignored
    context = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {"**/.env", "**/.env.*", ".git", "tests"} <= set(context)
    for line in EXAMPLE.splitlines():
        if re.match(r"^[A-Z_]*(SECRET|TOKEN|KEY)[A-Z_]*=", line):
            assert line.endswith("="), f"bez wartości sekretu w przykładzie: {line.split('=')[0]}"


def test_ct05_every_variable_in_the_example_is_read_by_pdi_or_compose() -> None:
    code = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "src" / "pdi").rglob("*.py"))
    for key in re.findall(r"^([A-Z][A-Z0-9_]+)=", EXAMPLE, re.M):
        assert f'"{key}"' in code or f"${{{key}" in COMPOSE, key
