#!/usr/bin/env python3
"""pex_watch.py - live Broadcom PEX89000 (Atlas) PCIe switch temperatures (read-only).

Each switch's management endpoint (mpt3sas, 1000:00b2) exposes a SES enclosure
"BROADCOM RDK"; its Enclosure Status page holds 5 die temperature sensors and 3 voltages.

  sudo pex_watch.py                 refresh every 1 s
  sudo pex_watch.py -i 2            refresh every 2 s
  sudo pex_watch.py --log out.csv   also append every sample to a CSV
  sudo pex_watch.py --once          print one table and exit
Needs root and sg3-utils (sg_ses). Ctrl-C to quit.
"""
import argparse, glob, os, re, subprocess, sys, time

# switch upstream bus -> label, e.g. PEX_NAMES="53=A,6a=C". Without it the label is the upstream bus number.
NAME = dict(kv.split("=", 1) for kv in os.environ.get("PEX_NAMES", "").split(",") if "=" in kv)
WARN, CRIT = 105, 115                                 # thresholds reported by the switch (SES page 0x05)
BDF = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-9]")   # any PCI domain


def pci(bdf, attr):
    try:
        return open(f"/sys/bus/pci/devices/{bdf}/{attr}").read().strip()
    except OSError:
        return ""


def switches():
    out = []
    for sg in glob.glob("/sys/class/scsi_generic/sg*"):
        dev = os.path.realpath(sg + "/device")
        try:
            vendor = open(dev + "/vendor").read().strip(); model = open(dev + "/model").read().strip()
        except OSError:
            continue
        if vendor != "BROADCOM" or model != "RDK":
            continue
        bdfs = BDF.findall(dev)             # PCI path from root port down to the mgmt endpoint
        if not bdfs:
            continue
        ep = bdfs[-1]
        numa = open(f"/sys/bus/pci/devices/{ep}/numa_node").read().strip()
        # switch upstream port = first Broadcom PCI bridge on the path (works whatever sits above it)
        up_bdf = next((b for b in bdfs if pci(b, "vendor") == "0x1000" and pci(b, "class").startswith("0x0604")), ep)
        up = up_bdf.split(":")[1] if up_bdf.startswith("0000:") else up_bdf.rsplit(".", 1)[0]
        out.append(dict(sg="/dev/" + os.path.basename(sg), up=up, name=NAME.get(up, up), numa=numa))
    return sorted(out, key=lambda s: s["up"])


def read(sg):
    """returns (temps[5], volts[3]) or (None, None) on error"""
    try:
        txt = subprocess.run(["sg_ses", "-p", "es", "-j", sg], capture_output=True, text=True, timeout=5).stdout
    except (subprocess.SubprocessError, OSError):
        return None, None
    temps, volts, sec = [], [], None
    for line in txt.splitlines():
        if re.match(r"^TempSense\d+ ", line): sec = "t"
        elif re.match(r"^VoltageSense\d+ ", line): sec = "v"
        elif re.match(r"^\S", line): sec = None
        m = re.search(r"Temperature=(-?\d+) C", line)
        if sec == "t" and m: temps.append(int(m.group(1))); sec = None
        m = re.search(r"Voltage: ([\d.]+) volts", line)
        if sec == "v" and m: volts.append(float(m.group(1))); sec = None
    return (temps or None), (volts or None)


def color(t, tty):
    s = f"{t:>4}"
    if not tty: return s
    c = "31;1" if t >= CRIT else "31" if t >= WARN else "33" if t >= 80 else "0"
    return f"\x1b[{c}m{s}\x1b[0m"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-i", "--interval", type=float, default=1.0)
    ap.add_argument("--log")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("run as root (sudo): SES reads go through /dev/sgN")
    sws = switches()
    if not sws:
        sys.exit("no BROADCOM RDK SES devices found (is mpt3sas loaded?)")
    tty = sys.stdout.isatty() and not a.once
    log = open(a.log, "a") if a.log else None
    if log and log.tell() == 0:
        log.write("epoch,time,switch,upstream,t1,t2,t3,t4,t5,max,v1,v2,v3\n")
    first, peak, t0 = {}, {}, time.time()
    try:
        while True:
            now = time.time(); rows = []
            for s in sws:
                temps, volts = read(s["sg"])
                rows.append((s, temps, volts))
                if temps:
                    mx = max(temps)
                    first.setdefault(s["name"], mx); peak[s["name"]] = max(peak.get(s["name"], mx), mx)
                    if log:
                        log.write(f"{now:.0f},{time.strftime('%H:%M:%S')},{s['name']},{s['up']},"
                                  + ",".join(map(str, temps)) + f",{mx}," + ",".join(f"{v:.2f}" for v in volts or []) + "\n")
            if log: log.flush()
            out = []
            if tty: out.append("\x1b[H\x1b[2J")
            out.append(f"PCIe switch temperature (C)  {time.strftime('%Y-%m-%d %H:%M:%S')}  "
                       f"every {a.interval:g}s  running {int(now - t0)}s  warn {WARN} / crit {CRIT}")
            out.append("")
            out.append(f"{'sw':<4}{'bus':<5}{'numa':<5}{'s1':>4}{'s2':>4}{'s3':>4}{'s4':>4}{'s5':>4}  {'max':>4}"
                       f"{'start':>7}{'Δ':>5}{'peak':>6}   volts")
            hottest = None
            for s, temps, volts in rows:
                if not temps:
                    out.append(f"{s['name']:<4}{s['up']:<5}{s['numa']:<5}  read error ({s['sg']})"); continue
                mx = max(temps); d = mx - first[s["name"]]
                if hottest is None or mx > hottest[1]: hottest = (s["name"], mx)
                out.append(f"{s['name']:<4}{s['up']:<5}{s['numa']:<5}" + "".join(color(t, tty) for t in temps)
                           + f"  {color(mx, tty)}{first[s['name']]:>7}{d:>+5}{peak[s['name']]:>6}   "
                           + " ".join(f"{v:.2f}" for v in volts or []))
            if hottest:
                out.append(""); out.append(f"hottest: switch {hottest[0]} {hottest[1]} C"
                                           + (f"   logging to {a.log}" if a.log else ""))
            print("\n".join(out), flush=True)
            if a.once: break
            time.sleep(max(0.0, a.interval - (time.time() - now)))
    except KeyboardInterrupt:
        pass
    finally:
        if log: log.close()


if __name__ == "__main__":
    main()
