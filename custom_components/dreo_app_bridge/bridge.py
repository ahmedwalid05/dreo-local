"""Dreo cloud <-> ESPHome bridge daemon packaged to run inside a HA worker thread.

Supports:
  - DR-HCF001S (Ceiling Fan — original REST entity mapping)
  - DR-HPF017S (PolyFan 517S — 1-request DP Dump read + native fan/light/select/number/switch REST writes)
  - DR-HPF008S (PolyFan 508S — same pedestal circulator protocol, 9 speeds, 5 modes)

Safety & UX properties:
  - OTA-proof: never subscribes to `ota/{sn}` and explicitly drops any OTA topic.
  - Toggleable: pausing `enabled` publishes offline LWT, cleanly disconnects MQTT,
    and halts all cloud traffic while local ESPHome control keeps running.
  - Clean temp cert handling: temp PEM files are unlinked immediately after TLS load.
"""
import json
import os
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import paho.mqtt.client as mqtt

from .const import DEFAULT_MODEL, MODELS, UA

CA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hesung-root-ca.pem")

_DP_TOKEN_RE = re.compile(r'([0-9A-Fa-f]{2})=(?:"([^"]*)"|(-?\d+))')
_OSC_OPTIONS = {0: "Off", 1: "Horizontal", 2: "Vertical", 3: "Both (3D)"}
_RGB_MODES = {1: "Constant", 2: "Cycle", 3: "Breath"}
_RGB_BRI_255 = {1: 85, 2: 170, 3: 255}


def _log(tag, msg):
    print(f"dreo_app_bridge [{time.strftime('%H:%M:%S')}] {tag}: {msg}", flush=True)


def _post(url, body, tok=None, timeout=25):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    for k, v in {
        "content-type": "application/json",
        "accept": "*/*",
        "user-agent": UA,
        "ua": UA,
        "lang": "en-US",
        **({"authorization": f"Bearer {tok}"} if tok else {}),
    }.items():
        req.add_header(k, v)
    octx = ssl.create_default_context()
    octx.check_hostname = False
    octx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, context=octx, timeout=timeout) as r:
        return json.loads(r.read())


def register(devapi, sn, sig, uid, client_id, client_secret, model=DEFAULT_MODEL):
    spec = MODELS.get(model, MODELS[DEFAULT_MODEL])
    d = _post(
        f"{devapi}/api/oauth/login?timestamp={int(time.time()*1000)}&lang=en-US",
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "device",
            "scope": "all",
            "devicesn": sn,
        },
    )
    tok = (d.get("data") or {}).get("access_token")
    if not tok:
        raise RuntimeError(f"oauth failed: {d}")
    r = _post(
        f"{devapi}/api/device/activate/emq",
        {"signature": sig, "userId": uid, "automatic": True, "metaInfo": spec["meta"]},
        tok,
    )
    if r.get("code") != 0:
        raise RuntimeError(f"activate failed: {r}")
    creds = dict(r["data"], sn=sn)
    _log("cloud", f"registered OK ({model}) {creds['endPoint']}:{creds['port']}")
    return creds


def parse_dp_dump(text: str) -> dict[int, object]:
    """Parse ESPHome's `DP Dump` text sensor into {dp_id: int | str}."""
    out: dict[int, object] = {}
    for m in _DP_TOKEN_RE.finditer(text or ""):
        dp = int(m.group(1), 16)
        if m.group(2) is not None:
            out[dp] = m.group(2)
        else:
            out[dp] = int(m.group(3))
    return out


class Bridge:
    def __init__(self, esp, sn, prefix, cl, model=DEFAULT_MODEL, set_preset_cb=None):
        self.esp_base = esp.rstrip("/")
        self.sn = sn
        self.prefix = prefix
        self.cl = cl
        self.model = model if model in MODELS else DEFAULT_MODEL
        self.spec = MODELS[self.model]
        self.family = self.spec["family"]
        self.actuated = set(self.spec["actuated"])
        self.mirror = dict(self.spec["mirror_defaults"])
        self.set_preset_cb = set_preset_cb
        self.remembered_speed = 3
        self.last_pub = None
        self.last_apply = {}
        self.suppress_until = 0.0
        self.desired = {}
        self.fan_path = None
        self.mac = "001cc2a1f659"
        if self.family == "pedestal_circulator":
            self._discover_pedestal_endpoints()

    def esp(self, path):
        with urllib.request.urlopen(self.esp_base + path, timeout=8) as r:
            return json.loads(r.read())

    def esp_post(self, path):
        req = urllib.request.Request(self.esp_base + path, method="POST")
        with urllib.request.urlopen(req, timeout=8) as r:
            r.read()

    def _discover_pedestal_endpoints(self):
        """Auto-discover the fan entity REST path and real MAC from ESPHome."""
        try:
            mac_raw = self.esp("/text_sensor/MAC%20Address").get("value", "")
            mac_clean = re.sub(r"[^0-9a-fA-F]", "", str(mac_raw)).lower()
            if len(mac_clean) == 12:
                self.mac = mac_clean
        except Exception:
            pass
        try:
            req = urllib.request.Request(self.esp_base + "/events")
            with urllib.request.urlopen(req, timeout=5) as r:
                for _ in range(100):
                    line = r.readline().decode("utf-8", "replace").strip()
                    if line.startswith("data:") and '"domain":"fan"' in line:
                        obj = json.loads(line[5:].strip())
                        fid = obj.get("id", "")
                        if fid.startswith("fan/"):
                            self.fan_path = "/fan/" + urllib.parse.quote(fid[4:], safe="")
                            _log("esp", f"discovered fan endpoint: {self.fan_path} (mac={self.mac})")
                            break
        except Exception as e:
            _log("esp", f"fan endpoint discovery fallback: {e}")

    def act(self, key, fn):
        now = time.time()
        if now - self.last_apply.get(key, 0) < 0.8:
            return
        self.last_apply[key] = now
        self.suppress_until = now + 2.0
        fn()

    # ---- State reading -------------------------------------------------
    def read_state(self):
        if self.family == "ceiling_fan":
            return self._read_ceiling_state()
        return self._read_pedestal_state()

    def _read_ceiling_state(self):
        speed = int(self.esp("/select/Speed")["state"])
        light = self.esp("/switch/Light")["state"] == "ON"
        ct = int(self.esp("/number/Color%20Temp")["state"])
        bri = int(float(self.esp("/number/Brightness")["state"]))
        mode = 4 if self.esp("/select/Direction")["state"] == "Reverse" else 1
        mute = self.esp("/switch/Audio%20Feedback")["state"] == "ON"
        if speed > 0:
            self.remembered_speed = speed
        meta = self.spec["meta"]
        return {
            "connected": True,
            "mcuon": True,
            "fanon": speed > 0,
            "windlevel": self.remembered_speed,
            "lighton": light,
            "brightness": bri,
            "mode": mode,
            "muteon": mute,
            "colortemp": ct,
            "mcu_firmware_version": meta["mcuFirmwareVersion"],
            "module_hardware_model": meta["moduleHardwareModel"],
            "module_firmware_version": meta["moduleFirmwareVersion"],
            "module_hardware_mac": self.mac,
            **{k: self.mirror.get(k, v) for k, v in self.spec["mirror_defaults"].items()},
        }

    def _read_pedestal_state(self):
        raw = self.esp("/text_sensor/DP%20Dump").get("value", "")
        dps = parse_dp_dump(raw)
        fanon = bool(dps.get(0x01, 0))
        spd = int(dps.get(0x04, self.remembered_speed))
        if spd >= 1:
            self.remembered_speed = spd
        meta = self.spec["meta"]
        state = {
            "connected": True,
            "mcuon": True,
            "fanon": fanon,
            "mode": int(dps.get(0x02, 1)),
            "windlevel": self.remembered_speed,
            "oscmode": int(dps.get(0x05, 0)),
            "muteon": bool(dps.get(0x09, 0)),
            "alignon": bool(dps.get(0x0A, 1)),
            "temperature": int(dps.get(0x0B, 70)),
            "wrong": int(dps.get(0x0F, 0)),
            "childlockon": bool(dps.get(0x11, 0)),
            "tempoffset": int(dps.get(0x12, 0)),
            "atmon": bool(dps.get(0x13, 0)),
            "atmmode": int(dps.get(0x14, 1)),
            "atmbri": int(dps.get(0x15, 3)),
            "atmspeed": int(dps.get(0x16, 1)),
            "atmcolor": int(dps.get(0x17, 16777215)),
            "mcu_firmware_version": meta["mcuFirmwareVersion"],
            "module_hardware_model": meta["moduleHardwareModel"],
            "module_firmware_version": meta["moduleFirmwareVersion"],
            "module_hardware_mac": self.mac,
        }
        if self.spec.get("has_display_light"):
            state["lighton"] = bool(dps.get(0x10, 0))
        if 0x06 in dps:
            state["customconf"] = str(dps[0x06])
        if 0x07 in dps:
            state["cruiseconf"] = str(dps[0x07])
        if 0x08 in dps:
            state["fixedconf"] = str(dps[0x08])
        if 0x0C in dps:
            state["timeron"] = {"du": int(dps[0x0C])}
        if 0x0D in dps:
            state["timeroff"] = {"du": int(dps[0x0D])}
        for k, v in self.spec["mirror_defaults"].items():
            state.setdefault(k, self.mirror.get(k, v))
        return state

    # ---- Command actuation ---------------------------------------------
    def apply_desired(self, doc):
        state = doc
        if isinstance(doc, dict) and isinstance(doc.get("state"), dict):
            inner = doc["state"]
            state = inner.get("desired") or inner.get("delta") or inner
        if isinstance(doc, dict) and isinstance(doc.get("params"), dict):
            state = doc["params"]
        if not isinstance(state, dict):
            return
        token = str(doc.get("clientToken", "")) if isinstance(doc, dict) else ""
        if token.startswith("D:I:") and time.time() < self.suppress_until:
            _log("apply", f"suppressed (echo) {json.dumps(state)[:120]}")
            return
        applied = False
        for key, val in state.items():
            if key in ("version", "timestamp", "metadata", "clientToken"):
                continue
            self.desired[key] = val
            if key not in self.actuated:
                self.mirror[key] = val
                continue
            try:
                if self.family == "ceiling_fan":
                    self._apply_ceiling_key(key, val)
                else:
                    self._apply_pedestal_key(key, val)
                _log("apply", f"{key}={val}")
                applied = True
            except Exception as e:
                _log("apply", f"{key}={val} failed: {e}")
        if applied:
            time.sleep(0.35)
            try:
                self.publish_state()
            except Exception as e:
                _log("pub", f"post-apply publish failed: {e}")

    def _apply_ceiling_key(self, key, val):
        if key == "lighton":
            self.act(key, lambda v=val: self.esp_post(f"/switch/Light/turn_{'on' if v else 'off'}"))
        elif key == "brightness":
            self.act(key, lambda v=int(val): self.esp_post(f"/number/Brightness/set?value={v}"))
        elif key == "mode":
            self.act(key, lambda v=int(val): self.esp_post(f"/select/Direction/set?option={'Reverse' if v == 4 else 'Forward'}"))
        elif key == "muteon":
            self.act(key, lambda v=bool(val): self.esp_post(f"/switch/Audio%20Feedback/turn_{'on' if v else 'off'}"))
        elif key == "fanon":
            if val:
                t = self.mirror.get("windlevel", self.remembered_speed)
                self.act(key, lambda t=t: self.esp_post(f"/select/Speed/set?option={t}"))
            else:
                self.act(key, lambda: self.esp_post("/select/Speed/set?option=0"))
        elif key == "windlevel":
            self.remembered_speed = max(1, int(val))
            if int(self.esp("/select/Speed")["state"]) > 0:
                self.act(key, lambda v=int(val): self.esp_post(f"/select/Speed/set?option={v}"))
        elif key == "colortemp":
            self.act(key, lambda v=int(val): self.esp_post(f"/number/Color%20Temp/set?value={v}"))

    def _apply_pedestal_key(self, key, val):
        if not self.fan_path:
            self._discover_pedestal_endpoints()
        fp = self.fan_path or "/fan/Living%20Room%20Fan"
        max_spd = self.spec["max_speed"]

        if key == "fanon":
            self.act(key, lambda v=bool(val): self.esp_post(f"{fp}/turn_{'on' if v else 'off'}"))
        elif key == "windlevel":
            spd = max(1, min(max_spd, int(val)))
            self.remembered_speed = spd
            self.act(key, lambda v=spd: self.esp_post(f"{fp}/turn_on?speed_level={v}"))
        elif key == "mode":
            mname = self.spec["modes"].get(int(val))
            if mname:
                def _set_mode(m=mname):
                    if self.set_preset_cb and self.set_preset_cb(self.mac, m):
                        return
                    q = urllib.parse.quote(m, safe="")
                    self.esp_post(f"/select/Fan%20Mode/set?option={q}")
                self.act(key, _set_mode)
        elif key == "oscmode":
            opt = _OSC_OPTIONS.get(int(val), "Off")
            q = urllib.parse.quote(opt, safe="")
            self.act(key, lambda q=q: self.esp_post(f"/select/Oscillation%20Mode/set?option={q}"))
        elif key == "fixedconf" and isinstance(val, str):
            parts = [p.strip() for p in val.split(",")]
            if len(parts) == 2:
                va, ha = int(parts[0]), int(parts[1])
                def _set_fixed(va=va, ha=ha):
                    self.esp_post(f"/number/Vertical%20Angle/set?value={va}")
                    self.esp_post(f"/number/Horizontal%20Angle/set?value={ha}")
                self.act(key, _set_fixed)
        elif key == "cruiseconf" and isinstance(val, str):
            parts = [p.strip() for p in val.split(",")]
            if len(parts) == 4:
                vt, hr, vb, hl = [int(x) for x in parts]
                def _set_cruise(vt=vt, hr=hr, vb=vb, hl=hl):
                    self.esp_post(f"/number/Vertical%20Oscillation%20Angle%20Top/set?value={vt}")
                    self.esp_post(f"/number/Horizontal%20Oscillation%20Angle%20Right/set?value={hr}")
                    self.esp_post(f"/number/Vertical%20Oscillation%20Angle%20Bottom/set?value={vb}")
                    self.esp_post(f"/number/Horizontal%20Oscillation%20Angle%20Left/set?value={hl}")
                self.act(key, _set_cruise)
        elif key == "muteon":
            # muteon=True -> Panel Sound OFF
            self.act(key, lambda v=bool(val): self.esp_post(f"/switch/Panel%20Sound/turn_{'off' if v else 'on'}"))
        elif key == "alignon":
            self.act(key, lambda v=bool(val): self.esp_post(f"/switch/Auto%20Align/turn_{'on' if v else 'off'}"))
        elif key == "lighton" and self.spec.get("has_display_light"):
            self.act(key, lambda v=bool(val): self.esp_post(f"/switch/Display%20Light/turn_{'on' if v else 'off'}"))
        elif key == "childlockon":
            self.act(key, lambda v=bool(val): self.esp_post(f"/switch/Child%20Lock/turn_{'on' if v else 'off'}"))
        elif key == "tempoffset":
            self.act(key, lambda v=int(val): self.esp_post(f"/number/Temperature%20Offset/set?value={v}"))
        elif key in ("timeron", "timeron.du"):
            du = int(val.get("du", 0)) if isinstance(val, dict) else int(val)
            self.act("timeron", lambda v=du: self.esp_post(f"/number/Timer%20On/set?value={v}"))
        elif key in ("timeroff", "timeroff.du"):
            du = int(val.get("du", 0)) if isinstance(val, dict) else int(val)
            self.act("timeroff", lambda v=du: self.esp_post(f"/number/Timer%20Off/set?value={v}"))
        elif key == "atmon":
            self.act(key, lambda v=bool(val): self.esp_post(f"/light/RGB%20Light/turn_{'on' if v else 'off'}"))
        elif key == "atmmode":
            opt = _RGB_MODES.get(int(val), "Constant")
            self.act(key, lambda o=opt: self.esp_post(f"/select/RGB%20Mode/set?option={urllib.parse.quote(o, safe='')}"))
        elif key == "atmbri":
            b255 = _RGB_BRI_255.get(int(val), 255)
            self.act(key, lambda b=b255: self.esp_post(f"/light/RGB%20Light/turn_on?brightness={b}"))
        elif key == "atmspeed":
            spd = max(1, min(3, int(val)))
            self.act(key, lambda s=spd: self.esp_post(f"/number/RGB%20Breathing%20Speed/set?value={s}"))
        elif key == "atmcolor":
            c = int(val)
            r, g, b = (c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF
            self.act(key, lambda r=r, g=g, b=b: self.esp_post(f"/light/RGB%20Light/turn_on?r={r}&g={g}&b={b}"))

    def publish_state(self):
        cur = self.read_state()
        if cur != self.last_pub:
            align = {k: v for k, v in cur.items() if self.desired.get(k) != v}
            state_block = {"reported": cur}
            if align:
                state_block["desired"] = align
                self.desired.update(align)
            payload = {"clientToken": f"D:I:{self.sn}", "state": state_block}
            self.cl.publish(f"{self.prefix}/things/{self.sn}/shadow/update",
                            json.dumps(payload), qos=1)
            changed = {k: v for k, v in cur.items()
                       if not self.last_pub or self.last_pub.get(k) != v}
            self.cl.publish(f"{self.prefix}/rules/iot_data_rule/{self.sn}",
                            json.dumps({"data": changed}), qos=1)
            summary_keys = ("fanon", "windlevel", "mode", "oscmode", "lighton", "atmon", "temperature")
            _log("pub", json.dumps({k: cur[k] for k in summary_keys if k in cur}))
            self.last_pub = cur
        return cur


def connect(creds, bridge_holder):
    sn, prefix = creds["sn"], creds.get("prefix", "$emq")
    tls = ssl.create_default_context()
    tls.load_verify_locations(CA)
    tls.verify_flags &= ~ssl.VERIFY_X509_STRICT

    crt = tempfile.NamedTemporaryFile("w", suffix=".crt", delete=False)
    key = tempfile.NamedTemporaryFile("w", suffix=".key", delete=False)
    try:
        crt.write(creds["certificatePem"])
        crt.close()
        key.write(creds["privateKey"])
        key.close()
        tls.load_cert_chain(crt.name, key.name)
    finally:
        for path in (crt.name, key.name):
            try:
                os.unlink(path)
            except OSError:
                pass

    st = {"conn": False}
    cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=sn, protocol=mqtt.MQTTv311)
    cl.username_pw_set(creds["username"], creds["password"])
    cl.tls_set_context(tls)
    cl.will_set(
        f"lwt/{sn}",
        json.dumps({"clientToken": f"D:I:{sn}", "state": {"reported": {"connected": False}}}),
        qos=1,
    )

    def on_connect(c, u, f, reason, props):
        st["conn"] = True
        _log("mqtt", f"connected: {reason}")
        # Deliberately DO NOT subscribe to `ota/{sn}` — cloud OTA pushes are blocked.
        c.subscribe([
            (f"{prefix}/things/{sn}/shadow/update/delta", 1),
            (f"event/{sn}/desired", 1),
            (f"data/{sn}/desired/schedule", 1),
        ])

    def on_message(c, u, m):
        if "ota" in m.topic.lower():
            _log("ota", f"BLOCKED cloud OTA message on {m.topic}")
            return
        body = m.payload.decode("utf-8", "replace")
        _log("recv", f"{m.topic.split('/')[-1]}: {body[:300]}")
        b = bridge_holder.get("b")
        if b and ("delta" in m.topic or "desired" in m.topic):
            try:
                b.apply_desired(json.loads(body))
            except Exception as e:
                _log("apply", f"error: {e}")

    def on_disconnect(c, u, f, reason, props):
        st["conn"] = False
        _log("mqtt", f"disconnected: {reason}")

    cl.on_connect, cl.on_message, cl.on_disconnect = on_connect, on_message, on_disconnect
    cl.reconnect_delay_set(1, 8)
    cl.connect(creds["endPoint"], int(creds["port"]), keepalive=30)
    cl.loop_start()
    t0 = time.time()
    while not st["conn"] and time.time() - t0 < 20:
        time.sleep(0.2)
    if not st["conn"]:
        cl.loop_stop()
        raise RuntimeError("no CONNACK")
    return cl, st


def run_bridge(devapi, esp, lic, uid, client_id, client_secret,
               stop: threading.Event, status: dict, poll=1.0,
               model=DEFAULT_MODEL, enabled: threading.Event | None = None,
               set_preset_cb=None):
    """Thread target: the daemon loop. Updates status for the HA entities."""
    while not stop.is_set():
        if enabled is not None and not enabled.is_set():
            status.update(state="paused", error=None)
            stop.wait(0.5)
            continue

        cl = None
        try:
            status.update(state="registering", error=None)
            creds = register(devapi, lic["sn"], lic["signature"], uid,
                             client_id, client_secret, model=model)
            if stop.is_set() or (enabled is not None and not enabled.is_set()):
                continue
            holder = {}
            cl, st = connect(creds, holder)
            b = Bridge(esp, lic["sn"], creds.get("prefix", "$emq"), cl,
                       model=model, set_preset_cb=set_preset_cb)
            holder["b"] = b
            status.update(state="connected", error=None, sn=lic["sn"])
            while st["conn"] and not stop.is_set() and (enabled is None or enabled.is_set()):
                b.publish_state()
                stop.wait(poll)
            # Graceful pause/shutdown: tell Dreo cloud we're offline before closing
            if st["conn"] and (stop.is_set() or (enabled is not None and not enabled.is_set())):
                try:
                    cl.publish(
                        f"lwt/{lic['sn']}",
                        json.dumps({"clientToken": f"D:I:{lic['sn']}",
                                    "state": {"reported": {"connected": False}}}),
                        qos=1,
                    )
                    time.sleep(0.2)
                except Exception:
                    pass
        except Exception as e:
            status.update(state="error", error=f"{type(e).__name__}: {e}")
            _log("bridge", f"{type(e).__name__}: {e} — re-registering in 8s")
            stop.wait(8)
        finally:
            if cl:
                try:
                    cl.disconnect()
                    cl.loop_stop()
                except Exception:
                    pass
    status.update(state="stopped")
