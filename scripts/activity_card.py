"""Render the profile's activity images from the GitHub contribution calendar.

Writes, to OUT_DIR, in light and dark versions:
  activity-*.svg  a static "<year> in numbers" card for this calendar year: totals, active days,
                  busiest day, best month, streaks
  skyline-*.svg   every day of the past 12 months, up to today, as a 3D bar; the bars rise in date
                  order, hold, fade and repeat
Counts include private contributions when the profile shows them. Run by
.github/workflows/profile-assets.yml every day.

Env: GH_TOKEN (any token that can read public profile data), GH_USER, OUT_DIR (default dist).
"""
import calendar
import datetime as dt
import json
import os
import urllib.request

USER = os.environ.get("GH_USER", "joxoleon")
OUT = os.environ.get("OUT_DIR", "dist")
TOKEN = os.environ["GH_TOKEN"]

today = dt.datetime.now(dt.timezone.utc).date()
year = today.year
start = today - dt.timedelta(days=364)  # the skyline's window: 365 days ending today
query = """query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) { contributionsCollection(from: $from, to: $to) {
    contributionCalendar { weeks { contributionDays { date contributionCount } } } } } }"""
variables = {"login": USER, "from": f"{start.isoformat()}T00:00:00Z", "to": f"{today.isoformat()}T23:59:59Z"}
req = urllib.request.Request(
    "https://api.github.com/graphql",
    data=json.dumps({"query": query, "variables": variables}).encode(),
    headers={"Authorization": f"bearer {TOKEN}", "Content-Type": "application/json", "User-Agent": "profile-card"},
)
data = json.load(urllib.request.urlopen(req, timeout=30))
weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
all_days = sorted(
    (d["date"], d["contributionCount"])
    for w in weeks
    for d in w["contributionDays"]
    if start.isoformat() <= d["date"] <= today.isoformat()
)
days = [x for x in all_days if x[0] >= f"{year}-01-01"]  # the card counts this calendar year only
if not days:
    raise SystemExit("no contribution data returned")

total = sum(c for _, c in days)
active = sum(1 for _, c in days if c > 0)
busiest_date, busiest = max(days, key=lambda x: (x[1], x[0]))
months = [0] * 12
for d, c in days:
    months[int(d[5:7]) - 1] += c
best_month_idx = max(range(12), key=lambda i: months[i])
longest = run = 0
for _, c in days:
    run = run + 1 if c > 0 else 0
    longest = max(longest, run)
current = 0
for i, (d, c) in enumerate(reversed(days)):
    if c > 0:
        current += 1
    elif i == 0:
        continue  # today may not have contributions yet
    else:
        break


def fmt(n):
    return f"{n:,}"


def short_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{calendar.month_abbr[d.month]} {d.day}"


stats = [
    (fmt(total), "contributions", f"Jan 1 to {short_date(days[-1][0])}"),
    (fmt(active), "active days", f"of {len(days)} so far"),
    (fmt(busiest), "busiest day", short_date(busiest_date)),
    (fmt(months[best_month_idx]), "best month", calendar.month_name[best_month_idx + 1]),
    (fmt(longest), "longest streak", f"current: {current} days"),
]

THEMES = {
    "dark": dict(title="#E6EDF3", fg="#C9D1D9", muted="#8B949E", accent="#58A6FF", rule="#30363D", empty="#21262D",
                 lighten=0.22, shade=0.38),
    "light": dict(title="#1F2328", fg="#1F2328", muted="#656D76", accent="#0969DA", rule="#D0D7DE", empty="#EAEEF2",
                  lighten=0.30, shade=0.28),
}
W, H = 880, 146
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def render(t):
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">',
         f'<text x="{W/2}" y="30" text-anchor="middle" font-size="18" font-weight="600" fill="{t["title"]}">{year} in numbers</text>']
    col = W / len(stats)
    for i, (big, label, sub) in enumerate(stats):
        x = col * i + col / 2
        o.append(f'<text x="{x}" y="84" text-anchor="middle" font-size="30" font-weight="700" fill="{t["accent"]}">{big}</text>')
        o.append(f'<text x="{x}" y="108" text-anchor="middle" font-size="13" font-weight="600" fill="{t["fg"]}">{label}</text>')
        o.append(f'<text x="{x}" y="126" text-anchor="middle" font-size="11" fill="{t["muted"]}">{sub}</text>')
    o.append("</svg>")
    return "\n".join(o)




# Skyline: the past 12 months of the calendar (weeks along one axis, weekdays along the other) drawn as 3D bars on an
# oblique floor. Bar height grows with the square root of the day's count. The bars rise in date order
# over BUILD seconds, hold, fade and rebuild every CYCLE seconds; reduced-motion viewers get the still.
BUILD, CYCLE = 4.0, 18.0
U, V, GAP, HMAX = (14.0, -3.0), (7.0, 5.0), 0.80, 112.0  # week step, weekday step, tile share, tallest bar
C0, C1 = (0x1F, 0x6F, 0xEB), (0x7F, 0x52, 0xFF)  # the banner's blue and violet
first_row = (start.weekday() + 1) % 7  # GitHub rows start on Sunday
counts = dict(all_days)
cells = []
for k in range(365):
    d = start + dt.timedelta(k)
    cells.append(dict(k=k, date=d, i=(k + first_row) // 7, j=(k + first_row) % 7, c=counts.get(d.isoformat(), 0)))
sky_busiest = max(cells, key=lambda x: (x["c"], x["k"]))
peak = max(sky_busiest["c"], 1)


def mix(a, b, f):
    return tuple(round(a[n] + (b[n] - a[n]) * f) for n in range(3))


def hexc(c):
    return "#%02X%02X%02X" % c


def floor_pt(i, j, h=0.0):
    return (i * U[0] + j * V[0], i * U[1] + j * V[1] - h)


def bar_height(c):
    return max(3.0, HMAX * (c / peak) ** 0.5)


def render_skyline(t):
    pad = (1 - GAP) / 2
    shapes = []  # (cell, faces or None, fills); painted back to front: later weeks first, Sunday row first
    for x in sorted(cells, key=lambda x: (-x["i"], x["j"])):
        i, j = x["i"] + pad, x["j"] + pad
        tile = [floor_pt(i, j), floor_pt(i + GAP, j), floor_pt(i + GAP, j + GAP), floor_pt(i, j + GAP)]
        if x["c"] == 0:
            shapes.append((x, tile, None, t["empty"]))
            continue
        h = bar_height(x["c"])
        A, B, C, D = tile
        up = lambda p: (p[0], p[1] - h)
        base = mix(C0, C1, (x["c"] / peak) ** 0.5)
        faces = [[up(A), up(B), up(C), up(D)], [A, D, up(D), up(A)], [D, C, up(C), up(D)]]  # top, left, front
        fills = [hexc(mix(base, (255, 255, 255), t["lighten"])), hexc(base), hexc(mix(base, (0, 0, 0), t["shade"]))]
        shapes.append((x, tile, faces, fills))
    pts = [p for _, tile, faces, _ in shapes for f in (faces or [tile]) for p in f]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, top_pad, bottom_pad = 880, 46, 34
    ox, oy = (w - (max(xs) - min(xs))) / 2 - min(xs), top_pad - min(ys)
    h_total = round(top_pad + max(ys) - min(ys) + bottom_pad)
    poly = lambda f: " ".join(f"{p[0] + ox:.1f},{p[1] + oy:.1f}" for p in f)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h_total}" viewBox="0 0 {w} {h_total}" font-family="{FONT}">',
         "<style>",
         f".b{{transform-box:fill-box;transform-origin:50% 100%;animation:rise {CYCLE}s cubic-bezier(.2,.8,.2,1) infinite both}}",
         "@keyframes rise{0%{transform:scaleY(0);opacity:0}4%{transform:scaleY(1);opacity:1}"
         "90%{transform:scaleY(1);opacity:1}95%,100%{transform:scaleY(1);opacity:0}}",
         f".lbl{{animation:lbl {CYCLE}s ease-out infinite both;animation-delay:{BUILD + 0.3}s}}",
         "@keyframes lbl{0%{opacity:0}3%{opacity:1}84%{opacity:1}88%,100%{opacity:0}}",
         "@media (prefers-reduced-motion: reduce){.b,.lbl{animation:none}}",
         "</style>",
         f'<text x="40" y="24" font-size="11" fill="{t["muted"]}">Past 12 months, day by day</text>']
    for x, tile, faces, fills in shapes:
        if faces is None:
            o.append(f'<polygon points="{poly(tile)}" fill="{fills}"/>')
            continue
        o.append(f'<polygon points="{poly(tile)}" fill="{t["empty"]}"/>')
        o.append(f'<g class="b" style="animation-delay:{BUILD * x["k"] / len(cells):.2f}s">'
                 + "".join(f'<polygon points="{poly(f)}" fill="{c}"/>' for f, c in zip(faces, fills)) + "</g>")
    ul, vl = (U[0] ** 2 + U[1] ** 2) ** 0.5, (V[0] ** 2 + V[1] ** 2) ** 0.5
    for x in cells:  # month names lie on the floor along the front edge; January carries the year
        d = x["date"]
        if d.day != 1:
            continue
        px, py = floor_pt(x["i"] + 0.2, 7.35)
        name = calendar.month_abbr[d.month] + (f" {d.year}" if d.month == 1 else "")
        o.append(f'<text transform="matrix({U[0]/ul:.3f},{U[1]/ul:.3f},{V[0]/vl:.3f},{V[1]/vl:.3f},{px + ox:.1f},{py + oy:.1f})" '
                 f'font-size="11" fill="{t["muted"]}" dominant-baseline="hanging">{name}</text>')
    b = sky_busiest
    if b["c"] > 0:
        cx, cy = floor_pt(b["i"] + 0.5, b["j"] + 0.5, bar_height(b["c"]))
        cx, cy = cx + ox, cy + oy
        o.append(f'<g class="lbl"><line x1="{cx:.1f}" y1="{cy - 4:.1f}" x2="{cx:.1f}" y2="{cy - 22:.1f}" stroke="{t["muted"]}" stroke-width="1"/>'
                 f'<text x="{cx:.1f}" y="{cy - 27:.1f}" text-anchor="middle" font-size="12" fill="{t["title"]}">'
                 f'<tspan font-weight="700">{fmt(b["c"])}</tspan><tspan fill="{t["muted"]}"> on {short_date(b["date"].isoformat())}</tspan></text></g>')
    o.append("</svg>")
    return "\n".join(o)


os.makedirs(OUT, exist_ok=True)
for name, theme in THEMES.items():
    with open(os.path.join(OUT, f"activity-{name}.svg"), "w", encoding="utf-8") as f:
        f.write(render(theme))
    with open(os.path.join(OUT, f"skyline-{name}.svg"), "w", encoding="utf-8") as f:
        f.write(render_skyline(theme))
print(f"{year}: {total} contributions, {active}/{len(days)} active days, busiest {busiest} on {busiest_date}, "
      f"best month {calendar.month_name[best_month_idx+1]} ({months[best_month_idx]}), longest streak {longest}, current {current}")
