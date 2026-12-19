# Hardware

Printable parts and CAD for the pump. The boards sit in a box that slides into the top of the pump body.

![The whole pump](preview/assembly.png)

> **Checked in CAD only. Nothing has been printed from these files yet.** The clearances are estimates, so expect
> to adjust them after your first print.

To build one, follow the [build guide](../docs/BUILD_GUIDE.md): it has the parts list, the flashing steps, the
[print list](../docs/BUILD_GUIDE.md#3-print-the-parts), assembly and wiring. Before fitting the drivers, check
the [diagram of the three jumper pairs under each A4988](../docs/BUILD_GUIDE.md#microstep-jumpers).

**Four parts are printed: the pump body, the electronics box, the pusher (twice) and the chip holder.** The posts
that hold the ESP32 board are part of the box, and nothing else is printed. Six M3 screws with washers and nuts fix
the slides, through slots in the pump body's arms and the chip holder's walls
([how](../docs/BUILD_GUIDE.md#fixing-the-slides)).

![The four printed parts](preview/print_parts.png)

Open [viewer.html](viewer.html) in a browser to turn the model, pull it apart and click parts for their names.
It works without an internet connection.

| Folder | Contents |
|---|---|
| `print/` | STL files to slice: the four printed parts and nothing else |
| `cad/` | a STEP file for each printed part, stand-ins for the motors and slides, and `assembly.step` with everything in place |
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
the six slide screws with their washers and nuts (through the slots, into the groove, touching nothing else),
pusher travel past the chip holder, that every print file is a closed mesh sitting on the bed, and that each STL
and STEP file of a printed part describe the same shape.

The pusher and the chip holder were drawn elsewhere and start here as meshes (`source/inputs/`). Their STEP files
are the same shapes converted to solids, which is fine for assemblies but not an editable parametric design.

## Not verified

- **The ESP32 board's mounting holes.** No published drawing gives the D1 R32's holes in millimetres, so the posts
  (`HOLES` in `source/parts.py`) come from two sources. The two holes at the power-pin end are the Arduino Uno R3's,
  from Arduino's drawing, and the board's product photos agree with them to about 0.3 mm. The two holes at the USB
  end are **not** the Uno's (13.97 and 15.24 mm from the USB edge): on the photos they sit level with each other,
  about 14.75 mm from that edge, good to roughly 0.3 mm. The posts have not been tried against a real board. If you
  have the board, measure its four holes with calipers (from the USB end and from the edge with the power pins)
  and compare them before you print the box; if they differ, edit `HOLES` and run the three scripts above.
- **The power wiring.** One 12 V supply feeds the ESP32 board's round socket through the panel jack and switch, and
  one link wire from the board's VIN to the shield's motor-power terminal carries the motor power
  ([build guide](../docs/BUILD_GUIDE.md#power)). It has not been bench-tested in this form, and the box's two panel
  holes are the only part of it that is modelled.
- **The screws that fix the slides.** Six M3 x 8 screws with washers and nuts go through the slots in the pump
  body's arms and the chip holder's walls into the groove along the side of each slide
  ([build guide](../docs/BUILD_GUIDE.md#fixing-the-slides)). The groove (4.2 mm opening, 1.5 mm lip, 7.5 x 3.5 mm
  hollow) was measured on a CAD file of the slide, and nothing was tried on a real slide. In the model a
  3 mm screw has only 0.25 mm to spare in the chip holder's slots, because they sit 0.6 mm below the groove's
  centre. The nut positions along the groove are an assumption of the model, and how nuts get into the groove of a
  finished slide (an end plate may have to come off) is not checked.
- Fit of any printed part, the screw pilot size (2.8 mm for an M3 screw), the 0.3 mm clearance around the slides,
  cable plugs, and temperatures inside the box.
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
