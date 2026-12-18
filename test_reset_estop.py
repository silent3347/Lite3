"""离线验证急停复位。用模拟状态检查所有客户端调用的顺序。"""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import reset_estop as r


def state(estop=True, revision="first"):
    fb = SimpleNamespace(observed=True, fresh=True, balanced=True, balance_lost=False,
                         posture="lying")
    return SimpleNamespace(estop=estop, safety_revision=revision, mode="hardware",
                           lease_active=False, deployment_reserved=False,
                           dog=SimpleNamespace(error=None, feedback=fb))


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.status.side_effect = [state(), state(), state(False, "second")]
        self.confirm = self.enterContext(patch("builtins.input", return_value="RESET"))

    def test_only_reset_then_status(self):
        r.reset_estop(self.client)
        self.assertEqual(self.client.mock_calls, [
            call.status(), call.status(), call.reset("first"), call.status()])

    def test_cancel(self):
        self.confirm.return_value = "yes"
        r.reset_estop(self.client)
        self.assertEqual(self.client.mock_calls, [call.status()])

    def test_not_latched(self):
        self.client.status.side_effect = [state(False)]
        r.reset_estop(self.client)
        self.confirm.assert_not_called()
        self.assertEqual(self.client.mock_calls, [call.status()])

    def test_changed_revision_or_lease(self):
        busy = state()
        busy.lease_active = True
        for changed in (state(revision="new"), state(False), busy):
            self.client.status.side_effect = [state(), changed]
            with self.assertRaises(RuntimeError):
                r.reset_estop(self.client)
        self.client.reset.assert_not_called()

    def test_timeout_only_reads_back(self):
        self.client.reset.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            r.reset_estop(self.client)
        self.assertEqual(self.client.mock_calls, [
            call.status(), call.status(), call.reset("first"), call.status()])

    def test_estop_still_active(self):
        self.client.status.side_effect = [state(), state(), state()]
        with self.assertRaisesRegex(RuntimeError, "复查"):
            r.reset_estop(self.client)
        self.client.reset.assert_called_once_with("first")

    def test_no_piped_confirmation(self):
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(SystemExit):
            r.main()
        self.confirm.assert_not_called()
