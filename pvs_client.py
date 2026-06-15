"""
pvs_client.py — Talks to a SunPower / SunStrong PVS5 or PVS6 gateway on your LAN.

Two APIs are supported:

1. NEW (official, firmware build 61840+): the "varserver" FCGI API.
   - HTTPS on the PVS's LAN/WiFi IP (self-signed cert, so we disable verification)
   - Login:   GET https://<ip>/auth?login   with Basic auth
       username: ssm_owner
       password: last 5 characters of the PVS serial number
     Returns a session token delivered as a cookie used on later requests.
   - Data:    GET https://<ip>/vars?match=livedata&fmt=obj   etc.

2. LEGACY (older firmware): the unauthenticated dl_cgi API
   - GET http://<ip>/cgi-bin/dl_cgi?Command=DeviceList
   - Only works on old firmware or via the installer LAN port (172.27.153.1).

The client auto-detects which one works.
"""

import re
import time
import logging
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
log = logging.getLogger("pvs")

VARSERVER_MIN_BUILD = 61840


class PVSError(Exception):
    pass


class PVSClient:
    def __init__(self, host: str, serial_last5: str = "", timeout: int = 20):
        self.host = host
        self.password = serial_last5.strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.mode = None  # "varserver" or "dl_cgi"

    # ------------------------------------------------------------------ auth
    def login(self):
        """Authenticate against the varserver API. Stores session cookie."""
        if not self.password:
            raise PVSError("Serial last-5 password required for varserver API")
        url = f"https://{self.host}/auth?login"
        r = self.session.get(
            url,
            auth=("ssm_owner", self.password),
            verify=False,
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise PVSError(f"Login failed: HTTP {r.status_code} — check the "
                           f"last 5 chars of your PVS serial number")
        log.info("Logged in to PVS varserver API")
        self.mode = "varserver"

    @staticmethod
    def _parse_build(text: str) -> int | None:
        m = re.search(r"(?:Build\s+)?(\d{4,6})\b", text, re.I)
        if m:
            return int(m.group(1))
        parts = re.findall(r"\d+", text)
        return int(parts[-1]) if parts else None

    def supervisor_raw(self) -> dict:
        """Read supervisor/info JSON (no auth, works on all firmware)."""
        try:
            r = self.session.get(
                f"http://{self.host}/cgi-bin/dl_cgi/supervisor/info",
                timeout=self.timeout,
            )
            if r.status_code != 200:
                return {}
            data = r.json()
            if data.get("result") != "succeed":
                return {}
            return data.get("supervisor") or {}
        except Exception:
            return {}

    def _supervisor_info(self) -> tuple[int | None, str]:
        """Read firmware build from legacy supervisor/info (no auth)."""
        sup = self.supervisor_raw()
        if not sup:
            return None, ""
        swver = sup.get("SWVER") or sup.get("BUILD") or ""
        text = swver if isinstance(swver, str) else str(swver)
        build = sup.get("BUILD")
        if isinstance(build, int):
            return build, text
        return self._parse_build(text), text

    def supervisor_dict(self) -> dict:
        """Normalize supervisor fields for the dashboard."""
        sup = self.supervisor_raw()
        if not sup:
            return {}
        build = sup.get("BUILD")
        swver = sup.get("SWVER", "")
        return {
            "model": sup.get("MODEL"),
            "serialnum": sup.get("SERIAL"),
            "sw_rev": swver if isinstance(swver, str) else str(swver),
            "build": build,
            "fwver": sup.get("FWVER"),
        }

    def detect(self):
        """Figure out which API this PVS supports."""
        build, fw_text = self._supervisor_info()
        if build:
            log.info("PVS firmware build %s (%s)", build, fw_text[:60])
        elif fw_text:
            log.info("PVS firmware: %s", fw_text[:60])

        need_varserver = build is None or build >= VARSERVER_MIN_BUILD
        if need_varserver:
            try:
                self.login()
                return self.mode
            except Exception as e:
                if build and build < VARSERVER_MIN_BUILD:
                    log.warning("varserver login failed on old firmware (%s); using dl_cgi", e)
                else:
                    log.warning("varserver API not available (%s); trying legacy dl_cgi", e)

        # Legacy dl_cgi (default for build < 61840)
        try:
            r = self.session.get(
                f"http://{self.host}/cgi-bin/dl_cgi?Command=DeviceList",
                timeout=max(self.timeout, 90),
            )
            if r.status_code == 200 and "devices" in r.text:
                self.mode = "dl_cgi"
                log.info("Using legacy dl_cgi API")
                return self.mode
            log.warning("dl_cgi DeviceList HTTP %s", r.status_code)
        except Exception as e:
            log.warning("dl_cgi failed: %s", e)

        if build and build < VARSERVER_MIN_BUILD:
            raise PVSError(
                f"PVS firmware build {build} is below {VARSERVER_MIN_BUILD} (varserver not "
                f"available). Legacy dl_cgi did not respond at {self.host}. Check the IP in "
                "your router, try PVS_HOST=172.27.153.1 from the installer ethernet port, "
                "or run: python3 diagnose.py"
            )
        raise PVSError(
            f"Could not reach a PVS API at {self.host}. Check the IP and serial last-5 "
            f"(needs build {VARSERVER_MIN_BUILD}+ for varserver). Run: python3 diagnose.py"
        )

    # ------------------------------------------------------------- varserver
    def _vars(self, query: str) -> dict:
        url = f"https://{self.host}/vars?{query}"
        r = self.session.get(url, verify=False, timeout=self.timeout)
        if r.status_code in (401, 403):
            # Session expired — re-login once and retry
            log.info("Session expired, re-authenticating")
            self.login()
            r = self.session.get(url, verify=False, timeout=self.timeout)
        if r.status_code != 200:
            raise PVSError(f"vars query failed: HTTP {r.status_code}")
        return r.json()

    @staticmethod
    def _num(v):
        """Coerce varserver values; map NaN/invalid to None."""
        if v is None:
            return None
        if isinstance(v, str) and v.strip().lower() in ("nan", "null", "none", ""):
            return None
        try:
            n = float(v)
            if n != n:  # NaN
                return None
            return n
        except (TypeError, ValueError):
            return None

    def livedata(self) -> dict:
        """
        Returns instantaneous power data (kW) and lifetime energy (kWh):
          pv_p (solar production), net_p (grid import +/export -),
          site_load_p (home consumption), pv_en, net_en, site_load_en,
          soc (battery, if SunVault present), ess_p, ...
        """
        data = self._vars("match=livedata&fmt=obj&cache=ldata")
        out = {}
        for k, v in data.items():
            key = k.rsplit("/", 1)[-1]
            out[key] = self._num(v)
        return out

    def inverters(self) -> list:
        """Per-panel microinverter data: serial, power kW, lifetime kWh, temp."""
        panels = self._inverters_nested()
        if panels:
            return panels
        return self._inverters_flat()

    def _inverters_nested(self) -> list:
        try:
            data = self._vars("match=inverter/data&fmt=obj&cache=invdata")
        except PVSError:
            return []
        panels = []
        for path, d in data.items():
            if not isinstance(d, dict):
                continue
            panels.append(self._panel_from_dict(d, path))
        panels.sort(key=lambda p: p["sn"])
        return panels

    def _inverters_flat(self) -> list:
        """Parse /sys/devices/inverter/N/* flat keys (61846+ firmware)."""
        try:
            data = self._vars("match=inverter&fmt=obj&cache=invflat")
        except PVSError as e:
            log.warning("inverter flat query failed: %s", e)
            return []
        by_idx: dict[str, dict] = {}
        for path, val in data.items():
            m = re.search(r"/inverter/(\d+)/(\w+)$", path)
            if m:
                by_idx.setdefault(m.group(1), {})[m.group(2)] = val
        panels = [self._panel_from_dict(d, idx) for idx, d in sorted(by_idx.items())]
        panels.sort(key=lambda p: p["sn"])
        return panels

    def _panel_from_dict(self, d: dict, fallback_id) -> dict:
        kw_dc = self._num(d.get("pMppt1Kw")) or self._num(d.get("p_3phsum_kw"))
        kw_ac = self._num(d.get("p3phsumKw")) or self._num(d.get("p_3phsum_kw"))
        kw = kw_dc if kw_dc is not None else (kw_ac or 0)
        return {
            "sn": d.get("sn", d.get("SERIAL", str(fallback_id))),
            "kw": kw,
            "kw_ac": kw_ac,
            "kwh_life": self._num(d.get("ltea3phsumKwh")) or self._num(d.get("ltea_3phsum_kwh")) or 0,
            "temp_c": self._num(d.get("tHtsnkDegc")) or self._num(d.get("t_htsnk_degc")),
            "volts_dc": self._num(d.get("vMppt1V")),
            "volts_ac": self._num(d.get("vln3phavgV")) or self._num(d.get("vln_3phavg_v")),
            "amps_dc": self._num(d.get("iMppt1A")),
            "amps_ac": self._num(d.get("i3phsumA")),
            "freq_hz": self._num(d.get("freqHz")) or self._num(d.get("freq_hz")),
            "model": d.get("prodMdlNm") or d.get("PROD_MDL_NM"),
            "ts": d.get("msmtEps") or d.get("DATATIME"),
        }

    def system_info(self) -> dict:
        try:
            data = self._vars("name=/sys/info/sw_rev,/sys/info/serialnum&fmt=obj")
            return {k.rsplit("/", 1)[-1]: v for k, v in data.items()}
        except Exception:
            return {}

    # ---------------------------------------------------------------- legacy
    def devicelist(self) -> dict:
        r = self.session.get(
            f"http://{self.host}/cgi-bin/dl_cgi?Command=DeviceList",
            timeout=max(self.timeout, 60),  # this call is slow on the PVS
        )
        if r.status_code != 200:
            raise PVSError(f"DeviceList failed: HTTP {r.status_code}")
        return r.json()

    def legacy_snapshot(self) -> tuple[dict, list]:
        """Map legacy DeviceList into the same shape as livedata()/inverters()."""
        dl = self.devicelist()
        live, panels = {}, []
        for dev in dl.get("devices", []):
            t = dev.get("DEVICE_TYPE", "")
            if t == "Power Meter":
                # 'p' = production meter, 'c' = consumption meter
                sn = dev.get("SERIAL", "")
                kw = float(dev.get("p_3phsum_kw", 0) or 0)
                kwh = float(dev.get("net_ltea_3phsum_kwh", 0) or 0)
                if sn.endswith("p"):
                    live["pv_p"], live["pv_en"] = kw, kwh
                elif sn.endswith("c"):
                    live["net_p"], live["net_en"] = kw, kwh
            elif t == "Inverter":
                panels.append(self._panel_from_dict(dev, dev.get("SERIAL", "?")))
        if "pv_p" in live and "net_p" in live:
            live["site_load_p"] = round(live["pv_p"] + live["net_p"], 4)
        live["time"] = time.time()
        panels.sort(key=lambda p: p["sn"])
        return live, panels

    # ----------------------------------------------------------- unified API
    def snapshot(self) -> tuple[dict, list]:
        """Returns (livedata_dict, panels_list) regardless of API mode."""
        if self.mode is None:
            self.detect()
        if self.mode == "varserver":
            return self.livedata(), self.inverters()
        return self.legacy_snapshot()
