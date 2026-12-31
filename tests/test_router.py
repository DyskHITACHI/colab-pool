"""Unit tests for colab-pool failover router, cooldown engine, and session routing."""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from colab_pool import router


class ColabPoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _create_logged_in(self, name: str):
        kf = self.base / name / "xdg_data" / "python_keyring" / "keyring_pass.cfg"
        kf.parent.mkdir(parents=True, exist_ok=True)
        kf.write_text("[google-colab-cli]\noauth_token = synthetic-test-marker\n", encoding="utf-8")

    def test_profile_priority_ordering(self):
        for name in ("free2", "pro2", "custom", "free1", "pro1"):
            self._create_logged_in(name)
        router.set_default_profile("pro2", self.base)
        ordered = router.list_logged_in_profiles(self.base)
        self.assertEqual(ordered, ["pro2", "pro1", "custom", "free1", "free2"])

    def test_classify_failure_modes(self):
        reason, secs = router.classify_failure("\x1b[31mError: invalid_grant token expired\x1b[0m")
        self.assertEqual(reason, "auth")
        self.assertGreaterEqual(secs, 3600)

        reason, _ = router.classify_failure("HTTP 429 resource_exhausted: quota exceeded")
        self.assertEqual(reason, "quota/limit")

        reason, _ = router.classify_failure("random transient network drop")
        self.assertEqual(reason, "error")

    def test_local_usage_error_detection(self):
        self.assertTrue(router.is_local_usage_error(2, "Error: No such option: --bogus"))
        self.assertTrue(router.is_local_usage_error(2, "Usage: colab run [OPTIONS]"))
        self.assertFalse(router.is_local_usage_error(1, "429 quota exceeded"))

    def test_parse_subcommand_and_session(self):
        self.assertEqual(
            router.parse_subcommand_and_session(["run", "--gpu", "T4", "--keep", "-s", "train1", "script.py"]),
            ("run", "train1", True, False),
        )
        self.assertEqual(
            router.parse_subcommand_and_session(["exec", "--session=blender-1", "-f", "job.py"]),
            ("exec", "blender-1", False, False),
        )

    def test_cooldown_pruning_and_candidate_order(self):
        self._create_logged_in("pro1")
        self._create_logged_in("free1")
        self._create_logged_in("free2")
        router.set_default_profile("pro1", self.base)

        now = time.time()
        router.save_json(
            self.base / "cooldowns.json",
            {
                "pro1": {"until": now + 1800, "reason": "quota/limit"},
                "free1": {"until": now - 10, "reason": "error"},  # expired
            },
        )
        cands = router.build_candidate_list(self.base, now=now)
        self.assertEqual(cands, ["free1", "free2", "pro1"])

    def test_session_owner_persistence(self):
        router.record_session_owner("gpu-job", "pro1", self.base)
        self.assertEqual(router.load_json(self.base / "sessions.json"), {"gpu-job": "pro1"})
        router.remove_session_owner("gpu-job", self.base)
        self.assertEqual(router.load_json(self.base / "sessions.json"), {})

    def test_fmt_remaining(self):
        self.assertEqual(router.fmt_remaining(45), "45s")
        self.assertEqual(router.fmt_remaining(125), "2m05s")
        self.assertEqual(router.fmt_remaining(3661), "1h01m")


if __name__ == "__main__":
    unittest.main()
