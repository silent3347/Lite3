"""姿态脚本的离线测试，替换整个 SDK 客户端。"""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dog_posture


class PostureTests(unittest.TestCase):
    def setUp(self):
        # 在姿态脚本导入的位置替换客户端，所有测试都只操作模拟状态。
        mock = patch.object(dog_posture, "ManagedClient")
        self.client = mock.start().return_value.__enter__.return_value
        self.addCleanup(mock.stop)
        self.legacy = dog_posture.PROTOCOL_VERSION == "14"
        self.state = (self.client.get_status if self.legacy else self.client.status).return_value
        self.stand = self.client.run if self.legacy else self.client.dog.stand_up
        self.state.mode = "hardware"
        self.state.estop = self.state.lease_active = self.state.deployment_reserved = False
        self.fb = self.state.dog.feedback
        self.fb.fresh = self.fb.observed = True
        self.fb.posture = "lying"

    def invoke(self, *args):
        with patch("sys.argv", ["dog_posture.py", *args]):
            dog_posture.main()

    def test_read_only_and_cancel(self):
        # 查询状态或取消确认后，模拟客户端应收不到任何机器狗动作调用。
        self.invoke("--status")
        with patch("builtins.input", return_value="no"):
            self.invoke("--stand")
        self.assertFalse(self.client.dog.mock_calls)
        self.client.run.assert_not_called()

    def test_stale_or_estop(self):
        # 分别模拟反馈过期和急停生效，验证跳过人工确认也无法绕过保护。
        self.fb.fresh = False
        with self.assertRaises(SystemExit):
            self.invoke("--stand", "--yes")
        self.fb.fresh = self.state.estop = True
        with self.assertRaises(SystemExit):
            self.invoke("--stand", "--yes")
        self.assertFalse(self.client.dog.mock_calls)
        self.client.run.assert_not_called()

    def test_first_stand_and_already_standing(self):
        self.fb.posture = "unknown"
        self.fb.initialization = "awaiting_first_stand"

        # 模拟首次起立后的反馈变化。第二次请求看到已站立，应直接返回。
        def stand(*args):
            self.fb.posture = "standing"
            return SimpleNamespace(phase="completed", reason=None)

        self.stand.side_effect = stand
        self.invoke("--stand", "--yes")
        self.invoke("--stand", "--yes")
        if self.legacy:
            self.stand.assert_called_once_with(dog_posture.DogPosture("standUpIfNot"))
        else:
            self.stand.assert_called_once_with()
        self.client.dog.lie_down.assert_not_called()

    def test_missing_confirmation_feedback(self):
        # 故意让动作报告完成但姿态仍为趴下，检查脚本能否发现二者不一致。
        self.stand.return_value.phase = "completed"
        with self.assertRaisesRegex(SystemExit, "未确认目标姿态"):
            self.invoke("--stand", "--yes")

    def test_lie_down(self):
        self.fb.posture = "standing"
        def lie(*args):
            self.fb.posture = "lying"
            return SimpleNamespace(phase="completed", reason=None)

        if self.legacy:
            self.client.run.side_effect = lie
        else:
            self.client.dog.lie_down.side_effect = lie
        self.invoke("--lie", "--yes")
        if self.legacy:
            self.client.run.assert_called_once_with(dog_posture.DogPosture("lieDownIfNot"))
        else:
            self.client.dog.lie_down.assert_called_once_with()
