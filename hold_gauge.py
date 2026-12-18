"""菜单 5、6 的站立识别会话。仅在现场确认后动作，按小写 l 请求趴下。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path
import select
import sys
import termios
from threading import Event
import time
import tty

import cv2
from lite3.sdk import CameraClientError, ManagedClient, PROTOCOL_VERSION

from dog_posture import show_status
from gauge_detector import annotate, detect_gauge
from live_gauge import CameraClient, check_cameras, decode, read_frame, updated

LEGACY = PROTOCOL_VERSION == "14"
if LEGACY:
    from lite3.sdk import DogPosture, SetHolding

URL = "http://127.0.0.1:18080"
OWNER = "gauge-hold"
WINDOW = "Lite3 gauge | l: lie down"


def posture(client, holding=False):
    st = client.get_status() if LEGACY else client.status()
    fb = st.dog.feedback
    if st.estop or st.mode != "hardware" or st.deployment_reserved or st.dog.error:
        raise RuntimeError(f"设备不可操作，急停={st.estop}，模式={st.mode}，故障={st.dog.error}")
    if st.lease_active != holding or (holding and not LEGACY and st.owner != OWNER):
        raise RuntimeError("控制权不符")
    if not fb.observed or not fb.fresh or fb.balanced is not True or fb.balance_lost:
        raise RuntimeError("姿态反馈过期、缺失或失衡")
    if holding and (st.dog.phase != "ready" or fb.posture != "standing" or not fb.standing):
        raise RuntimeError("未确认保持站立")
    return fb.posture


def completed(result):
    if result.phase != "completed":
        raise RuntimeError(f"动作未完成，{result.phase} {result.reason}")


def hold(client, wait_for_l):
    def confirm_l(control=None):
        # 只有明确收到 l 且再次核实控制权后，才允许发送趴下请求。
        if wait_for_l(control) != "l":
            raise RuntimeError("未收到趴下指令")
        posture(client, holding=True)
        if control is not None and not control.active:
            raise RuntimeError("控制会话失效")

    # 人工确认可能耗时，动作前重新读状态。姿态未知时不尝试起立。
    if posture(client) not in ("lying", "standing"):
        raise RuntimeError("起始姿态未知")
    if LEGACY:
        # 0.14 的保持动作包含起立。必须先成功解除保持，才能单独请求趴下。
        try:
            completed(client.run(SetHolding(True)))
            confirm_l()
        finally:
            completed(client.run(SetHolding(False)))
        current = posture(client)
        if current == "standing":
            completed(client.run(DogPosture("lieDownIfNot")))
        elif current != "lying":
            raise RuntimeError("释放后姿态未知")
    else:
        # 1.0 的 control 负责续租，两次姿态请求必须在同一会话内执行。
        with client.control(strict=True) as control:
            completed(control.dog.stand_up())
            confirm_l(control)
            completed(control.dog.lie_down())
    if posture(client) != "lying":
        raise RuntimeError("未确认趴下")
    print("已确认趴下，控制权已释放。")


def lie_key(preview):
    # cbreak 模式下无需回车，仍保留 Ctrl+C 中断。
    if select.select([sys.stdin], [], [], 0.04)[0]:
        key = os.read(sys.stdin.fileno(), 1)
        if not key:
            raise RuntimeError("终端已断开")
        if key == b"l":
            return True
    return preview and (cv2.waitKey(1) & 0xff) == ord("l")


def display(frame, last_status, out, preview):
    image = decode(frame)
    result = detect_gauge(image)
    marked = annotate(image, result)
    if preview:
        cv2.imshow(WINDOW, marked)
    # 不限时运行，只保留上一次状态和上一帧。首帧和状态改变时存图。
    status = (result["status"], result["needs_review"])
    if status != last_status:
        print(result, flush=True)
        name = datetime.now().strftime("%H%M%S_%f") + f"_{status[0]}.jpg"
        if not cv2.imwrite(str(out / name), marked):
            raise OSError("标注图写入失败")
    return status


def watch(client, control, pool, camera, choice, out, preview):
    # 取帧在后台执行。相机超时或识别完成后，主线程仍能处理按键和检查姿态。
    stop = Event()
    pending = previous = last_status = None
    next_check = next_frame = 0
    capturing = True
    print("等待站稳，按小写 l 趴下（无需回车）。")
    try:
        while True:
            now = time.monotonic()
            if now >= next_check:
                if control is not None and not control.active:
                    raise RuntimeError("控制会话失效")
                posture(client, holding=True)
                next_check = now + 0.25
            if lie_key(preview):
                print("收到 l，复查状态后请求趴下。")
                return "l"
            if not capturing:
                continue
            if pending is None and now >= next_frame:
                if choice == "5":
                    pending = pool.submit(check_cameras, camera, out, stop)
                else:
                    pending = pool.submit(read_frame, camera, "arm", 10 if previous is None else 3)
                    next_frame = now + 0.1
            if pending is None or not pending.done():
                continue
            try:
                if choice == "5":
                    print("拍照完成。" if pending.result() else "部分相机检查失败。")
                    print("继续保持站立，按小写 l 趴下。")
                    capturing = False
                    continue
                frame = pending.result()
                pending = None
                if previous is not None and not updated(previous, frame):
                    continue
                last_status = display(frame, last_status, out, preview)
                previous = frame
            except (CameraClientError, OSError, ValueError, cv2.error) as error:
                print(f"识别中断，{error}。仍在保持站立，按小写 l 趴下。")
                capturing = False
    finally:
        stop.set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("choice", choices=["5", "6"])
    choice = parser.parse_args().choice
    if not sys.stdin.isatty():
        raise RuntimeError("请在交互终端运行，以便按 l 趴下")
    camera = CameraClient(URL)
    # 线程池在控制会话外关闭，按 l 时无需等待正在进行的相机请求。
    with ThreadPoolExecutor(max_workers=1) as pool, ManagedClient(
            URL, owner=OWNER, startup_hook=None) as client:
        # 急停生效时不提示确认、不创建结果目录。确认后 hold 仍会复查。
        if show_status(client).estop:
            sys.exit("急停已生效，未请求起立。请先现场核实原因，按实验室流程复位后用 1 复查。")
        print("将站立并保持至按 l 趴下。请确认地面平整、周围 1 米无人无障碍、手边可急停。")
        if input("输入 yes 确认本轮起立和按 l 趴下：").strip() != "yes":
            print("已取消")
            return
        out = Path("live_results") / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        out.mkdir(parents=True)
        print(out, flush=True)
        preview = choice == "6" and bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
        if preview:
            cv2.namedWindow(WINDOW)
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            hold(client, lambda control: watch(client, control, pool, camera, choice, out, preview))
        finally:
            termios.tcsetattr(fd, termios.TCSAFLUSH, saved)
            if preview:
                cv2.destroyAllWindows()


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        sys.exit(f"会话中断（{error or 'Ctrl+C'}），请现场核实姿态和控制权，必要时急停。")
