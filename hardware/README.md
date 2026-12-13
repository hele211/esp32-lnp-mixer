# Hardware

Printable parts and CAD for the pump. The boards sit in a box that slides into the top of the pump body.

![The whole pump](preview/assembly.png)

> **Checked in CAD only. Nothing has been printed from these files yet.** Print the three test pieces first.

To build one, follow the [build guide](../docs/BUILD_GUIDE.md): it has the parts list, print settings, assembly and
wiring.

Open [viewer.html](viewer.html) in a browser to turn the model, pull it apart and click parts for their names.
It works without an internet connection.

| Folder | Contents |
|---|---|
| `print/` | STL files to slice |
| `cad/` | STEP files, including `assembly.step` with everything in place |
| `preview/` | pictures used in the guides |
| `source/` | generator, checks and renderer; `source/inputs/` holds the box shell, chip holder and pusher meshes it starts from |

## Change the design

Dimensions are at the top of `source/parts.py`. Run from the repository root (Python 3.9 or newer):

```bash
pip install -r hardware/source/requirements.txt
```

```bash
python3 hardware/source/build.py && python3 hardware/source/verify.py && python3 hardware/source/render.py
```

`verify.py` checks the exported files: clearances to the pump body, motors and slides, post positions, holes, slots,
pusher travel past the chip holder, and that every print file is a closed mesh sitting on the bed.

## Not verified

- Fit of any printed part, the screw pilot size, cable plugs, and temperatures inside the box.
- The board, shield, drivers, motors and slides in the CAD are simplified stand-ins. Couplers, motor screws and nuts
  are not modelled, so check that they fit your parts.
- The pump body is rebuilt from the original design without its 0.5 mm edge rounds.

## Licence

```
Copyright 2026 hele211
SPDX-License-Identifier: CERN-OHL-S-2.0

This source describes Open Hardware and is licensed under the CERN-OHL-S v2.
You may redistribute and modify this source and make products using it under
the terms of the CERN-OHL-S v2 (https://cern.ch/cern-ohl).
This source is distributed WITHOUT ANY EXPRESS OR IMPLIED WARRANTY,
INCLUDING OF MERCHANTABILITY, SATISFACTORY QUALITY AND FITNESS FOR A
PARTICULAR PURPOSE. Please see the CERN-OHL-S v2 for applicable conditions.
Source location: https://github.com/hele211/esp32-lnp-mixer
```

Full text: [LICENSE](LICENSE).
