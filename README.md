# SunWatch — free local monitoring for your SunPower / SunStrong solar

Reads straight from your **PVS6 / PVS5 gateway** on your home network. No cloud,
no SunStrong subscription. Your data never leaves your house.

**Repository:** [github.com/ckambalapally123/sunwatch](https://github.com/ckambalapally123/sunwatch)

This uses the **official local API that SunStrong themselves published** — you log
in to the gateway with username `ssm_owner` and a password that is just the last 5
characters of your PVS serial number. (If your firmware is older, it falls back to
the old `dl_cgi` API automatically.)

---

## What you need
- Your PVS6/PVS5 powered on and connected to your home WiFi or router.
- PVS firmware build **61840 or newer** for the official API. Check it in the
  SunStrong Connect app → Profile → System Info → "PVS Firmware Version".
  (Older firmware still works via the legacy path.)
- Any always-on computer to run this on: a Raspberry Pi, an old laptop, a
  Mac/Windows PC, or a NAS. It just needs Python 3.
- 10 minutes.

---

## STEP 1 — Find two things

**A) Your PVS's IP address.**
Log into your home router's admin page and look at the connected-devices /
DHCP-client list. Find the device named like `SunPowerPVS`, `pvs6`, or a
Maxeon/Sunpower MAC. Note its IP — e.g. `192.168.1.50`. (Tip: set a "DHCP
reservation" for it in your router so the IP never changes.)

**B) The last 5 characters of the PVS serial number.**
It's on the sticker on the PVS unit, or in the SunStrong Connect app under
System Info. Example: if the serial ends `...23084354`, your password is `84354`.

---

## STEP 2 — Install Python (skip if you already have it)
- **Raspberry Pi / Linux:** `sudo apt update && sudo apt install -y python3 python3-pip`
- **Mac:** install from https://python.org or `brew install python`
- **Windows:** install from the Microsoft Store ("Python 3"), or python.org.
  During install, tick **"Add Python to PATH"**.

Check it: open a terminal and run `python3 --version` (on Windows try `python --version`).

---

## STEP 3 — Set up SunWatch
Unzip or clone this repo, open a terminal **inside the `sunwatch` folder**, then:

```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**Test your PVS connection** (optional but recommended):

```bash
PVS_HOST=YOUR_PVS_IP PVS_SERIAL_LAST5=YOUR_LAST5 python3 diagnose.py
```

---

## STEP 4 — Tell it your PVS info & run it

**Easiest (Mac/Linux/Pi):** edit `start.sh`, put your IP and serial-last-5 in the
two lines at the top, save, then:

```bash
chmod +x start.sh
./start.sh
```

**Or run it directly (any OS):**

Mac / Linux / Pi:
```bash
PVS_HOST=192.168.1.50 PVS_SERIAL_LAST5=84354 python3 app.py
```

Windows (PowerShell):
```powershell
$env:PVS_HOST="192.168.1.50"; $env:PVS_SERIAL_LAST5="84354"; python app.py
```

You should see: `SunWatch running at http://0.0.0.0:5050`.

---

## STEP 5 — Open the dashboard
On the **same computer**, open a browser to: **http://localhost:5050**

You should see live production, today's kWh, the power-flow chart, and a tile per
solar panel. The first few minutes the charts are sparse — it builds history as it
polls (every 30s).

If you see a red error: double-check the IP and the last-5 password, and look at
the terminal log. A `403` right after a firmware update usually clears after a
cold reboot of the PVS (pull power for 30s).

---

## STEP 6 — Get it on your phone 📱
Your phone just needs to be on the **same WiFi** as the computer running SunWatch.

1. Find the **computer's** IP address (not the PVS's):
   - Mac: System Settings → WiFi → Details → IP address
   - Linux/Pi: run `hostname -I`
   - Windows: run `ipconfig` → "IPv4 Address"
   Say it's `192.168.1.20`.

2. On your phone's browser go to: **http://192.168.1.20:5050**

3. **Add it to your home screen** so it opens like an app:
   - **iPhone (Safari):** tap the Share button → **Add to Home Screen**.
   - **Android (Chrome):** tap the ⋮ menu → **Add to Home screen**.

That's it — tap the icon anytime to see your solar, for $0/month.

> Note: this works while your phone is on your home WiFi. To view it from
> outside the house you'd need a VPN back home (e.g. Tailscale/WireGuard) —
> don't just port-forward 5050 to the internet, it's not secured for that.

---

## STEP 7 (optional) — Keep it running 24/7
So you don't have to leave a terminal open.

**Raspberry Pi / Linux (systemd):** create `/etc/systemd/system/sunwatch.service`:
```ini
[Unit]
Description=SunWatch solar monitor
After=network-online.target

[Service]
WorkingDirectory=/home/pi/sunwatch
Environment=PVS_HOST=192.168.1.50
Environment=PVS_SERIAL_LAST5=84354
ExecStart=/usr/bin/python3 /home/pi/sunwatch/app.py
Restart=always
User=pi

[Install]
WantedBy=multi-user.target
```
Then:
```bash
sudo systemctl enable --now sunwatch
```
It now starts on boot and restarts itself if it ever crashes.

---

## Settings you can change (environment variables)
| Variable             | Default | Meaning                                   |
|----------------------|---------|-------------------------------------------|
| `PVS_HOST`           | (none)  | PVS gateway IP — **required**             |
| `PVS_SERIAL_LAST5`   | (none)  | Password = last 5 chars of PVS serial     |
| `POLL_SECONDS`       | 30      | How often to read live power              |
| `PANEL_POLL_SECONDS` | 120     | How often to read per-panel data          |
| `PORT`               | 5050    | Web port                                  |
| `DB_PATH`            | sunwatch.db | Where history is stored               |

Don't poll faster than every few seconds — the PVS CPU is weak and can fall over.

---

## How it works (so you trust it)
- `pvs_client.py` logs into the gateway and reads `livedata` (production / home
  load / grid flow / battery) and per-panel `inverter/data`.
- `app.py` runs a background poller, saves every reading into a local SQLite file
  (`sunwatch.db`), and serves a small JSON API plus the dashboard.
- `static/index.html` is the dashboard (live tiles + Chart.js graphs + panel grid).

All local. Nothing is sent anywhere. If SunStrong ever locks the API, you can also
firewall the PVS off the internet and keep using it on your LAN.

---

## Disclaimer

SunWatch is an independent community tool. It is **not** affiliated with, endorsed by,
or supported by SunPower, SunStrong, or Maxeon. Monitoring is for informational use
only — not for utility billing or safety-critical decisions. Use at your own risk.
See [LICENSE](LICENSE).
