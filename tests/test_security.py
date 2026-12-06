import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus.registry import Server, ServerDetails
from nexus.ui import print_server_details, sanitize, supports_color
from tests.support import TtyStringIO

REPO_ROOT = Path(__file__).resolve().parents[1]
NEXUS_DIR = REPO_ROOT / "nexus"


class TerminalSafetyTests(unittest.TestCase):
    def test_color_detection_requires_a_terminal_and_no_override(self):
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            self.assertTrue(supports_color(TtyStringIO()))
            self.assertFalse(supports_color(io.StringIO()))
        with patch.dict(os.environ, {"TERM": "dumb"}, clear=True):
            self.assertFalse(supports_color(TtyStringIO()))
        with patch.dict(os.environ, {"NO_COLOR": "1", "TERM": "xterm"}, clear=True):
            self.assertFalse(supports_color(TtyStringIO()))

    def test_sanitize_removes_ansi_and_control_characters(self):
        self.assertEqual(sanitize("\x1b[31mred\x1b[0m"), "red")
        self.assertEqual(sanitize("a\x00b\x07c"), "abc")
        self.assertEqual(sanitize("a\x9bb"), "ab")

    def test_details_rendering_does_not_emit_stored_control_sequences(self):
        server = Server(
            id="1234abcd-1234-4abc-8def-1234567890ab",
            name="bad\x1b[31mname",
            repository_url="https://github.com/owner/repo",
            description="line\x00one\nline\x07two",
            created_at="2026-01-01T00:00:00Z",
            retired_at=None,
            retired_reason=None,
        )
        stream = io.StringIO()
        print_server_details(ServerDetails(server=server, events=()), out=stream)
        output = stream.getvalue()
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\x00", output)
        self.assertNotIn("\x07", output)
        self.assertIn("badname", output)


class ScopeGuardTests(unittest.TestCase):
    def _shipped_sources(self):
        sources = list(NEXUS_DIR.rglob("*.py"))
        sources.extend(NEXUS_DIR.glob("migrations/*.sql"))
        sources.append(REPO_ROOT / "bin" / "nexus")
        return sorted(sources)

    def test_source_has_no_network_or_repository_execution_paths(self):
        forbidden = (
            "subprocess",
            "import socket",
            "urllib.request",
            "urlopen",
            "http.client",
            "requests",
            "eval(",
            "exec(",
            "os.system",
            "pickle",
        )
        for path in self._shipped_sources():
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(REPO_ROOT)
            for token in forbidden:
                with self.subTest(file=str(relative), token=token):
                    self.assertNotIn(token, text)


if __name__ == "__main__":
    unittest.main()
