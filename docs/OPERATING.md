# Operating guide

The pump serves its own control page. Join its Wi-Fi and open `http://192.168.4.1`, or use the address it shows on
the serial monitor if you connected it to your own network.

## The page

- **Status strip** (on every tab): who has control, what the pump is doing and what to do next.
- **Position:** choose a pump, set its zero, and move it by holding a button.
- **Setup:** the syringe for each pump, and its calibration factor.
- **Run:** total volume, combined flow rate and the ratio between the pumps.
- **Stop all motion:** always at the bottom.

## Control

- One browser controls the pump at a time. Tap **Take control**. Others can watch and can press **Stop**, but
  cannot move, zero or calibrate.
- Nothing is taken over automatically. After a Stop, a lost connection or a restart, take control again.

## Zero

A pump must have a zero before it can move. Zero is only a reference point in software: it does not find the end of
the slide, and it is lost when the pump restarts. Check by eye that the carriage has room before you move it.

The position shown is worked out from the steps sent to the motor. Nothing measures where the carriage really is,
so missed steps or moving the screw by hand go unnoticed.

## What stops the pump

- releasing a movement button;
- **Stop all motion**;
- hiding the page, locking the phone, or closing the page;
- losing the connection;
- the start of a firmware update over Wi-Fi.

Nothing starts again by itself. The pump gives up on a held button after 500 ms without contact, and on the
controlling page after 2000 ms. These are software settings, not measured stopping distances, and none of this is
a substitute for the 12 V switch.

## Runs

The total volume and flow rate are split between the two pumps by their ratio. A ratio of 0 leaves that pump
still. Progress and time are the pump's estimate: acceleration makes short runs take longer than shown.

If a message says a command was rejected, check what the pump reports it is doing before you assume a run has
stopped. When in doubt, use the switch.

## Before you rely on it

Do these on your own machine, unloaded where possible, and write down the results with the firmware version:

- [ ] Each pump moves the right way, and the right one moves.
- [ ] Measured travel agrees with the display for both pumps. If it differs, check the
      [microstep jumpers](BUILD_GUIDE.md#microstep-jumpers) before calibration.
- [ ] You know where each carriage must not go, and nothing lets it get there unwatched.
- [ ] The 12 V switch makes the machine safe, whatever the software is doing.
- [ ] Movement stops as you expect when you release a button, drop Wi-Fi, close or reload the page, lock the phone
      and restart the pump.
- [ ] A second browser cannot start or re-zero a pump someone else controls.
- [ ] Wi-Fi stays connected while the motors run.
- [ ] Volume, ratio and time are within your tolerance at your lowest, usual and highest settings, for every
      syringe, including repeated starts and stops.
- [ ] Calibration factors survive a restart.
