# LowRider AM32 calibration build

- Upstream repository: `am32-firmware/AM32`
- Upstream tag: `v2.21`
- Upstream commit: `6b3ef3d15228e8d70244bd6e3bd87c7eac939d6f`
- Target: `AT32DEV_F421`
- Expected artifact: `AM32_AT32DEV_F421_2.21.hex`
- LowRider repository: `https://github.com/dung-adumbs/AM32`
- Calibration branch: `lowrider-calibration-v2.21`
- Calibration commit: `581d2c75ffac65554884385af927f037b10414da`
- GitHub Actions run: `https://github.com/dung-adumbs/AM32/actions/runs/46336545872`

## Custom target constants

| Constant | Stock | Custom | Evidence |
|---|---:|---:|---|
| `TARGET_VOLTAGE_DIVIDER` | 110 | 175 proposed | v2 firmware: 24.00 V measured / 22.13 V telemetry; `161 × 24.00 / 22.13 = 174.61` |
| `CURRENT_OFFSET` | 0 mV | 19 mV | 0.96 A telemetry at zero current |
| `MILLIVOLT_PER_AMP` | 20 | 249 | 2.90 A measured / 37.0 A telemetry, zero-offset corrected |

The voltage value `175` is the pending second-pass correction and is not in the
currently flashed v2 artifact. The current constants are a first-pass
calibration based on one loaded point
plus the zero-current reading. Verify at several loads before relying on current
limiting or protection. The voltage constant should also be checked at two or
more supply voltages.

No motor-control, PWM-input, timing, RPM, temperature, protection, or EEPROM
layout code is intentionally changed.

## Build artifacts

| Build | File | SHA-256 |
|---|---|---|
| Local pinned-toolchain build | `AM32_AT32DEV_F421_2.21-LowRider-calibration-v2.hex` | `D54F7E90CEB08E41814C745BC217084225838F311FB2A0F5A96B8A9517054A7C` |
| GitHub Actions Ubuntu build | `github-run-46336545872-ubuntu/AM32_AT32DEV_F421_2.21.hex` | `8A4FDBC47B4EDF6CC4F64E25A204A27FD18B2EB33D3A596B09E07307E4F8528B` |

The GitHub Ubuntu job completed successfully and independently compiled the
same commit. Its HEX is not byte-identical to the local build because the two
build environments do not use an identical compiler/toolchain provenance. Use
the GitHub-built HEX as the preferred candidate for the first controlled flash.

Do not use either file named `LowRider-calibration-v1`; those files were built
before the calibration definitions were corrected to the `AT32DEV_F421` target.
