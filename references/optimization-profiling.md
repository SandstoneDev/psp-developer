# Optimization and profiling: find the wall before you push on it

A PSP frame is limited by one of three things: the main CPU, the GE, or the vblank wait (you are
already done and idle). Which one it is depends on the program, and the emulator cannot tell you.
Measure on the device first, then pick levers. Discipline for proving a change on hardware is in
[instrumentation.md](instrumentation.md).

Tags `[measured: PSP-3008, GEBENCH]`, `GESAMPV` and `MEMBENCH` refer to PSPBench v1.0
(https://github.com/SandstoneDev/PSPBench): one PSP-3008 (TA-095v2), firmware 6.61 with ARK, at 333/166 MHz unless
a number says "443" (ARK's "443" setting: CPU and Media Engine at ~454 MHz real). Raw logs and sources are in
that repository.

## 1. Both walls happen: two measured cases

**Case A - GE / fill bound (a streaming 3D map engine).**
- GE time on hardware was tens of ms per frame, above 150 ms in dense, overdrawn scenes
  [measured: PSP-3000, streaming map engine]. The same frame showed ~13 us of GE time in PPSSPP and
  30-48 ms on the device [measured: PSP-3000, streaming map engine].
- The GE also pays per triangle, not only per pixel: ~0.455 us per triangle on props, from three
  scene points on one straight line [measured: PSP-3000, streaming map engine]. Triangle count, LOD
  and far-layer simplification move GE time too.
- Rendering the world to a smaller target and upscaling took GE time from 21.9 to ~13 ms and the
  frame rate from 24 to 27-30 fps [measured: PSP-3000, streaming map engine] (section 10).

**Case B - CPU / memory bound (a large recompiled game).**
- Scripted outdoor runs took 55-62 ms per frame. The GE was not the limit: real GE time 6.4 ms
  (interior) to 12.7 ms (outdoor route), CPU wait for the GE at the flip 0.7-1.0 ms
  [measured: PSP-3000, recompiled game].
- The CPU retired ~161 M instructions per second at CPI 2.6-2.9, about half of the busy cycles
  stalled on memory (~80 cycles per miss), and the profile was flat
  [measured: PSP-3000, recompiled game] (section 6).

| Part of the frame, ms | Driving | On foot |
|---|---|---|
| Whole frame | 61.9 | 55.7 |
| 3D back-end (native draw path) | 17.4 | 17.2 |
| Render-list walk (translated) | 14.1 | 13.3 |
| Game logic (translated) | 14.6 | 13.2 |
| Effects / HUD | 9.2 | 8.5 |
| Runtime / system | 4.1 | 2.7 |
| Streaming | 2.4 | 0.7 |

[measured: PSP-3000, recompiled game]. Floor with every visual cut and no traffic: 50.6 ms
(19.8 fps). Halving the population density saved 18.6 ms; one moving actor cost ~1 ms (logic,
animation, draw) [measured: PSP-3000, recompiled game]. The large remaining levers changed the game
(density, draw distance, detail), so they were offered to the user as options [practice].

Lesson: a homebrew renderer with simple logic tends to hit the GE; a big ported or translated code
base tends to hit the CPU. Do not assume either - measure [practice]. Since the GE could be measured
properly (frame replay, section 5), most ports profiled on hardware spent most of their frame on the
CPU: the streaming map engine of case A ~60 % CPU in a later 41 ms frame, another port CPU-bound on its full
map, a 2D port capped by vsync with the GE nearly idle [measured: PSP-3000/3008, several ports]; and a
synthetic GTA-like frame needs only 3.7 ms of GE time (section 10). The counter-example is real too: that
other port's small 1510-object map ran at frame = GE time + 2.7 ms [measured: PSP-3008, one port]. The
step-by-step audit that turns this into a verdict and a lever list is [port-self-audit.md](port-self-audit.md).

## 2. The emulator gives booleans, not costs

- PPSSPP's GE cost is close to zero, so a PPSSPP profile always looks CPU bound
  [measured: PSP-3000, streaming map engine, vs PPSSPP].
- Its CPU numbers were ~2.5x optimistic, and relative costs differ too: rewriting `sceGum*` calls as
  direct `sceGuSetMatrix` measured -67 % in the emulator and ~-10 % on hardware
  [measured: PSP-3000, streaming map engine].
- It has no cache model: a 13-20 KB native path called between pieces of game code cost 13.5 us per
  mesh in PPSSPP and 55 us on the device [measured: PSP-3000, recompiled game].
- Accessing the hardware counter registers crashes it [measured: PPSSPP, recompiled game].

Use PPSSPP for "does it run / render / crash"; take every number from the device
([instrumentation.md](instrumentation.md) section 1).

## 3. Frame model and the vsync trap

Split one frame (end of previous frame -> end of this one) into:
- `build`: update + display-list build, up to `sceGuFinish`;
- `ge_tail`: the `sceGuSync` wait. In immediate (direct) mode the GE runs while the CPU builds, so
  this is only the tail of the GE work; a shrinking tail can mean the CPU got slower [derived];
- `vbl`: vblank wait + swap.

Compare **work = frame - vsync wait**, never raw frame time. At 60 Hz with vsync, 37 ms and 45 ms of
work both show as a 50 ms frame [derived], so "turning X off didn't change the frame" proves
nothing. A conclusion "it's fill, not triangles" was once read off vsync-quantized frame times and
was wrong (the per-triangle cost in section 1 was found afterwards) [measured: PSP-3000, streaming map engine].

CPU load per frame: `1 - delta(idleClocks) / delta(frame)` from `sceKernelReferSystemStatus`
[public: pspsdk src/user/pspthreadman.h]; it works in user mode on a retail unit
[measured: PSP-3000, PC game client port].

## 4. Per-phase profiler with a bottleneck verdict

Instrument the frame into phases and log a summary each interval (dev build, rare flush):
- `collect` (cull / frustum / distance scan), `sort`, `req` (streaming requests), `draw` (list build
  + draw calls), `cpu_us` (whole CPU frame), `ge_us` (GE time, see section 5), streaming health
  (miss %, evictions per frame, hitch %).
- Print a verdict so the fix is obvious [practice]:
  - hitch % high -> STREAMING (prefetch radius, budget, coalesced reads);
  - `ge_us` dominant (device only) -> GE / FILL (draw distance, overdraw, screen coverage, triangles);
  - `draw` >> `collect` -> CPU-DRAW (fewer instances, precomputed matrices, fewer submeshes);
  - many culled but slow -> CPU-CULL (cull whole cells before instances);
  - else -> balanced.
- Headroom check: if `cpu_us + ge_us` is far under the budget (say 3 ms of 33 ms), you are vsync
  capped and the biggest phase is not a bottleneck. Spend the headroom instead [practice].
- At boot, log CPU / bus MHz (`scePowerGetCpuClockFrequency`, `scePowerGetBusClockFrequency`
  [public: pspsdk src/power/psppower.h]), free heap (`sceKernelMaxFreeMemSize`,
  `sceKernelTotalFreeMemSize` [public: pspsdk src/user/pspsysmem.h]) and the budgets you derived.

### Zones on the device

- Clock: `sceKernelGetSystemTimeLow` (1 us) [public: pspsdk src/user/pspthreadman.h]. It is a
  syscall: calling `sceKernelGetSystemTimeWide` 2-4 times per instance added whole milliseconds to
  the phase it measured [measured: PSP-3000, streaming map engine]. Time per phase or pass, never per
  instance.
- Integer microseconds only. Soft-float double timing in hooked calls, plus a fixed 1-in-16 sample
  that aliased with a repeating call pattern, inflated some per-call costs 100-1000x
  [measured: PSP-3000, recompiled game]. Sample short hot functions with a hashed 1-in-N choice,
  never a fixed stride.
- One clock per thread (or per coroutine) so switches do not leak time into the wrong zone; account
  per caller edge; count recursion once.
- Report the profiler's own cost in every run: 3.2-4.4 ms per frame for a full zone set
  [measured: PSP-3000, recompiled game]; a text overlay cost ~2.5 ms of CPU itself
  [measured: PSP-3000, PC game client port]. Give it its own zone, switch it off for clean numbers,
  keep profiling builds in their own A/B folder.
- Parse explicit fields from logs: a script that read a 50 Hz log as 60 Hz overstated fps by 20 %
  [measured: PSP-3000, recompiled game].

## 5. Measuring GE time correctly

The GE runs concurrently with the CPU, so most obvious timers measure something else. There is no
hardware GE-load counter: the profiler block (section 6) counts CPU events, and uOFW's GE driver has
no such register [public: PSPTEK, PSP Profiler; uofw src/kd/ge].

- `sceGuSync` after `sceGuFinish` measures only the **tail**: in one engine 27 ms of tail against
  ~41 ms of GE execution [measured: PSP-3000, streaming map engine].
- **Time GE work with a baked list.** Build the display list once, call it, measure until `sceGuSync`
  returns. Rebuilding the list inside the timed region measures the CPU, not the GE
  [measured: PSP-3008, GEBENCH].
- **Signal / finish timestamps.** `sceGuSignal(mode, id)` plus `sceGuSetCallback(GU_CALLBACK_SIGNAL /
  GU_CALLBACK_FINISH, fn)` [public: pspsdk src/gu/pspgu.h]; the lower layer is `sceGeSetCallback`
  [public: pspsdk src/ge/pspge.h]. The callbacks run in interrupt context: store a timestamp, nothing
  else. **A SIGNAL fires when the command reader fetches it, not when the primitives before it are
  drawn; FINISH fires when drawing is done.** In a list SIGNAL -> 24 large quads -> SIGNAL -> FINISH
  the second signal arrived ~1.3 ms before the quads were finished, in two runs
  [measured: PSP-3008, GESAMPV]. So signal -> next signal is a *fetch* time and moves fill-heavy work
  into the next pass; only first signal -> FINISH is a GE time. (An earlier version of this file read
  a pass as max(CPU build, GE execution); that holds only for passes much longer than the reader's
  lead below.) Never call `sceGuSync` mid-list to "measure".
- **The command reader runs ~1.35 ms ahead of the pixels** (18-21 large quads), in two runs
  [measured: PSP-3008, GESAMPV]. Everything read from the GE's command side (`sceGeGetCmd`, the list
  address) says what was fetched, not what is being drawn. GE time per mesh taken from the vertex
  address was right for two vertex-limited meshes (58.0 % true, 57.2-58.5 % sampled) and wrong once
  fill-bound draws were in the mix (strips' share 36.3 % true, 99.6 % attributed)
  [measured: PSP-3008, GEBENCH and GESAMPV].
- **Serial replay (the reliable number).** Build one frame's list in a capture mode, then execute
  it with the CPU waiting, optionally split by drawing category. This gave the real GE times in
  case B [measured: PSP-3000, recompiled game]. Replaying the frame's own display lists once (GE
  context saved and restored, no CPU in the loop) read +0.15 to +0.91 points above ground truth in
  all nine test cases over two runs, e.g. CPU-starved 15.51 vs 15.36 %, fill-bound 47.07 vs 46.44 %,
  with or without a SIGNAL in the frame [measured: PSP-3008, GESAMPV]. Weak case: a frame made only
  of tiny draws, where replay may read up to ~25 % low [derived from GESAMPV].
- **Polling `sceGeDrawSync(1)` measures the command reader, not the GE.** Peek mode; the state values
  are named COMPLETED / QUEUED / DRAWING / STALLING / PAUSED in [public: uofw include/ge_user.h],
  pspsdk names them differently in `PspGeListState`. On hardware it returns 2 while drawing and 0
  when done; PPSSPP returns 3 while busy and never "drawing" [measured: PSP-3008 vs PPSSPP, MEMBENCH;
  PSP-3000 vs PPSSPP, recompiled game], so the instrument looks plausible on one side and empty on the
  other.
  - **pspsdk programs never see STALLING.** The firmware keeps the stall address as the caller passed
    it but compares it with the GE's 29-bit list address; libgu passes the uncached form
    (`| 0x40000000`), so the two never match [public: uofw src/kd/ge/ge.c, stall.S]
    [measured: PSP-3008, GEBENCH]. A CPU-starved test read 100 % "drawing"; with the fix, 99.8 %
    waiting. Fix: link with `-Wl,--wrap=sceGeListUpdateStallAddr -Wl,--wrap=sceGeListEnQueue
    -Wl,--wrap=sceGeListEnQueueHead` and pass `stall & 0x1FFFFFFF` on to the `__real_` functions
    (PSPBench `gebench/stallfix.c`). The GE masks the address anyway, so drawing does not change.
  - That quirk fits an older result: a 1 ms poller in a recompiled game reported "drawing" 15-35 ms per
    frame and never saw a stall in 147,390 samples; its "drawing" equalled the time a list was open,
    while serial replay gave 6.4 ms (interior, sampler 15 ms) and 12.5-12.7 ms (route, sampler 28 ms)
    [measured: PSP-3000, recompiled game] [derived].
  - Even with the fix, polling is exact only when the GE is the bottleneck: idle 0 %, saturated
    99.9 %, 50 % duty 48.9-49.1 % (truth 50.8-50.9). When the CPU feeds the GE draw by draw it read
    0 % while the GE was 15-47 % busy (73 % in one mix): the reader waits for the CPU while the pixel
    unit still works. Heuristics on the command registers did not rescue it (93.6 % against a truth
    of 14.8 %) [measured: PSP-3008, GESAMPV].
  - Cost: one sample is ~23 us of CPU, mostly two context switches (the calls themselves 1.3-1.7 us).
    A sampler thread cannot wake faster than ~4.6 kHz, even with a 50 us delay; there it takes
    10.7 % of a CPU-bound loop, 2.2 % at 1 kHz; the GE's throughput does not change. Sample at 1 kHz
    from a thread above the main thread: one below it wakes only while main waits for the GE and
    reports 100 % [measured: PSP-3008, GESAMPV].
  - Treat any always-on GE busy figure as command-reader time until a serial replay agrees.
- Report the CPU's wait for the GE at the flip separately: 0.7-1.0 ms plus ~0.65 ms of mid-frame
  resyncs in case B [measured: PSP-3000, recompiled game]. An asynchronous flip with a presenter
  thread gave no gain there (+0.43 ms, 95 % interval -3.0..+2.6) [measured: PSP-3000, recompiled game].

```c
/* GE pass timing: signal + finish callbacks only store timestamps. */
#include <pspgu.h>
#include <pspthreadman.h>
#define MAX_PASS 16
static volatile unsigned int g_sig_t[MAX_PASS], g_fin_t;
static void on_signal(int id) { if (id < MAX_PASS) g_sig_t[id] = sceKernelGetSystemTimeLow(); }
static void on_finish(int id) { (void)id; g_fin_t = sceKernelGetSystemTimeLow(); }

void prof_ge_init(void) {
    sceGuSetCallback(GU_CALLBACK_SIGNAL, on_signal);
    sceGuSetCallback(GU_CALLBACK_FINISH, on_finish);
}
/* in the list, at the start of each pass: */
#define PROF_GE_PASS(id) sceGuSignal(GU_SIGNAL_NOWAIT, (id))
/* after the frame: ge_busy = g_fin_t - g_sig_t[0].
   pass i = g_sig_t[i+1] - g_sig_t[i] is a FETCH time (signals fire when read, ~1.35 ms ahead of
   the pixels): good for CPU-bound passes, misleading for fill-heavy ones. */
```

## 6. Hardware performance counters

The Allegrex has a memory-mapped profiler block, seen at 0xBC400000 from kernel mode: PROFEN (enable) followed by system-clock and CPU-clock cycle counters, stall counters (total,
internal, memory, coprocessor, VFPU), sleep, bus access, uncached / cached load and store counts,
I-cache miss, D-cache miss, D-cache writeback, COP0 / FPU / VFPU instruction counts, and a local-bus
counter at +0x50 [public: PSPTEK, PSP Profiler]. PSPTEK lists a control register with a "make the
profiler accessible in user mode?" bit [public: PSPTEK, system control registers]; treat the block as
kernel-only.

pspsdk ships helpers: `pspDebugProfilerEnable / Disable / Clear / GetRegs / Print`
[public: pspsdk src/debug/pspdebug.h, src/debug/profiler.c]. Two cautions before using them:
- `pspDebugProfilerGetRegs` reads 21 words, offsets 0x00-0x50, into a 20-field structure (the last
  word overruns it), and the field names have no "total stall" entry, so from offset 0x0C on they are
  one word off PSPTEK's table [public: pspsdk src/debug/profiler.c vs PSPTEK]. Validate names against behaviour (sleep should
  rise when the CPU idles; cycles should match the clock) before trusting a field.
- Reading the word at +0x50 killed the reading thread on a PSP-3000; words 0x00-0x4C were safe
  [measured: PSP-3000, homebrew test program].

Pattern that worked on hardware [measured: PSP-3000, recompiled game]:
- a kernel thread (in a kernel module; user code reaches it through a kernel call such as
  `kuKernelCall` [public: ARK-5 source, SystemControl kubridge]) wakes every 50 ms, reads words
  0x00-0x4C, adds 32-bit deltas into 64-bit sums;
- it sets PROFEN only if it was 0 and never resets the counters (another user of the block may be
  counting too);
- it writes a "step" breadcrumb before each register access, so a dead thread names the word that
  killed it;
- detect the emulator first and refuse (PPSSPP crashes on the block); stop the thread and restore
  PROFEN before the module unloads;
- each read through the kernel-call door cost ~65 us, so per-zone counter reads are for short
  diagnostic runs only.

Derived figures [derived from the PSPTEK counter list]:
- busy cycles = CPU cycles - sleep; instructions ~ CPU cycles - total stall - sleep;
  CPI = busy / instructions; memory-stall share = memory stall / busy;
- D-cache hit ratio = 1 - D-miss / (cached loads + cached stores);
- I-cache: lines are 64 bytes = 16 instructions [public: PSP cache how-to], so straight-line code
  that misses on every line still shows a 0.9375 hit ratio. Judge against that, not 1.0.
- misses per 1000 instructions, memory-stall cycles per miss.

Measured in a large recompiled game [measured: PSP-3000, recompiled game]: CPI 2.65-2.9; ~50 % of
busy cycles in memory stall; ~80 cycles per miss; I-cache misses 11.7-14 per 1000 instructions,
D-cache misses 5.6-8; ~161 M instructions per second at 333 MHz. Verdict rule used: >= 35 % of busy
cycles in memory stall = MEMORY-BOUND; >= 60 % retiring = INSTRUCTION-BOUND; else mixed [practice].
For comparison, a pointer chase measured one D-cache miss to main RAM at 218 ns = 72 CPU cycles and
an L1 hit at 9.8 ns [measured: PSP-3008, MEMBENCH]; more in [memory-map.md](memory-map.md) section 8.

pspsdk also has gprof support (`-pg`, `gprof_start/gprof_stop`, `psp-gprof` on the host)
[public: pspsdk src/prof/pspprof.h, src/samples/gprof]. It is a statistical whole-program view;
zones answer "where did this frame go" better [practice].

## 7. Instruction-cache-bound translated code

The CPU has a 16 KB instruction cache and a 16 KB data cache [public: PSPTEK, memory map]. A
translated or very large program touches megabytes of code per frame: ~4.8 MB of code entered per
frame in one recompiled game [measured: PSP-3000, recompiled game]. Most of it runs once or a few
times per frame, so the misses are capacity misses; no single function is above ~1 % and
hand-optimising the "hottest" one gains little [measured: PSP-3000, recompiled game].

Levers, with what they did on hardware [measured: PSP-3000, recompiled game]:

| Lever | Result |
|---|---|
| Function layout: never-run functions marked cold, hot call chains placed together (`-ffunction-sections` + a section ordering file) | -1.9 % frame time |
| Basic-block placement hints | +0.9 % (worse) |
| Base-register masking (fewer address-fix instructions per guest memory access) | -6 % |
| `-Os` instead of `-O2` | 41 % slower despite 34 % less code |
| Assorted gcc flags (`-freorder-blocks-algorithm=simple`, `-fno-move-loop-invariants`, no tree-PRE / GCSE) | slower |
| Code-generation rounds removing ~4.3 % / ~9 % of executed instructions | -1.6 ms / -5 ms per frame |
| A 13-20 KB native helper called between game-code pieces, deferred and batched | 30 -> 13.6 ms per frame |
| Moving audio mixing to the Media Engine | removes its main-core cost; the ME's uncached GE-word stores did not slow the main core (39.69 vs 39.61 ms) |
| Preparing the world's GE work (classification, state, binds, GE words) on the Media Engine | -3.2 ms per frame; lit/skinned GE records there too: +8 to +13 % FPS ([media-engine.md](media-engine.md)) |

- Host instruction counts are hypotheses: three levers that cut render-list calls by ~40 % on the
  host gave no measurable change on the PSP [measured: PSP-3000, recompiled game].
- An earlier "+11 ms main-core cost of Media Engine work" turned out to be hook work counted in
  another zone [measured: PSP-3000, recompiled game]. Check what a zone contains before blaming it.
- Prefer levers that remove code (fewer helper calls, fewer save/restores, branchless clamps) or
  replace whole API-level work, over tuning one function [practice].

## 8. CPU micro-levers

**Allegrex builtins** in pspdev gcc (listed from the compiler, gcc 4.3.5 and 15.2.0):
`__builtin_allegrex_min`, `_max`, `_clz`, `_clo`, `_ctz`, `_cto`, `_bitrev`, `_wsbh`, `_wsbw`,
`_seb`, `_seh`, `_rotr` (4.3.5 also `_rotl`), `_sqrt_s`, `_round_w_s`, `_trunc_w_s`, `_ceil_w_s`,
`_floor_w_s`, `_sync`, `_cache` [public: pspdev gcc, builtin list]. pspsdk itself uses
`__builtin_allegrex_wsbh/wsbw` for `htons/htonl` [public: pspsdk src/libcglue/netinet/in.h].
Branchless `min/max` suit clip clamps and AABB reductions in hot loops; taken branches and jumps
measure 3-4 cycles [public: vfpu-docs, inst cycles].

**FPU cost** [public: vfpu-docs, inst cycles, PSP-3000]: `add.s` / `mul.s` throughput ~1 cycle,
latency ~5; `div.s` ~31 cycles, `sqrt.s` ~30; integer `div` ~21. On the VFPU, `vrcp.s` / `vrsq.s`
issue in ~1 cycle with ~7 latency, while `vdiv.s` costs ~14 per element. Compute a reciprocal once
and multiply; interleave independent work to hide the 5-cycle latency [derived]. See
[vfpu-math.md](vfpu-math.md).

**Caches and coherency** [public: PSP cache how-to]: 64-byte lines; no snooping, so other bus
masters (GE, DMA, ME) see only what was written back. Functions: `sceKernelDcacheWritebackAll`,
`sceKernelDcacheWritebackInvalidateAll`, `sceKernelDcacheWritebackRange`,
`sceKernelDcacheWritebackInvalidateRange`, `sceKernelDcacheInvalidateRange`,
`sceKernelIcacheInvalidateRange` (after loading or patching code) [public: pspsdk src/user/psputils.h].
- Range writeback beats the whole-cache call for small ranges; above ~16 KB writing back everything
  is likely cheaper [public: PSP cache how-to].
- The uncached alias sets bit 30 of a user address (0x08800000 -> 0x48800000). Never let cached and
  uncached data share a 64-byte line: `memalign(64, ...)`, sizes rounded to 64, and
  writeback-invalidate before the first uncached access [public: PSP cache how-to].

**DMA copies.** `sceDmacMemcpy(dst, src, n)` and `sceDmacTryMemcpy` exist in pspsdk
[public: pspsdk src/dmac/pspdmac.h]. With no snooping, write back the source range before and
invalidate the destination after [derived from PSP cache how-to]. Measured: one DMAC call costs
~35-39 us including that cache work, so up to 16 KB a VFPU copy through the write buffer wins, and
from 64 KB `sceDmacMemcpy` wins on every route (RAM -> RAM 202 MB/s, VRAM -> RAM 469); libc `memcpy`
is the slowest real option (~100 MB/s RAM -> RAM) [measured: PSP-3008, MEMBENCH]. Table and
bus-contention numbers: [memory-map.md](memory-map.md) section 8.

## 9. Overclocking and the GE

This section used to say "overclocking does not move the GE". That is wrong for ARK's PLL overclock
on a PSP-3008: at ARK "443" (CPU ~454 MHz real, x1.370 by a timed loop) every GE test scaled
[measured: PSP-3008, GEBENCH]:
- work limited by vertices in main RAM exactly x1.370 (32.7 -> 44.8 M visible triangles/s);
- vertices in VRAM, fill and big textured scenes x1.38-1.40, i.e. a GE at ~228-230 MHz;
- the per-item costs of the GE cost model shrank by the same factor, so what is expensive stays
  expensive; read-back coverage matched the stock run, so the picture stayed correct.

The older result stands as measured, on other hardware: a CFW PLL overclock at ~460 MHz sped up
CPU-side work but not GE time [measured: PSP-3000, streaming map engine]. Why the two differ (board,
firmware, overclock method, or that engine's GE timer, see section 5) is Unknown. On any console the
getters keep reporting 333 under a firmware overclock and a later lower request is ignored, so
"333 vs 443" must be two runs with the clock measured in each (a calibrated loop)
[measured: PSP-3000, streaming map engine; PSP-3008, PSPBench]. Compare like with like: a 443 run set
against a different 333 launch (that test varied 32.7-34.3 M/s between launches) once made it look
x1.31 instead of x1.37 against the same day's launch [measured: PSP-3008, GEBENCH]. The overclock
is the player's setting; design for 333. Details: [overclocking.md](overclocking.md).

## 10. GE-side levers

### What the GE costs: measured throughput (PSP-3008)

Baked lists of triangle strips, best of 3, coverage read back after every test to prove the triangles
reached the screen; million triangles per second [measured: PSP-3008, GEBENCH]:

| test | 333 | ARK "443" |
|---|---|---|
| geometry only (all back-face culled), 6-byte s16 vertices in VRAM | 34.3 (other launches 33.9, 32.7) | 44.8 |
| culled / visible 2 px / visible 0.5 px, 6-byte vertices in RAM | 32.7 / 32.7 / 32.7 | 44.8 / 44.8 / 44.8 |
| visible 2 px, 6-byte vertices in VRAM | 22.7 | 31.4 |
| visible 0.5 px, 6-byte vertices in VRAM | 29.3 | 40.5 |
| 8-byte vertex (u8 UV + s16 position) + 32x32 T8 texture | 16.8 | 23.3 |
| 10-byte vertex (u8 UV + 5551 colour + s16 position) + texture, vertices in VRAM | 15.7 | 21.8 |
| the same, vertices in RAM | 20.5 | 28.0 |
| the same in VRAM + 32-bit framebuffer + depth test | 15.3 | 21.2 |
| 36-byte float vertex + texture / + one directional light | 10.5 / 10.6 | 14.5 / 14.7 |
| 10-byte vertex through a 16-bit index array | 7.9 | 11.0 |
| 8 / 32 / 128 px triangles | 16.0 / 6.75 / 2.73 | 22.2 / 9.40 / 3.78 |

256x256 texture (bigger than the 8 KB cache) with the 10-byte vertex, by placement: texture in VRAM +
vertices in RAM 14.6; both in VRAM 10.5; texture in RAM + vertices in VRAM 10.2; both in RAM 9.2.

- **Sony's figures are real.** Hot Chips 16 gave 35 M polygons/s geometry and 58 K Bezier patches/s
  (16x16) at 166 MHz [public: Hot Chips 16 PSP presentation, 2004]; measured 34.3 M/s (98 %), 32.7 M
  *visible* triangles/s and 55.7 K patches/s (96 %) [measured: PSP-3008, GEBENCH].
- **Vertices in main RAM, textures in VRAM.** Vertices in RAM beat VRAM by 44 % on tiny triangles; the
  best texture/vertex placement beat both-in-RAM by 58 %. The GE fetches vertices and texels over the
  same buses, so keep the two in different memories [measured: PSP-3008, GEBENCH] [derived].
- **Tiny triangles cost nothing extra**: with RAM vertices, culled, 2 px and 0.5 px all ran at exactly
  32.72 M/s; the limit is vertex fetch [measured: PSP-3008, GEBENCH].
- **Vertex size is speed**: 6-byte 22.7, 8-byte 16.8, 10-byte 15.7, 36-byte 10.5 M/s (VRAM
  vertices). Use s16/s8 positions and u8 UVs where the precision allows.
- **Indices halve the speed here** (7.9 vs 15.7 M/s, a case that was already slow); elsewhere indexed vertex
  fetch runs at 5 M verts/s from RAM and an indexed list is 19x slower than strips
  ([rendering.md](rendering.md) "Vertex formats"). A 32-bit framebuffer with depth cost 2.5 % on tiny
  triangles and 2 % on a fill-bound textured surface [measured: PSP-3008, GEBENCH].
- **Per vertex component** (u8 / u16 / f32 UV, colour formats, normals, skin weights, s8 vs s16 vs f32 positions,
  through mode): the full table is in [rendering.md](rendering.md) "Vertex formats" [measured: PSP-3008, GEBENCH].

GE cost model, visible 2 px triangles; lighting, skinning and morphing measured with vertices in VRAM
as the difference against a matching base [measured: PSP-3008, GEBENCH]:

| feature | cost at 333 |
|---|---|
| one draw call | ~0.2 us; strips of 2 / 8 / 32 / 240 triangles run at 7.1 / 18.4 / 30.3 / 32.7 M/s |
| 1 / 2 / 4 directional lights | +17 / +20 / +29 ns per vertex |
| 1 point or 1 spot light | +87 ns per vertex |
| skinning, 1 / 2 / 4 / 8 weights | +21 / +61 / +145 / +315 ns per vertex |
| morphing, 2 / 4 / 8 targets | +13 / +38 / +94 ns per vertex |
| model matrix upload before a draw | 0.10 us |
| texture rebind before a draw (small, cache-resident texture) | 0.22 us |
| 256-colour CLUT load + rebind | 1.03 us |
| Bezier patch, 16x16 tessellation | 55.7 K patches/s = 28.5 M triangles/s |
| Bezier patch, 4x4 tessellation | 399 K patches/s = 12.8 M triangles/s |

At ARK "443" every row was x1.37-1.39 faster (a draw call 0.16 us, a point light +64 ns, a CLUT load
0.74 us, Bezier 16x16 76.6 K patches/s). Practical rules [derived]: batch at least 32 triangles per
draw; prefer baked vertex colour or directional lights; keep skin weights at 2 or fewer; sort by CLUT.

### Big textured scenes: formats, mipmaps, binds, fill (PSP-3008)

Big textured triangles cover 87.8 % of the screen in whole layers of 128 px triangles; textures and
vertices in main RAM, bilinear, swizzled, 16-bit framebuffer unless a row says otherwise; every frame
read back with the expected coverage. Million pixels per second [measured: PSP-3008, GEBENCH]:

| texture (256x256 unless noted) | 333 | 443 |
|---|---|---|
| none (flat colour) | 514 | 712 |
| T8 32x32, 1 KB (fits the cache) | 510 | 706 |
| T4, 32 KB | 360 | 499 |
| T8, 64 KB | 270 | 375 |
| T8 in VRAM | 289 | 400 |
| 16-bit 5650, 128 KB | 89 | 124 |
| 32-bit 8888, 256 KB | 49 | 68 |
| 8888 in VRAM | 73 | 101 |
| DXT1, 32 KB (cannot be swizzled) | 43 | 59 |
| T8, linear (not swizzled) | 152 | 211 |
| 8888, linear | 17 | 24 |

Minification, T8 256x256 at 333, Mpix/s:

| texels per pixel | no mipmaps | with mipmaps |
|---|---|---|
| 1 | 270 | 143 (bilinear) / 206 (nearest) |
| 2 | 179 | 349 |
| 4 | 23 | 510 |
| 8 | 6 | 510 |

- **The 8 KB cache is not the problem; format and layout are.** A texture that fits costs nothing. A
  swizzled 256x256 T4/T8 costs 30-47 % of the fill rate, 16-bit 83 %, 32-bit 90 %, DXT1 92 %.
  Linear layout is 44 % (T8) to 65 % (8888) slower than swizzled. VRAM helps the fat texels most: T8
  +7 %, 8888 +50 %.
- **Mipmaps are mandatory for anything seen from a distance**: without them 4 texels per pixel is 22x
  slower and 8 texels 83x slower; with them a distant surface fills as fast as a flat colour.
- **At exactly 1 texel per pixel mipmapping cost 24 % (nearest) to 47 % (bilinear)**, even though only
  level 0 is used [measured: PSP-3008, GEBENCH]. The cause is binding more than one level (the cache is shared
  between the bound levels); a LOD bias of +0.5 recovers most of it (422 Mpix/s). Details in
  [textures-uv.md](textures-uv.md) "Mipmaps".
- **Each texture bind costs ~7 us** (5 us at 443) with 128x128 T8 textures and 32 triangles per draw:
  one texture bound once 285 Mpix/s; the same texture rebound before every draw 191; 8 or 64 different
  textures in turn 191. libgu's `sceGuTexImage` flushes the texture cache, so the cost is the refill,
  not the number of textures [measured: PSP-3008, GEBENCH] [public: pspsdk src/gu/sceGuTexImage.c].
  Sort by texture and never rebind a texture that is already bound.
- **State**: 50 % blending and depth test + write were free here (270); fog cost 41 % (158); a 32-bit
  render target 2 % (265).
- **Triangle size** (T8 / no texture): 32 px 225 / 410, 128 px 270 / 514, 512 px 219 / 548, 2048 px
  184 / 416. **Peak flat fill is 548 Mpix/s** (760 at 443), 83 % of Sony's 664 Mpixel/s
  [public: Hot Chips 16]; very large triangles fill slower again.

**A GTA-like frame takes 3.7 ms of GE time** [measured: PSP-3008, GEBENCH]: 480x272, 30,144 triangles
(40 % back-facing and culled), 944 draws, overdraw 2.5, a ground of 2000 px triangles plus bands of 128,
32, 8 and 2 px triangles, 40 swizzled mipmapped 128x128 T8 textures, bilinear, depth test, fog, ~14 %
blended draws, 10-byte vertices in RAM (parameters in PSPBench `gebench/bigscene.c`):

| frame | 333 | 443 |
|---|---|---|
| textures in RAM | 3.66 ms | 2.65 ms |
| 32 of 40 textures in VRAM | 3.46 ms | 2.51 ms |
| no mipmaps | 4.78 ms | 3.45 ms |

That is 11 % of a 30 fps frame. At 333 such a game is limited by the CPU side (culling, list
building, animation, streaming) and by its texture choices, not by GE fill [derived]. The frame is
synthetic (no alpha-tested foliage, no extra passes, smaller and fewer textures than a real game): it
gives the order of magnitude and which choices matter, not a real game's frame time.

### Levers

These are GE levers. If the verdict is CPU-bound, start with the CPU levers instead: the `sceGum` matrix stack
(18 us per object), index arrays, texture rebinds, tiny draws, and moving vertex work to the GE (below and
[port-self-audit.md](port-self-audit.md) section 4).

**Fill / bandwidth** [practice unless tagged]:
1. Backface culling on, and a 16-bit framebuffer (5650 / 5551 / 4444 halve the bytes per pixel of
   8888 [derived]). Measured, the 32-bit target itself cost only 2-2.5 % textured and 11 % on untextured fill
   [measured: PSP-3008, GEBENCH]: choose 16-bit for the VRAM it saves; the texture format is the bigger lever
   (above).
2. Draw distance: fill scales with visible pixels; keep a coarse far layer and a short detail
   distance. Adaptive distance: shrink on eviction / miss / over budget, grow slowly when idle.
3. Front-to-back opaque order (a few coarse depth bands) lets the depth test reject overdraw.
4. Mipmaps and a mip bias on tiled surfaces: fewer texels fetched at distance, less aliasing
   (see [textures-uv.md](textures-uv.md)). Dropping mipmaps made the GTA-like frame above 31 % slower; on big
   textures seen at 1:1 a bound mip chain costs 46 % and a LOD bias of +0.5 recovers it
   [measured: PSP-3008, GEBENCH].
5. Fewer and smaller textures (lower resolution, 4/8-bit CLUT): halving texture resolution took a
   route's real GE time from 12.5-12.7 to 8.7 ms [measured: PSP-3000, recompiled game].
6. Sort by texture + palette and skip redundant binds / CLUT loads; state changes cost GE time,
   draw-call count much less so: a draw call ~0.2 us, a bind of a texture bigger than the cache ~7 us,
   a 256-colour CLUT load ~1 us [measured: PSP-3008, GEBENCH].
7. Post-processing passes cost real GE time: 1.27 ms per frame for two full-screen passes
   [measured: PSP-3000, recompiled game].

**Vertices.** The GE also pays per triangle (section 1). Strips cut the vertex count 2-3x against a
triangle list [derived]. Treat an index buffer as an offline tool only (deduplicate, then convert to
strips): drawn through a 16-bit index array strips ran at half the speed in one test, and an indexed list
was 19x slower than strips in another [measured: PSP-3008, GEBENCH]. PPSSPP's host-GPU back-ends have their own vertex caching, so a
strip-vs-indexed A/B is meaningless in the emulator [practice]. Keep vertices in main RAM and small
(s16 positions, u8 UVs), see above.

**Render small, upscale (dynamic resolution)** when the GE time on hardware sits above ~12-15 ms
with a GE verdict [measured: PSP-3000, streaming map engine]:
- render the world to a smaller target (432x244, 400x226, 352x200), stretch it to the framebuffer,
  draw HUD / menus at native resolution;
- blit in vertical strips (~32 px wide): the GE reads textures through an 8 KB texture cache
  [public: PPSSPP GE docs, texture cache], and one 480-wide sprite thrashes it;
- do the upscale in its own list after the world list finished; sampling a target written in the
  same list flickered intermittently on hardware and rendered fine in PPSSPP
  [measured: PSP-3000, streaming map engine];
- drive the level with an EMA of GE time (e.g. >15 ms -> down a level, <10.5 ms -> up) with wide
  hysteresis and ~10 s cooldowns; a tight controller visibly ladders up and down;
- verify the wall first: when frames were vsync capped or CPU bound, an -89 % fill cut moved
  nothing, and the feature waited until the GE really was the wall [measured: PSP-3000, streaming map engine];
- if lowering resolution stops helping, the floor is vertex cost: fewer, bigger triangles.

**Move per-vertex CPU work to the GE (and when not to)** [measured: PSP-3000, streaming map engine]:
- A per-vertex CPU relight (sun + sheen over every body vertex, even every 3rd frame) cost ~5 ms per
  frame. GE lighting (normals in the vertex, `sceGuAmbient` + one directional light + up to 3 point
  lights, baked vertex colour kept as the material) replaced it: 1.3 ms + 5 ms spikes -> 0.34 ms. It
  also removed a flicker caused by the CPU rewriting vertices the GE was reading.
- GE skinning (`sceGuBoneMatrix`, up to 8 bones per draw, `GU_WEIGHTS(n)` [public: pspsdk src/gu/pspgu.h])
  took one hero character from 3080 us to 428 us (7.2x). For a crowd with animation LOD it lost:
  14 bone clusters x 8 characters = 112 draws, 4.9 ms against 2.0 ms for cached CPU-skinned vertices.
  GE skinning wins for one hot instance; crowds win with vertex caching and animation LOD.
- Bone-matrix upload: a row-vector, row-major CPU convention and the GE's convention need the same
  bytes. `memcpy`; an element transpose made limbs splay outward.
- **CPU vs VFPU vs GE per 1000 vertices** at 333, CPU us (scalar / VFPU) against the GE path (CPU us + GE us)
  [measured: PSP-3008, PSPBench GEBENCH offload suite]:

  | job | scalar CPU | VFPU | GE path |
  |---|---|---|---|
  | transform | 428 | 229 | 1.9 + 32 |
  | 4-bone skin | 1143 | 569 | 2.3 + 188 |
  | 4 lights | 2570 | 1018 | 2.5 + 272 |
  | "character" (4 bones + light + transform) | 1978 | 844 | 2.6 + 261 |

  The VFPU halves the CPU cost; the GE removes it and spends 3-8x less time itself. Rebuilding a 1024-vertex mesh
  every frame cost 434 us of CPU against 0.81 us for calling its prebuilt list (x534). In a CPU-bound port the GE
  is the idle unit: give it skinning, lighting and transform, and cache the *final* GE data, not decoded source
  data (a cache of decoded data hit 91-99.97 % in one RenderWare port and gained 1.6 %, because the vertex write
  and list build still ran every frame) [measured: PSP-3008, RenderWare port]. The GE skins at most 8 bones per
  draw: split meshes with bigger skeletons into triangle groups of 8 or fewer bones when you build the cached
  block [public: pspsdk src/gu/pspgu.h] [practice].

**Dead ends others paid for** [practice]:
- texture atlases to dodge the lack of multitexturing: break UV tiling, duplicate texels;
- single buffering to save VRAM: tearing;
- static-batching instanced world geometry into merged buffers: large RAM cost, little GE gain.
  Bind the material once and loop instances with `sceGuSetMatrix` + `sceGuDrawArray` instead.

## 11. Recipe: profiler and session log on day one

Build these before the first optimisation, not after [practice]:

- **CPU zones**: a scoped `PROF_SCOPE("name")` on the 1 us clock, self / inclusive / calls per frame,
  main thread, bounded depth. Per phase, never per instance.
- **GE passes**: section 5 (signal + finish timestamps).
- **Counters per frame**: draw calls, triangles (strips with degenerate joins counted), vertices,
  texture binds, card reads, heap (`mallinfo().uordblks`, `sceKernelMaxFreeMemSize`).
- **Capture**: a button combo records N frames (300 frames ~480 KB) into a RAM buffer allocated on
  demand, then writes one file in one write and closes it (FAT commits the size on close); nothing
  touches the card during capture [measured: PSP-3000, PC game client port]. Convert on the PC to
  Chrome trace JSON (CPU, GE, frame tracks + counters) for Perfetto, plus percentiles and a zone
  table.
- **Periodic text summary** in the log every few seconds, short lines.
- **A/B switches**: button combos or config keys that turn a suspect subsystem off or to a simpler
  mode, so a tester can produce comparable numbers without a rebuild.

**Session log rules** (next to the EBOOT, truncated each run):
- one descriptor opened once on the main thread; threads created later may lack a working directory,
  so use an absolute path [measured: PSP-3000, PC game client port];
- header: build number, compiler, console model, 32/64 MB, firmware, CPU / bus MHz, free heap. The
  build number proves which EBOOT ran (see [instrumentation.md](instrumentation.md));
- one event per line, `[sec.ms] L TAG: key=value`, fixed tag list, English, so everything greps;
- buffered; flush from the main thread only (~2 ms per card write [measured: PSP-3000, PC game client port]);
  error lines flush at once; synchronous mode during boot, off before the main loop;
- no per-frame info lines: periodic summaries and capped event logs (`if (++n <= 60)`); every
  feature logs its load result and its refusals so one card log explains a run;
- the tail is lost on a hard crash, so the last line is not where it died; the console may stamp
  files with an old date, so find the log by name, not by date.

**Trace discipline** [practice unless tagged]:
- never flush mid-frame; on buffer overflow drop new events and set a flag;
- logging can be the bottleneck: 3307 log writes cost 42 s of a 340 s run, as much as the whole
  streaming system [measured: PSP-3000, streaming map engine]; details and the fix in
  [instrumentation.md](instrumentation.md) section 7;
- dump only at a frame boundary, after draining worker queues and a short settle;
- single-writer main-thread event queue needs no locks; worker threads get their own buffers;
- a static trace buffer in .bss is cheaper than heap;
- subsystems initialised before the logger lose their output silently: buffer early messages;
- cross-check a new tracer against the old counters on its first run.

## 12. Method

One change per measurement, same reproducible path (scripted input or autopilot), same metric, on
the device, against a control and a control-again ([instrumentation.md](instrumentation.md)
section 12). When a fix does not move the metric, the wall was elsewhere: re-read the verdict. Many
"perf" problems are correctness: a freeze is a hardware hazard, a slow load is usually file opens
rather than bytes, a 30 fps stutter is a hitch (a main-thread free or flush), not steady-state cost
[practice].

## Sources

- pspsdk: https://github.com/pspdev/pspsdk (`src/gu/pspgu.h`, `src/ge/pspge.h`, `src/debug/pspdebug.h`,
  `src/debug/profiler.c`, `src/dmac/pspdmac.h`, `src/user/psputils.h`, `src/user/pspthreadman.h`,
  `src/user/pspsysmem.h`, `src/power/psppower.h`, `src/prof/pspprof.h`, `src/samples/gprof`,
  `src/libcglue/netinet/in.h`)
- pspdev gcc (builtin list taken from the compiler): https://github.com/pspdev
- uofw, `include/ge_user.h`, `src/kd/ge/ge.c`, `src/kd/ge/stall.S`: https://github.com/uofw/uofw
- PSPBench v1.0 and later suites (GEBENCH incl. the vertex-format and offload suites, GESAMPV, MEMBENCH,
  MEBENCH; report, raw logs in `results/`, sources, `gebench/stallfix.c`, `gebench/bigscene.c`,
  `gebench/clock.c`): https://github.com/SandstoneDev/PSPBench
- Hot Chips 16 PSP presentation (2004), performance slide:
  https://old.hotchips.org/wp-content/uploads/hc_archives/hc16/3_Tue/8_HC16_Sess8_Pres1_bw.pdf
- PSPTEK (PSP Profiler, memory map, system control registers): http://daifukkat.su/docs/psptek/
- PSP cache how-to (uofw upspd mirror; also in yapspd): hitmen.c02.at/files/yapspd/
- vfpu-docs, instruction cycle tables measured on a PSP-3000: https://pspdev.github.io/vfpu-docs/
- PPSSPP GE documentation (texture cache): https://www.ppsspp.org/docs/psp-hardware/gpu/
- ARK-5 source (SystemControl kubridge, `kuKernelCall`): https://github.com/PSP-Arkfive/ARK-5
