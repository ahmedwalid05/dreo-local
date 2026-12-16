#!/usr/bin/env python3
"""Standalone CLI runner for the Dreo cloud <-> ESPHome bridge.

Shares the exact multi-model, OTA-safe bridge engine from
`custom_components/dreo_app_bridge/bridge.py` without requiring Home Assistant.

Supported models:
  - DR-HCF001S (Ceiling Fan — default, backwards-compatible)
  - DR-HPF017S (PolyFan 517S)
  - DR-HPF008S (PolyFan 508S)

Example:
  python3 tools/dreo_bridge.py \
      --license license.json \
      --model DR-HPF017S \
      --host us \
      --esp http://192.168.1.50 \
      --uid <your_dreo_user_id>
"""
import argparse
import importlib.util
import json
import os
import signal
import sys
import threading
import types


def _load_bridge_modules():
    """Import const.py and bridge.py without importing HA-dependent __init__.py."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cc_dir = os.path.join(repo_root, "custom_components", "dreo_app_bridge")

    cc_pkg = types.ModuleType("custom_components")
    pkg = types.ModuleType("custom_components.dreo_app_bridge")
    pkg.__path__ = [cc_dir]
    sys.modules.setdefault("custom_components", cc_pkg)
    sys.modules["custom_components.dreo_app_bridge"] = pkg

    loaded = {}
    for mod in ("const", "bridge"):
        spec = importlib.util.spec_from_file_location(
            f"custom_components.dreo_app_bridge.{mod}",
            os.path.join(cc_dir, f"{mod}.py"),
        )
        m = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = m
        spec.loader.exec_module(m)
        loaded[mod] = m
    return loaded["const"], loaded["bridge"]


def main():
    const_mod, bridge_mod = _load_bridge_modules()

    ap = argparse.ArgumentParser(
        description="Run the OTA-safe Dreo cloud <-> ESPHome bridge from the CLI."
    )
    ap.add_argument("--license", default="license.json",
                    help="Path to license.json extracted from stock flash")
    ap.add_argument("--model", default=const_mod.DEFAULT_MODEL,
                    choices=sorted(const_mod.MODELS.keys()),
                    help=f"Fan model (default: {const_mod.DEFAULT_MODEL})")
    ap.add_argument("--host", "--region", dest="region",
                    default=os.environ.get("DREO_REGION", const_mod.DEFAULT_REGION),
                    choices=sorted(const_mod.DEVAPI.keys()),
                    help="Dreo cloud region: eu or us (default: eu)")
    ap.add_argument("--esp", default=os.environ.get("DREO_FAN_URL", "http://dreo-fan.local"),
                    help="ESPHome fan base URL (e.g. http://192.168.1.50)")
    ap.add_argument("--uid", default=os.environ.get("DREO_USER_ID", ""),
                    help="Dreo numeric userId (or DREO_USER_ID env var)")
    ap.add_argument("--client-id", default=os.environ.get("DREO_CLIENT_ID", ""),
                    help="OAuth client_id (auto-read from license.json if present)")
    ap.add_argument("--client-secret", default=os.environ.get("DREO_CLIENT_SECRET", ""),
                    help="OAuth client_secret (auto-read from license.json if present)")
    ap.add_argument("--poll", type=float, default=1.0,
                    help="ESPHome state poll interval in seconds (default: 1.0)")
    args = ap.parse_args()

    with open(args.license, encoding="utf-8") as fh:
        lic = json.load(fh)

    client_id = args.client_id or lic.get("client_id", "")
    client_secret = args.client_secret or lic.get("client_secret", "")
    if not client_id or not client_secret:
        ap.error("client_id and client_secret are required (in license.json, env, or flags)")
    if not args.uid:
        ap.error("--uid (or DREO_USER_ID) is required")

    esp = args.esp if args.esp.startswith("http") else f"http://{args.esp}"
    stop = threading.Event()
    enabled = threading.Event()
    enabled.set()
    status = {}

    def _on_sig(_sig, _frame):
        stop.set()

    signal.signal(signal.SIGINT, _on_sig)
    signal.signal(signal.SIGTERM, _on_sig)

    bridge_mod.run_bridge(
        const_mod.DEVAPI[args.region],
        esp,
        lic,
        args.uid,
        client_id,
        client_secret,
        stop,
        status,
        poll=args.poll,
        model=args.model,
        enabled=enabled,
    )


if __name__ == "__main__":
    main()
