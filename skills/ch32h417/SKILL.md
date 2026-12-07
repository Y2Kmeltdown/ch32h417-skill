---
name: ch32h417
description: Build, flash, test and debug dual-core (V3F + V5F) CH32H417 firmware from the command line with a WCH-LinkE probe, without the MounRiver IDE or its generated makefiles. Use for compiling, flashing, erasing or backing up the chip, its serial console, crash addresses, a camera or USB3 device missing after a flash, or setting up a new computer for this work.
---

# CH32H417 build, flash and debug

Everything goes through `scripts/ch32.py` in this skill's folder. Run it from the project folder, or add
`--project <folder>` to the commands marked *.

| Command | Does |
|---|---|
| `doctor` * | Checks compiler, wlink, probe, serial port and project paths. Says how to fix what is missing |
| `set NAME=VALUE` | Saves a path for this computer in `~/.ch32h417.json` |
| `build [--flash]` * | Compiles both cores into `build/Merge.bin`. Always a full build |
| `flash [image]` * | Flashes `build/Merge.bin` or another full image, then power-cycles |
| `console [--boot] [--log f] [commands]` * | Sends commands, prints replies. `"wait 5"` listens for 5 s |
| `power-cycle` | Switches the probe's 5 V output off and on |
| `backup <file>` | Saves the whole 960 KB flash |
| `erase [--recover]` | Erases the whole flash |
| `addr2line V3F\|V5F <address>` * | Turns a crash address into a source line |

Exit code 0 means success. For `console`, that includes the pass rule in `ch32.json`, if there is one.

## Working method

1. On a computer not used before, run `doctor` and fix what it reports. Ask the user before downloading or installing.
2. Before the first flash of a board that holds someone's firmware, run `backup`. Run `erase` only if the user asked.
3. `build --flash`, then check on the board with `console --boot ...`. A clean compile is not proof that it works.
4. For an intermittent fault, repeat the action many times and log a little each time. Then find a way to force the
   fault, and show it with the fix removed and gone with the fix in. Do this in a copy of the project.

## Setting up a computer

- **Compiler:** comes with MounRiver Studio 2. Found automatically in its usual folders. GCC12 is the version tested.
- **wlink:** from <https://github.com/ch32-rs/wlink/releases>. On Windows use `wlink-win-x86.zip`. The 64-bit build,
  which `cargo install` gives, needs a different USB driver that stops WCH's own tools working, so `ch32.py` refuses it.
- **Python** 3.8 or later, with `pyserial`.
- **Linked drivers:** each `${NAME}` in the project's `ch32.json` needs `set NAME=<path>`.

Tested on Windows 10 only.

## Project layout and `ch32.json`

Expects the folders of MounRiver's dual-core CH32H417 template: `Common/`, `V3F/User`, `V3F/Ld`, `V5F/User`, `V5F/Ld`.
Every `.c` file in the `User` folders, `Common/Common`, `Common/Debug`, `Common/Core` and `Common/Peripheral/src` is
built. The template needs no `ch32.json`. Add one for anything extra; all keys are optional:

```json
{
  "include": ["${MY_DRIVER}/inc"],
  "cores": {
    "V3F": { "sources": ["${MY_DRIVER}/src/usb.c"], "defines": ["FAST=1"] },
    "V5F": { "sources": ["${MY_DRIVER}/src/decode.c"], "include": [], "cflags": ["-O2"] }
  },
  "console": {
    "baud": 921600,
    "ready": "text the board prints when it has booted",
    "settle": 3,
    "commands": { "test": { "until": "RESULT", "pass": "RESULT: PASS", "timeout": 90 } }
  }
}
```

`settle` is how many seconds to listen after `ready`. The IDE does not read `ch32.json`: a source file or define added
here must also be added to the MounRiver project if it is built there.

## Facts about this chip

- **One image.** V3F at 0, filled with `0xFF` to `0x10000`, then V5F; flashed at `0x08000000`. Do not flash the cores
  separately: the second pass can disturb the first.
- **Power-cycle after every flash or reset** if a USB3 device is attached. It does not reconnect otherwise. `flash` and
  `console --boot` do this, but only if the probe's 5 V output powers the board. If not, ask the user to do it.
- **V5F prints to the wrong port by default.** The template uses USART8 (PB4); the WCH-LinkE serial port is on USART1
  (PA9). `ch32.py` defines `DEBUG=1` for V5F to fix this. An IDE build needs it as a project-wide symbol, because
  `debug.c` is compiled separately from `main.c`.
- **Never** call `GPIO_Remap_SWJ_Disable()` or start the USB2 host or device. The debug pins (PB8/PB9) are shared with
  USB2, so the probe would be locked out.
- Erased flash reads as `39 E3 39 E3`, not `FF`.
- If the cores share RAM, end V3F's `RAM` region in `Link_v3f.ld` where the shared area starts. Stacks have no guard:
  raise `__stack_size` above 2 KB before using `printf`-style formatting.

## When something goes wrong

| Symptom | Do this |
|---|---|
| USB device or camera not found | `power-cycle` |
| No serial output | Check the baud rate, that the firmware prints on USART1, and that the port is the probe's |
| `cannot open COMx` | Another serial program has it. Ask the user to close it |
| `multiple definition of ...` | A linked folder holds a second project, such as an `example/`. List single files in `sources`, or exclude the folder in the IDE |
| `WCH-Link underlying protocol error: 0x55` | The probe cannot reach the chip. Check cable and power. Then, with the user's agreement because it erases the chip, `erase --recover` |

`erase --recover` has not been tried with this script.

## Copying this skill

The folder is self-contained. In a project's `.claude/skills/` it travels with the project. Copied to
`~/.claude/skills/ch32h417` it works in every project on that computer.
