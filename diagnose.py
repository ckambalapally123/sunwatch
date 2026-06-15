#!/usr/bin/env python3
"""
Quick connectivity check for your PVS gateway.

Usage:
    PVS_HOST=192.168.1.50 PVS_SERIAL_LAST5=A1234 python3 diagnose.py

Serial last-5 is only needed to test the varserver API (firmware 61840+).
"""

import os
import re
import sys

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HOST = os.environ.get("PVS_HOST", "")
SERIAL5 = os.environ.get("PVS_SERIAL_LAST5", "")
VARSERVER_MIN_BUILD = 61840


def parse_build(text: str) -> int | None:
    m = re.search(r"(?:Build\s+)?(\d{4,6})\b", text, re.I)
    if m:
        return int(m.group(1))
    parts = re.findall(r"\d+", text)
    if parts:
        return int(parts[-1])
    return None


def ok(msg):
    print(f"  OK   {msg}")


def fail(msg):
    print(f"  FAIL {msg}")


def warn(msg):
    print(f"  WARN {msg}")


def main():
    if not HOST:
        print("Set PVS_HOST to your gateway IP, e.g.:")
        print("  PVS_HOST=192.168.1.50 python3 diagnose.py")
        sys.exit(1)

    print(f"SunWatch PVS diagnose — target {HOST}\n")

    # 1. Reachability
    print("1. Network reachability")
    try:
        r = requests.get(f"http://{HOST}/", timeout=5)
        ok(f"PVS responds on HTTP ({r.status_code})")
    except Exception as e:
        fail(f"Cannot reach http://{HOST}/ — {e}")
        print("\nFix: confirm the IP in your router's DHCP list (SunPowerPVS / pvs6).")
        print("     SunWatch must run on the same LAN as the PVS.")
        sys.exit(1)

    # 2. Legacy supervisor info (works on old firmware, no password)
    print("\n2. Legacy dl_cgi (firmware < 61840)")
    build = None
    fw_text = ""
    try:
        r = requests.get(
            f"http://{HOST}/cgi-bin/dl_cgi/supervisor/info",
            timeout=15,
        )
        if r.status_code == 200:
            fw_text = r.text.strip()
            build = parse_build(fw_text)
            ok(f"supervisor/info responded — firmware: {fw_text[:80]}")
            if build:
                print(f"       build number: {build}")
        else:
            fail(f"supervisor/info HTTP {r.status_code}")
    except Exception as e:
        fail(f"supervisor/info — {e}")

    try:
        r = requests.get(
            f"http://{HOST}/cgi-bin/dl_cgi?Command=DeviceList",
            timeout=90,
        )
        if r.status_code == 200 and "devices" in r.text:
            ok("DeviceList returned live data (legacy API works)")
        else:
            fail(f"DeviceList HTTP {r.status_code} — legacy path not usable over this IP")
    except Exception as e:
        fail(f"DeviceList — {e}")

    # 3. Varserver (61840+)
    print("\n3. Varserver HTTPS API (firmware 61840+)")
    if build and build < VARSERVER_MIN_BUILD:
        warn(
            f"build {build} is below {VARSERVER_MIN_BUILD} — varserver not available yet; "
            "legacy dl_cgi should work instead"
        )
    if not SERIAL5:
        warn("PVS_SERIAL_LAST5 not set — skipping login test")
    else:
        try:
            s = requests.Session()
            r = s.get(
                f"https://{HOST}/auth?login",
                auth=("ssm_owner", SERIAL5),
                verify=False,
                timeout=15,
            )
            if r.status_code == 200:
                ok("varserver login succeeded")
                r2 = s.get(
                    f"https://{HOST}/vars?match=livedata&fmt=obj&cache=ldata",
                    verify=False,
                    timeout=15,
                )
                if r2.status_code == 200:
                    ok("livedata query succeeded")
                else:
                    fail(f"livedata HTTP {r2.status_code}")
            else:
                fail(f"login HTTP {r.status_code} — check last 5 chars of serial ({SERIAL5!r})")
        except Exception as e:
            fail(f"varserver — {e}")

    # Summary
    print("\n--- Summary ---")
    if build and build < VARSERVER_MIN_BUILD:
        print(f"Your firmware build ({build}) is older than {VARSERVER_MIN_BUILD}.")
        print("SunWatch will use legacy dl_cgi — you do NOT need the serial password for that.")
        print("If DeviceList failed above, try:")
        print("  • Plug a laptop into the PVS ethernet port and use PVS_HOST=172.27.153.1")
        print("  • Make sure the PVS WiFi WAN IP is correct (not the installer LAN IP)")
        print("\nTo get the new API, update firmware via SunStrong Connect app")
        print("(Profile → System Info). Updates need PVS internet access and can take days.")
        print("If stuck on 61707, contact SunStrong support or open a ticket for OTA push.")
    elif build and build >= VARSERVER_MIN_BUILD:
        print(f"Firmware {build} supports varserver. Set PVS_SERIAL_LAST5 correctly and run app.py.")
    else:
        print("Could not read firmware build. Check IP and network, then re-run this script.")


if __name__ == "__main__":
    main()
