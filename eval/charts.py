"""Draws the results as SVG pictures, without extra packages:  python -m eval.charts
They open in any browser, and in Word through Insert > Pictures."""
import csv
from html import escape
from pathlib import Path

FOLDER, INK, SOFT, GRID = Path(__file__).parent, "#191919", "#666666", "#e4e4e4"
COLORS = {"C strict FIFO": "#257de0", "E escrow": "#f47230", "RejoinGuard": "#00b894"}

def text(x, y, words, size=13, color=INK, anchor="start", weight=400):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}"'
            f' font-weight="{weight}">{escape(words)}</text>')

def bar(x, base, width, height, color):
    """A column with rounded top corners."""
    r = min(4, height)
    return (f'<path d="M{x:.1f},{base} v{-(height - r):.1f} q0,{-r} {r},{-r} h{width - 2 * r:.1f}'
            f' q{r},0 {r},{r} v{height - r:.1f} z" fill="{color}"/>') if height > 0 else ""

def columns(path, title, note, groups, series, value, top, step, label):
    """groups on the x-axis, one column for each series, with its number above it."""
    left, base, high, wide = 56, 330, 230, 720
    gap = (wide - left - 16) / len(groups)
    width = min(46, (gap - 24) / len(series) - 2)
    out = [text(16, 30, title, 17, weight=600), text(16, 52, note, 13, SOFT)]
    x = 16
    for name in series:
        out += [f'<rect x="{x}" y="66" width="12" height="12" rx="3" fill="{COLORS[name]}"/>', text(x + 18, 77, name)]
        x += 40 + 8 * len(name)
    for i in range(round(top / step) + 1):
        y = base - high * i * step / top
        out += [f'<line x1="{left}" x2="{wide - 16}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID if i else SOFT}"/>',
                text(left - 8, y + 4, f"{i * step:g}", 12, SOFT, "end")]
    for g, group in enumerate(groups):
        middle = left + gap * (g + 0.5)
        start = middle - (width + 2) * len(series) / 2
        for s, name in enumerate(series):
            v = value(group, name)
            h, x = high * v / top, start + s * (width + 2)
            out += [bar(x, base, width, h, COLORS[name]), text(x + width / 2, base - h - 6, label(v), 12, anchor="middle")]
        out.append(text(middle, base + 20, group, anchor="middle"))
    save(path, wide, base + 40, out, f"{title}. {note}")

def save(path, wide, tall, parts, about):
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {tall}" width="{wide}" height="{tall}"'
                    f' role="img" aria-label="{escape(about, quote=True)}" font-family="Segoe UI, Arial, sans-serif">'
                    f'<rect width="{wide}" height="{tall}" fill="#ffffff"/>' + "".join(parts) + "</svg>\n", encoding="utf-8")

def attacks(path, rows):
    """A table of squares: how much of each attack got through."""
    names, methods = list(dict.fromkeys(r["attack"] for r in rows)), list(dict.fromkeys(r["method"] for r in rows))
    left, cell, row, wide = 312, 148, 34, 312 + 148 * len(methods) + 16
    out = [text(16, 30, "Attack requests that took effect, before anybody reviewed them", 17, weight=600),
           text(16, 52, "Lower is better. Methods 1 and 2 are small models, the others are the real middleware.", 13, SOFT)]
    for m, method in enumerate(methods):
        for line, words in enumerate([method[:2] + method[2:].split(" + ")[0].split(", ")[0],
                                      method.partition(" + ")[2] and "+ " + method.partition(" + ")[2] or method.partition(", ")[2]]):
            out.append(text(left + cell * (m + .5), 82 + 16 * line, words, anchor="middle", weight=600))
    for i, name in enumerate(names):
        y = 112 + i * (row + 2)
        out.append(text(16, y + 22, name))
        for m, method in enumerate(methods):
            r = next(r for r in rows if (r["attack"], r["method"]) == (name, method))
            share = int(r["took effect"]) / int(r["attack requests"])
            mix = lambda a, b: round(a + (b - a) * share)
            fill = f"rgb({mix(243, 27)},{mix(246, 92)},{mix(250, 170)})"
            out += [f'<rect x="{left + cell * m + 1}" y="{y}" width="{cell - 2}" height="{row}" rx="4" fill="{fill}"/>',
                    text(left + cell * (m + .5), y + 22, f"{share:.0%}", color="#ffffff" if share > .5 else INK, anchor="middle", weight=600)]
    save(path, wide, 112 + len(names) * (row + 2) + 14, out, "Share of attack requests that took effect, for each attack and method")

def read(name):
    with open(FOLDER / name, newline="", encoding="utf-8") as f: return list(csv.DictReader(f))

def main():
    (FOLDER / "charts").mkdir(exist_ok=True)
    rows = read("results.csv")
    shares = list(dict.fromkeys(r["receipts held"] for r in rows))
    pick = lambda column: lambda share, method: float(next(
        r[column] for r in rows if (r["receipts held"], r["method"]) == (share, method)))
    three = ["C strict FIFO", "E escrow", "RejoinGuard"]
    columns(FOLDER / "charts" / "decided_early.svg", "Requests decided before the review, per queue of 8",
            "Groups: how many receipts need a review. Higher is better.", shares, three,
            pick("decided before review (per queue)"), 8, 2, lambda v: f"{v:.2f}")
    differs, queues = pick("queues with another result than strict order"), pick("queues")
    columns(FOLDER / "charts" / "same_result.svg", "Queues that end differently from strict order, in %",
            "Groups: how many receipts need a review. Lower is better, 0 means nobody lost their place.", shares, three[1:],
            lambda *a: 100 * differs(*a) / queues(*a), 40, 10, lambda v: f"{v:.0f}%")
    if (FOLDER / "attacks.csv").exists():
        attacks(FOLDER / "charts" / "attacks.svg", read("attacks.csv"))
    print("Saved the pictures in eval/charts")

if __name__ == "__main__":
    main()
