#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dog_posture.py —— 查询/切换机器狗姿态（站立 ↔ 趴下）

注意：站立会让机器人产生真实动作。请在现场确认周围清空后执行。

用法：
  .venv-lite3/bin/python dog_posture.py --status              # 只读：看当前姿态
  .venv-lite3/bin/python dog_posture.py --stand               # 站立（会要求二次确认）
  .venv-lite3/bin/python dog_posture.py --lie                 # 趴下（会要求二次确认）
  .venv-lite3/bin/python dog_posture.py --stand --yes         # 跳过确认（脚本化时用）

连接地址：
  本机直连            http://127.0.0.1:8080
  通过 SSH 隧道（你在用的） http://127.0.0.1:18080
"""

import argparse
import sys

from lite3.sdk import ManagedClient, PROTOCOL_VERSION

if PROTOCOL_VERSION == "14":
    from lite3.sdk import DogPosture


def show_status(client):
    st = client.get_status() if PROTOCOL_VERSION == "14" else client.status()
    fb = st.dog.feedback
    # 只有已观测且未过期的反馈才能用于显示当前姿态。
    posture = fb.posture if fb.observed and fb.fresh else "unknown"
    print(f"姿态: {posture}，模式: {st.mode}，急停: {st.estop}，控制占用: {st.lease_active}")
    for key in ("basic_state", "gait_state", "motion_state", "balanced", "observed", "fresh",
                "initialization", "reason"):
        print(f"  {key}: {getattr(fb, key)}")
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:18080",
                    help="dev server 地址；直连用 8080，隧道用 18080")
    ap.add_argument("--status", action="store_true", help="只查询姿态")
    ap.add_argument("--stand", action="store_true", help="站立")
    ap.add_argument("--lie", action="store_true", help="趴下")
    ap.add_argument("--yes", action="store_true", help="跳过安全确认")
    ap.add_argument("--owner", default="gauge-capture", help="控制租约名称")
    args = ap.parse_args()

    if not (args.status or args.stand or args.lie):
        ap.print_help()
        sys.exit(1)
    if args.stand and args.lie:
        sys.exit("--stand 和 --lie 只能选一个")

    # 禁用 SDK 默认启动钩子。进入会话后先读状态，查询模式到此为止。
    with ManagedClient(args.url, owner=args.owner, startup_hook=None) as client:
        st = show_status(client)

        if args.status:
            return

        action = "站立" if args.stand else "趴下"
        if not args.yes:
            print(f"\n即将执行：{action}")
            print("请确认：周围 1m 内无人、无障碍物、地面平整，手边有急停手段。")
            if input("输入 yes 继续：").strip().lower() != "yes":
                print("已取消")
                return

        # 这里检查的是确认前读取的状态。--yes 只跳过人工输入，仍执行以下检查。
        fb = st.dog.feedback
        if (st.mode != "hardware" or st.estop or st.lease_active or st.deployment_reserved
                or not fb.observed or not fb.fresh):
            sys.exit("未满足实机动作条件，停止操作")
        target = "standing" if args.stand else "lying"
        if fb.posture == target:
            print("已在目标姿态，无需动作")
            return
        # 冷启动可能还没有明确姿态。仅在设备报告等待首次站立时允许请求起立。
        if fb.posture not in ("standing", "lying") and not (
                args.stand and fb.initialization == "awaiting_first_stand"):
            sys.exit("姿态未确认，停止操作")

        try:
            if PROTOCOL_VERSION == "14":
                # 旧版通过托管动作执行相同的条件式姿态请求。
                result = client.run(DogPosture("standUpIfNot" if args.stand else "lieDownIfNot"))
            else:
                result = client.dog.stand_up() if args.stand else client.dog.lie_down()
            print(action, result.phase, result.reason)
        finally:
            # 动作返回后重新读取反馈，分别核对实际姿态和 SDK 动作结果。
            after = show_status(client).dog.feedback
        if not (after.observed and after.fresh and after.posture == target):
            sys.exit("未确认目标姿态，请现场核实")
        if result.phase != "completed":
            sys.exit("动作或控制权释放异常，请检查上方状态")


if __name__ == "__main__":
    main()
