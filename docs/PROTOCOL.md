# WebSocket protocol 2

The page and the firmware exchange JSON over `ws://<pump address>/ws`. Commands are limited to 512 bytes.

## Commands

Every command carries `type`, `protocol: 2` and a `commandId` that goes up with each message.

| `type` | Also needs | Other fields |
|---|---|---|
| `get_state` | nothing | |
| `stop_all` | nothing | stops everything and frees control |
| `claim_control` | `bootId` | granted only if control is free or already yours |
| `release_control` | `bootId`, `lease` | |
| `heartbeat` | `bootId`, `lease` | keeps control |
| `set_zero` | `bootId`, `lease` | `pump` (1 or 2) |
| `manual_jog` | `bootId`, `lease` | `pump`, `direction` (`forward` or `back`), `speed` (1600 or 3200 steps/s). Its `commandId` becomes the `jogId` |
| `manual_keepalive` | `bootId`, `lease` | `pump`, `jogId`. Send every 100 ms while the button is held |
| `manual_stop` | `bootId`, `lease` | `pump`, `jogId` |
| `set_calibration` | `bootId`, `lease` | `pump`, `syringe`, `factor` (0.5 to 2.0). Only while idle |
| `dual_infuse` | `bootId`, `lease` | `syringe1`, `syringe2`, `totalVolume` (mL), `flowRate` (mL/min), `ratio1`, `ratio2` (whole numbers 0 to 100) |

`syringe` IDs look like `BD_10mL` or `Omnifix_5mL`; the list is `kSyringes` in `src/main.cpp`.

## State

The pump sends `type: "state"` when a page connects, after each command, and every 250 ms while moving (1000 ms
when idle). It includes:

- `protocol`, `bootId`, `stateVersion`
- `clientId` (this page), `controllerId` (0 when control is free), `lease` (non-zero only for the controller)
- `status`: `stopped`, `jogging`, `dual_infusing` or `complete`
- `zeroed1`, `zeroed2`, `position1`, `position2` (steps), `manualJogActive1`, `manualJogActive2`, `jogId1`, `jogId2`
- `stepsPerMM`, `travelMin1`, `travelMax1`, `travelMin2`, `travelMax2`, `jogTimeoutMs`, `controllerTimeoutMs`
- `motorLocked`
- for the current or last run: `syringe1`, `syringe2`, `totalVolume`, `flowRate`, `ratio1`, `ratio2`,
  `runDurationMs`, `runElapsedMs`, `runTimingEstimated`
- `calibrations1`, `calibrations2`: factor for each syringe ID
- `stopReason`, when there is one

Replies to a command also carry `commandId`, `accepted` and, when refused, `error`. A refused command does not
stop a run that is already going.

## Rules

- A held jog expires 500 ms after its last keepalive; control expires 2000 ms after the last message from the
  controller. Losing control stops any movement.
- Flows the motors cannot reach are refused, never silently reduced.
- Nothing is replayed after a reconnect.

If you change a message, change `src/main.cpp`, `data/script.js`, `tools/test_ui.py` and this page together. For a
change that breaks old pages, raise `kProtocolVersion` in `include/control_safety.h` and `PROTOCOL` in
`data/script.js`.
