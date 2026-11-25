# PSP implementation source map

Source review: 2026-11-26. These are pinned implementation references, not measured
speedups or a recommendation to replace an existing renderer. Recheck the selected
files and dependency licences before copying code. No upstream source or assets are
bundled with this skill.

## Choose a mechanism, then a library

For a port that already submits native GU geometry, first identify repeated work:
vertex conversion, CPU clipping, material/state changes, GE stall updates, allocation,
or asset I/O. Check whether its existing native cache, skin palette, list batching and
ME scheduler already solve that problem. A second renderer layer may add work.

Record a candidate as: source commit and function; current equivalent; proposed
invariant-preserving change; input/output and lifetime contract; exact file/dependency
licences; evidence required. Source features and advertised throughput are not PSP
performance measurements. Benchmark with the same image, clocks, scene and audio on
physical hardware, with a repeated control. Distinguish displayed frames, simulation
ticks and presentation waits. See [optimization-profiling.md](optimization-profiling.md)
and [instrumentation.md](instrumentation.md).

The source-level limitations below are observations at these pins, not hardware crash
reproductions. They are reasons to validate a path before borrowing it.

## Source pins and reuse boundaries

| Project and inspected revision | Useful starting point | Reuse boundary |
|---|---|---|
| [PSP-Forge 0c8c95d](https://github.com/Hauntlight/psp-forge/tree/0c8c95d22c62ef83d63ece24a6dd6d1006f5e0e4) | Native mesh cooker, GE skin, sprite batches | MIT runtime/tools; media separately |
| [ioQuake3-PSP 94b1d4f](https://github.com/Mayo1970/ioQuake3-PSP/tree/94b1d4ff533947b5d1bceb4230295c0038ab24e4) | Cached arena, clipping, specialization eligibility | GPLv2 port, file-specific later-version grants; dependencies separately |
| [ME feeder ef3f3cd](https://github.com/mcidclan/me-feed-graphics-engine/tree/ef3f3cd590a137a8da13a95536e4f1cdabc7879b) | Shared-RAM command producer | MIT; owns ME lifecycle |
| [Rust-PSP 0aeb0b5](https://github.com/overdrivenpotato/rust-psp/tree/0aeb0b54fff77497959fc62ac4e433d382dd11d9) | GU/GE command types, GUM/VFPU | MIT plus retained PSPSDK notice; assets/binaries separately |
| [Rust fork e4cc06f](https://github.com/AndrewAltimit/rust-psp/tree/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588) | SpriteBatch, cache types, synchronous DMA | Same component checks; ME/std claims need implementation review |
| [sceGu-librw 82d70ac](https://github.com/itsmeportproton/sceGu-librw/tree/82d70ac3105efec62a03019e12c04040e4bf0fd2) | RW-to-GU native formats and skin palettes | MIT core; experimental incomplete backend |
| [Simulant 087f6b4](https://github.com/Kazade/simulant-engine/tree/087f6b454a410efe46b5555d666d3a426bfe8c00) | Indexed submission, texture residency | Root LGPL2.1 vs LGPL3+ PSP headers; resolve exact scope |
| [Raylib4PSP 4fb1edb](https://github.com/raylib4Consoles/raylib4Psp/tree/4fb1edb8fcabf82b5706245d6b9e2ba69af76f84) | Platform glue for existing raylib games | zlib/libpng; implementation submodule/version caveat below |
| [M3D d170fd3](https://github.com/mills32/M3D-for-PlayStation-Portable/tree/d170fd31804c2bbcb5c7b027bae92f47281cf05a) | Small engine skin/VFPU and GU examples | GPL2 root; original AMGLib licence declared unknown |
| [PSPGL b6cbf16](https://github.com/pspdev/pspgl/tree/b6cbf1655384721b162bdd4903a18f37ecf73a9b) | Dirty state, native arrays, GE buffer lifetime | BSD3 core; SGI/Mesa/Kilgard and GPL test components separately |

Permissive core licences do not clear demo media, archives, generated assets or all
dependencies. Keep source and binary-distribution notices where required. GPL code
cannot simply be folded into a differently licensed combined program; establish
compatible terms and corresponding-source obligations first. Reading an algorithm
does not grant permission to copy its expression, and renaming a function does not
change its licence. This map offers source locations and engineering observations,
not a whole-repository rights clearance.

## PSP-Forge: native meshes and bounded skin palettes

The MIT runtime uses persistent aligned native vertex/index buffers with writeback
at load, plus GE weighted skinning. Read
[forge_mesh_load and drawing](https://github.com/Hauntlight/psp-forge/blob/0c8c95d22c62ef83d63ece24a6dd6d1006f5e0e4/runtime/src/video3d.c#L27)
and [forge_model3d_draw](https://github.com/Hauntlight/psp-forge/blob/0c8c95d22c62ef83d63ece24a6dd6d1006f5e0e4/runtime/src/anim3d.c#L521).
Its [sprite batch](https://github.com/Hauntlight/psp-forge/blob/0c8c95d22c62ef83d63ece24a6dd6d1006f5e0e4/runtime/src/video2d.c#L226)
groups same-texture 2D sprites; do not infer general 3D material batching from that.

The [glTF chunker](https://github.com/Hauntlight/psp-forge/blob/0c8c95d22c62ef83d63ece24a6dd6d1006f5e0e4/cli/cookers/gltf.py#L699)
checks palette size when merging chunks but not when a single triangle starts a new
chunk. A triangle can reference more than eight distinct nonzero joints across its
vertices. Validate the triangle's palette, weight count, GU vertex type, stride and
indices together. Reject or handle overflow explicitly; silently truncating a palette
is not quality-preserving. Skeleton reduction and weight-pruning cooker options also
change content. Use neutral 1/4/8-weight and overflowing-palette fixtures before real
content. The repository's demo assets are not cleared by its runtime MIT notice.

## ioQuake3-PSP: cached arenas, clipping and eligibility diagnostics

Read [PSP_ArenaTake](https://github.com/Mayo1970/ioQuake3-PSP/blob/94b1d4ff533947b5d1bceb4230295c0038ab24e4/code/psp/psp_draw.c#L166)
for a cached, aligned transient arena with per-submission writeback and retirement
after synchronization. This is an alternative for CPU-readback/clip-heavy transient
vertices, not a reason to recopy already persistent native meshes. Arena overflow
must be visible; skipping geometry is not a successful optimization.

[PSP_StaticWorldCheck](https://github.com/Mayo1970/ioQuake3-PSP/blob/94b1d4ff533947b5d1bceb4230295c0038ab24e4/code/psp/psp_static_world.c#L318)
rejects unsupported deformation, fog, lighting and shader-stage cases. Its classify
mode is useful as a pattern: record every rejection reason and actual eligible
coverage before enabling a specialized path. It is not a universal static-world fast
path. [State mirror](https://github.com/Mayo1970/ioQuake3-PSP/blob/94b1d4ff533947b5d1bceb4230295c0038ab24e4/code/psp/psp_qgl.c#L79)
and [clipper](https://github.com/Mayo1970/ioQuake3-PSP/blob/94b1d4ff533947b5d1bceb4230295c0038ab24e4/code/psp/psp_draw.c#L1187)
also need state invalidation, output-capacity and VFPU-thread checks. The port declares
GPLv2; inherited files may grant GPL-2.0-or-later. Do not assume that later-version
option for every new port file. Bundled zlib/JPEG terms are separate.

## Media Engine feeder and Rust implementations

### ME Feed Graphics Engine

The [ME producer](https://github.com/mcidclan/me-feed-graphics-engine/blob/ef3f3cd590a137a8da13a95536e4f1cdabc7879b/main.cpp#L7)
writes command words into uncached shared RAM. The
[main CPU](https://github.com/mcidclan/me-feed-graphics-engine/blob/ef3f3cd590a137a8da13a95536e4f1cdabc7879b/main.cpp#L140)
submits the list and synchronizes GE completion. This demonstrates command generation
on the second core, not normal PSPSDK/GU calls from it or direct ME access to GE MMIO.
It also does not establish a universal hardware prohibition on such access.

The [two list halves and allocator](https://github.com/mcidclan/me-feed-graphics-engine/blob/ef3f3cd590a137a8da13a95536e4f1cdabc7879b/main.h#L107)
still use a common tail vertex allocation. Reusing that payload while the previous
list consumes it is a source-inferred race risk: command double-buffering alone is
insufficient. Every command, index and vertex slot needs publication ordering and
retirement after its last GE consumer.

Its reset-vector bootstrap takes ownership of the entire ME. In a port with ME audio,
put bounded geometry jobs in the existing owner/scheduler with audio deadlines,
generation IDs, cancellation, suspend and exit handling. Do not start an independent
ME runtime alongside it. This MIT sample is a research starting point, not a complete
drop-in lifecycle. See [media-engine.md](media-engine.md).

### Rust-PSP and the AndrewAltimit fork

The [original GU encoder](https://github.com/overdrivenpotato/rust-psp/blob/0aeb0b54fff77497959fc62ac4e433d382dd11d9/psp/src/sys/gu.rs#L864)
is useful for comparing GE command packing, float24 payloads, vertex flags and list
stall publication. Preserve the MIT and retained PSPSDK notices when reusing covered
code. A different language is not itself a performance improvement.

The fork adds real [SpriteBatch](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/gu_ext.rs#L173),
[typed cache pointers](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/cache.rs#L80)
and [VFPU helpers](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/simd.rs#L67).
These improve expression of some contracts, not exclusive GE ownership, allocation
bounds or full render-state restoration automatically. Its
[DMA helper](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/dma.rs#L42)
calls synchronous sceDmacMemcpy after source writeback; destination invalidation is
explicit, and DMA completion is not GE retirement. Include every cache/fence cost in
a comparison; do not advertise asynchronous overlap from this API.

At this pin [me_boot](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/me.rs#L91)
calls an assembly entry as a normal function, and that
[entry](https://github.com/AndrewAltimit/rust-psp/blob/e4cc06f6fa50fa45dc3ae8b332e8a2b67625f588/psp/src/asm/me.S#L46)
changes CP0 state and the calling core's stack. The inspected path has no demonstrated
second-core launch sequence. Treat MeExecutor as unverified, not working hardware ME
support, and do not run it as a probe in a live game. Its CI emulator checks cannot
prove an ME/cache protocol. The std support is also explicitly experimental.

For C/C++ ports, a small reviewed encoder/helper or narrow C ABI may be more suitable
than introducing nightly Rust, allocator/panic/unwind, import and packaging ownership.
The core MIT label does not clear bundled assets: Codystar TTF declares OFL, while
other fonts/demo media and prebuilt unwind archives need separate provenance checks.

## RenderWare and other engines

### sceGu-librw

[skinInstanceCB](https://github.com/itsmeportproton/sceGu-librw/blob/82d70ac3105efec62a03019e12c04040e4bf0fd2/src/psp/pspskin.cpp#L96)
builds native batches with local bone palettes, remaps weights and deduplicates
vertices; [skinRenderCB](https://github.com/itsmeportproton/sceGu-librw/blob/82d70ac3105efec62a03019e12c04040e4bf0fd2/src/psp/pspskin.cpp#L303)
uploads matrices and uses GE skinning. This is a real mechanism worth comparing
against an existing skin encoder, not proof that a full library swap helps.

The [first-triangle path](https://github.com/itsmeportproton/sceGu-librw/blob/82d70ac3105efec62a03019e12c04040e4bf0fd2/src/psp/pspskin.cpp#L68)
can accept a union larger than eight bones, drop excess entries and renormalize
remaining weights. A quality-preserving consumer needs a lossless fallback, not that
truncation. [MatFX](https://github.com/itsmeportproton/sceGu-librw/blob/82d70ac3105efec62a03019e12c04040e4bf0fd2/src/psp/psppipe.cpp#L329)
currently falls back to plain geometry; only the first UV/morph target is packed and
uninstance paths assert. The README calls the backend not yet usable. Texture paths
include unswizzled system-RAM data and paletted-format limitations. Do not trade
current material, alpha, texture or animation semantics for a simpler demo pipeline.

The core is MIT, with separate notices for LodePNG, ImGui/ImGuizmo and other bundled
components. Audit exact selected files/dependencies and retain upstream authorship.
RenderWare-like names are not a guest/native ABI: a translated game's pointers,
layouts, ownership and platform-specific plugins still need an explicit bridge.

### Simulant Engine

At this pin the [build requests C++20](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/CMakeLists.txt#L5).
The [PSP render visitor](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/simulant/renderers/psp/psp_render_queue_visitor.cpp#L74)
disables GE lighting; VertexConverter performs software per-vertex PBR and packs
4444 colours. This is not evidence of a faster hardware-skin path or image parity.

Its [indexed submission](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/simulant/renderers/psp/psp_render_queue_visitor.cpp#L500)
uses stamps to convert each referenced vertex once and remaps indices. Study that
work-elimination idea when duplicate conversion is actually measured. Account for
scratch memory, input generations, transforms and the expanded fallback. Its
[texture manager](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/simulant/renderers/psp/psp_texture_manager.cpp#L359)
has bind avoidance and RAM/VRAM residency, but ID-only caching is insufficient if
palette/filter/wrap/mip state changes. VRAM movement needs last-consumer retirement.

[Root LICENSE](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/LICENSE#L2)
contains LGPL2.1 while [PSP implementation headers](https://github.com/Kazade/simulant-engine/blob/087f6b454a410efe46b5555d666d3a426bfe8c00/simulant/renderers/psp/psp_renderer.cpp#L7)
say LGPL3-or-later, and other boilerplate differs. Resolve exact file terms before
reuse. Static LGPL linking is not automatically a requirement to GPL the whole game,
but relinkability, library modifications, notices and version-specific obligations
matter. Demo assets have separate grants; a core licence does not cover them all.

### M3D Engine

[AMG_RenderSkinnedActor](https://github.com/mills32/M3D-for-PlayStation-Portable/blob/d170fd31804c2bbcb5c7b027bae92f47281cf05a/M3D_LIBS/AMGLib/AMG_ModelAnim.cpp#L286)
uses two GE bone slots for its custom rigid-assignment format. Vertices have one
bone ID and triangle grouping uses min/max IDs; this is not general four-influence
skinning. A third distinct bone in a triangle is not represented losslessly by
that conversion. [AMG_VFPU](https://github.com/mills32/M3D-for-PlayStation-Portable/blob/d170fd31804c2bbcb5c7b027bae92f47281cf05a/M3D_LIBS/AMGLib/AMG_VFPU.cpp#L169)
contains real vector/matrix assembly, but ABI/context, precision and workload still
determine whether a kernel is useful.

The [root licence](https://github.com/mills32/M3D-for-PlayStation-Portable/blob/d170fd31804c2bbcb5c7b027bae92f47281cf05a/LICENSE.md#L1)
is GPL2; the [README](https://github.com/mills32/M3D-for-PlayStation-Portable/blob/d170fd31804c2bbcb5c7b027bae92f47281cf05a/README.md#L26)
explicitly says the original AMGLib licence is unknown. A later root licence choice
does not establish permission for inherited code. OSL, Bullet, particle code, audio
libraries, checked-in binaries and demo assets require their own review. Treat this
as a learning reference, not an approved source of permissive code or ready-made PRXs.

## Raylib4PSP: choose the actual implementation and backend

The wrapper README advertises a raylib 6.0 sync, but the `raylib` gitlink in its
[committed wrapper tree](https://github.com/raylib4Consoles/raylib4Psp/tree/4fb1edb8fcabf82b5706245d6b9e2ba69af76f84)
points to `328aab8fb4f99ec1ca71b528e594a0430d2b7bdf`, whose
[version macros](https://github.com/mcidclan/raylib4Consoles/blob/328aab8fb4f99ec1ca71b528e594a0430d2b7bdf/src/raylib.h#L90)
declare 5.5. A submodule branch hint does not change the checked-out gitlink revision.
Resolve the discrepancy before relying on a new API.

Both [PSP build targets](https://github.com/mcidclan/raylib4Consoles/blob/328aab8fb4f99ec1ca71b528e594a0430d2b7bdf/src/Makefile#L330)
select OpenGL 1.1. The native platform uses EGL/PSPGL; the alternative adds SDL2.
[rlgl's GL1.1 path](https://github.com/mcidclan/raylib4Consoles/blob/328aab8fb4f99ec1ca71b528e594a0430d2b7bdf/src/rlgl.h#L1434)
forwards immediate calls; its GL3/ES2 batching and shader features do not automatically
apply to this PSP path. [UpdateModelAnimation](https://github.com/mcidclan/raylib4Consoles/blob/328aab8fb4f99ec1ca71b528e594a0430d2b7bdf/src/rmodels.c#L2368)
contains CPU vertex/bone loops, not evidence of GE weighted skin submission.

Useful for porting an existing raylib application. A direct GU application should
justify the extra abstraction before adopting it. Preserve its existing teardown:
[ClosePlatform](https://github.com/mcidclan/raylib4Consoles/blob/328aab8fb4f99ec1ca71b528e594a0430d2b7bdf/src/platforms/rcore_psp.c#L724)
is still a TODO followed by firmware exit, not a complete audio/ME/GE/module shutdown.
Core code is zlib/libpng licensed; dependencies and sample assets need separate review.

## PSPGL: state words, native arrays and last-consumer ownership

[Register cache](https://github.com/pspdev/pspgl/blob/b6cbf1655384721b162bdd4903a18f37ecf73a9b/pspgl_context.c#L9)
distinguishes cached state words from action/trigger writes. Coalescing identical state
is useful; dropping an action because its word is unchanged is not. Out-of-band GU/GE
commands must invalidate any affected mirror.

[Locked arrays](https://github.com/pspdev/pspgl/blob/b6cbf1655384721b162bdd4903a18f37ecf73a9b/glLockArraysEXT.c#L16)
can reuse native same-buffer layouts; other arrays need conversion and explicit
immutability. [List buffer pinning](https://github.com/pspdev/pspgl/blob/b6cbf1655384721b162bdd4903a18f37ecf73a9b/pspgl_dlist.c#L154)
retains data until the last consuming GE list completes. This ownership discipline
matters more than the particular wrapper API: include textures, vertices, indices,
called sublists and ME-produced data, including list rollover and cache eviction.

Core implementation is BSD-3-Clause. GL headers include Mesa/SGI/Kilgard notices,
and `test-q3` includes GPL code. Do not describe the entire repository as BSD or copy
test assets/code along with an isolated implementation file.

## Optional port diagnostics: SandstonePSPTools

[SandstonePSPTools](https://github.com/SandstoneDev/SandstonePSPTools) provides
SandstoneDebug (a C library plus matching kernel PRX) and SandstoneProfiler (C++17
frame scopes, GE markers/counters and captures converted for Perfetto). It is an
optional diagnostic dependency, not a replacement renderer. Review its
[integration guide](https://github.com/SandstoneDev/SandstonePSPTools/blob/77023369ee39fdb984777668236813be291c2cdc/docs/integration.md)
and [profiler guide](https://github.com/SandstoneDev/SandstonePSPTools/blob/77023369ee39fdb984777668236813be291c2cdc/docs/profiler.md)
before selecting it.

- Build the crash library and PRX from the same revision. Initialize on the application
  thread, keep the exact-build linker map, and verify handler/watcher arming evidence;
  a successful module start alone does not prove an armed catcher. Route HOME through
  normal teardown, call shutdown before firmware exit, and keep deliberate faults in
  a separate development test. An unavailable catcher is a diagnostic status.
- Check existing GU signal/finish callback ownership. GE mode reserves signal IDs
  `0x7000..0x701F`, forwards existing callbacks and restores them at shutdown. Its guide
  assumes one synchronized list per measured frame; audit any pipelined/multi-list
  renderer rather than changing its lifetime model just to attach the profiler.
  CPU-only mode is available. Marker intervals can include CPU list-construction
  stalls, so they are not necessarily pure GE execution time.
- Capture into RAM and save outside measured frames. Review logs/memory windows before
  sharing. Use host tests/emulation for integration checks and physical PSP for
  timings, ME behavior and memory safety. No tool or firmware installation is implied
  by following this reference.
- The inspected [LICENSE](https://github.com/SandstoneDev/SandstonePSPTools/blob/77023369ee39fdb984777668236813be291c2cdc/LICENSE)
  is MIT text **with an additional commercial-game restriction**, not standard MIT.
  Commercial game use requires express written permission under those terms. Check
  the revision's exact licence before adding it to a consumer.

## Small experiments with useful stop conditions

1. Count conversion bytes, redundant state, GE kicks, cache eligibility reasons and
   last-consumer retirements in existing paths; export aggregates outside the timed
   loop. Zero means little unless path coverage and failure states are visible.
2. Compare cached transient storage plus range writeback against the current storage
   only where the CPU reads those vertices again. Keep geometry, texture formats,
   memory budget and retirement policy fixed. Stop on image differences, dropped
   draws, audio underruns or missing hardware benefit.
3. Validate native skin fixtures at supported weight counts and palette overflow;
   compare poses, matrices, stride, indices and clipping. Do not prune skeletons,
   reduce population or lower image quality to manufacture a faster result.

These are candidate experiments. No FPS improvement, hardware compatibility or
exhaustive licensing clearance is asserted by this source survey.

For more NPCs or traffic, budget the complete actor path: simulation, spatial queries,
collision, animation/cache residency, streaming, draw submission and sound. A faster
mesh submit does not by itself create room for more actors. Establish the unchanged
density baseline first, then measure density as a separate variable. [practice]

When using recovered source from another platform to understand a port, verify the
actual target's layouts, units, side effects, callbacks and dependency generations.
A repeated query may mutate scan state or resource priority; a visibility test may
also request streaming. A hooked reconstruction may still call original code rather
than implement the body. It is not automatically an independent or permissively
licensed engine, nor an oracle for another platform's visuals. Compare against the
intended original platform and prove any replacement against its actual version.
See [recompiled-port-lessons.md](recompiled-port-lessons.md). [practice]
