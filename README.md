# Lite3 单点仪表巡检

这个项目用绝影 Lite3 的机械臂相机或广角相机观察指针表，估计指针角度，判断它落在黄色、绿色还是红色区域，并保存标注图和检测记录。可以先用本地图片验证算法，再连接机器狗进行实时识别。

适用对象是**正放、黄绿红三色布局固定的圆形表盘**。当前检测半径为 20–60 像素。程序给出色区和图像角度，尚未将角度换算为压力、温度等物理量。自主接近、避障和多点巡检仍在规划中，识别结果不会触发机器狗运动。

## 离线快速开始

在 Linux 终端执行以下命令。合成图测试只需要 Python 3、NumPy 和 OpenCV，无需机器狗、SDK 或现场照片。

```bash
git clone https://github.com/wyc-oscar/Lite3.git
cd Lite3
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy opencv-python
python -B -m unittest -v \
  test_gauge_detector.GaugeTests.test_known_angles \
  test_gauge_detector.GaugeTests.test_missing_pointer_and_boundary \
  test_gauge_detector.GaugeTests.test_plain_circle_is_not_a_gauge
```

看到 `Ran 3 tests` 和 `OK` 即表示测试通过。下面用测试代码生成一张指针朝向 255° 的表盘，并对它运行完整的检测流程。

```bash
mkdir -p demo_input
python -c "import cv2; from test_gauge_detector import synthetic_gauge; cv2.imwrite('demo_input/sample.jpg', synthetic_gauge(255))"
python gauge_detector.py demo_input --out gauge_results
cat gauge_results/results.csv
```

预期状态为 `normal`。打开 `gauge_results/sample_annotated.png`，检查青色指针线是否与原图指针对齐。使用自己的照片时，把 `demo_input` 换成图片目录即可。脚本只读取该目录第一层的小写 `.jpg` 文件，重复使用同一输出目录会覆盖同名结果。

## 如何读懂检测结果

[识别脚本](gauge_detector.py) 先用霍夫圆检测寻找表盘，再检查色带布局，沿圆心向外采样以估计指针方向。图像正右方为 0°，角度沿顺时针增加，正上方为 270°。

| `status` | 含义 | 建议检查 |
| --- | --- | --- |
| `low` | 指针位于黄区，偏低 | 核对指针与黄区边界 |
| `normal` | 指针位于绿区，正常 | 仍需查看复核标记 |
| `high` | 指针位于红区，偏高 | 核对指针与红区边界 |
| `unknown` | 找到表盘，无法可靠判断指针或色区 | 检查反光、遮挡和指针清晰度 |
| `no_gauge` | 未找到符合条件的表盘 | 检查相机视野、表盘大小和方向 |

`results.csv` 中的 `angle_deg` 是指针方向，`x`、`y` 和 `radius` 是以像素计的圆心坐标和半径。即使已经给出色区，若 `needs_review=True` 或图上出现 `REVIEW`，也应查看原图复核。

## 连接 Lite3

真机功能需要感知机上运行兼容的 [Lite3 Dev Server](https://github.com/zmjlucas/lite3-dev-server)，并在本机 Python 环境中安装对应的 `lite3.sdk`。本项目直接通过 SDK 访问服务，无需另行克隆 `lite3-camera-server`。

### 1. 建立连接并核对协议

如果已将感知机配置为 SSH 别名 `lite3-target`，可在单独的终端建立隧道。按实际配置替换别名，若需跳板机，请在 SSH 配置中设置。保持该终端打开。

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18080:127.0.0.1:8080 lite3-target
```

在项目终端查看服务返回的控制和相机协议版本。

```bash
python - <<'PYTHON'
from http.client import HTTPConnection

conn = HTTPConnection("127.0.0.1", 18080, timeout=5)
conn.request("GET", "/api/status")
response = conn.getresponse()
print(response.status, response.getheader("X-Lite3-Dev-Protocol"), response.getheader("X-Lite3-Camera-Protocol"))
conn.close()
PYTHON
```

| X-Lite3-Dev-Protocol | X-Lite3-Camera-Protocol | 本项目测试过的 SDK 版本 |
| --- | --- | --- |
| 15 | 3 | 1.0.0 |
| 14 | 2 | 0.14.0 |

第一列应为 HTTP 状态码 `200`，后两列是控制和相机协议。按上表选择一条安装命令。若协议缺失或不匹配，先核对服务端版本。测试两个版本时请使用独立的虚拟环境。

```bash
# 控制 15、相机 3
python -m pip install git+https://github.com/zmjlucas/lite3-dev-server.git@c2707c8579f24c2afa8da01b7a474db7ff5dc1b2
```

```bash
# 控制 14、相机 2
python -m pip install git+https://github.com/zmjlucas/lite3-dev-server.git@e8678c54581793114518bba9bb98fafd5add7b4a
```

安装后核对 SDK 版本及协议。

```bash
python -c "import lite3.sdk as s; print(s.__version__, s.PROTOCOL_VERSION, s.CAMERA_PROTOCOL_VERSION)"
```

### 2. 先做只读检查

```bash
python dog_posture.py --status
python live_gauge.py --check
```

自检会分别从机械臂、广角和深度相机读取两帧，检查画面是否更新。成功时，`live_results/<时间戳>/` 中会有三张彩色快照和一张 16 位原始深度图 `depth_raw.png`。深度值为零表示没有有效测量，非零值乘以自检报告中的比例可换算为米。

### 3. 实时观察仪表

固定表盘和相机，分别运行两路识别，比较视野和指针方向。有图形桌面时可在命令末尾加 `--show` 显示预览。

```bash
python live_gauge.py --camera arm --seconds 60
python live_gauge.py --camera wide_angle --seconds 60
```

每轮在独立目录保存 `frames.csv`、`summary.txt`、首帧和状态变化时的标注图。角度偏差 P95 反映本轮读数的波动，评估准确度还需要独立的真实角度标注。旧版相机协议按 JPEG 内容去重，帧序号和帧龄列留空。

## 采集与运动脚本

| 文件 | 用途 |
| --- | --- |
| [collect_gauge_data.py](collect_gauge_data.py) | 在能直接访问相机设备的主机上采集图片。使用 `--dry-run` 时请指定新的空输出目录，以免占位图覆盖样本。 |
| [dog_posture.py](dog_posture.py) | 查询姿态，或经人工确认后发出单次起立、趴下请求。 |
| [hold_gauge.py](hold_gauge.py) | 在交互终端保持站立。参数 `5` 执行一次三路相机检查，参数 `6` 持续用机械臂相机识别。 |
| [reset_estop.py](reset_estop.py) | 经人工确认后复位软件急停并查询状态，不发起起立。 |
| [lite3_stand_walk.py](lite3_stand_walk.py) | 独立的 UDP 运动实验，按时间发送运动命令，缺少姿态反馈。仪表识别流程无需运行它。 |

**真机动作需要全程现场看护。** 站立保持模式在拍照完成后仍会保持站立。在交互终端按小写 `l` 请求趴下，等待终端确认并现场核实姿态。关闭窗口、按 Ctrl+C 或断开网络都不能保证机器狗趴下。出现急停时应先按现场流程排查原因。持续站立的稳定性仍需实机验证。

## 完整离线测试

完整测试还需要匹配的 SDK 和原始 `dataset54/` 回归样本。仓库未附带这些现场数据，普通照片无法替代测试中指定的文件名和预期结果。准备好依赖和样本后，在项目根目录运行以下命令。

```bash
python -B -m unittest -vb test_gauge_detector test_live_gauge test_dog_posture test_hold_gauge test_reset_estop
```

测试使用本地图片、模拟客户端和本地 HTTP 服务，无需连接机器狗。SDK 0.14.0 缺少帧龄信息，对应测试会跳过。

## 许可证

本项目采用 [MIT 许可证](LICENSE)。
