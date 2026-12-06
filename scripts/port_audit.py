#!/usr/bin/env python3
"""port_audit.py - scan a PSP port's source tree for patterns that cost frame time on real hardware.

    python scripts/port_audit.py <source dir> [--json] [--all]

Read-only: it only reads source files (C, C++, headers, assembler, Makefiles) and prints findings. Every finding
names the file and line, what the pattern costs on a real PSP (measured by PSPBench on a PSP-3008 at 333 MHz,
github.com/SandstoneDev/PSPBench), and the usual fix. A finding is a place to look, not a verdict: first measure
whether the frame is CPU-bound or GE-bound (references/port-self-audit.md), then fix what matches the verdict.

--all   also print the low-severity "info" findings
--json  machine-readable output
"""
import argparse
import json
import os
import re
import sys

SRC_EXT = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".s", ".S")
SKIP_DIRS = {".git", "build", "out", "obj", "dist", "third_party", "external", "vendor", "node_modules", "__pycache__"}

# (id, severity, regex, what, measured cost, fix). Severity: high = usually milliseconds per frame,
# medium = can matter at scale, info = worth knowing.
RULES = [
    ("gum-per-object", "high", r"\bsceGum(?:Translate|Rotate[XYZ]?|RotateXYZ|Scale|LoadIdentity|PushMatrix|PopMatrix)\s*\(",
     "sceGum matrix stack call",
     "the gum stack costs ~18 us of CPU per object (mode + identity + translate + rotate); 1000 objects = 18 ms (once per frame for the camera is fine)",
     "compute matrices yourself (VFPU or C) and use sceGuSetMatrix, or bake static objects into a list and sceGuCallList (0.12 us)"),
    ("indexed-draw", "high", r"\bGU_INDEX_(?:8|16)BIT\b",
     "indexed drawing",
     "the GE does not reuse vertices: indexed fetch is 4-6x slower, an indexed triangle list is up to 19x slower than strips",
     "convert to non-indexed triangle strips offline"),
    ("float-normal", "medium", r"\bGU_NORMAL_32BITF\b",
     "float normals",
     "-30% vertex throughput vs s8/s16 normals",
     "s8 normals (or no normals with baked lighting)"),
    ("float-uv", "medium", r"\bGU_TEXTURE_32BITF\b",
     "float texture coordinates",
     "-20% untextured / -9% textured vertex throughput vs u8 UV",
     "u8/u16 UV with sceGuTexScale/Offset"),
    ("float-pos", "info", r"\bGU_VERTEX_32BITF\b",
     "float positions",
     "-6% vs s16 visible; float input is truncated to float24 by the GE anyway; full float vertices draw 11.8 vs 22.7 M tris/s for all-8-bit",
     "s16 positions with the object box scale in the model matrix (s8 only for small objects, never a bare 3-byte vertex from RAM)"),
    ("many-weights", "medium", r"\bGU_WEIGHTS\s*\(\s*(?:[3-8])\s*\)",
     "skinning with 3+ weights per vertex",
     "1 weight -33%, 4 weights -77% vertex throughput; zero weights still cost",
     "trim to the weights actually used; still far cheaper than CPU skinning (4-bone skin: CPU 1143 us vs GE 188 us per 1000 verts)"),
    ("cpu-skin-hint", "medium", r"(?i)\b(?:skin|bone)\w*\s*\[[^\]]*\]\s*\*|\b(?:skinVertex|SkinVertices|skin_vertices|SkinMesh|do_skin)\s*\(",
     "skinning that looks like it runs on the CPU",
     "per 1000 vertices: CPU 626-1838 us, VFPU 326-899 us, GE 2 us of CPU + 62-357 us of GE (1-8 bones)",
     "draw with GU_WEIGHTS(n) and sceGuBoneMatrix (<= 8 bones per draw; split bigger skeletons into bone groups)"),
    ("linear-texture", "high", r"\bsceGuTexMode\s*\([^,]*,[^,]*,[^,]*,\s*0\s*\)",
     "unswizzled texture (sceGuTexMode ..., 0)",
     "linear textures fill 44-65% slower (T8 256^2: 152 vs 270 Mpix/s)",
     "swizzle offline and pass 1"),
    ("big-color-texture", "medium", r"\bGU_PSM_(?:8888|4444|5551|5650)\b",
     "16/32-bit texture or framebuffer format",
     "as a texture: 256^2 fill T4 360, T8 270, 16-bit 89, 32-bit 49 Mpix/s",
     "palette T4/T8 (swizzled) for textures; a 16/32-bit framebuffer is fine"),
    ("dxt", "medium", r"\bGU_PSM_DXT[135]\b",
     "DXT texture",
     "DXT fills 40-43 Mpix/s (35 from VRAM), slower than 16-bit; CLUT+DXT1 is broken in hardware",
     "T4/T8 with palette"),
    ("fog", "info", r"\bsceGuEnable\s*\(\s*GU_FOG\s*\)",
     "fog",
     "free untextured, but -41% fill on textured surfaces",
     "fog only where it shows; skip it on fill-heavy textured layers"),
    ("clut-reload", "info", r"\bsceGuClutLoad\s*\(",
     "palette (CLUT) load",
     "0.7-1.3 us of GE per load; T4 palettes can stay on chip and switch by CSA for 0.007 us",
     "load palettes once, switch with sceGuClutMode's CSA field; sort draws by texture"),
    ("tex-bind", "info", r"\bsceGuTexImage\s*\(",
     "texture bind",
     "~6.5 us of GE per bind (texture cache refill after TFLUSH); skipping TFLUSH draws the old texture",
     "sort draws by texture and skip redundant binds"),
    ("double-math", "medium", r"(?<![A-Za-z0-9_])double(?![A-Za-z0-9_])",
     "double-precision type",
     "the Allegrex FPU is single precision: every double op is a soft-float library call",
     "float, and build with -Wdouble-promotion"),
    ("heap-max", "high", r"\bPSP_HEAP_SIZE_MAX\s*\(|\bPSP_HEAP_SIZE_KB\s*\(\s*-1\s*\)",
     "heap set to all of memory",
     "leaves nothing for stdio buffers and thread stacks: stdio hangs, thread creation and opens fail (0x80020190)",
     "modern pspsdk: any negative PSP_HEAP_SIZE_KB leaves only the threshold (default 512 KB); reserve with PSP_HEAP_THRESHOLD_SIZE_KB(4096) or more. Old pspsdk: PSP_HEAP_SIZE_KB(-4096) = all but 4 MB"),
    ("flush-per-frame", "medium", r"\b(?:fflush|sceIoSync)\s*\(",
     "file flush",
     "Memory Stick writes inside the frame stall it (one engine: 42 s of logging in a 340 s run, worst write 1.58 s)",
     "log to RAM and write once at the end or on a crash"),
    ("file-open", "info", r"\b(?:fopen|sceIoOpen|open)\s*\(\s*[^)]*\.(?:png|jpg|tga|bmp|txd|dff|gim|wav|ogg|bin|dat|pak)",
     "opening an individual asset file",
     "each open costs 15-18 ms on a Memory Stick (a miss costs the same); reads run at 16.2 MiB/s",
     "one archive with an index, one handle, 64-256 KB reads into 64-byte-aligned buffers"),
    ("clock-getter", "info", r"\bscePowerGetCpuClockFrequency(?:Int|Float)?\s*\(",
     "clock taken from the firmware getter",
     "under ARK the getter says 333 while the CPU runs 454 (ARK '443'); a fixed ARK clock silently overrides scePowerSetClockFrequency",
     "log the real clock from a timed dependent loop (PSPBench gebench/clock.c)"),
    ("delaythread-poll", "info", r"while\s*\([^)]*\)\s*\{?\s*sceKernelDelayThread\s*\(",
     "polling with sceKernelDelayThread",
     "a sleeping poll costs ~220 us per round trip whatever the argument; spinning on an uncached flag costs 0.35 us",
     "spin for short waits (or batch so you wait once per frame); use a semaphore/event for long waits"),
    ("vram-cpu", "info", r"\b0x44[0-9A-Fa-f]{6}\b|\bsceGeEdramGetAddr\s*\(",
     "CPU access to VRAM",
     "CPU touching VRAM while the GE draws drops the GE to 20-26%; uncached VRAM reads run at 35-45 MB/s",
     "sceDmacMemcpy, or touch VRAM only while the GE is idle"),
    ("gesamp-stop", "medium", None,
     "gesamp started but never stopped",
     "the sampler thread (priority 0x11) keeps polling while the game shuts down; one port was found powered off after exit",
     "call gesamp_stop() before sceGuTerm()/sceKernelExitGame() on every exit path"),
    ("vfpu-thread", "high", None,
     "VFPU code without PSP_THREAD_ATTR_VFPU anywhere",
     "a thread that uses the VFPU without the attribute has its VFPU state silently corrupted across context switches (fine on PPSSPP)",
     "create every VFPU-using thread with PSP_THREAD_ATTR_VFPU"),
]
VFPU_RX = re.compile(r"\b(?:lv\.q|sv\.q|vmmul|vtfm[234]|vdot|vadd\.[sptq]|vmul\.[sptq]|vrot|vsin|vcos)\b")
COMMENT_RX = re.compile(r"//.*$|/\*.*?\*/")


def source_files(root):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d.lower() not in SKIP_DIRS and not d.startswith(".")]
        for fn in fns:
            if fn.endswith(SRC_EXT) or fn == "Makefile" or fn.endswith(".mk"):
                yield os.path.join(dp, fn)


def scan(root, include_info):
    compiled = [(r, re.compile(r[2])) for r in RULES if r[2]]
    findings, has = [], {"gesamp_start": None, "gesamp_stop": False, "vfpu": None, "vfpu_attr": False}
    for path in source_files(root):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        for no, line in enumerate(lines, 1):
            code = COMMENT_RX.sub("", line)
            if "gesamp_start" in code and has["gesamp_start"] is None:
                has["gesamp_start"] = (rel, no)
            if "gesamp_stop" in code:
                has["gesamp_stop"] = True
            if "PSP_THREAD_ATTR_VFPU" in code:
                has["vfpu_attr"] = True
            if has["vfpu"] is None and VFPU_RX.search(code):
                has["vfpu"] = (rel, no)
            for rule, rx in compiled:
                if rx.search(code):
                    findings.append({"rule": rule[0], "severity": rule[1], "file": rel, "line": no,
                                     "what": rule[3], "cost": rule[4], "fix": rule[5], "code": line.strip()[:120]})
    extra = {r[0]: r for r in RULES if not r[2]}
    if has["gesamp_start"] and not has["gesamp_stop"]:
        r = extra["gesamp-stop"]
        findings.append({"rule": r[0], "severity": r[1], "file": has["gesamp_start"][0], "line": has["gesamp_start"][1],
                         "what": r[3], "cost": r[4], "fix": r[5], "code": ""})
    if has["vfpu"] and not has["vfpu_attr"]:
        r = extra["vfpu-thread"]
        findings.append({"rule": r[0], "severity": r[1], "file": has["vfpu"][0], "line": has["vfpu"][1],
                         "what": r[3], "cost": r[4], "fix": r[5], "code": ""})
    if not include_info:
        findings = [f for f in findings if f["severity"] != "info"]
    order = {"high": 0, "medium": 1, "info": 2}
    findings.sort(key=lambda f: (order[f["severity"]], f["rule"], f["file"], f["line"]))
    return findings


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--all", action="store_true", help="include info findings")
    a = ap.parse_args()
    if not os.path.isdir(a.root):
        sys.exit("not a directory: " + a.root)
    findings = scan(a.root, a.all)
    if a.json:
        print(json.dumps(findings, indent=1))
        return
    if not findings:
        print("No findings. Measure CPU vs GE on hardware anyway (references/port-self-audit.md).")
        return
    by_rule = {}
    for f in findings:
        by_rule.setdefault(f["rule"], []).append(f)
    for rule, items in by_rule.items():
        f0 = items[0]
        print("[%s] %s  (%d place%s)" % (f0["severity"].upper(), f0["what"], len(items), "" if len(items) == 1 else "s"))
        print("  cost: " + f0["cost"])
        print("  fix:  " + f0["fix"])
        for f in items[:8]:
            print("    %s:%d  %s" % (f["file"], f["line"], f["code"]))
        if len(items) > 8:
            print("    ... and %d more" % (len(items) - 8))
        print()
    print("These are places to look, not a verdict. Measure first: is the frame CPU-bound or GE-bound "
          "(gesamp frame replay, references/port-self-audit.md)? Fix what matches the verdict, one change per build, "
          "and compare hardware logs before and after.")


if __name__ == "__main__":
    main()
