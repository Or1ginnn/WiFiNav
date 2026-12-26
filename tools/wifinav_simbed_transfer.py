"""Test changes in 5 GHz SNR at fixed positions using SIMBED+ measured logs.

Use the receiver in unidirectional runs from parsed/, never the ns-3 output.
Each link has one known 12 dBm reference. Absolute RSSI is unavailable.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, median

REFERENCE = 12
SESSIONS = {
    "day": ("80211a", 20, 62),
    "ac/simbed80211ac_40Mhz_Wlab1_06112019_18.12.30": ("80211ac", 40, 36),
    "ac/simbed80211ac_40Mhz_Wlab2_06112019_17.17.59": ("80211ac", 40, 36),
    "ac/simbed80211ac_40Mhz_Wlab1_29102019_10.51.12": ("80211ac", 40, 84),
}


def position(root, node):
    with (root / f"{node}.waypoints").open() as stream:
        row, = list(csv.DictReader(stream))
    return tuple(float(row[axis]) for axis in "xyz")


def read_session(root, name):
    standard, bandwidth, count = SESSIONS[name]
    directory = root/name
    records = []
    for path in sorted(directory.glob("*_uni.stats")):
        day, time, logger, sender, receiver, levels, _ = path.name.split("_")
        if logger != receiver:
            continue
        with (directory/f"{day}_{time}.cfg").open() as stream:
            settings = [row for row in csv.reader(stream) if row]
        conf = {row[0]: row[1:] for row in settings}
        flow, = [r[1:] for r in settings if r[0] == "flow_udp"]
        i, j, _, duration = map(int, flow)
        ap, sta = conf["node_names"][:2]
        if (conf["node_role"][:2] != ["ap", "sta"] or
                conf["frequency_MHz"] != ["5180"] or conf["bandwidth_MHz"] != [str(bandwidth)] or
                conf["wlanStandard"] != [standard] or conf["antenna_gain_dBi"][:2] != ["-7", "-7"] or
                conf["txpower_dBm_x100"][:2] != levels.split("-") or
                sender != conf["node_names"][i] or receiver != conf["node_names"][j]):
            raise ValueError(f"configuration does not match: {path}")
        power = int(conf["txpower_dBm_x100"][i])/100
        with path.open() as stream:
            rows = [r for r in csv.DictReader(stream) if int(r["DataPacketsReceived"]) > 0]
        if len(rows) != len({r["ExpTimeSecond"] for r in rows}):
            raise ValueError("duplicate seconds")
        snr = [float(r["MeanSNR"]) for r in rows]
        if not all(map(math.isfinite, snr)):
            raise ValueError("non-finite SNR")
        records.append(dict(session=name, filename=path.name, standard=standard,
                            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                            tx=sender, rx=receiver, ap=ap, sta=sta,
                            distance_m=math.dist(position(directory, ap), position(directory, sta)),
                            direction="downlink" if sender == ap else "uplink",
                            power=power, duration=duration, received_seconds=len(rows),
                            eligible=len(rows)*2 >= duration, snr=median(snr) if rows else None))
    if count != len(records):
        raise ValueError(f"{name}: expected {count} receiver logs, got {len(records)}")
    return records


def transfer(records, leave_session=False):
    links = {}
    for row in records:
        if row["eligible"]:
            key = (row["session"], row["tx"], row["rx"])
            values = links.setdefault(key, {})
            power = row["power"]
            if power in values:
                raise ValueError(f"repeated level on {key}")
            values[power] = row["snr"]
    cases = []
    for key, values in links.items():
        if REFERENCE not in values:
            raise ValueError(f"missing reference level on {key}")
        for p, snr in sorted(values.items()):
            if p == REFERENCE:
                continue
            # A response curve learned from OTHER links in this hardware
            # family and direction. Exclude the entire target setting too.
            train = [(q, v-other[REFERENCE]) for k, other in links.items()
                     if k != key and (not leave_session or k[0] != key[0])
                     for q, v in other.items() if q != p and q != REFERENCE]
            if not train:
                raise ValueError("insufficient other-link observations")

            def change(level, floor):
                return max(level, floor) - max(REFERENCE, floor)

            floor = min(range(REFERENCE+1), key=lambda f: sum(abs(change(q, f)-dv) for q, dv in train))
            cases.append(dict(session=key[0], tx=key[1], rx=key[2], p=p, actual=snr-values[REFERENCE],
                              constant=0., nominal=p-REFERENCE, floor=floor, clipped=change(p, floor)))
    return cases


def summarize(cases):
    def error(data):
        return dict(n=len(data), **{m: mean(abs(c["actual"]-c[m]) for c in data)
                                    for m in ("constant", "nominal", "clipped")}) if data else dict(n=0)
    return dict(all=error(cases), low=error([c for c in cases if c["p"] < 7]),
                at_least_7=error([c for c in cases if c["p"] >= 7]),
                floors=sorted({r["floor"] for r in cases}))


def without_reference(records, cases):
    """Predict the absolute SNR level using only distance and other sites.

    11ac has a new AP and a new session in each fold. No surveyed walls
    or noise floors are available. Hold the distance exponent at two.
    Compare on exactly the cases used for the change-from-12 experiment.
    """
    def loss(row):
        return 20.*math.log10(row["distance_m"])

    result = []
    for case in cases:
        key = case["session"], case["tx"], case["rx"], case["p"]
        target, = [r for r in records if (r["session"], r["tx"], r["rx"], r["power"]) == key]
        train = [r for r in records if r["eligible"] and r["session"] != target["session"]
                 and r["power"] != target["power"]]
        values = {}
        for name, floor in (("nominal", 0), ("clipped", case["floor"])):
            level = median(r["snr"] + loss(r) - max(floor, r["power"]) for r in train)
            values[name] = level - loss(target) + max(floor, target["power"])
        result.append(dict(actual=target["snr"], **values))
    return {name: mean(abs(r[name]-r["actual"]) for r in result) for name in ("nominal", "clipped")}


def run(root):
    rows = [r for session in SESSIONS for r in read_session(root, session)]
    results = {}
    for standard in ("80211a", "80211ac"):
        for direction in ("downlink", "uplink"):
            part = [r for r in rows if (r["standard"], r["direction"]) == (standard, direction)]
            # 11ac has three APs in separate sessions. Drop all links from
            # the test AP together. The 11a subset has only one AP.
            leave_session = standard == "80211ac"
            cases = transfer(part, leave_session)
            results[standard+"_"+direction] = dict(
                holdout="session_and_level" if leave_session else "link_and_level",
                uncalibrated_snr_mae_db=without_reference(part, cases) if leave_session else None,
                runs=len(part), excluded=sum(not r["eligible"] for r in part), cases=cases,
                summaries=summarize(cases),
                by_link={f"{s}>{r}": summarize([c for c in cases if (c["tx"], c["rx"]) == (s, r)])
                         for s, r in sorted({(c["tx"], c["rx"]) for c in cases})})
    return dict(records=rows, results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.directory), indent=2, allow_nan=False))
