#!/usr/bin/env python3
# 注意：此独立脚本默认发送真实 UDP 指令。实际请求速度为 0.4 m/s，与下方旧说明不符。
"""On the Lite3 perception host: stand, walk at 0.2 m/s for 3 s, stop.

Python 3 standard library only. Uses the stock motion controller's UDP API
from docs/Lite3-sdk/绝影Lite3运动主机通讯接口(beta) V1.0.7.pdf,
sections 1.1, 1.2.1, 1.2.4, 1.2.5, 1.2.7, 1.2.10 and 1.2.12.
No state feedback: the 5 s stand wait does NOT verify successful standing.
"""
import argparse
import signal
import socket
import struct
import sys
import time


HEARTBEAT = 0x21040001
VOICE = 0x21010C0A
STATIONARY = 0x21010D05
MOVE = 0x21010D06
LOW_GAIT = 0x21010300
AUTONOMOUS = 0x21010C03
FORWARD, LATERAL, YAW = 0x0140, 0x0145, 0x0141
PERIOD = 0.05  # 20 Hz


def command(code, value=0):
    # 普通命令报文由三个小端无符号 32 位整数组成。
    return struct.pack("<III", code, value, 0)


def velocity(code, value):
    # 三个无符号 32 位整数后紧跟双精度速度值，字段之间不填充。
    return struct.pack("<IIId", code, 8, 1, value)


def run(send, sleep=time.sleep, monotonic=time.monotonic, log=print):
    # 用单调时钟计算截止时间，循环发送心跳和速度。等待起立期间保持零速度。
    def hold(seconds, forward=0.0):
        deadline = monotonic() + seconds
        while monotonic() < deadline:
            send(command(HEARTBEAT))
            send(velocity(LATERAL, 0.0))
            send(velocity(YAW, 0.0))
            # 发送前进速度前再次检查截止时间，避免前面的发送耗时导致超时。
            if monotonic() >= deadline:
                break
            send(velocity(FORWARD, forward))
            sleep(max(0.0, min(PERIOD, deadline - monotonic())))

    try:
        send(command(HEARTBEAT))
        send(command(STATIONARY))
        log("发送起立指令，等待 5 秒（无状态回读）。")
        send(command(VOICE, 1))  # 明确请求站立，避免切换到趴下姿态。
        hold(5.0)
        # 这里按固定时间切换模式，没有读取站立反馈，也没有接入仪表或障碍检测。
        send(command(MOVE))
        hold(0.2)
        send(command(LOW_GAIT))
        hold(0.2)
        send(command(AUTONOMOUS))
        hold(0.2)
        log("发送前进速度 0.4 m/s，持续 3 秒。")
        hold(3.0, forward=0.4)
    finally:
        log("发送零速度和原地模式指令。")
        # 约半秒内重复发送停止报文，单个报文失败时仍继续发送其余报文。
        last_error = None
        for _ in range(10):
            for packet in (command(HEARTBEAT), velocity(FORWARD, 0.0),
                           velocity(LATERAL, 0.0), velocity(YAW, 0.0),
                           command(STATIONARY)):
                try:
                    send(packet)
                except OSError as exc:
                    last_error = exc
            sleep(PERIOD)
        if last_error is not None:
            raise OSError("停止报文发送出错，请用遥控器停止设备") from last_error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--robot-ip", default="192.168.1.120",
                        help="运动主机 IP（不是感知主机 IP）")
    parser.add_argument("--dry-run", action="store_true",
                        help="仅演练流程，不建立网络连接或发送指令")
    args = parser.parse_args()

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        if args.dry_run:
            # 离线演练使用空发送函数，不创建 UDP 套接字。
            print("离线演练，不发送 UDP。")
            run(lambda packet: None)
        else:
            print("目标运动主机：{}:43893".format(args.robot_ip), flush=True)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(0.2)
                target = (socket.gethostbyname(args.robot_ip), 43893)
                run(lambda packet: sock.sendto(packet, target))
    except KeyboardInterrupt:
        print("已中断；已尝试发送停止指令。", file=sys.stderr)
        return 130
    except OSError as exc:
        print("通信失败：{}".format(exc), file=sys.stderr)
        return 1
    print("流程结束；UDP 发送不代表机器人已确认执行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
