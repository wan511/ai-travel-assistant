import unittest

from backend.app.observability import safe_request_path


class ObservabilityTests(unittest.TestCase):
    def test_sensitive_url_segments_are_redacted(self):
        self.assertEqual(safe_request_path("/share/signed-token"), "/share/:token")
        self.assertEqual(safe_request_path("/api/shares/signed-token/export"), "/api/shares/:token/export")
        self.assertEqual(
            safe_request_path("/api/trips/secret-trip/shares/signed-token"),
            "/api/trips/:trip_id/shares/:token",
        )
        self.assertEqual(safe_request_path("/api/trips/secret-trip/export"), "/api/trips/:trip_id/export")
        self.assertEqual(safe_request_path("/api/health"), "/api/health")


if __name__ == "__main__":
    unittest.main()
