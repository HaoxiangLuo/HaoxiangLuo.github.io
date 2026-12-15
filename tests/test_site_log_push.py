"""A push may contain several website changes and a final log-only commit."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_site_log as log


class TestSiteLogPush(unittest.TestCase):
    def test_push_includes_previous_changes(self):
        old, change, head = ("a" * 40, "b" * 40, "c" * 40)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "push.json"
            path.write_text(json.dumps({"before": old, "after": head}), encoding="utf8")
            with patch.dict(os.environ, GITHUB_EVENT_NAME="push", GITHUB_EVENT_PATH=str(path)):
                with patch.object(log, "git", return_value=head + "\n" + change) as git:
                    self.assertEqual(log.push_commits(head), [head, change])
                    git.assert_called_once_with("rev-list", "--no-merges", old + ".." + head)
                    self.assertEqual(log.push_commits(change), [change])

    def test_existing_entry_outside_recent_index_is_not_rewritten(self):
        head = "b" * 40
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(log, "OUTPUT", Path(tmp) / "missing.json"), \
                 patch.object(log, "git", return_value=head), \
                 patch.object(log, "push_commits", return_value=[head]), \
                 patch.object(log.archive_data, "read_archive", return_value=([{"id": "commit:" + head}], 0)), \
                 patch.object(log, "make_entry") as describe, \
                 patch.object(log.archive_data, "upsert") as write, \
                 patch.object(sys, "argv", ["update_site_log.py"]):
                self.assertEqual(log.main(), 0)
                describe.assert_not_called()
                write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
