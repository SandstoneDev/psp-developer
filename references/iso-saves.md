# PSP homebrew ISO and persistent saves

Use a homebrew application and resources you own. Keep an independently tested PBP as a control when diagnosing an ISO build.

## Verify the image

Inspect the file list, resource paths and payload hashes with an independent ISO reader. If the image builder changes resource names, generate a lookup table and apply it consistently, including to streaming audio. Compare the complete ISO's SHA-256 after copying it to removable storage. Verify boot on the PSP model and launcher you support. [practice] On a PSP-3008 under ARK no homebrew image booted
(ISO, CSO and ZSO; plain ELF, compressed PRX and encrypted builds all powered the console off before `main()`), while
a commercial ISO on the same card did [measured: PSP-3008, PSPBench disc test]. Keep the PBP build as the shipping
default until the ISO boots on every target model. See [build-toolchain.md](build-toolchain.md) section 7.

## Give state a writable root

Asset and state paths are separate inputs. An ISO launcher can pass a disc path as argv[0], which is unsuitable as a base for writes. Use a read-only asset root and a writable device path for configuration, saves, logs and temporary files. Print both at startup so a report can distinguish the two. [practice]

For application-managed saves, handle a missing file as a new session and check the result of writes and closes. Two slots with a version, sequence and checksum let the next launch recover the latest valid slot after an interrupted write. In a migration, validate the written destination before marking completion. Keep the original until the new build reads the migrated state. [practice]

For native XMB save entries, use the PSPSDK Saved Data Utility. Choose stable game and slot identifiers. Initialize the parameter structure and size, start AUTOLOAD or AUTOSAVE, call the update function while its status is VISIBLE, call ShutdownStart at QUIT, and wait for NONE before reusing its buffers. Test XMB visibility and a repeat launch on hardware. [public: PSPSDK Saved Data Utility API]

## Diagnose on the console

Write a boot marker to the writable state directory before initializing assets or saves. If it is missing, try a small build that draws a visible screen before opening any file. Once boot is confirmed, check path routing, file operation results and memory headroom. Change one factor per trial. [practice]

On a PSP-3000, a homebrew ISO run reached the application and wrote two valid application-managed save slots. The same application exercised the native Saved Data Utility separately from PBP. Verify native saves from ISO as their own test. [measured: PSP-3000, homebrew save tests]

## Sources

- [PSPSDK Saved Data Utility API](https://github.com/pspdev/pspsdk/blob/master/src/utility/psputility_savedata.h)
- [PBP packaging and PARAM.SFO](packaging-eboot.md)
