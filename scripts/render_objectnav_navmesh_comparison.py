#!/usr/bin/env python3
"""Compose the captured Habitat poses into a synchronized MP4."""

import argparse
import base64
import json
import math
from pathlib import Path
import shutil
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
    camera = record["camera"]
    camera_size = f"{camera['width']} × {camera['height']}"
    fonts = {size: ImageFont.truetype(str(font), size) for size in (19, 21, 24, 32, 38, 44, 64)}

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
                put(draw, x + 284, 755, f"相机画面 {camera_size} 像素", 24)
                put(draw, x + 284, 803, "同场景 · 同相机 · 同动作", 21, MUTED)
                put(draw, x + 284, 852, "两侧使用同一俯视比例", 21, MUTED)
        draw.rectangle((0, 939, WIDTH, HEIGHT), fill="#112e2a")
        put(draw, 42, 955, f"历史诊断 STOP 门槛  {threshold_cm:g} cm   ·   正式集  20 cm", 21, "#d6e9e3")
        if final:
            delta_label = "< 0.1 cm" if paired_delta < .001 else f"{paired_delta * 100:.1f} cm"
            put(draw, 970, 955, f"轨迹最大水平偏差  {delta_label}", 21, "#d6e9e3")
        return shot

    def height_summary():
        shot = Image.new("RGB", (WIDTH, HEIGHT), "#f2f6f3")
        draw = ImageDraw.Draw(shot)
        draw.rectangle((0, 0, WIDTH, 142), fill="#112e2a")
        put(draw, 42, 27, "画面清晰度相同，停车高度不同", 44, "#ffffff")
        put(draw, 44, 91, f"相机输出均为 {camera_size}   ·   20 cm 和 5 cm 是导航网格的垂直步长", 24, "#c6e3da")
        for x in PANEL_X:
            draw.rounded_rectangle((x, 178, x + 746, 897), 15, fill="#ffffff", outline=LINE, width=2)

        heights = {tag: positions[tag][-1][1] for tag in TAGS}
        span = max(heights.values()) - min(heights.values())
        middle = (max(heights.values()) + min(heights.values())) / 2
        pixels_per_meter = 260 / max(span, .10)
        level = {tag: round(602 - (height - middle) * pixels_per_meter)
                 for tag, height in heights.items()}
        put(draw, 74, 213, "停车高度", 38)
        put(draw, 74, 278, "两次停车的实际 Y 坐标 · 侧视放大", 24, MUTED)
        put(draw, 74, 331, f"相差 {span * 100:.2f} cm", 64)
        axis_x = 102
        draw.line((axis_x, 810, axis_x, 461), fill=MUTED, width=2)
        draw.polygon([(axis_x - 7, 470), (axis_x, 456), (axis_x + 7, 470)], fill=MUTED)
        put(draw, axis_x - 10, 429, "Y", 24, MUTED)
        for tag in TAGS:
            y = level[tag]
            color = COLORS[tag]
            draw.line((axis_x, y, 673, y), fill=color, width=3)
            dot(draw, (532, y), 8, color)
            cell_cm = variants[tag]["cell_height_m"] * 100
            put(draw, 130, y - 42, f"{cell_cm:g} cm 网格", 24, color)
            put(draw, 130, y + 14, f"{heights[tag]:.4f} m", 24, MUTED)
        put(draw, 74, 840, "竖线表示高度方向，横线标注机器人脚下高度。", 21, MUTED)

        chart_x, chart_width, baseline = 866, 601, 750
        distances = {tag: variants[tag]["score"]["terminal_distance_m"] * 100 for tag in TAGS}
        axis_max = max(20, math.ceil(max(distances.values()) / 5) * 5)

        def chart_pos(cm):
            return chart_x + round(cm * chart_width / axis_max)

        put(draw, 848, 213, "到有效停车点的距离", 38)
        put(draw, 848, 278, "距离越短，越接近有效停车位置。", 24, MUTED)
        for cm in range(0, axis_max + 1, 5):
            x = chart_pos(cm)
            draw.line((x, 430, x, baseline), fill=LINE, width=2)
            draw.text((x, baseline + 17), f"{cm} cm", font=fonts[19], fill=MUTED, anchor="mt")
        for index, tag in enumerate(TAGS):
            y = 484 + 162 * index
            color = COLORS[tag]
            cell_cm = variants[tag]["cell_height_m"] * 100
            score = variants[tag]["score"]
            result = "通过" if score["success"] else "未通过"
            distance = distances[tag]
            put(draw, chart_x, y - 59, f"{cell_cm:g} cm 网格", 24, color)
            put(draw, chart_x + 170, y - 59, f"{distance:.2f} cm", 24, color)
            put(draw, chart_x + 490, y - 59, result, 24, color)
            draw.rectangle((chart_x, y, chart_pos(distance), y + 46), fill=color)
        cutoff = chart_pos(threshold_cm)
        for y in range(414, baseline, 14):
            draw.line((cutoff, y, cutoff, min(y + 8, baseline)), fill=DARK, width=3)
        draw.line((chart_x, baseline, chart_pos(axis_max), baseline), fill=MUTED, width=2)
        put(draw, 848, 808, f"虚线是这次诊断的 {threshold_cm:g} cm 停车门槛。", 21, MUTED)
        put(draw, 848, 842, "正式 benchmark 使用 20 cm 门槛。", 21, MUTED)

        draw.rectangle((0, 939, WIDTH, HEIGHT), fill="#112e2a")
        put(draw, 42, 955, "同一任务 · 同一组动作 · 两种导航网格", 21, "#d6e9e3")
        return shot

    with tempfile.TemporaryDirectory(prefix="navmesh-video-", dir=output.parent) as temp:
        frames = Path(temp)
        for step in range(count + 1):
            frame(step).save(frames / f"frame-{step:04d}.jpg", quality=94)
        for step in range(count + 1, count + 16):
            shutil.copyfile(frames / f"frame-{count:04d}.jpg", frames / f"frame-{step:04d}.jpg")
        height_summary().save(frames / f"frame-{count + 16:04d}.jpg", quality=94)
        staged = frames / output.name
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-framerate", "6",
             "-i", str(frames / "frame-%04d.jpg"),
             "-vf", "tpad=start_mode=clone:start_duration=1.5:stop_mode=clone:stop_duration=7,fps=24",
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
