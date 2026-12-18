#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
capture_54.py —— 三相机 × 6 张样图 × 3 个旋转角 = 54 张

必须在机器狗的感知机上运行（相机在 192.168.1.103 上，笔记本上没有这些设备）。

流程：
  for sample in s1..s6:
      for angle in 0/120/240:
          你把打印好的样图摆好、转到对应角度
          按空格 -> 三台相机依次抓拍 -> 共 3 张
  6 × 3 × 3 = 54 张

用法：
  python3 capture_54.py --out dataset54 --dist 1.0
  python3 capture_54.py --out dataset54 --dry-run      # 无相机，验证目录/命名
"""

import argparse
import json
import os
import sys
import time

import cv2
import numpy as np

# 相机别名 -> 设备路径（可用 --cameras 覆盖）
DEFAULT_CAMERAS = [
    ("arm",   "/dev/video0"),   # SXW USB Camera
    ("d435i", "/dev/video6"),   # D435i RGB
    ("wide",  "wide"),          # Lite3 广角：通常走 SDK/推流，见下方说明
]


# 这里直接打开感知机上的视频设备，与实时识别脚本通过 SDK 取帧的方式不同。
def open_cam(dev):
    cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap = cv2.VideoCapture(dev)
    if not cap.isOpened():
        return None
    # 以下是期望的采集参数。实际分辨率以读取到的图像尺寸为准。
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def grab(cap, warmup=6):
    """丢弃前几帧，等自动曝光稳定"""
    frame = None
    for _ in range(warmup):
        ok, f = cap.read()
        if ok:
            frame = f
    return frame


def montage(frames, max_w=1600):
    """把多路画面拼成一张预览图"""
    if not frames:
        return None
    tiles = []
    for name, img in frames:
        t = img.copy()
        cv2.putText(t, name, (10, 30), cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, (0, 255, 0), 2)
        t = cv2.resize(t, (560, int(560 * t.shape[0] / t.shape[1])))
        tiles.append(t)
    if len(tiles) == 1:
        return tiles[0]
    h = max(t.shape[0] for t in tiles)
    row = []
    # 各路画面按比例缩放后高度可能不同，先补齐底边再水平拼接。
    for t in tiles:
        if t.shape[0] < h:
            t = cv2.copyMakeBorder(t, 0, h - t.shape[0], 0, 0,
                                   cv2.BORDER_CONSTANT, value=(0, 0, 0))
        row.append(t)
    out = cv2.hconcat(row)
    if out.shape[1] > max_w:
        s = max_w / out.shape[1]
        out = cv2.resize(out, None, fx=s, fy=s)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dataset54")
    ap.add_argument("--samples", type=int, default=6)
    ap.add_argument("--angles", default="0,120,240")
    ap.add_argument("--dist", default="1.0")
    ap.add_argument("--dry-run", action="store_true", help="不打开相机，验证流程")
    ap.add_argument("--no-preview", action="store_true")
    ap.add_argument("--cameras", nargs="*", default=None,
                    help='形如 arm=/dev/video0 d435i=/dev/video6')
    args = ap.parse_args()

    angles = [int(a) for a in args.angles.split(",")]
    cams_cfg = DEFAULT_CAMERAS
    if args.cameras:
        cams_cfg = []
        for item in args.cameras:
            name, _, dev = item.partition("=")
            cams_cfg.append((name, dev or name))

    os.makedirs(args.out, exist_ok=True)
    # 重复采集会追加记录，但同名图片会被覆盖。每轮应使用独立输出目录。
    meta_path = os.path.join(args.out, "meta.jsonl")
    meta = open(meta_path, "a", buffering=1)

    caps = {}
    if not args.dry_run:
        for name, dev in cams_cfg:
            if dev == "wide":
                print(f"[skip] {name}: 广角相机需要 SDK/推流，暂不通过 v4l2 打开")
                continue
            cap = open_cam(dev)
            if cap is None:
                print(f"[warn] {name} ({dev}) 打开失败，本次跳过")
                continue
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            print(f"[ok] {name}: {dev} {w}x{h}")
            caps[name] = (dev, cap)

    total = 0
    # ang 表示整张样纸旋转的角度，不能用作指针方向的真值。
    for si in range(1, args.samples + 1):
        for ang in angles:
            print(f"\n=== s{si:02d} / {ang}° ===")
            if not args.dry_run:
                print("摆好样图并转到该角度，然后按空格抓拍；q 退出")
                while True:
                    frames = []
                    for name, (dev, cap) in caps.items():
                        f = grab(cap, warmup=2)
                        if f is not None:
                            frames.append((name, f))
                    if not args.no_preview:
                        m = montage(frames)
                        if m is not None:
                            cv2.imshow("capture", m)
                    # 当前关闭预览后无法收到空格键，实机手动采集时请保留预览。
                    key = 255 if args.no_preview else (cv2.waitKey(30) & 0xFF)
                    if key == ord("q"):
                        raise SystemExit("用户退出")
                    if key == ord(" "):
                        break
            else:
                time.sleep(0.01)

            # 按键后逐路重新取帧，各相机的曝光时刻可能不同。
            for name, dev in cams_cfg:
                stem = f"s{si:02d}_a{ang:03d}_{name}.jpg"
                path = os.path.join(args.out, stem)
                if args.dry_run:
                    # 演练会实际写入占位图，避免把输出目录设为已有样本目录。
                    cv2.imwrite(path, np.full((240, 320, 3), 200, np.uint8))
                    info = {"device": dev, "width": 320, "height": 240}
                else:
                    if name not in caps:
                        continue
                    cap = caps[name][1]
                    frame = grab(cap, warmup=4)
                    if frame is None:
                        print(f"  [fail] {name} 读帧失败")
                        continue
                    cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
                    info = {"device": dev,
                            "width": int(frame.shape[1]),
                            "height": int(frame.shape[0])}
                meta.write(json.dumps({
                    "file": os.path.abspath(path),
                    "sample": f"s{si:02d}",
                    "angle": ang,
                    "camera": name,
                    "distance_m": args.dist,
                    "ts": time.time(),
                    **info,
                }, ensure_ascii=False) + "\n")
                total += 1
                print(f"  saved {stem}")

    for _, cap in caps.values():
        cap.release()
    meta.close()
    if not args.no_preview:
        cv2.destroyAllWindows()
    print(f"\n完成：共 {total} 张 -> {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
