import unittest
from datetime import UTC, datetime, timedelta

from hobi.domain import CompletionRequest, Problem


class CaptureDayTests(unittest.TestCase):
    def test_late_upload_and_legacy_clients(self):
        captured = datetime(2026, 12, 29, 4, 58, tzinfo=UTC)
        stamp = int(captured.timestamp() * 1000)
        path = f"u/2026-12-28/abc/{stamp}_-300.jpg"
        request = CompletionRequest(day="2026-12-28", challengeId="abc", photoPath=path)
        request.check(captured + timedelta(days=3), "u")
        with self.assertRaises(Problem):
            request.check(captured - timedelta(hours=1), "u")
        with self.assertRaises(Problem):
            request.check(captured, "other")
        for offset in ("0", "-999"):
            wrong = request.model_copy(update={"photo_path": path.replace("-300", offset)})
            with self.assertRaises(Problem):
                wrong.check(captured, "u")
        legacy = request.model_copy(update={"photo_path": "u/2026-12-28/abc/123.jpg"})
        legacy.check(captured, "u")
        with self.assertRaises(Problem):
            legacy.check(captured + timedelta(days=3), "u")
