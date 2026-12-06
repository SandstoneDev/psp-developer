---
name: psp-developer
description: >-
  Develop, build, port, debug and optimize PSP homebrew with PSPDEV and PSPSDK.
  Use for C/C++ PSP code, EBOOT.PBP and homebrew ISO packaging, persistent saves,
  GU/GUM rendering, textures, streaming, audio, the Media Engine and profiling
  or validating PSP behavior on real hardware, including auditing a PSP port
  for performance (CPU-bound or GE-bound, and which lever to pull first).
---

# PSP Developer

Knowledge for writing PSP homebrew that runs well **on real hardware**. It comes from building a region-streaming 3D
map engine, a streamed open-world 3D engine with traffic, physics, radio and a Media-Engine audio mixer, a port of a
PC game client, and a static recompiler that runs a large PS2 3D game on a PSP-3000. Most measurements were taken on
a PSP-3000; other models are noted where known. The GE, texture, memory and Memory Stick throughput numbers come from
PSPBench on a PSP-3008.

The two things that bite hardest are **the CPU cost of feeding the GE** and **memory and threading hazards that
PPSSPP tolerates and a real PSP does not**. Every port measured on hardware so far spent most of its frame on the CPU,
while a synthetic GTA-like frame needs only 3.7 ms of GE time [measured: PSP-3008, PSPBench GEBENCH]. The GE fill
ceiling is real too; prove which wall you are at with a measurement before optimising for either ("Audit a port"
below).

Every non-obvious fact in this skill carries a source tag: `[public: ...]` (public documentation or source code),
`[measured: model, context]` (our hardware measurement), `[derived]` (arithmetic from tagged facts) or `[practice]`.
Keep that discipline when you add to it (last section).

## First run on a new machine or project

1. Run the read-only environment check: `python <skill folder>/scripts/doctor.py` (on Windows add `--wsl`; `--json`
   for machine-readable output). It looks for the pspdev toolchain, make, PPSSPP, PSPLink, atracdenc and ffmpeg in
   environment variables, PATH and standard install places. For anything missing, tell the user what it is, the
   official source from `docs/DEPENDENCIES.md`, the size, and ask before downloading or installing anything.
2. Ask what the doctor cannot discover, briefly:
   - which PSP model(s) the user tests on (PSP-1000 has 32 MB, later models 64 MB; see `references/memory-map.md`);
   - which firmware / custom firmware runs on them (needed for the 64 MB mode, kernel calls, overclocking);
   - how builds reach the console: the memory stick mount point on the PC (set `PSP_MS_ROOT`), or PSPLink over USB;
   - whether PPSSPP is available for quick yes/no checks;
   - what is being built (new homebrew, a port, an existing project) and the target frame rate.
3. Record the answers where the user wants them (the project's own notes file), never inside this skill's folder.
   Never assume a drive letter, a home folder or a tool location: discover it or ask.

## The golden rule: the emulator answers yes/no, the device gives the numbers

PPSSPP is the fast development emulator. It answers one kind of question: **does the code do what is written** (it
boots, it renders, this log line appears). It does not answer questions with a number in them: milliseconds,
megabytes, how many times.

- A texture-request priority feature logged hundreds of activations per run in PPSSPP and **zero in every hardware
  run** of the same build: a dead feature that emulator numbers would have shipped as a success
  [measured: PSP-3000, streaming map engine].
- The emulator-to-hardware cost ratio is not uniform, so even *relative* costs mislead: on one frame the CPU part
  went from 8.7 ms (emulator) to 18-27 ms (device), the GE part from ~13 us to 30-48 ms
  [measured: PSP-3000, streaming map engine]. In another project the device was CPU/memory-bound and the GE was not
  the wall [measured: PSP-3000, recompiled game]. Measure on the device before choosing a lever.
- PPSSPP reports ~5 MB more free memory than a PSP-3000 for the same EBOOT, allows more open files, has no cache
  model, does not emulate the Media Engine, and tolerates stack and memory-layout errors that kill a real console
  [measured: PSP-3000 vs PPSSPP]. It crashes on the hardware performance-counter registers [measured].
- Scoped exception, GE pixels only: PPSSPP's software renderer with the hardware-measured GE model (PR 22414 in
  `hrydgard/ppsspp`, see `references/ge-arithmetic.md` for its status) reproduces which pixels and depths the GE
  writes. Time, fill rate, memory and hazards stay hardware-only [public: PPSSPP news "GE bit-exact"].

So: iterate on PPSSPP, **validate on hardware**, and design defensively from the start. When something "works on
PPSSPP but freezes on the PSP", suspect a CPU-write / GE-read race, a missing data-cache write-back, a stack or
partition problem, or memory-stick I/O before anything else (`references/real-hw-gotchas.md`).

## Workflow for a new PSP project

1. **Toolchain and skeleton first.** A pspdev build that boots to a cleared screen and one triangle, deployed to
   `ms0:/PSP/GAME/<NAME>/` (or run through PSPLink), on PPSSPP and on the console. Print a build number at boot.
   `references/build-toolchain.md`, `references/packaging-eboot.md`.
2. **Instrument before features.** A session log that survives a crash, a per-phase profiler with a bottleneck
   verdict, a build number in every log line. `references/instrumentation.md`, `references/optimization-profiling.md`.
3. **Rendering core.** sceGu/sceGum init, double-buffered 16-bit framebuffer, culling, opaque then alpha pass, one
   textured mesh on screen correctly. `references/rendering.md`, `references/textures-uv.md`.
4. **Asset pipeline offline.** Quantise geometry and textures to the GE's native formats on the PC, not at runtime.
5. **Memory and streaming** when the data exceeds RAM: fixed pools, an async loader, atomic residency.
   `references/memory-map.md`, `references/streaming-architecture.md`, `references/file-io-memory-stick.md`.
6. **Profile on the device, get a CPU-vs-GE verdict, then optimise that side**, with A/B runs that include a
   control and a control-again ("Audit a port" below).

Each step ends with a hardware check, not only an emulator run.

## Audit a port: find the problem spots

**Work proactively when the project is a PSP port or engine** (the user should not have to ask):
1. At the start of work in a port's source tree, and after any large change, run
   `python <skill folder>/scripts/port_audit.py <source dir>` (read-only; `--all` adds the info level). Report the
   high and medium findings in a few lines: file:line, measured cost, fix. Do not change code for them unasked.
2. While reading or editing render, loader, threading or memory code, flag any pattern from the table below that you
   see, in one line with its measured cost and the fix, even if the task was about something else.
3. When the user shares a frame log or profiler capture, give the verdict first (CPU-bound, GE-bound or capped by
   vblank, with the number that proves it), then the first lever from `references/port-self-audit.md` that fits.
   No log yet? Offer the measurement (gesamp frame replay) before any optimisation.
4. Never promise a speed-up from reading code or from PPSSPP: say what to measure on the PSP, one change per build.

For reviewing someone's port (or your own): read the code first, change nothing until the owner agrees, and prove
every change with a hardware log. The full procedure - instrument with SandstonePSPTools (sprof + gesamp), measure
fixed scenes, decide CPU- vs GE-bound, the levers in payoff order and a report template - is
`references/port-self-audit.md`; the table below is its checklist, ordered by expected payoff. Costs are measured on a
PSP-3008 at 333 MHz [measured: PSP-3008, PSPBench] unless noted.

| # | Look for (grep / log / profiler signal) | Measured cost | Fix |
|---|---|---|---|
| 1 | No real clock in the log; `scePowerGetCpuClockFrequency` trusted; numbers compared across runs | ARK "443" = ~454 MHz while the getters say 333; every number x1.37 | timed CPU loop in every log header (PSPBench `gebench/clock.c`: 30.2 ms = 333, 22.1 ms = "443") |
| 2 | No CPU-vs-GE verdict; `sceGuSync` tail or `sceGeDrawSync(1)` polling read as "GE time"; `sceGuSignal` per-pass times | polling reads 0 % while a CPU-starved GE is 15-47 % busy; signals fire up to 1.3 ms early | gesamp frame replay (within 1 point) + the three stall-address wraps (`references/optimization-profiling.md` section 5). Most ports profiled were CPU-bound: do this before any GE work |
| 3 | `sceGumLoadIdentity/Translate/Rotate*` per object or instance | 18 us of CPU per object (plain libpspgum; 1000 objects = 18 ms) | own matrices + `sceGuSetMatrix`, or bake static objects into packets and `sceGuCallList` (0.12 us) |
| 4 | `GU_INDEX_8BIT/16BIT`, a non-NULL index argument in `sceGu(m)DrawArray` | indexed vertex fetch 5 M/s from RAM; an indexed list 19x slower than strips | non-indexed strips, converted offline |
| 5 | `sceGuTexImage` / `sceGuClutLoad` count per frame, rebinds of the same texture, no sort | 6.5-7 us of GE per bind (TFLUSH refill); CLUT 0.7-1.3 us; skipping TFLUSH draws the old texture | sort by texture, skip redundant binds; T4 palettes on chip via CSA (0.007 us) |
| 6 | Triangles per draw (counter) | 2 triangles per draw -> 7 M triangles/s; 32 -> 30 M | batch to 32+ triangles per draw |
| 7 | Vertex buffers in VRAM; vertex type flags | VRAM vertices -30..-44 %; s8 positions from RAM ~20 M vertices/s; f32 normal -30 %; 1 skin weight -33 %, 4 -77 %; all-float vertices 11.8 vs 22.7 M triangles/s | vertices in RAM, s16 position, u8 UV, 16-bit colour, 2 weights or fewer (or bake) |
| 8 | `double` in hot code: `psp-objdump -d x.elf` and look for calls to `__adddf3` / `__muldf3` / `__divdf3` | a soft-float library call per operation (one PC-client port: 5633 call sites) | `float`, `-Wdouble-promotion` |
| 9 | Big 16/32-bit or DXT textures, linear layout (`sceGuTexMode(..., 0)`), no mipmaps on distant or tiled surfaces | 256x256 T8 270 Mpix/s vs 8888 49, DXT1 43; linear -44..-65 %; no mipmaps at 4 texels/px -95 %; a mip chain at 1:1 -46 % | swizzled T4/T8, mipmaps on far surfaces (LOD bias +0.5 near), textures in VRAM |
| 10 | CPU reads/writes of VRAM during the frame (uncached `0x44...` pointers, `memcpy` into VRAM, read-backs) | the GE drops to 20-26 %, fill to 10 %; uncached VRAM reads 35-45 MB/s | `sceDmacMemcpy` (the GE keeps 75-79 %), or touch VRAM while the GE is idle |
| 11 | libc `memcpy` / `memset` on big blocks | memcpy ~100 MB/s, memset 175 | DMAC from 64 KB, VFPU `sv.q` write-buffer copies up to 16 KB |
| 12 | `fopen` / `sceIoOpen` count in load and streaming paths, probes for optional files, `fseek` + `fread` with a big `setvbuf`, unaligned read buffers, `sceIoReadAsync` without `sceIoChangeAsyncPriority` | an open 15-18 ms (a miss too); `fseek` through a 256 KB buffer 7-9x; odd buffer 6x; async overlap 0 % | one archive and one handle, 64-256 KB reads into 64-byte-aligned buffers, async priority above the caller |
| 13 | `fflush` / `fprintf` / `sceIoWrite` in per-frame paths | one engine: logging took 42 s of a 340 s run, worst write 1.58 s [measured: PSP-3000] | RAM log, one write at the end or on a crash |
| 14 | Fog on fill-bound textured surfaces | -41 % fill (free untextured) | fog only where it shows |
| 15 | `PSP_HEAP_SIZE_MAX()` / `PSP_HEAP_SIZE_KB(-1)`; relative paths without `sceIoChdir` | stdio hangs, thread stacks and opens fail (`0x80020190`); `0x8002032C` (no current directory) under ARK | `PSP_HEAP_SIZE_KB(-4096)` plus `PSP_HEAP_THRESHOLD_SIZE_KB(4096)` (modern pspsdk reserves only the threshold, default 512 KB, for ANY negative size); `sceIoChdir(<folder of argv[0]>)` at boot |
| 16 | Crash/freeze-only class: one vertex buffer shared by instances, no data-cache write-back before publishing, a VRAM texture slot rewritten while drawn | wrong pose, garbage or a freeze, on hardware only | the traps below and `references/real-hw-gotchas.md` |

The PSPBench numbers live in `references/optimization-profiling.md` (GE, offload), `references/rendering.md` (vertex
formats), `references/memory-map.md` (memory) and `references/file-io-memory-stick.md` (Memory Stick). One known
GE-bound case: a map engine's small 1510-object map ran at frame = GE time + 2.7 ms [measured: PSP-3008, one port] -
so the verdict in row 2 is a measurement, never an assumption either way.

## Measured numbers that change decisions (PSP-3008 at 333, PSPBench)

- Geometry ceiling ~33 M vertices/s (s8/s16 positions; f32 31.1): 34.3 M culled strip triangles/s, 32.7 M visible
  2 px triangles/s with vertices in main RAM. **Vertices in RAM, textures in VRAM**: VRAM vertex fetch competes with
  framebuffer writes (-30..-44 %), but s8 positions from RAM run at only ~20 M vertices/s (3-byte stride): use s16.
- Vertex format: u8 UV and 16-bit colour are free; u16 UV -9 %, f32 UV -20 %, 8888 colour -7 %, s8/s16/f32 normal
  -9/-7/-30 %, 1 skin weight -33 %, 4 weights -77 %. s8 positions crack seams (step = box/254). Table:
  `references/rendering.md` "Vertex formats".
- Per draw ~0.2 us of GE (batch 32+ triangles); a texture rebind ~6.5 us; on the CPU, `sceGum*` translate + rotate
  18 us per object against 0.12 us for a CALL of a prebuilt packet.
- **ARK "443" runs CPU and Media Engine at ~454 MHz, bus and GE at ~227** ("333" is really 330-331 MHz); every GE,
  CPU and memory number scales x1.37-1.39, Memory Stick I/O less (x1.15-1.29). The getters still say 333/166, and ARK's
  fixed `cpuclock` makes `scePowerSetClockFrequency` return 0 without changing anything. A full engine died at "443"
  on the same console: design for 333 and print a timed-loop clock in every log. `references/overclocking.md`.
- **Media Engine clock = the PLL**, not the CPU divider (331 MHz at 333/166 while the main CPU runs 164); same
  latencies as the main CPU (dependent `add.s` / `mul.s` 5 cycles). Coherency is entirely yours: without an
  invalidate 1024 of 1024 words read stale, and two cores writing one 64-byte line lost every main-CPU word. Handoff
  0.35 us when both cores spin, ~220 us when the main CPU polls with `sceKernelDelayThread`.
  `references/media-engine.md`.

## The traps that cost the most

- **Vertices and textures the GE reads by pointer must stay untouched until the GE has drawn them.** The CPU runs
  ahead of the GE on hardware; PPSSPP executes lists almost synchronously. A shared skinning buffer drew every
  character with the last pose, on hardware only; copying texels into a VRAM slot the GE was still reading froze the
  console [measured: PSP-3000]. Per-instance buffers, double buffering, or a GE sync.
  `references/real-hw-gotchas.md`.
- **Write back the data cache, then publish the pointer.** A loader thread calls
  `sceKernelDcacheWritebackRange(buf, n)` and only then stores the pointer the main thread or the GE will read
  [public: pspsdk pspkernel.h; practice].
- **GE math is float24.** Matrices and float inputs keep 16 significant bits, so big world coordinates make the scene
  tremble while the camera moves. Render camera-relative, on every draw path [public: PPSSPP GE docs; measured].
  `references/rendering.md`, `references/ge-arithmetic.md`.
- **The GE has no X/Y clipping.** A primitive with a vertex outside the 4096-pixel screen window after the viewport
  transform is dropped whole; only the near plane clips [public: PPSSPP GE docs]. Tessellate or clip big triangles on
  the CPU; the tessellation size and the near plane are one setting.
- **s16 vertex positions are normalised** (value / 32768) in 3D transform mode: pair every s16 buffer with a scale
  matrix, or the scene collapses into a speck [public: PPSSPP GE docs; measured].
- **Vertex colour is `0xAABBGGRR`.** A baker that packs RGBA the other way round renders dark models with alpha
  holes, and all-white test data hides it because white is a palindrome [measured].
- **16-bit texture coordinates are unsigned.** Zero-centring UVs puts half the vertices across the wrap seam and
  triangles interpolate the long way round (stripes on tiled ground). Rebase into the window, cap tiling at pack
  time [measured]. Float UVs have no window and work if every vertex component is aligned to its own size (a
  misaligned packer is what "explodes"), at -20 % vertex rate untextured, -9 % textured [measured: PSP-3008,
  GEBENCH]. `references/textures-uv.md`.
- **Thread stacks come from the user partition, not from your heap**: a thread created after boot fails with
  `0x80020190` while the log shows megabytes of free heap [measured]. Reserve early. `references/memory-map.md`.
- **The 64 MB mode is a request.** `PSP_LARGE_MEMORY = 1` sets `MEMSIZE` in PARAM.SFO; custom firmware decides at
  launch, and a slowly mounting memory stick made one console fall back to its stored "off" setting and 24 MB
  [measured: PSP-3000; public: ARK-5 source]. Check free memory at boot and say what to fix instead of crashing.
- **GCC deletes `malloc(n); if (p) free(p);` probes**, so an "is there room?" check always says yes. Touch the block
  through a volatile pointer [measured].
- **Memory-stick opens are the expensive part**: 15-18 ms per open or stat, hit or miss, at 333 (`fopen` adds only
  0.08 ms; one engine's own path measured ~34 ms in a ~1700-entry folder), while bytes stream at 16.2 MiB/s in
  64-256 KB requests (18.6 MiB/s is the ARK "443" figure) and a random small read costs ~1.5-2.6 ms
  [measured: PSP-3000; PSP-3008, PSPBench MSBENCH]. The "5-15 ms seek" folklore is a UMD figure. One archive per
  region; few, long-lived handles; at most ~8 open files. `references/file-io-memory-stick.md`.
- **Texture format and placement decide GE speed, not the 8 KB cache size**: swizzled T4/T8, mipmaps on anything
  minified, vertices in main RAM and textures in VRAM, few rebinds, no index arrays on hot paths
  [measured: PSP-3008]. Measured costs: `references/optimization-profiling.md` section 10.
- **A file's size is recorded on close.** A log that is only flushed is empty after a crash: open, append, write,
  close for every commit, and buffer the log in the main loop so it does not become the bottleneck [measured].
- **Heap-lock contention**: a worker inside `malloc` and the main thread inside `free` stall each other; allocate and
  free streaming memory on the worker [measured].
- **Strict-priority scheduler**: a "polite" lowest-priority loader starves under load while the player outruns the
  world; raise it while the game waits for data [measured]. `references/streaming-architecture.md`.
- **Threads that touch the VFPU need `PSP_THREAD_ATTR_VFPU`** [public: pspsdk pspthreadman.h]; without it the state
  is corrupted across context switches, invisibly in PPSSPP. `references/vfpu-math.md`.
- **Exit in a fixed order** (audio and Media Engine, GE list, timers, kernel modules with an exported `module_stop`,
  then `sceKernelExitGame`), logging each step first; power-offs after exit are kernel hangs [measured].
  `references/power-exit-sleep.md`.
- **Overclock only through the custom firmware's documented call, at the first line of `main()`**; own clock-register
  writes switched the console off every time [measured: PSP-3000]. `references/overclocking.md`.
- **USB copies to the console drop silently**: copy file by file, hash both sides, eject safely, repair the stick's
  file system after an interrupted copy [measured]. `references/file-io-memory-stick.md`.

## Proving a change worked

You cannot step through a retail PSP, the emulator's numbers are fiction, and a hard freeze eats the buffered tail
of the log. The instrument is the only channel you have. Details and the incidents behind each line:
`references/instrumentation.md`.

- Build the instrument before the fix. "It reads zero" is not acceptance when zero also means "the code never ran":
  give the instrument a distinct state for every way it can fail.
- Test a test by breaking the thing on purpose and watching it go red. A fixture with one element cannot test a loop.
- A probe must touch what it claims to measure; a result equal to the bound of its own search range is not a
  measurement.
- Split a counter that can be bumped for two reasons.
- Decide speed questions on the device with a control and a control-again, or with variants interleaved inside one
  run and a confidence interval; one to three runs per arm separate nothing when a fault rate is 10-30 %.
- Every request for a hardware run is a numbered list: what to press, how long, what not to touch, which file to bring
  back, what success looks like by eye. "Closed" is a word about a run, with its build number, not about a change.

## Selecting external implementations and port tools

When comparing PSP engines, renderers or SDK forks, read the
[implementation source map](references/psp-ecosystem.md). It records ten pinned
repositories, concrete command/cache/skin paths, licence boundaries and important
implementation gaps. Compare with the consumer's existing paths before adding a
second abstraction or ME owner. These are source observations, not hardware wins.

[SandstonePSPTools](https://github.com/SandstoneDev/SandstonePSPTools) is an optional
crash-diagnostics and frame/GE profiling toolkit for homebrew ports. The source map
explains its matching PRX, callback, C++17 and licence requirements; read those before
integrating it. Keep performance acceptance on physical PSP.

[PSPBench](https://github.com/SandstoneDev/PSPBench) for the raw data and benchmarks behind the PSP-3008 numbers:
GE throughput and cost model, textures and fill, GE-load sampling, memory copies and bus contention, Memory Stick,
and stock vs ARK "443", with logs, screenshots and the source of each test EBOOT.

## Reference files

Read the one that matches the current step. Each is self-contained and ends with its public sources.

- `references/build-toolchain.md` - installing pspdev on Linux, macOS and Windows (WSL), legacy vs modern psp-gcc, the
  Makefile, the import-stub trap, heap and module macros, deploy, PPSSPP and PSPLink loops.
- `references/packaging-eboot.md` - EBOOT.PBP and PARAM.SFO layout, ICON0/ICON1/PIC0/PIC1/SND0, SND0 encodings tested
  on hardware.
- [Homebrew ISO and saves](references/iso-saves.md) - writable state, native saves and hardware checks.
- `references/memory-map.md` - 32 vs 64 MB models, partitions, the 64 MB mode and how to detect it, the volatile
  partition, VRAM, uncached mirrors, stacks, pools instead of heap.
- `references/rendering.md` - sceGu/sceGum, framebuffer, depth, passes, vertex formats, display-list safety,
  camera-relative rendering, seams, sprites, 2D passes.
- `references/textures-uv.md` - texture formats, swizzle, CLUTs, mipmaps, the texture cache, the unsigned-UV trap,
  texture fetch cost.
- `references/ge-arithmetic.md` - the GE's arithmetic and raster rules as measured on hardware by the PPSSPP team.
- `references/vfpu-math.md` - VFPU special functions, accuracy, timing, threads, safe inline assembly.
- `references/media-engine.md` - using the second CPU: takeover vs task injection (MIST), start-up, cache protocol,
  no libc, sleep, qualification, what paid off on hardware (audio, GE-list preparation), measured clock (= the PLL),
  latency, bandwidth, coherency and handoff costs, numbers you may quote.
- `references/audio.md` - sceAudio channels and SRC, mixer threads, decoding vs card contention, music streaming.
- `references/movies-mpeg.md` - playing PSMF movies with the open sceMpeg API.
- `references/real-hw-gotchas.md` - every "fine in PPSSPP, freezes on the PSP" hazard and its fix.
- `references/power-exit-sleep.md` - exit callbacks, exit order, suspend/resume, power-offs.
- `references/overclocking.md` - official clock range, custom-firmware clock call, crash-safe stepping, risks.
- `references/file-io-memory-stick.md` - memory-stick costs, open-file limit, crash-safe logs, USB copy hygiene.
- `references/streaming-architecture.md` - region chunks, async loader, atomic residency, eviction, priorities.
- `references/port-self-audit.md` - the step-by-step self-audit of a port with SandstonePSPTools (sprof + gesamp
  frame replay) and PSPBench: instrument, measure fixed scenes, decide CPU- vs GE-bound, levers in payoff order (cache
  final GE lists, move vertex work to the GE, the Media Engine, memory-bound CPU, clock), report template. Pairs with
  `scripts/port_audit.py`, a read-only source scanner.
- `references/optimization-profiling.md` - CPU-vs-GE verdict, per-phase profiler, measuring the GE correctly,
  hardware counters, measured GE throughput, texture/fill costs and CPU vs VFPU vs GE offload, the levers that worked
  and the ones that did not.
- `references/instrumentation.md` - instrument-first method, mutation testing, hardware A/B design.
- `references/debug-tools.md` - PSPLink, gdb, PPSSPP's debugger, exception handlers, crash logs.
- `references/physics-port.md` - porting a commercial-engine-class physics system: sub-steps, collision economics.
- `references/recompiled-port-lessons.md` - whole-game recompiled ports: verify the clock, drawn vs game frames,
  profile the drawn frame first, GE-vs-CPU bench, proving natives, card chains and PSPLink runs.
- `references/porting-pc-codebases.md` - bringing a PC C++ codebase up on the PSP without rewriting it.
- `references/external-peripherals.md` - which channels (Wi-Fi, USB, remote port) connect a PSP to your own hardware.

## Keeping this skill alive

When a PSP lesson is learned the hard way, add it to the matching reference with the symptom, the cause, the fix and
the number. Two rules for what goes in:

1. **Every fact has a source tag**, and the source is public (open-source code, public documentation, a public article
   or forum post, with a link) or your own measurement (model, firmware, what was measured). Say whether a number is
   documented or measured: they fail differently and age differently.
2. **Never copy or paraphrase console-maker SDK documentation or headers**, even when they are on your disk. If a
   fact is known only from there, leave it out or measure it yourself.
