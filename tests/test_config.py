import os
import unittest
from pathlib import Path
from unittest.mock import patch

from nexus.config import default_db_path, resolve_db_path


class ConfigTests(unittest.TestCase):
    def test_xdg_data_home_is_respected(self):
        with patch.dict(os.environ, {"XDG_DATA_HOME": "/tmp/nexus-xdg"}, clear=True):
            self.assertEqual(
                default_db_path(),
                Path("/tmp/nexus-xdg/nexus/nexus.db"),
            )

    def test_home_fallback(self):
        with patch.dict(os.environ, {"HOME": "/tmp/nexus-home"}, clear=True):
            self.assertEqual(
                default_db_path(),
                Path("/tmp/nexus-home/.local/share/nexus/nexus.db"),
            )

    def test_explicit_path_wins_over_environment(self):
        with patch.dict(os.environ, {"NEXUS_DB": "/tmp/from-env.db"}, clear=True):
            self.assertEqual(resolve_db_path(None), Path("/tmp/from-env.db"))
            self.assertEqual(
                resolve_db_path("/tmp/from-flag.db"),
                Path("/tmp/from-flag.db"),
            )


if __name__ == "__main__":
    unittest.main()
