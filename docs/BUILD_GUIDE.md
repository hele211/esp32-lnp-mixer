# Build guide

From a box of parts to a calibrated two-syringe pump. Nothing has been printed from these files yet, so treat
your build as the first one and test each stage before moving on.

## Safety: read first

- **There are no endstops and no homing.** The software travel limit is 190 mm either side of wherever you set
  zero. The slide only travels 200 mm, so the limit will not stop a carriage from hitting its end.
- **Assume the motors stay energised whenever 12 V is on.** The software Stop cancels movement, but it does not
  cut motor power. The 12 V switch is your real stop. Keep it within reach.
- **Never plug or unplug a motor or driver while 12 V is on.** It can destroy the driver.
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
| Panel DC jack (8 mm hole) and panel switch (12.5 mm hole) | 1 each |
| 12 V power supply for the motors | 1 |
| USB data cable for the board (micro-USB on most D1 R32 boards) | 1 |
| M3 x 8 screws for the board | 3 |
| M4 x 12 countersunk screws for the pushers | 8 |
| M3 screws with nuts that fit the slide profile's groove (2 for the body, 4 for the chip holder) | 6 |
| M3 screws for the motors (usually M3, four per motor) | 8 |
| Microstep jumpers (usually supplied with the shield) | 6 |

Tools: a 3D printer, screwdrivers or hex keys, a small multimeter, hookup wire and a soldering iron for the jack
and switch, a ruler or calipers, and a balance that reads to 0.01 g for calibration.

**Syringes, tubing and the mixing chip are your choice.** The firmware knows BD plastic and Omnifix/HSW syringes
of 1, 3, 5, 10, 20, 30 and 60 mL. The printed parts have not been tried with any particular syringe, so check that
yours fit. The chip holder's slot takes a chip holder or chip 67 mm wide and 7.4 mm thick.

## 2. Print the parts

Files are in [`hardware/print/`](../hardware/print).

### Test pieces first

![Test pieces](../hardware/preview/test_prints.png)

| File | What to do | The design uses |
|---|---|---|
| `test_board_holes.stl` | Lay the D1 R32 on it. All four holes must line up. | the board's holes |
| `test_screw_pilot.stl` | Drive an M3 screw into each post (1 to 5 nubs = 2.6 to 3.0 mm pilot). | 2.8 mm (3 nubs) |
| `test_slide_fit.stl` | Push each collar into a printed pump body (1 to 4 nubs = 0.25, 0.30, 0.40, 0.50 mm per side). | 0.30 mm (2 nubs) |

If another size fits better, change `PILOT_R` or `SLEEVE_CLEARANCE` in `hardware/source/parts.py` and
[rebuild](../hardware/README.md#change-the-design).

### Main parts

| File | Copies | How |
|---|---|---|
| `pump_body.stl` | 1 | floor plate down (as exported) |
| `electronics_box_esp32.stl` | 1 | lid down (as exported), supports from the build plate only |
| `pusher_print_two.stl` | 2 | base down (as exported) |
| `chip_holder.stl` | 1 | upright (as exported) |

PLA works for the body, holder and pushers. For the electronics box, PETG copes better with the warmth of the
drivers.

## 3. Assemble

![How it goes together](../hardware/preview/exploded.png)

The numbers match the picture. You can also turn the model and pull it apart in
[`hardware/viewer.html`](../hardware/viewer.html) (download it and open it in a browser).

1. **Pump body:** print it (section 2).
2. **Slides and motors:** fix each motor to its slide's motor plate, with the coupler between motor shaft and
   screw. Lower each slide, motor end first into the main block, into one arm of the pump body. One M3 screw
   through the arm's outer side slot into the profile groove holds it.
3. **Board stack:** screw the D1 R32 to the posts in the box with three M3 x 8. The post beside the SCL/SDA header
   stays free. Plug the CNC shield on. **Now do the wiring in section 4**, before the box goes in.
4. **Box:** plug the motor cables into the shield and slide the box into the pump body from the top.
5. **Pushers:** screw one to each sliding table with four M4 x 12 countersunk screws.
6. **Chip holder:** push it onto the far end until the slides touch its back wall, and fix it with four M3 screws.

## 4. Wiring

Do all of this with 12 V and USB unplugged.

![Inside the electronics box](../hardware/preview/electronics.png)

### Microstep jumpers

Fit **all three** jumpers under both driver sockets before the drivers go in. That gives 1/16 microstepping, which
the firmware's dose calculation assumes. A missing jumper makes the pump move several times too far.

### Drivers and motors

| Shield socket | Pump | Label on the web page | STEP | DIR |
|---|---|---|---|---|
| **Y** | 1 | Lipid | GPIO 25 | GPIO 27 |
| **Z** | 2 | mRNA | GPIO 17 | GPIO 14 |

The X socket stays empty. (The constants in `src/main.cpp` are named `Z_STEP_PIN` and `X_STEP_PIN` for these two
pumps. Those are old names, not shield socket letters.)

- Push each A4988 in so its **EN** pin sits at the **EN** label on the shield. A driver fitted backwards is
  usually destroyed.
- Plug the pump 1 motor into the connector beside the Y driver and the pump 2 motor into the one beside Z.

This socket table follows from the board's pin numbering. Confirm it in section 6 before fitting a syringe.

### Power

- **Motors:** 12 V supply → panel DC jack → panel switch → the shield's motor-power terminal. Check + and − with a
  multimeter before you switch on for the first time.
- **Board:** USB. The box has a slot for the cable.

### Driver current limit

Set each A4988 before running a motor. With USB power on and 12 V off, measure the voltage between the trimmer's
metal screw and GND:

`Vref = current limit × 8 × sense resistor`

For modules with 0.1 Ω sense resistors (marked `R100`) that is `Vref = 0.8 × current limit`. Read the resistor on
your module, because they differ. Start at about 1 A or lower, never above the motor's rating, and raise it only if
the motor stalls.

### The enable pin: an open issue

On a D1 R32, the shield's driver-enable line is GPIO 12, but the firmware drives GPIO 15. This has not been
tested on a bench. Assume software cannot release or disable the motors, and cut motor power with the switch.

## 5. Install the firmware

Leave 12 V **off**: motors can twitch when the board resets.

1. Install [PlatformIO Core](https://docs.platformio.org/en/latest/core/installation/index.html)
   (`python3 -m pip install platformio==6.2.0`) or the PlatformIO extension for VS Code. If your computer shows no
   serial port when the board is plugged in, install the driver for its USB chip (usually CH340).
2. Download this repository and open a terminal in its folder.
3. Create your two local settings files. Git ignores both, so your passwords stay on your computer.

   ```bash
   cp include/wifi_secrets.example.h include/wifi_secrets.h
   ```

   ```bash
   cp platformio_override.example.ini platformio_override.ini
   ```

4. In `include/wifi_secrets.h`, set `WIFI_AP_SSID` (the pump's Wi-Fi name) and `WIFI_AP_PASSWORD` (at least 8
   characters; with a shorter one the pump uses the password `configure`). Fill in `WIFI_STA_SSID` and
   `WIFI_STA_PASSWORD` only if the pump should also join your own network.
5. In `platformio_override.ini`, set an OTA password of at least 12 characters if you want updates over Wi-Fi.
6. Plug in USB and upload **both** the firmware and the web page. Always install the two together.

   ```bash
   pio run -e usb -t upload
   ```

   ```bash
   pio run -e usb -t uploadfs
   ```

7. Watch the pump start and note its addresses:

   ```bash
   pio device monitor -e usb
   ```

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
   how far the pusher really moved. The two should agree. If the real distance is 2, 4, 8 or 16 times larger, a
   microstep jumper is missing.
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
| No serial port | Use a data USB cable; install the CH340 driver |
| Page does not load | Join the pump's Wi-Fi, type `http://` not `https://`, and run `uploadfs` |
| "This page and the pump firmware do not match" | Upload the firmware and the web page again, both |
| Motor hums or stalls | Current limit, motor wire pairs, flow too fast for the load |
| Moves the wrong distance | Microstep jumpers |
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
