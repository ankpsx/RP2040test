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
- Builds a compact page-offset index while counting pages at book-open time. GP14 uses binary search in this index to find the preceding page directly, without rescanning and re-parsing earlier pages.
- Keeps a short in-RAM page-offset history (maximum 32 entries) for forward navigation and as a low-memory fallback. If allocating the full index fails, the reader falls back to sparse checkpoints every 32 pages.
- The first-page boundary is enforced: pressing GP14 at P1 keeps the reader at byte offset 0, resets page history, and redraws the actual first page.
- Supports direct page-number navigation through the Go To Page menu.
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

## 8. Known limitations and test items

These items must not be described as verified until tested on the actual Pico:

1. Confirm the current payload-based CRC format can save, reboot, and restore state on MicroPython v1.29.0. Earlier builds repeatedly printed `Save state error: State CRC verification failed`.
2. Confirm the A/B slot rotation and rename behavior on the Pico filesystem under power interruption.
3. Confirm paragraph indentation at page boundaries and with LF, CRLF, and CR line endings. Current code infers paragraph starts from the byte immediately before the page offset.
4. Blank-line filtering removes vertical paragraph spacing by design. The current code also filters lines containing only whitespace.
5. Confirm the FusionPixel font contains all Chinese characters used by menus and status messages; missing glyphs depend on the font renderer's fallback behavior.
6. Long filenames and long chapter headings may exceed the 128-pixel display width; current screens do not implement horizontal scrolling or full text ellipsis.
7. Chapter detection is heuristic and may miss headings or classify ordinary lines beginning with one of the configured prefixes.
8. Page counting scans the whole book and can be slow for large files.
9. The font fallback path uses the OLED's built-in text drawing and cannot correctly render Chinese.
10. The current page cache and free-RAM thresholds are approximate; very large books and long sessions require real-device testing.
11. **Historical dormant/idle sleep implementations failed USB CDC acceptance.** Dormant sleep required USB reconnect; timed light sleep restored communication only after about 10 seconds; the `machine.idle()` attempt also failed. The current and physically accepted implementation is OLED-off ordinary polling standby (see the 2026-12-04 acceptance record below).
12. Measure actual battery current during dormant sleep; OLED display-off does not disconnect OLED VCC or the Pico board regulator.

## 8.1 Physical hardware acceptance record — 2026-12-04

The following V3.1 dormant-sleep behaviors were explicitly confirmed by the user on a real Raspberry Pi Pico RP2040 before the USB-compatibility change:

| Test | Result |
|---|---|
| Automatic sleep after configured inactivity timeout | PASS |
| OLED display turns off during sleep | PASS |
| GP14 wakes the device | PASS |
| GP15 wakes the device | PASS |
| OLED turns on after wake | PASS |
| Reader resumes at the page shown before sleep | PASS |
| GP14 and GP15 both navigate pages normally after wake | PASS |
| Thonny USB CDC communication remains available after wake | FAIL (USB reconnect required) |

Observed Thonny Shell output on entering sleep:

```text
MPY: soft reboot
FusionPixel TXT Reader V3.1
Initializing...
Entering dormant sleep; press GP14 or GP15 to wake.
```

The user initially reported no additional Thonny Shell output after wake. This did not indicate that the MCU failed to wake: the OLED, reading position, and both buttons resumed. Subsequent troubleshooting clarified that USB CDC communication itself did not recover until the USB cable was unplugged and reconnected.

This historical test validates the user-visible dormant-sleep and resume flow only; USB CDC did not recover until USB was reconnected. It was superseded by the OLED-off ordinary polling standby documented below, which the user subsequently tested successfully. No actual sleep-current measurement has been made.

## 9. Development and update rules for AI assistants

- Repository: `ankpsx/RP2040test`.
- Active development branch: `main` (V3.1 stability branch has been merged).
- Main file: `main.py`.
- Before modifying the main program, fetch the latest branch version and current blob SHA. Update sequentially using that latest SHA; do not issue parallel writes to the same path.
- Preserve the user's existing hardware wiring and the selected `FusionPixel_12.bmf` font unless the user explicitly requests a change.
- `ReadBook.py` is the retired legacy reader and has been removed; use `main.py` as the only reader program.
- Do not delete or reset `reader_a.json` or `reader_b.json`; they contain user data.
- Make narrowly scoped changes, then inspect the updated source and report exactly what changed.
- Distinguish code committed to GitHub from code tested on physical hardware. Never claim physical validation unless the user reports it or a real device test is available.
- When changing behavior, update this document so future AI assistants have an accurate project specification.

## 10. Relevant GitHub source links

- Main program: https://github.com/ankpsx/RP2040test/blob/main.py
- Raw program: https://raw.githubusercontent.com/ankpsx/RP2040test/main.py
- This document: https://github.com/ankpsx/RP2040test/blob/main/README.md


## 2026-12-04 USB CDC 自动休眠验收更新
- 用户实测：使用 machine.idle() 的 USB-compatible sleep 后，屏幕可由 GP14/GP15 唤醒并恢复阅读，但 Thonny Shell 按 Enter 无提示符，Ctrl+C 也无响应；必须拔插 USB 才能重新通信。
- 因此 machine.idle() 方案判定失败，不得标记 USB CDC 已修复。
- 当前代码改为 OLED 关闭后的普通轮询待机：不调用 machine.idle()、lightsleep()、dormant，也不安装临时 GPIO IRQ；每 20ms 检查 GP14/GP15，并用 time.sleep_ms(20) 让 MicroPython 正常处理运行时任务。该改动仍需用户实机验收，不能预先宣称修复成功。
- 验收：自动待机后屏幕关闭；GP14/GP15 任一键唤醒并恢复原页面；唤醒后 Thonny Shell 的 Ctrl+C 应能中断程序，重新出现 REPL（>>>），无需拔插 USB；随后程序可正常重新运行。若 USB 仍失联，应继续检查 MicroPython v1.29.0 RP2 USB CDC/TinyUSB 行为及固件问题。
- 代价：这不是低功耗硬件休眠，只是 OLED 关闭的待机，功耗会高于 dormant/lightsleep；优先保证 USB 通信。


## 2026-12-04 USB 兼容待机按键行为修正
- 用户实测：普通轮询待机后，Thonny 按 Ctrl+C 可重新出现 `>>>`，无需拔插 USB；中断时 Shell 显示的 Traceback 是 Ctrl+C 导致的 KeyboardInterrupt 表现。
- 用户同时反馈：待机时按 GP14/GP15 唤醒，屏幕不会翻页。
- 原因：待机函数只等待按键释放并恢复屏幕，明确丢弃了唤醒按键，没有调用正常按键处理函数。
- 最新修正：记录唤醒时 GP14/GP15 的按下状态；恢复 OLED 和原界面后，GP14 调用 `handle_prev()`，GP15 调用 `handle_next()`，双键同时按下调用 `combo_short()`。因此唤醒动作同时执行原本的单键/双键操作。
- 仍需实机验收：GP14 唤醒并上一页、GP15 唤醒并下一页、双键唤醒执行组合短按；USB CDC 继续保持可用。代码提交不等于实机验收完成。


## 2026-12-04 USB 兼容待机最终实机验收 — PASS
用户已使用最新 `main.py` 在 Raspberry Pi Pico RP2040 上完成实机测试，并确认本次更新的所有功能正常。

| 验收项目 | 结果 |
|---|---|
| 自动待机后 OLED 关闭 | PASS |
| GP15 唤醒并直接执行下一页 | PASS |
| GP14 唤醒并直接执行上一页 | PASS |
| 唤醒后恢复原阅读界面和正常操作 | PASS |
| 待机唤醒后 Thonny Ctrl+C 可重新出现 `>>>`，无需拔插 USB | PASS |
| 本次更新整体功能 | PASS |

最终采用 OLED 关闭、CPU/USB 保持运行的普通轮询待机；不使用 `machine.idle()`、`lightsleep()` 或 `dormant`。唤醒按键会在屏幕恢复后执行对应的正常按键动作。该方案优先保证 USB CDC 稳定性，不属于低功耗硬件深度休眠。

此记录来自用户实际硬件验收反馈。后续维护应以当前已通过验收的 `main.py` 为基准，不要恢复此前 USB CDC 失联的 idle/dormant 待机实现。


## 2026-12-04 对 USB/按键验收结果的进一步澄清（以此条为准）
用户补充说明实际现象：
- 阅读器程序仍在运行时，自动待机后按 GP14 或 GP15 唤醒，屏幕正常翻页。此项通过。
- 随后在 Thonny 按 Ctrl+C，Shell 出现 `>>>`，无需拔插 USB。此项通过。
- Ctrl+C 中断了 MicroPython 阅读器主循环；出现 `>>>` 后程序已经停止运行，因此再按 GP14/GP15 不会翻页，这是预期行为，不应判定为按键故障。
- 若要恢复阅读器按键操作，需在 Thonny 重新运行程序（Run/F5）。
- 正确验收顺序：先在程序运行状态下验证自动待机、GP14/GP15 唤醒及翻页；最后按 Ctrl+C 单独验证 USB CDC/REPL 可恢复。不要在 Ctrl+C 已停止程序后要求按键继续翻页。


## 11. 当前 Pico 部署包文件清单

| 文件 | 用途 | 是否复制到 Pico |
|---|---|---|
| `main.py` | 阅读器主程序和自动启动入口 | 是 |
| `sh1106.py` | SH1106 OLED 驱动 | 是 |
| `ufont.py` | BMF 字体渲染器 | 是 |
| `FusionPixel_12.bmf` | Fusion Pixel 12px 字库 | 是 |
| `README.md` | 仓库根目录说明文档 | 否 |

仓库根目录保留的旧开发入口文件不属于本部署包。日常部署请以仓库根目录的四个运行文件为准。


## 2026-12-04 翻页性能与 SPI 频率更新（待实机验收）

本次更新针对 OLED 刷新速度和 GP14 上一页在长时间连续翻页后的性能问题。以下记录对应当前 `main.py` 源码；代码已更新到 GitHub，但本次性能修改尚未收到新的完整实机验收结果。

### SPI 通信频率
- SH1106 SPI 初始化频率由 1MHz 调整为 4MHz（`baudrate=4000000`）。
- SPI 引脚和模式保持不变：SCK=GP18、MOSI=GP19、polarity=0、phase=0。
- 该修改旨在缩短 OLED 数据传输时间；实际稳定性仍以目标 OLED 模块的实机测试为准。

### 页面渲染与垃圾回收
- `ufont.py` 不再在字体绘制过程中按字符频繁调用 `gc.collect()`。
- `main.py` 不再在每页读取和 OLED 刷新后立即强制垃圾回收。
- 改为每完成 16 次页面渲染集中执行一次垃圾回收；低内存时原有缓存缩减和回收保护仍保留。
- 用户此前实测反馈翻页“快了一些”；这属于第一轮优化的用户反馈，不代表本次 4MHz 和 GP14 批量历史优化已全部通过验收。

### GP14 上一页批量恢复历史
- GP15 下一页继续使用当前页的 `next_offset` 前进，逻辑未在本次修改中改变。
- GP14 优先使用最多 32 项的内存页面历史。
- 当历史不足时，`find_previous_page_offsets(target_offset)` 从最近的前置页偏移检查点开始扫描，一次性收集沿途页面起点，并批量补入 `page_history`。
- 后续连续按 GP14 上一页可直接使用刚补回的历史，不必每按一次都重新扫描文件。
- 检查点间隔为 32 页；页面历史仍限制为最多 32 项，以控制 RAM 使用量。
- 保留 P1 边界保护：在第一页继续按 GP14 时，页码、文件偏移和历史统一归零，并重新绘制文件真正的第一页，避免只改页码而屏幕正文未更新。

### 当前按键参数
- GP14/GP15 长按首次重复延迟：450ms。
- 长按重复间隔：180ms。
- 按键消抖：35ms。
- GP14/GP15 的按键扫描仍在主循环中每 20ms 执行一次。

### 本次验收状态
| 项目 | 当前状态 |
|---|---|
| SPI 频率设置为 4MHz | 已提交代码；待确认长时间显示稳定性 |
| 第一轮减少频繁垃圾回收 | 用户此前反馈翻页速度有所提升 |
| GP14 超过 32 页后的批量历史恢复 | 已提交代码；待实机连续向前翻页验证 |
| GP15 下一页原有行为 | 本次未修改；仍需回归测试 |
| GP14 到达 P1 后不再越界 | 之前用户已实机确认正常；本次保留该修复 |

建议实机测试：从较后页连续按住 GP14，尤其跨过 32 页历史边界；再测试 GP15 连续向后翻页；最后回到 P1，确认不会继续向前越界。若发现问题，应记录当时页码、按键方向和 Thonny Shell 输出。

### 后续维护规则
- 每次修改 `main.py`、`ufont.py`、`sh1106.py` 或字体构建流程，都必须在同一次工作中同步更新本 README。
- README 应记录修改日期、涉及文件、行为变化、关键参数、原因及验收状态。
- 修改程序后先核对源码，再核对 README；两者描述必须一致。
- 未经用户实机确认的功能只能标记为“待实机验收”，不能写成 PASS。


## 2026-12-04 GP14 上一页进一步提速：紧凑页偏移索引

用户实机反馈：此前 GP14 上一页速度仍明显慢于 GP15 下一页。复查发现，上一版“批量恢复历史”的合并/裁剪策略不可靠；并且 GP14 在历史不足时仍需重新读取、解析文本页，天然比 GP15 直接使用 `next_offset` 慢。

### 本次代码修改
- `main.py` 新增 MicroPython 内置 `array` 模块的紧凑整数数组。
- 打开书籍时，`count_book_pages()` 在原本统计总页数的同一次扫描中，同步记录每一页的文件起始偏移；不额外重复扫描整本书。
- 新增 `find_page_index()`，通过二分查找当前页在偏移索引中的位置。
- GP14 上一页在索引可用时，直接读取前一页的文件偏移，避免调用 `_read_page_uncached()` 逐页扫描。
- 每次 GP14 定位后重置短期页面历史；GP15 随后仍可通过当前页的 `next_offset` 正常向后翻页。
- 打开书籍时根据文件偏移校准页码，避免从书签或章节偏移打开时页码与实际位置不一致。
- 保留第一页边界保护、SPI 4MHz、GP15 下一页原有前进逻辑及已有缓存策略。

### 内存占用与后备机制
- 页偏移索引使用 `array("I")`，每页约占 4 字节。例如 300 页约 1.2KB，1000 页约 4KB（不含少量数组对象开销）。
- 如果构建索引时发生 `MemoryError`，程序会放弃完整索引，保留每 32 页一个的稀疏检查点，并使用原有扫描后备路径，避免因为索引分配失败而无法打开书籍。
- 完整索引在打开书籍时建立；打开大文件时仍需执行原有全书页数统计扫描，启动等待时间不会因此消失。本次主要改善阅读过程中的 GP14 上一页定位速度。

### 本次验收状态
| 项目 | 状态 |
|---|---|
| GP14 使用完整偏移索引二分定位 | 已提交 GitHub，待 Pico 实机验证 |
| GP14 不再逐页扫描定位上一页 | 源码路径已核对 |
| GP15 下一页行为 | 未改变，需回归测试 |
| P1 边界保护 | 保留此前已通过的实机修复 |
| 长篇 TXT 的索引内存占用及 MemoryError 后备路径 | 待实机验证 |

建议实机重点测试：打开一本数百页的 TXT，从中后段连续按住 GP14，比较与 GP15 的速度；连续向前翻过 32 页、回到 P1，再按 GP15，确认页码和正文都连续正确。打开书籍时若出现内存不足或启动异常，请提供 Thonny Shell 完整输出。



## 2026-12-04 页面缓存命中路径减少内存分配

### 修改内容
- 文件：`main.py`。
- `read_page(offset)` 命中页面缓存时，不再执行 `list(item[1])` 复制整页行列表，而是直接返回缓存中已有的行列表。
- 缓存页面在写入后只用于显示和读取；当前调用路径不会修改行列表，因此共享返回不会改变缓存内容。
- 这减少每次缓存命中时的一次列表分配和逐项复制，降低短期内存分配与垃圾回收压力。未改变页面解析、页码、按键节奏、缓存容量或 OLED 绘制逻辑。

### 验收状态
- 源码已提交并回读核对。
- 性能收益取决于实际缓存命中率，幅度预计属于小幅优化；尚未在 Pico 实机测量，不标记为 PASS。
- 实机回归：连续 GP14/GP15 翻页、快速往返翻页、跨缓存淘汰边界翻页；确认正文和页码无错乱。长时间运行观察是否出现缓存内容被意外修改或内存异常。

## 2026-12-04 大型 TXT 打开扫描优化：复用文件句柄

### 修改内容
- 文件：`main.py`。
- `_read_page_uncached(offset, file_handle=None)` 新增可选的已打开文件句柄参数；普通阅读翻页仍沿用原有调用方式，由函数自行打开并关闭文件。
- `count_book_pages()` 在统计整本书页数和建立页偏移索引时，只打开一次 TXT 文件，并将同一个文件句柄传给每次页面解析。
- 扫描结束或发生异常时，在 `finally` 中统一关闭文件句柄。
- 页面解析规则、页数计算、页偏移索引内容、GP14/GP15 翻页行为及内存策略均未主动改变。
- 这项修改减少整本书扫描过程中重复执行文件打开/关闭的次数；实际启动时间改善幅度取决于 TXT 大小和 Pico 文件系统性能。

### 验收状态
- 代码已提交 GitHub，并回读核对后再交付。
- 尚未在 Pico 实机测试，不能标记为 PASS。
- 请测试打开小型和大型 TXT、恢复上次阅读位置、翻页与页码总数是否正确；并观察扫描过程中是否出现文件读取错误或启动异常。
- 若打开大文件仍然等待较久，下一步应测量扫描耗时，再决定是否改为渐进式页数统计。渐进式统计会影响总页数显示与索引完整性，需要单独设计，不能直接取消完整扫描。

## 2026-12-04 大型 TXT 扫描结果与 UTF-8 读取路径优化

### 上一轮实机验收结果
用户反馈复用文件句柄版本：
- 大型 TXT 打开等待时间没有明显变化。
- 页码总数正确。
- 恢复上次阅读位置正常。
- GP14/GP15 连续翻页，正文没有错乱。

结论：复用文件句柄保持了功能正确性，但没有明显改善启动等待；重复 open/close 不是当前可感知的主要瓶颈。

### 本轮代码修改
- 文件：`main.py`。
- `read_utf8_char(f, start)` 改为接收当前已知字节偏移，并返回字符起始偏移和下一个字节偏移。
- 页面解析过程中用 `read_pos` 维护当前位置，不再为每个 UTF-8 字符调用文件 `tell()`。
- 自动换行回退到当前字符或前一个字符时，同步更新 `read_pos`。
- CRLF 换行时显式计入 LF 字节；单独 CR 换行时保留下一字符位置。
- 普通阅读和全书页数/偏移扫描共用此解析路径，因此目标是减少逐字符文件位置查询开销。
- 不改变字体宽度规则、标点避头、空白行过滤、段落缩进、每页行数、页码索引结构和按键参数。

### 本轮验收状态
- 代码已提交并回读核对。
- 尚未经过 Pico 实机验收，不能标记为 PASS。
- 重点测试：中文 UTF-8、英文/数字混排、标点换行、LF/CRLF/CR 文本、跨页连续 GP14/GP15、总页数和恢复位置。
- 对比同一本大型 TXT 的打开等待时间。如果仍无明显变化，下一步需要增加扫描耗时统计，或重新设计打开书籍流程；不能仅凭推测继续做低收益微优化。

## 2026-12-04 UTF-8 偏移跟踪优化实机验收结果

用户使用同一本 59KB TXT 在 Raspberry Pi Pico RP2040 上测试最新版本，结果如下：

| 验收项目 | 实机结果 |
|---|---|
| 打开同一本 59KB 大型 TXT | 约 10 秒，较上一版稍有缩短 |
| 中文、英文、数字和标点显示 | PASS |
| 连续 GP14 向前、GP15 向后翻页 | PASS，正文与页码正常 |
| 自动换行位置和段落缩进 | PASS |
| LF、CRLF、CR 等不同换行格式 | 未完成；用户目前只有一个 TXT 文件，尚未进行不同换行格式对照 |

### 结论
- 最新 `read_utf8_char(f, start)` 与 `read_pos` 偏移跟踪实现已通过上述已执行项目的实机验收，可以保留。
- 59KB TXT 打开时间约 10 秒，虽然比之前稍有改善，但仍然偏长。复用文件句柄和减少逐字符 `tell()` 带来的启动改善都有限，尚不能确定剩余耗时具体来自页数统计、页偏移索引建立还是页面解析本身。
- 不同换行格式兼容性仍属待测项，不得将 LF/CRLF/CR 全部标记为已通过。
- 下一步优先在全书扫描阶段加入轻量耗时统计，分别测量打开文件、页数统计/页偏移索引建立和恢复阅读位置等阶段；依据实际测量结果决定是否采用“先显示第一页、后台渐进式统计页数与建立索引”的方案。渐进式方案必须保留页码准确性、GP14/GP15 导航和恢复位置一致性，不能未经设计就取消扫描。

## 2026-12-04 启动耗时分阶段诊断（待实机测量）

### 修改内容
- 文件：`main.py`。
- 新增基于 MicroPython `time.ticks_us()` / `time.ticks_diff()` 的轻量计时，只记录耗时，不改变文件解析、页偏移索引、页面缓存、按键和 OLED 显示行为。
- Thonny Shell 会输出以下诊断行：

```text
[TIMING] startup prep: load_state=...ms scan_files=...ms
[TIMING] page scan: open=...ms scan=...ms total=...ms pages=... bytes=... index=...
[TIMING] open_book: stat=...ms count=...ms restore=...ms first_page=...ms total=...ms
[TIMING] program_to_reader=...ms
```

### 字段含义
- `load_state`：读取并解析 A/B 阅读状态文件。
- `scan_files`：扫描 Pico 根目录中的 TXT 文件。
- `page scan open`：打开当前 TXT 文件的耗时。
- `page scan scan`：逐页解析整本 TXT、计算总页数并构建页偏移索引的耗时。
- `page scan total`：全书扫描函数的总耗时，包含打开和关闭文件等开销。
- `pages` / `bytes` / `index`：扫描得到的页数、文件字节数和完整页偏移索引条目数；若索引因内存不足不可用，`index=0`。
- `open_book stat`：读取文件大小信息的耗时。
- `open_book count`：调用全书扫描函数的总耗时。
- `open_book restore`：清理缓存、校正阅读偏移和页码、设置阅读状态的耗时。
- `open_book first_page`：读取恢复页并绘制 OLED 的耗时。
- `open_book total`：打开书籍函数总耗时。
- `program_to_reader`：从主程序计时基准（模块导入完成后）到启动流程结束的总耗时，包含 OLED/字体初始化及启动流程。

### 实机测量方法
1. 将最新 `main.py` 复制到 Pico 根目录，保留 `sh1106.py`、`ufont.py`、`FusionPixel_12.bmf` 和两个阅读状态文件。
2. 使用 Thonny 软复位或重新运行程序，等待恢复到阅读页面。
3. 在 Shell 中复制所有 `[TIMING]` 行；同一本 TXT 连续测量两次时，记录文件大小、页数和每项毫秒数。
4. 将 `[TIMING]` 行完整发回，以判断主要耗时在状态读取、目录扫描、全书逐页解析/索引、页面恢复还是字体/OLED 初始化。

### 当前状态与限制
- 代码已提交 GitHub；尚未经过 Pico 实机测量，不能宣称启动时间已改善。
- 诊断输出不显示在 OLED 上，不改变总页数计算方式，也没有引入后台扫描或渐进式页码。
- `program_to_reader` 的计时起点在标准库/模块导入完成后，因此不包含 MicroPython 加载 `main.py` 和执行 import 本身的时间；它用于拆解程序内部启动耗时。
- 测量后再决定是否重构为先显示第一页、后台渐进式建立索引；在确认扫描占比前不改动现有启动流程。
 
## 2026-12-04 大型 TXT 启动改为后台渐进式页码索引

### 修改原因
上一轮 Pico 实测：91,644 字节 TXT、858 页，原启动流程全书扫描耗时约 17,306.9ms，open_book 总耗时约 17,615.7ms；首次页面绘制约 287.5ms。启动时间几乎全部消耗在同步全书扫描和建立完整页偏移索引。

### 本次修改
- 文件：main.py。
- 正常打开书籍时不再同步调用 count_book_pages()；先恢复阅读位置、读取并显示当前页，再启动后台索引任务。
- 启动页码暂时显示为 P当前页/?，问号表示总页数尚未统计完成。
- 新增 start_page_index_scan() 和 step_page_index_scan()。扫描从文件开头开始，每次主循环最多解析一页，逐步累计总页数并建立紧凑页偏移索引。
- 后台索引只在 GP14/GP15 均未按下时推进；按键扫描优先，用户按住按键时暂停索引，避免扫描持续占用操作时间。
- 索引完成后，程序将准确总页数写入 total_pages，将 page_index_complete 设为 True，并在阅读界面刷新页码为 P当前页/总页数。
- 如果恢复位置来自章节偏移且不是标准页首，后台扫描到该偏移所在页时会校正页码；若用户已经翻离该位置，不会覆盖用户当前页码。
- 完整索引建立前，GP14 不使用尚未完成的偏移数组进行二分定位：优先使用已访问页面历史；历史不足时使用每 32 页的稀疏检查点和原有扫描后备路径。完整索引完成后，GP14 恢复使用二分查找。
- 若完整索引数组因内存不足无法继续扩展，扫描仍会继续统计总页数并维护稀疏检查点；完成后总页数仍可准确显示，GP14 使用后备扫描路径。
- 保留原同步 count_book_pages() 函数作为源码中的完整扫描实现参考，但正常打开书籍不再调用它。

### Shell 输出
- 打开书籍时：[INDEX] background page index started。
- 打开阶段计时：[TIMING] open_book: stat=...ms restore_and_scan_start=...ms first_page=...ms total=...ms。
- 后台扫描完成时：[TIMING] background index complete: ...ms pages=... bytes=... index=...。
- program_to_reader 现在反映进入阅读页面的启动时间，不再包含后台完整索引耗时。后台索引完成时间会单独输出。

### 实机验收状态
代码已提交，待实机验收。

| 项目 | 预期行为 |
|---|---|
| 软复位后打开大型 TXT | 不等待全书扫描，先显示恢复页 |
| 初始页码 | 显示 P当前页/? |
| 后台扫描完成 | 自动更新为准确的 P当前页/总页数 |
| GP15 连续向后翻页 | 正文与当前页码连续正确，后台索引可继续推进 |
| 索引未完成时 GP14 | 使用页面历史或稀疏检查点后备，不访问不完整索引 |
| 索引完成后 GP14 | 使用完整偏移数组二分定位 |
| 恢复上次阅读位置 | 正文、页码和后续翻页一致 |
| 打开另一本文档 | 关闭旧扫描句柄并为新文档重新开始索引 |
| 长时间运行 | 不出现文件句柄泄漏、正文错乱或内存异常 |

### 实机测试建议
1. 用最新 main.py 替换 Pico 根目录旧文件；不要删除 reader_a.json、reader_b.json，也不必替换字体和驱动。
2. 软复位后观察是否很快出现上次阅读页面；记录 [TIMING] open_book 和 program_to_reader。
3. 刚显示页面后立即连续使用 GP15 翻页，再用 GP14 返回，重点检查索引尚未完成时上一页是否正确。
4. 暂时不按键，等待 Shell 出现 [TIMING] background index complete；确认页码从问号变为准确总页数（本次测试书应为 858 页）。
5. 索引完成后再连续 GP14/GP15 快速往返翻页，检查正文、页码和 P1 边界。
6. 重新软复位，确认能恢复原阅读位置；再打开另一本 TXT，确认旧扫描任务不会干扰新书。
7. 若 Shell 报错或页码异常，请提供从 MPY: soft reboot 开始的完整输出，以及故障发生时是否仍在后台扫描。

### 说明
- 这项改动的目标是缩短“等待首次阅读页面出现”的时间；后台建立完整索引仍需要一定时间，索引完成前总页数暂时未知。
- 后台扫描每轮只处理一页，并在按键按下时暂停；这会延长完整索引的完成时间，但优先保证按键响应。
- 本次尚未经过用户 Pico 实机验收。启动更快、后台索引完成、未完成期间 GP14 后备路径和索引完成后的二分路径都必须以实测为准。

## 2026-12-04 后台渐进式页码索引实机验收 — PASS

用户已在 Raspberry Pi Pico RP2040 上使用最新 `main.py` 完成以下测试：

| 验收项目 | 实机结果 |
|---|---|
| 软复位后快速显示上次阅读页面 | PASS |
| 刚进入阅读页面时显示 `P当前页/?` | PASS |
| 后台索引未完成时，连续 GP15 向后翻页 | PASS，正文和页码正确 |
| 后台索引未完成时，再用 GP14 向前翻页 | PASS，正文和页码正确 |
| 后台索引完成后显示总页数 | PASS，正确显示 858 页 |
| 索引完成后快速连续 GP14/GP15 翻页 | PASS，速度、正文和页码正常 |

### 验收结论
- 后台渐进式索引已通过上述实机验收：打开书籍时不再等待全书索引扫描完成，先显示上次阅读页面。
- 索引建立期间 GP14/GP15 导航正常；后台索引完成后总页数准确，完整索引路径下的快速前后翻页也正常。
- 本次测试 TXT 为此前测量的 91,644 字节、858 页文件；858 是该测试文件的实际页数，不是程序固定页数。其他 TXT 会按各自内容重新统计。
- 因此，后台渐进式索引的核心启动体验、索引期间导航、总页数更新和索引完成后的翻页路径均标记为 PASS。
- 本次反馈未单独覆盖切换另一本文档、索引中途切书、索引数组 MemoryError 后备路径及不同换行格式（LF/CRLF/CR）；这些项目仍按各自测试状态处理，不因本次通过而自动视为已验收。

## 2026-12-04 后台渐进式索引启动耗时实测

用户提供最新 Raspberry Pi Pico RP2040 / MicroPython Shell 日志：

```text
[TIMING] startup prep: load_state=13.9ms scan_files=5.8ms
[INDEX] background page index started
[TIMING] open_book: stat=3.3ms restore_and_scan_start=2.9ms first_page=275.5ms total=291.8ms
[TIMING] program_to_reader=458.7ms
[TIMING] background index complete: 116684.0ms pages=858 bytes=91644 index=858
```

### 与同步扫描版本对比

| 指标 | 同步扫描旧版本 | 后台渐进式索引版本 |
|---|---:|---:|
| open_book 总耗时 | 17,615.7ms | 291.8ms |
| program_to_reader | 17,783.4ms | 458.7ms |
| 首次页面绘制 | 287.5ms | 275.5ms |
| 文件大小 | 91,644 bytes | 91,644 bytes |
| 统计总页数 | 858 | 858 |
| 完整页偏移索引条目 | 858 | 858 |

### 结论
- 阅读页面首次显示前的打开耗时由 17,615.7ms 降至 291.8ms，约缩短 98.3%；按程序进入阅读页面的计时，program_to_reader 由 17,783.4ms 降至 458.7ms，约缩短 97.4%，约为 38.8 倍提速。
- 首次页面绘制从 287.5ms 变为 275.5ms，基本相同；主要收益来自不再在首次显示页面前同步扫描全书。
- 后台完整索引耗时为 116,684.0ms（约 116.7 秒）。这段时间发生在页面已经显示之后，不再阻塞首次进入阅读页面。
- 后台索引最终统计 858 页、91,644 字节，并建立 858 条索引；与旧版本结果一致。
- 本次日志确认了快速启动和最终索引结果。索引扫描期间按键导航、索引完成后的快速前后翻页也已由用户单独实机确认正常（见上一节验收记录）。

### 后续观察
- 目前后台扫描约需 116.7 秒完成。只要用户继续阅读，索引会在主循环空闲时逐步推进；按键操作优先。
- 后续如要优化后台完成时间，应先评估对按键响应、页面解析单轮耗时和 MicroPython 内存的影响；当前版本的首次启动体验与导航已通过实机验收，不应为了缩短后台统计时间而牺牲交互稳定性。


## 2026-12-04 后续性能优化路线图（新对话必须先阅读）

### 当前基准与已验收状态
用户实机日志（91,644 bytes、858 页）：
- 首次显示页面：275.5ms。
- open_book 总耗时：291.8ms。
- program_to_reader：458.7ms。
- 后台完整索引：116,684.0ms（约 116.7 秒）。
- 最终总页数：858，完整索引条目：858。
- 用户已确认：索引未完成时 GP15/GP14 前后翻页正确；索引完成后快速连续前后翻页正常。

结论：首次显示和导航已通过实机验收。当前主要优化目标是缩短后台索引完成时间，同时不影响按键响应和阅读正确性。不得为了提高扫描速度而回退已经通过的快速启动行为。

### 建议优化顺序

1. **优化后台索引扫描算法（优先级最高）**
   - 评估是否可以避免为统计页数而完整构建每页四行正文，改为更轻量的 UTF-8 批量读取和页面边界计算。
   - 必须严格保持现有分页语义：中文标点避头、字符宽度、自动换行、段落缩进、空白行过滤、换行符处理（LF/CRLF/CR）以及页偏移位置。
   - 先分析当前 `_read_page_uncached()` 与 `step_page_index_scan()` 的真实成本，再设计替代扫描器；不可未经对照验证直接用简单按字节换行算法替换现有分页规则。
   - 增加分阶段计时，区分实际页面解析耗时、循环调度/等待耗时和索引写入耗时。

2. **优化后台任务调度**
   - 将扫描工作拆成短时间片，建议先以约 3–5ms 的工作预算为实验起点，完成预算后立即返回主循环。
   - GP14/GP15 按键扫描必须保持优先级；不允许用一次处理多页的粗暴方式换取索引速度。
   - 实测单轮最长阻塞时间和按键响应；若影响交互，应降低单次扫描预算或进一步拆分工作。

3. **增加持久化页偏移索引缓存**
   - 首次扫描完成后，将索引保存到独立缓存文件；下次打开同一本 TXT 时验证缓存后直接加载，避免每次重启都重新扫描。
   - 缓存必须绑定 TXT 文件身份，至少验证文件名、文件大小及可用的修改时间/内容校验信息；检测到书籍变化、缓存损坏或版本不兼容时，安全丢弃缓存并重新扫描。
   - 不得覆盖或删除 `reader_a.json`、`reader_b.json` 等阅读状态文件；索引缓存使用独立文件和独立写入流程。
   - 需要评估 Pico 文件系统写入可靠性、缓存大小、RAM 占用及异常断电恢复。

4. **最后再优化首次页面显示**
   - 当前首次页面绘制约 275.5ms，优先级低于后台索引。
   - 只有在算法与索引缓存优化后仍有必要，才分析字体读取、页面解析和 OLED 绘制耗时；避免为小幅收益引入排版或显示回归。

### 每阶段的验收要求
- 每轮改动必须同步更新本 README，并注明涉及文件、算法变化、参数、实测数据和验收状态。
- 每次都使用同一本 91,644-byte / 858-page TXT 做前后对比，记录首次显示时间、索引总耗时、页数、索引条目数和按键响应。
- 必须回归 GP14/GP15 连续前后翻页、索引未完成时导航、索引完成后导航、P1 边界、恢复阅读位置、中文标点和段落排版。
- 未经用户在 Pico 实机确认的改动只能标记为“待实机验收”，不能标记 PASS。
- 不改变现有硬件接线、SPI 4MHz、字体文件、按键节奏和已验收的阅读行为，除非用户明确授权。

### 新对话接续规则（必须遵守）
- 开始任何新一轮代码修改前，必须先读取 GitHub 仓库 `ankpsx/RP2040test` 的 `main/README.md` 最新版本，并以该文档和当前 `main.py` 为准；不要仅依赖旧对话摘要。
- 先确认 README 中最近的实机验收结果、未完成项目和本优化路线图，再读取最新 `main.py` 分析具体实现。
- 用户明确要求：新的对话要先读 README。README 是跨对话项目进度与验收记录的首要入口。
- 每次修改程序后必须在同一轮同步更新 README；提交后回读核对程序和文档。
