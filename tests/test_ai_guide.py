"""MCP_AI_GUIDE.md must mention every tool the MCP server offers (and none that it doesn't), so it cannot drift from the server.
Reads the source text, so it needs neither the optional 'mcp' package nor Qt."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _tools() -> set:
    src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    return set(re.findall(r"^    def (gleek_\w+)\(", src, flags=re.M))


def test_the_ai_guide_names_every_tool_and_no_others():
    guide = (ROOT / "MCP_AI_GUIDE.md").read_text(encoding="utf-8")
    tools = _tools()
    assert len(tools) == 21
    mentioned = set(re.findall(r"`(gleek_\w+)`", guide))
    assert tools - mentioned == set(), "tools missing from MCP_AI_GUIDE.md"
    assert mentioned - tools == set(), "MCP_AI_GUIDE.md names tools the server does not have"


def test_the_ai_guide_names_every_write_flag():
    guide = (ROOT / "MCP_AI_GUIDE.md").read_text(encoding="utf-8")
    src = (ROOT / "mcp_server.py").read_text(encoding="utf-8")
    for flag in set(re.findall(r'"(--allow-[a-z-]+)"', src)):
        assert flag in guide or flag == "--allow", flag
