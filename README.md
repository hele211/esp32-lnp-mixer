# ESP32 LNP mixer: a two-syringe pump you can build

A two-channel syringe pump that drives two liquids together at a set ratio and flow rate. It runs on an ESP32, and
you control it from a phone or laptop through a web page the pump serves itself.

[![Close-up of both pump pushers moving at different speeds, shown at 12× speed](docs/media/pump-run.gif)](https://github.com/hele211/esp32-lnp-mixer/releases/download/demo-v2/lnp-mixer-demo.mp4)

The loop shows both pushers moving at **12× speed**.
[Watch the 24-second demo](https://github.com/hele211/esp32-lnp-mixer/releases/download/demo-v2/lnp-mixer-demo.mp4)
to see the run from the first tap on the phone to the **Complete** screen. The video is silent and marks the
section shown at 4× speed. The phone shows an earlier version of the interface.

[Earlier demo with sound](https://github.com/hele211/esp32-lnp-mixer/releases/download/demo-v1/lnp-mixer-demo.mp4) (36 seconds).

> **Status: early.** Nothing has been printed from the part files in this repository yet: they are checked in CAD
> only. The firmware has software tests, but this version has not been through acceptance testing on the machine.
> For research and education only: not a medical device, and not for clinical or GMP use.

## What it does

- Two independent pumps, each pushing one syringe along a 200 mm ball-screw slide.
- A run takes a total volume, a combined flow rate and a ratio, and splits them between the two pumps.
- Hold-to-move buttons for positioning, one controlling browser at a time, and Stop from any connected device.
- A calibration factor for each pump and syringe, saved on the pump.
- No app and no cloud: the pump has its own Wi-Fi, and can also join yours.

## What you need

A Wemos D1 R32 (ESP32), a CNC Shield V3, two A4988 drivers, six jumper caps, two NEMA 17 motors, two 200 mm
ball-screw slides, one 12 V supply (it powers the ESP32 board and the motors) and a 3D printer. The
[build guide](docs/BUILD_GUIDE.md#1-parts) has the full list.

Before plugging in the drivers, [fit three jumper caps under each A4988](docs/BUILD_GUIDE.md#microstep-jumpers)
to select **1/16 stepping**. The diagram shows which pins to connect.

![CAD model of the whole pump](hardware/preview/assembly.png)

## Where to go

| | |
|---|---|
| [Flash the ESP32 first](docs/BUILD_GUIDE.md#2-flash-the-esp32-first) | do this when the board arrives, before anything is assembled |
| [Build guide](docs/BUILD_GUIDE.md) | parts, printing, assembly, wiring, first power-up, calibration |
| [Operating guide](docs/OPERATING.md) | the web page, what stops the pump, checks before real use |
| [Hardware](hardware/README.md) | STL and STEP files, a 3D viewer and the scripts that generate them |
| [Firmware](docs/FIRMWARE.md) | install, update over Wi-Fi, run the tests |
| [Protocol](docs/PROTOCOL.md) | talk to the pump from your own software |

## Safety

Read the [safety notes](docs/BUILD_GUIDE.md#safety-read-first) before powering anything. In short: there are no
endstops, the software Stop does not cut motor power, and the control page has no login.

## Licence

Share-alike: you can use, change and share all of it, and shared changes stay open.

| Part | Licence |
|---|---|
| Firmware and web page | GPL-3.0 |
| Hardware design files | CERN-OHL-S-2.0 |
| Guides, pictures and video | CC BY-SA 4.0 |

Details in [LICENSING.md](LICENSING.md).
