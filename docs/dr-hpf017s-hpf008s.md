# Dreo PolyFan 517S (`DR-HPF017S`) & 508S (`DR-HPF008S`) — Hardware, Zero-Teardown OTA & UART Pinout

Both the **Dreo PolyFan 517S** (`DR-HPF017S`, FCC `2BPBC-HPF017`) and **Dreo PolyFan 508S** (`DR-HPF008S`, FCC `2A3SYHPF008S`) use the **Hesung `MBL01`** Wi-Fi module (`FCC ID: 2A3SYMBL01`, `WZ76`, SoC `BL2028N` / `BK7231N`, 2 MB flash, unencrypted `bkcrypt_coeffs = 0000...`) running **HeFi `3.8.3`**.

Both models have been **verified end-to-end with zero-teardown `/ota` flashing** and Wi-Fi `flashdump` factory-license extraction.

---

## 1. Zero-Teardown `/ota` Flashing (HeFi `3.8.3` 46-Byte Footer Quirk)

1. Compile `esphome/dreo-hpf017s.yaml` (517S) or `esphome/dreo-hpf008s.yaml` (508S) to produce `image_bk7231n_app.ota.rbl` (must be `<= 655,360` bytes).
2. Put the fan into Wi-Fi pairing mode by holding the **Horizontal Oscillation** button for **5 seconds** until the Wi-Fi icon flashes.
3. Connect to the open setup AP (`DREOpf17-xxxx` or `DREOpf08-xxxx`, gateway `192.168.0.1`).
4. Upload `image_bk7231n_app.ota.rbl` to `http://192.168.0.1/ota` (via browser or `tools/dreo-setup.py`).

> **Important HeFi `3.8.3` multipart quirk:** Stock `3.8.3`'s `/ota` handler strips a **fixed 46-byte Chrome WebKitFormBoundary footer** (`\r\n------WebKitFormBoundary<16 chars>--\r\n`). Uploading with a shorter boundary (like the previous 9-char `DREOSETUP`, 39-byte footer) silently chops the trailing 7 bytes off the `.rbl` in the `0x132000` download partition, causing `rt_ota` to reject it and reboot back to stock. `tools/dreo-setup.py` now uses a 16-char boundary (`----WebKitFormBoundary0123456789ABCDEF`).

5. Once ESPHome boots onto your Wi-Fi, capture logs and press **Flash Dump Tail** (under Diagnostics), then extract your factory license (`sn`, `signature`, `client_id`, `client_secret`) offline:

```bash
python3 tools/parse_flashdump.py captured_dump.log \
  --bin-out tail.bin --license-out license.json
```

---

## 2. Wire Protocol Difference: 517S vs 508S

Both models share the same `55 AA` UART framing (`115200` baud, `TX1`/`RX1`) and the same 22 DP IDs (`0x01..0x17`), **except for enum wire types**:

| Model | Speeds | Preset Modes (`0x02`) | Enum Wire Type (`02/04/05/0F/10/14/15/16`) | Display Light (`0x10`) |
|---|---|---|---|---|
| **DR-HPF017S (517S)** | `1–12` | `1=Normal, 2=Auto, 3=Sleep, 4=Natural, 5=Turbo, 6=Custom` | **`t=2` (4-byte big-endian int32)** | `bool` (`t=1`) |
| **DR-HPF008S (508S)** | `1–9` | `1=Normal, 2=Natural, 3=Sleep, 4=Auto, 5=Turbo` | **`t=4` (1-byte enum)** | `enum` (`t=4`) |

Full DP maps are in [profiles/dr-hpf017s.json](../profiles/dr-hpf017s.json) and [profiles/dr-hpf008s.json](../profiles/dr-hpf008s.json).

---

## 3. UART Recovery Pinout (`DR-HPF017S` / `MBL01`)

> **MAINS SAFETY WARNING:** Unlike some 24 V wall-wart pedestal fans, the **DR-HPF017S has an internal mains AC/DC power supply inside the housing**. Always unplug the fan from wall power **and unplug the `CN100` (24 V DC) harness** to completely isolate the white control/Wi-Fi PCB before connecting a 3.3 V USB-UART adapter.

### `MBL01` (`WIFI100`) 4-Pin Header (Left → Right on both views below)

| Pin | Signal | USB-UART Connection | Notes |
|---|---|---|---|
| **1** | `+3.3V` | Dedicated **3.3 V** supply `+` | Connects to `vC2`; **do not** power from an FT232RL's 50 mA 3.3 V LDO (it will brown out) |
| **2** | `GND` | Common `GND` (PSU + UART) | Continuous (`0 Ω`) to the metal RF shield |
| **3** | `RX1` (`P10`) | USB-UART **`TX`** | Routes through `wR2` (`10 kΩ`) / `wQ2` |
| **4** | `TX1` (`P11`) | USB-UART **`RX`** | Routes through `wR1` (`10 kΩ`) / `wQ1` |

To enter the `BL2028N` / `BK7231N` ROM bootloader (no `CEN` pin is broken out), start `ltchiptool flash read -b 115200 bk7231n stock_full.bin` first, then **power-cycle the dedicated `+3.3V` supply**.

### Top View (`WIFI100` & `CN100` Isolation Header)
![DR-HPF017S MBL01 Top Pinout](images/dr-hpf017s-mbl01-top-pinout.png)

### Underside View (`vC2`, `wR1`, `wR2`)
![DR-HPF017S MBL01 Underside Pinout](images/dr-hpf017s-mbl01-underside-pinout.png)
