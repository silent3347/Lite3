"""菜单 r：人工确认后只复位本次观察到的急停，不申请运动控制权。"""
import sys

from lite3.sdk import PROTOCOL_VERSION

if PROTOCOL_VERSION == "14":
    from lite3.sdk import DevClient
else:
    from lite3.sdk import ManagedClient


def check(st):
    fb = st.dog.feedback
    if (st.mode != "hardware" or st.lease_active or st.deployment_reserved or st.dog.error
            or not fb.observed or not fb.fresh or fb.balanced is not True or fb.balance_lost
            or fb.posture not in ("lying", "standing")):
        raise RuntimeError("设备有故障、控制被占用或姿态未确认，请现场检查")


def show(st):
    fb = st.dog.feedback
    posture = fb.posture if fb.observed and fb.fresh else "unknown"
    print(f"急停={st.estop}，姿态={posture}，平衡={fb.balanced}，"
          f"控制占用={st.lease_active}，故障={st.dog.error}")


def reset_estop(client):
    before = client.status()
    show(before)
    if not before.estop:
        print("急停未生效，无需复位。")
        return
    check(before)
    print("请确认目标机器狗、急停原因已排除、周围已清空且可随时急停。")
    if input("输入 RESET 确认解除软件急停，其他输入取消：").strip() != "RESET":
        print("已取消，未复位。")
        return

    # 确认期间可能再次发生急停，禁止使用新版本号替代用户确认的版本。
    current = client.status()
    check(current)
    if (not current.estop or current.safety_revision != before.safety_revision
            or current.dog.feedback.posture != before.dog.feedback.posture):
        raise RuntimeError("确认期间安全状态或姿态已变化，未复位")
    try:
        client.reset(before.safety_revision)
    finally:
        # 请求超时时也只读复查，不重试复位，不触发任何姿态动作。
        after = client.status()
        show(after)
    if after.estop or after.dog.error:
        raise RuntimeError("复查仍有急停或故障")
    print("已确认软件急停解除，未发送运动指令。")


def main():
    if not sys.stdin.isatty():
        sys.exit("急停复位必须在交互终端人工确认。")
    url = "http://127.0.0.1:18080"
    # 0.14 的 ManagedClient 没有 reset，使用其公开的 DevClient。
    with (DevClient(url) if PROTOCOL_VERSION == "14" else
          ManagedClient(url, startup_hook=None)) as client:
        reset_estop(client)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        sys.exit(f"复位流程中断（{error}），请用 1 查询实际状态，勿盲目重试。")
