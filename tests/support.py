import io
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from nexus.db import init_db


def temp_directory(testcase) -> Path:
    directory = tempfile.TemporaryDirectory()
    testcase.addCleanup(directory.cleanup)
    return Path(directory.name)


def initialized_db(testcase) -> Path:
    path = temp_directory(testcase) / "nexus.db"
    init_db(path)
    return path


class TtyStringIO(io.StringIO):
    """StringIO that looks like an interactive terminal."""

    def isatty(self) -> bool:
        return True


def run_cli(argv, *, stdin_text: str = "", interactive: bool = False):
    """Run the CLI with captured streams and scripted stdin."""
    stdout = io.StringIO()
    stderr = io.StringIO()
    original_stdin = sys.stdin
    sys.stdin = TtyStringIO(stdin_text) if interactive else io.StringIO(stdin_text)
    try:
        from nexus.cli import main

        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(argv)
    finally:
        sys.stdin = original_stdin
    return code, stdout.getvalue(), stderr.getvalue()


class ScriptedInput:
    """Deterministic input source for the interactive menu."""

    def __init__(self, responses):
        self._responses = iter(responses)
        self.prompts = []

    def __call__(self, prompt: str = "") -> str:
        self.prompts.append(prompt)
        try:
            return next(self._responses)
        except StopIteration as exc:
            raise EOFError from exc
