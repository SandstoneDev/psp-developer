# Port self-audit: measure, decide, fix

A procedure for finding out where a PSP port's frame goes and what to change first, with two free tools built for
exactly this:

- **SandstonePSPTools** (https://github.com/SandstoneDev/SandstonePSPTools): `sprof` (CPU zones, frame phases,
  counters, Perfetto captures) and `gesamp` (GE load: polling plus exact frame replay; the PSP has no GE-busy counter).
  Read its integration requirements and licence before adding it to a project
  ([psp-ecosystem.md](psp-ecosystem.md)).
- **PSPBench** (https://github.com/SandstoneDev/PSPBench): the reference costs every verdict below is compared with,
  measured on a PSP-3008 (`docs/REPORT.md`, `docs/OBSERVATIONS.md`, raw logs in `results/`).

Before reading any code, `python scripts/port_audit.py <source dir>` lists the source patterns with a measured cost
(read-only; `--all` adds the info level, `--json` for tools). Its findings are places to look, not a verdict.

Rules that make the result worth anything:
- **Real hardware only.** PPSSPP shows GE load ~0 and CPU costs 2-3x off; use it only to check that the build boots
  [measured: PSP-3000, streaming map engine].
- **Real clock in every log header.** A timed dependent loop, not `scePowerGetCpuClockFrequency*`: ARK's "443" runs
  ~454 MHz while the getter says 333, and ARK's fixed `cpuclock` setting silently ignores `scePowerSetClockFrequency`
  [measured: PSP-3008, PSPBench]. PSPBench `gebench/clock.c`: 2M iterations ~30.2 ms at 333, 22.1 ms at "443".
  See [overclocking.md](overclocking.md) section 5.
- **Measure, then change one thing per build**, and compare before/after logs from the same scenes
  ([instrumentation.md](instrumentation.md)).
- Logs go to RAM and are written once at the end (one `sceIoWrite`). Never write to the Memory Stick per frame
  ([file-io-memory-stick.md](file-io-memory-stick.md) section 5).

## 1. Instrument (about an hour)

```make
SANDSTONE_TOOLS ?= third_party/SandstonePSPTools
INCDIR += $(SANDSTONE_TOOLS)/profiler
LIBDIR += $(SANDSTONE_TOOLS)/profiler
LIBS   += -lsprof -lpspgu
include $(SANDSTONE_TOOLS)/profiler/gesamp.mk   # the 3 --wrap stall-address fixes; without them the driver never reports "GE waits for CPU"
```

```cpp
// after sceGuInit
prof::init({"ms0:/PSP/GAME/MYPORT/profiles", buildId, true});   // ge = true: sprof drives gesamp's frame hooks
gesamp_config cfg; gesamp_default_config(&cfg);
cfg.replay_every = 60;                                          // exact GE ms of one frame, once a second
gesamp_start(&cfg);
const auto zLogic = prof::registerZone("logic"), zBuild = prof::registerZone("build_lists");
// per frame: prof::beginFrame(); { prof::Scope s(zLogic); ... } ...; prof::listBuilt(); sceGuFinish();
//            sceGuSync(0, 0); prof::geDone(); present; prof::endFrame();
// counters:  prof::count(prof::Draws, n) - also binds, CLUT loads, triangles/vertices, indexed draws
// on EVERY exit path, before sceGuTerm / sceKernelExitGame:
gesamp_stop(); prof::shutdown();
```

Frame-replay rules (otherwise `status != GESAMP_REPLAY_OK`): each frame's lists end with `sceGuFinish`, signals use
`GU_BEHAVIOR_CONTINUE`, the frame clears before drawing, and the frame's lists stay untouched until the replay. An
engine that reuses its list halves inside one frame cannot replay; then sum send -> FINISH per list and call it an
upper bound. Zone the big CPU blocks of *your* engine: game logic, geometry conversion, list building, skin/light,
audio, streaming. Unzoned time is unexplained time. Why polling alone is not enough and why the stall-address fix
exists: [optimization-profiling.md](optimization-profiling.md) section 5.

## 2. Measure

- 333 first (ARK `cpuclock` off or 333), then optionally ARK "443" with the clocks kept.
- 3-5 fixed scenes: heaviest, normal gameplay, menu/UI, loading. Same position and camera, no input if possible.
- Per scene: 120 warm-up frames, then at least 300 frames; report median, p95, max.
- Per scene log: frame ms, CPU ms (logic + list build), GE-wait ms, vblank ms, **GE ms by frame replay** and its share
  of the frame, polling `busy_pct`, draws, texture binds, CLUT loads, triangles/vertices, indexed or not; the top-5
  CPU zones of the heaviest scene.

## 3. Decide: what bounds the frame

frame ~ CPU + GE-wait + vblank-wait.

| Signal | Verdict | Go to |
|---|---|---|
| vblank-wait large at the target fps | frame-capped: you have headroom | nothing, or raise the target |
| GE replay at or above ~80 % of the frame, CPU waits for the GE | **GE-bound** | section 5 |
| CPU at or above ~80 % of the frame, GE replay small, GE-wait ~0 | **CPU-bound** | section 4 |
| both large | mixed: overlap them (CPU builds frame N+1 while the GE draws N), then sections 4 and 5 | |

Polling (`busy_pct`) is right only when the GE is the wall: a CPU-starved GE reads near 0 % by polling while the replay
shows 15-47 % [measured: PSP-3008, PSPBench GESAMPV]. Trust the replay. Of the ports profiled so far most were
CPU-bound with the GE at 7-18 %; one 2D port was GE-bound on one level (33 of 36.6 ms) and one map engine was GE-bound
on a small map [measured: PSP-3000/3008, several ports]. Measure, never assume.

## 4. CPU-bound: levers in payoff order

1. **Stop redoing per-frame work that does not change.** Convert each mesh once into GE-ready vertices + a command
   sub-list and call it with `sceGuCallList` (0.12 us per packet) [measured: PSP-3008, GEBENCH]. Symptom: a zone that
   converts, "instances" or decodes geometry every frame. Trap: a cache that stores *decoded source data* still pays
   the vertex write and the list build every frame; one RenderWare port hit 91-99.97 % in such a cache and gained
   only 1.6 % [measured: PSP-3008, RenderWare port]. Cache the *final* GE data. Animated parts (skinned characters)
   are the exception: give them to the GE (next item).
2. **Give vertex work to the GE.** It skins (up to 8 bones per draw), lights, transforms and morphs in hardware, and in
   a CPU-bound port it sits idle. GE cost per vertex in RAM: directional / point light 21 / 100 ns, skin 1 / 2 / 4
   weights 31 / 74 / 159 ns, morph 2 / 4 targets 14 / 42 ns; a 4-weight skinned vertex still runs 5.3 M vertices/s
   (7.3 at "443") - a whole frame of characters is a few ms of GE [measured: PSP-3008, GEBENCH]. CPU vs VFPU vs GE per
   1000 vertices at 333 (CPU us scalar / VFPU / GE path as CPU us + GE us): transform 428 / 229 / 1.9 + 32; 4-bone
   skin 1143 / 569 / 2.3 + 188; 4 lights 2570 / 1018 / 2.5 + 272; a "character" (4 bones + light + transform)
   1978 / 844 / 2.6 + 261 [measured: PSP-3008, PSPBench GEBENCH offload suite]. The VFPU halves the CPU cost; the GE
   removes it and spends 3-8x less time itself. Rebuilding a 1024-vertex mesh every frame vs calling its prebuilt
   list: 434 us vs 0.81 us of CPU (x534). A RenderWare-style skin has at most 4 weights but more than 8 bones per
   model: split meshes into triangle groups using 8 bones or fewer (the GE's matrix palette) when you build the
   cached block [practice]. One port's CPU skin + light cost 24.9 ms per frame [measured: PSP-3000, large 3D game port].
3. **Give whole jobs to the Media Engine.** A second core at the full PLL clock (331 MHz at 333, 454 at "443"; it
   keeps the PLL even when the main CPU is divided down) [measured: PSP-3008, PSPBench MEBENCH]. Proven offloads in
   one port: audio mixing (-5.8 ms), list building (-3.2 ms), skin/light records (24.9 -> 5.4 ms)
   [measured: PSP-3000/3008, large 3D game port]. Start it once (~0.5 ms), hand work over by spinning on uncached flags
   (0.35 us round trip; a `sceKernelDelayThread` poll costs ~220 us), and follow the coherency rules (no snooping:
   the consumer invalidates, the producer writes back, never share a 64-byte line). Needs kernel access:
   [media-engine.md](media-engine.md).
4. **The CPU waits for memory.** If the CPU's performance counters show CPI above ~1.5 or more than ~25 % memory
   stalls (one port: CPI 2.07, 37 %): a DDR miss costs ~218 ns (72 cycles) and the 16 KB D-cache has no
   hit-under-miss. Pack hot data tightly and walk it in order, split structures by use, prefetch, never read uncached
   memory in loops (6x slower), copy big blocks with `sceDmacMemcpy` or the VFPU instead of newlib `memcpy`
   (~100 MB/s) [measured: PSP-3008, MEMBENCH] ([memory-map.md](memory-map.md) section 8,
   [optimization-profiling.md](optimization-profiling.md) section 6).
5. **Clock.** ARK "443" (~454 MHz) speeds CPU, ME, GE and RAM x1.37-1.39 [measured: PSP-3008, PSPBench]. It is the
   player's setting; battery cost and long-run stability are yours to test ([overclocking.md](overclocking.md)).
6. **Draw-call overhead** last: `sceGu*` 0.1-0.2 us per call; the `sceGum*` matrix stack 18 us per object (build your
   own matrices); batch to 32 or more triangles per draw; sort by texture (~6.5 us of GE per bind)
   [measured: PSP-3008, GEBENCH].

## 5. GE-bound: levers

- **Fill:** swizzled T4/T8 textures (256x256 T8 270 Mpix/s vs 16-bit 89, 32-bit 49, DXT 40-43), mipmaps on distant
  surfaces, no fog on fill-heavy textured layers (-41 %), fewer full-screen layers and less overdraw. Find the
  expensive draws by turning layers off one at a time and re-running the frame replay [measured: PSP-3008, GEBENCH].
- **Vertices:** no indices (an indexed list is 19x slower than strips), vertices in RAM not VRAM, s16 position, u8/u16
  UV, 16-bit colour, no float normals (-30 %), 2 skin weights or fewer where possible (4 = -77 %)
  ([rendering.md](rendering.md) "Vertex formats").
- **Binds:** sort by texture, skip redundant binds (each ~6.5 us of GE: the texture-cache refill after TFLUSH), T4
  palettes switched on chip via CSA (0.007 us) ([textures-uv.md](textures-uv.md)).
- Tiny 2D quads: `GU_SPRITES` (2x faster at 8x8, 20 % slower at 64x64) [measured: PSP-3008, GEBENCH].

## 6. Report template

```markdown
# GE load report: <port> - <date>
## 1. Build and conditions   (build/commit; console model + fw + CFW; real clock from the timed loop; gesamp version, period, replay_every, stall-fix yes/no; log paths)
## 2. Per-scene table (333, median [p95])
| Scene | Frame ms | fps | CPU ms | GE-wait ms | Vblank ms | GE ms (replay) | GE % (replay) | busy_pct | Draws | Binds | CLUT | Tris/verts | Indexed |
## 3. Verdict per scene   (CPU / GE / capped - one line each with the number that proves it)
## 4. Top-5 CPU zones of the heaviest scene   (zone, ms, % of frame)
## 5. PSPBench rule check   (rule, file:line, broken?, expected gain in ms for THIS frame)
## 6. What could not be measured and why
## 7. Raw data   (CSV lines the table is built from)
```

Write numbers, not impressions; "not measured" plus the reason when something is missing. Then pick the first lever
from section 4 or 5 that matches the verdict, build it alone, and re-run the same scenes.

## Sources

- SandstonePSPTools (sprof, gesamp, `gesamp.mk`): https://github.com/SandstoneDev/SandstonePSPTools
- PSPBench (GEBENCH incl. the vertex-format and offload suites, GESAMPV, MEMBENCH, MEBENCH, `gebench/clock.c`):
  https://github.com/SandstoneDev/PSPBench
