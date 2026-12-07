# CH32H417 toolchain skill

Builds, flashes, tests and debugs dual-core (V3F + V5F) WCH CH32H417 firmware from the command line, through a WCH-LinkE
probe. It is a [Claude Code](https://claude.com/claude-code) skill, and a Python script that also works on its own.

It does not use the MounRiver IDE or its generated makefiles. It only needs the compiler that comes with MounRiver.

## What you need

| | |
|---|---|
| Board | CH32H417 with a WCH-LinkE probe. The probe's 5 V output should power the board, so that it can be power-cycled |
| Compiler | [MounRiver Studio 2](http://www.mounriver.com), which includes `RISC-V Embedded GCC12` |
| Flash tool | [wlink](https://github.com/ch32-rs/wlink/releases). On Windows use **`wlink-win-x86.zip`**: the 64-bit build does not work with WCH's USB driver |
| Python | 3.8 or later, and `python -m pip install pyserial` |

None of these are included here. Tested on Windows 10 with Python 3.14, GCC 12.2.0, wlink 0.1.2 and probe firmware 2.22.
Linux and macOS are untested.

## Install in Claude Code

Replace `OWNER/REPO` with this repository's GitHub name, or use the path of a local clone:

```
claude plugin marketplace add OWNER/REPO
claude plugin install ch32h417@ch32h417-tools
```

Or copy the folder `skills/ch32h417` into `~/.claude/skills/` (all your projects) or a project's `.claude/skills/`.

Then start Claude Code in your firmware project and ask, for example, "check this computer is ready to build for the
CH32H417" or "build this, flash it and show me the serial output".

## Use without Claude

Run the script from your firmware project's folder:

```
python <clone>/skills/ch32h417/scripts/ch32.py set "WLINK=C:/path/to/wlink.exe"
python <clone>/skills/ch32h417/scripts/ch32.py doctor
python <clone>/skills/ch32h417/scripts/ch32.py build --flash
python <clone>/skills/ch32h417/scripts/ch32.py console --boot "wait 5"
```

`set` saves the path for this computer in `~/.ch32h417.json`. `doctor` says what is missing and how to fix it. `--help`
lists every command.

**`flash` and `erase` overwrite what is on the chip.** Run `backup <file>` first if you may want it back.

## Your project

MounRiver's dual-core CH32H417 template builds as it is. For extra source folders, defines or console settings, add a
`ch32.json`. [SKILL.md](skills/ch32h417/SKILL.md) describes it, along with the chip's pitfalls and fixes for common errors.

## Licence

[MIT](LICENSE)
