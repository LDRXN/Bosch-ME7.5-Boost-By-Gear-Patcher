# 🚗 Bosch ME7.5 – Boost by Gear Patcher

**Automatic Boost by Gear implementation for Bosch ME7.5 1.8T (1MB) ECU firmware.**

An open-source command-line utility that automatically implements gear-dependent engine load limitation using independent **LDRXN maps for each gear**.

Designed for vehicles equipped with **5-speed or 6-speed manual transmissions**, allowing individual engine load calibration for every gear while preserving the original Bosch ECU protection mechanisms.

The original BIN file is **never overwritten**.

Available for **Linux and Windows**.

---

# ✨ Features

* ✅ Automatic ECU identification using **ME7Check**
* ✅ Automatic ECU definition generation using **ME7Info**
* ✅ Automatic **LDRXN** detection
* ✅ Automatic **LDRXNZK** detection
* ✅ Automatic RPM axis detection
* ✅ Automatic RAM variable detection
* ✅ Manual map address entry if automatic detection fails
* ✅ Supports 5-speed manual transmissions
* ✅ Supports 6-speed manual transmissions
* ✅ Independent LDRXN map for each gear
* ✅ Independent RPM axis for each gear
* ✅ Original LDRXN and LDRXNZK maps preserved
* ✅ Automatic OEM fallback when the current gear is not recognized
* ✅ Original Bosch knock protection logic preserved
* ✅ Automatic ASM code injection
* ✅ No additional RAM variables required
* ✅ No hardcoded ECU-specific map addresses
* ✅ Automatic **TunerPro XDF** generation
* ✅ Automatic checksum correction using **ME7Sum**
* ✅ Final checksum verification using **ME7Check**
* ✅ Detailed FLASH modification audit
* ✅ Detailed TXT, CSV and JSON reports
* ✅ Modern RGB-colored terminal interface
* ✅ Linux and Windows support
* ✅ Original BIN file is never overwritten

---

# ⚙️ How Does It Work?

The patcher automatically locates the original **LDRXN** and **LDRXNZK** maps and creates independent copies of LDRXN, including their RPM axes.

Depending on the selected transmission configuration, the following maps are created:

## 5-Speed Manual

* LDRXN_GEAR1
* LDRXN_GEAR2
* LDRXN_GEAR3
* LDRXN_GEAR4
* LDRXN_GEAR5

## 6-Speed Manual

* LDRXN_GEAR1
* LDRXN_GEAR2
* LDRXN_GEAR3
* LDRXN_GEAR4
* LDRXN_GEAR5
* LDRXN_GEAR6

The current gear is identified using the original Bosch **gangi** RAM variable.

When a valid gear is recognized, the ECU calculates the engine load limit using the corresponding gear-specific map and the original OEM load limit.

```text
Final Load Limit = MIN(OEM Load Limit, Gear Load Limit)
```

The original LDRXN remains the primary load limit.

If the current gear cannot be recognized, the ECU automatically falls back to its original load limitation strategy.

The original LDRXNZK selection logic is preserved and is not bypassed.

---

# 📊 Example Calibration

Example engine load limits at 4000 RPM:

| Map | Engine Load |
|---|---:|
| OEM LDRXN | 200% |
| LDRXN_GEAR1 | 100% |
| LDRXN_GEAR2 | 130% |
| LDRXN_GEAR3 | 160% |
| LDRXN_GEAR4 | 180% |
| LDRXN_GEAR5 | 200% |
| LDRXN_GEAR6 | 200% |

This allows the tuner to reduce engine load in lower gears while allowing higher gears to utilize the full load permitted by the original calibration.

This feature is particularly useful for **front-wheel-drive vehicles**, where excessive torque in lower gears can result in wheelspin and traction problems.

**Please note:** LDRXN represents an engine load limitation map, not a direct boost pressure target.

---

# 📦 Usage

## 🐧 Linux

```bash
python3 Boost_By_Gear_ME7_V0_9.py dump.bin
```

## 🪟 Windows

```cmd
python Boost_By_Gear_ME7_V0_9_Windows.py dump.bin
```

After automatic ECU identification and map detection, the program will ask you to select the transmission configuration:

```text
TRANSMISSION CONFIGURATION

1. Manual 5 gears
2. Manual 6 gears

Select [1/2]:
```

The patcher will automatically complete the modification process, generate the TunerPro XDF definition, correct the checksums and verify the resulting firmware.

---

# 🔍 Manual Map Address Entry

If automatic map detection fails, the patcher will automatically request the addresses of the following maps:

* **LDRXN**
* **LDRXNZK**

By default, enter the address of the map data, not the RPM axis or map header.

The RPM axis and map header addresses are calculated automatically.

## Supported Address Formats

| Format | Example |
|---|---|
| Hexadecimal | `0x01EAD2` |
| Hexadecimal without prefix | `01EAD2` |
| Hexadecimal without leading zeros | `1EAD2` |
| Lowercase hexadecimal | `1ead2` |
| Hexadecimal suffix | `1EAD2h` |
| Dollar prefix | `$1EAD2` |
| Decimal | `dec:125650` |
| Decimal prefix | `0d125650` |
| CPU FLASH address | `0x81EAD2` |
| RPM axis address | `axis:0x01EAB2` |
| Map header address | `header:0x01EAB0` |

Addresses entered without a prefix are interpreted as hexadecimal.

All manually entered addresses are validated against the firmware structure and supported original Bosch ASM code patterns.

Manual address entry does not bypass the patcher's validation mechanisms.

## Optional Command-Line Arguments

Linux:

```bash
python3 Boost_By_Gear_ME7_V0_9.py dump.bin --addr-ldrxn 0x01EAD2 --addr-ldrxnzk 0x01EB14
```

Windows:

```cmd
python Boost_By_Gear_ME7_V0_9_Windows.py dump.bin --addr-ldrxn 0x01EAD2 --addr-ldrxnzk 0x01EB14
```

The addresses above are examples from firmware **06A906032DR 0002**.

Always use addresses matching your own firmware.

---

# 🖥️ Example

```text
╔══════════════════════════════════════════════════════════════════════╗
║                        LDRXN | BOOST BY GEAR                         ║
║                 ME7.5 1MB • MANUAL ONLY • 0.9-BENCH                  ║
╚══════════════════════════════════════════════════════════════════════╝

ECU IDENTIFICATION — ME7CHECK
────────────────────────────────────────────────────────────────────────
Bootrom Version    05.12
EPK                40/1/ME7.5/3/4013.00//24b/Dst02o/180700//
HWNumber           0261206887
SWNumber           1037360128
PartNumber         06A906032DR
SWVersion          0002
Engine ID          1.8L R4/5VT
Hardware ID        HW_MAN004

[ OK ] ME7Check: No errors found. File is OK.

ME7INFO — ECU DEFINITION
────────────────────────────────────────────────────────────────────────
[ OK ] ECU definition generated
[ OK ] ECU definition identity verified

RAM VARIABLES
────────────────────────────────────────────────────────────────────────
gangi              0x380997 (BYTE)
nmot_w             0x00F89C (WORD)

DETECTED MAPS — OEM
────────────────────────────────────────────────────────────────────────
LDRXN              0x01EAD2
LDRXN AXIS         0x01EAB2

LDRXNZK            0x01EB14
LDRXNZK AXIS       0x01EAF4

TRANSMISSION CONFIGURATION
────────────────────────────────────────────────────────────────────────
1. Manual 5 gears
2. Manual 6 gears

Select [1/2]: 2

GEAR MAPS
────────────────────────────────────────────────────────────────────────
[ OK ] LDRXN_GEAR1
[ OK ] LDRXN_GEAR2
[ OK ] LDRXN_GEAR3
[ OK ] LDRXN_GEAR4
[ OK ] LDRXN_GEAR5
[ OK ] LDRXN_GEAR6

ASM INJECTION
────────────────────────────────────────────────────────────────────────
[ OK ] Gear selector generated
[ OK ] OEM fallback implemented
[ OK ] Original maps preserved

CHECKSUM CORRECTION
────────────────────────────────────────────────────────────────────────
[ OK ] ME7Sum checksum correction
[ OK ] Final ME7Check verification

OUTPUT
────────────────────────────────────────────────────────────────────────
[ OK ] Modified BIN generated
[ OK ] TunerPro XDF generated
[ OK ] Detailed reports generated
```

Illustrative console output. Actual addresses and ECU information depend on the input firmware.

The application uses a modern **24-bit RGB color scheme** with cyan headings, green success messages, yellow warnings and red errors.

---

# 📁 Output

The original BIN file is **never modified**.

Example output for a 6-speed manual transmission:

```text
dump.ecu

dump_BBG_6G_BENCH.bin
dump_BBG_6G_BENCH_CSOK.bin

dump_BBG_6G_BENCH.xdf

dump_BBG_6G_BENCH.csv
dump_BBG_6G_BENCH.json
dump_BBG_6G_BENCH.txt
```

| File | Description |
|---|---|
| `.ecu` | Automatically generated ECU definition |
| `BENCH.bin` | Modified firmware before checksum correction |
| `BENCH_CSOK.bin` | Checksum-corrected and verified firmware |
| `.xdf` | TunerPro map definition |
| `.csv` | Map addresses and calibration information |
| `.json` | Detailed technical modification report |
| `.txt` | Human-readable operation report |

The generated XDF includes the original LDRXN and LDRXNZK maps together with all newly created gear-specific maps and their individual RPM axes.

---

# 📂 Directory Structure

```text
Bosch-ME7.5-Boost-By-Gear-Patcher/
│
├── Boost_By_Gear_ME7_V0_9.py
├── Boost_By_Gear_ME7_V0_9_Windows.py
│
├── ME7Check.exe
├── ME7Info.exe
├── me7sum.exe
│
├── defs/
├── ecus/
│
├── README.md
└── LICENSE
```

The `defs` directory contains the definitions required by the ECU information tool.

The `ecus` directory is used during automatic ECU definition generation.

---

# ⚙️ Requirements

## General

* Python 3
* Bosch ME7.5 1MB firmware
* Manual transmission
* ME7Check.exe
* ME7Info.exe
* me7sum.exe
* Required ECU definition files

## Linux

* Python 3
* Wine
* Winepath
* Terminal with RGB color support recommended

## Windows

* Windows 10 or Windows 11
* Python 3
* Windows Terminal recommended

The Windows version runs all external tools directly without Wine.

No additional Python packages are required.

---

# 🔧 Gear Recognition — ME7Logger / NVQUOT

Before using Boost by Gear, it is highly recommended to verify the original ECU gear recognition.

Your original gear recognition may already work correctly, and no calibration changes may be necessary.

Use **ME7Logger** to verify that the ECU correctly recognizes every physical gear.

Recommended logging variables:

| Variable | Description |
|---|---|
| gangi | Recognized gear |
| nvquot_w | Engine speed / vehicle speed ratio |
| nmot_w | Engine speed |
| vfil_w | Filtered vehicle speed |
| B_kuppl | Clutch pedal status |

Variable availability depends on the ECU software and generated ECU definition.

Gear recognition should be verified under safe, stable driving conditions with the clutch fully engaged.

Full throttle is not required.

If every gear is correctly recognized, no further NVQUOT calibration changes are necessary.

If gear recognition is incorrect, the corresponding OEM **NVQUOT** parameters may require adjustment:

```text
NVQUOT1U / NVQUOT1O
NVQUOT2U / NVQUOT2O
NVQUOT3U / NVQUOT3O
NVQUOT4U / NVQUOT4O
NVQUOT5U / NVQUOT5O
NVQUOT6U / NVQUOT6O
```

**Important:** Automatic NVQUOT detection is not implemented.

Users must locate these calibration parameters themselves using a matching XDF, DAMOS, A2L, WinOLS map pack or firmware disassembly.

The patcher does not modify NVQUOT parameters or include them in the generated XDF.

---

# 🧪 Development Status

**Current version: V0.9 BENCH**

The project is currently under development and has undergone:

* ✅ Static ASM analysis
* ✅ Gear selector model testing
* ✅ Manual address entry testing
* ✅ FLASH modification verification
* ✅ TunerPro XDF structure and scaling verification
* ✅ Linux and Windows output comparison
* ✅ Testing using real 06A906032DR firmware
* ⏳ Physical ECU validation
* ⏳ Vehicle testing

Compatibility with every Bosch ME7.5 software version is not guaranteed.

Feedback from users testing different ECU software versions is highly appreciated.

---

# ⚠️ Important

**Never flash a modified BIN file with an invalid checksum.**

Always verify the modified firmware before programming the ECU.

A successful checksum verification does not guarantee that the injected ASM code will operate correctly on every ECU software version.

The current version is intended for development and controlled bench validation.

Always keep a complete backup of your original ECU firmware and ensure that an appropriate recovery method is available.

Incorrect gear recognition may result in the selection of an incorrect engine load limit.

When gear recognition is lost, the ECU returns to its original load limitation strategy, which may permit a higher load than the previously selected gear-specific map.

The patcher does not automatically tune your vehicle. All engine load maps must be calibrated appropriately for the individual engine, turbocharger, drivetrain and vehicle configuration.

---

# 🤝 Contributing

Bug reports, feature requests and Pull Requests are always welcome.

If you have tested the software on firmware that is not yet known to be compatible, your feedback is highly appreciated and helps improve the project for everyone.

When reporting a problem, please provide:

* ECU hardware number
* ECU software number
* VAG part number
* Software version
* Original BIN file, if you are authorized to share it
* Complete console output
* Generated TXT or JSON report, if available

Please compress attached files using **ZIP**, not RAR.

Whether you find a bug, discover a new supported ECU, improve the detection patterns or have an idea for improving the software, feel free to contribute.

---

# 🌍 Open Source

This project is completely **Open Source**.

Everyone is welcome to:

* ⭐ Star the repository
* 🐞 Report bugs
* 💡 Suggest new features
* 🔧 Submit Pull Requests
* 🧪 Test different ECU software versions
* ❤️ Help improve the project

Every contribution is greatly appreciated.

Third-party tools remain subject to their respective licensing and distribution terms.

---

# ⚖️ Disclaimer

This software is provided **"AS IS"**, without warranty of any kind.

To the extent permitted by applicable law, the author assumes **no responsibility** for any damage to the ECU, engine, turbocharger, transmission, vehicle, or any other consequences resulting from the use or misuse of this software.

Users are responsible for verifying firmware compatibility, calibration accuracy and compliance with applicable laws and regulations.

**Use this software entirely at your own risk.**

---

# ☕ Support

If you find this project useful, please consider giving it a ⭐ on GitHub.

It helps the project reach more Bosch ME7 enthusiasts and supports future development.

Thank you for your support and happy tuning! 🚗💨

---

<h2 align="center">❤️ Want to say thank you?</h2>

<p align="center">
If this project helped you and you would like to show your appreciation,<br>
<strong>there is no need to support me financially.</strong>
</p>

<p align="center">
Instead, if you are willing and able, please consider supporting organizations<br>
that help children and people fighting serious illnesses.
</p>

<table align="center">
<tr>
<td align="center">

<a href="https://www.siepomaga.pl/">
<img src="https://img.shields.io/badge/SUPPORT-SIEPOMAGA.PL-ff4f81?style=for-the-badge" alt="Support Siepomaga.pl">
</a>

</td>
<td align="center">

<a href="https://cancerfighters.pl/">
<img src="https://img.shields.io/badge/SUPPORT-CANCER%20FIGHTERS-e30613?style=for-the-badge" alt="Support Cancer Fighters">
</a>

</td>
</tr>
</table>

<p align="center">
<strong>Thank you for using my project. ❤️</strong><br><br>
If it helped you, consider helping someone who truly needs it.<br>
Even a small contribution can make a meaningful difference.
</p>

---
