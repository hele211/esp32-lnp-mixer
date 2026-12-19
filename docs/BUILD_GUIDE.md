# Build guide

From a box of parts to a calibrated two-syringe pump. Nothing has been printed from these files yet, so treat
your build as the first one and test each stage before moving on.

**The order of work**

1. Order the parts ([section 1](#1-parts)).
2. **When the ESP32 board arrives, flash it first**, on its own, before anything else
   ([section 2](#2-flash-the-esp32-first)).
3. Print the four parts ([section 3](#3-print-the-parts)).
4. Put it together ([section 4](#4-assemble)) and wire it ([section 5](#5-wiring)).
5. First power-up ([section 6](#6-first-power-up-with-nothing-loaded)), calibrate ([section 7](#7-calibrate)) and
   run ([section 8](#8-run)).

## Safety: read first

- **There are no endstops and no homing.** The software travel limit is 190 mm either side of wherever you set
  zero. The slide only travels 200 mm, so the limit will not stop a carriage from hitting its end.
- **Assume the motors stay energised whenever 12 V is on.** The software Stop cancels movement, but it does not
  cut motor power. The 12 V switch is your real stop. Keep it within reach.
- **Never plug or unplug a motor or driver while 12 V is on.** It can destroy the driver.
- **One supply only, and no USB while it is on.** A single 12 V supply runs both the ESP32 board and the motors
  ([section 5](#power)). Never connect a second supply, and never connect the USB cable while 12 V is on.
- **Do every first test with no syringes, tubing or chip fitted.**
- **The control page has no login.** Anyone who joins the pump's Wi-Fi can stop it, and can take control when no
  one else has it. Set a strong Wi-Fi password and keep the pump off untrusted networks.
- **For research and education only.** This is not a medical device and is not for clinical or GMP use.

## 1. Parts

| Part | Quantity |
|---|---|
| Wemos D1 R32 (ESP32 board in Arduino Uno shape) | 1 |
| CNC Shield V3 | 1 |
| A4988 driver module with heatsink | 2 |
| NEMA 17 stepper motor (the CAD assumes 42.3 mm square, 40 mm long, 17HS4401 class) | 2 |
| Ball-screw slide, 200 mm travel, 16 mm screw with 4 mm lead (1604), NEMA 17 motor plate | 2 |
| Shaft coupler, 5 mm to 8 mm (check whether the slide includes one) | 2 |
| Panel DC jack for the supply's plug (8 mm hole) and panel switch rated 2 A or more at 12 V DC (12.5 mm hole) | 1 each |
| **One** regulated 12 V DC power supply, 1 A (12 W) or more. It powers the ESP32 board **and** both motors ([section 5](#power)) | 1 |
| Barrel plug with two wires, for the D1 R32's own round power socket (usually 5.5 x 2.1 mm, centre positive) | 1 |
| Hookup wire, about 15 cm, with a jumper pin on one end that fits the shield's header socket (half of a jumper lead will do): the link from the board's VIN to the shield's motor-power terminal | 1 |
| USB data cable, micro-USB on most D1 R32 boards (only for flashing, section 2) | 1 |
| M3 x 8 screws for the board | 3 |
| M4 x 12 countersunk screws for the pushers | 8 |
| M3 x 8 pan-head screws that fix the slides: 2 through the pump body's arms, 4 through the chip holder's side walls. Not longer: a 10 mm screw hits the bottom of the slide's groove | 6 |
| M3 washers for those screws (7 mm across) | 6 |
| M3 nuts for those screws (5.5 mm across the flats). They sit in the groove on the side of each slide | 6 |
| M3 screws for the motors (usually M3, four per motor) | 8 |
| [Two-pin microstep jumper caps](#microstep-jumpers) (usually supplied with the shield) | 6 (3 per A4988) |

Tools: a 3D printer, screwdrivers or hex keys, a small multimeter, hookup wire and a soldering iron for the jack
and switch, a ruler or calipers, and a balance that reads to 0.01 g for calibration.

**Syringes, tubing and the mixing chip are your choice.** The firmware knows BD plastic and Omnifix/HSW syringes
of 1, 3, 5, 10, 20, 30 and 60 mL. The printed parts have not been tried with any particular syringe, so check that
yours fit. The chip holder's slot takes a chip holder or chip 67 mm wide and 7.4 mm thick.

## 2. Flash the ESP32 first

Do this **as soon as the ESP32 board arrives**, before the shield, the drivers, the motors or any printing. With
the board on its own nothing can move, and all it needs is a USB cable. "Flashing" means loading the pump's
software into the board.

You flash the board once, now. The electronics box has no slot for a USB cable, so once the pump is built the
normal way to update it is over Wi-Fi ([how](FIRMWARE.md#update-over-wi-fi)); that is why step 4 below sets an
update password. If you ever do need the cable again, switch 12 V off, lift the box out of the pump body and plug
the cable into the board through the box's open side.

**You need:** the D1 R32 board by itself, with no shield, drivers, motors or 12 V supply connected; a USB data
cable; and a Windows, macOS or Linux computer with Python 3.

1. **Install PlatformIO Core**, the tool that builds the software and loads it onto the board. Type this in a
   terminal (on Windows, `py` instead of `python3`). This is the version the project's automatic checks use, on
   Python 3.11; if the install fails on a newer Python, install Python 3.11 and try again.

   ```bash
   python3 -m pip install platformio==6.2.0
   ```

   If you use VS Code, its PlatformIO extension does the same job.
2. **Download this repository.** On its GitHub page choose **Code**, then **Download ZIP**. Unzip it and open a
   terminal in the unzipped folder.
3. **Make your two settings files.** Git ignores both, so your passwords stay on your computer.

   ```bash
   cp include/wifi_secrets.example.h include/wifi_secrets.h
   ```

   ```bash
   cp platformio_override.example.ini platformio_override.ini
   ```

   On Windows, `copy` does the same, for example `copy include\wifi_secrets.example.h include\wifi_secrets.h`.
4. **Fill them in** with any text editor.
   - In `include/wifi_secrets.h`, set `WIFI_AP_SSID` (the name of the pump's own Wi-Fi) and `WIFI_AP_PASSWORD`
     (at least 8 characters; with a shorter one the pump uses the password `configure`). Replace the placeholder
     `CHANGE_ME_AP_PASSWORD` with your own: anyone who knows the password can stop or move the pump. Fill in
     `WIFI_STA_SSID` and `WIFI_STA_PASSWORD` only if the pump should also join your own network.
   - In `platformio_override.ini`, set `password` under `[ota]` to at least 12 characters of your own (not
     `admin`, and not starting with `CHANGE_ME`, which is how the placeholder starts). Without it, updates over
     Wi-Fi stay off.
5. **Plug the board into the computer** with the USB cable. If the computer shows no serial port, install the
   driver for the board's USB chip (usually CH340).
6. **Load the software.** There are two uploads, and you need both, in this order. The first run takes a few
   minutes because PlatformIO downloads its tools. Each upload ends with `SUCCESS`.

   ```bash
   pio run -e usb -t upload
   ```

   ```bash
   pio run -e usb -t uploadfs
   ```

   The first is the pump's program and the second is its web page. Always install the two together. If the
   terminal says `pio` is not found, type `python3 -m platformio` in its place.
7. **Check that it works.** Leave the USB cable in; it powers the board. On a phone or laptop, join the Wi-Fi
   network you named in `WIFI_AP_SSID`, enter the password and open `http://192.168.4.1` (type `http`, not
   `https`). The control page, titled *mRNA–LNP Mixer*, should open. Some phones drop a network that has no
   internet; choose to stay connected. To see the board's own start-up messages, run `pio device monitor -e usb`
   and press Ctrl+C to leave it.
8. **Unplug the USB cable.** The board is ready. Put it aside until section 4.

If something goes wrong, see the [troubleshooting table](#troubleshooting).

## 3. Print the parts

![The four printed parts, as they sit on the print bed](../hardware/preview/print_parts.png)

The pump has **four printed parts, five prints in all**. Every one comes as a print file (STL, for the slicer) in
[`hardware/print/`](../hardware/print) and a CAD file (STEP, for looking at or editing) in
[`hardware/cad/`](../hardware/cad). Nothing else is printed.

| Part | Files | Prints | How to print it | Size, mm (X × Y × Z) |
|---|---|---|---|---|
| **Pump body**: the frame that carries both slides and motors, and takes the box | [`pump_body.stl`](../hardware/print/pump_body.stl)<br>[`pump_body.step`](../hardware/cad/pump_body.step) | 1 | floor plate down (as exported) | 101 × 120 × 154 |
| **Electronics box**: holds the ESP32 board on four posts, with the CNC shield and drivers on top; slides into the top of the pump body | [`electronics_box_esp32.stl`](../hardware/print/electronics_box_esp32.stl)<br>[`electronics_box_esp32.step`](../hardware/cad/electronics_box_esp32.step) | 1 | lid down (as exported), supports from the build plate only | 120 × 83 × 59 |
| **Pusher**: one on each sliding table, pushes a syringe plunger | [`pusher.stl`](../hardware/print/pusher.stl)<br>[`pusher.step`](../hardware/cad/pusher.step) | **2** | base down (as exported) | 60 × 42 × 38 |
| **Chip holder**: at the far end, holds the mixing chip and stops the slides | [`chip_holder.stl`](../hardware/print/chip_holder.stl)<br>[`chip_holder.step`](../hardware/cad/chip_holder.step) | 1 | upright (as exported) | 103 × 106 × 110 |

The four posts that the ESP32 board is screwed to are part of the box print, so there is no separate board
holder to print. The pusher and the chip holder started as meshes, so their STEP files are the same shapes
converted to solids: fine for looking at and for assemblies, but not a parametric design to edit.

PLA works for the body, holder and pushers. For the electronics box, PETG copes better with the warmth of the
drivers. Layers of 0.2 mm, three perimeters and 20 to 30 % infill are a reasonable start. Nothing has been
printed from these files yet, so none of this is proven.

## 4. Assemble

![How it goes together](../hardware/preview/exploded.png)

The numbers match the picture. You can also turn the model and pull it apart in
[`hardware/viewer.html`](../hardware/viewer.html) (download it and open it in a browser).

1. **Pump body:** print it (section 3).
2. **Slides and motors:** fix each motor to its slide's motor plate, with the coupler between motor shaft and
   screw. Put an M3 nut into the groove on the **outer** side of each slide, the side that will face the arm's
   wall, and leave it loose. Lower each slide, motor end first into the main block, into one arm of the pump body.
   Fix it with one M3 x 8 screw and a washer through the slot in the arm's wall, into that nut
   ([how the screws go](#fixing-the-slides)).
3. **ESP32 board:** screw the flashed D1 R32 to the posts in the box with three M3 x 8. The screw heads sit on
   the ESP32 board. The post beside the SCL/SDA header stays free. This is the only board that is screwed down.

   ![The ESP32 is screwed down, and the shield only plugs on](../hardware/preview/board_mount.png)
4. **CNC shield:** plug the CNC shield onto the ESP32's sockets. It has no screws of its own. **Now do the wiring
   in section 5** (jumpers, power, drivers, motors), before the box goes in.
5. **Box:** plug the motor cables into the shield and slide the box into the pump body from the top.
6. **Pushers:** screw one to each sliding table with four M4 x 12 countersunk screws.
7. **Chip holder:** push it onto the far end until the slides touch its back wall, and fix it with four M3 x 8
   screws and washers: two through each side wall, into nuts in the slides' grooves
   ([how the screws go](#fixing-the-slides)).

### Fixing the slides

![A screw, washer and nut that fix a slide, cut open along the screw](../hardware/preview/slide_fix.png)

Six M3 screws hold the slides in place: one through each arm of the pump body (step 2) and two through each side
wall of the chip holder (step 7), with a solid bridge of wall between the chip holder's two slots. All six go the
same way: from outside through a slot in the printed wall (20 x 5 mm in the pump body, 20 x 4 mm in the chip
holder), across a gap of about 0.5 mm, through the 1.5 mm lip of the groove along the side of the slide, and into
an M3 nut that sits in the groove behind the lip. A washer goes under the head. The picture is cut open along the
screw and pulled apart so you can tell the parts apart; assembled, the nut sits right behind the screw.

- **The groove.** On each side of the slide's profile there is a groove: an opening 4.2 mm wide, then a hollow
  7.5 mm wide and 3.5 mm deep. The opening is narrower than the nut (5.5 mm across the flats), so the nut cannot
  go in from the side. It goes in from the end of the groove. If an end plate covers that end, as it does in the
  CAD model, take the plate off to load the nuts; if your slide came with nuts in the groove, use those.
- **Lining up.** You can see into the groove through the slot, and a small screwdriver through the slot should be
  able to push the nut along the groove until it sits behind the slot. In the CAD model the nuts are about 40 mm from the motor
  plate's outer face for the pump body and 261 mm and 314 mm for the chip holder.
- **Length.** M3 x 8 goes through the nut and stops about 1 mm short of the bottom of the groove (about 0.6 mm once
  tightening has drawn the wall up against the slide). A 10 mm screw would reach the bottom before the washer is
  tight.
- **Play.** The slots are 20 mm long, so a screw can sit anywhere along its slot: you can move the pump body or the
  chip holder a few millimetres along the slide before you tighten.
- **Tighten gently.** The printed wall is clamped between the washer and the slide.

None of this has been tried on a real slide: see [what is not verified](../hardware/README.md#not-verified).

## 5. Wiring

Keep 12 V off for all of this except the two checks in [Power](#power). USB goes in only for the current limit below.

![Inside the electronics box](../hardware/preview/electronics.png)

### Microstep jumpers

The firmware expects **1/16 stepping**. Fit **three jumper caps per driver**, six in total, before plugging in
the A4988 modules.

1. **Unplug both the 12 V supply and USB.** Look down at the CNC Shield V3 with the motor-power terminal at
   the bottom left.
2. Find the six pins marked **M0, M1, M2** between the two long socket strips under each driver
   ([Y and Z on this build](#drivers-and-motors)). Leave the separate jumpers beside the power terminal alone.
   If the markings differ from the [V3 layout on page 6](https://www.handsontec.com/dataspecs/module/A4988.pdf#page=6),
   check your shield's schematic first.
3. Fit **one cap per column**. Connect the top pin to the bottom pin under M0, repeat under M1 and M2, then
   do the same in the other socket. Leave the drivers out until after the [power check](#power).

![One A4988 socket viewed from above. Three separate vertical caps each connect the two pins under one label, M0, M1 or M2.](media/a4988-jumpers.svg)

Removable caps are easiest to check. If you already soldered a bridge across the same two pads, that pair
needs no cap. **Do not solder across a row or join all six pads together.**

The three caps set the A4988 inputs MS1, MS2 and MS3 high for
[1/16 stepping (Table 1)](https://www.allegromicro.com/~/media/Files/Datasheets/A4988-Datasheet.pdf#page=6).
With all three pairs open on a standard shield, the driver defaults to full steps and can move **16 times
farther than expected** for the same number of pulses.

### Power

One 12 V supply runs everything. It plugs into the panel jack and goes through the switch to the ESP32 board's own
round power socket. The board passes the power on to the CNC shield through one link wire, so the shield's
motor-power terminal gets no lead of its own from the supply.

![One 12 V supply for the board and both motors](../hardware/preview/power_wiring.png)

Do this with the drivers **not** fitted yet:

1. **Panel jack and switch.** Fit them in the two holes in the box's top flange. Wire the jack's centre contact
   through the switch to the centre pin of the barrel plug, and the jack's outer contact to the plug's sleeve.
   Solder or crimp the joints and insulate them.
2. **Check the polarity before the plug goes near the board.** Plug the supply into the jack and switch on. A
   multimeter must read the plug's centre pin as **+** against its sleeve. Switch off.
3. **Plug it into the D1 R32's round power socket**, the black barrel socket at the USB end of the board.
4. **Fit the link wire.** The board's 12 V comes out on its VIN pin, and the shield has a socket marked **VIN** on
   top (the last one in the power-side row, farthest from the USB end). Push the jumper pin into that socket and
   clamp the other end in the **+** screw terminal of the shield's motor-power terminal. Ground needs no wire: the
   stacked pins share it. With 12 V off, a multimeter must show continuity between the terminal's **−** screw and a
   **GND** socket, and none between its **+** screw and a GND socket.
5. **Measure.** Switch on and measure between the terminal's two screws: about 11 to 12 V (the board's input diode
   takes roughly half a volt). A reading of 0 V means the link wire is loose or on the wrong screw. Switch off.

Notes:

- Use a **regulated** 12 V supply (a switching adapter). An unregulated "12 V" adapter can read 15 V or more with
  nothing connected, and a seller's datasheet gives 5 to 12 V DC for the D1 R32's round power socket.
- On the standard CNC Shield V3 the motor-power terminal feeds only the drivers, and the shield's VIN socket is not
  connected to anything on the shield. That is why the link wire is needed. If a continuity test (12 V off) shows
  that your shield already joins its terminal to its VIN socket, leave the wire out.
- All the motor power now passes through the ESP32 board. Its schematic shows a diode of about 1 A rating between
  the round socket and VIN, so a 12 V, 1 A (12 W) supply is all this needs, and a bigger one does not raise that
  limit. Keep the driver current low (see below).
- The switch also cuts the ESP32 board, so the control page disconnects and the zeros are lost. Set them again after
  switching back on.
- **USB is for flashing and for the current limit below, with 12 V off.** The box has no slot for the cable. Never
  connect USB and 12 V at the same time, and never add a second supply to the shield's terminal.

This power arrangement has not been tested on a bench in this form. Measure as above before you trust it.

### Drivers and motors

| Shield socket | Pump | Label on the web page | STEP | DIR |
|---|---|---|---|---|
| **Y** | 1 | Lipid | GPIO 25 | GPIO 27 |
| **Z** | 2 | mRNA | GPIO 17 | GPIO 14 |

The X socket stays empty. (The constants in `src/main.cpp` are named `Z_STEP_PIN` and `X_STEP_PIN` for these two
pumps. Those are old names, not shield socket letters.)

- Fit the drivers only now, after the power check above, with 12 V off.
- Push each A4988 in so its **EN** pin sits at the **EN** label on the shield. A driver fitted backwards is
  usually destroyed.
- Plug the pump 1 motor into the connector beside the Y driver and the pump 2 motor into the one beside Z.

This socket table follows from the board's pin numbering. Confirm it in section 6 before fitting a syringe.

### Driver current limit

Set each A4988 before running a motor. With the box still outside the pump body, plug the USB cable into the ESP32
board through the box's open side (12 V stays off), and measure the voltage between the trimmer's metal screw and
GND:

`Vref = current limit × 8 × sense resistor`

For modules with 0.1 Ω sense resistors (marked `R100`) that is `Vref = 0.8 × current limit`. Read the resistor on
your module, because they differ. Start at about 0.5 A, never above the motor's rating, and raise it only if the
motor stalls. Because all the motor power passes through the ESP32 board's input (see [Power](#power)), keep it
below about 1 A per motor.

### The enable pin: an open issue

On a D1 R32, the shield's driver-enable line is GPIO 12, but the firmware drives GPIO 15. This has not been
tested on a bench. Assume software cannot release or disable the motors, and cut motor power with the switch.

## 6. First power-up, with nothing loaded

1. With 12 V off, turn each screw by hand until both carriages are near the middle of their travel.
2. Switch 12 V on. Join the pump's Wi-Fi from a phone or laptop and open `http://192.168.4.1`. Some phones drop a
   network that has no internet; choose to stay connected.
3. Tap **Take control**.
4. On **Position**, choose **Lipid** and tap **Set zero**. Do the same for **mRNA**. Nothing moves until a pump
   has a zero.
5. Choose **Lipid** and hold **Advance** for a moment. The pump 1 pusher must move **towards the chip holder**.
   - If the other pusher moves, the sockets are swapped.
   - If it moves away from the chip holder, switch 12 V off and turn that motor's plug round.
6. Repeat step 5 for **mRNA**.
7. **Check the distance.** Note the position on the page, hold **Advance** for a few seconds, release, and measure
   how far the pusher really moved. Check both pumps. If either moves 2, 4, 8 or 16 times as far as shown,
   disconnect 12 V and USB and check the [microstep jumpers](#microstep-jumpers) before continuing.
8. **Check the stops.** While holding a jog button: release it, then on another try lock the phone, then close the
   page. Movement must stop each time. Confirm the 12 V switch stops everything.

## 7. Calibrate

The factor starts at 1.0, which is pure geometry. Calibrate each pump with each syringe you use, with the tubing
and chip you will really use, and with water.

1. On **Setup**, choose the syringe make and volume for the pump.
2. Fill the syringe, fit it, and prime the line so there is no air. On **Position**, set zero on **both** pumps (the
   page will not start a run without both).
3. On **Run**, give the other pump a ratio of **0**. Enter a total volume (about half the syringe is a good
   start) and your usual flow rate.
4. Weigh an empty collection tube, run into it, and weigh it again. 1 g of water is about 1.00 mL.
5. Work out the new factor:

   `new factor = old factor × requested volume / measured volume`

6. On **Position**, select that pump again (the calibration box applies to the selected pump). On **Setup**, open
   **Calibration factor**, type the new value (0.5 to 2.0) and tap **Save**.
7. Run again and weigh. Repeat until the result is within the tolerance you need, then confirm it over several
   fresh runs.

The pump stores the factor for that pump and syringe and keeps it after a restart. A correction of more than a few
percent usually means something is wrong (a jumper, a slipping coupler, a different syringe); find that first.

## 8. Run

1. Load the syringes, connect the chip and prime the lines.
2. On **Position**, set zero on both pumps. **Start run** needs both, even if one has a ratio of 0. Zeros are lost
   when the pump restarts.
3. On **Setup**, check the syringe for both pumps.
4. On **Run**, enter the total volume, the combined flow rate and the two ratios, then tap **Start run**.
5. Keep the page open and in view until the run ends; hiding it, locking the phone or closing it stops the pump.
   Watch the whole run with the switch within reach.

The pump refuses to start if a volume is more than the syringe holds, if the flow is faster than the motors can go
(6400 steps per second, which is 8 mm of plunger travel per second), or if a move is smaller than one step.

See the [operating guide](OPERATING.md) for how control, stopping and messages work.

## Troubleshooting

| What you see | What to check |
|---|---|
| No serial port, or the upload cannot connect | Use a data USB cable (some only charge), try another port, install the CH340 driver |
| `pio` is not found | Type `python3 -m platformio` in its place |
| Page does not load | Join the pump's Wi-Fi, type `http://` not `https://`, and run `uploadfs` |
| "This page and the pump firmware do not match" | Upload the firmware and the web page again, both |
| Motor hums or stalls | Current limit, motor wire pairs, flow too fast for the load |
| The page works but neither motor moves | The link wire is missing or on the wrong screw: the motor-power terminal should read about 11 to 12 V ([Power](#power)) |
| The board restarts when the motors move | Supply too weak (it needs 12 V and 1 A), a loose power lead, or the driver current set too high |
| A slide screw will not tighten | It is too long and has reached the bottom of the groove: use M3 x 8 |
| A slide screw will not go through the slot and the groove | In the CAD the chip holder's slots sit about 0.6 mm below the groove's centre, so a 3 mm screw has only 0.25 mm to spare. File the top edge of the slot by half a millimetre |
| Moves the wrong distance | Check the [three jumper pairs under each A4988](#microstep-jumpers) |
| Moves the wrong way | Turn that motor's plug round, with 12 V off |
| Steps are missed or erratic | Current limit and wiring first. The ESP32's 3.3 V signals are also slightly below the A4988's guaranteed "high" level when its logic runs from 5 V |
| **Start run** is greyed out | The line under the button says why |
| Web files fail to mount | `pio run -e usb -t erase`, then upload both again |

## Making it your own

- **Another syringe:** add its name and inner diameter to the **end** of `kSyringes` in `src/main.cpp` (saved
  calibrations are tied to the position in that list), to `SYRINGES` in `data/script.js` and to the menus in
  `data/index.html`. Upload both again.
- **Other mechanics:** the CAD dimensions are in [`hardware/source/parts.py`](../hardware/source/parts.py). The
  screw lead, motor steps and microstepping are at the top of `src/main.cpp`.
- **Your own software:** the pump speaks a small [WebSocket protocol](PROTOCOL.md).
