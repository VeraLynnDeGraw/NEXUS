import unittest

from nexus.errors import ValidationError
from nexus.validation import (
    normalize_repository_url,
    validate_description,
    validate_name,
    validate_reason,
    validate_server_id_prefix,
)


class RepositoryUrlTests(unittest.TestCase):
    def test_accepts_supported_forms(self):
        cases = {
            "owner/repo": "https://github.com/owner/repo",
            "https://github.com/owner/repo": "https://github.com/owner/repo",
            "https://github.com/owner/repo.git": "https://github.com/owner/repo",
            "https://github.com/owner/repo/": "https://github.com/owner/repo",
            "https://GITHUB.com/owner/repo": "https://github.com/owner/repo",
            "Owner-Name/repo.name_1": "https://github.com/Owner-Name/repo.name_1",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(normalize_repository_url(value), expected)

    def test_rejects_untrusted_or_unsupported_forms(self):
        values = [
            None,
            "",
            "   ",
            "http://github.com/owner/repo",
            "ftp://github.com/owner/repo",
            "https://gitlab.com/owner/repo",
            "https://user:token@github.com/owner/repo",
            "https://github.com/owner/repo?ref=main",
            "https://github.com/owner/repo#readme",
            "https://github.com/owner/repo/tree/main",
            "https://github.com/owner/repo/extra",
            "https://github.com/-owner/repo",
            "https://github.com/owner-/repo",
            "https://github.com/owner/..",
            "https://github.com/owner/re%70o",
            "https://github.com/ow ner/repo",
            "github.com/owner/repo",
            "owner/repo/extra",
            "https://github.com/owner/repo\x00",
            "https://github.com/owner/repo\udcff",
        ]
        for value in values:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    normalize_repository_url(value)


class TextValidationTests(unittest.TestCase):
    def test_name_is_trimmed_and_whitespace_collapsed(self):
        self.assertEqual(validate_name("  My   Server  "), "My Server")

    def test_name_rejects_empty_long_and_control_input(self):
        for value in [
            None,
            "",
            "   ",
            "a\nb",
            "a\tb",
            "a\x00b",
            "a\x9bb",
            "a\udcffb",
            "x" * 121,
        ]:
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    validate_name(value)

    def test_description_allows_multiple_lines(self):
        self.assertEqual(
            validate_description("Line one\nLine two"),
            "Line one\nLine two",
        )

    def test_description_rejects_controls_and_excess_length(self):
        for value in [
            "bad\x00value",
            "\x1b[31mred",
            "bad\udcffvalue",
            "x" * 1001,
        ]:
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    validate_description(value)

    def test_optional_values_normalize_blank_to_none(self):
        self.assertIsNone(validate_description("   "))
        self.assertIsNone(validate_reason("   "))
        self.assertIsNone(validate_reason(None))

    def test_reason_is_single_line_and_bounded(self):
        for value in ["first\nsecond", "bad\udcffreason", "x" * 501]:
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    validate_reason(value)


class ServerIdPrefixTests(unittest.TestCase):
    def test_accepts_full_uuid_and_short_prefix(self):
        full = "1234abcd-1234-4abc-8def-1234567890ab"
        self.assertEqual(validate_server_id_prefix(full), full)
        self.assertEqual(validate_server_id_prefix("ABCD"), "abcd")
        self.assertEqual(validate_server_id_prefix("  abcd  "), "abcd")

    def test_rejects_invalid_prefixes(self):
        for value in [None, "", "abc", "zzzz", "abcd%", "abcd_", "a" * 37]:
            with self.subTest(value=repr(value)):
                with self.assertRaises(ValidationError):
                    validate_server_id_prefix(value)


if __name__ == "__main__":
    unittest.main()
