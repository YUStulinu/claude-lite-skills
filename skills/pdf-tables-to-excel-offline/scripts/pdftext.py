"""Read the text of a PDF with nothing but Python's standard library (3.10+).

    pages(data, layout=False)   the text of each page in reading order; layout=True keeps table columns apart
    words(data)                 per page: (x0, x1, y_from_top, font_size, text) for each word, in points;
                                y is the line the word stands on, measured from the top of the page
    info(data)                  {"pages", "encrypted", "image_only_pages", "large_image_pages", "producer"}

`data` is the content of the file as bytes. Every failure is a PdfError with a message for the end user.
There is no OCR: a scanned page has text only if the scanner software stored it, see image_only_pages.
A character the file gives no meaning for comes out as U+FFFD, never as a guess.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata
import zlib
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from math import hypot
from typing import NamedTuple

# A small hostile file can ask for endless work, so every stream, object, operator and glyph is paid from a budget.
MAX_STREAM = 64 << 20
MAX_INFLATED = 400 << 20
MAX_OBJECTS = 1_000_000
MAX_PAGES = 10_000
MAX_PIECES = 200_000
MAX_NESTING = 12

UNKNOWN = "\ufffd"


class PdfError(Exception):
    """The message is plain English for the end user."""


class Name(str):
    __slots__ = ()


class Ref(NamedTuple):
    num: int
    gen: int


class Stream:
    __slots__ = ("d", "raw")

    def __init__(self, d, raw):
        self.d, self.raw = d, raw


# --- tables ---------------------------------------------------------------------------------------

# The first 228 CFF standard strings. The first 149 are StandardEncoding, in code order.
GLYPH_ORDER = """space exclam quotedbl numbersign dollar percent ampersand quoteright parenleft parenright asterisk plus
comma hyphen period slash zero one two three four five six seven eight nine colon semicolon less equal greater question at
A B C D E F G H I J K L M N O P Q R S T U V W X Y Z bracketleft backslash bracketright asciicircum underscore quoteleft
a b c d e f g h i j k l m n o p q r s t u v w x y z braceleft bar braceright asciitilde exclamdown cent sterling fraction
yen florin section currency quotesingle quotedblleft guillemotleft guilsinglleft guilsinglright fi fl endash dagger
daggerdbl periodcentered paragraph bullet quotesinglbase quotedblbase quotedblright guillemotright ellipsis perthousand
questiondown grave acute circumflex tilde macron breve dotaccent dieresis ring cedilla hungarumlaut ogonek caron emdash AE
ordfeminine Lslash Oslash OE ordmasculine ae dotlessi lslash oslash oe germandbls onesuperior logicalnot mu trademark Eth
onehalf plusminus Thorn onequarter divide brokenbar degree thorn threequarters twosuperior registered minus eth multiply
threesuperior copyright Aacute Acircumflex Adieresis Agrave Aring Atilde Ccedilla Eacute Ecircumflex Edieresis Egrave
Iacute Icircumflex Idieresis Igrave Ntilde Oacute Ocircumflex Odieresis Ograve Otilde Scaron Uacute Ucircumflex Udieresis
Ugrave Yacute Ydieresis Zcaron aacute acircumflex adieresis agrave aring atilde ccedilla eacute ecircumflex edieresis
egrave iacute icircumflex idieresis igrave ntilde oacute ocircumflex odieresis ograve otilde scaron uacute ucircumflex
udieresis ugrave yacute ydieresis zcaron""".split()
GLYPHS = dict(zip(GLYPH_ORDER, (
    " !\"#$%&’()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_‘abcdefghijklmnopqrstuvwxyz{|}~"
    "¡¢£⁄¥ƒ§¤'“«‹›ﬁﬂ–†‡·¶•‚„”»…‰¿`´ˆ˜¯˘˙¨˚¸˝˛ˇ—ÆªŁØŒºæıłøœß¹¬µ™Ð½±Þ¼÷¦°þ¾²®−ð×³©"
    "ÁÂÄÀÅÃÇÉÊËÈÍÎÏÌÑÓÔÖÒÕŠÚÛÜÙÝŸŽáâäàåãçéêëèíîïìñóôöòõšúûüùýÿž"), strict=True))
_more = """Dcroat Đ dcroat đ Dmacron Đ dmacron đ Hbar Ħ hbar ħ IJ Ĳ ij ĳ Ldot Ŀ ldot ŀ napostrophe ŉ Eng Ŋ eng ŋ Tbar Ŧ
tbar ŧ longs ſ Ohorn Ơ ohorn ơ Uhorn Ư uhorn ư Idotaccent İ dotlessj ȷ ff ﬀ ffi ﬃ ffl ﬄ tonos ΄ dieresistonos ΅
anoteleia · Alpha Α Beta Β Gamma Γ Delta Δ Epsilon Ε Zeta Ζ Eta Η Theta Θ Iota Ι Kappa Κ Lambda Λ Mu Μ Nu Ν Xi Ξ Omicron Ο
Pi Π Rho Ρ Sigma Σ Tau Τ Upsilon Υ Phi Φ Chi Χ Psi Ψ Omega Ω alpha α beta β gamma γ delta δ epsilon ε epsilon1 ε zeta ζ
eta η theta θ iota ι kappa κ lambda λ nu ν xi ξ omicron ο pi π rho ρ rho1 ϱ sigma1 ς sigma σ tau τ upsilon υ phi φ chi χ
psi ψ omega ω theta1 ϑ Upsilon1 ϒ phi1 ϕ omega1 ϖ figuredash ‒ quotereversed ‛ onedotenleader ․ twodotenleader ‥ minute ′
second ″ prime ′ exclamdbl ‼ colonmonetary ₡ franc ₣ lira ₤ peseta ₧ dong ₫ Euro € euro € Ifraktur ℑ weierstrass ℘
Rfraktur ℜ prescription ℞ estimated ℮ aleph ℵ lscript ℓ onethird ⅓ twothirds ⅔ oneeighth ⅛ threeeighths ⅜ fiveeighths ⅝
seveneighths ⅞ arrowleft ← arrowup ↑ arrowright → arrowdown ↓ arrowboth ↔ arrowupdn ↕ carriagereturn ↵ arrowdblleft ⇐
arrowdblup ⇑ arrowdblright ⇒ arrowdbldown ⇓ arrowdblboth ⇔ universal ∀ partialdiff ∂ existential ∃ emptyset ∅ gradient ∇
element ∈ notelement ∉ suchthat ∋ product ∏ summation ∑ asteriskmath ∗ radical √ proportional ∝ infinity ∞ orthogonal ∟
angle ∠ logicaland ∧ logicalor ∨ intersection ∩ union ∪ integral ∫ therefore ∴ similar ∼ congruent ≅ approxequal ≈
notequal ≠ equivalence ≡ lessequal ≤ greaterequal ≥ propersubset ⊂ propersuperset ⊃ notsubset ⊄ reflexsubset ⊆
reflexsuperset ⊇ circleplus ⊕ circlemultiply ⊗ perpendicular ⊥ dotmath ⋅ openbullet ◦ filledbox ■ H22073 □ H18543 ▪
H18551 ▫ filledrect ▬ triagup ▲ triagrt ► triagdn ▼ triaglf ◄ lozenge ◊ circle ○ H18533 ● smileface ☺ spade ♠ club ♣
heart ♥ diamond ♦ musicalnote ♪ angbracketleft ⟨ angbracketright ⟩ bardbl ‖ asteriskcentered ∗ sfthyphen - softhyphen -
nbspace \xa0 nonbreakingspace \xa0 afii61352 № afii00208 ― afii57636 ₪ afii10050 Ґ afii10098 ґ""".replace("\n", " ").split(" ")
GLYPHS.update(zip(_more[::2], _more[1::2]))
# Adobe's own names for Cyrillic
for _first, _letters in ((10017, "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"), (10051, "ЂЃЄЅІЇЈЉЊЋЌЎ"),
                         (10065, "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"), (10099, "ђѓєѕіїјљњћќў"), (10145, "Џ"), (10193, "џ")):
    GLYPHS.update((f"afii{_first + i}", c) for i, c in enumerate(_letters))
COMBINING = {"grave": "\u0300", "acute": "\u0301", "circumflex": "\u0302", "tilde": "\u0303", "macron": "\u0304",
             "breve": "\u0306", "dotaccent": "\u0307", "dieresis": "\u0308", "ring": "\u030a", "hungarumlaut": "\u030b",
             "caron": "\u030c", "cedilla": "\u0327", "ogonek": "\u0328", "commaaccent": "\u0326",
             "dieresistonos": "\u0308\u0301", "tonos": "\u0301"}
SPACING_ACCENTS = {GLYPHS[n]: c for n, c in COMBINING.items() if n in GLYPHS and n not in ("tonos", "dieresistonos")}
SPACING_ACCENTS["\u02c9"] = "\u0304"

STANDARD: list[str | None] = [None] * 256
for _code, _name in zip((*range(32, 127), *range(161, 176), *range(177, 181), *range(182, 190), 191, *range(193, 201), 202, 203,
                         *range(205, 209), 225, 227, *range(232, 236), 241, 245, *range(248, 252)), GLYPH_ORDER):
    STANDARD[_code] = _name
SYMBOL = (" !∀#∃%&∋()∗+,−./0123456789:;<=>?≅ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖ[∴]⊥_\ufffdαβχδεφγηιϕκλμνοπθρστυϖωξψζ{|}∼"
          + UNKNOWN * 33 + "€ϒ′≤⁄∞ƒ♣♦♥♠↔←↑→↓°±″≥×∝∂•÷≠≡≈…⏐⎯↵ℵℑℜ℘⊗⊕∅∩∪⊃⊇⊄⊂⊆∈∉∠∇®©™∏√⋅¬∧∨⇔⇐⇑⇒⇓◊〈®©™∑⎛⎜⎝⎡⎢⎣⎧⎨⎩⎪"
          "\ufffd〉∫⌠⎮⌡⎞⎟⎠⎤⎥⎦⎫⎬⎭\ufffd")
DINGBATS = (" ✁✂✃✄☎✆✇✈✉☛☞✌✍✎✏✐✑✒✓✔✕✖✗✘✙✚✛✜✝✞✟✠✡✢✣✤✥✦✧★✩✪✫✬✭✮✯✰✱✲✳✴✵✶✷✸✹✺✻✼✽✾✿❀❁❂❃❄❅❆❇❈❉❊❋●❍■❏❐❑❒▲▼◆❖◗❘❙❚❛❜❝❞"
            + UNKNOWN * 34 + "❡❢❣❤❥❦❧♣♦♥♠①②③④⑤⑥⑦⑧⑨⑩❶❷❸❹❺❻❼❽❾❿➀➁➂➃➄➅➆➇➈➉➊➋➌➍➎➏➐➑➒➓➔→↔↕➘➙➚➛➜➝➞➟➠➡➢➣➤➥➦➧➨➩➪➫➬➭➮➯"
            "\ufffd➱➲➳➴➵➶➷➸➹➺➻➼➽➾\ufffd")
# The bullets and ticks that Word takes from Wingdings
WINGDINGS = {0x6C: "●", 0x6E: "■", 0x6F: "□", 0x71: "❑", 0x72: "❒", 0x75: "◆", 0x76: "❖", 0x9F: "•", 0xA7: "▪", 0xA8: "◻",
             0xD8: "➢", 0xE0: "→", 0xE8: "➔", 0xFB: "✗", 0xFC: "✓", 0xFD: "☒", 0xFE: "☑", 0x20: " "}
PDFDOC = dict(zip(range(0x80, 0xA1), "•†‡…—–ƒ⁄‹›−‰„“”‘’‚™ŁŒŠŸŽıłœšž\ufffd€"))

# Widths of the printable ASCII characters in the standard fonts, for files that do not repeat them
ASCII_WIDTHS = [[int(w) for w in row.split()] for row in (
    "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584",
    "278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 389 584",
    "250 333 408 500 500 833 778 180 333 333 500 564 250 333 250 278 500 500 500 500 500 500 500 500 500 500 278 278 564 564 564 444 921 722 667 667 722 611 556 722 722 333 389 722 611 889 722 722 556 722 667 556 611 722 722 944 722 722 611 333 278 333 469 500 333 444 500 444 500 444 333 500 500 278 278 500 278 778 500 500 500 500 333 389 278 500 500 722 500 500 444 480 200 480 541",
    "250 333 555 500 500 1000 833 278 333 333 500 570 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 570 570 570 500 930 722 667 722 722 667 611 778 778 389 500 778 667 944 722 778 611 778 722 556 667 722 722 1000 722 722 667 333 278 333 581 500 333 500 556 444 556 444 333 500 556 278 333 556 278 833 556 500 556 556 444 389 333 556 500 722 500 500 444 394 220 394 520",
    "250 333 420 500 500 833 778 214 333 333 500 675 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 675 675 675 500 920 611 611 667 722 611 611 722 722 333 444 667 556 833 667 722 611 722 611 500 556 722 611 833 611 556 556 389 278 389 422 500 333 500 500 444 500 444 278 500 500 278 278 444 278 722 500 500 500 500 389 389 278 500 444 667 444 444 389 400 275 400 541",
    "250 389 555 500 500 833 778 278 333 333 500 570 250 333 250 278 500 500 500 500 500 500 500 500 500 500 333 333 570 570 570 500 832 667 667 667 722 667 667 722 778 389 500 667 611 889 722 722 611 722 667 556 611 722 667 889 667 611 611 333 278 333 570 500 333 500 500 444 500 444 333 500 556 278 278 500 278 778 556 500 500 500 389 389 278 556 444 667 500 444 389 348 220 348 570")]
OTHER_WIDTHS = {**dict.fromkeys("…—‰™ŒÆ", 1000), **dict.fromkeys("‚‘’`´ˆ˜¯˘˙¨˚¸˝˛ˇ‹›", 333), **dict.fromkeys("“”„", 444),
                **dict.fromkeys("°•", 375), **dict.fromkeys("·ıłŀ", 278), **dict.fromkeys("©®", 750), **dict.fromkeys("¹²³ªº", 320)}
# Predefined CJK encodings whose codes Python can turn into Unicode
CJK_CODECS = (("UniJIS2004-UTF16", "utf-16-be"), ("UniJISX", "utf-16-be"), ("Uni", "utf-16-be"), ("90ms", "cp932"), ("90pv", "cp932"),
              ("GBK", "gb18030"), ("GB-", "gb2312"), ("GBpc", "gb2312"), ("ETen", "cp950"), ("B5pc", "big5"), ("KSCms", "cp949"),
              ("KSC-", "euc_kr"), ("EUC-", "euc_jp"))


@lru_cache(maxsize=None)
def glyph_text(name: str) -> str | None:
    """Text for a glyph name (Adobe Glyph List rules), None when the name says nothing."""
    if name in GLYPHS:
        return GLYPHS[name]
    if "." in name[1:]:
        return glyph_text(name[:name.index(".", 1)])
    if "_" in name[1:-1]:
        parts = [glyph_text(p) for p in name.split("_")] if len(name) < 60 else [None]
        return None if None in parts else "".join(parts)
    if m := re.fullmatch(r"uni((?:[0-9A-Fa-f]{4})+)", name):
        return decode16(bytes.fromhex(m[1]))
    if m := re.fullmatch(r"u([0-9A-Fa-f]{4,6})", name):
        n = int(m[1], 16)
        return chr(n) if n < 0x110000 and not 0xD800 <= n < 0xE000 else None
    for accent, mark in COMBINING.items():
        if name.endswith(accent) and name != accent:
            base = name[:-len(accent)]
            if accent == "commaaccent" and base not in "SsTt":
                mark = "\u0327"  # Unicode encodes the Latvian letters with a cedilla
            base = GLYPHS.get(base) if len(base) > 1 else base
            text = unicodedata.normalize("NFC", base + mark) if base else ""
            return text if len(text) == 1 else None
    if m := re.fullmatch(r"(zero|four|five|six|seven|eight|nine)superior|(zero|one|two|three|four|five|six|seven|eight|nine)inferior", name):
        return "⁰¹²³⁴⁵⁶⁷⁸⁹"[int(GLYPHS[m[1]])] if m[1] else chr(0x2080 + int(GLYPHS[m[2]]))
    if m := re.fullmatch(r"(.+?)(?:oldstyle|superior|inferior|fitted|small|text|display|bigg?|Bigg?)", name):
        return GLYPHS.get(m[1])
    return None


def decode16(b: bytes) -> str:
    return b.decode("utf-16-be", "replace")


def text_string(b) -> str:
    """A PDF text string: UTF-16 or UTF-8 with a mark, else PDFDocEncoding."""
    if not isinstance(b, bytes):
        return ""
    if b[:2] == b"\xfe\xff":
        return decode16(b[2:])
    if b[:2] == b"\xff\xfe":
        return b[2:].decode("utf-16-le", "replace")
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace")
    return "".join(PDFDOC.get(c) or chr(c) for c in b)


CLEAN = {**{0xFB00 + i: t for i, t in enumerate(("ff", "fi", "fl", "ffi", "ffl", "st", "st"))},
         0xAD: "-", 0x2010: "-", 0x2011: "-", 0x200B: "", 0x2060: "", 0xFEFF: "",
         **dict.fromkeys((9, 10, 13, 0xA0, 0x202F, 0x205F, 0x3000, *range(0x2000, 0x200B)), " ")}


def clean(text: str | None) -> str | None:
    """Plain letters for ligatures, a plain hyphen and space; None when a control code stands for "no text"."""
    if text is None or (len(text) == 1 and " " <= text <= "~"):
        return text
    text = text.translate(CLEAN)
    return UNKNOWN if any(c < " " or "\x7f" <= c < "\xa0" for c in text) else text


# --- ciphers and filters --------------------------------------------------------------------------


def rc4(key: bytes, data: bytes) -> bytes:
    s, j = list(range(256)), 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 255
        s[i], s[j] = s[j], s[i]
    out, i, j = bytearray(data), 0, 0
    for n, c in enumerate(data):
        i = (i + 1) & 255
        a = s[i]
        j = (j + a) & 255
        b = s[i] = s[j]
        s[j] = a
        out[n] = c ^ s[(a + b) & 255]
    return bytes(out)


def _gf(a: int, b: int) -> int:
    r = 0
    while b:
        r ^= a if b & 1 else 0
        a = (a << 1) ^ (0x11B if a & 0x80 else 0)
        b >>= 1
    return r


@lru_cache(maxsize=None)
def _aes_tables():
    sbox = bytearray(256)
    p = q = 1
    while True:  # walk the field with p = 3^n and q = its inverse
        p = _gf(p, 3)
        q = _gf(q, 0xF6)
        x = q ^ (q << 1 | q >> 7) ^ (q << 2 | q >> 6) ^ (q << 3 | q >> 5) ^ (q << 4 | q >> 4)
        sbox[p] = (x & 255) ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    inverse = bytearray(256)
    for i, v in enumerate(sbox):
        inverse[v] = i
    times = {k: bytes(_gf(i, k) for i in range(256)) for k in (2, 3, 9, 11, 13, 14)}
    return bytes(sbox), bytes(inverse), times


@lru_cache(maxsize=256)
def _xor_table(k: int) -> bytes:
    return bytes(i ^ k for i in range(256))


def _xor(a: bytes, b: bytes) -> bytes:
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def _round_keys(key: bytes) -> list[bytes]:
    sbox = _aes_tables()[0]
    n, words_, rcon = len(key) // 4, [key[i:i + 4] for i in range(0, len(key), 4)], 1
    for i in range(n, 4 * (n + 7)):
        w = words_[-1]
        if i % n == 0:
            w = bytes(sbox[c] for c in w[1:] + w[:1])
            w = bytes([w[0] ^ rcon]) + w[1:]
            rcon = _gf(rcon, 2)
        elif n > 6 and i % n == 4:
            w = bytes(sbox[c] for c in w)
        words_.append(bytes(a ^ b for a, b in zip(w, words_[i - n])))
    return [b"".join(words_[i:i + 4]) for i in range(0, len(words_), 4)]


def aes_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """AES-CBC without unpadding. All blocks go through each round together: byte i of every block is one string."""
    _, inverse, times = _aes_tables()
    size = len(data) // 16 * 16
    data = data[:size]
    if not size:
        return b""
    keys = _round_keys(key)
    state = [data[i::16].translate(_xor_table(keys[-1][i])) for i in range(16)]
    for r in range(len(keys) - 2, -1, -1):
        state = [state[(i - 4 * (i % 4)) % 16].translate(inverse).translate(_xor_table(keys[r][i])) for i in range(16)]
        if r:
            mixed = []
            for c in range(0, 16, 4):
                for i in range(4):
                    a, b, d, e = (state[c + (i + j) % 4].translate(times[k]) for j, k in enumerate((14, 11, 13, 9)))
                    mixed.append(_xor(_xor(a, b), _xor(d, e)))
            state = mixed
    out = bytearray(size)
    for i in range(16):
        out[i::16] = _xor(state[i], (iv[i:i + 1] + data[i::16])[:size // 16])
    return bytes(out)


def aes_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """AES-CBC for whole blocks, needed only to derive the key of AES-256 files."""
    sbox, _, times = _aes_tables()
    two = [times[2][v] for v in sbox]
    three = [times[3][v] for v in sbox]
    t0 = [a << 24 | b << 16 | b << 8 | c for a, b, c in zip(two, sbox, three)]
    t1 = [c << 24 | a << 16 | b << 8 | b for a, b, c in zip(two, sbox, three)]
    t2 = [b << 24 | c << 16 | a << 8 | b for a, b, c in zip(two, sbox, three)]
    t3 = [b << 24 | b << 16 | c << 8 | a for a, b, c in zip(two, sbox, three)]
    ks = [[int.from_bytes(k[i:i + 4], "big") for i in (0, 4, 8, 12)] for k in _round_keys(key)]
    first, middle, last = ks[0], ks[1:-1], ks[-1]
    out = []
    w, x, y, z = (int.from_bytes(iv[i:i + 4], "big") for i in (0, 4, 8, 12))
    for p in range(0, len(data), 16):
        block = int.from_bytes(data[p:p + 16], "big")
        w ^= block >> 96 ^ first[0]
        x ^= block >> 64 & 0xFFFFFFFF ^ first[1]
        y ^= block >> 32 & 0xFFFFFFFF ^ first[2]
        z ^= block & 0xFFFFFFFF ^ first[3]
        for a, b, c, d in middle:
            w, x, y, z = (t0[w >> 24] ^ t1[x >> 16 & 255] ^ t2[y >> 8 & 255] ^ t3[z & 255] ^ a,
                          t0[x >> 24] ^ t1[y >> 16 & 255] ^ t2[z >> 8 & 255] ^ t3[w & 255] ^ b,
                          t0[y >> 24] ^ t1[z >> 16 & 255] ^ t2[w >> 8 & 255] ^ t3[x & 255] ^ c,
                          t0[z >> 24] ^ t1[w >> 16 & 255] ^ t2[x >> 8 & 255] ^ t3[y & 255] ^ d)
        w, x, y, z = ((sbox[a >> 24] << 24 | sbox[b >> 16 & 255] << 16 | sbox[c >> 8 & 255] << 8 | sbox[d & 255]) ^ k
                      for (a, b, c, d), k in zip(((w, x, y, z), (x, y, z, w), (y, z, w, x), (z, w, x, y)), last))
        out.append((w << 96 | x << 64 | y << 32 | z).to_bytes(16, "big"))
    return b"".join(out)


def inflate(data: bytes) -> bytes:
    """Whatever can be inflated, up to MAX_STREAM + 1 bytes: a damaged tail does not lose the start."""
    for skip, wbits in ((0, 15), (2, -15)):
        z = zlib.decompressobj(wbits)
        try:
            return z.decompress(data[skip:], MAX_STREAM + 1)
        except zlib.error:
            pass
        z, out, size = zlib.decompressobj(wbits), [], 0
        try:
            for i in range(skip, len(data), 64):
                out.append(z.decompress(data[i:i + 64], MAX_STREAM + 1 - size))
                size += len(out[-1])
                if size > MAX_STREAM:
                    break
        except zlib.error:
            pass
        if size:
            return b"".join(out)
    return b""


def lzw(data: bytes, early: int) -> bytes:
    out, size = [], 0
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    width, bits, held, prev = 9, 0, 0, None
    for byte in data:
        bits = bits << 8 | byte
        held += 8
        if held < width:
            continue
        held -= width
        code = bits >> held
        bits &= (1 << held) - 1
        if code == 256:
            del table[258:]
            width, prev = 9, None
            continue
        if code == 257:
            break
        if code < len(table):
            entry = table[code]
        elif prev:
            entry = prev + prev[:1]
        else:
            break
        out.append(entry)
        size += len(entry)
        if size > MAX_STREAM:
            break
        if prev is not None and len(table) < 4096:
            table.append(prev + entry[:1])
        prev = entry
        n = len(table) + early
        width = 9 if n < 512 else 10 if n < 1024 else 11 if n < 2048 else 12
    return b"".join(out)


def run_length(data: bytes) -> bytes:
    out, i = bytearray(), 0
    while i < len(data) and data[i] != 128 and len(out) <= MAX_STREAM:
        n = data[i]
        if n < 128:
            out += data[i + 1:i + 2 + n]
            i += n + 2
        else:
            out += data[i + 1:i + 2] * (257 - n)
            i += 2
    return bytes(out)


NOT_85 = bytes(c for c in range(256) if not (0x21 <= c <= 0x75 or c == 0x7A))
NOT_HEX = bytes(c for c in range(256) if c not in b"0123456789abcdefABCDEF")


def ascii85(data: bytes) -> bytes:
    data = data.split(b"~>")[0].replace(b"<~", b"").translate(None, NOT_85)
    try:
        return base64.a85decode(data)
    except ValueError:  # damaged: keep what comes before the first bad group
        data, out = data.replace(b"z", b"!!!!!"), []
        for i in range(0, len(data), 5):
            try:
                out.append(base64.a85decode(data[i:i + 5]))
            except ValueError:
                break
        return b"".join(out)


def unhex(data: bytes) -> bytes:
    data = data.split(b">")[0].translate(None, NOT_HEX)
    return binascii.unhexlify(data + b"0" * (len(data) % 2))


def unpredict(data: bytes, predictor: int, colors: int, bpc: int, columns: int) -> bytes:
    bpp = max(1, colors * bpc // 8)
    row = (colors * bpc * columns + 7) // 8
    if not 0 < row <= MAX_STREAM:
        return b""
    out = bytearray()
    if predictor == 2:
        if bpc != 8:
            return data
        for i in range(0, len(data), row):
            line = bytearray(data[i:i + row])
            for j in range(bpp, len(line)):
                line[j] = (line[j] + line[j - bpp]) & 255
            out += line
        return bytes(out)
    above = bytearray(row)
    for i in range(0, len(data), row + 1):
        kind, line = data[i], bytearray(data[i + 1:i + 1 + row])
        line += bytes(row - len(line))
        if kind == 1:
            for j in range(bpp, row):
                line[j] = (line[j] + line[j - bpp]) & 255
        elif kind == 2:
            line = bytearray((a + b) & 255 for a, b in zip(line, above))
        elif kind == 3:
            for j in range(row):
                line[j] = (line[j] + ((line[j - bpp] if j >= bpp else 0) + above[j]) // 2) & 255
        elif kind == 4:
            for j in range(row):
                a, b, c = (line[j - bpp], above[j], above[j - bpp]) if j >= bpp else (0, above[j], 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[j] = (line[j] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += line
        above = line
    return bytes(out)


# --- the file: objects, cross-reference tables, encryption ----------------------------------------

_REG = rb"[^\0\t\n\f\r ()<>\[\]{}/%]"
TOKEN = re.compile(rb"[\0\t\n\f\r ]*(?:"
                   rb"([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?!" + _REG + rb")"  # 1 number
                   rb"|(" + _REG + rb"+)"                                # 2 operator or keyword
                   rb"|/(" + _REG + rb"*)"                               # 3 name
                   rb"|\(([^()\\]*(?:\\.[^()\\]*){0,2000})\)"            # 4 string without nested parentheses
                   rb"|(<<|>>|[\[\]])"                                   # 5 container
                   rb"|<([^<>]*)>"                                       # 6 hex string
                   rb"|(%[^\r\n]*)"                                      # 7 comment
                   rb"|([^\0\t\n\f\r ]))", re.S)                         # 8 the "(" of any other string, or junk
REF_TAIL = re.compile(rb"[\0\t\n\f\r ]{1,20}(\d{1,7})[\0\t\n\f\r ]{1,20}R(?!" + _REG + rb")")
OBJ = re.compile(rb"[\0\t\n\f\r ]{0,20}(\d{1,10})[\0\t\n\f\r ]{1,20}(\d{1,7})[\0\t\n\f\r ]{1,20}obj")
ESCAPE = re.compile(rb"\\([0-7]{1,3}|\r\n|.)|\r\n?", re.S)
ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"\n": b"", b"\r": b"", b"\r\n": b""}
PAREN = re.compile(rb"\\.|[()]", re.S)
PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


def number(token: bytes) -> int | float:
    if len(token) > 24:
        return 0
    return float(token) if b"." in token else int(token)


def unescape(s: bytes) -> bytes:
    if b"\\" not in s and b"\r" not in s:
        return s

    def one(m):
        e = m[1]
        if e is None:
            return b"\n"
        if e[0] in b"01234567":
            return bytes([int(e, 8) & 255])
        return ESCAPES.get(e, e)
    return ESCAPE.sub(one, s)


def long_string(buf: bytes, pos: int) -> tuple[bytes, int]:
    """A string with nested parentheses; pos is just after its "("."""
    depth, start = 1, pos
    for m in PAREN.finditer(buf, pos):
        c = m[0]
        if c == b"(":
            depth += 1
        elif c == b")":
            depth -= 1
            if not depth:
                return unescape(buf[start:m.start()]), m.end()
    return unescape(buf[start:]), len(buf)


@lru_cache(maxsize=4096)
def to_name(raw: bytes) -> Name:
    if b"#" in raw:
        raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]), raw)
    return Name(raw.decode("latin-1"))


class Document:
    def __init__(self, data: bytes):
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise PdfError("The PDF must be given as bytes.")
        data = bytes(data)
        head = data.find(b"%PDF-", 0, 4096)
        if head < 0 and not re.search(rb"\d\s+\d+\s+obj\b", data[:4096]):
            raise PdfError("This is not a PDF file.")
        self.data = data[head:] if head > 0 else data
        self.budget = 6_000_000 + min(8 * len(data), 100_000_000)  # about 20 seconds of work for a small file
        self.inflated = self.copied = 0
        self.xref: dict[int, int | tuple[int, int] | None] = {}
        self.trailer: dict = {}
        self.cache: dict[int, object] = {}
        self.containers: dict[int, tuple[bytes, dict[int, int]]] = {}
        self.fonts: dict = {}
        self.crypt = None
        self.crypt_id = None
        self.rebuilt = False
        self.lost = False  # a font that the text needs was not found
        try:
            self.read_xref()
        except (ValueError, IndexError, TypeError, KeyError):
            self.xref, self.trailer = {}, {}
        if not self.start():
            self.rebuild()
            self.start()  # without a page tree, pages() looks for the pages themselves

    def start(self) -> bool:
        self.set_up_encryption()
        return isinstance(self.get(self.dict(self.trailer.get("Root")), "Pages"), dict)

    def spend(self, n: int):
        self.budget -= n
        if self.budget < 0:
            raise PdfError("This PDF is too complex to read safely.")

    # objects

    def parse(self, buf: bytes, pos: int, decrypt=None):
        """The object at pos and the position after it. Lenient: what cannot be read is None."""
        stack: list[list] = []
        while m := TOKEN.match(buf, pos):
            pos, kind = m.end(), m.lastindex
            if kind == 1:
                v = number(m[1])
                if type(v) is int and v >= 0 and (r := REF_TAIL.match(buf, pos)):
                    v, pos = Ref(v, int(r[1])), r.end()
            elif kind == 3:
                v = to_name(m[3])
            elif kind == 4 or kind == 6 or (kind == 8 and m[8] == b"("):
                if kind == 8:
                    v, pos = long_string(buf, pos)
                else:
                    v = unescape(m[4]) if kind == 4 else unhex(m[6])
                if decrypt:
                    v = decrypt(v)
            elif kind == 5:
                t = m[5]
                if t in (b"<<", b"["):
                    if len(stack) > 200:
                        raise PdfError("This PDF is damaged: its objects are nested too deep.")
                    stack.append([])
                    continue
                if not stack:
                    return None, pos
                v = self.close(stack.pop(), t)
            elif kind == 2:
                t = m[2]
                if t in (b"endobj", b"stream", b"endstream", b"obj"):  # a container that was never closed
                    v = None
                    while stack:
                        v = self.close(stack.pop(), b">>")
                        if stack:
                            stack[-1].append(v)
                    return v, m.start(2)
                v = {b"true": True, b"false": False}.get(t)
            else:
                self.spend(1)
                continue
            if not stack:
                return v, pos
            self.spend(10)
            stack[-1].append(v)
        return None, len(buf)

    @staticmethod
    def close(items: list, closer: bytes):
        if closer == b"]":
            return items
        d, i = {}, 0
        while i + 1 < len(items):
            if isinstance(items[i], Name):
                d[items[i]] = items[i + 1]
                i += 1
            i += 1
        return d

    def object_at(self, offset: int, num: int | None = None):
        """(number, object) for "n g obj" at offset; None when it is not there or is another object."""
        m = OBJ.match(self.data, offset)
        if not m or (num is not None and int(m[1]) != num):
            return None
        num, gen = int(m[1]), int(m[2])
        decrypt = self.crypt and num != self.crypt_id and (lambda b: self.decrypt(b, num, gen, False))
        obj, pos = self.parse(self.data, m.end(), decrypt)
        if isinstance(obj, dict) and (s := re.compile(rb"[\0\t\n\f\r ]*stream(\r\n|\n|\r|)").match(self.data, pos)):
            start = s.end()
            length = self.resolve(obj.get("Length"))
            end = start + length if isinstance(length, int) and length >= 0 else -1
            if end < 0 or not re.compile(rb"\s{0,4}(endstream|endobj)").match(self.data, end):
                e = re.compile(rb"endstream|endobj\s+\d+\s+\d+\s+obj").search(self.data, start)
                end = e.start() if e else len(self.data)
            raw = self.data[start:end]
            self.copied += len(raw)
            self.spend(len(raw) // 200)
            if self.copied > 3 * len(self.data) + MAX_STREAM:  # streams that lie on top of each other
                raise PdfError("This PDF is damaged and could not be read.")
            if self.crypt and obj.get("Type") != "XRef" and not self.identity_crypt(obj):
                raw = self.decrypt(raw, num, gen, True)
            obj = Stream(obj, raw)
        return num, obj

    def load(self, num: int):
        if num in self.cache:
            return self.cache[num]
        where = self.xref.get(num)
        if where is None:
            return None
        self.cache[num] = None  # stops an object that needs itself
        if isinstance(where, int):
            found = self.object_at(where, num)
            if found is None:
                del self.cache[num]
                if self.rebuilt:
                    self.xref[num] = None
                    return None
                self.rebuild()
                return self.load(num)
            obj = found[1]
        else:
            body, index = self.container(where[0])
            obj = self.parse(body, index[num])[0] if num in index else None
        self.cache[num] = obj
        return obj

    def container(self, num: int) -> tuple[bytes, dict[int, int]]:
        if num not in self.containers:
            self.containers[num] = b"", {}
            s = self.load(num) if isinstance(self.xref.get(num), int) else None
            if isinstance(s, Stream):
                body = self.decode(s)
                first = self.int(s.d.get("First"))
                head = [int(x) for x in re.findall(rb"\d{1,10}", body[:first])]
                self.spend(len(head) * 5)
                self.containers[num] = body, {n: first + o for n, o in zip(head[::2], head[1::2])}
        return self.containers[num]

    def resolve(self, x):
        for _ in range(30):
            if not isinstance(x, Ref):
                return x
            x = self.load(x.num)
        return None

    def get(self, d, key):
        return self.resolve(d.get(key)) if isinstance(d, dict) else None

    def dict(self, x) -> dict:
        x = self.resolve(x)
        return x.d if isinstance(x, Stream) else x if isinstance(x, dict) else {}

    def list(self, x) -> list:
        x = self.resolve(x)
        return x if isinstance(x, list) else []

    def int(self, x, default: int = 0) -> int:
        x = self.resolve(x)
        return int(x) if isinstance(x, (int, float)) else default

    def numbers(self, x, count: int):
        """A list of exactly `count` numbers, else None."""
        v = [self.resolve(i) for i in self.list(x)[:count]]
        return [float(i) for i in v] if len(v) == count and all(isinstance(i, (int, float)) for i in v) else None

    def decode(self, s: Stream) -> bytes:
        """The content of a stream; empty for images and unknown filters."""
        d = s.d
        filters = self.resolve(d.get("Filter", d.get("F")))
        params = self.resolve(d.get("DecodeParms", d.get("DP")))
        filters = filters if isinstance(filters, list) else [filters] if filters else []
        params = params if isinstance(params, list) else [params]
        data = s.raw
        for i, f in enumerate(filters[:8]):
            f = self.resolve(f)
            p = self.dict(params[i]) if i < len(params) else {}
            if f in ("FlateDecode", "Fl"):
                data = inflate(data)
            elif f in ("LZWDecode", "LZW"):
                self.spend(len(data))
                data = lzw(data, self.int(p.get("EarlyChange"), 1))
            elif f in ("ASCII85Decode", "A85"):
                data = ascii85(data)
            elif f in ("ASCIIHexDecode", "AHx"):
                data = unhex(data)
            elif f in ("RunLengthDecode", "RL"):
                data = run_length(data)
            elif f != "Crypt":
                return b""
            self.inflated += len(data)
            if len(data) > MAX_STREAM or self.inflated > MAX_INFLATED:
                raise PdfError("This PDF unpacks to far more data than a document needs, so it was not read.")
            if (predictor := self.int(p.get("Predictor"), 1)) > 1 and f in ("FlateDecode", "Fl", "LZWDecode", "LZW"):
                self.spend(len(data))
                data = unpredict(data, predictor, self.int(p.get("Colors"), 1), self.int(p.get("BitsPerComponent"), 8),
                                 self.int(p.get("Columns"), 1))
        return data

    # cross-reference

    def read_xref(self):
        at = self.data.rfind(b"startxref")
        m = re.compile(rb"startxref\s*(\d{1,12})").match(self.data, at) if at >= 0 else None
        queue, seen = [int(m[1])] if m else [], set()
        while queue:
            offset = queue.pop(0)
            if offset in seen:
                continue
            seen.add(offset)
            freed: list[int] = []
            if m := re.compile(rb"\s{0,20}xref").match(self.data, offset):
                pos = m.end()
                while m := re.compile(rb"\s*(\d{1,10})\s+(\d{1,10})(?=\s)").match(self.data, pos):
                    pos, first = m.end(), int(m[1])
                    entry = re.compile(rb"\s*(\d{1,10})\s+(\d{1,5})\s+([nf])")
                    for num in range(first, first + int(m[2])):
                        e = entry.match(self.data, pos)
                        if not e:
                            break
                        pos = e.end()
                        if e[3] == b"n":
                            self.xref.setdefault(num, int(e[1]))
                        else:
                            freed.append(num)
                t = self.data.find(b"trailer", pos)
                d = self.parse(self.data, t + 7)[0] if t >= 0 else None
                d = d if isinstance(d, dict) else {}
                if isinstance(d.get("XRefStm"), int):  # a hybrid file: this stream comes before the older tables
                    self.read_xref_stream(d["XRefStm"])
            else:
                d = self.read_xref_stream(offset)
            for num in freed:
                self.xref.setdefault(num, None)
            self.trailer = {**d, **self.trailer}
            if isinstance(d.get("Prev"), int):
                queue.append(d["Prev"])

    def read_xref_stream(self, offset: int) -> dict:
        found = self.object_at(offset)
        s = found[1] if found else None
        if not isinstance(s, Stream) or s.d.get("Type") != "XRef":
            return {}
        body, w = self.decode(s), [self.int(x) for x in self.list(s.d.get("W"))]
        if len(w) < 3 or min(w) < 0 or not 0 < sum(w) < 64:
            return {}
        index = self.list(s.d.get("Index")) or [0, self.int(s.d.get("Size"))]
        a, b, row, pos = w[0], w[0] + w[1], sum(w), 0
        for first, count in zip(index[::2], index[1::2]):
            for num in range(first, first + count):
                if pos + row > len(body):
                    break
                e, pos = body[pos:pos + row], pos + row
                kind = int.from_bytes(e[:a], "big") if a else 1
                x, y = int.from_bytes(e[a:b], "big"), int.from_bytes(e[b:], "big")
                self.xref.setdefault(num, x if kind == 1 else (x, y) if kind == 2 else None)
            if len(self.xref) > MAX_OBJECTS:
                raise PdfError("This PDF has too many objects to read safely.")
        return s.d

    def rebuild(self):
        """Ignore the cross-reference data and scan the file for objects; the last definition wins."""
        self.rebuilt = True
        self.cache, self.containers = {}, {}
        starts, nums = [], []
        for m in re.finditer(rb"(?<!\d)(\d{1,10})[\0\t\n\f\r ]{1,20}\d{1,7}[\0\t\n\f\r ]{1,20}obj", self.data):
            starts.append(m.start())
            nums.append(int(m[1]))
            if len(nums) > MAX_OBJECTS:
                raise PdfError("This PDF has too many objects to read safely.")
        self.xref = dict(zip(nums, starts))

        def objects_with(marker: bytes):
            last = -1
            for m in re.finditer(marker, self.data):
                i = bisect_right(starts, m.start()) - 1
                if i > last:
                    last = i
                    if self.xref.get(nums[i]) == starts[i]:
                        yield nums[i], starts[i]
        for m in re.finditer(rb"trailer", self.data):
            d = self.parse(self.data, m.end())[0]
            if isinstance(d, dict):
                self.trailer = {**self.trailer, **d}
        for num, _ in list(objects_with(rb"/XRef\b")):
            d = self.dict(Ref(num, 0))
            self.trailer = {**self.trailer, **{k: d[k] for k in ("Root", "Encrypt", "ID", "Info") if k in d}}
        self.set_up_encryption()
        self.cache = {}
        for num, offset in list(objects_with(rb"/ObjStm\b")):
            for i, inner in enumerate(self.container(num)[1]):
                known = self.xref.get(inner)
                if known is None or isinstance(known, tuple) or known < offset:
                    self.xref[inner] = (num, i)
        self.cache = {}
        if not isinstance(self.get(self.dict(self.trailer.get("Root")), "Pages"), dict):
            for num in list(self.xref):
                if self.dict(Ref(num, 0)).get("Type") == "Catalog":
                    self.trailer["Root"] = Ref(num, 0)

    # encryption

    def set_up_encryption(self):
        ref = self.trailer.get("Encrypt")
        if not ref or self.crypt:
            return
        self.crypt_id = ref.num if isinstance(ref, Ref) else None
        e = self.dict(ref)
        if not e:
            return
        if e.get("Filter") != "Standard":
            raise PdfError("This PDF is protected with a certificate or a special security program, so it cannot be read here.")
        v, r, n = self.int(e.get("V")), self.int(e.get("R")), self.int(e.get("Length"), 40) // 8
        o, u = self.get(e, "O"), self.get(e, "U")
        if not isinstance(o, bytes) or not isinstance(u, bytes) or v not in (1, 2, 4, 5):
            raise PdfError("This PDF is encrypted in a way this reader does not know.")
        methods = []
        for which in ("StmF", "StrF"):
            if v < 4:
                methods.append("V2")
                continue
            name = self.get(e, which) or "Identity"
            f = self.dict(self.dict(e.get("CF")).get(name))
            methods.append("None" if name == "Identity" else str(self.get(f, "CFM") or "None"))
            if v == 4:
                n = 16
        locked = PdfError("This PDF needs a password. Open it in your PDF reader, save a copy without the password, and use that copy.")
        if v == 5:
            if len(u) < 48:
                raise locked
            if self.hash5(u[32:40], r) != u[:32]:
                raise locked
            ue = self.get(e, "UE")
            key = aes_decrypt(self.hash5(u[40:48], r), bytes(16), ue[:32] if isinstance(ue, bytes) else b"")
        else:
            n = 5 if r == 2 else min(max(n, 5), 16)
            ids = self.list(self.trailer.get("ID"))
            file_id = ids[0] if ids and isinstance(ids[0], bytes) else b""
            base = PAD + o[:32] + (self.int(e.get("P")) & 0xFFFFFFFF).to_bytes(4, "little") + file_id
            if r >= 4 and self.get(e, "EncryptMetadata") is False:
                base += b"\xff" * 4
            key = md5(base)
            if r >= 3:
                for _ in range(50):
                    key = md5(key[:n])
            key = key[:n]
            if r == 2:
                ok = rc4(key, PAD) == u[:32]
            else:
                x = md5(PAD + file_id)
                for i in range(20):
                    x = rc4(bytes(c ^ i for c in key), x)
                ok = x == u[:16]
            if not ok:
                raise locked
        self.crypt = key, methods[0], methods[1]
        self.cache = {}

    @staticmethod
    def hash5(salt: bytes, r: int) -> bytes:
        """The AES-256 password hash (revisions 5 and 6) of the empty password."""
        k = hashlib.sha256(salt).digest()
        i = 0
        while r >= 6:
            e = aes_encrypt(k[:16], k[16:32], k * 64)
            k = (hashlib.sha256, hashlib.sha384, hashlib.sha512)[sum(e[:16]) % 3](e).digest()
            i += 1
            if i >= 64 and e[-1] <= i - 32:
                break
        return k[:32]

    def identity_crypt(self, d: dict) -> bool:
        filters = self.resolve(d.get("Filter"))
        if (filters[:1] if isinstance(filters, list) else [filters]) != ["Crypt"]:
            return False
        params = self.resolve(d.get("DecodeParms"))
        return self.dict(params[0] if isinstance(params, list) and params else params).get("Name", "Identity") == "Identity"

    def decrypt(self, data: bytes, num: int, gen: int, stream: bool) -> bytes:
        key, stream_method, string_method = self.crypt
        method = stream_method if stream else string_method
        if method == "None":
            return data
        if method != "AESV3":
            key = md5(key + num.to_bytes(4, "little")[:3] + gen.to_bytes(4, "little")[:2] + (b"sAlT" if method == "AESV2" else b""))[:min(len(key) + 5, 16)]
        self.spend(len(data) // (2 if method == "V2" else 20))
        if method == "V2":
            return rc4(key, data)
        out = aes_decrypt(key, data[:16], data[16:])
        return out[:-out[-1]] if out and 0 < out[-1] <= 16 else out

    # pages

    def pages(self) -> list[dict]:
        found: list[dict] = []
        root = self.dict(self.trailer.get("Root")).get("Pages")
        stack, seen = [(root, {})], set()
        while stack:
            ref, inherited = stack.pop()
            if isinstance(ref, Ref):
                if ref.num in seen:
                    continue
                seen.add(ref.num)
            node = self.resolve(ref)
            if not isinstance(node, dict):
                continue
            node = {**inherited, **node}
            if isinstance(self.get(node, "Kids"), list):
                self.spend(len(self.get(node, "Kids")))
                keep = {k: node[k] for k in ("Resources", "MediaBox", "CropBox", "Rotate") if k in node}
                stack.extend((k, keep) for k in reversed(self.get(node, "Kids")))
            else:
                found.append(node)
                if len(found) > MAX_PAGES:
                    raise PdfError(f"This PDF has more than {MAX_PAGES} pages. Split it and read the parts.")
        if not found:  # the page tree is lost: take the pages in the order of the file
            if not self.rebuilt:
                self.rebuild()
            found = [d for num in sorted(self.xref) if (d := self.dict(Ref(num, 0))).get("Type") == "Page"][:MAX_PAGES]
        if not found:
            raise PdfError("This PDF is damaged and no pages could be found in it.")
        return found


def md5(b: bytes) -> bytes:
    return hashlib.md5(b, usedforsecurity=False).digest()


# --- fonts ----------------------------------------------------------------------------------------


class CodeMap:
    """Codes to values: single entries, and ranges kept as ranges so that a short file cannot ask for millions of entries."""

    def __init__(self):
        self.one: dict[int, object] = {}
        self.ranges: list[tuple[int, int, object]] = []
        self.spaces: list[tuple[int, int, int]] = []  # (bytes per code, first, last)

    def get(self, code: int):
        """(value, offset into the range) or None"""
        if code in self.one:
            return self.one[code], 0
        for lo, hi, v in reversed(self.ranges):
            if lo <= code <= hi:
                return v, code - lo
        return None


def read_cmap(doc: Document, data: bytes) -> CodeMap:
    """Both kinds: ToUnicode (bfchar, bfrange: values are UTF-16 bytes) and encodings (cidchar, cidrange: values are numbers)."""
    cmap = CodeMap()
    end = 0
    while (m := re.compile(rb"begin(codespacerange|bfchar|bfrange|cidchar|cidrange)").search(data, end)):
        end = data.find(b"end" + m[1], m.end())
        if end < 0:
            break
        items = doc.parse(b"[" + data[m.end():end] + b"]", 0)[0] or []
        step = 2 if m[1].endswith(b"char") else 3 if m[1] != b"codespacerange" else 2
        for i in range(0, len(items) - step + 1, step):
            lo, hi, v = items[i], items[i + step - 2] if step == 3 else items[i], items[i + step - 1]
            if not isinstance(lo, bytes):
                continue
            a = int.from_bytes(lo, "big")
            if m[1] == b"codespacerange":
                if isinstance(v, bytes) and 0 < len(lo) <= 4:
                    cmap.spaces.append((len(lo), a, int.from_bytes(v, "big")))
            elif step == 2:
                cmap.one[a] = v
            elif isinstance(hi, bytes):
                b = int.from_bytes(hi, "big")
                if isinstance(v, list):
                    cmap.one.update(zip(range(a, b + 1), v))
                elif a == b:
                    cmap.one[a] = v
                else:
                    cmap.ranges.append((a, b, v))
    return cmap


def u16(b: bytes, i: int) -> int:
    return b[i] << 8 | b[i + 1]


def truetype_names(font: bytes) -> tuple[dict[int, str], dict[int, int]]:
    """From an embedded TrueType font: glyph number to text, and character code to glyph number for symbol fonts."""
    text: dict[int, str] = {}
    codes: dict[int, int] = {}
    tables = {font[i:i + 4]: int.from_bytes(font[i + 8:i + 12], "big") for i in range(12, 12 + 16 * u16(font, 4), 16)}
    if at := tables.get(b"cmap"):
        for i in range(at + 4, at + 4 + 8 * min(u16(font, at + 2), 40), 8):
            platform, encoding, sub = u16(font, i), u16(font, i + 2), at + int.from_bytes(font[i + 4:i + 8], "big")
            pairs: list[tuple[int, int]] = []
            kind = u16(font, sub)
            if kind == 0:
                pairs = list(enumerate(font[sub + 6:sub + 262]))
            elif kind == 6:
                first = u16(font, sub + 6)
                pairs = [(first + j, u16(font, sub + 10 + 2 * j)) for j in range(u16(font, sub + 8))]
            elif kind == 4:
                n = u16(font, sub + 6)
                for s in range(sub + 14, sub + 14 + n, 2):
                    last, first, delta, off = u16(font, s), u16(font, s + n + 2), u16(font, s + 2 * n + 2), u16(font, s + 3 * n + 2)
                    if len(pairs) > 70000:
                        break
                    for c in range(first, min(last, 0xFFFE) + 1):
                        g = c
                        if off:
                            at2 = s + 3 * n + 2 + off + 2 * (c - first)
                            g = u16(font, at2) if at2 + 1 < len(font) else 0
                        pairs.append((c, g + delta & 0xFFFF if g or not off else 0))
            elif kind == 12:
                for j in range(min(int.from_bytes(font[sub + 12:sub + 16], "big"), 20000)):
                    first, last, g = (int.from_bytes(font[sub + 16 + 12 * j + k:sub + 20 + 12 * j + k], "big") for k in (0, 4, 8))
                    if len(pairs) > 70000:
                        break
                    pairs += [(c, g + c - first) for c in range(first, min(last, first + 70000, 0x10FFFF) + 1)]
            unicode = platform == 0 or (platform == 3 and encoding in (1, 10))
            for c, g in pairs:
                if g and unicode and not 0xD800 <= c < 0xE000:
                    text.setdefault(g, chr(c))
                elif g and not unicode:
                    codes.setdefault(c & 0xFF if c >= 0xF000 else c, g)
    if (at := tables.get(b"post")) and int.from_bytes(font[at:at + 4], "big") == 0x20000:
        count = u16(font, at + 32)
        index = [u16(font, at + 34 + 2 * i) for i in range(count)]
        names, p = [], at + 34 + 2 * count
        while p < len(font) and len(names) < 65536:
            names.append(font[p + 1:p + 1 + font[p]].decode("latin-1"))
            p += 1 + font[p]
        for g, i in enumerate(index):
            t = glyph_text(names[i - 258]) if 258 <= i < 258 + len(names) else glyph_text(MAC_GLYPHS[i]) if i < 258 else None
            if t:
                text.setdefault(g, t)
    return text, codes


# The order of glyphs that the "post" table of TrueType fonts takes for granted
MAC_GLYPHS = (".notdef .null nonmarkingreturn space exclam quotedbl numbersign dollar percent ampersand quotesingle " + " ".join(GLYPH_ORDER[8:64])
              + " grave " + " ".join(GLYPH_ORDER[65:95]) + """ Adieresis Aring Ccedilla Eacute Ntilde Odieresis Udieresis aacute agrave
acircumflex adieresis atilde aring ccedilla eacute egrave ecircumflex edieresis iacute igrave icircumflex idieresis ntilde oacute
ograve ocircumflex odieresis otilde uacute ugrave ucircumflex udieresis dagger degree cent sterling section bullet paragraph
germandbls registered copyright trademark acute dieresis notequal AE Oslash infinity plusminus lessequal greaterequal yen mu
partialdiff summation product pi integral ordfeminine ordmasculine Omega ae oslash questiondown exclamdown logicalnot radical florin
approxequal Delta guillemotleft guillemotright ellipsis nonbreakingspace Agrave Atilde Otilde OE oe endash emdash quotedblleft
quotedblright quoteleft quoteright divide lozenge ydieresis Ydieresis fraction currency guilsinglleft guilsinglright fi fl daggerdbl
periodcentered quotesinglbase quotedblbase perthousand Acircumflex Ecircumflex Aacute Edieresis Egrave Iacute Icircumflex Idieresis
Igrave Oacute Ocircumflex apple Ograve Uacute Ucircumflex Ugrave dotlessi circumflex tilde macron breve dotaccent ring cedilla
hungarumlaut ogonek caron Lslash lslash Scaron scaron Zcaron zcaron brokenbar Eth eth Yacute yacute Thorn thorn minus multiply
onesuperior twosuperior threesuperior onehalf onequarter threequarters franc Gbreve gbreve Idotaccent Scedilla scedilla Cacute cacute
Ccaron ccaron dcroat""").split()


def cff_index(b: bytes, p: int) -> tuple[list[tuple[int, int]], int]:
    count = u16(b, p)
    if not count:
        return [], p + 2
    size, base = b[p + 2], p + 3
    at = [int.from_bytes(b[base + size * i:base + size * (i + 1)], "big") for i in range(count + 1)]
    data = base + size * (count + 1) - 1
    return [(data + x, data + y) for x, y in zip(at, at[1:])], data + at[-1]


def cff_names(b: bytes) -> tuple[list[str | None], dict[int, int], bool]:
    """From an embedded CFF font: glyph names in glyph order, code to glyph number, and whether it is keyed by CID (no names)."""
    _, p = cff_index(b, b[2])
    tops, p = cff_index(b, p)
    strings, _ = cff_index(b, p)
    top, args = {}, []
    i, end = tops[0]
    while i < end:
        c = b[i]
        i += 1
        if c <= 21:
            if c == 12:
                c = 1200 + b[i]
                i += 1
            top[c], args = args, []
        elif c == 28:
            args.append(u16(b, i))
            i += 2
        elif c == 29:
            args.append(int.from_bytes(b[i:i + 4], "big"))
            i += 4
        elif c == 30:
            while b[i] & 15 != 15 and b[i] >> 4 != 15:
                i += 1
            i += 1
            args.append(0)
        elif c < 247:
            args.append(c - 139)
        else:
            args.append((c - 247) * 256 + b[i] + 108 if c < 251 else -(c - 251) * 256 - b[i] - 108)
            i += 1
    if 1230 in top:
        return [], {}, True
    count = u16(b, top[17][0])

    def name(sid: int) -> str | None:
        if sid <= len(GLYPH_ORDER):
            return GLYPH_ORDER[sid - 1] if sid else None
        if sid < 391:
            return {266: "ff", 267: "ffi", 268: "ffl"}.get(sid)
        return b[slice(*strings[sid - 391])].decode("latin-1") if sid - 391 < len(strings) else None
    p = top.get(15, [0])[0]
    sids = [0]
    if p <= 2:
        sids = list(range(count)) if p == 0 else [0] * count
    elif b[p] == 0:
        sids += [u16(b, p + 1 + 2 * i) for i in range(count - 1)]
    else:
        wide, p = b[p] == 2, p + 1
        while len(sids) < count:
            first, left = u16(b, p), u16(b, p + 2) if wide else b[p + 2]
            sids += range(first, first + left + 1)
            p += 4 if wide else 3
    names = [name(s) for s in sids[:count]]
    codes: dict[int, int] = {}
    p = top.get(16, [0])[0]
    if p == 0:
        where = {n: g for g, n in enumerate(names) if n}
        codes = {c: where[n] for c, n in enumerate(STANDARD) if n in where}
    elif p > 1:
        kind, n, g = b[p], b[p + 1], 1
        p += 2
        if kind & 127 == 0:
            codes = {b[p + i]: i + 1 for i in range(n)}
            p += n
        else:
            for i in range(n):
                for c in range(b[p + 2 * i], b[p + 2 * i] + b[p + 2 * i + 1] + 1):
                    codes[c] = g
                    g += 1
            p += 2 * n
        if kind & 128:
            for i in range(b[p]):
                extra = name(u16(b, p + 2 + 3 * i))
                if extra:
                    names.append(extra)
                    codes[b[p + 1 + 3 * i]] = len(names) - 1
    return names, codes, False


BROKEN = (IndexError, ValueError, TypeError, KeyError, AttributeError, OverflowError, ZeroDivisionError)


class Font:
    """decode(bytes) gives (text, width in ems, is the one-byte code 32) for each code; text is None for a space."""

    def __init__(self, doc: Document, d: dict):
        self.doc = doc
        self.cache: dict[int, tuple] = {}
        self.vertical = False
        self.em = 1.0  # the height of the font compared with its size; only Type 3 fonts differ
        self.composite = doc.get(d, "Subtype") == "Type0"
        name = str(doc.get(d, "BaseFont") or "")
        self.name = name[7:] if name[6:7] == "+" else name
        tu = doc.get(d, "ToUnicode")
        self.to_unicode = read_cmap(doc, doc.decode(tu)) if isinstance(tu, Stream) else None
        if self.composite:
            self.set_up_composite(d)
        else:
            self.set_up_simple(d)
        # Symbol fonts put their glyphs in the private area of Unicode, at U+F000 + code
        self.private = SYMBOL if "Symbol" in self.name and "Emoji" not in self.name and "Segoe" not in self.name else None
        if "Wingdings" in self.name and self.name[-1] not in "23":
            self.private = {c - 32: t for c, t in WINGDINGS.items()}

    def program(self, descriptor: dict) -> tuple[str, bytes]:
        for key in ("FontFile", "FontFile2", "FontFile3"):
            s = self.doc.get(descriptor, key)
            if isinstance(s, Stream):
                data = self.doc.decode(s)
                self.doc.spend(len(data))
                if data[:4] == b"OTTO":
                    for i in range(12, 12 + 16 * u16(data, 4), 16):
                        if data[i:i + 4] == b"CFF ":
                            return "cff", data[int.from_bytes(data[i + 8:i + 12], "big"):]
                if data[:4] in (b"\0\1\0\0", b"true"):
                    return "truetype", data
                return ("cff", data) if data[:1] == b"\1" else ("type1", data)
        return "", b""

    # one byte per code

    def set_up_simple(self, d: dict):
        doc = self.doc
        descriptor = doc.dict(d.get("FontDescriptor"))
        encoding = doc.get(d, "Encoding")
        type3 = doc.get(d, "Subtype") == "Type3"
        symbolic = doc.int(descriptor.get("Flags")) & 4
        base = encoding if isinstance(encoding, Name) else self.doc.get(encoding, "BaseEncoding")
        chars: list[str | None]
        if base == "WinAnsiEncoding":
            chars = list(bytes(range(256)).decode("cp1252", "replace").replace("\x7f", "•").replace(UNKNOWN, "•"))
        elif base == "MacRomanEncoding":
            chars = list(bytes(range(256)).decode("mac_roman"))
        elif self.name.startswith("Symbol") and not self.to_unicode:
            chars = [None] * 32 + list(SYMBOL)
        elif "Dingbats" in self.name:
            chars = [None] * 32 + list(DINGBATS)
        elif type3:
            chars = [None] * 256
        else:
            chars = [GLYPHS.get(n) for n in STANDARD]
            if "FontFile" in descriptor or "FontFile2" in descriptor or "FontFile3" in descriptor:
                try:
                    chars = self.built_in(descriptor) if symbolic or base != "StandardEncoding" else chars
                except BROKEN:
                    chars = [None] * 256
        if isinstance(encoding, dict):
            code = 0
            for x in doc.list(encoding.get("Differences")):
                x = doc.resolve(x)
                if isinstance(x, (int, float)):
                    code = int(x)
                elif isinstance(x, Name):
                    if 0 <= code < 256:
                        chars[code] = glyph_text(x)
                    code += 1
        self.chars = chars
        first = doc.int(d.get("FirstChar"))
        widths = [doc.resolve(w) for w in doc.list(d.get("Widths"))[:256]]
        self.widths = {first + i: w for i, w in enumerate(widths) if isinstance(w, (int, float))}
        self.scale, self.standard = 0.001, None
        if type3:
            m = doc.numbers(d.get("FontMatrix"), 6) or [0.001, 0, 0, 0.001, 0, 0]
            self.scale = abs(m[0]) or abs(m[1])
            box = doc.numbers(d.get("FontBBox"), 4)
            self.em = (box and (abs(box[3] - box[1]) * abs(m[3]) or 0)) or abs(m[3]) * 1000
            self.em = self.em if 0.2 < self.em < 5 else 1.0
        elif not self.widths:
            low = self.name.lower()
            bold, slanted = "bold" in low, "italic" in low or "oblique" in low
            self.standard = (None if "cour" in low or "mono" in low else
                             ASCII_WIDTHS[2 + bold + 2 * slanted if "times" in low or "roman" in low or "serif" in low else bold])
            if self.standard is None:
                self.widths = dict.fromkeys(range(256), 600)
        self.missing = doc.int(descriptor.get("MissingWidth"))

    def built_in(self, descriptor: dict) -> list[str | None]:
        """What the embedded font itself says about its codes."""
        kind, data = self.program(descriptor)
        if kind == "cff":
            names, codes, _ = cff_names(data)
            return [glyph_text(names[codes[c]] or "") if codes.get(c, len(names)) < len(names) else None for c in range(256)]
        if kind == "truetype":
            text, codes = truetype_names(data)
            return [text.get(codes[c]) if c in codes else None for c in range(256)] if codes else [GLYPHS.get(n) for n in STANDARD]
        head = data.split(b"eexec")[0]
        if re.search(rb"/Encoding\s+StandardEncoding", head):
            return [GLYPHS.get(n) for n in STANDARD]
        chars: list[str | None] = [None] * 256
        for m in re.finditer(rb"dup\s+(\d{1,3})\s*/([^\s/]{1,60})\s+put", head):
            if int(m[1]) < 256:
                chars[int(m[1])] = glyph_text(m[2].decode("latin-1"))
        return chars

    def simple(self, code: int) -> tuple:
        text = self.lookup(code)
        if text is None:
            text = clean(self.chars[code]) or UNKNOWN
        w = self.widths.get(code, self.missing)
        if self.standard and code not in self.widths:
            c = self.chars[code] or " "
            base = unicodedata.normalize("NFD", c)[0]
            w = self.standard[ord(base) - 32] if " " <= base <= "~" else OTHER_WIDTHS.get(c, 556)
        return (None if text.isspace() else text), w * self.scale, code == 32

    # several bytes per code

    def set_up_composite(self, d: dict):
        doc = self.doc
        descendants = doc.list(d.get("DescendantFonts"))
        cid = doc.dict(descendants[0]) if descendants else {}
        encoding = doc.get(d, "Encoding")
        self.codec, self.cids = None, None
        if isinstance(encoding, Stream):
            self.cids = read_cmap(doc, doc.decode(encoding))
            self.vertical = doc.int(encoding.d.get("WMode")) == 1
        elif isinstance(encoding, str):
            self.vertical = encoding.endswith("V")
            self.codec = next((c for prefix, c in CJK_CODECS if encoding.startswith(prefix)), None)
        self.default = doc.resolve(cid.get("DW"))
        self.default = self.default if isinstance(self.default, (int, float)) else 1000
        self.widths = {}
        self.width_ranges = []
        w, i = doc.list(cid.get("W")), 0
        while i + 1 < len(w):
            first, second = doc.resolve(w[i]), doc.resolve(w[i + 1])
            if isinstance(second, list):
                doc.spend(len(second))
                self.widths.update((first + j, x) for j, x in enumerate(second) if isinstance(first, int) and isinstance(x, (int, float)))
                i += 2
            else:
                third = doc.resolve(w[i + 2]) if i + 2 < len(w) else None
                if all(isinstance(x, (int, float)) for x in (first, second, third)):
                    self.width_ranges.append((first, second, third))
                i += 3
        self.glyphs, self.names, self.gids = None, [], None
        if not self.to_unicode and not self.codec:
            try:
                kind, data = self.program(doc.dict(cid.get("FontDescriptor")))
                if kind == "truetype":
                    self.glyphs = truetype_names(data)[0]
                    g = doc.get(cid, "CIDToGIDMap")
                    self.gids = doc.decode(g) if isinstance(g, Stream) else None
                elif kind == "cff":
                    self.glyphs = {g: t for g, n in enumerate(cff_names(data)[0]) if n and (t := glyph_text(n))}
            except BROKEN:
                pass

    def wide(self, code: int, size: int, raw: bytes) -> tuple:
        cid = code
        if self.cids:
            hit = self.cids.get(code)
            self.doc.spend(len(self.cids.ranges) // 10)
            cid = hit[0] + hit[1] if hit and isinstance(hit[0], int) else 0
        text = self.lookup(code)
        if text is None and self.codec:
            text = clean(raw.decode(self.codec, "replace"))
        if text is None and self.glyphs:
            gid = cid if self.gids is None else u16(self.gids, 2 * cid) if 2 * cid + 1 < len(self.gids) else 0
            text = clean(self.glyphs.get(gid))
        if text is None:
            text = UNKNOWN
        w = self.widths.get(cid)
        if w is None:
            self.doc.spend(len(self.width_ranges) // 10)
            w = next((x for a, b, x in self.width_ranges if a <= cid <= b), self.default)
        if self.vertical:
            w = 1000
        return (None if text.isspace() else text), w * 0.001, size == 1 and code == 32

    def lookup(self, code: int) -> str | None:
        """What ToUnicode says; None when it says nothing useful."""
        if not self.to_unicode:
            return None
        self.doc.spend(len(self.to_unicode.ranges) // 10)
        hit = self.to_unicode.get(code)
        if not hit or not isinstance(hit[0], bytes) or not hit[0]:
            return None
        b, offset = hit
        if len(b) == 1:
            b = b"\0" + b
        if offset:
            b = b[:-2] + ((u16(b, len(b) - 2) + offset) & 0xFFFF).to_bytes(2, "big")
        text = decode16(b)
        if len(text) == 1 and 0xF020 <= ord(text) <= 0xF0FF and self.private:
            i = ord(text) - 0xF020
            text = (self.private[i] if self.private is SYMBOL else self.private.get(i)) or text
        text = clean(text)
        return None if text == UNKNOWN else text

    def decode(self, s: bytes) -> list[tuple]:
        cache, out = self.cache, []
        if not self.composite:
            for c in s:
                g = cache.get(c)
                if g is None:
                    g = cache[c] = self.simple(c)
                out.append(g)
            return out
        spaces = self.cids.spaces if self.cids else None
        if not spaces and not self.codec or spaces and all(n == 2 for n, _, _ in spaces) or self.codec == "utf-16-be":
            for i in range(0, len(s) - 1, 2):
                c = s[i] << 8 | s[i + 1]
                g = cache.get(c)
                if g is None:
                    g = cache[c] = self.wide(c, 2, s[i:i + 2])
                out.append(g)
            return out
        i = 0
        while i < len(s):
            if self.codec:
                size = 1 if s[i] < 0x80 or (self.codec == "cp932" and 0xA0 <= s[i] < 0xE0) else 2
            else:
                size = next((n for n, lo, hi in sorted(spaces) if all(
                    a <= c <= b for a, c, b in zip(lo.to_bytes(n, "big"), s[i:i + n].ljust(n, b"\0"), hi.to_bytes(n, "big")))), min(n for n, _, _ in spaces))
            raw = s[i:i + size]
            code = int.from_bytes(raw, "big")
            g = cache.get((size, code))
            if g is None:
                g = cache[size, code] = self.wide(code, size, raw)
            out.append(g)
            i += size
        return out


# --- page content ---------------------------------------------------------------------------------

WORD_GAP = 0.13    # a gap wider than this part of the font size separates two words
PLACED_GAP = 0.1   # the same between pieces that the file places one by one
LABEL_GAP = 0.06   # the same after "2.1" or "(a)" before a capital, where converters leave very little room
LABEL = re.compile(r"\(?[0-9A-Za-z]{1,4}(?:\.\d+)*[.)]|\d+(?:\.\d+)+")
COLUMN_GAP = 0.9   # and wider than this, two pieces of a line that may belong to different columns


def multiply(m, n):
    a, b, c, d, e, f = m
    g, h, i, j, k, l = n
    return a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + l


def placed_gap(before: str, after: str | None, size: float, new_size: float) -> float:
    """The widest gap inside a word when the file places both parts one by one."""
    if after and (after[0].isupper() or after[0] in "“\"") and LABEL.fullmatch(before):
        return LABEL_GAP
    return PLACED_GAP if 0.95 < size / new_size < 1.05 else WORD_GAP  # small capitals change size inside the word


def word_gap(font: Font, items: list) -> float:
    """The gap that separates words in a list of single glyphs that may all be set apart (letter spacing)."""
    strings = [i for i in items if type(i) is bytes]
    if len(strings) < 5 or any(len(i) != 1 + font.composite for i in strings):
        return WORD_GAP
    gaps = sorted(-i * 0.001 for i in items if type(i) is float)
    usual = gaps[len(gaps) // 3] if len(gaps) >= 0.7 * len(strings) else 0
    if usual <= 0.02 or (usual > WORD_GAP and sum((font.decode(i)[0][0] or "").isalpha() for i in strings) < 0.8 * len(strings)):
        return WORD_GAP
    return max(WORD_GAP + usual, 1.5 * usual)


class Piece:
    """Glyphs drawn one after another without a space, in page coordinates (y down)."""
    __slots__ = ("x0", "y0", "x1", "y1", "size", "text", "space", "ux", "uy", "invisible", "order")

    def __init__(self, x, y, size, ux, uy, invisible):
        self.x0 = self.x1 = x
        self.y0 = self.y1 = y
        self.size, self.ux, self.uy, self.invisible = size, ux, uy, invisible
        self.text: list[str] = []
        self.space = False


class Page:
    def __init__(self, doc: Document, page: dict):
        self.doc = doc
        media = doc.numbers(page.get("MediaBox"), 4) or [0, 0, 612, 792]
        x0, x1 = sorted(media[::2])
        y0, y1 = sorted(media[1::2])
        if crop := doc.numbers(page.get("CropBox"), 4):
            cx0, cx1 = sorted(crop[::2])
            cy0, cy1 = sorted(crop[1::2])
            if min(x1, cx1) - max(x0, cx0) > 1 and min(y1, cy1) - max(y0, cy0) > 1:
                x0, x1, y0, y1 = max(x0, cx0), min(x1, cx1), max(y0, cy0), min(y1, cy1)
        if not (1 < x1 - x0 < 1e6 and 1 < y1 - y0 < 1e6):
            x0, y0, x1, y1 = 0, 0, 612, 792
        turn = doc.int(page.get("Rotate")) // 90 % 4
        self.base = ((1, 0, 0, -1, -x0, y1), (0, 1, 1, 0, -y0, -x0), (-1, 0, 0, 1, x1, -y0), (0, -1, -1, 0, y1, x1))[turn]
        self.width, self.height = (y1 - y0, x1 - x0) if turn % 2 else (x1 - x0, y1 - y0)
        self.pieces: list[Piece] = []
        self.piece: Piece | None = None
        self.images = 0
        self.covered = 0.0
        self.actual = None  # while ActualText replaces glyphs: [text, the piece that measures them]
        contents = doc.resolve(page.get("Contents"))
        parts = [doc.resolve(c) for c in contents] if isinstance(contents, list) else [contents]
        body = b"\n".join(doc.decode(p) for p in parts if isinstance(p, Stream))
        self.run(body, doc.dict(page.get("Resources")), self.base, 0)
        for a in doc.list(page.get("Annots")):
            self.annotation(doc.dict(a))
        self.end_piece()
        if self.covered < 0.5 * self.width * self.height:  # invisible text counts only as the text layer of a scan
            self.pieces = [p for p in self.pieces if not p.invisible]

    def annotation(self, a: dict):
        """Filled form fields and typed notes keep their text in an appearance of their own."""
        doc = self.doc
        if doc.get(a, "Subtype") == "Popup" or doc.int(a.get("F")) & 2:
            return
        look = doc.get(doc.dict(a.get("AP")), "N")
        if isinstance(look, dict):
            look = doc.get(look, doc.get(a, "AS"))
        rect = doc.numbers(a.get("Rect"), 4)
        if not isinstance(look, Stream) or not rect:
            return
        box = doc.numbers(look.d.get("BBox"), 4) or [0, 0, 1, 1]
        m = doc.numbers(look.d.get("Matrix"), 6) or (1, 0, 0, 1, 0, 0)
        corners = [multiply((1, 0, 0, 1, x, y), m)[4:] for x in box[::2] for y in box[1::2]]
        left, bottom = min(x for x, _ in corners), min(y for _, y in corners)
        w, h = max(x for x, _ in corners) - left, max(y for _, y in corners) - bottom
        sx = abs(rect[2] - rect[0]) / w if w else 1
        sy = abs(rect[3] - rect[1]) / h if h else 1
        place = (sx, 0, 0, sy, min(rect[::2]) - left * sx, min(rect[1::2]) - bottom * sy)
        self.end_piece()
        self.run(doc.decode(look), doc.dict(look.d.get("Resources")), multiply(multiply(m, place), self.base), 1)

    def font(self, ref) -> Font | None:
        key = ref if isinstance(ref, Ref) else id(ref)
        fonts = self.doc.fonts
        if key not in fonts:
            d = self.doc.resolve(ref)
            try:
                fonts[key] = Font(self.doc, d if isinstance(d, dict) else {})
                if not isinstance(d, dict):  # its text comes out as U+FFFD, because the letters cannot be known
                    self.doc.lost = True
                    fonts[key].chars = [None] * 256
            except BROKEN:
                fonts[key] = None
        return fonts[key]

    def run(self, buf: bytes, resources: dict, ctm, depth: int):
        doc, match = self.doc, TOKEN.match
        fonts = doc.dict(resources.get("Font"))
        pos, args, outer = 0, [], None
        saved: list[tuple] = []
        marks: list[bool] = []
        font, size, tc, tw, tz, tl, ts, mode = None, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0
        tm = lm = (1, 0, 0, 1, 0, 0)
        done = 0
        while m := match(buf, pos):
            pos, kind = m.end(), m.lastindex
            if kind == 1:
                t = m[1]
                args.append(float(t) if len(t) < 25 else 0.0)
                if len(args) > 100_000:
                    doc.spend(len(args))
                    args.clear()
                continue
            if kind == 4:
                args.append(unescape(m[4]))
                continue
            if kind == 6:
                args.append(unhex(m[6]))
                continue
            if kind == 3:
                args.append(to_name(m[3]))
                continue
            if kind == 5:
                t = m[5]
                if t == b"[":
                    if outer is None:
                        outer, args = args, []
                elif t == b"]":
                    if outer is not None:
                        outer.append(args)
                        args, outer = outer, None
                elif t == b"<<":
                    v, pos = doc.parse(buf, m.start(5))
                    args.append(v)
                continue
            if kind == 8 and m[8] == b"(":
                v, pos = long_string(buf, pos)
                args.append(v)
                continue
            if kind != 2:
                continue
            op = m[2]
            if outer is not None:  # an array that was never closed
                args, outer = outer + [args], None
            done += 1
            if done >= 1024:  # drawings hold millions of these, and they are cheap
                doc.spend(done // 4)
                done = 0
            try:
                if op in (b"TJ", b"Tj", b"'", b'"'):
                    if op == b"'" or op == b'"':
                        if op == b'"':
                            tw, tc = args[-3], args[-2]
                        tm = lm = multiply((1, 0, 0, 1, 0, -tl), lm)
                    if font and size:
                        trm = multiply(multiply((size * tz, 0, 0, size, 0, ts), tm), ctm)
                        shown = args[-1]
                        tx = self.show(font, shown if isinstance(shown, list) else [shown], trm, tc / size, tw / size, mode == 3)
                        tm = multiply((1, 0, 0, 1, 0, tx * size) if font.vertical else (1, 0, 0, 1, tx * size * tz, 0), tm)
                elif op == b"Td" or op == b"TD":
                    if op == b"TD":
                        tl = -args[-1]
                    tm = lm = multiply((1, 0, 0, 1, args[-2], args[-1]), lm)
                elif op == b"Tm":
                    a, b, c, d, e, f = args[-6:]
                    tm = lm = (a + 0.0, b + 0.0, c + 0.0, d + 0.0, e + 0.0, f + 0.0)
                elif op == b"T*":
                    tm = lm = multiply((1, 0, 0, 1, 0, -tl), lm)
                elif op == b"Tf":
                    size = args[-1] + 0.0
                    font = self.font(fonts.get(args[-2]))
                elif op == b"cm":
                    a, b, c, d, e, f = args[-6:]
                    ctm = multiply((a + 0.0, b + 0.0, c + 0.0, d + 0.0, e + 0.0, f + 0.0), ctm)
                elif op == b"q":
                    if len(saved) < 1000:
                        saved.append((ctm, font, size, tc, tw, tz, tl, ts, mode))
                elif op == b"Q":
                    if saved:
                        ctm, font, size, tc, tw, tz, tl, ts, mode = saved.pop()
                elif op == b"BT":
                    tm = lm = (1, 0, 0, 1, 0, 0)
                elif op == b"Tc":
                    tc = args[-1] + 0.0
                elif op == b"Tw":
                    tw = args[-1] + 0.0
                elif op == b"Tz":
                    tz = args[-1] / 100
                elif op == b"TL":
                    tl = args[-1] + 0.0
                elif op == b"Ts":
                    ts = args[-1] + 0.0
                elif op == b"Tr":
                    mode = int(args[-1])
                elif op == b"Do":
                    x = doc.get(doc.dict(resources.get("XObject")), args[-1])
                    if isinstance(x, Stream):
                        kind = doc.get(x.d, "Subtype")
                        if kind == "Image":
                            self.image(ctm)
                        elif kind == "Form" and depth < MAX_NESTING:
                            doc.spend(60)
                            inner = doc.numbers(x.d.get("Matrix"), 6) or (1, 0, 0, 1, 0, 0)
                            own = doc.dict(x.d.get("Resources"))
                            self.run(doc.decode(x), own or resources, multiply(inner, ctm), depth + 1)
                elif op == b"BDC":
                    props = args[-1]
                    if isinstance(props, Name):
                        props = doc.get(doc.dict(resources.get("Properties")), props)
                    actual = doc.get(props, "ActualText")
                    starts = isinstance(actual, bytes) and self.actual is None
                    marks.append(starts)
                    if starts:
                        self.end_piece()
                        self.actual = [text_string(actual), None]
                elif op == b"BMC":
                    marks.append(False)
                elif op == b"EMC":
                    if marks and marks.pop():
                        self.end_actual()
                elif op == b"gs":
                    f = doc.list(doc.dict(doc.dict(resources.get("ExtGState")).get(args[-1])).get("Font"))
                    if len(f) == 2:
                        font, size = self.font(f[0]), float(doc.resolve(f[1]))
                elif op == b"BI":
                    self.image(ctm)
                    pos = self.skip_inline_image(buf, pos)
            except BROKEN:
                pass
            args = []
        doc.spend(done // 4)
        if any(marks):
            self.end_actual()

    def image(self, ctm):
        self.images += 1
        self.covered += min(abs(ctm[0] * ctm[3] - ctm[1] * ctm[2]), self.width * self.height)

    def skip_inline_image(self, buf: bytes, pos: int) -> int:
        """The position after EI. The data can hold any bytes, "EI" too, so its length is computed when it can be."""
        self.doc.spend(50)
        m = re.compile(rb"(.*?)[\0\t\n\f\r ]ID[\0\t\n\f\r ]", re.S).match(buf, pos, pos + 5000)
        if not m:
            return pos
        d = self.doc.parse(b"<<" + m[1] + b">>", 0)[0] or {}
        at = m.end()
        if "F" not in d and "Filter" not in d:
            get = self.doc.int
            w, h = get(d.get("W", d.get("Width"))), get(d.get("H", d.get("Height")))
            space = d.get("CS", d.get("ColorSpace"))
            bits = 1 if d.get("IM", d.get("ImageMask")) else get(d.get("BPC", d.get("BitsPerComponent")), 8)
            bits *= {"RGB": 3, "DeviceRGB": 3, "CMYK": 4, "DeviceCMYK": 4}.get(space, 1) if isinstance(space, str) else 1
            if w >= 0 and h >= 0 and (e := re.compile(rb"\s*EI(?![^\s])").match(buf, at + (w * bits + 7) // 8 * h)):
                return e.end()
        for e in re.compile(rb"\sEI(?=\s|$)").finditer(buf, at):
            if not re.search(rb"[^\t\n\r -~]", buf[e.end():e.end() + 12]):
                return e.end()
        return len(buf)

    # glyphs to pieces

    def show(self, font: Font, items: list, m, tc: float, tw: float, invisible: bool) -> float:
        """Draw strings and adjustments; m maps ems to the page. Returns how far the pen moved, in ems."""
        a, b, c, d, e, f = m
        if font.vertical:
            a, b = -c, -d
        scale = hypot(a, b)
        size = hypot(c, d) * font.em
        if not (1e-3 < scale < 1e5 and 1e-3 < size < 1e5):
            return 0.0
        ux, uy = a / scale, b / scale
        tx, piece = 0.0, self.piece
        widest = word_gap(font, items) if len(items) > 8 else WORD_GAP
        inside = widest
        for item in items:
            if type(item) is float:
                tx -= item * 0.001
                continue
            if type(item) is not bytes:
                continue
            self.doc.spend(len(item))
            glyphs = font.decode(item)
            x, y = e + tx * a, f + tx * b
            if piece:
                dx, dy = x - piece.x1, y - piece.y1
                along, across = (dx * ux + dy * uy) / size, abs(dy * ux - dx * uy) / size
                if not tx and glyphs and along > LABEL_GAP:
                    widest = placed_gap("".join(piece.text), glyphs[0][0], piece.size, size)
                if not (-0.2 < along < widest and across < 0.06 and piece.ux * ux + piece.uy * uy > 0.99
                        and 0.8 < piece.size / size < 1.25 and piece.invisible == invisible):
                    piece = self.accent(piece, glyphs, along, across)
                    if piece is None:
                        self.end_piece()
            for text, w, is_space in glyphs:
                if text is None:
                    if piece:
                        piece.x1, piece.y1 = e + tx * a, f + tx * b
                        piece.space = True
                        self.piece = piece
                        self.end_piece()
                        piece = None
                else:
                    if piece is None:
                        piece = self.piece = Piece(e + tx * a, f + tx * b, size, ux, uy, invisible)
                    piece.text.append(text)
                tx += w + tc + (tw if is_space else 0.0)
            if piece:
                piece.x1, piece.y1 = e + tx * a, f + tx * b
            widest = inside
        self.doc.spend(len(items))
        return -tx if font.vertical else tx

    def accent(self, piece: Piece, glyphs: list, along: float, across: float) -> Piece | None:
        """TeX draws an accented letter as two glyphs on top of each other: make them one letter."""
        if not (-1.2 < along < 0.1 and across < 0.5 and glyphs and glyphs[0][0] and piece.text):
            return None
        mark = SPACING_ACCENTS.get(piece.text[-1])
        if mark and glyphs[0][0][:1].isalpha():
            letter = {"ı": "i", "ȷ": "j"}.get(glyphs[0][0], glyphs[0][0])
            glyphs[0] = (letter[0] + mark + letter[1:], *glyphs[0][1:])
            piece.text.pop()
            return piece
        mark = SPACING_ACCENTS.get(glyphs[0][0])
        if mark and along < -0.1 and piece.text[-1][-1:].isalpha():
            piece.text[-1] = {"ı": "i", "ȷ": "j"}.get(piece.text[-1], piece.text[-1]) + mark
            glyphs[0] = ("", *glyphs[0][1:])
            return piece
        return None

    def end_piece(self):
        p, self.piece = self.piece, None
        if p is None:
            return
        if self.actual:
            first = self.actual[1]
            if first is None:
                self.actual[1] = p
            elif abs((p.y1 - first.y0) * first.ux - (p.x1 - first.x0) * first.uy) < 0.5 * first.size:
                first.x1, first.y1 = p.x1, p.y1
            return
        self.add(p, unicodedata.normalize("NFC", "".join(p.text)))

    def end_actual(self):
        self.end_piece()
        (text, p), self.actual = self.actual, None
        text = clean(re.sub(r"[\x00-\x1f]", " ", text))
        if p is None or not text:
            return
        total, dx, dy, at = len(text), p.x1 - p.x0, p.y1 - p.y0, (p.x0, p.y0)
        for w in re.finditer(r"\S+", text):
            part = Piece(at[0] + dx * w.start() / total, at[1] + dy * w.start() / total, p.size, p.ux, p.uy, p.invisible)
            part.x1, part.y1 = at[0] + dx * w.end() / total, at[1] + dy * w.end() / total
            part.space = w.end() < total or p.space
            self.add(part, unicodedata.normalize("NFC", w[0]))

    def add(self, p: Piece, text: str):
        x, y = (p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2
        if not text or not (-1 <= x <= self.width + 1 and -1 <= y <= self.height + 1):  # also drops NaN
            return
        p.text = text
        p.order = len(self.pieces)
        self.pieces.append(p)
        if p.order > MAX_PIECES:
            raise PdfError("A page of this PDF has too much text to read safely.")


# --- reading order --------------------------------------------------------------------------------


class Segment:
    """Words of one line that belong together; a line of a table or of several columns has several segments."""
    __slots__ = ("x0", "x1", "y", "size", "words", "order", "pieces")

    def __init__(self, pieces: list[Piece]):
        big = max(pieces, key=lambda p: (p.size, len(p.text)))
        self.pieces = pieces
        self.x0, self.x1 = min(p.x0 for p in pieces), max(p.x1 for p in pieces)
        self.y, self.size, self.order = big.y0, big.size, min(p.order for p in pieces)

    def make_words(self):
        self.pieces.sort(key=lambda p: p.x0)
        tracked = letter_spacing(self.pieces)
        self.words = []
        last = None
        for p in self.pieces:
            gap = p.x0 - last.x1 if last else 0
            limit = placed_gap(last.text, p.text, last.size, p.size) if last else 0
            if last and not last.space and (gap <= limit * max(last.size, p.size) or (tracked and gap <= tracked)):
                w = self.words[-1]
                self.words[-1] = (w[0], max(w[1], p.x1), w[2], max(w[3], p.size), w[4] + p.text)
            else:
                self.words.append((p.x0, p.x1, self.y, p.size, p.text))
            last = p


def letter_spacing(pieces: list[Piece]) -> float:
    """For a heading set as single letters with gaps: the widest gap that is still inside a word, else 0."""
    if len(pieces) < 4 or sum(len(p.text) == 1 and p.text.isalpha() for p in pieces) < 0.8 * len(pieces):
        return 0.0
    gaps = sorted(b.x0 - a.x1 for a, b in zip(pieces, pieces[1:]) if not a.space)
    if len(gaps) < 3 or gaps[0] <= 0:
        return 0.0
    usual = gaps[len(gaps) // 3]
    return usual * 1.5 if usual < 0.7 * pieces[0].size else 0.0


def make_segments(pieces: list[Piece]) -> list[Segment]:
    seen: dict[str, list[Piece]] = {}
    rows: list[list[Piece]] = []
    kept = []
    for p in pieces:  # text drawn twice at the same place is one text printed bold
        twins = seen.setdefault(p.text, [])
        near = 0.12 * p.size
        if any(abs(q.x0 - p.x0) < near and abs(q.y0 - p.y0) < near for q in twins[-20:]):
            continue
        twins.append(p)
        kept.append(p)
    kept.sort(key=lambda p: p.y0)
    for p in kept:
        for row in reversed(rows[-6:]):
            if p.y0 - row[0].y0 <= 0.2 * min(p.size, row[0].size):
                row.append(p)
                break
        else:
            rows.append([p])
    segments = []
    for row in rows:
        row.sort(key=lambda p: (p.x0, p.order))
        start, right = 0, row[0].x1
        for i in range(1, len(row)):
            if row[i].x0 - right > COLUMN_GAP * max(row[i - 1].size, row[i].size):
                segments.append(Segment(row[start:i]))
                start = i
            right = max(right, row[i].x1) if i != start else row[i].x1
        segments.append(Segment(row[start:]))
    return attach_scripts(segments)


def attach_scripts(segments: list[Segment]) -> list[Segment]:
    """Superscripts and subscripts join the line they belong to."""
    segments.sort(key=lambda s: s.y)
    ys = [s.y for s in segments]
    out = []
    for i, s in enumerate(segments):
        host = None
        if s.x1 - s.x0 < 12 * s.size:
            reach = 3 * s.size
            for j in range(max(i - 300, bisect_right(ys, s.y - reach)), min(i + 300, bisect_right(ys, s.y + reach))):
                h = segments[j]
                small = s.size < 0.85 * h.size or (len(s.pieces) == 1 and len(s.pieces[0].text) == 1 and h.x0 < s.x0 and s.x1 < h.x1
                                                   and abs(s.y - h.y) < 0.3 * h.size)  # or one lowered letter, as in TeX
                if (h is not s and small and -0.65 * h.size < s.y - h.y < 0.35 * h.size
                        and h.x0 - 0.4 * h.size < s.x1 and s.x0 < h.x1 + 0.4 * h.size
                        and (host is None or abs(h.y - s.y) < abs(host.y - s.y))):
                    host = h
        if host:
            host.pieces += s.pieces
            host.x0, host.x1 = min(host.x0, s.x0), max(host.x1, s.x1)
        else:
            out.append(s)
    for s in out:
        s.make_words()
    return out


def rows_of(segments: list[Segment]) -> list[list[Segment]]:
    """Segments side by side make one line."""
    rows: list[list[Segment]] = []
    for s in sorted(segments, key=lambda s: s.y):
        for row in reversed(rows[-3:]):
            if s.y - row[0].y <= 0.4 * min(s.size, row[0].size) and len(row) < 500 and all(s.x0 >= o.x1 - 1 or s.x1 <= o.x0 + 1 for o in row):
                row.append(s)
                break
        else:
            rows.append([s])
    for row in rows:
        row.sort(key=lambda s: s.x0)
    return rows


def table_lines(segments: list[Segment]) -> list[list[Segment]]:
    """Lines from top to bottom, but a table cell of several lines stays together."""
    cells: list[list[Segment]] = []
    for s in sorted(segments, key=lambda s: s.order):  # lines drawn one under the other are one cell
        last = cells[-1][-1] if cells else None
        if last and 0.5 * s.size < s.y - last.y < 1.8 * s.size and s.x0 < max(c.x1 for c in cells[-1][-3:]) and s.x1 > min(c.x0 for c in cells[-1][-3:]):
            cells[-1].append(s)
        else:
            cells.append([s])
    if len(cells) < 2:
        return rows_of(segments)
    bands: list[list[list[Segment]]] = []
    bottom = 0.0
    for cell in sorted(cells, key=lambda c: c[0].y):
        if bands and cell[0].y - 0.5 * cell[0].size < bottom:
            bands[-1].append(cell)
            bottom = max(bottom, cell[-1].y)
        else:
            bands.append([cell])
            bottom = cell[-1].y
    out = []
    for band in bands:
        if len(band) < 500 and keep_cells(band):
            lines: list[list[Segment]] = []
            for cell in sorted(band, key=lambda c: c[0].order):
                same = lines and abs(lines[-1][-1].y - cell[0].y) < 0.3 * cell[0].size and lines[-1][-1].x1 <= cell[0].x0 + 1
                if same:
                    lines[-1].append(cell[0])
                lines += [[s] for s in cell[1 if same else 0:]]
            out += lines
        else:
            out += rows_of([s for cell in band for s in cell])
    return out


def keep_cells(band: list[list[Segment]]) -> bool:
    """False when the cells pair line by line, so that rows are the better reading."""
    spans = [(min(s.x0 for s in c), max(s.x1 for s in c), c[0].y, c[-1].y, c) for c in band]
    wrapped = [a for a in spans if len(a[4]) > 1]
    in_order = [b[0] for b in sorted(spans, key=lambda b: b[4][0].order)]
    in_order = in_order == sorted(in_order)  # drawn from left to right: a label at half the height of its text comes first
    if not any((b[0] >= a[1] - 1 or in_order and b[1] <= a[0] + 1) and b[2] <= a[3] + 1 and b[3] >= a[2] - 1 for a in wrapped for b in spans):
        return False
    for _, _, _, _, cell in wrapped:
        if len(cell) > 2 and sum(any(ch.isdigit() for ch in s.words[0][4]) for s in cell) > 0.7 * len(cell) and all(len(s.words) < 3 for s in cell):
            return False  # a column of figures that was drawn from top to bottom
    if len({len(c) for c in band}) == 1:
        return max(sorted(len(s.words) for s in c)[len(c) // 2] for c in band) >= 4
    return True


def reading_order(segments: list[Segment], depth: int = 0) -> list[list[Segment]]:
    """Lines from top to bottom, but a block of text columns is read column by column."""
    split = find_columns(segments) if 6 <= len(segments) <= 5000 and depth < 20 else None
    if not split:
        return table_lines(segments)
    return [row for part in split if part for row in reading_order(part, depth + 1)]


def find_columns(segments: list[Segment]):
    """(above, left, right, below) for the tallest block that a vertical gutter divides, or None."""
    segments = sorted(segments, key=lambda s: s.y)
    left_edge = min(s.x0 for s in segments)
    edges = Counter(round(s.x0) for s in segments if s.x0 > left_edge + 3 * s.size)
    best, height = None, 0.0
    for c, _ in edges.most_common(40):
        start = 0
        for i in range(len(segments) + 1):
            if i < len(segments):
                s = segments[i]
                if not (s.x0 < c - 2 and s.x1 > c - COLUMN_GAP * s.size):
                    continue
            if i - start >= 6:
                found = check_columns(segments, start, i, c)
                if not found:  # part of the block may be columns: a table can stand above them
                    cuts = [j for j in range(start + 1, i) if segments[j].y - segments[j - 1].y > 2.2 * segments[j].size]
                    parts = [check_columns(segments, a, b, c) for a, b in zip([start, *cuts], [*cuts, i]) if cuts and b - a >= 6]
                    found = max(filter(None, parts), key=lambda f: f[0], default=None)
                if found and found[0] > height * 1.05:
                    height, best = found
            start = i + 1
    return best


def check_columns(segments: list[Segment], start: int, end: int, c: float):
    block = segments[start:end]
    left = [s for s in block if s.x0 < c - 2]
    right = [s for s in block if s.x0 >= c - 2]
    if len(left) < 3 or len(right) < 3:
        return None
    top, bottom = max(left[0].y, right[0].y), min(left[-1].y, right[-1].y)
    size = sorted(s.size for s in block)[len(block) // 2]
    if bottom - top < 2 * size:
        return None
    first = next(i for i, s in enumerate(block) if s.y >= left[0].y - 0.4 * s.size)
    if first and first < len(right) and right[first].y - right[first - 1].y < 1.8 * size:
        first = 0  # the right column starts higher; anything else above the left column is read before it
    last = len(block)
    for i in range(1, len(block)):  # a wide gap after the end of the shorter column ends the block
        if block[i - 1].y >= bottom and block[i].y - block[i - 1].y > 2.5 * size:
            last = i
            break
    block = block[first:last]
    left = [s for s in block if s.x0 < c - 2]
    right = [s for s in block if s.x0 >= c - 2]
    if len(left) < 3 or len(right) < 3:
        return None
    top, bottom = max(left[0].y, right[0].y), min(left[-1].y, right[-1].y)
    if bottom - top < 2 * size or is_table(left, right, top, bottom):
        return None
    return bottom - top, (segments[:start + first], left, right, segments[start + last:])


def is_table(left: list[Segment], right: list[Segment], top: float, bottom: float) -> bool:
    """Do the two sides belong together line by line?"""
    sides = [[r for r in rows_of(side) if top - 1 <= r[0].y <= bottom + 1] for side in (left, right)]
    fewer, more = sorted(sides, key=len)
    if not fewer:
        return True
    prose = [sorted(sum(len(s.words) for s in r) / len(r) for r in side)[len(side) // 2] for side in sides]  # words in a piece of a line
    numeric = [sum(any(ch.isdigit() for ch in s.words[0][4]) for r in side for s in r) > 0.6 * sum(map(len, side)) for side in sides]
    drawn = [side for _, side in sorted((s.order, i) for i, side in enumerate(sides) for r in side for s in r)]
    switches = sum(a != b for a, b in zip(drawn, drawn[1:]))
    by_turns = switches >= max(4, 0.25 * len(fewer))  # drawn cell by cell
    if min(prose) >= 5:  # running text on both sides; when it changes sides with every line, the file was sorted by height
        return by_turns and switches < 1.2 * len(fewer)
    if all(numeric) or by_turns:
        return True
    ys = [r[0].y for r in more]
    longer = left if more is sides[0] else right
    if margin_headings(fewer, sorted({s.y for s in longer if top - s.size < s.y < bottom + s.size}), prose[sides.index(fewer)]):
        return True
    paired = in_parts = 0
    for r in fewer:
        i = bisect_right(ys, r[0].y + 0.3 * r[0].size) - 1
        if i >= 0 and abs(ys[i] - r[0].y) <= 0.3 * r[0].size:
            paired += 1
            in_parts += len(r) + len(more[i]) > 2
    if paired < 0.6 * len(fewer):
        return False
    if in_parts >= 0.6 * paired:  # more than two columns
        return True
    return switches > 1 or max(prose) < 4 or any(numeric)


def margin_headings(fewer: list[list[Segment]], ys: list[float], prose: float) -> bool:
    """Short headings far apart in the margin, each beside the text it belongs to. They move to the exact height of that line."""
    steps = sorted(b[0].y - a[0].y for a, b in zip(fewer, fewer[1:]))
    capitals = all(w[4].isupper() for r in fewer for s in r for w in s.words if any(c.isalpha() for c in w[4]))
    if prose >= 4 or len(ys) < (2 if capitals else 3) * len(fewer) or not steps or steps[len(steps) // 2] <= 2.2 * fewer[0][0].size:
        return False
    beside = [min(ys, key=lambda y: abs(y - r[0].y)) for r in fewer]
    reach = 0.6 if capitals else 0.2  # other short lines may be a column of their own that happens to stand beside the text
    if any(abs(y - r[0].y) > reach * r[0].size for y, r in zip(beside, fewer)):
        return False
    for y, r in zip(beside, fewer):
        for s in r:
            s.y = y
    return True


def turned(p: Piece, k: int, width: float, height: float):
    """Turn a piece by k quarters, so that text that runs down (1), upside down (2) or up (3) the page is upright."""
    f = {1: lambda x, y: (y, width - x), 2: lambda x, y: (width - x, height - y), 3: lambda x, y: (height - y, x)}[k]
    p.x0, p.y0 = f(p.x0, p.y0)
    p.x1, p.y1 = f(p.x1, p.y1)
    p.ux, p.uy = {1: (p.uy, -p.ux), 2: (-p.ux, -p.uy), 3: (-p.uy, p.ux)}[k]


def direction(p: Piece) -> int:
    if abs(p.uy) < 0.17:
        return 0 if p.ux > 0 else 2
    if abs(p.ux) < 0.17:
        return 1 if p.uy > 0 else 3
    return 4


def lines_of(page: Page) -> list[list[Segment]]:
    """All lines of the page: first the text in the main direction, then text that runs another way."""
    groups: dict[int, list[Piece]] = {}
    weight: Counter = Counter()
    for p in page.pieces:
        groups.setdefault(direction(p), []).append(p)
        weight[direction(p)] += len(p.text)
    main = max((d for d in weight if d < 4), key=lambda d: (weight[d], -d), default=0)
    width, height = page.width, page.height
    if main:
        for p in page.pieces:
            turned(p, main, width, height)
        if main % 2:
            width, height = height, width
    lines = reading_order(make_segments(groups[main])) if main in groups else []
    for d in sorted(groups):
        if d == main:
            continue
        if d == 4:  # a stamp or watermark across the page
            for p in groups[d]:
                p.x0, p.x1 = min(p.x0, p.x1), max(p.x0, p.x1)
                lines.append([Segment([p])])
                lines[-1][0].make_words()
            continue
        k = (d - main) % 4
        for p in groups[d]:
            turned(p, k, width, height)
        w, h = (height, width) if k % 2 else (width, height)
        for line in reading_order(make_segments(groups[d])):
            for s in line:  # positions go back to the page
                s.words = [((w_[2] if k == 3 else h - w_[2]) - (w_[3] if k == 3 else 0), (w_[2] if k == 3 else h - w_[2]) + (0 if k == 3 else w_[3]),
                            w - w_[0] if k == 3 else w_[1], w_[3], w_[4]) if k != 2 else (w - w_[1], w - w_[0], h - w_[2], w_[3], w_[4])
                           for w_ in s.words]
            lines.append(line)
    return lines


def layout_text(lines: list[list[Segment]]) -> str:
    """Like the page looks: each piece of a line at the text column its position asks for."""
    segments = [s for line in lines for s in line]
    if not segments:
        return ""
    texts = {id(s): " ".join(w[4] for w in s.words) for s in segments}
    rows = rows_of(segments)
    chars = sum(len(t) for t in texts.values())
    cell = sum(s.x1 - s.x0 for s in segments) / max(chars, 1)
    # narrower cells when a piece would run into the next one
    needed = sorted((b.x0 - a.x0) / (len(texts[id(a)]) + 2) for row in rows for a, b in zip(row, row[1:]))
    if needed:
        cell = min(cell, max(needed[len(needed) // 50], cell / 2))
    cell = max(cell, 0.5)
    left = min(s.x0 for s in segments)
    out = []
    for row in rows:
        line = ""
        for s in row:
            column = min(round((s.x0 - left) / cell), 1000)
            line = line.ljust(max(column, len(line) + 2 if line else 0)) + texts[id(s)]
        out.append(line)
    return "\n".join(out)


# --- interface ------------------------------------------------------------------------------------


def _read(data: bytes, use) -> tuple[Document, list]:
    """use(page) for every page, with every failure turned into a PdfError."""
    try:
        doc = Document(data)
        drawn = False

        def one(page: dict):
            nonlocal drawn
            page = Page(doc, page)
            drawn = drawn or bool(page.pieces or page.images)
            return use(page)
        results = [one(p) for p in doc.pages()]
        if (doc.lost or not drawn) and not doc.rebuilt:  # objects may be missing from the cross-reference data
            doc.rebuild()
            doc.fonts = {}
            again = [one(p) for p in doc.pages()]
            results = again if len(again) >= len(results) else results
        return doc, results
    except PdfError:
        raise
    except (*BROKEN, RecursionError, MemoryError) as e:
        raise PdfError("This PDF is damaged and could not be read.") from e


def pages(data: bytes, layout: bool = False) -> list[str]:
    def text(page: Page) -> str:
        lines = lines_of(page)
        return layout_text(lines) if layout else "\n".join(" ".join(w[4] for s in line for w in s.words) for line in lines)
    return _read(data, text)[1]


def words(data: bytes) -> list[list[tuple[float, float, float, float, str]]]:
    return _read(data, lambda page: [(*(round(v, 2) for v in w[:4]), w[4]) for line in lines_of(page) for s in line for w in s.words])[1]


def info(data: bytes) -> dict:
    def pictures(page: Page) -> str:
        if page.images and not page.pieces:
            return "only"
        few = sum(len(p.text) for p in page.pieces) < 600 and not any(p.invisible for p in page.pieces)  # invisible: the text of a scan
        return "large" if few and page.covered >= 0.4 * page.width * page.height else ""

    doc, found = _read(data, pictures)
    return {"pages": len(found), "encrypted": doc.crypt is not None, "image_only_pages": [i for i, x in enumerate(found, 1) if x == "only"],
            "large_image_pages": [i for i, x in enumerate(found, 1) if x == "large"],  # little text beside a picture that may hold more
            "producer": text_string(doc.get(doc.dict(doc.trailer.get("Info")), "Producer")).strip("\0 ")}
