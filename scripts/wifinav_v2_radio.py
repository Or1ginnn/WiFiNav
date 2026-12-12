"""Sample one frozen Sionna channel per floor cell. Keep CSI private to the simulator."""
from pathlib import Path
import argparse
import base64
import numpy as np

from wifinav_v2_train import ROOT, commit, digest, load, save
from audit_objectnav_ap_receiver import make_scene, simulate, WAVELENGTH, TX_DBM
from audit_objectnav_wireless_reception import MAX_INTERACTIONS, CAPTURE_DBM


def simulate_floor(world, structure, geometry, fid, points, path, *, offset=0):
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]]) * WAVELENGTH/4
    clean = np.full(len(points), np.nan)
    measured = np.full(len(points), np.nan)
    channels = np.zeros((len(points),4,64), dtype=np.complex64)
    for first in range(0, len(points), 128):
        rx = points[first:first+128]
        row = dict(case=f"train-v2/{geometry['source_ref']}/{fid}/{first+offset}", floor=fid)
        _, packets, evidence = simulate(world, structure, geometry, row, rx,
            np.broadcast_to(sides, (len(rx),4,2)), max_interactions=MAX_INTERACTIONS,
            deterministic=True, consolidate_rays=True)
        assert len(packets) == len(evidence) == len(rx)
        for i, (packet, data) in enumerate(zip(packets, evidence),first):
            clean[i] = data["clean_dbm"]
            if packet is not None:
                measured[i], channels[i] = packet
    received = np.isfinite(measured)
    assert np.array_equal(received, clean>=CAPTURE_DBM)
    if received.any():
        derived = TX_DBM+10*np.log10(np.mean(abs(channels[received].astype(complex))**2, axis=(1,2)))
        assert np.max(abs(derived-measured[received])) < 1e-4
    with path.open("xb") as f:
        np.savez_compressed(f,xyz=points,clean=clean,measured=measured,receipt=received,csi=channels)
    return dict(cells=len(points),received=int(received.sum()),no_path=int(np.isnan(clean).sum()),
                below=int(np.sum(clean<CAPTURE_DBM)),sha256=digest(path))


def main(batch, out, scene):
    from run_objectnav_ap_radio import floor_grid, select_layout, physical_mesh, Textures, render_floor
    import drjit as dr
    dr.set_thread_count(2)
    g = load(batch/f"{scene}.pool.json")
    asset = ROOT/"data/scene_datasets"/g["source_ref"]
    g = select_layout(g, asset)
    scratch = out/scene
    scratch.mkdir()
    wire = dict(commit=commit(),pool_sha=digest(batch/f"{scene}.pool.json"),frequency_hz=5540000000,
                interaction_limit=MAX_INTERACTIONS, tx_dbm=TX_DBM, gate=CAPTURE_DBM, floors={})
    save(out/f"{scene}.geometry.json",g)
    world, structure = make_scene(g,scratch)
    for fid, floor in g["floors"].items():
        mask, step, points = floor_grid(floor, g["config"]["rssi_grid_step_m"])
        path = out/f"{scene}.{fid}.npz"
        evidence = simulate_floor(world, structure, g, fid, points, path)
        wire["floors"][fid] = dict(evidence,step=step,shape=mask.shape,
            mask=base64.b64encode(np.packbits(mask).tobytes()).decode())
        print(scene,fid,evidence,flush=True)
    physical = physical_mesh(asset)
    textures = Textures(asset.read_bytes(), ROOT/"runtime/tools/basisu_v1_60/decode_basis_ppm")
    for fid, floor in g["floors"].items():
        texture = render_floor(physical,floor["map"],textures)
        save(out/f"{scene}.{fid}.texture.json",texture)
    wire["geometry_sha"]=digest(out/f"{scene}.geometry.json")
    save(out/f"{scene}.radio.json",wire)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("scene")
    args=p.parse_args()
    main(args.batch,args.out,args.scene)
