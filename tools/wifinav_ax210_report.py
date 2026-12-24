"""Rebuild 2-Rx ideal observations from a fresh VHT80 pair of scans."""
import json
from pathlib import Path
import sys

import numpy as np

from wifinav_ax210 import profile, simulate_scan


def run(root):
    prefix = profile()["id"]+"-fan-"
    scans, arrays = [], []
    for turn in (0,1):
        name = prefix + ("rot90-" if turn else "") + "weld-scan-200000-120-1.json"
        scan = json.loads((root/name).read_text())
        assert scan["turns"] == turn
        scans.append(scan)
        arrays.append(simulate_scan(scan))
    assert arrays[0]["source_field"] == arrays[1]["source_field"]
    for field in ("rx","tx"):
        x,y,z = np.array(scans[0][field]).T
        np.testing.assert_allclose(np.stack((-y,x,z),axis=-1),scans[1][field],atol=1e-7,rtol=0)
    stats = []
    for turn, d in enumerate(arrays):
        m = d["valid"]
        db = d["mean_dbm"][m]
        if not m.any():
            raise ValueError("No valid channels")
        h = d["csi"][m]
        clean = 10*np.log10(np.mean(abs(h)**2, axis=(1,2,3)))+profile()["tx_dbm"]
        np.testing.assert_allclose(clean, db, rtol=0, atol=1.e-9)
        chain = d["per_chain_dbm"][m]
        np.testing.assert_allclose(10*np.log10(np.mean(10**(chain/10),axis=1)), db, atol=1.e-9,rtol=0)
        # Two disjoint cuts. Do not count a jump between them.
        edges = m[1:] & m[:-1]
        edges[59] = False
        changes = abs(np.diff(d["mean_dbm"])[edges])
        stats.append(dict(turn=turn, solved=int(m.sum()), count=len(m),
                          csi_shape=list(h.shape), peak_jump=float(max(changes)),
                          ge10=int(sum(changes>=10)), edges=int(sum(edges)),
                          min_dbm=float(min(db)), max_dbm=float(max(db)),
                          power_check_max_db=float(max(abs(clean-db)))))
        np.savez_compressed(root/f"pilot{turn}.npz", **d)
    m = arrays[0]["valid"] & arrays[1]["valid"]
    delta = abs(arrays[1]["mean_dbm"] - arrays[0]["mean_dbm"])[m]
    result = dict(pilot=profile(), cuts=stats, matched=len(delta),
                  gt3=int(sum(delta>3)), delta_median=float(np.median(delta)),
                  delta_p95=float(np.percentile(delta,95)), delta_max=float(max(delta)))
    if m.all():
        payload = []
        for d in arrays:
            h = d["csi"][:,:,0,:]
            gain = 20*np.log10(np.maximum(np.abs(h),1e-15))
            phase = np.angle(h[:,1,:]*h[:,0,:].conj(),deg=True)
            payload.append(dict(ij=d["ij"].tolist(), bins=d["bins"].tolist(),
                                chain=d["per_chain_dbm"].round(5).tolist(),
                                pow=d["mean_dbm"].round(5).tolist(),
                                gain=gain.round(3).tolist(),phase=phase.round(3).tolist()))
        template = Path(__file__).with_suffix(".html.in").read_text()
        encoded = json.dumps(payload,allow_nan=False,separators=(",",":"))
        (root/"index.html").write_text(template.replace("__PAYLOAD__", encoded))
    report = json.dumps(result,indent=2,allow_nan=False)
    print(report)
    (root/"result.json").write_text(report+"\n")


if __name__=="__main__":
    run(Path(sys.argv[1]))
