#!/usr/bin/env python3
"""Tables from a PDF into Excel and CSV, with nothing but Python's standard library (3.10+).

    pdftables.py list FILE.pdf                       the tables found, with their first rows
    pdftables.py extract FILE.pdf -o OUT.xlsx        one sheet per table, and a Check sheet
    pdftables.py show FILE.pdf --page 3              the lines of a page with the place of each piece of text
    pdftables.py build TABLE.csv -o OUT.xlsx         the same workbook from a table that was read by eye

Columns are found from the empty space between them, so a table needs no drawn lines. There is no OCR.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves the script's folder out
import pdftext  # noqa: E402

YEAR = re.compile(r"(19|20)\d\d")
SPACE = 0.62  # text further apart than this, times the font size, is not one phrase
UNKNOWN = pdftext.UNKNOWN


class Word(NamedTuple):
    x0: float
    x1: float
    y: float
    size: float
    text: str


class Line:
    """Words on one line of the page."""

    def __init__(self, words: list[Word]):
        self.words = sorted(words)
        self.y = statistics.median(w.y for w in words)
        self.size = statistics.median(w.size for w in words)
        self.runs: list[tuple[float, float]] = []  # phrases: words with ordinary spaces between them
        for w in self.words:
            if self.runs and w.x0 - self.runs[-1][1] <= SPACE * self.size:
                self.runs[-1] = (self.runs[-1][0], max(self.runs[-1][1], w.x1))
            else:
                self.runs.append((w.x0, w.x1))


class Table:
    def __init__(self, page: int, rows: list[list[str]], cuts: list[float], top: float, bottom: float):
        self.pages = [page]
        self.rows = rows
        self.cuts = cuts
        self.top, self.bottom = top, bottom
        self.notes: list[str] = []


# Finding the tables

def lines_of(words: list) -> list[Line]:
    groups: list[list[Word]] = []
    for w in sorted((Word(*w) for w in words if w[4].strip()), key=lambda w: (w.y, w.x0)):
        if groups and w.y - groups[-1][0].y <= 0.35 * min(w.size, groups[-1][0].size):
            groups[-1].append(w)
        else:
            groups.append([w])
    return [Line(g) for g in groups]


def find_cuts(lines: list[Line]) -> list[float]:
    """The x of each column border."""
    cuts = borders(lines)
    # A heading over two columns, in the first lines of a table with numbers, must not hide their border.
    for k in (1, 2):
        rest = lines[k:]
        if len(rest) < 4 or any(is_number(w.text) for ln in lines[:k] for w in ln.words):
            break
        more = borders(rest)
        if len(more) > len(cuts) and sum(len(ln.runs) == len(more) + 1 for ln in rest) >= 0.5 * len(rest):
            cuts = more
    return cuts


def clearest(edges: list[tuple[float, int]], a: float, b: float) -> float:
    """The middle of the widest part of a gap that the fewest lines cross: a heading can reach into it."""
    depth, at, parts = sum(step for x, step in edges if x <= a), a, []
    for x, step in [e for e in edges if a < e[0] < b] + [(b, 0)]:
        if x > at:
            parts.append((depth, at - x, at))
        depth, at = depth + step, x
    _, width, left = min(parts)
    return left - width / 2


def between(line: Line, a: float, b: float) -> list[Word]:
    return [w for w in line.words if a <= (w.x0 + w.x1) / 2 < b]


def split_numbers(lines: list[Line], cuts: list[float]) -> list[float]:
    """Two columns of numbers can stand one space apart, as in "58 21.2" over "48 44.5"."""
    def number(w: Word) -> bool:
        return is_number(w.text) or w.text in (".", "-", "–", "NA", "n/a")

    more = []
    for a, b in zip([float("-inf"), *cuts], [*cuts, float("inf")]):
        rows = [r for r in (between(ln, a, b) for ln in lines) if r and is_number(r[-1].text)]
        if len(rows) < 4:
            continue
        for x in {(p.x1 + q.x0) / 2 for p, q in zip(rows[-1], rows[-1][1:])}:
            pairs = []
            for r in rows:
                left, right = [w for w in r if w.x1 <= x], [w for w in r if w.x0 >= x]
                if len(left) + len(right) < len(r):
                    break
                if left and right:
                    pairs.append((left[-1], right[0], " ".join(w.text for w in r)))
            else:
                texts = [(p.text, q.text) for p, q, _ in pairs]
                good = sum(number(p) and number(q) for p, q, _ in pairs)
                one = sum(not any(is_text(t, d) for d in ".,") for _, _, t in pairs)  # "48 210" is one number
                code = any(re.match(r"0\d", p) for p, _ in texts) or all(len(set(map(len, t))) == 1 and len(t[0]) > 2 for t in zip(*texts))
                if len(pairs) >= 0.8 * len(rows) and good >= 0.8 * len(pairs) and one < 0.5 * len(pairs) and not code:
                    more.append(x)
    return sorted([*cuts, *more])


def split_aligned(lines: list[Line], cuts: list[float]) -> list[float]:
    """Excel prints numbers at the right of their column, almost against the left-aligned text of the next one."""
    more: list[float] = []
    spaces = [q.x0 - p.x1 for ln in lines for p, q in zip(ln.words, ln.words[1:]) if 0 < q.x0 - p.x1 < SPACE * ln.size]
    space = statistics.quantiles(spaces, n=4)[0] if len(spaces) > 1 else 0
    for a, b in zip([float("-inf"), *cuts], [*cuts, float("inf")]):
        rows = [r for r in (between(ln, a, b) for ln in lines) if len(r) > 1]
        for sample in rows[::max(1, len(rows) // 5)]:
            for left, right in zip(sample, sample[1:]):
                pairs = [(p, q) for r in rows for p, q in zip(r, r[1:]) if abs(p.x1 - left.x1) < 0.7 and abs(q.x0 - right.x0) < 0.7]
                x = (left.x1 + right.x0) / 2
                if len(pairs) < max(4, 0.7 * len(rows)) or any(abs(x - m) <= 1 for m in more):
                    continue
                begins = [p.x0 for p, _ in pairs]
                unit = len({q.text for _, q in pairs}) == 1  # "450.00 EUR"
                far = right.x0 - left.x1 > 1.3 * space or all(re.search(r"[.,]\d\d\)?$", p.text) for p, _ in pairs)
                wide = far and not unit and all(is_number(p.text) and not is_number(q.text) for p, q in pairs)
                if max(begins) - min(begins) > 2 or wide:
                    if sum(w.x0 < x - 1 and w.x1 > x + 1 for ln in lines for w in ln.words) <= 0.1 * len(lines):
                        more.append(x)
    return sorted([*cuts, *more])


def is_text(s: str, decimal: str) -> bool:
    return to_number(s, decimal) is None


def header_cells(line: Line, table: list[Line], cuts: list[float]) -> list[str] | None:
    """The words of a header that has only one space between its columns, if they stand over the columns."""
    words, n = line.words, len(cuts) + 1
    if n < 3 or len(words) < n - 1 or any(is_number(w.text) and not YEAR.fullmatch(w.text) for w in words):
        return None
    sides = list(zip([float("-inf"), *cuts], [*cuts, float("inf")]))
    if len(words) in (n, n - 1):
        groups = [[]] * (n - len(words)) + [[w] for w in words]
    else:
        groups = [between(line, a, b) for a, b in sides]
    if sum(map(bool, groups)) < n - 1:
        return None
    close = 0
    for g, (a, b) in zip(groups, sides):
        column = [w for ln in table for w in between(ln, a, b)]
        if g and column:
            left, right = min(w.x0 for w in column), max(w.x1 for w in column)
            near = min(abs(g[0].x0 - left), abs(g[-1].x1 - right), abs(g[0].x0 + g[-1].x1 - left - right) / 2)
            close += near < 0.4 * line.size
    return [" ".join(w.text for w in g) for g in groups] if close >= 0.75 * sum(map(bool, groups)) else None


def borders(lines: list[Line]) -> list[float]:
    """Places that almost no line writes over, with text on both sides."""
    spare = len(lines) // 10  # a heading over two columns may cross a border
    edges = sorted([(a, 1) for ln in lines for a, _ in ln.runs] + [(b, -1) for ln in lines for _, b in ln.runs])
    gaps, depth, since = [], 0, None
    for x, step in edges:
        before = depth
        depth += step
        if before > spare >= depth:
            since = x
        elif depth > spare >= before and since is not None:
            if x - since > 0.5:
                gaps.append((since, x))
            since = None
    cuts = []
    for a, b in gaps:
        x = clearest(edges, a, b)
        both = sum(1 for ln in lines if any(r[1] <= x for r in ln.runs) and any(r[0] >= x for r in ln.runs))
        if both >= max(2, 0.12 * len(lines)):
            cuts.append(x)
    # A border has to give each column its own text in more than one line.
    kept: list[float] = []
    for x in cuts:
        left = kept[-1] if kept else float("-inf")
        if sum(1 for ln in lines if any(left <= (w.x0 + w.x1) / 2 < x for w in ln.words)) >= 2:
            kept.append(x)
    while kept and sum(1 for ln in lines if any((w.x0 + w.x1) / 2 >= kept[-1] for w in ln.words)) < 2:
        kept.pop()
    return kept


def cells_of(line: Line, cuts: list[float]) -> list[str]:
    cells: list[list[list[Word]]] = [[] for _ in range(len(cuts) + 1)]
    for a, b in line.runs:
        inside = [w for w in line.words if a <= w.x0 and w.x1 <= b + 0.01]
        crossed = [c for c in cuts if a < c < b]
        # Two cells can stand so close that they look like one phrase: cut there if a space is at the border.
        parts, part = [], []
        for w in inside:
            if part and any(part[-1].x1 <= c + 1 and w.x0 >= c - 1 for c in crossed):
                parts.append(part)
                part = []
            part.append(w)
        for p in [*parts, part]:
            if p:
                middle = (p[0].x0 + p[0].x1) / 2 if any(p[0].x0 < c < p[-1].x1 for c in cuts) else (p[0].x0 + p[-1].x1) / 2
                cells[sum(1 for c in cuts if c <= middle)].append(p)
    # Excel puts headings at the left of columns whose numbers stand at the right: two can land in one cell, beside an empty one.
    if not any(is_number(w.text) for w in line.words):
        if len(parts := [p for c in cells for p in c]) == len(cells):
            cells = [[p] for p in parts]
        for c in range(len(cuts)):
            if len(cells[c]) > 1 and not cells[c + 1]:
                cells[c + 1].append(cells[c].pop())
            elif len(cells[c + 1]) > 1 and not cells[c]:
                cells[c].append(cells[c + 1].pop(0))
    return [" ".join(w.text for p in c for w in p) for c in cells]


def blocks_of(lines: list[Line]) -> list[list[Line]]:
    """Runs of lines that could be a table: most have two or more pieces of text."""
    blocks: list[list[Line]] = []
    now: list[Line] = []
    single = 0
    for ln in lines:
        gap = ln.y - now[-1].y if now else 0
        steps = [b.y - a.y for a, b in zip(now, now[1:])] if len(now) > 2 else [0]
        if now and gap > max(3.2 * ln.size, 2.2 * statistics.median(steps), 1.4 * max(steps)):
            blocks.append(now)
            now, single = [], 0
        if len(ln.runs) > 1:
            now.append(ln)
            single = 0
        elif now:
            cells = next((b.runs for b in reversed(now) if len(b.runs) > 1), [])
            wide = sum(a < ln.runs[0][1] and b > ln.runs[0][0] for a, b in cells) > 1
            single += 1 if wide else 0.2  # a line that stays inside one column is more likely a cell than a sentence
            now.append(ln)
            if single > 3:
                blocks.append(now)
                now, single = [], 0
    if now:
        blocks.append(now)
    out = []
    for b in blocks:
        end = max((i for i, ln in enumerate(b) if len(ln.runs) > 1), default=-1) + 1
        # The last lines of a wrapped cell belong to the table.
        left = min((ln.runs[0][0] for ln in b[:end]), default=0)
        while 2 < end < len(b) and b[end].y - b[end - 1].y <= 1.4 * b[end].size and b[end].runs[0][0] >= left - 1 and not crosses(b[end], b[:end]):
            end += 1
        b = b[:end]
        out.extend(split_block(b))
    return out


def crosses(line: Line, table: list[Line]) -> bool:
    return any(a + 1 < c < b - 1 for a, b in line.runs for c in find_cuts(table))


def split_block(lines: list[Line]) -> list[list[Line]]:
    """Two tables with a title between them become two blocks."""
    for i, ln in enumerate(lines):
        if len(ln.runs) == 1 and i >= 3 and len(lines) - i > 3 and lines[i + 1].y - ln.y > 0.95 * ln.size:
            above, below = lines[:i], lines[i + 1:]
            apart = ln.y - above[-1].y > 1.15 * max(b.y - a.y for a, b in zip(above, above[1:]))
            if not apart and not crosses(ln, above):
                continue
            a, b = find_cuts(above), find_cuts(below)
            few, many = sorted((a, b), key=len)
            row = cells_of(below[0], b)
            header = len(row) > 2 and all(row[1:]) and not any(map(like_number, row)) and any(like_number(x) for x in cells_of(below[1], b))
            if few and (header or any(min(abs(x - y) for y in many) > 25 for x in few)):
                return [above, *split_block(below)]
    return [lines]


NUMBER = re.compile(r"""^(?P<open>\()?\s*(?P<sign>[-+−–])?\s*(?P<pre>[$€£¥₹]|(?:USD|EUR|GBP|RON|LEI|CHF|US\$)(?=[\s\d.-]))?\s*(?P<sign2>[-+−–])?\s*
    (?P<num>\d{1,3}(?:[ \u00a0\u202f'’.,]\d{2,3})*(?:[.,]\d+)?|\d+(?:[.,]\d+)?|[.,]\d+)\s*
    (?P<post>%|[$€£¥₹]|(?:USD|EUR|GBP|RON|LEI|CHF|KČ|ZŁ|KR))?\s*(?P<minus>[-−–]|CR|DR)?\s*(?P<close>\))?$""", re.X | re.I)


def is_number(s: str) -> bool:
    return bool(NUMBER.match(s.strip()))


DATE = re.compile(r"^\d{1,4}([./-])\d{1,2}\1\d{1,4}$|^\d{1,2}[ -][^\W\d]{3,9}\.?[ -]\d{2,4}$")


def like_number(s: str) -> bool:
    return is_number(s) or bool(DATE.match(s))


def joined(rows: list[list[str]]) -> list[str]:
    return [" ".join(x for x in cells if x) for cells in zip(*rows)]


def join_lines(lines: list[Line], cuts: list[float]) -> list[list[str]]:
    """The rows of the table. Cells written on several lines become one cell."""
    grid = [cells_of(ln, cuts) for ln in lines]
    if len(grid) < 2:
        return grid
    size = statistics.median(ln.size for ln in lines)
    gaps = [b.y - a.y for a, b in zip(lines, lines[1:])]
    width = range(len(cuts) + 1)
    numeric = [any(r[c] for r in grid) and sum(like_number(r[c]) for r in grid) >= 0.6 * sum(bool(r[c]) for r in grid[1:]) > 0 for c in width]

    # Rows with space around them: every line closer than a line of text belongs to the same row.
    if max(gaps) > 1.04 * min(gaps):
        for limit in sorted({round(g, 1) for g in gaps if g <= 1.5 * size}, reverse=True):
            groups = [[0]]
            for i, g in enumerate(gaps):
                if g <= limit + 0.1:
                    groups[-1].append(i + 1)
                else:
                    groups.append([i + 1])
            between = [g for g in gaps if g > limit + 0.1]
            clash = any(sum(like_number(grid[i][c]) for i in g) > 1 for g in groups for c in width if numeric[c])
            alone = any(sum(all(grid[i]) for i in g) > 1 for g in groups)
            if len(groups) >= 2 and between and min(between) > 1.04 * limit and not clash and not alone:
                return [joined([grid[i] for i in g]) for g in groups]

    # Single-spaced rows: a line goes on from the one above when it has no number and its words had no room there.
    def cell(i: int, c: int) -> list[Word]:
        a, b = ([float("-inf")] + cuts)[c], (cuts + [float("inf")])[c]
        texts = grid[i][c].split()  # a heading can stand over one column and belong to the next
        return [w for w in lines[i].words if a <= (w.x0 + w.x1) / 2 < b and w.text in texts]

    right = [max((w.x1 for i in range(len(lines)) for w in cell(i, c)), default=0) for c in width]
    rows: list[list[str]] = []
    last: list[list[Word]] = []  # the last line of each cell of the current row
    for i, r in enumerate(grid):
        filled = [c for c in width if r[c]]
        goes_on = bool(rows) and gaps[i - 1] <= 1.45 * size and len(filled) <= len(grid[0]) - 1
        if goes_on and gaps[i - 1] > 0.95 * size:  # closer than this, two lines cannot be two rows
            header = len(rows) == 1 and any(numeric[c] and not like_number(r[c]) for c in filled)
            goes_on = all(rows[-1][c] for c in filled) and (header or (
                not any(numeric[c] or like_number(r[c]) for c in filled) and (any(numeric) or not r[0])
                and all(last[c] and last[c][-1].x1 + 0.2 * size + cell(i, c)[0].x1 - cell(i, c)[0].x0 > right[c] - 0.5 for c in filled)))
        if goes_on:
            rows[-1] = joined([rows[-1], r])
            last = [cell(i, c) or last[c] for c in width]
        else:
            rows.append(list(r))
            last = [cell(i, c) for c in width]
    return rows


def is_prose(lines: list[Line], grid: list[list[str]], cuts: list[float]) -> bool:
    """Columns of running text, not a table."""
    cells = [x for r in grid for x in r if x]
    if sum(map(is_number, cells)) >= 0.12 * len(cells):
        return False
    lefts = [min(w.x0 for ln in lines for w in ln.words), *cuts]
    rights = [*cuts, max(w.x1 for ln in lines for w in ln.words)]
    for c, (a, b) in enumerate(zip(lefts, rights)):
        long = [len(r[c]) for r in grid if r[c]]
        full = [sum(w.x1 - w.x0 for w in ln.words if a <= (w.x0 + w.x1) / 2 < b) / (b - a) for ln in lines
                if any(a <= (w.x0 + w.x1) / 2 < b for w in ln.words)]
        if not long or statistics.median(long) < 22 or statistics.median(full) < 0.6:
            return False
    return True


def fits(lines: list[Line], cuts: list[float]) -> bool:
    crossed = sum(1 for ln in lines if any(w.x0 + 1 < c < w.x1 - 1 for w in ln.words for c in cuts))
    return crossed <= len(lines) // 10 and any(len(ln.runs) > 1 for ln in lines)


def is_table(rows: list[list[str]]) -> bool:
    """Lists, contents pages, equations and the axes of a chart also stand in columns."""
    cells = [x for r in rows for x in r if x]
    size = len(rows) * len(rows[0])
    if len(rows) < 2 or sum(sum(map(bool, r)) > 1 for r in rows) < max(2, 0.4 * len(rows)) or len(cells) < 0.4 * size:
        return False
    if len(rows) < 5 and len(cells) < 0.9 * size and sum(map(like_number, cells)) < 0.25 * len(cells):
        return False
    if sum(bool(re.search(r"(\. ?){5}", " ".join(r))) for r in rows) >= 0.5 * len(rows):
        return False
    first = [r[0] for r in rows if r[0]]
    return len(rows[0]) > 2 or sum(bool(re.fullmatch(r"\W+|\(?\w{1,3}[.)]", x)) for x in first) < 0.8 * len(first)


def tables_on(page: int, words: list, forced: list[float] | None = None, before: Table | None = None) -> list[Table]:
    """`before` is the table at the end of the page before: its columns may go on here."""
    lines = lines_of(words)
    out: list[Table] = []
    if forced:
        return [Table(page, join_lines(lines, forced), forced, lines[0].y, lines[-1].y)]
    top = lines[0].y + 0.25 * (lines[-1].y - lines[0].y)
    for block in blocks_of(lines):
        cuts = split_numbers(block, split_aligned(block, find_cuts(block)))
        if before and not out and block[0].y <= top and len(before.cuts) >= len(cuts) and fits(block, before.cuts):
            # A header printed again on this page says nothing about the line below it.
            head = next((k for k in range(1, min(6, len(block))) if joined([cells_of(ln, before.cuts) for ln in block[:k]]) == before.rows[0]), 0)
            rows = join_lines(block[head:], before.cuts)
            if head or any(map(like_number, rows[0])) or split_row(before.rows, rows[0]):
                out.append(Table(page, [list(before.rows[0])] * min(head, 1) + rows, before.cuts, block[0].y, block[-1].y))
                continue
        if not cuts or len(block) < 3 or is_prose(block, [cells_of(ln, cuts) for ln in block], cuts):
            continue
        header = None
        while len(block) > 3 and len(block[0].runs) == 1 and crosses(block[0], block[1:]):
            header = header_cells(block[0], block[1:], cuts)
            block = block[1:]
            if header:
                break
        rows = join_lines(block, cuts)
        while not header and rows and sum(map(bool, rows[0])) == 1 and len(rows) > 3 and len(cuts) > 1 and rows[0][0]:
            rows.pop(0)  # a title line above the header
        if not header and rows and any(map(is_number, rows[0])):
            above = [ln for ln in lines if 0 < block[0].y - ln.y <= 2.4 * ln.size]
            header = header_cells(above[-1], block, cuts) if above else None
        if header:
            rows.insert(0, header)
        if rows and is_table(rows):
            out.append(Table(page, rows, cuts, block[0].y - (1.5 * block[0].size if header else 0), block[-1].y))
    return out


def same_columns(a: Table, b: Table) -> bool:
    return len(a.cuts) == len(b.cuts) and all(abs(x - y) < 25 for x, y in zip(a.cuts, b.cuts))


def split_row(rows: list[list[str]], r: list[str]) -> bool:
    """The first row of a page is the rest of the last row of the page before: no numbers, only text for cells that had text."""
    numeric = [sum(map(like_number, col)) * 2 > len(col) for col in zip(*rows)]
    filled = [c for c, x in enumerate(r) if x]
    return any(numeric) and bool(filled) and (not r[0] or sum(numeric) > 1) and all(rows[-1][c] and not numeric[c] and not like_number(r[c]) for c in filled)


def join_pages(tables: list[Table], heights: dict[int, tuple[float, float]]) -> list[Table]:
    """A table that goes on at the top of the next page becomes one table."""
    out: list[Table] = []
    for t in tables:
        last = out[-1] if out else None
        page = t.pages[0]
        if last and page == last.pages[-1] + 1 and same_columns(last, t):
            header = [x.casefold() for x in t.rows[0]] == [x.casefold() for x in last.rows[0]]
            low, high = heights[page - 1]
            first = t.top <= heights[page][0] + 0.25 * (heights[page][1] - heights[page][0]) and last.bottom >= low + 0.6 * (high - low)
            if header or (first and (any(map(like_number, t.rows[0])) or split_row(last.rows, t.rows[0]))):
                more = t.rows[1:] if header else t.rows
                if more and split_row(last.rows, more[0]):
                    last.rows[-1] = joined([last.rows[-1], more.pop(0)])
                last.rows += more
                last.pages.append(page)
                last.cuts, last.bottom = t.cuts, t.bottom
                continue
        out.append(t)
    return out


def find_tables(data: bytes, pages: set[int] | None = None, forced: dict[int, list[float]] | None = None, join: bool = True) -> tuple[list[Table], dict]:
    info = pdftext.info(data)
    found, heights, loose = [], {}, 0
    before = None
    for n, words in enumerate(pdftext.words(data), 1):
        if (pages and n not in pages) or not words:
            continue
        ys = [w[2] for w in words]
        heights[n] = (min(ys), max(ys))
        here = tables_on(n, words, (forced or {}).get(n), before if join and before and before.pages[-1] == n - 1 else None)
        before = here[-1] if here else None
        loose += sum(1 for w in words if is_number(w[4]) and not any(t.top - 1 <= w[2] <= t.bottom + 1 for t in here))
        found += here
    tables = [t for t in (join_pages(found, heights) if join else found) if len(t.rows) > 1 or t.pages[0] in (forced or {})]
    scans = [p for p in info["image_only_pages"] if not pages or p in pages]
    pictures = [p for p in info["large_image_pages"] if not pages or p in pages]
    return tables, {"pages": info["pages"], "scanned_pages": scans, "pages_with_a_large_picture": pictures, "numbers_outside_tables": loose}


# Numbers

def marks(values: list[str]) -> Counter:
    """Which sign shows decimals: votes from values that can be read in one way only."""
    votes: Counter = Counter()
    for v in values:
        m = NUMBER.match(v.strip())
        if not m:
            continue
        num = m["num"]
        dots, commas = num.count("."), num.count(",")
        if dots and commas:
            votes["." if num.rfind(".") > num.rfind(",") else ","] += 1
        elif dots > 1 or commas > 1:
            votes["," if dots > 1 else "."] += 1
        elif dots + commas == 1:
            mark = "." if dots else ","
            head, tail = num.split(mark)
            if len(tail) != 3 or len(head) > 3 or head in ("", "0") or re.search(r"[\s'’]", head):
                votes[mark] += 1
    return votes


def to_number(s: str, decimal: str | None) -> tuple[str, str] | None:
    """('1234.50', '#,##0.00') for a number, None for text. Raises ValueError if it can be read in two ways."""
    m = NUMBER.match(s.strip())
    if not m or bool(m["open"]) != bool(m["close"]):
        return None
    num = re.sub(r"[\s\u00a0\u202f'’]", "", m["num"])
    grouped = num != m["num"]
    digits = re.sub(r"\D", "", num)
    if len(digits) > 15 or re.match(r"0\d", num):
        return None  # an account number or a code: Excel would drop its zeros or its last digits
    if grouped and not re.fullmatch(r"\d{1,3}(?:[ \u00a0\u202f'’]\d{3})+(?:[.,]\d+)?", m["num"]):
        return None  # "12 34 567" is a phone number or a code
    for mark, other in ((".", ","), (",", ".")):
        if num.count(mark) == 1 and other not in num and len(num.split(mark)[1]) == 3 and 0 < len(num.split(mark)[0]) <= 3 and num[0] != "0" and not decimal and not grouped:
            if mark == ".":
                raise ValueError(s)
            decimal = "."
    if decimal is None:
        votes = marks([s])
        decimal = votes.most_common(1)[0][0] if votes else "."
    thousands = "," if decimal == "." else "."
    whole, _, part = num.partition(decimal)
    if thousands in part or (thousands in whole and not re.fullmatch(r"\d{1,3}(?:%s\d{2,3})*%s\d{3}" % ((re.escape(thousands),) * 2), whole)):
        return None  # 12.05.2026, 192.168.1.1
    grouped = grouped or thousands in whole
    value = Decimal(f"{whole.replace(thousands, '') or '0'}.{part or '0'}")
    negative = bool(m["open"]) + bool(m["sign"] in tuple("-−–")) + bool(m["sign2"] in tuple("-−–")) + bool(m["minus"] and m["minus"] in "-−–")
    if m["minus"] and m["minus"].upper() in ("CR", "DR"):
        return None  # which of them is negative depends on the document
    if negative > 1:
        return None
    if negative:
        value = -value
    shape = ("#,##0" if grouped else "0") + ("." + "0" * len(part) if part else "")
    if m["post"] == "%":
        return format((value / 100).normalize(), "f"), shape + "%"
    if m["pre"]:
        shape = f'"{m["pre"]}{" " if len(m["pre"]) > 1 else ""}"{shape}'
    elif m["post"]:
        shape = f'{shape}" {m["post"]}"'
    return format(value.normalize(), "f") if value else "0", shape


def two_values(rows: list[list[str]]) -> list[tuple[int, int, str]]:
    """(row, column, text) of cells with two numbers, or with a heading and the first number below it."""
    out = []
    for c, column in enumerate(zip(*rows)):
        numeric = sum(map(is_number, column)) >= 0.5 * sum(map(bool, column)) > 0
        for i, x in enumerate(column):
            parts = x.split()
            if len(parts) < 2 or like_number(x) or not re.search(r"\d[.,]\d", x):
                continue
            if all(map(is_number, parts)) or (i == 0 and numeric and re.search(r"\d[.,]\d\d$", x)):
                out.append((i + 1, c + 1, x))
    return out


def typed(tables: list[Table]) -> list[list[list]]:
    """Every cell as text or as (number, format). What can be read in two ways stays text and is noted."""
    everywhere = marks([x for t in tables for r in t.rows for x in r])
    result = []
    for t in tables:
        header = not any(is_number(x) and not YEAR.fullmatch(x) for x in t.rows[0])
        in_table = marks([x for r in t.rows for x in r])
        unclear: list[str] = []
        columns = []
        for c in range(len(t.rows[0])):
            column = [r[c] for r in t.rows]
            votes = marks(column)
            if len(votes) > 1 and min(votes.values()) > 0.2 * sum(votes.values()):
                t.notes.append(f"column {c + 1} mixes decimal points and decimal commas, so its unclear numbers stay text")
                decimal = None
            else:
                decimal = next((v.most_common(1)[0][0] for v in (votes, in_table, everywhere) if v), None)
            cells = []
            for i, x in enumerate(column):
                try:
                    cells.append(x if i == 0 and header else to_number(x, decimal) or x)
                except ValueError:
                    unclear.append(x)
                    cells.append(x)
            columns.append(cells)
        if unclear:
            t.notes.append(f"{len(unclear)} numbers such as {unclear[0]} could be thousands or decimals and stay text: pass --decimal . or --decimal ,")
        if two := two_values(t.rows):
            t.notes.append(f"{len(two)} cells hold two values and stay text, such as \"{two[0][2]}\" in row {two[0][0]}, column {two[0][1]}: "
                           "pass the column borders with --columns")
        bad = sum(x.count(UNKNOWN) for r in t.rows for x in r)
        if bad:
            t.notes.append(f"{bad} characters have no meaning in the PDF and show as {UNKNOWN}")
        result.append([list(r) for r in zip(*columns)])
    return result


TOTAL = re.compile(r"^\W*(?:grand\s+|sub[\s-]*|net\s+)?(?:totals?|sum|suma|summe|gesamt|insgesamt|somme|totale)\b", re.I)


def check_totals(rows: list[list]) -> list[str]:
    """For each row that calls itself a total: does it equal the rows above it?"""
    out = []
    first = int(not any(isinstance(x, tuple) for x in rows[0]))
    start, subs = first, []
    for i, r in enumerate(rows):
        label = next((x for x in r if isinstance(x, str) and x), "")
        if i == 0 or not TOTAL.match(label):
            continue
        for c, cell in enumerate(r):
            if not isinstance(cell, tuple) or cell[1].endswith("%"):
                continue
            total = Decimal(cell[0])
            own = [Decimal(x[c][0]) for x in rows[start:i] if isinstance(x[c], tuple)]
            whole = [Decimal(x[c][0]) for k, x in enumerate(rows[first:i], first) if isinstance(x[c], tuple) and k not in subs]
            name = rows[0][c] if isinstance(rows[0][c], str) and rows[0][c] else f"column {c + 1}"
            tries = [sum(v) for v in (own, whole) if len(v) > 1]
            if not tries:
                continue
            if total in tries:
                out.append(f"ok: row {i + 1}, {name}: the rows above add up to {total:f}")
            else:
                near = min(tries, key=lambda v: abs(v - total))
                out.append(f"DIFFERS: row {i + 1}, {name}: the total says {total:f}, the rows above add up to {near:f}")
        start = i + 1
        subs.append(i)
    return out


# Writing

def column_name(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def clean(s: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", s)


def write_xlsx(path: Path, sheets: list[tuple[str, list[list]]]) -> None:
    """Text goes in as text, also when it begins with "=", so nothing from the PDF can run as a formula."""
    formats = sorted({x[1] for _, rows in sheets for r in rows for x in r if isinstance(x, tuple)})
    style = {f: i + 2 for i, f in enumerate(formats)}
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    def sheet(rows: list[list]) -> str:
        widths = [min(60, max(8, *(len(x[0] if isinstance(x, tuple) else x) + 3 for x in col))) for col in zip(*rows)]
        body = []
        for i, r in enumerate(rows, 1):
            cells = []
            for c, x in enumerate(r, 1):
                at = f"{column_name(c)}{i}"
                if isinstance(x, tuple):
                    cells.append(f'<c r="{at}" s="{style[x[1]]}"><v>{x[0]}</v></c>')
                elif x:
                    cells.append(f'<c r="{at}" s="{int(i == 1)}" t="inlineStr"><is><t xml:space="preserve">{escape(clean(x))}</t></is></c>')
            body.append(f'<row r="{i}">{"".join(cells)}</row>')
        cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, 1))
        view = '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        return f'{head}<worksheet {ns}>{view}<cols>{cols}</cols><sheetData>{"".join(body)}</sheetData></worksheet>'

    names, used = [], set()
    for name, _ in sheets:
        name = re.sub(r"[\[\]:*?/\\]", " ", name)[:31]
        while name.casefold() in used:
            name = name[:28] + f" {len(used)}"
        used.add(name.casefold())
        names.append(name)
    n = len(sheets)
    xfs = "".join(f'<xf numFmtId="{164 + i}" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' for i in range(len(formats)))
    fmts = "".join(f'<numFmt numFmtId="{164 + i}" formatCode="{escape(f, {chr(34): "&quot;"})}"/>' for i, f in enumerate(formats))
    parts = {
        "[Content_Types].xml": f'{head}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1)) + "</Types>",
        "_rels/.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'{head}<workbook {ns} xmlns:r="{rel}"><sheets>' + "".join(f'<sheet name="{escape(x, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>' for i, x in enumerate(names, 1)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'{head}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1)) + f'<Relationship Id="rId{n + 1}" Type="{rel}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": f'{head}<styleSheet {ns}>' + (f'<numFmts count="{len(formats)}">{fmts}</numFmts>' if formats else "") + '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
        + f'<cellXfs count="{len(formats) + 2}"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>{xfs}</cellXfs></styleSheet>',
    }
    for i, (_, rows) in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = sheet(rows)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)


def write_csv(path: Path, rows: list[list]) -> None:
    def plain(x):
        if isinstance(x, tuple):
            return x[0]
        return "'" + x if x[:1] in ("=", "+", "@", "-") and len(x) > 1 else x  # a spreadsheet would run it as a formula
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([[plain(x) for x in r] for r in rows])


# Commands

def page_set(text: str | None) -> set[int] | None:
    if not text:
        return None
    out: set[int] = set()
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def read_csv(path: Path) -> Table:
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [[x.strip() for x in r] for r in csv.reader(f) if any(x.strip() for x in r)]
    if not rows:
        raise ValueError(f"{path} is empty")
    for i, r in enumerate(rows, 1):
        if len(r) != len(rows[0]):
            raise ValueError(f"{path.name}: row {i} has {len(r)} cells and row 1 has {len(rows[0])}. Put quotes around a cell with a comma in it")
    return Table(0, rows, [], 0, 0)


def where(t: Table) -> str:
    if t.pages == [0]:
        return "read by eye"
    return f"page {t.pages[0]}" if len(t.pages) == 1 else f"pages {t.pages[0]}-{t.pages[-1]}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tables from a PDF into Excel and CSV.")
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("list", "extract", "show", "build"):
        p = sub.add_parser(name)
        p.add_argument("file", type=Path)
        if name == "build":
            p.add_argument("--decimal", choices=[".", ","])
            p.add_argument("-o", "--out", type=Path)
            p.add_argument("--force", action="store_true")
            p.set_defaults(csv=None, tables=None)
            continue
        if name == "show":
            p.add_argument("--page", type=int, required=True)
            continue
        p.add_argument("--pages", help="for example 2-5,9")
        p.add_argument("--columns", action="append", default=[], metavar="PAGE:X,X", help="column borders for a page, from 'show'")
        p.add_argument("--decimal", choices=[".", ","], help="the decimal sign, when the file does not make it clear")
        p.add_argument("--no-join", action="store_true", help="keep the parts of a table on separate pages apart")
        if name == "extract":
            p.add_argument("-o", "--out", type=Path)
            p.add_argument("--csv", type=Path, metavar="FOLDER", help="also one CSV file per table")
            p.add_argument("--tables", help="only these, by their number in 'list': 1,3")
            p.add_argument("--force", action="store_true", help="write over an existing file")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        data = a.file.read_bytes()
        if a.command == "build":
            tables, facts = [read_csv(a.file)], {"scanned_pages": []}
        elif a.command == "show":
            pages = pdftext.words(data)
            if not 1 <= a.page <= len(pages):
                raise ValueError(f"the file has {len(pages)} pages")
            for ln in lines_of(pages[a.page - 1]):
                texts = [" ".join(w.text for w in ln.words if x0 <= w.x0 and w.x1 <= x1 + 0.01) for x0, x1 in ln.runs]
                print(f"y{ln.y:6.0f}  " + "  ".join(f"[{x0:.0f}-{x1:.0f}] {s}" for (x0, x1), s in zip(ln.runs, texts)))
            return 0
        else:
            forced = {}
            for c in a.columns:
                page, _, xs = c.partition(":")
                forced[int(page)] = sorted(float(x) for x in xs.split(","))
            tables, facts = find_tables(data, page_set(a.pages), forced, not a.no_join)
        if a.decimal:
            global marks
            marks = lambda values: Counter({a.decimal: 1})  # noqa: E731
        cells = typed(tables)
        if a.command == "extract" and a.tables:
            keep = page_set(a.tables)
            chosen = [i for i in range(len(tables)) if i + 1 in keep]
        else:
            chosen = list(range(len(tables)))
        report = []
        for i in chosen:
            t = tables[i]
            entry = {"table": i + 1, "where": where(t), "rows": len(t.rows), "columns": len(t.rows[0]),
                     "numbers": sum(isinstance(x, tuple) for r in cells[i] for x in r), "totals": check_totals(cells[i]), "notes": t.notes}
            if a.command == "list":
                entry["first_rows"] = t.rows[:4]
            report.append(entry)
        out = {"file": a.file.name, **facts, "tables": report}
        if a.command != "list" and chosen:
            path = a.out or a.file.with_suffix(".xlsx")
            files = [path] + ([a.csv / f"table-{i + 1}.csv" for i in chosen] if a.csv else [])
            for f in files:
                if f.exists() and not a.force:
                    raise ValueError(f"{f} is already there. Choose another name, or pass --force to write over it")
            check = [["Table", "Where in the PDF", "Rows", "Columns", "Checked"]]
            for e in report:
                check.append([str(e["table"]), e["where"], str(e["rows"]), str(e["columns"]), "; ".join(e["totals"] + e["notes"]) or "no total row to check"])
            if facts["scanned_pages"]:
                check.append(["", "", "", "", f"Scanned pages, not read: {', '.join(map(str, facts['scanned_pages']))}"])
            if facts.get("pages_with_a_large_picture"):
                check.append(["", "", "", "", f"Pages with a large picture, whose text is not read: {', '.join(map(str, facts['pages_with_a_large_picture']))}"])
            write_xlsx(path, [(f"Table {i + 1}", cells[i]) for i in chosen] + [("Check", check)])
            if a.csv:
                a.csv.mkdir(parents=True, exist_ok=True)
                for i in chosen:
                    write_csv(a.csv / f"table-{i + 1}.csv", cells[i])
            out["written"] = [str(f) for f in files]
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if chosen else 1
    except (OSError, ValueError, pdftext.PdfError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
