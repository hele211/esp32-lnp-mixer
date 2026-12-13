# Licensing

Copyright 2026 hele211.

| What | Where | Licence | Full text |
|---|---|---|---|
| Firmware, web page, tests and build files | `src/`, `include/`, `data/`, `test/`, `tools/`, `.github/`, `platformio*.ini*` | GNU General Public License v3.0 (`GPL-3.0`) | [LICENSE](LICENSE) |
| Hardware design: CAD, print files and the scripts that generate them | `hardware/` | CERN Open Hardware Licence v2, Strongly Reciprocal (`CERN-OHL-S-2.0`) | [hardware/LICENSE](hardware/LICENSE) |
| Guides, pictures and video | `docs/`, the `README.md` files, `hardware/preview/`, the demo video in Releases | Creative Commons Attribution-ShareAlike 4.0 (`CC-BY-SA-4.0`) | [docs/LICENSE](docs/LICENSE) |

The firmware is built with libraries that PlatformIO downloads and that keep their own licences, among them
AccelStepper (GPL-3.0), ESPAsyncWebServer and AsyncTCP (LGPL-3.0) and ArduinoJson (MIT). The versions are listed in
`platformio.ini`.
