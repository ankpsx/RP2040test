#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
将 Fusion Pixel 12px zh_hans BDF 转换为 RP2040 ufont.py 可读取的 BMF v3。
输出：12x12、MONO_HLSB、每字 24 字节、Unicode BMP 2 字节索引。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


FONT_WIDTH = 12
FONT_HEIGHT = 12
BITMAP_SIZE = 24

# BDF 的 FONTBOUNDINGBOX 为 12 12 0 -2。
# 全局字框顶部坐标为 -2 + 12 = 10；以此将每个字形放入 12x12 格子。
FONT_GLOBAL_TOP = 10


def parse_bdf(path: Path):
    """逐个解析 BDF 字形，避免把整份 BDF 拆成大量 Python 字符串。"""
    glyphs = {}
    expected_chars = None
    current = None
    in_bitmap = False

    with path.open("r", encoding="ascii", errors="strict") as file:
        for raw_line in file:
            line = raw_line.strip()

            if line.startswith("CHARS "):
                expected_chars = int(line.split()[1])

            elif line.startswith("STARTCHAR "):
                if current is not None:
                    raise ValueError("BDF 格式错误：字形嵌套 STARTCHAR")
                current = {
                    "name": line[len("STARTCHAR "):],
                    "encoding": None,
                    "dwidth": None,
                    "bbx": None,
                    "bitmap_rows": [],
                }
                in_bitmap = False

            elif current is not None and line.startswith("ENCODING "):
                # BDF 可能出现 ENCODING -1 或 ENCODING -1 <真实编码>。
                values = [int(value) for value in line.split()[1:]]
                current["encoding"] = values[0] if values else -1
                if current["encoding"] == -1 and len(values) > 1:
                    current["encoding"] = values[1]

            elif current is not None and line.startswith("DWIDTH "):
                current["dwidth"] = tuple(
                    int(value) for value in line.split()[1:]
                )

            elif current is not None and line.startswith("BBX "):
                current["bbx"] = tuple(
                    int(value) for value in line.split()[1:]
                )

            elif current is not None and line == "BITMAP":
                in_bitmap = True

            elif current is not None and line == "ENDCHAR":
                encoding = current["encoding"]
                if encoding is not None and 0 <= encoding <= 0xFFFF:
                    if encoding in glyphs:
                        raise ValueError(
                            f"Unicode 编码重复：U+{encoding:04X}"
                        )
                    if current["bbx"] is None:
                        raise ValueError(
                            f"字形 {current['name']} 缺少 BBX"
                        )
                    glyphs[encoding] = current
                current = None
                in_bitmap = False

            elif current is not None and in_bitmap:
                if line:
                    current["bitmap_rows"].append(line)

    if current is not None:
        raise ValueError("BDF 格式错误：文件结束时缺少 ENDCHAR")

    if not glyphs:
        raise ValueError("没有找到有效的 BMP Unicode 字形")

    if expected_chars is not None:
        print(f"BDF 声明字形总数：{expected_chars}")

    return glyphs


def make_glyph_bitmap(glyph):
    """把 BDF 的 BBX/位图按原始像素位置放入 12x12 MONO_HLSB。"""
    width, height, x_offset, y_offset = glyph["bbx"]

    if width < 0 or height < 0:
        raise ValueError(f"非法 BBX：{glyph['bbx']}")

    rows = glyph["bitmap_rows"]
    if len(rows) != height:
        raise ValueError(
            f"字形 {glyph['name']} 位图行数错误："
            f"BBX 高度 {height}，实际 {len(rows)}"
        )

    output = bytearray(BITMAP_SIZE)
    row_bytes = (width + 7) // 8

    # BDF 位图每行按字节对齐，像素从每个字节最高位开始。
    for source_y, hex_row in enumerate(rows):
        if len(hex_row) != row_bytes * 2:
            raise ValueError(
                f"字形 {glyph['name']} 的位图行长度错误：{hex_row}"
            )

        packed = bytes.fromhex(hex_row)

        # BDF 的 y_offset 是相对基线的下边缘坐标。
        # 将 BDF 坐标转换为 12x12 缓冲区从上到下的 y 坐标。
        target_y = FONT_GLOBAL_TOP - (y_offset + height) + source_y

        if not 0 <= target_y < FONT_HEIGHT:
            continue

        for source_x in range(width):
            source_byte = packed[source_x // 8]
            source_bit = 7 - (source_x % 8)

            if not (source_byte & (1 << source_bit)):
                continue

            target_x = x_offset + source_x
            if not 0 <= target_x < FONT_WIDTH:
                continue

            # MONO_HLSB：每行 2 字节，x=0 对应第一个字节最高位。
            if target_x < 8:
                output[target_y * 2] |= 1 << (7 - target_x)
            else:
                output[target_y * 2 + 1] |= 1 << (15 - target_x)

    return output


def convert(input_path: Path, output_path: Path):
    glyphs = parse_bdf(input_path)
    codepoints = sorted(glyphs)

    # ufont.py 的 BMF v3 索引表每个 Unicode 编码占 2 字节。
    if len(codepoints) > 0xFFFF:
        raise ValueError(
            f"字形数量 {len(codepoints)} 超过 BMF v3 2 字节索引上限"
        )

    start_bitmap = 16 + len(codepoints) * 2
    if start_bitmap > 0xFFFFFF:
        raise ValueError("位图起始偏移超过 BMF v3 的 3 字节范围")

    # BMF v3 固定 16 字节文件头。
    header = bytearray(16)
    header[0:2] = b"BM"
    header[2] = 3                 # BMF 版本
    header[3] = 0                 # Unicode 映射模式
    header[4:7] = start_bitmap.to_bytes(3, "big")
    header[7] = FONT_WIDTH       # 字号
    header[8] = BITMAP_SIZE      # 每个字形 24 字节

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("wb") as output:
        output.write(header)

        # Unicode 索引表必须按编码升序，每项 2 字节大端序。
        for codepoint in codepoints:
            output.write(codepoint.to_bytes(2, "big"))

        # 位图顺序必须与索引表完全一致。
        for codepoint in codepoints:
            output.write(make_glyph_bitmap(glyphs[codepoint]))

    expected_size = 16 + len(codepoints) * 2 + len(codepoints) * BITMAP_SIZE
    actual_size = output_path.stat().st_size
    if actual_size != expected_size:
        raise RuntimeError(
            f"文件大小校验失败：期望 {expected_size}，实际 {actual_size}"
        )

    print(f"转换完成：{output_path}")
    print(f"有效 BMP 字符数：{len(codepoints)}")
    print(f"Unicode 范围：U+{codepoints[0]:04X} - U+{codepoints[-1]:04X}")
    print(f"索引表起始：16")
    print(f"位图起始：{start_bitmap}")
    print(f"单字位图：{FONT_WIDTH}x{FONT_HEIGHT} / {BITMAP_SIZE} bytes")
    print(f"输出文件大小：{actual_size} bytes")
    print("检查：文件头、索引表长度、位图长度均通过")

    # 输出关键字符的存在性，便于 Actions 日志核对。
    for char in ("一", "中", "文", "国", "龙", "测", "试"):
        status = "存在" if ord(char) in glyphs else "缺失"
        print(f"字符检查：{char} U+{ord(char):04X}：{status}")


def main():
    parser = argparse.ArgumentParser(
        description="Fusion Pixel BDF 转换为 RP2040 ufont.py BMF v3"
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="fusion-pixel--fusion-pixel-12px-monospaced-zh_hans.bdf",
        help="输入 BDF 文件路径",
    )
    parser.add_argument(
        "output",
        nargs="?",
        default="FusionPixel_12.bmf",
        help="输出 BMF 文件路径",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    output_path = Path(args.output)

    if not input_path.is_file():
        print(f"找不到输入文件：{input_path}", file=sys.stderr)
        return 2

    try:
        convert(input_path, output_path)
    except Exception as error:
        print(f"转换失败：{error}", file=sys.stderr)
        raise

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
