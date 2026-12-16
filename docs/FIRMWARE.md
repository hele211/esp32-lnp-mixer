# Firmware

PlatformIO project for the Wemos D1 R32. The ESP32 serves the control page from its own flash (LittleFS) and talks
to it over a WebSocket ([protocol 2](PROTOCOL.md)). Library versions are pinned in `platformio.ini`.

| File | What is in it |
|---|---|
| `src/main.cpp` | Wi-Fi, commands, motor movement, saved calibration, the syringe list |
| `include/control_safety.h` | Timeouts, control ownership, travel and dose rules (tested on the computer) |
| `data/` | The web page |
| `test/`, `tools/test_ui.py` | Automated tests |

Network callbacks only queue commands. All motor and state changes happen in the main loop.

## Local settings

`include/wifi_secrets.h` holds the Wi-Fi names and passwords and `platformio_override.ini` the update (OTA) name
and password. Copy them from the `.example` files. Git ignores both; do not commit them.

Updates over Wi-Fi stay off if the OTA password is shorter than 12 characters, is `admin`, or still starts with
`CHANGE_ME`.

## Install over USB

On a new board, follow [Flash the ESP32 first](BUILD_GUIDE.md#2-flash-the-esp32-first) in the build guide. It covers
installing PlatformIO, filling in the two settings files and checking the result. The two uploads themselves are
below. The firmware and the web page are separate uploads and must come from the same version.

```bash
pio run -e usb -t upload
```

```bash
pio run -e usb -t uploadfs
```

Uploading restarts the controller. Do it with 12 V off and no run in progress.

## Update over Wi-Fi

After a first USB install, with OTA enabled and your computer on the same network as the pump:

```bash
pio run -e wifi -t upload
```

```bash
pio run -e wifi -t uploadfs
```

If the pump's name does not resolve, add `--upload-port` followed by its address (`192.168.4.1` when your computer
is on the pump's own Wi-Fi). Starting an update stops the motors. Updating over the pump's own Wi-Fi has not been
bench-tested with this protocol version; if it stalls, use USB.

The electronics box has no slot for the USB cable, so Wi-Fi is the normal way to update a finished pump. To use USB
instead, switch 12 V off, lift the box out of the pump body and plug the cable into the board through the box's
open side.

## Recovery

If an upload fails or the page stops matching the firmware, upload both again over USB. To go back, install the
earlier firmware **and** web page together. If the web files fail to mount, run `pio run -e usb -t erase` first
(this also erases saved calibration factors).

## Tests

None of these needs a pump, and none uploads anything.

```bash
pio test -e native
```

```bash
pip install -r tools/requirements-test.txt && python3 -m playwright install chromium
```

```bash
python3 tools/test_ui.py
```

```bash
pio run -e usb && pio run -e wifi && pio run -e usb -t buildfs
```

The browser tests use a simulated pump. Set `CHROMIUM_PATH` to use a browser you already have. Passing tests and
builds show the software behaves as written; they say nothing about the machine.
