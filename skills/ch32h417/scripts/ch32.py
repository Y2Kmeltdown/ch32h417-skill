"""Build, flash and talk to a dual-core CH32H417 project. Run with --help, or <command> --help.

Needs Python 3.8+. Only `console` and `doctor` use pyserial.

Machine paths (compiler, wlink, linked drivers) are never stored in the project. Each is looked up in:
    1. an environment variable of the same name
    2. ~/.ch32h417.json, written by `ch32.py set NAME=VALUE`
    3. for WCH_GCC_BIN, WLINK and CH32_PORT only: automatic detection
What differs between projects goes in an optional ch32.json in the project folder (see SKILL.md).
"""
import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHIP = "CH32H41X"           # wlink's name for the family
FLASH_BASE = 0x08000000
FLASH_SIZE = 0xF0000        # 960 KB
V5F_OFFSET = 0x10000        # where the V5F image starts; must match FLASH ORIGIN in Link_v5f.ld
SETTINGS = Path.home() / ".ch32h417.json"
WINDOWS = os.name == "nt"
EXE = ".exe" if WINDOWS else ""
PREFIX = "riscv-wch-elf-"

CFLAGS = ("-march=rv32imac_zba_zbb_zbc_zbs_xw -mabi=ilp32 -msmall-data-limit=8 -msave-restore -Os "
          "-fmessage-length=0 -fsigned-char -ffunction-sections -fdata-sections -fno-common -g").split()
# DEBUG=1 puts V5F's printf on USART1, the WCH-LinkE serial port. The template's default is USART8.
DEFINES = {"V3F": ["Core_V3F"], "V5F": ["Core_V5F", "DEBUG=1"]}


# ---------------------------------------------------------------- settings and tool detection

def load_json(path):
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        sys.exit(f"{path} is not valid JSON: {e}")


def setting(name):
    return os.environ.get(name) or load_json(SETTINGS).get(name)


def find_gcc_bin():
    """Folder holding riscv-wch-elf-gcc, or None."""
    chosen = setting("WCH_GCC_BIN")
    if chosen:
        return Path(chosen) if (Path(chosen) / f"{PREFIX}gcc{EXE}").exists() else None
    roots = [os.environ.get("MOUNRIVER_HOME")]
    if WINDOWS:
        for base in ("C:/", "D:/", os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                roots.append(Path(base) / "MounRiver/MounRiver_Studio2")
    found = []
    for root in filter(None, roots):
        found += Path(root).glob(f"resources/app/resources/*/components/WCH/Toolchain/*/bin/{PREFIX}gcc{EXE}")
    # GCC12 is the version this was tested with, so prefer it to a newer one.
    found.sort(key=lambda p: "GCC12" not in p.parent.parent.name)
    on_path = shutil.which(f"{PREFIX}gcc")
    if on_path:
        found.append(Path(on_path))
    return found[0].parent if found else None


def is_64bit_exe(path):
    """True for a 64-bit Windows program."""
    with open(path, "rb") as f:
        head = f.read(4096)
    if head[:2] != b"MZ":
        return False
    pe = struct.unpack_from("<I", head, 0x3C)[0]
    return pe + 6 <= len(head) and struct.unpack_from("<H", head, pe + 4)[0] == 0x8664


def find_wlink():
    """(path or None, reason it cannot be used or None)"""
    path = setting("WLINK") or shutil.which("wlink")
    if not path:
        return None, "not found"
    if not Path(path).is_file():
        return None, f"{path} does not exist"
    if WINDOWS and is_64bit_exe(path):
        return None, f"{path} is the 64-bit build, which does not work with WCH's USB driver"
    return Path(path), None


def find_ports():
    from serial.tools import list_ports
    return [p.device for p in list_ports.comports() if p.vid == 0x1A86 and p.pid in (0x8010, 0x8012)]


GCC_HELP = ("compiler not found: install MounRiver Studio 2 (http://www.mounriver.com), or run\n"
            '  ch32.py set "WCH_GCC_BIN=<folder containing riscv-wch-elf-gcc>"')
WLINK_HELP = ("get wlink from https://github.com/ch32-rs/wlink/releases (on Windows: wlink-win-x86.zip), then run\n"
              '  ch32.py set "WLINK=<path to the wlink program>"')


def need_gcc():
    return find_gcc_bin() or sys.exit(GCC_HELP)


def wlink(*args, quiet=False):
    path, why = find_wlink()
    if not path:
        sys.exit(f"wlink: {why}\n{WLINK_HELP}")
    p = subprocess.run([str(path), *args, "--chip", CHIP], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, errors="replace")
    text = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout).strip()
    if text and (p.returncode or not quiet):
        print(text, flush=True)
    if p.returncode:
        sys.exit(f"FAILED: wlink {args[0]}")


def power_cycle():
    wlink("set-power", "disable5v", quiet=True)
    time.sleep(2)
    wlink("set-power", "enable5v", quiet=True)


# ---------------------------------------------------------------- project

class Project:
    def __init__(self, folder):
        self.root = Path(folder).resolve()
        if not all((self.root / c / "User").is_dir() for c in ("V3F", "V5F")):
            sys.exit(f"{self.root} is not a dual-core CH32H417 project (no V3F/User and V5F/User)")
        self.cfg = load_json(self.root / "ch32.json")
        self.out = self.root / "build"

    def missing(self):
        """Names used as ${NAME} in ch32.json that have no value on this machine."""
        return [n for n in sorted(set(re.findall(r"\$\{(\w+)\}", json.dumps(self.cfg)))) if not setting(n)]

    def path(self, text):
        def value(m):
            return setting(m[1]) or sys.exit(f'ch32.json needs {m[1]}. Run: ch32.py set "{m[1]}=<path>"')
        return self.root / re.sub(r"\$\{(\w+)\}", value, text)     # an absolute path replaces root

    def core(self, name):
        return self.cfg.get("cores", {}).get(name, {})


def run(cmd):
    p = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       errors="replace")
    return p.returncode, p.stdout.strip()


def must(cmd):
    code, text = run(cmd)
    if text:
        print(text, flush=True)
    if code:
        sys.exit(f"FAILED: {Path(str(cmd[0])).name}")


def build_core(prj, name, gcc_bin):
    cfg, common, out = prj.core(name), prj.root / "Common", prj.out / name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    inc = [common / "Debug", common / "Core", prj.root / name / "User", common / "Peripheral/inc", common / "Common"]
    inc += [prj.path(p) for p in prj.cfg.get("include", []) + cfg.get("include", [])]
    src = [common / f"Startup/startup_ch32h417_{name.lower()}.S"]
    for d in (common / "Debug", common / "Core", common / "Peripheral/src", common / "Common", prj.root / name / "User"):
        src += sorted(d.rglob("*.c"))
    src += [prj.path(p) for p in cfg.get("sources", [])]
    absent = [str(p) for p in src + inc if not p.exists() and p != common / "Common"]
    if absent:
        sys.exit("not found:\n  " + "\n  ".join(absent))

    gcc = gcc_bin / f"{PREFIX}gcc"
    flags = CFLAGS + cfg.get("cflags", [])
    defs = [f"-D{d}" for d in DEFINES[name] + cfg.get("defines", [])]

    def compile_one(job):
        n, f = job
        lang = ["-x", "assembler-with-cpp"] if f.suffix == ".S" else ["-std=gnu99", "-Wunused", "-Wuninitialized"]
        obj = out / f"{n:03d}_{f.stem}.o"       # numbered: two folders may hold files of the same name
        return (f, obj, *run([gcc, *flags, *defs, *[f"-I{i}" for i in inc], *lang, "-c", f, "-o", obj]))

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        results = list(pool.map(compile_one, enumerate(src)))
    for _, _, _, text in results:
        if text:
            print(text, flush=True)
    bad = [f.name for f, _, code, _ in results if code]
    if bad:
        sys.exit(f"FAILED: {name}: {', '.join(bad)}")

    elf, rsp = out / f"{name}.elf", out / "objects.rsp"     # the object list is too long for a Windows command line
    rsp.write_text("\n".join(f'"{o.as_posix()}"' for _, o, _, _ in results), encoding="utf-8")
    must([gcc, *flags, "-T", prj.root / name / f"Ld/Link_{name.lower()}.ld", "-nostartfiles", "-Wl,--gc-sections",
          f"-Wl,-Map,{out / (name + '.map')}", "--specs=nano.specs", "--specs=nosys.specs", "-o", elf, f"@{rsp}", "-lm"])
    must([gcc_bin / f"{PREFIX}objcopy", "-O", "binary", elf, out / f"{name}.bin"])
    must([gcc_bin / f"{PREFIX}size", elf])
    return (out / f"{name}.bin").read_bytes()


# ---------------------------------------------------------------- commands

def cmd_build(a):
    prj, gcc_bin = Project(a.project), need_gcc()
    image = prj.out / "Merge.bin"
    if image.exists():
        image.unlink()              # a failed build must not leave an old image to flash
    v3f, v5f = build_core(prj, "V3F", gcc_bin), build_core(prj, "V5F", gcc_bin)
    if len(v3f) > V5F_OFFSET:
        sys.exit(f"V3F image is {len(v3f)} bytes, the limit is {V5F_OFFSET}")
    image.write_bytes(v3f.ljust(V5F_OFFSET, b"\xff") + v5f)
    print(f"{image}: V3F {len(v3f)} + V5F {len(v5f)} bytes", flush=True)
    if a.flash:
        flash(image)


def flash(image):
    wlink("flash", "--address", hex(FLASH_BASE), str(image))
    power_cycle()       # a chip reset alone does not bring a USB3 device back
    print("flashed and power-cycled")


def cmd_flash(a):
    image = Path(a.image) if a.image else Project(a.project).out / "Merge.bin"
    if not image.is_file():
        sys.exit(f"{image} does not exist: build first")
    flash(image)


def cmd_backup(a):
    if Path(a.file).exists():
        sys.exit(f"{a.file} already exists")
    wlink("dump", hex(FLASH_BASE), hex(FLASH_SIZE), "-o", a.file)
    size = Path(a.file).stat().st_size if Path(a.file).exists() else 0
    if size != FLASH_SIZE:
        sys.exit(f"FAILED: got {size} bytes, expected {FLASH_SIZE}")
    print(f"saved {size} bytes to {a.file}")


def cmd_erase(a):
    wlink("erase", *(["--method", "power-off"] if a.recover else []))


def cmd_power_cycle(a):
    power_cycle()
    print("power-cycled")


def cmd_addr2line(a):
    elf = Project(a.project).out / a.core / f"{a.core}.elf"
    if not elf.exists():
        sys.exit(f"{elf} does not exist: build first")
    must([need_gcc() / f"{PREFIX}addr2line", "-f", "-e", elf, *a.address])


def cmd_set(a):
    values = load_json(SETTINGS)
    for item in a.values:
        name, eq, value = item.partition("=")
        if not eq or not re.fullmatch(r"\w+", name):
            sys.exit(f"expected NAME=VALUE, got {item}")
        if value:
            values[name] = value
        else:
            values.pop(name, None)
    if a.values:
        SETTINGS.write_text(json.dumps(values, indent=2) + "\n", encoding="utf-8")
    print(f"{SETTINGS}:")
    for name, value in values.items():
        print(f"  {name}={value}")


def cmd_doctor(a):
    ok = True

    def report(good, what, detail):
        nonlocal ok
        ok = ok and bool(good)
        print(f"{'ok     ' if good else 'MISSING'}  {what:10} {detail}", flush=True)

    gcc_bin = find_gcc_bin()
    report(gcc_bin, "compiler", gcc_bin or GCC_HELP)
    path, why = find_wlink()
    report(path, "wlink", path or f"{why}\n{WLINK_HELP}")
    if path:
        text = re.sub(r"\x1b\[[0-9;]*m", "", run([path, "list"])[1])
        report("WCH-Link" in text, "probe", text or "no WCH-Link probe connected")
    try:
        ports = find_ports()
        chosen = setting("CH32_PORT")
        report(chosen or len(ports) == 1, "serial", chosen or ", ".join(ports) or "no WCH-Link serial port")
    except ImportError:
        report(False, "pyserial", f"run: {sys.executable} -m pip install pyserial")
    if (Path(a.project) / "V3F").is_dir():
        prj = Project(a.project)
        missing = prj.missing()
        report(not missing, "project", prj.root if not missing else
               f'ch32.json needs {", ".join(missing)}. Run: ch32.py set "NAME=<path>"')
    else:
        print(f"-        project    {Path(a.project).resolve()} is not a dual-core project (not checked)")
    sys.exit(0 if ok else 1)


def cmd_console(a):
    try:
        import serial
        ports = find_ports()
    except ImportError:
        sys.exit(f"pyserial is missing. Run: {sys.executable} -m pip install pyserial")
    cfg = load_json(Path(a.project) / "ch32.json").get("console", {})
    name = a.port or setting("CH32_PORT")
    if not name:
        if len(ports) != 1:
            sys.exit(f"found {len(ports)} WCH-Link serial ports {ports}: choose one with --port")
        name = ports[0]
    try:
        port = serial.Serial(name, a.baud or cfg.get("baud", 921600), timeout=0.05)
    except serial.SerialException as e:
        sys.exit(f"cannot open {name} (is another serial program using it?): {e}")
    log = open(a.log, "w", encoding="utf-8") if a.log else None

    def listen(seconds, until=None):
        """Print output for `seconds`, or until a complete line contains `until`. Returns that line."""
        end, buf = time.time() + seconds, ""
        while time.time() < end:
            text = port.read(4096).decode("ascii", "replace").replace("\r", "")
            if not text:
                continue
            sys.stdout.write(text)
            sys.stdout.flush()
            if log:
                log.write(text)
            buf += text
            *lines, buf = buf.split("\n")
            for line in lines:
                if until and until in line:
                    return line
        return None

    if a.boot:
        power_cycle()               # the port is already open, so the boot text is not missed
        ready = cfg.get("ready")
        if not listen(10 if ready else 3, ready) and ready:
            sys.exit(f"the board did not print '{ready}' within 10 s")
        listen(cfg.get("settle", 0))

    result = 0
    for c in a.commands:
        if re.fullmatch(r"wait [\d.]+", c):
            listen(float(c[5:]))
            continue
        port.write(c.encode() + b"\r")
        rule = cfg.get("commands", {}).get(c)
        if not rule:
            listen(1)
            continue
        line = listen(rule.get("timeout", 30), rule["until"])
        if not line:
            print(f"\nno '{rule['until']}' within {rule.get('timeout', 30)} s")
        if not line or rule.get("pass", "") not in line:
            result = 1
    sys.exit(result)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", metavar="command")
    sub.required = True

    def add(name, func, text, project=True):
        p = sub.add_parser(name, help=text, description=text)
        p.set_defaults(func=func)
        if project:
            p.add_argument("--project", default=".", help="project folder (default: current folder)")
        return p

    add("doctor", cmd_doctor, "check that this computer has everything needed")
    p = add("set", cmd_set, "save machine paths, e.g. WLINK=C:/tools/wlink.exe (empty value removes, no values lists)", False)
    p.add_argument("values", nargs="*")
    p = add("build", cmd_build, "compile both cores into build/Merge.bin")
    p.add_argument("--flash", action="store_true", help="then flash and power-cycle")
    p = add("flash", cmd_flash, "flash build/Merge.bin, or another full image, and power-cycle")
    p.add_argument("image", nargs="?")
    p = add("console", cmd_console, "send console commands and print the replies")
    p.add_argument("--port")
    p.add_argument("--baud", type=int)
    p.add_argument("--log", help="also save the output to this file")
    p.add_argument("--boot", action="store_true", help="power-cycle the board first")
    p.add_argument("commands", nargs="*", help='"wait 5" listens for 5 seconds')
    add("power-cycle", cmd_power_cycle, "switch the probe's 5 V output off and on", False)
    p = add("backup", cmd_backup, "save the whole flash to a file", False)
    p.add_argument("file")
    p = add("erase", cmd_erase, "erase the whole flash", False)
    p.add_argument("--recover", action="store_true", help="erase during power-up, for a chip the probe cannot reach")
    p = add("addr2line", cmd_addr2line, "turn crash addresses into source lines")
    p.add_argument("core", choices=["V3F", "V5F"])
    p.add_argument("address", nargs="+")

    a = ap.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
