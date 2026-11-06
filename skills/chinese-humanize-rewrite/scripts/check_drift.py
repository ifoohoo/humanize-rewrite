#!/usr/bin/env python3
"""Drift hints and exact machine-literal identities; never a semantic verdict."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


def fenced_code(text):
    blocks, marker, body, language = [], None, [], ""
    for line in text.splitlines(keepends=True):
        if marker is None:
            match = re.match(r"^ {0,3}(`{3,}|~{3,})([^\n]*)\n?$", line)
            if match:
                marker, language = match.group(1), match.group(2).strip()
                body = []
        elif re.fullmatch(r" {0,3}" + re.escape(marker[0]) + "{" + str(len(marker)) + r",}\s*", line):
            blocks.append(language + "\n" + "".join(body))
            marker = None
        else:
            body.append(line)
    if marker is not None:
        blocks.append("UNCLOSED:" + language + "\n" + "".join(body))
    return Counter(blocks)


def image_targets(text):
    # Markdown inline/reference images plus HTML img src; labels/captions remain editable.
    references = {m.group(1).strip().casefold(): m.group(2).strip("<>") for m in re.finditer(
        r'^ {0,3}\[([^\]]+)\]:\s*(<[^>]+>|\S+)', text, re.M)}
    images = []
    for match in re.finditer(r'!\[[^\]]*\]\(\s*(<[^>]+>|[^\s)]+)(?:\s+[^)]*)?\)', text):
        images.append(match.group(1).strip("<>"))
    for match in re.finditer(r'!\[([^\]]*)\](?:\[([^\]]*)\])?(?![\[(])', text):
        label = (match.group(2) or match.group(1)).casefold()
        if label in references:
            images.append(references[label])
    images += [m.group(2) for m in re.finditer(r'<img\b[^>]*\bsrc\s*=\s*([\'"])(.*?)\1', text, re.I)]
    return Counter(images)


def literal_occurrences(text, literal):
    left = r"(?<![A-Za-z0-9_.-])" if literal[0] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-" else ""
    right = r"(?![A-Za-z0-9_.-])" if literal[-1] in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-" else ""
    return len(re.findall(left + re.escape(literal) + right, text))


def literal_inventory(text, explicit=()):
    return {
        "fenced_code": fenced_code(text),
        "image_targets": image_targets(text),
        "explicit_machine_literals": Counter({s: literal_occurrences(text, s) for s in set(explicit) if literal_occurrences(text, s)}),
    }


def split_cells(line):
    return [cell.strip() for cell in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def table_inventory(text):
    """GFM pipe tables: header identity and row widths, not prose cell values."""
    lines = text.splitlines()
    tables = []
    i = 0
    while i + 1 < len(lines):
        header, separator = lines[i], lines[i + 1]
        cells = split_cells(separator)
        if '|' in header and '|' in separator and cells and all(re.fullmatch(r':?-{3,}:?', c) for c in cells):
            rows = [len(split_cells(header))]
            i += 2
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                rows.append(len(split_cells(lines[i])))
                i += 1
            tables.append({"headers": split_cells(header), "row_widths": rows})
        else:
            i += 1
    return tables


def delta(before, after):
    return {"missing": dict(before - after), "added": dict(after - before)}


def compare(source, rewritten):
    before, after = literal_inventory(source), literal_inventory(rewritten)
    numbers = lambda s: Counter(re.sub(r'\s+', '', m.group()) for m in re.finditer(r'\d+(?:[.,]\d+)*(?:\s*(?:%|％|CFP|个月|万元|元))?', s))
    terms = lambda s: Counter(re.findall(r'(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9_.-]*', s))
    citations = lambda s: Counter(re.findall(r'(?<!!)\[[^\]]*\]\(([^)]+)\)', s))
    return {
        "kind": "review_hints_not_semantic_approval",
        "numbers": delta(numbers(source), numbers(rewritten)),
        "identifiers_and_terms": delta(terms(source), terms(rewritten)),
        "fenced_code": delta(before["fenced_code"], after["fenced_code"]),
        "images": delta(before["image_targets"], after["image_targets"]),
        "reference_targets": delta(citations(source), citations(rewritten)),
        "tables_before": table_inventory(source), "tables_after": table_inventory(rewritten),
        "headings_before": re.findall(r'^#{1,6}\s+(.+)$', source, re.M),
        "headings_after": re.findall(r'^#{1,6}\s+(.+)$', rewritten, re.M),
        "interpretation": "标题可以改写、合并与重排；表格可重组。数量相等不能证明身份相同，身份相同也不能证明条件、例外或归属正确。逐项返回原文和用户修正核对。",
        "scope": "抽取常见Markdown代码块、链接、图片与管道表格及HTML图片；复杂HTML、嵌套括号路径、图内文字等需主调用模型检查。",
    }


def main():
    ap = argparse.ArgumentParser(description="列出身份/字段/标题变化线索，不签发语义通过")
    ap.add_argument("origin", type=Path)
    ap.add_argument("rewritten", type=Path)
    args = ap.parse_args()
    try:
        result = compare(args.origin.read_text(encoding="utf-8"), args.rewritten.read_text(encoding="utf-8"))
    except OSError as exc:
        print(json.dumps({"error_type": type(exc).__name__}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
