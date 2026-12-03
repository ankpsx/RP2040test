# RP2040 FusionPixel TXT Reader V3.1 — README

> 仓库根目录是可直接部署到 Raspberry Pi Pico RP2040 的 MicroPython 运行文件包，同时记录程序功能、硬件接线、状态保存和实机验收情况。
> 复制仓库根目录内的四个运行文件到 Pico 根目录即可；Pico 会自动执行根目录的 `main.py`。
> Source of truth: 仓库根目录中的 `main.py`、`sh1106.py`、`ufont.py` 与 `FusionPixel_12.bmf`。如文档与代码不一致，以代码为准并更新本文档。

## 0. Pico 部署与自动启动

仓库根目录就是复制到 Pico 的运行包。请将以下四个文件直接复制到 Pico 的根目录，不要把整个 `main` 文件夹嵌套复制：

```text
Pico/
├── main.py
├── sh1106.py
├── ufont.py
├── FusionPixel_12.bmf
├── your_book.txt
├── reader_a.json       # 程序运行后自动创建
├── reader_b.json       # 程序运行后自动创建
└── reader_tmp.json     # 保存状态时临时使用
```

- `main.py` 是 MicroPython 的自动启动入口；Pico 上电或软重启时会自动执行它。
- `sh1106.py` 是 OLED 驱动，`ufont.py` 是字库渲染模块，`FusionPixel_12.bmf` 是中文字体文件；四个文件必须放在 Pico 根目录同一级。
- UTF-8 编码的 `.txt` 小说也放在 Pico 根目录，阅读器会自动扫描。
- `reader_a.json`、`reader_b.json` 保存阅读进度、书签、历史和设置。更新程序时不要删除这两个文件。
- `tools/` 中的 BDF 字体源文件和转换脚本仅用于开发，不需要复制到 Pico。
- 仓库根目录中的 `README.md` 是说明文档，不需要复制到 Pico。

## 1. Project overview

- Project: lightweight TXT e-book reader for Raspberry Pi Pico RP2040.
- Runtime: MicroPython v1.29.0.
- Display: 128x64 SH1106 SPI OLED, rotated 180 degrees.
- Font: `FusionPixel_12.bmf`, loaded through `ufont.BMFont`.
- Main program: `main.py`.
- Display driver: `sh1106.py`.
- Font renderer: `ufont.py`.
- Font file: `FusionPixel_12.bmf`.
- Text files: UTF-8 `.txt` files in the Pico root directory.
- The reader is designed for constrained RAM: it reads text incrementally instead of loading a whole book into memory.

## 2. Hardware wiring

| Component signal | Pico GPIO / pin |
|---|---|
| OLED GND | GND, physical pin 38 |
| OLED VCC | 3V3(OUT), physical pin 36 |
| OLED D0 / SCK | GP18, physical pin 24 |
| OLED D1 / MOSI | GP19, physical pin 25 |
| OLED RES | GP20, physical pin 26 |
| OLED DC | GP16, physical pin 21 |
| OLED CS | GP17, physical pin 22 |
| Previous / menu-up button | GP14 to GND |
| Next / menu-down button | GP15 to GND |

Buttons use internal pull-up resistors. A pressed button reads low.

## 3. Implemented user-facing features

### Reading and text layout

- Scans the root directory for `.txt` files; maximum discovered file count is 30.
- Opens UTF-8 text files and decodes UTF-8 characters incrementally.
- Reads from file offsets; does not load the entire book into RAM.
- Displays up to 4 body rows per page.
- Uses a 128-pixel line width.
- Character width estimate: 8 pixels for ASCII, 12 pixels for non-ASCII characters.
- Skips blank lines and lines containing only whitespace; skipped lines do not consume display rows.
- Indents the first rendered line of a paragraph by 24 pixels (three ASCII spaces in the current rendering path); automatic wrapped continuation lines are intended to remain unindented.
- Attempts to keep Chinese punctuation from appearing at the beginning of a wrapped line.
- Shows current page and estimated/derived total page count at the bottom-right as `Pcurrent/total`, using a built-in 5x7 bitmap font.
- Does not display a book title or a bottom progress bar on the reading screen.
- If the custom font cannot be loaded, falls back to the OLED built-in text renderer; Chinese text is not supported by that fallback.

### Page navigation

- GP14: previous page while reading.
- GP15: next page while reading.
- Builds the page-offset index progressively in the background after displaying the restored reading page. GP14 uses binary search after the index is complete; before completion it uses page history and sparse-checkpoint fallback.
- Keeps a short in-RAM page-offset history (maximum 32 entries) for forward navigation and as a low-memory fallback. If allocating the full index fails, the reader falls back to sparse checkpoints every 32 pages.
- The first-page boundary is enforced: pressing GP14 at P1 keeps the reader at byte offset 0, resets page history, and redraws the actual first page.
- Supports direct page-number navigation through the Go To Page menu.
- Go To Page supports hold-to-accelerate adjustment: short press changes 1 page; holding for 1–2 seconds changes 5 pages per repeat, 2–3 seconds changes 20, and 3+ seconds changes 50. GP14 decreases and GP15 increases; the target is clamped to page 1 and, once the full index is complete, the known final page. This acceleration is isolated to the Go To Page screen; normal navigation repeat behavior is unchanged.
- Total pages are counted by scanning the file with the reader's page-splitting logic. This can take time for large books.
- Automatic page turning can be enabled or disabled.
- Automatic page-turn interval options: 2, 3, 5, 8, 10, 15, 20, or 30 seconds.

### Menu and library functions

The main menu contains:

1. Continue reading
2. Select book
3. Auto page-turn on/off
4. Page-turn speed
5. Night mode
6. Go to page
7. Save bookmark
8. Load bookmark
9. Bookmark list
10. Reading history
11. Chapter list
12. Language
13. Save and exit
14. Automatic deep sleep timeout

- Automatic sleep timeout options: Off, 1, 3, 5, 10, 15, or 30 minutes.
- Default is 5 minutes. The setting is persisted in the A/B state files; older state files without this field default to 5 minutes.
- Any physical button transition on GP14 or GP15 resets the inactivity timer. Automatic page turns do not reset it.
- When the timeout expires, the reader saves its state, turns off the SH1106 OLED, and enters USB-compatible polling standby.
- Standby polls GP14/GP15 every 20 ms using `time.sleep_ms(20)`. It does not call `machine.idle()`, `lightsleep()`, or `dormant`, and does not install temporary GPIO IRQ handlers.
- USB and CPU remain running. This prioritizes USB CDC/Thonny communication stability over low power; it is not hardware deep sleep.
- On wake, the reader waits for button release, resets key-scanner state, restores the OLED and current screen, then executes the wake button's normal action (GP14 previous, GP15 next, both buttons short-combo).

- File picker browses discovered TXT files.
- Bookmark storage limit: 3 entries. A bookmark stores filename, byte offset, and page number.
- Reading history storage limit: 5 books. The most recently opened book is placed first; an existing entry for the same filename is replaced.
- Chapter scanner stores up to 20 chapter headings.
- Chapter heading detection is a simple prefix match for `第`, `Chapter`, `CHAPTER`, `chapter`, `卷`, and `篇`.
- Chapter scanning reads physical lines with a maximum read length of 128 bytes and stores the heading text (up to 18 characters) and its file offset. This is heuristic, not a full EPUB/TXT chapter parser.
- Night mode inverts foreground/background display colors.
- UI language can be toggled between English and Simplified Chinese. The selected language is persisted.
- Main menu, file picker, bookmark/history/chapter pages, Go To Page screen, startup empty-library screen, and mapped status messages have bilingual labels.

### Button interaction

- GP14 short press: previous page / previous list item.
- GP15 short press: next page / next list item.
- Press both buttons briefly: open menu from reader; confirm/select in menus and sub-pages.
- Press both buttons for at least 900 ms: save state and return to reader.
- Single-button long hold repeats navigation after an initial 450 ms delay, then every 180 ms.
- Debounce interval: 35 ms.
- In the Go To Page screen, GP14 decreases the target page and GP15 increases it; both buttons briefly confirms.

## 4. Persistence and recovery

Persistent files in the Pico root directory:

- `reader_a.json`: state backup slot A.
- `reader_b.json`: state backup slot B.
- `reader_tmp.json`: temporary file used during a save operation.
- `idx_XXXXXXXX.pidx`: automatically generated persistent page-offset cache, stored separately from reader state. Do not rename or edit it manually; deleting it only causes that book's index to be rebuilt.

Persisted values include:

- Monotonically increasing state sequence number.
- Current filename.
- Current byte offset and page number.
- Bookmarks.
- Reading history.
- Auto page-turn setting and speed.
- Night mode.
- UI language.
- Automatic sleep timeout selection index (`sleep`; defaults to 5 minutes for older state files).

Save behavior:

- Periodic save when state is dirty, after approximately 10 seconds.
- Save after every 5 page changes.
- Important actions such as bookmark save and menu changes also trigger saves.
- Uses alternating A/B slots and a temporary file so that the other slot remains as a fallback during a save.
- Current source supports the newer envelope format: outer JSON object with a `payload` string and a CRC32 value. CRC32 is calculated over the UTF-8 bytes of the exact payload string. On read, the payload CRC is checked before parsing the payload JSON.
- Reader also contains compatibility handling for earlier flat JSON state files, including legacy files without CRC.
- Do not delete `reader_a.json` or `reader_b.json` during normal program updates: they may contain the user's reading progress and bookmarks.

**Validation status:** The payload-based CRC implementation is present in the source. Historical tests reported `Save state error: State CRC verification failed`; this document does not claim that CRC save/reboot recovery has passed a fresh physical test. If the error reappears, capture the complete Thonny Shell output and inspect the exact temporary file contents and MicroPython filesystem behavior before changing the implementation.

## 5. Memory management

- Page cache limit: 8 pages.
- Cache logic attempts to keep at least approximately 30 KB free RAM and shrinks the cache toward a minimum of 3 pages when memory is low.
- Avoids running garbage collection after every page render; it performs a grouped collection once per 16 rendered pages, while retaining low-memory cache-reduction safeguards.
- ufont.BMFont also reserves a reusable 128x12 monochrome line-staging buffer (192 bytes) for the SH1106 row-batched text path.
- Builds a compact unsigned-integer offset index with one 32-bit file offset per page. This uses approximately 4 bytes per page, in addition to normal reader memory. If index growth raises `MemoryError`, the full index is discarded and the reader retains sparse 32-page checkpoints as a fallback.
- Chapter list limit: 20; bookmarks limit: 3; history limit: 5.
- These are best-effort low-memory safeguards, not a guarantee that every very large file will fit or run without memory pressure.

## 6. Important implementation constants

| Constant | Current value | Meaning |
|---|---:|---|
| `PAGE_LINES` | 4 | Body rows per page |
| `SCREEN_WIDTH` | 128 | OLED width in pixels |
| `MAX_BOOKMARKS` | 3 | Maximum bookmarks |
| `MAX_HISTORY` | 5 | Maximum reading-history entries |
| `MAX_CHAPTERS` | 20 | Maximum detected chapter headings |
| `MAX_FILES` | 30 | Maximum TXT files listed |
| `PAGE_CACHE_LIMIT` | 8 | Maximum cached pages |
| `CACHE_MIN_FREE` | 30000 | Approximate free-RAM threshold |
| `PAGE_CHECKPOINT_INTERVAL` | 32 pages | Interval between sparse fallback page-offset checkpoints |
| `page_render_count` | 16 pages | Grouped garbage-collection interval |
| SPI baud rate | 4,000,000 Hz | OLED SPI communication clock |
| `SAVE_INTERVAL` | 10000 ms | Periodic save interval |
| `SAVE_EVERY_PAGES` | 5 | Save after this many page changes |
| `COMBO_LONG_MS` | 900 ms | Two-button long-press threshold |
| `DEBOUNCE_MS` | 35 ms | Button debounce interval |
| `SLEEP_OPTIONS` | `[0, 1, 3, 5, 10, 15, 30]` minutes | Automatic standby timeout choices |
| `DEFAULT_SLEEP_INDEX` | 3 | Default timeout is 5 minutes |
| `REPEAT_DELAY` | 450 ms | Single-button repeat start delay |
| `REPEAT_INTERVAL` | 180 ms | Single-button repeat interval |
| Go To Page hold acceleration | 1 / 5 / 20 / 50 pages | Step size at <1s / 1–2s / 2–3s / ≥3s hold |

## 7. Current source layout

The main source is organized approximately as follows:

- Configuration and hardware initialization.
- OLED rendering helpers and page-number bitmap font.
- Root-directory TXT file scanning.
- A/B state persistence, CRC verification, and legacy compatibility.
- UTF-8 character decoding and character-width calculation.
- Incremental page reader, blank-line filtering, paragraph indentation, punctuation wrapping.
- Page cache and reader display.
- Reading-history update and book opening.
- Next/previous page navigation and direct page jump.
- Chapter scanning.
- Bookmark save/load.
- Bilingual messages and menu.
- File picker, bookmark list, history list, chapter list, and page-jump screen.
- Two-button combo handling, single-button navigation, debounce and repeat.
- Startup recovery and main event loop.

## 8. Known limitations

- A first-time full-book index still takes time on large TXT files. The persistent page-offset cache uses format version 2 and stores a CRC32 fingerprint of the complete TXT content. On each book open, the file is streamed in bounded 1,024-byte blocks to validate content before a cache hit is accepted; this detects same-name/same-size edits even when modification time is unavailable. The user physically verified CRC32 changes for a same-name/same-size edit, cache reuse, malformed-cache recovery, interrupted-write recovery, and subsequent cache reuse.
- The total page count is temporarily shown as unknown while background indexing is in progress.
- LF, CRLF, and CR line-ending combinations have not all been independently verified.
- The current payload-based CRC state format and A/B state-file recovery should continue to be monitored; do not delete `reader_a.json` or `reader_b.json`.
- Cache format v2 same-name/same-size content validation, malformed-cache rebuild, interrupted-write recovery, and subsequent cache reuse have now been physically exercised by the user; see the hardware acceptance table.
- Chapter detection is heuristic and may miss headings or classify ordinary lines beginning with configured prefixes.
- Long filenames and chapter headings may exceed the 128-pixel display width; horizontal scrolling is not implemented.
- The font fallback uses the OLED built-in text renderer and cannot correctly display Chinese.
- Page-cache and free-RAM thresholds are approximate; unusually large books and long sessions still require practical monitoring.
- Actual board-level standby current has not been measured. OLED display-off does not disconnect OLED VCC or the Pico regulator.

## 8.1.1 Persistent cache content-validation update (2026-12-04)

- Cache format version increased from 1 to 2; old cache files are intentionally treated as invalid and rebuilt once.
- Added a streaming CRC32 pass over the complete TXT file using 512-byte reads. RAM use stays bounded; no full-book buffer is allocated.
- The cache header now stores the source-content CRC32. A cache hit requires matching filename, file size, modification time where available, full-content CRC32, cache CRC32, and valid page offsets.
- If content checksum calculation fails, cache reuse and cache saving are disabled for that open; normal background page indexing still proceeds.
- This change does not alter the page parser, page-offset generation, 4ms background work budget, button handling, standby behavior, or reader state files.
- Physical verification: same-name/same-size content edits changed CRC32 from `c7b34eb6` to `64f1ba21` and forced a rebuild; cache reuse and recovery after malformed/interrupted cache writes were also confirmed. Current checksum pass takes about 109ms on the 91,552-byte test TXT.

## 8.1 Hardware acceptance summary

Only final outcomes are retained here; detailed button-by-button procedures, historical troubleshooting logs, and intermediate test transcripts are intentionally omitted.

| Feature | Final status |
|---|---|
| TXT reading, Chinese/English/numbers/punctuation rendering | PASS |
| Paragraph indentation, automatic wrapping, page layout | PASS for the tested TXT |
| GP14 previous-page and GP15 next-page navigation | PASS |
| Fast repeated forward/backward navigation and page-number consistency | PASS |
| Go To Page hold-to-accelerate adjustment | PASS — user confirmed short-press and hold-to-accelerate behavior works on the physical Pico |
| 64-entry glyph bitmap cache and forward/backward rendering regression | PASS — user confirmed 50 pages forward and 50 pages backward; measured average draw time improved from about 203.7ms to 165.9ms |
| Reusable SH1106 line-batched glyph rendering | PASS — user confirmed normal Chinese/English/punctuation rendering, layout, night mode, line ends, and forward/backward navigation; 12 draw samples averaged 146.4ms (median 152.2ms, range 101.6–181.1ms), about 10.7% below the Phase 4.2 average of 163.9ms |
| Direct MONO_HLSB byte-level glyph composition experiment | FAILED — user reported full-screen garbled output; reverted immediately to the Phase 4.3 renderer |
| Previous-page navigation with completed persistent index | PASS — GP14 previous-page and GP15 next-page both physically retested after restoring `find_page_index()`; user confirmed both directions work |
| First-page boundary protection | PASS |
| Reading-position restoration | PASS |
| OLED-off polling standby and GP14/GP15 wake behavior | PASS |
| Thonny USB CDC/REPL recovery after Ctrl+C | PASS |
| Background indexing: immediate display, navigation during indexing, final page count and full-index navigation | PASS |
| Persistent page-offset cache (first build and second-open reuse) | PASS — first build saved 858 offsets; after editing the TXT, the rebuilt 857-page cache was loaded after reboot without starting a background scan |
| Persistent cache invalidation after TXT size changes | PASS — edited test book rebuilt from 858 to 857 pages |
| Same-name/same-size content replacement with cache format v2 full-file CRC32 | PASS — CRC changed from `c7b34eb6` to `64f1ba21` with filename and size unchanged; old cache was not reused and 857 pages were rebuilt |
| Malformed cache recovery and interrupted-write recovery | PASS for observed recovery result — both cases rebuilt 857 pages and saved a valid cache; exact internal rejection branch was not separately logged |
| Different line-ending formats (LF/CRLF/CR) | Not fully tested |
| Switching books while an earlier background index is still running | Not yet verified |
| Full-index allocation failure / sparse-index fallback | Not yet verified |
| State-file recovery under unexpected power interruption | Not freshly verified |
| Actual standby current measurement | Not measured |

The PASS results above describe the user's reported physical-device outcomes. The 2026-12-04 regression retest confirms GP14 previous-page and GP15 next-page navigation with the completed persistent index loaded from cache. They do not imply that unlisted edge cases have been tested.

## 9. Development and update rules for AI assistants

- Repository: `ankpsx/RP2040test`.
- Active development branch: `main`.
- Main file: `main.py`.
- Before modifying code, fetch the latest `main` branch README and source file versions; use their current blob SHAs for sequential updates.
- Preserve the user's hardware wiring and `FusionPixel_12.bmf` unless explicitly asked to change them.
- The Pico runtime files are `main.py`, `sh1106.py`, `ufont.py`, and `FusionPixel_12.bmf`, all placed directly in the Pico root directory.
- Do not delete or reset `reader_a.json` or `reader_b.json`; they contain user data.
- Make narrowly scoped changes and inspect the updated source before delivery.
- Distinguish code committed to GitHub from code tested on physical hardware. Never claim physical validation unless the user reports it.
- Every program or build-process modification must be accompanied by a README update in the same work session.
- Keep this README concise: retain final PASS / pending / not-tested outcomes and relevant performance measurements, but remove detailed acceptance procedures, step-by-step test logs, repeated troubleshooting history, and obsolete intermediate implementation narratives.
- For every new conversation about this project, read the latest `README.md` first, then inspect the current `main.py`. Treat the README as the primary cross-conversation project status and handoff document.

## 10. Current Pico deployment package

| File | Purpose | Copy to Pico |
|---|---|---|
| `main.py` | Reader program and automatic startup entry point | Yes |
| `sh1106.py` | SH1106 OLED driver | Yes |
| `ufont.py` | BMF font renderer | Yes |
| `FusionPixel_12.bmf` | Fusion Pixel 12px bitmap font | Yes |
| `README.md` | Project documentation | No |

Do not create a nested `main/` directory on the Pico. The four runtime files belong directly in the Pico root directory.

## 11. Current performance baseline

Measurements from the user's Raspberry Pi Pico RP2040 using the same 91,644-byte, 858-page TXT file:

| Metric | Current result |
|---|---:|
| Startup preparation (state load + file scan) | 19.7ms |
| First page rendering | 275.5ms |
| `open_book` total | 291.8ms |
| `program_to_reader` | 458.7ms |
| Background full indexing | 29,814.7ms, no button input, index-only parser |
| Final page count | 858 |
| Page-offset index entries | 858 |

The background-index design reduced the time before the reading page appears from about 17.6 seconds to about 0.292 seconds for this test file. The latest 29.8-second index run included button operation and is not a clean no-input comparison. The remaining performance target is index completion time; do not sacrifice input responsiveness or accepted navigation behavior.

## 12. Next performance optimization roadmap (read before continuing)

### Current goal

Continue reducing page-rendering time from the physically re-confirmed Phase 4.3 baseline, while preserving exact display output, pagination, and responsive GP14/GP15 navigation. The dominant measured cost is font/body drawing; page reads and OLED transfer are comparatively small.

### Recommended order

1. **Phase 4.6 — rendering-cost diagnostics (next; instrumentation only).**
   - Measure the internal stages of the existing `BMFont.text()` path separately: glyph-cache lookup, glyph-buffer copy, glyph-to-row `FrameBuffer.blit()`, and completed-row transfer to the SH1106 framebuffer.
   - Aggregate timing counters and report sampled/summary results; do not print a serial line for every character.
   - Do not change glyph data, draw order, FrameBuffer formats, row width, line clipping, character advance, wrapping, or display output.
   - Establish a repeatable Pico baseline using the same TXT and comparable page-navigation samples before proposing an optimization.

2. **Reduce Python overhead only where Phase 4.6 identifies a measurable cost.**
   - Potential targets include repeated attribute lookups, avoidable helper calls, and temporary object creation.
   - Preserve the existing Phase 4.3 FrameBuffer operations and their semantics; change one small operation at a time and compare on the physical Pico.

3. **Review glyph-cache sizing only with hit-rate and RAM evidence.**
   - The current 64-entry FIFO cache is physically verified. Do not increase its size by assumption; measure cache hits, misses, and free RAM during representative reading first.
   - Long-session memory stability remains a separate monitoring item.

4. **Keep the persistent index/cache path stable.**
   - Background indexing, 4ms resumable slices, automatic-standby suppression during indexing, and persistent cache validation/recovery have already been physically exercised.
   - Do not mix index/parser changes into the page-rendering optimization phase.

### Requirements for every optimization stage

- Update this README whenever code or build behavior changes.
- Record changed files, concise implementation notes, measured before/after performance, and final acceptance status.
- Compare against the same 91,644-byte / 858-page TXT where possible.
- Preserve and re-check reading-position restore, page numbering, P1 boundary, Chinese punctuation, paragraph layout, and GP14/GP15 navigation.
- Mark changes as pending until the user confirms physical Pico testing.
- Do not change wiring, SPI frequency, font assets, button timing, or accepted behavior without explicit authorization.

## 13. Phase 1 — background index timing diagnostics (2026-12-04)

The current diagnostic build adds timing counters to `step_page_index_scan()`. It does not change the page parser, page boundaries, index data, button handling, or the main-loop delay.

When the full background index completes, the serial console prints:

- `parse`: cumulative time spent inside `_read_page_uncached()`.
- `avg_parse` / `max_parse`: average and longest single-page parser time.
- `write`: cumulative time spent appending page offsets and sparse checkpoints.
- `active`: cumulative time spent inside background index step calls.
- `other`: active time not accounted for by parser or index writes, including per-step bookkeeping and any page redraw triggered by page-number correction.
- `wait`: elapsed wall-clock time minus measured active step time. This includes the main-loop 20ms sleep, time spent servicing other work, and pauses while buttons are held; it is an estimate, not pure scheduler overhead.
- `avg_step` / `max_step`: average and longest complete index-step duration.

All times are reported in milliseconds. The counters reset whenever a new book index scan starts. The diagnostics are observational only and must not be used to infer a performance improvement until measured on the Pico.

**Hardware status:** diagnostic instrumentation was measured on the Pico using the same 91,644-byte / 858-page TXT. The user operated the page buttons during this run, so wall-clock time is not a clean no-input comparison:

| Diagnostic metric | Measured result |
|---|---:|
| Background indexing wall time | 39,200.9ms |
| Parser cumulative time | 15,412.8ms |
| Average / maximum page parse | 17.96ms / 33.88ms |
| Index writes | 58.0ms |
| Other active work | 56.3ms |
| Active step time | 15,527.1ms |
| Estimated wait time | 23,673.7ms |
| Average / maximum step | 18.10ms / 35.10ms |
| Pages / index entries | 858 / 858 |

The parser accounts for nearly all measured active work. The wait estimate includes main-loop sleeps and user button activity; it is not pure scheduler overhead. The earlier 116,684ms result remains the no-interaction reference baseline. The subsequent 29,814.7ms index-only parser run was confirmed by the user to have no button input; it is the clean no-input comparison for the optimized parser.

## 13.1. Index-only page-boundary parser (2026-12-04)

The background index now calls `_read_page_uncached(..., build_rows=False)`. This mode follows the same UTF-8 character reader, character-width calculation, paragraph/indent state, punctuation-wrap rollback, blank-line filtering, LF/CRLF/CR handling, and page-boundary decisions as normal reading, but does not concatenate display-line strings or create page-row list entries. Normal reading keeps the default `build_rows=True` behavior and still constructs the four display rows.

This is a narrowly scoped allocation-reduction optimization. It does not batch multiple pages, change the main-loop delay, alter button priority, or change index data structures. It still decodes characters one at a time; buffered UTF-8 scanning is a possible later experiment only after this version is physically validated.

**Hardware status:** partially verified on Pico. The latest no-button run completed with `pages=858` and `index=858`; parser time was 11,989.8ms, average/max page parse was 13.97ms / 28.58ms, and wall time was 29,814.7ms. Compared with the previous 39,200.9ms run (during which the user operated the buttons), parser cumulative time decreased by about 22.2%, average page parse decreased by about 22.2%, and wall time decreased by about 24.0%. This is a useful observed comparison, but the earlier run included input pauses. The user has not yet confirmed a full pagination/layout regression check for the index-only mode. Keep this optimization pending full physical acceptance until punctuation boundaries, paragraph indentation, blank-line handling, available line-ending cases, and forward/backward navigation during and after indexing are checked.

## 13.2. Phase 2 — resumable background index time slices (2026-12-04)

The background index parser is now a resumable generator. It preserves the index-only page-boundary rules and yields at UTF-8 character boundaries, retaining its file position, current row width, paragraph-indent state, blank-line state, and punctuation rollback state between main-loop iterations.

- Initial work budget: `INDEX_SCAN_BUDGET_US = 4000` (4ms).
- The main loop still scans GP14/GP15 before running background indexing.
- Background indexing remains paused while either button is held.
- The existing 20ms main-loop sleep, button debounce/repeat timing, OLED driver, font, and normal page-rendering path are unchanged.
- The index offset array and sparse checkpoints are still written only when a complete page boundary is reached.
- Diagnostic output now reports `slices`, configured `budget`, cumulative parser time, average/maximum parser time per page, and average/maximum slice duration. A slice can slightly exceed 4ms because one UTF-8 decode/parse operation is indivisible and because page-completion bookkeeping may occur in the same slice.

**Hardware status:** the hotfixed build was run on the Pico after a soft reboot and successfully started, opened the reference TXT, and completed the full background index. The reported result was:

| Diagnostic metric | Hotfix Pico result |
|---|---:|
| Background indexing wall time | 117,747.3ms |
| Pages / index entries | 858 / 858 |
| Slices | 4,541 |
| Configured slice budget | 4.0ms |
| Average / maximum slice | 3.93ms / 17.26ms |
| Parser cumulative time | 16,003.5ms |
| Average / maximum page parse | 18.65ms / 36.68ms |
| Index writes | 92.9ms |
| Other active work | 1,771.3ms |
| Active / estimated wait time | 17,867.7ms / 99,879.6ms |
| First-page render / open_book total | 213.4ms / 228.6ms |
| Program-to-reader | 390.6ms |

The 4ms budget is a target, not a strict upper bound: an indivisible UTF-8 decode/parse operation or page-completion bookkeeping can make an individual slice longer. The measured maximum slice (17.26ms) is lower than the earlier diagnostic maximum whole-step time (35.10ms), while average slice time is close to the configured budget. These are different diagnostic quantities and should not be treated as a perfectly controlled before/after benchmark. The maximum page-parse time (36.68ms) is cumulative across the slices used to parse a page, not a single blocking slice.

**Acceptance status: partially verified; not yet PASS.** Startup recovery, opening the TXT, and completion at 858 pages / 858 index entries are confirmed by this run. Still require user confirmation of GP14/GP15 responsiveness during indexing, forward/backward navigation after indexing, P1 boundary protection, page contents/page-number consistency, Chinese punctuation, paragraph indentation, and blank-line behavior. Do not claim full Phase 2 acceptance until these checks are physically confirmed.

### Automatic-standby interaction fix (2026-12-04)

The user reported that automatic standby could occur before background indexing had finished. The previous main-loop sleep condition checked only the configured inactivity timeout and button state; it did not exclude an active index scan. This could interrupt indexing whenever the user's configured timeout was shorter than the scan duration.

The current code now:
- Suppresses automatic standby while `index_scan_active` is true.
- Resets the inactivity timer when indexing completes, so an already-expired timeout cannot immediately put the reader into standby on the same completion cycle.
- Retains the existing automatic-standby setting and button behavior after indexing completes. This does not change manual button actions or the USB-compatible standby implementation.

**Hardware status:** the user subsequently ran the updated build on the Pico. It started normally and completed the reference book index at 858 pages / 858 entries without a startup or index error. Latest reported run:

| Diagnostic metric | Standby-fix Pico run |
|---|---:|
| Background indexing wall time | 112,769.6ms |
| Pages / index entries | 858 / 858 |
| Slices | 4,651 |
| Configured slice budget | 4.0ms |
| Average / maximum slice | 3.95ms / 17.02ms |
| Parser cumulative time | 16,543.1ms |
| Average / maximum page parse | 19.28ms / 36.61ms |
| Index writes | 40.5ms |
| Other active work | 1,802.3ms |
| Active / estimated wait time | 18,386.0ms / 94,383.5ms |

**PASS — automatic standby is suppressed during background indexing.** The user confirmed that the automatic-standby timeout was set to 1 minute for this 112.8-second indexing run. The reader remained active and completed all 858 pages / 858 index entries without entering standby. This directly verifies that indexing continues even when its duration exceeds the configured inactivity timeout.

**PASS — normal automatic standby resumes after indexing.** The user confirmed that, after the background index completed, the reader correctly entered standby after the configured 1-minute idle period. This completes the real-device verification of both sides of the standby fix: standby is suppressed while indexing is active, then restored normally after indexing finishes.

### Navigation regression hotfix — missing page-index lookup (2026-12-04)

A physical test exposed a runtime regression when pressing GP14 after the full page index was available: `prev_page()` called `find_page_index(page_offset)`, but that helper was absent from the source, raising `NameError` and stopping the program.

The hotfix restores `find_page_index(target_offset)` as a lower-bound binary search over the completed, strictly increasing `page_offsets` array. It returns the zero-based index of the greatest page-start offset not greater than the requested offset, matching the indexing convention used by `prev_page()`. No page parser, cache format, page offsets, forward-navigation logic, button timing, or standby behavior is changed.

**Status: code fix committed; physical GP14 previous-page navigation and GP14/GP15 regression test pending.** Do not mark navigation PASS for this hotfix until the user confirms it on the Pico.

## 13.3. Phase 3 — persistent page-offset index cache (2026-12-04)

The current `main.py` adds a disk cache without replacing or rewriting the accepted page-boundary parser, resumable generator, 4ms scheduling budget, navigation logic, or automatic-standby handling.

- First open of a book: the existing background parser builds the full in-RAM offset index. When complete, the reader writes `idx_XXXXXXXX.pidx` in the Pico root directory.
- Later opens: the reader checks the cache before starting the background parser. A valid cache restores the complete page-offset array and sparse checkpoints directly, so the page parser is skipped.
- Cache identity includes the exact filename, file size, and filesystem modification time when exposed by the MicroPython VFS. Cache format version, expected data length, strictly increasing offsets, first offset, and CRC32 are checked.
- Cache writes use a separate temporary file and rename into place. A missing, stale, malformed, or CRC-invalid cache is ignored and rebuilt by the existing parser.
- Cache files are independent of `reader_a.json`, `reader_b.json`, and `reader_tmp.json`. No reading progress, bookmarks, history, or settings are stored in the index cache.
- Full indexes only are persisted. If RAM allocation falls back to sparse checkpoints, no incomplete cache is written.

**PASS — first-build cache save and second-open cache reuse confirmed on the physical Pico.** The initial build's unsupported MicroPython `array.tobytes()` / `frombytes()` methods were replaced with explicit little-endian 32-bit `struct.pack` / `struct.unpack_from` operations. The first corrected run reported a normal cache miss, completed the unchanged background index at 858 pages / 858 entries, and saved `pages=858 bytes=91644`. On the next soft reboot and open of the same TXT, the device reported `persistent cache hit: pages=858 bytes=91644`; no background-index-start message appeared. The cache-hit open reported `open_book` total 274.0ms and `restore_and_scan_start` 45.9ms. This verifies persistence across reboot and successful reuse without rescanning. **Additional hardware result — changed file size invalidation PASS.** The user edited a small part of the same TXT, changing its size from 91,644 bytes to 91,552 bytes. On the next open the reader started the background index instead of reporting a cache hit, completed at 857 pages / 857 entries, and saved a new cache for 91,552 bytes. This confirms that a size-changed book does not reuse the old cache. The run took 118,106.1ms; it reported 4,862 slices, average slice 3.99ms, and maximum slice 191.34ms. The unusually long maximum slice is an outlier well above the 4ms target and should be investigated separately; it does not change the successful completion/save result. **Updated physical verification (2026-12-04):** same-name/same-size content replacement, malformed-cache recovery, interrupted-write recovery, and subsequent cache reuse were all reported working by the user. The exact internal CRC-rejection branch is not separately logged, so only the observed recovery behavior is marked PASS.

## 13.5. Phase 4.1 — bounded glyph bitmap cache (2026-12-04)

The user's first physical profiling run identified the dominant page-render cost:
- CRC32: 87.2ms after increasing streaming reads from 512 to 1,024 bytes.
- Page read: 26.9–31.0ms.
- Font/body drawing: 182.6–221.0ms.
- OLED transfer: 6.4–7.2ms.
- Total page render: 216.4–259.0ms.

A bounded 64-entry FIFO glyph bitmap cache was added to `ufont.py`. Repeated characters now reuse their already-read bitmap and avoid repeated BMF binary-search seeks and bitmap file reads. The cache stores at most 64 glyphs (24 bytes per glyph for the current 12px BMF, plus Python container overhead). Eviction is FIFO to avoid maintaining recency order on every glyph hit.

This change does not alter glyph bitmap data, BMF file format, character mapping, scaling, half-width spacing, line wrapping, page layout, OLED transfer, page indexing, cache format, or reader-state files. **Hardware status: PASS for the 64-entry glyph cache and navigation regression.** The user confirmed 50 pages forward and 50 pages backward with correct display and navigation. Reported draw samples after the change were commonly about 100–175ms after warm-up; the measured average improved from about 203.7ms to 165.9ms (approximately 18.6%). Long-session RAM behavior remains a separate monitoring item.

## 13.4. Phase 4 — startup and page-render performance (2026-12-04)

The next optimization phase starts from the physically tested cache-v2 build. The latest user-reported cache-hit measurements are:

| Metric | Current Pico baseline |
|---|---:|
| Full TXT CRC32 pass | 108.2–109.2ms |
| CRC32 block size before this phase | 512 bytes |
| Cache-hit `open_book` total | 406.1–412.0ms |
| First-page render | 237.0–237.7ms |
| Program-to-reader | 571.4–582.5ms |
| Cache result | 857 pages, 91,552 bytes; no background re-index |

This phase makes two narrowly scoped changes for measurement:
- Increase the streaming CRC32 read block from 512 to 1,024 bytes. CRC32 is still calculated over every source byte, preserving same-name/same-size edit detection; only the bounded read size changes.
- Add sampled `show_page` timing for page read/cache, drawing, OLED transfer, and grouped garbage collection. It reports the first three page renders and then every tenth render to limit serial-log overhead.

No pagination rules, UTF-8 handling, punctuation wrapping, paragraph indentation, page offsets, persistent-cache format, GP14/GP15 behavior, 20ms main-loop sleep, OLED/SPI settings, font, standby behavior, or reader-state files are changed.

**Hardware status:** code committed; the 1,024-byte CRC timing and page-render breakdown require physical measurement before any performance gain is claimed. Use the new `[TIMING] show_page` lines to identify whether page-read, font drawing, or OLED transfer dominates. Compare the CRC value against the known unchanged book fingerprint `64f1ba21`.

## 13.6. Phase 4.2 — reuse glyph render buffer and FrameBuffer (2026-12-04)

The latest ufont.py keeps the existing 64-entry FIFO bitmap cache and adds one reusable monochrome render buffer plus one reusable FrameBuffer per BMFont instance.

- For the common original-size monochrome path used by the reader, each character bitmap is copied into the shared 24-byte glyph buffer and drawn through the same FrameBuffer object.
- This removes the per-character bytearray and FrameBuffer allocations from the normal page-render path. The bitmap lookup/cache behavior is unchanged.
- The buffer is fully overwritten before each draw; reverse rendering inverts only the reusable buffer. The scaled and color-rendering paths retain their previous implementation.
- The shared buffer is safe for the current synchronous display.blit() flow: each glyph is blitted before the buffer is reused for the next character.
- No BMF data, glyph mapping, font size, spacing, wrapping, pagination, OLED transfer, SPI settings, page cache, button handling, or reader-state files are changed.

**Hardware status: PASS for display and navigation regression.** The user confirmed Chinese, English, punctuation, and forward/backward navigation are normal after installing this build. The reported 14 draw samples averaged approximately 163.9ms (median 171.8ms; range 114.7–208.8ms), compared with the previous measured average of about 165.9ms. This is a small improvement and not yet a conclusive performance gain; long-session RAM behavior remains to be monitored.

## 13.8. Phase 4.4 — full-width row blit experiment (2026-12-04)

**Result: rejected and reverted after physical timing comparison.** This experiment reused the preallocated 128x12 FrameBuffer directly, eliminating the variable-width FrameBuffer view allocation per row, but transferred the full 128-pixel width for every rendered line.

- Representative navigation samples (excluding first startup draw and immediate cached redraws) averaged approximately 153.1ms across 11 samples, about 4.6% slower than the Phase 4.3 baseline of 146.4ms.
- The full sample set included first-render and same-page redraw outliers (54.3ms and 67.8ms); these are not comparable to ordinary page navigation and are excluded from the representative average.
- The experiment was reverted. The current ufont.py restores Phase 4.3's variable-width row view and clipped transfer behavior.
- No conclusion is drawn about the visual regression checklist from timing logs alone; Phase 4.3 remains the last fully accepted renderer.

## 13.7. Phase 4.3 — batch glyphs into reusable SH1106 text rows (2026-12-04)

The SH1106-specific 12px monochrome path now composes each continuous text row in a reusable 128x12 MONO_HLSB staging buffer, then transfers the clipped used width to the display framebuffer with one display-side blit.

- The row staging buffer uses 192 bytes and is allocated once per BMFont instance.
- Glyphs are still composed into the staging row with same-format MONO_HLSB blits. The optimization reduces conversions/blits directed at the SH1106 MONO_VLSB framebuffer from one per character to one per text row or continuous segment; it does not claim to eliminate all per-glyph composition operations.
- The staging framebuffer view retains a 128-pixel backing stride while exposing only the used line width, avoiding a full-width transfer for short lines.
- The optimized path is restricted to the current 128px SH1106, 12px/24-byte monochrome font, non-negative starting X, and non-reversed rendering. Other display types, reverse rendering, scaled fonts, and color rendering retain the compatibility path.
- No BMF data, glyph mapping, character advance, wrapping rules, page parsing, pagination, OLED driver, SPI configuration, buttons, or reader-state files are changed.

**Hardware status: PASS — physical display and navigation regression confirmed by the user.** Chinese/English/digits/punctuation, paragraph and line layout, all four body rows, page-label coexistence, night mode, line ends (no stale pixels), and forward/backward navigation were reported normal on the Pico. The 12 sampled draw times were 158.9, 150.9, 113.2, 159.0, 101.6, 153.4, 148.2, 181.1, 155.6, 121.9, 146.8, and 166.0ms: average 146.4ms, median 152.2ms, range 101.6–181.1ms. This is approximately 10.7% below the Phase 4.2 average of 163.9ms. Page reads were generally 26–33ms (one page-cache hit at 0.1ms), OLED transfer 6.3–6.9ms, and one grouped GC sample took 19.8ms. Long-session RAM behavior remains a separate monitoring item.

## 13.9. Phase 4.5 — direct MONO_HLSB glyph composition experiment (2026-12-04)

**Result: FAILED on the physical Pico; reverted immediately.** After installing this experiment, the user reported that the entire screen displayed garbled output. The experimental renderer must not be used.

- The experiment attempted to replace per-glyph `FrameBuffer.blit()` with direct byte-level writes into the MONO_HLSB row buffer.
- Although a host-side bit-mask equivalence simulation passed, it did not reproduce the actual MicroPython FrameBuffer and display behavior. The physical result takes precedence; the experiment is rejected.
- The code was rolled back to the previously accepted Phase 4.3 implementation: cached glyph bytes are copied to the reusable glyph buffer, composed into the row buffer using the reusable glyph FrameBuffer, and the clipped row is transferred to the SH1106 display.
- The restored `ufont.py` blob SHA is `8f34e4797e9bcc1c0443b9efeb885a3a4423573c`. The 64-entry glyph cache, row-batched rendering, and Phase 4.3 behavior are restored.
- No changes were made to `main.py`, `sh1106.py`, `FusionPixel_12.bmf`, page-index caches, or reader state files.

**Hardware status:** Phase 4.5 is FAILED and REVERTED. After the rollback investigation, the user tested Phase 4.2 and confirmed normal display, then reinstalled Phase 4.3 and again confirmed normal display. Phase 4.3 is therefore re-confirmed as the current working renderer and optimization baseline. The temporary garbled output observed during the earlier rollback sequence has no established cause; it is not evidence that the Phase 4.3 source itself is defective. Do not use Phase 4.5.


## 14. Relevant GitHub links



- Repository: https://github.com/ankpsx/RP2040test
- Main program: https://github.com/ankpsx/RP2040test/blob/main/main.py
- Raw program: https://raw.githubusercontent.com/ankpsx/RP2040test/main/main.py
- This README: https://github.com/ankpsx/RP2040test/blob/main/README.md


### Phase 2 hotfix (2026-12-04)

The first Phase 2 commit had a startup regression: the replacement range accidentally removed the existing `open_book()` definition. It also emitted incorrectly escaped newline/carriage-return literals in the generator. Both issues are corrected in the follow-up commit: `open_book()` is restored from the last known-good version, and the generator now compares actual LF/CR characters. The first Phase 2 build must not be used; use the hotfix version. Re-run the physical acceptance checklist from a soft reboot and report any startup or indexing error before treating the time-slice behavior as validated.


## 13.10. Phase 4.6 — rendering-cost diagnostics (planned; 2026-12-04)

**Status: planned only; no source code has been changed for this phase.**

The user has reinstalled Phase 4.3 and confirmed that it displays normally on the physical Pico. Phase 4.3 remains the current accepted renderer and the baseline for further work.

The next step is diagnostic instrumentation inside the existing `BMFont.text()` rendering path. The intended measurements are:
- Glyph-cache lookup time.
- Copy time from cached bitmap data into the reusable glyph buffer.
- Same-format glyph composition time using the existing glyph and row FrameBuffers.
- Completed-row transfer time to the SH1106 framebuffer.
- Aggregate or sampled totals that avoid per-character serial logging overhead.

The diagnostic change must not alter the rendering algorithm, FrameBuffer formats, clipping width, glyph data, character spacing, wrapping, pagination, or OLED driver. It must be compared on the physical Pico using repeatable page samples. No performance gain or hardware PASS may be claimed until the user reports the result.

Phase 4.4 remains rejected and reverted; Phase 4.5 remains failed and reverted. Do not reintroduce either experiment. Preserve the Phase 4.3 implementation as the known-good baseline.
