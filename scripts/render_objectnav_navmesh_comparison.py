#!/usr/bin/env python3
"""Compose the captured Habitat poses into a synchronized MP4."""

import argparse
import base64
import json
import math
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT = 1600, 1000
TAGS = ("ch20", "ch05")
PANEL_X = (40, 814)
MAP_SIZE = (240, 212)
ACTION_LABEL = {
    "move_forward": "前进",
    "turn_left": "左转",
    "turn_right": "右转",
    "stop": "STOP",
}
TARGET_LABEL = {
    "bed": "床", "chair": "椅子", "plant": "盆栽",
    "sofa": "沙发", "toilet": "马桶", "tv_monitor": "电视",
}
COLORS = {"ch20": "#a04930", "ch05": "#136455"}
DARK, MUTED, LINE = "#162e2b", "#48645e", "#d5e4df"


def world_frame(variants):
    """Use one physical extent and scale for both NavMesh thumbnails."""
    extents = []
    for variant in variants.values():
        grid = variant["floor_map"]
        step = grid["meters_per_pixel"]
        x, z = grid["first_center_xz"]
        extents.append((x - step / 2, z - step / 2,
                        x + step * (grid["width"] - .5), z + step * (grid["height"] - .5)))
    x0, z0 = (min(box[i] for box in extents) for i in (0, 1))
    x1, z1 = (max(box[i] for box in extents) for i in (2, 3))
    scale = min((MAP_SIZE[0] - 16) / (x1 - x0), (MAP_SIZE[1] - 32) / (z1 - z0))
    offset_x = (MAP_SIZE[0] - scale * (x1 - x0)) / 2
    offset_z = (MAP_SIZE[1] - scale * (z1 - z0)) / 2

    def project(x, z):
        return (round(offset_x + (x - x0) * scale), round(offset_z + (z - z0) * scale))

    return project


def map_background(grid, project):
    width, height = grid["width"], grid["height"]
    packed = base64.b64decode(grid["walkable_bits"], validate=True)
    mask = Image.frombytes("1", (width * height, 1), packed)
    mask = Image.frombytes("L", (width, height), mask.convert("L").tobytes())
    x, z = grid["first_center_xz"]
    step = grid["meters_per_pixel"]
    left, top = project(x - step / 2, z - step / 2)
    right, bottom = project(x + step * (width - .5), z + step * (height - .5))
    mask = mask.resize((right - left, bottom - top), Image.Resampling.NEAREST)
    background = Image.new("RGB", MAP_SIZE, "#eef5f2")
    background.paste("#c8dcd5", (left, top, right, bottom), mask)
    return background


def dot(draw, position, radius, fill):
    x, y = position
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill,
                 outline="#ffffff", width=2)


def draw_map(background, points, step, color):
    output = background.copy()
    draw = ImageDraw.Draw(output)
    draw.line(points, fill="#aabfba", width=2)
    if step:
        draw.line(points[:step + 1], fill=color, width=4, joint="curve")
    dot(draw, points[0], 4, "#375a54")
    dot(draw, points[step], 6, color)
    return output


def render(capture, output, font, ffmpeg):
    record = json.loads((capture / "capture.json").read_text(encoding="utf-8"))
    variants = record["variants"]
    project = world_frame(variants)
    backgrounds = {tag: map_background(variants[tag]["floor_map"], project) for tag in TAGS}
    positions = {tag: variants[tag]["positions"] for tag in TAGS}
    maps = {tag: [project(p[0], p[2]) for p in positions[tag]] for tag in TAGS}
    paired_delta = max(math.hypot(a[0] - b[0], a[2] - b[2])
                       for a, b in zip(positions["ch20"], positions["ch05"]))
    actions = record["actions"]
    count = len(actions)
    threshold_cm = record["stop_radius_m"] * 100
    fonts = {size: ImageFont.truetype(str(font), size) for size in (19, 21, 24, 32, 38, 44)}

    def put(draw, x, y, text, size, color=DARK):
        draw.text((x, y), text, font=fonts[size], fill=color, anchor="lt")

    def frame(step):
        shot = Image.new("RGB", (WIDTH, HEIGHT), "#f2f6f3")
        draw = ImageDraw.Draw(shot)
        draw.rectangle((0, 0, WIDTH, 122), fill="#112e2a")
        target = TARGET_LABEL.get(record["category"], record["category"])
        put(draw, 42, 21, f"找{target}｜同一组动作，两种垂直网格", 44, "#ffffff")
        put(draw, 44, 82, f"Habitat 回放   ·   {record['scene']} / 源任务 {record['source_row']}", 21, "#c6e3da")
        put(draw, 1300, 82, f"动作  {step:03d} / {count:03d}", 21, "#c6e3da")
        final = step == count
        no_action = step == 0
        for x, tag in zip(PANEL_X, TAGS):
            variant = variants[tag]
            score = variant["score"]
            color = COLORS[tag]
            cell_cm = variant["cell_height_m"] * 100
            draw.rounded_rectangle((x, 140, x + 746, 920), 15, fill="#ffffff", outline=LINE, width=2)
            put(draw, x + 23, 158, f"{cell_cm:g} cm", 38, color)
            put(draw, x + 150, 171, "垂直网格", 21, MUTED)
            action = "起点" if no_action else ACTION_LABEL[actions[step - 1]]
            put(draw, x + 568, 171, f"动作 · {action}", 21, MUTED)
            with Image.open(capture / tag / f"{step:04d}.jpg") as rgb:
                view = rgb.resize((640, 480), Image.Resampling.LANCZOS)
            shot.paste(view, (x + 53, 205))
            draw.rounded_rectangle((x + 26, 215, x + 145, 247), 6, fill="#183a32")
            put(draw, x + 38, 222, "第一视角", 19, "#ffffff")
            shot.paste(draw_map(backgrounds[tag], maps[tag], step, color), (x + 22, 696))
            put(draw, x + 31, 705, "俯视轨迹", 19, MUTED)
            put(draw, x + 284, 711, f"机器人高度坐标 Y  {positions[tag][step][1]:.3f} m", 21, MUTED)
            if final:
                label = "STOP 通过" if score["success"] else "STOP 未通过"
                put(draw, x + 284, 751, label, 32, color)
                put(draw, x + 284, 799, f"到合法停止视点  {score['terminal_distance_m'] * 100:.2f} cm", 24)
                put(draw, x + 284, 852, f"实际行走 {score['length_m']:.2f} m   ·   碰撞 {score['collisions']} 次", 21, MUTED)
            else:
                put(draw, x + 284, 755, "同场景 · 同相机 · 同动作", 24)
                put(draw, x + 284, 803, "俯视图显示已走路线和当前位置", 21, MUTED)
                put(draw, x + 284, 852, "两侧使用同一俯视比例", 21, MUTED)
        draw.rectangle((0, 939, WIDTH, HEIGHT), fill="#112e2a")
        put(draw, 42, 955, f"历史诊断 STOP 门槛  {threshold_cm:g} cm   ·   正式集  20 cm", 21, "#d6e9e3")
        if final:
            delta_label = "< 0.1 cm" if paired_delta < .001 else f"{paired_delta * 100:.1f} cm"
            put(draw, 970, 955, f"轨迹最大水平偏差  {delta_label}", 21, "#d6e9e3")
        return shot

    with tempfile.TemporaryDirectory(prefix="navmesh-video-", dir=output.parent) as temp:
        frames = Path(temp)
        for step in range(count + 1):
            frame(step).save(frames / f"frame-{step:04d}.jpg", quality=94)
        staged = frames / output.name
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-framerate", "6",
             "-i", str(frames / "frame-%04d.jpg"),
             "-vf", "tpad=start_mode=clone:start_duration=1.5:stop_mode=clone:stop_duration=5,fps=24",
             "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(staged)],
            check=True,
        )
        staged.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--font", required=True, type=Path, help="CJK font path")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output already exists")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must have the .mp4 extension")
    render(args.capture, args.output, args.font, args.ffmpeg)
