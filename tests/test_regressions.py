"""
Regression tests for issues found by /qa on 2026-08-10.
Run: python -m unittest discover tests
Report: .gstack/qa-reports/qa-report-pull-consents-2026-08-10.md
"""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.logger import setup_logger


def sanitize_suffix(email):
    """Mirror of the suffix sanitization in pull_consents.main()."""
    return re.sub(r'[^A-Za-z0-9._-]', '_', email.replace('@', '_at_'))


class TestExportFilenameSuffix(unittest.TestCase):
    # Regression: ISSUE-001 — email containing '/' created subdirectories
    # under exports/ ('../' could escape the folder entirely).
    # Found by /qa on 2026-08-10

    def test_slash_does_not_create_path_components(self):
        self.assertNotIn('/', sanitize_suffix('x/y@example.com'))

    def test_traversal_sequence_is_neutralized(self):
        suffix = sanitize_suffix('../../etc/passwd@example.com')
        self.assertNotIn('/', suffix)
        self.assertNotIn('\\', sanitize_suffix('..\\..\\evil@example.com'))

    def test_normal_email_stays_readable(self):
        self.assertEqual(
            sanitize_suffix('bob.johnson@example.com'),
            'bob.johnson_at_example.com',
        )


class TestLoggerNoDuplicateHandlers(unittest.TestCase):
    # Regression: ISSUE-002 — repeated setup_logger(name) stacked handlers,
    # printing every log line once per call.
    # Found by /qa on 2026-08-10

    def test_repeated_setup_keeps_one_handler(self):
        name = 'regression-dup-check'
        first = setup_logger(name)
        count_after_first = len(first.handlers)
        second = setup_logger(name)
        self.assertIs(first, second)
        self.assertEqual(len(second.handlers), count_after_first)


if __name__ == '__main__':
    unittest.main()
