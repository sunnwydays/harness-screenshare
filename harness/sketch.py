"""Shape geometry, numbered sketch areas and a tiny bitmap font for rendered labels."""
import math

SHAPES = ("free", "rect", "arrow", "text")
MAX_LABEL_LEN = 80
MAX_DRAWN_LABEL = 40
ARROW_HEAD_ANGLE = math.radians(28)

# 5x7 glyphs, rows top to bottom. Lowercase is drawn as uppercase; unknown characters as "?".
_GLYPH_ROWS = {
    "A": ".###. #...# #...# ##### #...# #...# #...#",
    "B": "####. #...# #...# ####. #...# #...# ####.",
    "C": ".###. #...# #.... #.... #.... #...# .###.",
    "D": "####. #...# #...# #...# #...# #...# ####.",
    "E": "##### #.... #.... ####. #.... #.... #####",
    "F": "##### #.... #.... ####. #.... #.... #....",
    "G": ".###. #...# #.... #.### #...# #...# .####",
    "H": "#...# #...# #...# ##### #...# #...# #...#",
    "I": ".###. ..#.. ..#.. ..#.. ..#.. ..#.. .###.",
    "J": "..### ...#. ...#. ...#. ...#. #..#. .##..",
    "K": "#...# #..#. #.#.. ##... #.#.. #..#. #...#",
    "L": "#.... #.... #.... #.... #.... #.... #####",
    "M": "#...# ##.## #.#.# #.#.# #...# #...# #...#",
    "N": "#...# #...# ##..# #.#.# #..## #...# #...#",
    "O": ".###. #...# #...# #...# #...# #...# .###.",
    "P": "####. #...# #...# ####. #.... #.... #....",
    "Q": ".###. #...# #...# #...# #.#.# #..#. .##.#",
    "R": "####. #...# #...# ####. #.#.. #..#. #...#",
    "S": ".#### #.... #.... .###. ....# ....# ####.",
    "T": "##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..",
    "U": "#...# #...# #...# #...# #...# #...# .###.",
    "V": "#...# #...# #...# #...# #...# .#.#. ..#..",
    "W": "#...# #...# #...# #.#.# #.#.# #.#.# .#.#.",
    "X": "#...# #...# .#.#. ..#.. .#.#. #...# #...#",
    "Y": "#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..",
    "Z": "##### ....# ...#. ..#.. .#... #.... #####",
    "0": ".###. #...# #..## #.#.# ##..# #...# .###.",
    "1": "..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.",
    "2": ".###. #...# ....# ...#. ..#.. .#... #####",
    "3": "####. ....# ....# .###. ....# ....# ####.",
    "4": "...#. ..##. .#.#. #..#. ##### ...#. ...#.",
    "5": "##### #.... ####. ....# ....# #...# .###.",
    "6": "..##. .#... #.... ####. #...# #...# .###.",
    "7": "##### ....# ...#. ..#.. .#... .#... .#...",
    "8": ".###. #...# #...# .###. #...# #...# .###.",
    "9": ".###. #...# #...# .#### ....# ...#. .##..",
    " ": "..... ..... ..... ..... ..... ..... .....",
    ".": "..... ..... ..... ..... ..... .##.. .##..",
    ",": "..... ..... ..... ..... .##.. ..#.. .#...",
    ":": "..... .##.. .##.. ..... .##.. .##.. .....",
    ";": "..... .##.. .##.. ..... .##.. ..#.. .#...",
    "!": "..#.. ..#.. ..#.. ..#.. ..#.. ..... ..#..",
    "?": ".###. #...# ....# ...#. ..#.. ..... ..#..",
    "-": "..... ..... ..... ##### ..... ..... .....",
    "_": "..... ..... ..... ..... ..... ..... #####",
    "/": "....# ....# ...#. ..#.. .#... #.... #....",
    "(": "...#. ..#.. .#... .#... .#... ..#.. ...#.",
    ")": ".#... ..#.. ...#. ...#. ...#. ..#.. .#...",
    "'": "..#.. ..#.. ..... ..... ..... ..... .....",
    '"': ".#.#. .#.#. ..... ..... ..... ..... .....",
    "#": ".#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.",
    "+": "..... ..#.. ..#.. ##### ..#.. ..#.. .....",
    "=": "..... ..... ##### ..... ##### ..... .....",
    "&": ".##.. #..#. #.#.. .#... #.#.# #..#. .##.#",
    "%": "##..# ##..# ...#. ..#.. .#... #..## #..##",
    "*": "..... ..#.. #.#.# .###. #.#.# ..#.. .....",
    "<": "...#. ..#.. .#... #.... .#... ..#.. ...#.",
    ">": ".#... ..#.. ...#. ....# ...#. ..#.. .#...",
}
GLYPHS = {ch: [row for row in rows.split()] for ch, rows in _GLYPH_ROWS.items()}


def shape_of(stroke):
    shape = stroke.get("shape") or "free"
    return shape if shape in SHAPES else "free"


def arrow_head_len(width_px, scale):
    return max(10.0, float(width_px) * 3.5) * scale


def shape_polylines(shape, pts, head_len):
    """Return the polylines (lists of (x, y)) that draw one shape from its mapped points."""
    if shape == "text" or not pts:
        return []
    if shape == "rect" and len(pts) >= 2:
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
    if shape == "arrow" and len(pts) >= 2:
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 1e-6:
            return [[(x0, y0), (x1, y1)]]
        head = min(head_len, length * 0.6)
        angle = math.atan2(y1 - y0, x1 - x0)
        left = (x1 - head * math.cos(angle - ARROW_HEAD_ANGLE), y1 - head * math.sin(angle - ARROW_HEAD_ANGLE))
        right = (x1 - head * math.cos(angle + ARROW_HEAD_ANGLE), y1 - head * math.sin(angle + ARROW_HEAD_ANGLE))
        return [[(x0, y0), (x1, y1)], [left, (x1, y1), right]]
    return [list(pts)]


def sketch_areas(strokes):
    """Number every rect, arrow and text shape in drawing order: [(number, stroke), ...]."""
    areas = []
    for stroke in strokes or []:
        if shape_of(stroke) != "free":
            areas.append((len(areas) + 1, stroke))
    return areas


def badge_text(number, label):
    text = str(number)
    label = " ".join(str(label or "").split())
    if label:
        if len(label) > MAX_DRAWN_LABEL:
            label = label[:MAX_DRAWN_LABEL - 3] + "..."
        text += " " + label
    return text.upper()


def label_cell(width, height):
    return max(2, round(max(width, height) / 640))


def badge_size(text, cell):
    pad = 2 * cell
    return len(text) * 6 * cell - cell + 2 * pad, 7 * cell + 2 * pad


def badge_origin(shape, pts, box_w, box_h, cell, width, height):
    """Top-left of a badge: above a rect's top-left corner, centered on an arrow tail or text anchor."""
    if shape == "rect" and len(pts) >= 2:
        x = min(pts[0][0], pts[-1][0])
        top = min(pts[0][1], pts[-1][1])
        y = top - box_h - cell
        if y < 0:
            y = top + cell
    else:
        x = pts[0][0] - box_w / 2.0
        y = pts[0][1] - box_h / 2.0
    x = max(0, min(width - box_w, int(round(x))))
    y = max(0, min(height - box_h, int(round(y))))
    return x, y


def _text_rgb(bg):
    r, g, b = bg
    return (17, 24, 39) if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else (255, 255, 255)


def draw_badge(out, width, height, x, y, text, cell, bg_rgb):
    """Paint a filled badge with bitmap text into packed RGB bytes. Returns its (x, y, w, h)."""
    box_w, box_h = badge_size(text, cell)
    x1 = min(width, x + box_w)
    y1 = min(height, y + box_h)
    br, bgc, bb = bg_rgb
    for yy in range(max(0, y), y1):
        row = yy * width
        for xx in range(max(0, x), x1):
            o = (row + xx) * 3
            out[o] = br
            out[o + 1] = bgc
            out[o + 2] = bb
    tr, tg, tb = _text_rgb(bg_rgb)
    pad = 2 * cell
    for i, ch in enumerate(text):
        glyph = GLYPHS.get(ch) or GLYPHS["?"]
        gx = x + pad + i * 6 * cell
        gy = y + pad
        for r_idx, bits in enumerate(glyph):
            for c_idx, bit in enumerate(bits):
                if bit != "#":
                    continue
                for dy in range(cell):
                    yy = gy + r_idx * cell + dy
                    if not (0 <= yy < height):
                        continue
                    for dx in range(cell):
                        xx = gx + c_idx * cell + dx
                        if 0 <= xx < width:
                            o = (yy * width + xx) * 3
                            out[o] = tr
                            out[o + 1] = tg
                            out[o + 2] = tb
    return (x, y, box_w, box_h)
