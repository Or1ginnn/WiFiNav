"""Measure 2 cm jump repeatability and isolate phase interference on saved rays."""
import json
from pathlib import Path
import sys

import numpy as np

from wifinav_channel import TX_DBM
from wifinav_field_report import neighbours
from wifinav_rotation import combine


def compare_edges(p, q, threshold):
    keep = np.abs(p) >= threshold
    same = (np.abs(q) >= threshold) & (np.sign(p) == np.sign(q))
    return dict(original=int(sum(keep)), rotated=int(sum(np.abs(q) >= threshold)),
                same_direction=int(sum(keep & same)), below3=int(sum(keep & (np.abs(q) < 3))))


def transect(path, field):
    data = json.loads(path.read_text())
    assert data["field"] == field and data["probe"] == 2
    rows = data["samples"]
    assert [p["grid_z"] for p in rows] == list(range(90, 150))
    # Keep the same paths, dropping only the cross terms in |sum h|^2.
    # Antenna and tone phase factors in this model all have unit modulus.
    watts_ratio = [sum(r["real"]**2 + r["imag"]**2 for r in p["rays"]) for p in rows]
    incoherent = TX_DBM + 10*np.log10(watts_ratio)
    coherent = [p["db"] for p in rows]

    def summary(y):
        delta = np.abs(np.diff(y))
        assert np.isfinite(delta).all()
        return dict(median=float(np.median(delta)), peak=float(delta.max()),
                    ge6=int(sum(delta >= 6)))

    return dict(budget=data["budget"], turns=data["turns"],
                coherent=summary(coherent), incoherent=summary(incoherent))


def profile(a, b, k):
    # Both series are in the same coordinate frame, with no resampling.
    def x(i):
        return 92 + 814*i/(len(a)-1)

    def y(p):
        return 115 + 6*(-55-p)

    a_color, b_color = "#ac491e", "#066a7b"
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="462" viewBox="0 0 960 462">',
           '<rect width="960" height="462" rx="14" fill="#f7f9fa"/>',
           '<g font-family="system-ui, PingFang SC, sans-serif" fill="#183449">']

    def label(u, v, text, size=15, color="#385266", anchor="start", weight=450):
        svg.append(f'<text x="{u}" y="{v}" font-size="{size}" fill="{color}" '
                   f'text-anchor="{anchor}" font-weight="{weight}">{text}</text>')

    label(38, 42, "同一段 34 cm，同一对相邻接收点", 25, "#183449", weight=650)
    label(38, 73, "第 8 题所在楼层  /  AP 42  /  每 2 cm 采样  /  两次计算按原位置对齐", 15)
    label(38, 106, "dBm", 14)
    svg.append(f'<rect x="{x(k)-9}" y="115" width="{x(k+1)-x(k)+18}" height="270" fill="#f7e5b9"/>')
    for v in range(-60, -101, -10):
        svg.append(f'<path d="M92 {y(v)} H906" stroke="#d6e0e7"/>')
        label(78, y(v)+5, str(v), anchor="end")
    for i in range(len(a)):
        label(x(i), 410, str(2*i), 14, anchor="middle")
    for values, color, name, sx in [(a, a_color, "原方向", 531), (b, b_color, "旋转 90°", 732)]:
        points = " ".join(f"{x(i):.2f},{y(v):.2f}" for i, v in enumerate(values))
        svg.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round"/>')
        for i, v in enumerate(values):
            radius = 6 if i in (k, k+1) else 3.7
            svg.append(f'<circle cx="{x(i)}" cy="{y(v)}" r="{radius}" fill="{color}" stroke="white" stroke-width="1.3"/>')
        label(sx, 105, f"{name}   Δ {abs(values[k+1]-values[k]):.2f} dB", 16, color, weight=650)
    label(92, 444, "沿剖面的距离（cm）", 15)
    label(905, 444, "黄色区域标出原方向跳变最大的一对格点", 15, anchor="end")
    return "\n".join(svg + ["</g></svg>"])


def run(folder):
    with np.load(folder.parent/"scene/signals.npz") as f:
        s = dict(f)
    a = s["trial"]
    _, b = combine(folder, s, 1, 200000, 24, 0)
    ij = s["ij"] - s["ij"].min(0)
    i, j = neighbours(ij)
    assert len(i) == 57047 and np.all(np.abs(ij[i] - ij[j]).sum(1) == 1)
    p, q = a[j] - a[i], b[j] - b[i]
    k = np.abs(p).argmax()
    assert ij[[i[k], j[k]]].tolist() == [[296, 200], [297, 200]]
    ids = np.flatnonzero((ij[:, 1] == 200) & (ij[:, 0] >= 290) & (ij[:, 0] <= 307))
    ids = ids[np.argsort(ij[ids, 0])]
    assert np.array_equal(ij[ids, 0], np.arange(290, 308))
    scans = [transect(f, s["field"]) for f in sorted(folder.glob("fan-*scan-*-120-1.json"))]
    assert len(scans) == 4 and {(d["turns"], d["budget"]) for d in scans} == {
        (t, n) for t in (0, 1) for n in (200000, 1000000)}
    data = dict(field=str(s["field"]), edges=len(i), peak=[float(p[k]), float(q[k])],
                thresholds={str(t): compare_edges(p, q, t) for t in (6, 10, 15, 20)},
                scans=scans)
    (folder/"jumps.json").write_text(json.dumps(data, indent=2, allow_nan=False)+"\n")
    (folder/"jumps.svg").write_text(profile(a[ids], b[ids], 6))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
