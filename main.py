# ============================================================
# RP2040 FusionPixel TXT Reader V3
# MicroPython v1.29.0
#
# OLED: SH1106 SPI 128x64
# Font: FusionPixel_12.bmf
#
# GP14: 上一页 / 菜单上一项
# GP15: 下一页 / 菜单下一项
# 双键短按: 进入菜单 / 确认
# 双键长按: 返回阅读界面
#
# 低内存设计：
# - TXT 逐字符读取
# - 页面最多4行
# - 完整页码索引在 RAM 中使用，并可持久化缓存到独立文件
# - 书签最多3个
# - 阅读历史最多5本
# - 章节索引最多20个
# - 状态文件双备份
# ============================================================

from machine import Pin, SPI
import machine
import sh1106
import ufont
import time
import os
import gc
import json
import binascii
import struct
from array import array

# 启动性能诊断基准：只计时，不改变阅读流程。
BOOT_START_US = time.ticks_us()


# ============================================================
# 1. 配置
# ============================================================

FONT_FILE = "FusionPixel_12.bmf"

STATE_A = "reader_a.json"
STATE_B = "reader_b.json"
STATE_TMP = "reader_tmp.json"

# Persistent page-offset index cache (separate from reader state files).
INDEX_CACHE_VERSION = 2
INDEX_CACHE_MAGIC = b"FPIDX1"
INDEX_CACHE_HEADER = "<6sBIIIHI"

PAGE_LINES = 4
SCREEN_WIDTH = 128

SPEEDS = [2, 3, 5, 8, 10, 15, 20, 30]

# 自动深度休眠选项（分钟）；0 表示关闭
SLEEP_OPTIONS = [0, 1, 3, 5, 10, 15, 30]
DEFAULT_SLEEP_INDEX = 3  # 默认 5 分钟

MAX_BOOKMARKS = 3
MAX_HISTORY = 5
MAX_CHAPTERS = 20
MAX_FILES = 30

COMBO_LONG_MS = 900
REPEAT_DELAY = 450
REPEAT_INTERVAL = 180
DEBOUNCE_MS = 35

SAVE_INTERVAL = 10000
SAVE_EVERY_PAGES = 5
PAGE_CACHE_LIMIT = 8
CACHE_MIN_FREE = 30000

# 中文标点：换行时尽量避免落在新行开头
PUNCTUATION = (
    "，。！？；：、）》】」』〉〕"
    "％‰℃…—～·"
    "）］｝"
)

# 章节标题识别的开头
CHAPTER_PREFIXES = (
    "第", "Chapter", "CHAPTER",
    "chapter", "卷", "篇"
)


# ============================================================
# 2. OLED 初始化
# ============================================================

spi = SPI(
    0,
    baudrate=4000000,
    polarity=0,
    phase=0,
    sck=Pin(18),
    mosi=Pin(19)
)

oled = sh1106.SH1106_SPI(
    128,
    64,
    spi,
    dc=Pin(16),
    res=Pin(20),
    cs=Pin(17),
    rotate=180
)

# OLED 初始化完成后先显示英文启动提示，避免长时间黑屏
oled.fill(0)
oled.text("STARTING...", 30, 28, 1)
oled.show()


# ============================================================
# 3. 字库初始化
# ============================================================

try:
    font = ufont.BMFont(FONT_FILE)
except Exception as e:
    print("Font load error:", e)
    font = None

# 字库初始化后立即显示中文启动提示，直到书籍和阅读状态加载完成
oled.fill(0)
if font is not None:
    font.text(
        oled,
        "正在启动程序",
        28,
        22,
        color=1,
        half_char=True,
        auto_wrap=False
    )
    font.text(
        oled,
        "请稍候...",
        46,
        42,
        color=1,
        half_char=True,
        auto_wrap=False
    )
else:
    oled.text("STARTING...", 30, 28, 1)
oled.show()


# ============================================================
# 4. 按键初始化
# ============================================================

btn_prev = Pin(14, Pin.IN, Pin.PULL_UP)
btn_next = Pin(15, Pin.IN, Pin.PULL_UP)


# ============================================================
# 5. 全局状态
# ============================================================

current_file = ""
file_size = 0

page_offset = 0
next_offset = 0
page_number = 1
total_pages = 1
saved_page_number = 1
has_more = False

# 页面缓存：最多8页，低内存时自动缩减到3页
page_cache = []
pages_since_save = 0
page_render_count = 0  # 每16页集中回收一次垃圾，避免每页翻页都停顿
page_timing_count = 0  # 页面读/绘制/OLED刷新分段计时

page_history = [0]
history_index = 0

# 每页文件偏移使用紧凑的无符号整数数组保存；内存不足时退回稀疏检查点
PAGE_CHECKPOINT_INTERVAL = 32
page_checkpoints = [0]
page_offsets = array("I", [0])
page_index_complete = False
index_scan_active = False
index_scan_handle = None
index_scan_parser = None
index_scan_pos = 0
INDEX_SCAN_BUDGET_US = 4000
index_scan_page_parse_us = 0
index_scan_total = 0
index_scan_start_us = 0
# 后台索引分阶段计时（微秒）；仅用于诊断，不参与分页决策
index_scan_work_us = 0
index_scan_parse_us = 0
index_scan_write_us = 0
index_scan_step_max_us = 0
index_scan_parse_max_us = 0
index_scan_step_count = 0
index_scan_target_offset = 0
index_scan_target_page = 1
index_scan_index_available = True
index_scan_content_crc = None

bookmarks = []
reading_history = []
chapters = []

speed_index = 2
auto_mode = True
night_mode = False
ui_language = "en"  # "en" or "zh"
sleep_index = DEFAULT_SLEEP_INDEX
last_activity_time = time.ticks_ms()

state_sequence = 0
state_slot = 0

dirty = False
last_save_time = time.ticks_ms()
last_auto_time = time.ticks_ms()

screen_mode = "reader"

menu_index = 0
file_list = []
file_index = 0

bookmark_index = 0
history_index_ui = 0
chapter_index = 0

goto_page = 1

# 按键状态
prev_raw = 1
next_raw = 1

prev_stable = 1
next_stable = 1

prev_change_time = time.ticks_ms()
next_change_time = time.ticks_ms()

prev_down_time = 0
next_down_time = 0

prev_repeat_time = 0
next_repeat_time = 0

prev_long = False
next_long = False

combo_start = None
combo_long_done = False

# 防止重复处理同一次按键
prev_event_lock = False
next_event_lock = False


# ============================================================
# 6. 屏幕颜色
# ============================================================

def bg_color():
    return 1 if night_mode else 0


def fg_color():
    return 0 if night_mode else 1


def clear_screen():
    oled.fill(bg_color())


def draw_text(text, x, y):
    oled.text(str(text), x, y, fg_color())


# 右下角页码使用 5x7 点阵字体，增强可读性且不占用正文区域
PAGE_FONT = {
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
}


def draw_page_label(text):
    # 每个字符宽5像素，字符间隔1像素，高7像素
    char_step = 6
    x = SCREEN_WIDTH - len(text) * char_step
    if x < 0:
        x = 0
    y = 56
    color = fg_color()

    for ch in text:
        pattern = PAGE_FONT.get(ch)
        if pattern:
            for row in range(7):
                for col in range(5):
                    if pattern[row][col] == "1":
                        oled.pixel(x + col, y + row, color)
        x += char_step


def draw_body(text, x, y):
    if font is None:
        draw_text(text[:16], x, y)
        return
    font.text(
        oled,
        text,
        x,
        y,
        color=fg_color(),
        half_char=True,
        auto_wrap=False
    )


# ============================================================
# 7. 文件工具
# ============================================================

def file_size_of(name):

    try:
        return os.stat(name)[6]
    except:
        return 0


def scan_files():

    result = []

    try:

        for name in os.listdir("/"):

            if name.lower().endswith(".txt"):

                if name.startswith("."):
                    continue

                result.append(name)

                if len(result) >= MAX_FILES:
                    break

    except Exception as e:

        print("File scan error:", e)

    result.sort()

    return result


# ============================================================
# 8. 双备份状态保存
# ============================================================

def state_crc(data):
    payload = json.dumps(data).encode("utf-8")
    return binascii.crc32(payload) & 0xffffffff


def read_state_slot(name):
    try:
        with open(name, "r") as f:
            stored = json.load(f)

        if not isinstance(stored, dict):
            return None

        # 新格式：CRC 校验直接针对保存的原始 JSON 文本，不重新序列化
        if "payload" in stored:
            payload = stored.get("payload")
            crc = stored.get("crc", -1)
            if not isinstance(payload, str):
                return None
            actual_crc = binascii.crc32(payload.encode("utf-8")) & 0xffffffff
            if int(crc) != actual_crc:
                print("State CRC error:", name)
                return None
            data = json.loads(payload)
            if not isinstance(data, dict):
                return None
            if int(data.get("seq", -1)) < 0:
                return None
            return data

        # 兼容旧版状态文件
        seq = int(stored.get("seq", -1))
        crc = stored.get("crc", None)
        if seq < 0:
            return None
        if crc is None:
            print("Legacy state (no CRC):", name)
            return stored
        check = dict(stored)
        del check["crc"]
        if int(crc) != state_crc(check):
            print("State CRC error:", name)
            return None
        return stored

    except Exception as e:
        print("State read error:", name, e)
        return None


def load_state():

    global state_sequence
    global state_slot
    global current_file
    global page_offset
    global saved_page_number
    global page_number
    global bookmarks
    global reading_history
    global speed_index
    global auto_mode
    global night_mode
    global ui_language
    global sleep_index

    a = read_state_slot(STATE_A)
    b = read_state_slot(STATE_B)

    if a is None and b is None:
        return

    if a is not None and b is not None:

        if int(a.get("seq", 0)) >= int(b.get("seq", 0)):
            data = a
            state_slot = 0
        else:
            data = b
            state_slot = 1

    elif a is not None:

        data = a
        state_slot = 0

    else:

        data = b
        state_slot = 1

    try:

        state_sequence = int(data.get("seq", 0))

        current_file = data.get("file", "")

        page_offset = max(0, int(data.get("offset", 0)))
        saved_page_number = max(1, int(data.get("page", 1)))
        page_number = saved_page_number

        bookmarks = data.get("bookmarks", [])

        reading_history = data.get("history", [])

        speed_index = int(data.get("speed", 2))

        auto_mode = bool(data.get("auto", True))

        night_mode = bool(data.get("night", False))
        ui_language = data.get("language", "en")
        sleep_index = int(data.get("sleep", DEFAULT_SLEEP_INDEX))
        if sleep_index < 0 or sleep_index >= len(SLEEP_OPTIONS):
            sleep_index = DEFAULT_SLEEP_INDEX
        if ui_language not in ("en", "zh"):
            ui_language = "en"

        if not isinstance(bookmarks, list):
            bookmarks = []

        if not isinstance(reading_history, list):
            reading_history = []

        bookmarks = bookmarks[:MAX_BOOKMARKS]

        reading_history = reading_history[:MAX_HISTORY]

        if speed_index < 0 or speed_index >= len(SPEEDS):
            speed_index = 2

    except Exception as e:

        print("State data error:", e)


def save_state():

    global state_sequence
    global state_slot
    global dirty
    global last_save_time
    global pages_since_save

    new_slot = 1 - state_slot

    target = STATE_B if new_slot else STATE_A

    data = {
        "seq": state_sequence + 1,
        "file": current_file,
        "offset": page_offset,
        "page": page_number,
        "bookmarks": bookmarks,
        "history": reading_history,
        "speed": speed_index,
        "auto": auto_mode,
        "night": night_mode,
        "language": ui_language,
        "sleep": sleep_index
    }
    # 先经过 JSON 往返规范化数据类型（例如 tuple 会变成 list），
    # 确保写入前与重新读取后的 CRC 输入完全一致。
    try:
        data = json.loads(json.dumps(data))
    except Exception as e:
        print("State normalize error:", e)
        return

    try:

        # 对状态内容只序列化一次；CRC 针对这段原始文本计算
        payload = json.dumps(data)
        payload_crc = binascii.crc32(payload.encode("utf-8")) & 0xffffffff
        envelope = {
            "payload": payload,
            "crc": payload_crc
        }
        state_text = json.dumps(envelope)

        # 先写临时文件
        with open(STATE_TMP, "w") as f:
            f.write(state_text)

        # 重新读取外层容器，直接校验原始 payload 字符串
        with open(STATE_TMP, "r") as f:
            check = json.load(f)

        check_payload = check.get("payload", "")
        stored_crc = int(check.get("crc", -1))
        actual_crc = binascii.crc32(check_payload.encode("utf-8")) & 0xffffffff

        if stored_crc != actual_crc:
            raise ValueError("State CRC verification failed")

        verified_data = json.loads(check_payload)
        if int(verified_data.get("seq", -1)) != state_sequence + 1:
            raise ValueError("State sequence verification failed")

        # 删除目标槽位，不删除另一个有效备份
        try:
            os.remove(target)
        except:
            pass

        # 替换目标槽位
        os.rename(STATE_TMP, target)

        state_sequence += 1
        state_slot = new_slot

        dirty = False
        pages_since_save = 0

        last_save_time = time.ticks_ms()

        gc.collect()

    except Exception as e:

        print("Save state error:", e)

        dirty = True


# ============================================================
# 9. UTF-8 字符读取
# ============================================================

def read_utf8_char(f, start):

    first = f.read(1)

    if not first:
        return None, start, start

    b0 = first[0]

    if b0 < 0x80:
        raw = first
    elif 0xC2 <= b0 <= 0xDF:
        raw = first + f.read(1)
    elif 0xE0 <= b0 <= 0xEF:
        raw = first + f.read(2)
    elif 0xF0 <= b0 <= 0xF4:
        raw = first + f.read(3)
    else:
        return "?", start, start + 1

    next_pos = start + len(raw)

    try:
        ch = raw.decode("utf-8")
        if len(ch) != 1:
            return "?", start, next_pos
        return ch, start, next_pos
    except:
        return "?", start, next_pos


# ============================================================
# 10. 字符宽度
# ============================================================

def char_width(ch):

    if ord(ch) < 128:
        return 8

    return 12


# ============================================================
# 11. 读取一页
# ============================================================

def _read_page_uncached(offset, file_handle=None, build_rows=True):

    rows = []
    row_count = 0

    f = file_handle
    owns_file = file_handle is None

    eof = False

    try:

        if f is None:
            f = open(current_file, "rb")

        # 判断当前页起点是否为段落开头；上一页若在自动换行处结束，则不缩进
        if offset > 0:
            f.seek(offset - 1)
            indent_next = f.read(1) in (b"\n", b"\r")
        else:
            indent_next = True

        f.seek(offset)
        read_pos = offset

        while row_count < PAGE_LINES:

            # Indexing only needs the page boundary. Avoid building row strings
            # and row-list entries when build_rows is False.
            line = "" if build_rows else None
            line_nonblank = False
            nonblank_before_last = False
            indent_width = 24 if indent_next else 0
            width = indent_width
            indent_next = False

            got_char = False

            last_char_start = None
            last_char_width = 0

            while True:

                ch, char_start, next_char_pos = read_utf8_char(f, read_pos)
                read_pos = next_char_pos

                if ch is None:

                    eof = True
                    break

                # 换行：下一条物理文本行视为新段落
                if ch == "\n":
                    indent_next = True
                    break

                if ch == "\r":
                    indent_next = True

                    pos = read_pos

                    nxt = f.read(1)

                    if nxt and nxt != b"\n":
                        f.seek(pos)
                    elif nxt:
                        read_pos += 1

                    break

                w = char_width(ch)

                # 中文标点不能轻易出现在新行开头
                if width + w > SCREEN_WIDTH:

                    if ch in PUNCTUATION and last_char_start is not None:

                        # 把前一个字符留给下一行，
                        # 让标点和前一个字符保持在同一行
                        f.seek(last_char_start)
                        read_pos = last_char_start

                        if build_rows:
                            line = line[:-1]
                        else:
                            # Restore blank-line state after moving the prior
                            # character to the next wrapped line.
                            line_nonblank = nonblank_before_last

                        width -= last_char_width

                    else:

                        f.seek(char_start)
                        read_pos = char_start

                    break

                if build_rows:
                    line += ch
                else:
                    nonblank_before_last = line_nonblank
                    if not line_nonblank and ch.strip():
                        line_nonblank = True

                width += w

                got_char = True

                last_char_start = char_start
                last_char_width = w

            if eof and not got_char:
                break

            # 跳过空行；段落首行缩进 24px（3 个半角空格），自动续行不缩进
            if build_rows:
                if line.strip():
                    rows.append(("   " if indent_width else "") + line)
                    row_count += 1
            elif line_nonblank:
                row_count += 1

            if eof:
                break

        next_pos = read_pos

    except Exception as e:

        print("TXT read error:", e)

        next_pos = offset

    finally:

        if owns_file and f:
            f.close()

    if build_rows:
        while len(rows) < PAGE_LINES:
            rows.append("")

    more = next_pos < file_size

    return rows, next_pos, more


def clear_page_cache():
    global page_cache
    page_cache = []
    gc.collect()


def read_page(offset):
    # 命中缓存时移动到队尾，作为最近使用页面
    for i in range(len(page_cache)):
        item = page_cache[i]
        if item[0] == offset:
            page_cache.append(page_cache.pop(i))
            # Cached row lists are read-only after insertion; return the existing
            # list directly to avoid allocating/copying a new list on every hit.
            return item[1], item[2], item[3]

    rows, next_pos, more = _read_page_uncached(offset)
    try:
        free = gc.mem_free()
        while len(page_cache) >= PAGE_CACHE_LIMIT:
            page_cache.pop(0)
        # 保留至少约30KB空闲内存；内存不足时缩减缓存，最低3页
        while free < CACHE_MIN_FREE and len(page_cache) > 3:
            page_cache.pop(0)
            gc.collect()
            free = gc.mem_free()
        if free >= CACHE_MIN_FREE or len(page_cache) < 3:
            page_cache.append((offset, list(rows), next_pos, more))
    except Exception:
        pass
    return rows, next_pos, more


# ============================================================
# 12. 显示阅读页面
# ============================================================

def show_page():

    global next_offset
    global has_more
    global page_render_count
    global page_timing_count

    if not current_file:
        return

    timing_start_us = time.ticks_us()
    read_start_us = timing_start_us
    rows, next_pos, more = read_page(page_offset)
    read_us = time.ticks_diff(time.ticks_us(), read_start_us)

    next_offset = next_pos
    has_more = more

    draw_start_us = time.ticks_us()
    clear_screen()

    # 正文：为底部页码预留一行空间
    for i in range(PAGE_LINES):

        if rows[i]:

            draw_body(
                rows[i],
                0,
                i * 12
            )

    # 页码 / 总页数放在右下角，不再绘制底部进度条
    if page_index_complete:
        page_label = "P%d/%d" % (page_number, total_pages)
    else:
        page_label = "P%d/?" % page_number
    draw_page_label(page_label)
    draw_us = time.ticks_diff(time.ticks_us(), draw_start_us)

    oled_start_us = time.ticks_us()
    oled.show()
    oled_us = time.ticks_diff(time.ticks_us(), oled_start_us)

    # 每16页集中回收一次，避免每页强制垃圾回收造成翻页停顿
    gc_start_us = time.ticks_us()
    page_render_count += 1
    if page_render_count >= 16:
        gc.collect()
        page_render_count = 0
    gc_us = time.ticks_diff(time.ticks_us(), gc_start_us)

    page_timing_count += 1
    if page_timing_count <= 3 or page_timing_count % 10 == 0:
        total_us = time.ticks_diff(time.ticks_us(), timing_start_us)
        print("[TIMING] show_page: page=%d read=%.1fms draw=%.1fms oled=%.1fms gc=%.1fms total=%.1fms" % (
            page_number,
            read_us / 1000,
            draw_us / 1000,
            oled_us / 1000,
            gc_us / 1000,
            total_us / 1000
        ))


# ============================================================
# 14. 更新阅读历史
# ============================================================

def update_reading_history():

    global reading_history
    global dirty

    if not current_file:
        return

    new_item = {
        "file": current_file,
        "offset": page_offset,
        "page": page_number
    }

    # 删除旧的同名记录
    new_list = []

    for item in reading_history:

        if item.get("file", "") != current_file:
            new_list.append(item)

    new_list.insert(0, new_item)

    reading_history = new_list[:MAX_HISTORY]

    dirty = True


# ============================================================
# 15. 打开书籍
# ============================================================

def count_book_pages():
    # 全书页数统计与页偏移索引共用一个文件句柄，避免每页反复 open/close。
    # 若索引增长时内存不足，则保留每32页的稀疏检查点作为后备。
    global page_checkpoints
    global page_offsets

    total = 0
    pos = 0
    page_checkpoints = [0]
    page_offsets = array("I", [0])
    index_available = True

    f = None
    open_us = 0
    scan_start_us = time.ticks_us()
    scan_loop_start_us = scan_start_us

    try:
        open_start_us = time.ticks_us()
        f = open(current_file, "rb")
        open_us = time.ticks_diff(time.ticks_us(), open_start_us)
        scan_loop_start_us = time.ticks_us()

        while pos < file_size:
            rows, next_pos, more = _read_page_uncached(pos, f)

            if next_pos <= pos:
                break

            total += 1
            pos = next_pos

            if more:
                if index_available:
                    try:
                        page_offsets.append(pos)
                    except MemoryError:
                        page_offsets = None
                        index_available = False

                if total % PAGE_CHECKPOINT_INTERVAL == 0:
                    page_checkpoints.append(pos)

            if not more:
                break

    except Exception as e:
        print("Page count error:", e)

    finally:
        if f:
            f.close()

    scan_us = time.ticks_diff(time.ticks_us(), scan_loop_start_us)
    total_us = time.ticks_diff(time.ticks_us(), scan_start_us)
    index_entries = len(page_offsets) if page_offsets is not None else 0
    print("[TIMING] page scan: open=%.1fms scan=%.1fms total=%.1fms pages=%d bytes=%d index=%d" % (
        open_us / 1000,
        scan_us / 1000,
        total_us / 1000,
        total,
        file_size,
        index_entries
    ))

    return max(1, total)

def open_book(name, offset=0, page=1):

    global current_file
    global file_size
    global total_pages
    global page_offset
    global next_offset
    global page_number
    global page_history
    global page_cache
    global chapters
    global history_index
    global has_more
    global screen_mode
    global dirty
    global last_auto_time

    global pages_since_save

    if name != current_file:
        clear_page_cache()
        chapters = []

    open_book_start_us = time.ticks_us()
    stat_start_us = time.ticks_us()
    size = file_size_of(name)
    stat_us = time.ticks_diff(time.ticks_us(), stat_start_us)

    if size <= 0:

        show_message("EMPTY OR MISSING")
        return False

    current_file = name

    file_size = size
    clear_page_cache()

    restore_start_us = time.ticks_us()
    if offset < 0 or offset >= size:
        offset = 0

    page_offset = offset

    next_offset = offset

    page_number = max(1, int(page))
    pages_since_save = 0

    page_history = [offset]

    history_index = 0

    has_more = True

    start_page_index_scan(offset, page_number)

    screen_mode = "reader"

    dirty = True

    last_auto_time = time.ticks_ms()

    render_start_us = time.ticks_us()
    show_page()
    render_us = time.ticks_diff(time.ticks_us(), render_start_us)

    update_reading_history()

    print("[TIMING] open_book: stat=%.1fms restore_and_scan_start=%.1fms first_page=%.1fms total=%.1fms" % (
        stat_us / 1000,
        time.ticks_diff(render_start_us, restore_start_us) / 1000,
        render_us / 1000,
        time.ticks_diff(time.ticks_us(), open_book_start_us) / 1000
    ))

    return True


def _iter_index_page_boundary(offset):
    # 可暂停的索引专用分页解析器。
    # 每处理一个 UTF-8 字符就 yield，让主循环按时间预算分段调度。
    # 分页规则与 _read_page_uncached(build_rows=False) 保持一致。
    f = index_scan_handle
    eof = False

    if offset > 0:
        f.seek(offset - 1)
        indent_next = f.read(1) in (b"\n", b"\r")
    else:
        indent_next = True

    f.seek(offset)
    read_pos = offset
    row_count = 0

    while row_count < PAGE_LINES:
        line_nonblank = False
        nonblank_before_last = False
        indent_width = 24 if indent_next else 0
        width = indent_width
        indent_next = False
        got_char = False
        last_char_start = None
        last_char_width = 0

        while True:
            ch, char_start, next_char_pos = read_utf8_char(f, read_pos)
            read_pos = next_char_pos

            if ch is None:
                eof = True
                yield (False, 0, 0)
                break

            if ch == "\n":
                indent_next = True
                yield (False, 0, 0)
                break

            if ch == "\r":
                indent_next = True
                pos = read_pos
                nxt = f.read(1)
                if nxt and nxt != b"\n":
                    f.seek(pos)
                elif nxt:
                    read_pos += 1
                yield (False, 0, 0)
                break

            w = char_width(ch)
            if width + w > SCREEN_WIDTH:
                if ch in PUNCTUATION and last_char_start is not None:
                    f.seek(last_char_start)
                    read_pos = last_char_start
                    line_nonblank = nonblank_before_last
                    width -= last_char_width
                else:
                    f.seek(char_start)
                    read_pos = char_start
                yield (False, 0, 0)
                break

            nonblank_before_last = line_nonblank
            if not line_nonblank and ch.strip():
                line_nonblank = True

            width += w
            got_char = True
            last_char_start = char_start
            last_char_width = w
            yield (False, 0, 0)

        if eof and not got_char:
            break

        if line_nonblank:
            row_count += 1

        if eof:
            break

    yield (True, read_pos, read_pos < file_size)


def index_cache_path(name):
    name_crc = binascii.crc32(name.encode("utf-8")) & 0xffffffff
    return "idx_%08x.pidx" % name_crc


def index_cache_mtime(name):
    # MicroPython VFS stat tuple: mtime is field 8 where supported.
    try:
        info = os.stat(name)
        if len(info) > 8:
            return int(info[8]) & 0xffffffff
    except:
        pass
    return 0


INDEX_CRC_BLOCK_SIZE = 1024

def file_content_crc32(name):
    # Stream the complete TXT in bounded blocks; a larger block reduces
    # filesystem read calls without loading the complete book into RAM.
    # This detects same-name/same-size content changes even if mtime is unavailable.
    crc = 0
    with open(name, "rb") as source:
        while True:
            block = source.read(INDEX_CRC_BLOCK_SIZE)
            if not block:
                break
            crc = binascii.crc32(block, crc)
    return crc & 0xffffffff


def load_page_index_cache(name, size, content_crc, target_offset):
    global page_offsets
    global page_checkpoints
    global page_index_complete
    global total_pages
    global index_scan_active
    global index_scan_index_available
    global page_number

    cache_name = index_cache_path(name)
    try:
        with open(cache_name, "rb") as cache:
            header_size = struct.calcsize(INDEX_CACHE_HEADER)
            header = cache.read(header_size)
            if len(header) != header_size:
                return False

            magic, version, cached_size, cached_mtime, cached_content_crc, name_len, pages = struct.unpack(
                INDEX_CACHE_HEADER, header
            )
            if (
                magic != INDEX_CACHE_MAGIC
                or version != INDEX_CACHE_VERSION
                or cached_size != size
                or cached_mtime != index_cache_mtime(name)
                or cached_content_crc != content_crc
                or pages < 1
                or name_len < 1
                or name_len > 255
            ):
                return False

            cached_name = cache.read(name_len)
            if cached_name != name.encode("utf-8"):
                return False

            data_len = pages * 4
            payload = cache.read(data_len)
            crc_bytes = cache.read(4)
            if len(payload) != data_len or len(crc_bytes) != 4 or cache.read(1):
                return False

            expected_crc = struct.unpack("<I", crc_bytes)[0]
            actual_crc = binascii.crc32(header + cached_name + payload) & 0xffffffff
            if actual_crc != expected_crc:
                return False

        # MicroPython array.array does not provide frombytes() on all builds.
        # Decode the explicitly little-endian cache payload portably.
        offsets = array("I")
        for i in range(pages):
            offsets.append(struct.unpack_from("<I", payload, i * 4)[0])
        if len(offsets) != pages or offsets[0] != 0:
            return False

        previous = -1
        for value in offsets:
            if value <= previous or value >= size:
                return False
            previous = value

        checkpoints = []
        for i in range(0, pages, PAGE_CHECKPOINT_INTERVAL):
            checkpoints.append(offsets[i])

        page_offsets = offsets
        page_checkpoints = checkpoints
        total_pages = pages
        page_index_complete = True
        index_scan_active = False
        index_scan_index_available = True

        # Reconstruct the displayed page number for restored/bookmark offsets.
        lo = 0
        hi = pages
        while lo < hi:
            mid = (lo + hi) // 2
            if offsets[mid] <= target_offset:
                lo = mid + 1
            else:
                hi = mid
        if lo > 0:
            page_number = lo

        print("[INDEX] persistent cache hit: pages=%d bytes=%d" % (pages, size))
        return True
    except OSError as e:
        if e.args and e.args[0] == 2:
            print("[INDEX] cache miss: no saved cache")
        else:
            print("[INDEX] cache load ignored:", e)
        return False
    except Exception as e:
        print("[INDEX] cache load ignored:", e)
        return False


def save_page_index_cache(name, size, content_crc):
    if page_offsets is None or not page_index_complete:
        return False
    if content_crc is None:
        return False
    if len(page_offsets) != total_pages or total_pages < 1:
        return False

    cache_name = index_cache_path(name)
    temp_name = cache_name + ".tmp"
    try:
        name_bytes = name.encode("utf-8")
        if len(name_bytes) > 255:
            return False

        header = struct.pack(
            INDEX_CACHE_HEADER,
            INDEX_CACHE_MAGIC,
            INDEX_CACHE_VERSION,
            size,
            index_cache_mtime(name),
            content_crc,
            len(name_bytes),
            total_pages
        )
        # MicroPython array.array may not provide tobytes(); serialize each
        # 32-bit offset explicitly as little-endian instead.
        payload = bytearray(total_pages * 4)
        for i in range(total_pages):
            packed_offset = struct.pack("<I", page_offsets[i])
            start = i * 4
            payload[start:start + 4] = packed_offset
        crc = binascii.crc32(header + name_bytes + payload) & 0xffffffff

        with open(temp_name, "wb") as cache:
            cache.write(header)
            cache.write(name_bytes)
            cache.write(payload)
            cache.write(struct.pack("<I", crc))

        # A power loss before rename leaves the previous cache intact.
        # If replacement is interrupted after removal, the next open safely rebuilds.
        try:
            os.remove(cache_name)
        except:
            pass
        os.rename(temp_name, cache_name)
        print("[INDEX] persistent cache saved: pages=%d bytes=%d" % (
            total_pages, size
        ))
        return True
    except Exception as e:
        print("[INDEX] cache save ignored:", e)
        try:
            os.remove(temp_name)
        except:
            pass
        return False


def close_page_index_scan():
    global index_scan_handle
    global index_scan_active
    global index_scan_parser

    index_scan_active = False
    index_scan_parser = None
    if index_scan_handle is not None:
        try:
            index_scan_handle.close()
        except:
            pass
        index_scan_handle = None


def start_page_index_scan(target_offset, target_page):
    # 初始化后台索引；实际解析由主循环按短时间片推进。
    global page_checkpoints
    global page_offsets
    global page_index_complete
    global total_pages
    global index_scan_active
    global index_scan_handle
    global index_scan_parser
    global index_scan_pos
    global index_scan_total
    global index_scan_start_us
    global index_scan_work_us
    global index_scan_parse_us
    global index_scan_write_us
    global index_scan_step_max_us
    global index_scan_parse_max_us
    global index_scan_step_count
    global index_scan_target_offset
    global index_scan_target_page
    global index_scan_index_available
    global index_scan_page_parse_us
    global index_scan_content_crc

    close_page_index_scan()

    # Verify the TXT contents, not just its name/size/mtime, before trusting a cache.
    checksum_start_us = time.ticks_us()
    try:
        index_scan_content_crc = file_content_crc32(current_file)
        checksum_us = time.ticks_diff(time.ticks_us(), checksum_start_us)
        print("[INDEX] content checksum: %08x (%.1fms)" % (
            index_scan_content_crc, checksum_us / 1000
        ))
    except Exception as e:
        index_scan_content_crc = None
        print("[INDEX] content checksum unavailable; cache reuse disabled:", e)

    # Reuse a complete, validated on-device index without invoking the page parser.
    if (
        index_scan_content_crc is not None
        and load_page_index_cache(
            current_file, file_size, index_scan_content_crc, target_offset
        )
    ):
        index_scan_target_offset = target_offset
        index_scan_target_page = page_number
        return

    page_checkpoints = [0]
    try:
        page_offsets = array("I", [0])
        index_scan_index_available = True
    except MemoryError:
        page_offsets = None
        index_scan_index_available = False

    page_index_complete = False
    total_pages = 0
    index_scan_pos = 0
    index_scan_total = 0
    index_scan_target_offset = target_offset
    index_scan_target_page = target_page
    index_scan_work_us = 0
    index_scan_parse_us = 0
    index_scan_write_us = 0
    index_scan_step_max_us = 0
    index_scan_parse_max_us = 0
    index_scan_step_count = 0
    index_scan_page_parse_us = 0
    index_scan_parser = None

    try:
        index_scan_handle = open(current_file, "rb")
        index_scan_start_us = time.ticks_us()
        index_scan_active = True
        print("[INDEX] background page index started (slice=%dms)" % (
            INDEX_SCAN_BUDGET_US / 1000
        ))
    except Exception as e:
        index_scan_handle = None
        index_scan_active = False
        print("Page index open error:", e)


def step_page_index_scan():
    # 每次主循环最多执行约 INDEX_SCAN_BUDGET_US 的解析工作。
    # 解析器在字符边界暂停；下一轮从保存的生成器状态继续。
    global page_offsets
    global page_index_complete
    global total_pages
    global index_scan_active
    global index_scan_handle
    global index_scan_parser
    global index_scan_pos
    global index_scan_total
    global index_scan_target_offset
    global index_scan_index_available
    global page_number
    global index_scan_work_us
    global index_scan_parse_us
    global index_scan_write_us
    global index_scan_step_max_us
    global index_scan_parse_max_us
    global index_scan_step_count
    global index_scan_page_parse_us
    global last_activity_time

    if not index_scan_active or index_scan_handle is None:
        return

    step_start_us = time.ticks_us()
    slice_start_us = step_start_us
    pos = index_scan_pos
    page_done = False
    next_pos = pos
    more = False

    try:
        if index_scan_parser is None:
            index_scan_parser = _iter_index_page_boundary(pos)
            index_scan_page_parse_us = 0

        # 每次至少推进一个字符；之后在预算到期时返回主循环。
        while True:
            parse_start_us = time.ticks_us()
            result = next(index_scan_parser)
            char_work_us = time.ticks_diff(time.ticks_us(), parse_start_us)
            index_scan_parse_us += char_work_us
            index_scan_page_parse_us += char_work_us

            if result[0]:
                page_done = True
                next_pos = result[1]
                more = result[2]
                break

            if time.ticks_diff(time.ticks_us(), slice_start_us) >= INDEX_SCAN_BUDGET_US:
                break

        if page_done:
            if index_scan_page_parse_us > index_scan_parse_max_us:
                index_scan_parse_max_us = index_scan_page_parse_us
            index_scan_parser = None

            if next_pos <= pos:
                raise ValueError("Page index scan made no progress")

            index_scan_total += 1

            # 如果打开位置不是页首（例如章节跳转），扫描到它所在的物理页后
            # 自动校正页码；若用户已经翻离该位置，则不覆盖当前页码。
            if (
                pos <= index_scan_target_offset < next_pos
                and page_offset == index_scan_target_offset
                and page_number != index_scan_total
            ):
                page_number = index_scan_total
                if screen_mode == "reader":
                    show_page()

            if more:
                write_start_us = time.ticks_us()
                if index_scan_index_available:
                    try:
                        page_offsets.append(next_pos)
                    except MemoryError:
                        page_offsets = None
                        index_scan_index_available = False

                if index_scan_total % PAGE_CHECKPOINT_INTERVAL == 0:
                    try:
                        page_checkpoints.append(next_pos)
                    except MemoryError:
                        pass
                index_scan_write_us += time.ticks_diff(time.ticks_us(), write_start_us)
                index_scan_pos = next_pos
            else:
                # 最后一页处理完成：总页数和索引现在才算准确。
                total_pages = max(1, index_scan_total)
                page_index_complete = True

        step_us = time.ticks_diff(time.ticks_us(), step_start_us)
        index_scan_work_us += step_us
        index_scan_step_count += 1
        if step_us > index_scan_step_max_us:
            index_scan_step_max_us = step_us

        if not page_done or more:
            return

        elapsed_us = time.ticks_diff(time.ticks_us(), index_scan_start_us)
        index_entries = len(page_offsets) if page_offsets is not None else 0
        wait_us = max(0, elapsed_us - index_scan_work_us)
        other_us = max(0, index_scan_work_us - index_scan_parse_us - index_scan_write_us)
        avg_parse_us = index_scan_parse_us // max(1, index_scan_total)
        avg_step_us = index_scan_work_us // max(1, index_scan_step_count)
        close_page_index_scan()

        # Persist only a complete full offset index; sparse fallback remains RAM-only.
        save_page_index_cache(
            current_file, file_size, index_scan_content_crc
        )

        print("[TIMING] background index complete: %.1fms pages=%d bytes=%d index=%d" % (
            elapsed_us / 1000,
            total_pages,
            file_size,
            index_entries
        ))
        print("[TIMING] index breakdown: slices=%d budget=%.1fms parse=%.1fms avg_page_parse=%.2fms max_page_parse=%.2fms write=%.1fms other=%.1fms active=%.1fms wait=%.1fms avg_slice=%.2fms max_slice=%.2fms" % (
            index_scan_step_count,
            INDEX_SCAN_BUDGET_US / 1000,
            index_scan_parse_us / 1000,
            avg_parse_us / 1000,
            index_scan_parse_max_us / 1000,
            index_scan_write_us / 1000,
            other_us / 1000,
            index_scan_work_us / 1000,
            wait_us / 1000,
            avg_step_us / 1000,
            index_scan_step_max_us / 1000
        ))

        # 索引完成视为后台任务结束：重新开始自动待机计时，避免刚完成就立即进入待机。
        last_activity_time = time.ticks_ms()

        # 阅读界面正在显示时，刷新右下角从未知总页数到准确总页数。
        if screen_mode == "reader" and current_file:
            show_page()

    except Exception as e:
        step_us = time.ticks_diff(time.ticks_us(), step_start_us)
        index_scan_work_us += step_us
        index_scan_step_count += 1
        if step_us > index_scan_step_max_us:
            index_scan_step_max_us = step_us
        print("Page index scan error:", e)
        close_page_index_scan()
        page_index_complete = False
        total_pages = 0

# ============================================================
# 16. 下一页
# ============================================================

def next_page():

    global page_offset
    global page_number
    global history_index
    global dirty
    global last_auto_time
    global pages_since_save

    if not current_file or not has_more:
        return

    if history_index < len(page_history) - 1:

        history_index += 1

        page_offset = page_history[history_index]

    else:

        if next_offset <= page_offset:
            return

        page_offset = next_offset

        page_history.append(page_offset)

        history_index += 1

        if len(page_history) > 32:

            page_history.pop(0)

            history_index -= 1

    page_number += 1

    dirty = True
    pages_since_save += 1

    last_auto_time = time.ticks_ms()

    show_page()
    if pages_since_save >= SAVE_EVERY_PAGES:
        save_state()


# ============================================================
# 17. 上一页
# ============================================================

def find_previous_page_offsets(target_offset):
    # 从最近的前置检查点扫描到目标页，一次性返回沿途页面起点。
    # 连续向前翻页直接使用这些历史，不必每翻一页重新扫描。
    if target_offset <= 0:
        return []

    pos = 0
    for checkpoint in page_checkpoints:
        if checkpoint < target_offset:
            pos = checkpoint
        else:
            break

    offsets = []

    while pos < target_offset:
        offsets.append(pos)
        rows, next_pos, more = _read_page_uncached(pos)

        if next_pos <= pos:
            return []

        # 当前扫描页的下一页起点到达目标，已收集的最后一个就是上一页。
        if next_pos >= target_offset:
            return offsets

        pos = next_pos

        if not more and pos < target_offset:
            return []

    return []


def find_page_index(target_offset):
    # Return the zero-based page index whose start offset is the greatest
    # value less than or equal to target_offset.
    # page_offsets is strictly increasing and begins with offset 0.
    if page_offsets is None or len(page_offsets) == 0:
        return -1

    lo = 0
    hi = len(page_offsets)
    while lo < hi:
        mid = (lo + hi) // 2
        if page_offsets[mid] <= target_offset:
            lo = mid + 1
        else:
            hi = mid

    return lo - 1


def prev_page():

    global page_offset
    global page_number
    global page_history
    global history_index
    global dirty
    global last_auto_time
    global pages_since_save

    # 第一页是阅读边界：统一重置页码、文件偏移和历史，并重新绘制真正的第一页。
    if page_offset <= 0:
        page_number = 1
        page_offset = 0
        page_history = [0]
        history_index = 0
        dirty = True
        last_auto_time = time.ticks_ms()
        show_page()
        return

    if page_index_complete and page_offsets is not None:
        # 完整索引建立后，通过紧凑页偏移索引二分定位。
        current_index = find_page_index(page_offset)
        if current_index <= 0:
            page_number = 1
            page_offset = 0
            page_history = [0]
            history_index = 0
            dirty = True
            last_auto_time = time.ticks_ms()
            show_page()
            return

        page_offset = page_offsets[current_index - 1]
        page_number = current_index

        # 重置短期历史；下一页可直接由 show_page() 生成的 next_offset 继续前进。
        page_history = [page_offset]
        history_index = 0

    elif history_index > 0:
        history_index -= 1
        page_offset = page_history[history_index]
        if page_number > 1:
            page_number -= 1

    else:
        # 极低内存导致完整索引不可用时，使用稀疏检查点扫描作为后备。
        older_offsets = find_previous_page_offsets(page_offset)
        if not older_offsets:
            return
        page_offset = older_offsets[-1]
        page_number = max(1, page_number - 1)
        page_history = [page_offset]
        history_index = 0

    dirty = True
    pages_since_save += 1
    last_auto_time = time.ticks_ms()

    show_page()
    if pages_since_save >= SAVE_EVERY_PAGES:
        save_state()


# ============================================================
# 18. 指定页码跳转
# ============================================================

def jump_to_page(target):

    global page_offset
    global page_number
    global page_history
    global history_index
    global dirty

    if target < 1:
        target = 1

    if not current_file:
        return

    # 从文件开头逐页扫描
    pos = 0
    current = 1

    while current < target:

        rows, next_pos, more = read_page(pos)

        if not more or next_pos <= pos:
            break

        pos = next_pos

        current += 1

        # 定期回收内存
        if current % 16 == 0:
            gc.collect()

    page_offset = pos

    page_number = current

    page_history = [pos]

    history_index = 0

    dirty = True

    show_page()


# ============================================================
# 19. 章节识别
# ============================================================

def scan_chapters():

    global chapters

    chapters = []

    try:

        f = open(current_file, "rb")

        offset = 0

        while len(chapters) < MAX_CHAPTERS:

            line_start = offset

            raw = f.readline(128)

            if not raw:
                break

            offset = f.tell()

            try:
                line = raw.decode("utf-8").strip()
            except:
                line = ""

            if not line:
                continue

            # 简单章节标题识别
            matched = False

            for prefix in CHAPTER_PREFIXES:

                if line.startswith(prefix):

                    matched = True
                    break

            if matched:

                title = line[:18]

                chapters.append({
                    "title": title,
                    "offset": line_start
                })

        f.close()

    except Exception as e:

        print("Chapter scan error:", e)

    gc.collect()


# ============================================================
# 20. 保存书签
# ============================================================

def save_bookmark():

    global bookmarks
    global dirty

    if not current_file:
        return

    # 同一本书的旧书签先删除
    new_list = []

    for item in bookmarks:

        if item.get("file", "") != current_file:
            new_list.append(item)

    new_list.insert(
        0,
        {
            "file": current_file,
            "offset": page_offset,
            "page": page_number
        }
    )

    bookmarks = new_list[:MAX_BOOKMARKS]

    dirty = True

    save_state()

    show_message("BOOKMARK SAVED")


# ============================================================
# 21. 恢复书签
# ============================================================

def load_bookmark():

    if not bookmarks:
        show_message("NO BOOKMARK")
        return

    item = bookmarks[bookmark_index % len(bookmarks)]

    name = item.get("file", "")

    offset = int(item.get("offset", 0))
    page = int(item.get("page", 1))

    if file_size_of(name) <= 0:

        show_message("BOOK NOT FOUND")
        return

    open_book(name, offset, page)


# ============================================================
# 22. 恢复阅读历史
# ============================================================

def open_history():

    if not reading_history:
        show_message("NO HISTORY")
        return

    item = reading_history[history_index_ui % len(reading_history)]

    name = item.get("file", "")

    offset = int(item.get("offset", 0))
    page = int(item.get("page", 1))

    if file_size_of(name) <= 0:

        show_message("BOOK NOT FOUND")
        return

    open_book(name, offset, page)


# ============================================================
# 23. 提示界面
# ============================================================

MESSAGE_ZH = {
    "NO TXT FILE": "没有TXT文件",
    "BOOKMARK SAVED": "书签已保存",
    "NO BOOKMARK": "没有书签",
    "BOOK NOT FOUND": "找不到书籍",
    "NO HISTORY": "没有阅读历史",
}


def show_message(message):

    clear_screen()

    if ui_language == "zh":
        draw_body("TXT阅读器 V3.1", 0, 0)
        message = MESSAGE_ZH.get(message, message)
        draw_body(message, 0, 26)
    else:
        draw_text("TXT READER V3.1", 0, 0)
        draw_text(message[:16], 0, 26)

    oled.show()

    time.sleep_ms(600)


# ============================================================
# 24. 菜单项目
# ============================================================

MENU_ITEMS_EN = [
    "CONTINUE",
    "SELECT BOOK",
    "AUTO ON/OFF",
    "PAGE SPEED",
    "NIGHT MODE",
    "GO TO PAGE",
    "SAVE BOOKMARK",
    "LOAD BOOKMARK",
    "BOOKMARK LIST",
    "READ HISTORY",
    "CHAPTER LIST",
    "LANGUAGE",
    "SAVE AND EXIT",
    "AUTO SLEEP"
]

MENU_ITEMS_ZH = [
    "继续阅读",
    "选择书籍",
    "自动翻页",
    "翻页速度",
    "夜间模式",
    "跳转页码",
    "保存书签",
    "读取书签",
    "书签列表",
    "阅读历史",
    "章节列表",
    "语言设置",
    "保存并退出",
    "自动休眠"
]

# 保留菜单导航使用的项目总数
MENU_ITEMS = MENU_ITEMS_EN


def show_menu():

    clear_screen()

    if ui_language == "zh":
        draw_body("阅读菜单", 0, 0)
        items = MENU_ITEMS_ZH
    else:
        draw_text("READER MENU", 0, 0)
        items = MENU_ITEMS_EN

    start = (menu_index // 4) * 4

    for i in range(4):

        index = start + i

        if index >= len(items):
            break

        label = items[index]

        if index == 2:
            if ui_language == "zh":
                label = "自动翻页 " + ("开" if auto_mode else "关")
            else:
                label = "AUTO " + ("ON" if auto_mode else "OFF")

        elif index == 3:
            if ui_language == "zh":
                label = "速度 %d秒" % SPEEDS[speed_index]
            else:
                label = "SPEED %d SEC" % SPEEDS[speed_index]

        elif index == 4:
            if ui_language == "zh":
                label = "夜间模式 " + ("开" if night_mode else "关")
            else:
                label = "NIGHT " + ("ON" if night_mode else "OFF")

        elif index == 11:
            if ui_language == "zh":
                label = "语言：简体中文"
            else:
                label = "LANG: ENGLISH"

        elif index == 13:
            minutes = SLEEP_OPTIONS[sleep_index]
            if ui_language == "zh":
                label = "休眠：关闭" if minutes == 0 else "休眠：%d分钟" % minutes
            else:
                label = "SLEEP: OFF" if minutes == 0 else "SLEEP: %d MIN" % minutes

        prefix = "> " if index == menu_index else "  "

        # 使用 FusionPixel 字库绘制，以支持简体中文。
        draw_body(
            prefix + label,
            0,
            14 + i * 12
        )

    oled.show()


# ============================================================
# 26. 菜单执行
# ============================================================

def menu_select():

    global auto_mode
    global speed_index
    global night_mode
    global screen_mode
    global menu_index
    global goto_page
    global bookmark_index
    global history_index_ui
    global chapter_index
    global ui_language
    global sleep_index

    if menu_index == 0:

        screen_mode = "reader"

        show_page()

    elif menu_index == 1:

        enter_file_picker()

    elif menu_index == 2:

        auto_mode = not auto_mode

        save_state()

        show_menu()

    elif menu_index == 3:

        speed_index += 1

        if speed_index >= len(SPEEDS):
            speed_index = 0

        save_state()

        show_menu()

    elif menu_index == 4:

        night_mode = not night_mode

        save_state()

        show_menu()

    elif menu_index == 5:

        goto_page = page_number

        screen_mode = "goto"

        show_goto()

    elif menu_index == 6:

        save_bookmark()

        show_menu()

        screen_mode = "menu"

    elif menu_index == 7:

        load_bookmark()

    elif menu_index == 8:

        bookmark_index = 0

        screen_mode = "bookmarks"

        show_bookmarks()

    elif menu_index == 9:

        history_index_ui = 0

        screen_mode = "history"

        show_history()

    elif menu_index == 10:

        scan_chapters()

        chapter_index = 0

        screen_mode = "chapters"

        show_chapters()

    elif menu_index == 11:

        ui_language = "zh" if ui_language == "en" else "en"
        save_state()
        show_menu()

    elif menu_index == 12:

        save_state()

        screen_mode = "reader"

        show_page()

    elif menu_index == 13:

        sleep_index = (sleep_index + 1) % len(SLEEP_OPTIONS)

        save_state()

        show_menu()


# ============================================================
# 27. 菜单移动
# ============================================================

def menu_up():

    global menu_index

    menu_index -= 1

    if menu_index < 0:
        menu_index = len(MENU_ITEMS) - 1

    show_menu()


def menu_down():

    global menu_index

    menu_index += 1

    if menu_index >= len(MENU_ITEMS):
        menu_index = 0

    show_menu()


# ============================================================
# 28. 文件选择界面
# ============================================================

def enter_file_picker():

    global file_list
    global file_index
    global screen_mode

    file_list = scan_files()

    file_index = 0

    if current_file in file_list:
        file_index = file_list.index(current_file)

    screen_mode = "files"

    show_files()


def show_files():

    clear_screen()

    if ui_language == "zh":
        draw_body("选择TXT书籍", 0, 0)
    else:
        draw_text("SELECT TXT", 0, 0)

    if not file_list:

        if ui_language == "zh":
            draw_body("没有TXT文件", 0, 24)
        else:
            draw_text("NO TXT FILE", 0, 24)

    else:

        draw_body(
            file_list[file_index],
            0,
            20
        )

        draw_text(
            "%d/%d" % (file_index + 1, len(file_list)),
            0,
            42
        )

    if ui_language == "zh":
        draw_body("双键：打开", 0, 56)
    else:
        draw_text("BOTH=OPEN", 0, 56)

    oled.show()


def file_previous():

    global file_index

    if not file_list:
        return

    file_index = (file_index - 1) % len(file_list)

    show_files()


def file_next():

    global file_index

    if not file_list:
        return

    file_index = (file_index + 1) % len(file_list)

    show_files()


def file_confirm():

    if not file_list:
        show_message("NO TXT FILE")
        return

    open_book(file_list[file_index], 0)

    save_state()


# ============================================================
# 29. 书签列表
# ============================================================

def show_bookmarks():

    clear_screen()

    if ui_language == "zh":
        draw_body("书签列表", 0, 0)
    else:
        draw_text("BOOKMARKS", 0, 0)

    if not bookmarks:

        if ui_language == "zh":
            draw_body("没有书签", 0, 24)
        else:
            draw_text("NO BOOKMARK", 0, 24)

    else:

        item = bookmarks[bookmark_index % len(bookmarks)]

        draw_body(
            item.get("file", ""),
            0,
            20
        )

        if ui_language == "zh":
            draw_body(
                "第%d页" % int(item.get("page", 1)),
                0,
                40
            )
        else:
            draw_text(
                "PAGE %d" % int(item.get("page", 1)),
                0,
                40
            )

    oled.show()


def bookmark_prev():

    global bookmark_index

    if bookmarks:
        bookmark_index = (bookmark_index - 1) % len(bookmarks)

    show_bookmarks()


def bookmark_next():

    global bookmark_index

    if bookmarks:
        bookmark_index = (bookmark_index + 1) % len(bookmarks)

    show_bookmarks()


# ============================================================
# 30. 阅读历史列表
# ============================================================

def show_history():

    clear_screen()

    if ui_language == "zh":
        draw_body("阅读历史", 0, 0)
    else:
        draw_text("READ HISTORY", 0, 0)

    if not reading_history:

        if ui_language == "zh":
            draw_body("没有阅读历史", 0, 24)
        else:
            draw_text("NO HISTORY", 0, 24)

    else:

        item = reading_history[
            history_index_ui % len(reading_history)
        ]

        draw_body(
            item.get("file", ""),
            0,
            20
        )

        if ui_language == "zh":
            draw_body(
                "页码：%d" % int(item.get("page", 1)),
                0,
                40
            )
        else:
            draw_text(
                "PAGE %d" % int(item.get("page", 1)),
                0,
                40
            )

    oled.show()


def history_prev():

    global history_index_ui

    if reading_history:
        history_index_ui = (
            history_index_ui - 1
        ) % len(reading_history)

    show_history()


def history_next():

    global history_index_ui

    if reading_history:
        history_index_ui = (
            history_index_ui + 1
        ) % len(reading_history)

    show_history()


# ============================================================
# 31. 章节列表
# ============================================================

def show_chapters():

    clear_screen()

    if ui_language == "zh":
        draw_body("章节列表", 0, 0)
    else:
        draw_text("CHAPTERS", 0, 0)

    if not chapters:

        if ui_language == "zh":
            draw_body("没有章节", 0, 24)
        else:
            draw_text("NO CHAPTER", 0, 24)

    else:

        item = chapters[chapter_index % len(chapters)]

        draw_body(
            item["title"],
            0,
            24
        )

        draw_text(
            "%d/%d" % (chapter_index + 1, len(chapters)),
            0,
            44
        )

    oled.show()


def chapter_prev():

    global chapter_index

    if chapters:
        chapter_index = (chapter_index - 1) % len(chapters)

    show_chapters()


def chapter_next():

    global chapter_index

    if chapters:
        chapter_index = (chapter_index + 1) % len(chapters)

    show_chapters()


def chapter_confirm():

    if not chapters:
        return

    item = chapters[chapter_index]

    open_book(
        current_file,
        int(item["offset"])
    )


# ============================================================
# 32. 页码跳转界面
# ============================================================

def show_goto():

    clear_screen()

    if ui_language == "zh":
        draw_body("跳转页码", 0, 0)
        draw_body(
            "当前：第%d页" % goto_page,
            0,
            24
        )
        draw_body("上一页 - 下一页 +", 0, 44)
    else:
        draw_text("GO TO PAGE", 0, 0)
        draw_text(
            "PAGE %d" % goto_page,
            0,
            24
        )
        draw_text("14 -  15 +", 0, 44)

    oled.show()


def goto_page_step(held_ms):

    if held_ms >= 3000:
        return 50
    if held_ms >= 2000:
        return 20
    if held_ms >= 1000:
        return 5
    return 1


def goto_prev(step=1):

    global goto_page

    goto_page = max(1, goto_page - step)
    show_goto()


def goto_next(step=1):

    global goto_page

    goto_page += step
    if page_index_complete and total_pages > 0:
        goto_page = min(goto_page, total_pages)

    show_goto()


def goto_confirm():

    global screen_mode
    jump_to_page(goto_page)
    screen_mode = "reader"


# ============================================================
# 33. 双键组合事件
# ============================================================

def combo_short():

    global screen_mode
    global menu_index

    if screen_mode == "reader":

        screen_mode = "menu"

        menu_index = 0

        show_menu()

    elif screen_mode == "menu":

        menu_select()

    elif screen_mode == "files":

        file_confirm()

    elif screen_mode == "bookmarks":

        if bookmarks:
            load_bookmark()

    elif screen_mode == "history":

        open_history()

    elif screen_mode == "chapters":

        chapter_confirm()

    elif screen_mode == "goto":

        goto_confirm()


def combo_long():

    global screen_mode

    save_state()

    screen_mode = "reader"

    show_page()


# ============================================================
# 34. 单键操作
# ============================================================

def handle_prev():

    if screen_mode == "reader":
        prev_page()

    elif screen_mode == "menu":
        menu_up()

    elif screen_mode == "files":
        file_previous()

    elif screen_mode == "bookmarks":
        bookmark_prev()

    elif screen_mode == "history":
        history_prev()

    elif screen_mode == "chapters":
        chapter_prev()

    elif screen_mode == "goto":
        goto_prev()


def handle_next():

    if screen_mode == "reader":
        next_page()

    elif screen_mode == "menu":
        menu_down()

    elif screen_mode == "files":
        file_next()

    elif screen_mode == "bookmarks":
        bookmark_next()

    elif screen_mode == "history":
        history_next()

    elif screen_mode == "chapters":
        chapter_next()

    elif screen_mode == "goto":
        goto_next()


# ============================================================
# 35. 按键防抖和长按
# ============================================================

def scan_buttons():

    global prev_raw
    global next_raw
    global prev_stable
    global next_stable
    global prev_change_time
    global next_change_time

    global prev_down_time
    global next_down_time

    global prev_repeat_time
    global next_repeat_time

    global prev_long
    global next_long

    global combo_start
    global combo_long_done
    global last_activity_time

    now = time.ticks_ms()

    raw_p = btn_prev.value()
    raw_n = btn_next.value()

    # 原始状态变化时间
    if raw_p != prev_raw:
        prev_raw = raw_p
        prev_change_time = now
        last_activity_time = now

    if raw_n != next_raw:
        next_raw = raw_n
        next_change_time = now
        last_activity_time = now

    # 消抖
    if time.ticks_diff(now, prev_change_time) >= DEBOUNCE_MS:
        prev_stable = raw_p

    if time.ticks_diff(now, next_change_time) >= DEBOUNCE_MS:
        next_stable = raw_n

    p_down = prev_stable == 0
    n_down = next_stable == 0

    # --------------------------------------------------------
    # 双键组合
    # --------------------------------------------------------

    if p_down and n_down:

        if combo_start is None:

            combo_start = now

            combo_long_done = False

            prev_down_time = now
            next_down_time = now

            prev_long = True
            next_long = True

        elif (
            not combo_long_done
            and time.ticks_diff(now, combo_start) >= COMBO_LONG_MS
        ):

            combo_long_done = True

            combo_long()

        return

    # 双键松开
    if combo_start is not None:
        duration = time.ticks_diff(now, combo_start)
        if not combo_long_done and duration < COMBO_LONG_MS:
            combo_short()
        combo_start = None
        # 组合键结束后清除两侧单键计时，避免下一次误触发
        prev_down_time = 0
        next_down_time = 0
        prev_repeat_time = 0
        next_repeat_time = 0
        prev_long = False
        next_long = False
        return

    # --------------------------------------------------------
    # GP14
    # --------------------------------------------------------

    if p_down:

        if prev_down_time == 0:

            prev_down_time = now

            prev_repeat_time = now

            prev_long = False

        else:

            held = time.ticks_diff(now, prev_down_time)

            if held >= REPEAT_DELAY:

                if not prev_long:

                    prev_long = True

                    prev_repeat_time = now

                elif time.ticks_diff(
                    now,
                    prev_repeat_time
                ) >= REPEAT_INTERVAL:

                    if screen_mode == "goto":
                        goto_prev(goto_page_step(held))
                    else:
                        handle_prev()

                    prev_repeat_time = now

    else:

        if prev_down_time != 0:

            if not prev_long:
                handle_prev()

            prev_down_time = 0

            prev_long = False

    # --------------------------------------------------------
    # GP15
    # --------------------------------------------------------

    if n_down:

        if next_down_time == 0:

            next_down_time = now

            next_repeat_time = now

            next_long = False

        else:

            held = time.ticks_diff(now, next_down_time)

            if held >= REPEAT_DELAY:

                if not next_long:

                    next_long = True

                    next_repeat_time = now

                elif time.ticks_diff(
                    now,
                    next_repeat_time
                ) >= REPEAT_INTERVAL:

                    if screen_mode == "goto":
                        goto_next(goto_page_step(held))
                    else:
                        handle_next()

                    next_repeat_time = now

    else:

        if next_down_time != 0:

            if not next_long:
                handle_next()

            next_down_time = 0

            next_long = False


# ============================================================
# 36. 启动初始化
# ============================================================

def startup():

    global current_file
    global page_offset
    global file_size
    global screen_mode
    global saved_page_number

    startup_start_us = time.ticks_us()
    load_start_us = time.ticks_us()
    load_state()
    load_state_us = time.ticks_diff(time.ticks_us(), load_start_us)

    list_start_us = time.ticks_us()
    files = scan_files()
    list_files_us = time.ticks_diff(time.ticks_us(), list_start_us)
    print("[TIMING] startup prep: load_state=%.1fms scan_files=%.1fms" % (
        load_state_us / 1000,
        list_files_us / 1000
    ))

    if not files:

        clear_screen()

        if ui_language == "zh":
            draw_body("TXT阅读器 V3.1", 0, 0)
            draw_body("没有TXT文件", 0, 24)
            draw_body("请上传TXT文件", 0, 42)
        else:
            draw_text("TXT READER V3.1", 0, 0)
            draw_text("NO TXT FILE", 0, 24)
            draw_text("UPLOAD TXT", 0, 42)

        oled.show()

        return False

    if current_file not in files:

        current_file = files[0]

        page_offset = 0

    file_size = file_size_of(current_file)

    if file_size <= 0:

        current_file = files[0]

        page_offset = 0

    return open_book(
        current_file,
        page_offset,
        saved_page_number
    )


# ============================================================
# 37. 启动
# ============================================================

print("FusionPixel TXT Reader V3.1")

print("Initializing...")

try:

    started = startup()
    print("[TIMING] program_to_reader=%.1fms" % (
        time.ticks_diff(time.ticks_us(), BOOT_START_US) / 1000
    ))

except Exception as e:

    print("Startup error:", e)

    started = False

    clear_screen()

    draw_text("STARTUP ERROR", 0, 0)

    draw_text(str(e)[:16], 0, 24)

    oled.show()



# ============================================================
# 38. 自动休眠（USB CDC 兼容：屏幕关闭、普通轮询等待）
# ============================================================

def enter_usb_compatible_sleep():
    global last_activity_time
    global last_auto_time
    global prev_raw, next_raw
    global prev_stable, next_stable
    global prev_down_time, next_down_time
    global prev_long, next_long
    global combo_start, combo_long_done

    # 休眠前先保存阅读位置；若保存失败则暂不休眠。
    save_state()
    if dirty:
        last_activity_time = time.ticks_ms()
        return

    # 按键必须先全部松开，避免把已按下的键当作唤醒动作。
    while btn_prev.value() == 0 or btn_next.value() == 0:
        time.sleep_ms(20)

    # 只关闭 OLED，不关闭 CPU、USB 或其他外设。
    try:
        oled.sleep(True)
    except Exception as e:
        print("OLED sleep error:", e)

    print("Entering USB-compatible standby; press GP14 or GP15 to wake.")

    # 不使用 machine.idle/lightsleep/dormant，也不安装 GPIO IRQ。
    # 用普通短周期休眠轮询按键，使主机 USB CDC 通信保持正常处理节奏。
    while btn_prev.value() == 1 and btn_next.value() == 1:
        time.sleep_ms(20)

    # 记录唤醒时按下的是哪个键；松开后将这次按键作为正常操作执行。
    wake_prev = btn_prev.value() == 0
    wake_next = btn_next.value() == 0

    while btn_prev.value() == 0 or btn_next.value() == 0:
        time.sleep_ms(20)

    now = time.ticks_ms()
    prev_raw = 1
    next_raw = 1
    prev_stable = 1
    next_stable = 1
    prev_down_time = 0
    next_down_time = 0
    prev_long = False
    next_long = False
    combo_start = None
    combo_long_done = False

    last_activity_time = now
    last_auto_time = now

    # 唤醒后恢复 OLED，并重新绘制当前阅读页或菜单。
    try:
        oled.sleep(False)
        if screen_mode == "reader" and current_file:
            show_page()
        else:
            show_menu()
    except Exception as e:
        print("Display resume error:", e)
        oled.sleep(False)
        show_page()

    # 唤醒按键同时执行对应操作：单键翻页/移动，双键执行组合短按。
    if wake_prev and wake_next:
        combo_short()
    elif wake_prev:
        handle_prev()
    elif wake_next:
        handle_next()


# ============================================================
# 39. 主循环
# ============================================================

last_auto_time = time.ticks_ms()

last_save_time = time.ticks_ms()
last_activity_time = time.ticks_ms()

while True:

    now = time.ticks_ms()

    # 按键优先；用户按住任一键时暂停后台索引，避免影响操作响应。
    scan_buttons()

    if (
        index_scan_active
        and btn_prev.value() == 1
        and btn_next.value() == 1
    ):
        step_page_index_scan()

    # 自动翻页
    if (
        started
        and screen_mode == "reader"
        and auto_mode
        and current_file
    ):

        interval = SPEEDS[speed_index] * 1000

        if time.ticks_diff(now, last_auto_time) >= interval:

            next_page()

            last_auto_time = now

    # 定时保存
    if dirty:

        if time.ticks_diff(now, last_save_time) >= SAVE_INTERVAL:

            save_state()

    # 无操作达到设定时间后进入深度休眠；自动翻页不算人工操作
    sleep_minutes = SLEEP_OPTIONS[sleep_index]
    if (
        sleep_minutes > 0
        and not index_scan_active
        and btn_prev.value() == 1
        and btn_next.value() == 1
        and time.ticks_diff(now, last_activity_time) >= sleep_minutes * 60000
    ):
        enter_usb_compatible_sleep()

    # 轻量垃圾回收
    time.sleep_ms(20)
