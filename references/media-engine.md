# Media Engine (ME): the PSP's second CPU

The ME is a second MIPS core next to the main CPU. The firmware uses it for its media decoders; homebrew can run its
own code there. Everything in this file is device-only: PPSSPP implements the firmware's ME services (video, ATRAC,
sceSas) as HLE on the PC and does not run code on an emulated ME [public: PPSSPP source, Core/HLE/sceSas.cpp "We just
HLE it"], so a takeover simply does nothing in the emulator. Every ME claim needs a hardware run.

## 1. What it is

- **Clock = the main CPU's = the PLL.** The same dependent `addu` chain on both cores, timed by the main CPU's 1 MHz
  timer: ME 331.35 MHz at "333" (main CPU 330.24), 454.06 MHz at ARK "443" (main CPU 454.00); the clock-domain
  dividers 0xBC200000/04/08 read 0x01FF01FF (1:1) [measured: PSP-3008, PSPBench MEBENCH]. That fits the firmware's
  ME driver, which hands its ME program the PLL frequency and sends it CPU and bus clock-ratio commands (default 1:1)
  [public: uofw src/kd/me_wrapper/me_wrapper.c]. Sony's only public figure is a range, "1-333MHz"
  [public: Hot Chips 16 PSP presentation, 2004].
- **The ME follows the PLL, not the main CPU's divider** (four runs) [measured: PSP-3008, PSPBench MEBENCH]:

  | request / ARK profile | PLL reg 0xBC100068 | CPU divider 0xBC200000 | main CPU MHz | ME MHz |
  |---|---|---|---|---|
  | 333/333/166 | 5 | 0x01FF01FF (1:1) | 330.3 | 331.4 |
  | 222/222/111 | 3 | 1:1 | 220.1 | 220.9 |
  | 333/166/166 | 5 | 0x00FE01FF (254/511) | 163.6 | 331.3 |
  | ARK fixed "133" | 2 | 0x016501FF (357/511) | 131.3 | 189.4 |
  | ARK "443" (0xBC1000FC = 0x01224902) | 5 | 1:1 | 454.0 | 454.1 |

  The divider word is numerator<<16 | 511. A low CPU clock does not slow the ME: at 333/166 the ME runs at twice the
  main CPU, and ARK's "133" profile is really a ~189 MHz PLL with the CPU divided down. The ME's DDR latency stays
  ~71 PLL cycles in every row (213 / 322 / 374 ns at 331 / 221 / 189 MHz). Why "333" measures 331.4 (PLL or timer
  0.5 % off) is Unknown.
- Do not cite the published split-work benchmark for ME speed:
  its "dual" time is max(main-CPU half, ME time), and its ME time is a CP0 Count delta converted at a fixed 333 MHz -
  a Count that stays at zero unless the ME writes it first (section 3), which that benchmark does not do. Its x2.0-x2.9
  "dual" rows are therefore the main CPU's half of the work; its checksums only prove that the ME ran its half.
  [public: github.com/kan8223-dotcom/psp-me-bench, main.c; derived] Time ME work from the main CPU's 1 MHz timer, or
  from the ME's Count once it has been written (section 3).
- Own caches: 16 KB instruction + 16 KB data [public: PSPTEK, technical data]. The D-cache is 2-way, 64-byte lines; a whole-cache flush is an index writeback-invalidate
  (`cache 0x14`) over indexes 0..8191 in steps of 64, issued twice per index (two ways). 8192 is the index range of one
  way, not the cache size. [public: github.com/mcidclan/me-minimal-handler, me-tiny-lib `meDcacheWritebackInvalidateAll`]
- Memory: main RAM (after the ME is allowed the full range, see section 2), a local eDRAM at ME physical address 0
  (2 MB on the PSP-1000, 4 MB on the PSP-2000 and later; not the GE's 4 MB VRAM switch, which is a different memory),
  and a shared boot RAM that holds the exception vectors.
  [public: PSPTEK, memory map; github.com/mcidclan/psp-media-engine-reload]
  The eDRAM is usable (stack, private data, DMACplus transfers) but needs the ME bus clock bit and a small VME
  configuration first; read psp-media-engine-reload before relying on it. We kept everything in main RAM. [practice]
- No VFPU on the ME as far as anyone uses it: the public ME stubs enable only COP0 and the FPU (Status CU0|CU1).
  [public: github.com/mcidclan/me-tiny-lib] Plan ME work as scalar integer/FPU code. [practice]
- Hardware helpers both CPUs share: a semaphore register at 0xBC100048 usable as a spinlock (the main CPU can set only
  bit 0, the ME only bit 1) and a "post interrupt to the other CPU" register at 0xBC100044.
  [public: PSPTEK, system controller (CPUSEMA, RPCINT); github.com/mcidclan/me-spinlock, me-soft-interrupt]
- The firmware's own users: AVC video decode (sceMpeg / sceVideocodec), ATRAC, MP3, AAC and WMA decode
  (sceAudiocodec), and the sceSas software mixer run on the ME. [public: PPSSPP source, Core/HLE/sceSas.cpp,
  Core/HW/SasAudio.h; uofw src/kd/avcodec, src/kd/me_wrapper/me_wrapper.c] The firmware talks to its ME program
  through a command block at 0xBFC00600 and a status word at 0xBFC00700, posts the request with the RPC interrupt
  (0xBC100044) and waits for the ME's answer on main-CPU interrupt 31; it serialises callers with a kernel mutex and
  never uses the 0xBC100048 semaphore. [public: uofw src/kd/me_wrapper/me_wrapper.c]
- **GE display lists: the ME can write them, not run them.** ME code writes GE command words (and vertices) into a
  main-RAM buffer, uncached or cached + written back; the main CPU CALLs the finished buffer from its own list and
  kicks the GE. No public sample touches the GE registers from the ME: the kernel's GE driver owns the queue, the
  stall address and the interrupts. No public sample writes VRAM from the ME either; a DMACplus transfer set up from
  the main CPU can copy ME memory to VRAM. [public: github.com/mcidclan/psp-media-engine-custom-core,
  samples/gu-shared-list; github.com/mcidclan/me-feed-graphics-engine; github.com/mcidclan/me-dmacplus-drawing-transfer]
  The GE allows two levels of CALL, so main list -> ME segment -> prebuilt sub-list is the deepest nesting.
  [measured: PSP-3000, large 3D game port]

## 2. Two ways to run code there

**A. Take it over through the reset vector** (what pspsdk's oldest sample and most homebrew do):
1. Kernel mode on the main CPU. From a user EBOOT: kubridge `kuKernelCall(fn, &args)` (resident in ARK custom
   firmware; runs `fn` with K1 cleared and kernel level) [public: ARK-5 source, SystemControl/src/kubridge.c], or a
   small kernel PRX (mcidclan's samples load a `kcall.prx`), or LibPspExploit (me-tiny-lib).
   In our setup loading our own kernel PRX with `pspSdkLoadStartModule(path, PSP_MEMORY_PARTITION_KERNEL)` from a user
   EBOOT hard-froze the console; the kubridge call worked every time. [measured: PSP-3000, large 3D game port]
   A published write-up saw the same load refused (0x800200D9) from a user EBOOT on a PSP-1000 with 6.60 PRO custom firmware, and
   loaded the helper as a plugin instead. [public: note.com/tanakaps/n/n8fd986d06853, chapter 3]
2. Copy a small reset stub to the ME reset vector (the start of the shared boot RAM, uncached kernel segment; the
   address is in the samples below), write back + invalidate the main D-cache (and invalidate the I-cache).
   Keep the stub short: other kernel code uses parts of that 4 KB RAM - the firmware's KIRK scratch around +0x200 to
   +0x3FF and +0xA00, a sysmem cache routine at +0xF00, and the ME RPC block +0x600 to +0x71F.
   [public: uofw include/memlmd.h, src/kd/loadcore/loadcore.c, src/kd/sysmem/start.S, me_wrapper.c]
3. Pulse the ME reset: bit 2 of RESETEN (0xBC10004C) set, then cleared, then `sync`. The ME starts at the vector.
   [public: PSPTEK, RESETEN bit 2 = ME; pspsdk samples/me/basic; github.com/mcidclan/me-minimal-handler]
   Use read-modify-write: on our PSP-3000 the register read 0x40 (bit 6, USB) before the first start, and a plain
   write of 0x04 / 0x00 would have released that unit too. [measured: PSP-3000, large 3D game port]
4. The stub, running uncached with garbage `$sp`/`$gp`: allow the ME the full 64 MB (0xBC100040 = 2), enable bus
   clocks in 0xBC100050 (mcidclan writes 0x0F = ME, AW RegA, RegB, eDRAM; 0x06 = RegA + RegB was enough for a
   main-RAM-only loop), Status = CU0|CU1 with interrupts off, **set `$sp` to a private stack**, then jump to the
   KSEG0 (cached kernel) alias of the C loop: `fn | 0x80000000`.
   [public: github.com/mcidclan/me-tiny-lib, PSPTEK BUSCLKEN; measured: PSP-3000, large 3D game port]
   Both registers read as all ones from the ME side, so OR-ing into the "current value" there writes all ones.
   [measured: PSP-3000, large 3D game port]
   Do not copy a library's stub wholesale without reading it: mcidclan's custom core also writes all ones to the
   memory-protection registers (0xBC000000-0xBC000044), configures the AVC/VME block at 0xBCC00000, and writes 1:1
   ratios to the clock-domain registers 0xBC200000/04/08 at every ME start. [public:
   github.com/mcidclan/psp-media-engine-custom-core, me-core.h, me-lib.h]

**B. Keep the firmware's ME program and inject tasks (MIST)**: mcidclan's psp-media-engine-mist writes the
address of your task into the firmware's ME syscall table with one 4-byte DMACplus transfer, then triggers it through
the firmware's own command block and RPC interrupt; the task returns into the firmware's handler. Sleep, the XMB,
sceMpeg, sceAtrac and the other firmware ME calls keep working; a long-running task must be ended before a sleep or
another ME call; call `sceUtilityLoadAvModule` only after the injection. It needs a kernel helper (a PRX or kubridge)
and a per-model syscall table (present for the PSP-1000 image and the PSP-2000-and-later image). [public:
github.com/mcidclan/psp-media-engine-mist, README, MIST.md, me-mist.c] Costs to plan for: every trigger and every
wait is a kernel call that also invalidates the main I-cache, and the library's wait sleeps 1 ms between polls and
returns without an error after 500 polls - use your own completion flag. [public: same, me-mist.c,
me-mist-kcall.c] The older psp-media-engine-safe-task is deprecated in its favour. We did not use MIST; it is the
route if you need ME work and firmware decoders in one session.

## 3. Rules (each one cost a debugging session)

- **No stack after reset.** A leaf loop survives by accident; the first real call chain corrupts memory. First thing
  in the stub: point `$sp` at a private static buffer (8-16 KB). [measured: PSP-3000, large 3D game port]
- **No libc, no syscalls, no GE.** ME code may call only its own functions and pure libgcc helpers (`__udivdi3`,
  `__divdi3`). gcc turns struct assignment into `memcpy` and, with `-ftree-loop-distribute-patterns` (on at -O2),
  copy/zero loops into `memcpy`/`memset`: compile ME files with
  `#pragma GCC optimize("no-tree-loop-distribute-patterns", "no-jump-tables")`, assign fields by hand, and check the
  object with `psp-objdump -dr` for calls or relocations to anything outside it. [practice; measured: ME code that
  passed this check ran]
- **An exception on the ME is a silent hang.** Install an exception handler in the stub that stores Cause / EPC /
  BadVAddr in a shared block and halts (mcidclan's samples set the ME exception base for their handlers), and give
  the main CPU a watchdog (heartbeat or progress deadline). [public: github.com/mcidclan/me-soft-interrupt; practice]
- **Caches are not coherent** (no snooping on the PSP) [public: PSP cache how-to (uofw upspd mirror)]:
  - producer: write -> `sceKernelDcacheWritebackRange` (on the ME: its own `cache` ops) -> `sync` -> publish a flag;
  - consumer: invalidate the range -> read;
  - small flags, counters and indexes live in uncached memory: set bit 30 of the address (the KU1 segment,
    0x08800000 -> 0x48800000) [public: PSPTEK, virtual memory map];
  - a cached and an uncached variable must never share a 64-byte line: the cached line's writeback silently undoes
    the uncached write. Align shared blocks to 64 bytes and pad them to whole lines;
  - a freshly allocated block may still have dirty lines from its previous owner: writeback-invalidate it before
    the first uncached use. [public: PSP cache how-to; github.com/mcidclan/psp-media-engine-reload, "Considering
    Memory Access"]
  - Measured, all four runs identical: the ME reading a buffer the main CPU had rewritten, without invalidating first,
    got 1024 of 1024 words stale (0 with a hit-invalidate first). The main CPU and the ME writing different words of
    one 64-byte line lost 64 of 64 main-CPU words (the ME's line writeback overwrote them); in separate lines, 0 lost.
    Cost on the ME: a hit cache op ~21 ns (7 cycles) per 64-byte line; a whole-D-cache index flush 3.5 us clean,
    31.5 us dirty (the main CPU's `sceKernelDcacheWritebackInvalidateAll`: 4.1 / 31.7 us)
    [measured: PSP-3008, PSPBench MEBENCH].
- **The ME's cache goes stale for reloadable buffers.** A loop that invalidates its D-cache once at entry works while
  shared data is written only at boot, and breaks the moment the main CPU reuses a buffer: the ME keeps reading the
  previous tenant's lines. A writeback on the writer's side cannot fix the reader's cache on the other core. Fix: a
  publication counter (or an explicit "drop range X" command) the ME checks per work block, followed by an
  invalidate, and a handshake before the main CPU reuses the memory. [measured: PSP-3000, large 3D game port]
- **Any function returning a pointer into a reloadable region must also return a validity token** (slot +
  generation), or callers cannot detect a reload between the lookup and the use. [practice]
- **Cross-core queues: a generation-guarded single-producer/single-consumer protocol in uncached memory.** Producer
  bumps a per-item generation before writing fields; consumer snapshots item + generation, works on the copy, and
  commits only if the generation is unchanged. A command ring with the write index published last (two uncached
  stores, `sync`, then the index) is the same idea for streams. [measured: PSP-3000, large 3D game port]
- **Polling costs bus traffic.** In one port the ME's idle polls were about two thirds of its uncached accesses; an
  idle back-off of ~75-90 us between polls kept that small. The ME's uncached stores of 30-60 KB of GE words per frame
  changed the main CPU's game-logic time by 0.0 ms (39.69 vs 39.61 ms). [measured: PSP-3000, large 3D game port]
  The 0xBC100044 interrupt avoids polling but needs an ME exception handler and a kernel-mode write from the main
  CPU per wake-up. [public: github.com/mcidclan/me-soft-interrupt]
- **The ME's CP0 Count** read a constant until the ME wrote it (`mtc0 $zero, $9` at loop start); then it ran at
  ~454 MHz and wraps every ~9.5 s: calibrate it against the main CPU's 1 MHz timer over windows shorter than the
  wrap, or a 10 s statistics window shows nonsense like "25 MHz". [measured: PSP-3000, large 3D game port]
  Once written, Count advances once per core cycle (Count / core clock = 1.0000), so it wraps every ~13 s at "333";
  the 454 MHz above was an ARK "443" run [measured: PSP-3008, PSPBench MEBENCH]. The ME cannot read the main CPU's
  1 MHz system timer; time ME work from the main CPU or from Count. [measured: PSP-3000, large 3D game port]
- **Do not write the clock registers (0xBC200000..)** from ME code unless you own the clock policy; some custom ME
  cores do write them at start. [public: github.com/mcidclan/psp-media-engine-custom-core; practice]

## 4. Living with the firmware

- **Taking the reset vector stops the firmware's ME services for the session**: sceMpeg video, sceAtrac, sceSas.
  Play movies first and take the ME over afterwards (e.g. when the main loop starts). [measured: PSP-3000, large 3D
  game port; derived from section 1]
- **Sleep.** The firmware's ME driver registers a sysevent handler ("SceMeRpc") that, on suspend and resume, posts a
  request to its own ME program and waits for the answer without a timeout; uofw's comment on that registration:
  "This is what makes mediaengine.prx hang on standby/poweroff". On suspend phase 0.5 (event 0x4005) it asks its ME
  program to save the ME memory and halt, then spins until the status word 0xBFC00700 reads -2.
  [public: uofw src/kd/me_wrapper/me_wrapper.c]
  Once your code owns the ME nobody answers: a suspend with a live ME loop powered the console off, and parking the ME
  from the user-mode power callback is too late. [measured: PSP-3000, large 3D game port] Two fixes:
  - simple: `scePowerLock(0)` at takeover, kept until exit (the power switch does nothing while the game runs);
    [public: pspsdk src/power/psppower.h]
  - full (kernel helper, e.g. through kubridge): for the session, replace the SceMeRpc handler by your own sysevent
    handler; on suspend phase 0.5 (event 0x4005) ask the ME loop to write back its D-cache and halt, then hold it in
    reset; on resume phase 0.5 (0x10005) re-enable the ME bus clock (`sceSysregMeBusClockEnable`), re-copy the stub
    and cold-start; restore the original handler before exit. Measured: park acknowledged in 16 us, sleep/wake with
    0 mismatches over 3,000 blocks after the wake-up. [measured: PSP-3000, large 3D game port] mcidclan's custom core
    does the same through its kernel PRX. [public: github.com/mcidclan/psp-media-engine-custom-core]
- **Cold start after a reset**: D-cache contents are undefined, so do not write them back; clear the tags first
  (TagLo = TagHi = 0, Index Store Tag on every I- and D-cache index), as the firmware's own ME boot code does.
  [public: uofw src/kd/me_wrapper/init.S; measured: PSP-3000, cold start identical in a 1,500-block compare]
- **Exit**: ask the ME loop to stop and wait for its acknowledgement, hold it in reset, then `sceKernelExitGame` (the
  kernel reboot restores the firmware's ME program for the XMB). [measured: PSP-3000, clean exits in every run]
- Gate the whole takeover behind a run-time config key next to the EBOOT, so a freeze is fixed by editing a text
  file, and compile the main-CPU path in forever. [practice]

## 5. Qualify in steps

1. **Heartbeat**: the ME increments a word in uncached memory; the main CPU samples it twice ~50 ms apart and logs
   TICKING / DEAD. Prove this on hardware before writing any real ME code. (Ours ticked within 7 ms of the reset
   release.) [measured: PSP-3000, homebrew test program]
2. **Shadow mode**: both CPUs compute the same blocks, the ME publishes a running hash per block, the main CPU
   compares. Build the work from one shared header so both sides are byte-comparable. Promote only after a long run
   with zero mismatches (ours: 1,731 comparisons, 53,852 blocks, 0 mismatches). [measured: PSP-3000, large 3D game port]
3. **Live**, with a deadline watchdog (e.g. 40 ms for an audio hop, 500 ms without progress): on a miss, hold the ME
   in reset and hand the work back to the main CPU for the rest of the run. [practice]
4. For PPSSPP regression runs, compile the same ME loop body once more as a normal main-CPU thread (no cache ops) so
   the protocol itself (queues, barriers, hand-back) is testable where no ME exists. [practice]

## 6. What is worth moving

- **Audio mixing** is the best fit: self-contained buffers, no syscalls, a natural deadline. A software mixer +
  resampler + time-stretcher moved to the ME saved 5.8 ms per frame on the main CPU (85.8 -> 80.0 ms per frame, game
  speed x1.07); in a replay test the main CPU's audio cost fell from 135 to 30 ms per second of game time.
  [measured: PSP-3000, large 3D game port] See [audio.md](audio.md).
- **Preparing the frame's GE work** works and pays: in a PS2 static-recompilation port of GTA SA (the "large 3D game
  port" of this file), the ME took over the world geometry's per-mesh classification, state and texture-bind
  decisions and the GE words, published as segments the main CPU CALLs: -3.2 ms per frame, 0 failures. Building the
  GE's bone and light records for lit and skinned models on the ME as well added +8 to +13 % FPS; giving the ME's
  3D unit priority over its audio work cut the main CPU's draw zone by 5-8 ms. [measured: PSP-3000/3008, large 3D
  game port]
- **What did not pay** in the same port: starting the ME work earlier, interleaved with the game's render walk
  (+3.0 ms per frame); a per-frame mesh validation pass (+0.7 ms); the ME writing GE words through its D-cache and
  writing back each 64-byte line instead of plain uncached stores (6.88 -> 5.55-5.96 FPS: the ME was compute-bound at
  ~30 us per unit, so the extra cache instructions cost more than the uncached stores). [measured: PSP-3000/3008,
  large 3D game port]
- **Emitting GE words is cheap anyway**: 0.1-0.2 us per `sceGu*` call and 0.12 us per CALL of a prebuilt packet on
  the main CPU [measured: PSP-3008, GEBENCH]. The milliseconds worth moving are the work around the list - culling,
  classification, state decisions, matrices and bone/light records - not the words themselves.
- **"No VFPU" is about per-vertex math**: do not move transform or skinning arithmetic that the main CPU's VFPU or
  the GE already does faster. Building the GE's skinning state is a different job and paid off (above).
- **Not worth it**: VFPU-friendly work (the ME has no VFPU), anything branchy with file I/O or syscalls, anything that
  needs a firmware decoder in the same session.
- **Judge by the main CPU's total frame time**, not by the zones that moved. Once, moving more render work to the ME
  showed +11 ms of "game code"; the pure game-logic zones were unchanged, and the extra time was main-CPU work that had
  moved into a different profiler zone. [measured: PSP-3000, large 3D game port] See
  [optimization-profiling.md](optimization-profiling.md).

## 7. Numbers you may quote, and ones you may not

- [measured: PSP-3000, large 3D game port] audio on the ME: 85.8 -> 80.0 ms per frame; main CPU 135.7 -> 30.4 ms
  per second of game time in a replay; ME busy 58.4 ms per second. World GE preparation on the ME: -3.2 ms per frame.
  Heartbeat seen within 7.18 ms of the reset release (the main CPU's polling step, so an upper bound). Audio hand-off
  wait 382 us average, 483 us maximum. Sleep park acknowledged in 16 us.
- [measured: PSP-3008, PSPBench MEBENCH] at "333" (ARK "443" in brackets; everything is constant in cycles):
  - core clock 331.35 MHz (454.06); dependent `add.s` / `mul.s` latency 5 cycles, `mult` + `mflo` 4 - the same as
    the main CPU;
  - memory: L1 hit 15.1 ns (5 cycles); DDR miss 213 ns (71 cycles; main CPU 218 ns); uncached load 167 ns
    (55 cycles); a 32 KB cyclic walk already misses every time (2-way LRU);
  - DDR bandwidth (main CPU asleep, GE idle): 1 MB read with cached `lw` 207 MB/s, uncached 32 MB/s; write cached +
    hit-writeback 151 MB/s, uncached `sw` 202 MB/s (write buffer); RAM -> RAM word copy, unrolled x16, 92 MB/s. All
    scale with the PLL (at 222: 136 / 21 / 99 / 128 / 62). Uncached reads are 6x slower: read through the cache and
    invalidate first; uncached writes are fine;
  - start through a kubridge kernel call 148 us + 362 us to the first heartbeat (~0.5 ms: start once per session);
    park 5 us; an empty `kuKernelCall` 124 us (CPU work, scales with the clock);
  - handoff: both cores spinning on uncached words, 0.35 us round trip; a main CPU that polls with
    `sceKernelDelayThread(0 / 1 / 100)` pays ~220 us whatever the argument (scheduler floor; it does not scale with
    the clock). Spin for short waits, or batch so the main CPU waits once per frame. Publishing 4 KB from the ME:
    69 us with uncached stores, 73 us cached + hit-writeback.
- Not measured anywhere public: how ME, main CPU and GE slow each other down on the shared DDR, and the ME eDRAM's
  clock and speed. Plan for them, and measure before you promise a gain.
- Do not quote the split-work benchmark's "dual" speed-ups as ME speed (section 1).

## Sources

- pspsdk `samples/me/basic` (reset-vector takeover, after crazyc's original code), `src/power/psppower.h`,
  `src/user/psputils.h`: https://github.com/pspdev/pspsdk
- PSPTEK hardware notes (memory map, system controller registers RESETEN / BUSCLKEN / CPUSEMA / RPCINT):
  http://daifukkat.su/docs/psptek/
- PSP cache how-to (uofw upspd mirror), J. Fitzhardinge 2005
- uofw `src/kd/me_wrapper/me_wrapper.c`, `init.S`: https://github.com/uofw/uofw
- ARK-5 `SystemControl/src/kubridge.c`: https://github.com/PSP-Arkfive/ARK-5
- mcidclan (MIT): https://github.com/mcidclan/me-minimal-handler , https://github.com/mcidclan/me-simple-count ,
  https://github.com/mcidclan/me-spinlock , https://github.com/mcidclan/me-soft-interrupt ,
  https://github.com/mcidclan/me-tiny-lib , https://github.com/mcidclan/psp-media-engine-reload ,
  https://github.com/mcidclan/psp-media-engine-safe-task , https://github.com/mcidclan/psp-media-engine-custom-core ,
  https://github.com/mcidclan/psp-me-bench (a fork), https://github.com/mcidclan/psp-media-engine-mist ,
  https://github.com/mcidclan/me-feed-graphics-engine , https://github.com/mcidclan/me-dmacplus-drawing-transfer
- The split-work ME benchmark: https://github.com/kan8223-dotcom/psp-me-bench (main.c, RESULTS.md)
- Published ME write-ups (Japanese): https://note.com/tanakaps/n/n8fd986d06853 , https://note.com/tanakaps/n/n021d8faf3b7b
- PSPBench (GEBENCH list-building costs; MEBENCH clock, latency, bandwidth, coherency and handoff, raw logs in
  `results/mebench/`, tables in `mebench/RESULTS.md`): https://github.com/SandstoneDev/PSPBench
- Hot Chips 16 PSP presentation (2004), ME clock range:
  https://old.hotchips.org/wp-content/uploads/hc_archives/hc16/3_Tue/8_HC16_Sess8_Pres1_bw.pdf
- PPSSPP source (`Core/HLE/sceSas.cpp`, `Core/HW/SasAudio.h`): https://github.com/hrydgard/ppsspp
