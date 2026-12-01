#!/usr/bin/env python3
"""Rewrite the figures in a blog post from gathered commit and change-request data.

repo-viz reads the commit history, tack records the change requests I delivered, and
export-cr-events.py carries every open and close behind the WIP count. `just
figures <post>` runs all three; by hand:

    python3 ../chris-peterson/repo-viz.py --json --months 12 --no-open > /tmp/repoviz.json
    python3 scripts/export-cr-events.py /tmp/cr-events.json --since 2014-11-12
    python3 scripts/refresh-figures.py /tmp/repoviz.json /tmp/cr-events.json \\
        --post docs/blog/<post>.md --routes <tack.db>

The event export is `{"events": [[epoch, kind, open_after], ...]}` in chronological
order, where kind is 0 for an open and 1 for a close, and `open_after` is how many
stood open once that event landed. Nothing identifying a change request is read.

A post is a snapshot of the day it was written, so the post to rewrite is named
on every run rather than defaulted. Only the figures the post has
`cpv:begin`/`cpv:end` markers for are drawn, and each is replaced between its
markers, so everything around it -- the caption, the prose -- is left alone.
"""

import argparse
import calendar
import json
import re
import sys
from collections import OrderedDict, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import pstdev
from zoneinfo import ZoneInfo

import yaml

# The commits are placed in the week they were made in, which is the author's
# wall clock rather than the API's UTC.
LOCAL = ZoneInfo("America/Los_Angeles")

# Rows are dropped below this many active weeks, so the chart shows sustained
# work rather than every one-off touch.
MIN_ACTIVE_WEEKS = 3

# My profile repo: a README and a handful of dotfiles, so a row of it says
# nothing about where the work went.
SKIP_PROJECTS = {"chris-peterson"}

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Where tack keeps its routes: a flat directory of them, or a tack.db with one
# `<year>/routes/` per year.
TACK = Path.home() / ".tack" / "routes"

# The width every full-bleed figure in the post is drawn at.
FIG_W = 763

# A change request this counts is one a tack shipped as its deliverable. Tacks
# also *link* CRs -- a trial vehicle, a related MR someone else opened -- and
# those are references rather than authorship, so they stay out.
CR_URL = re.compile(r"/(merge_requests|pull)/\d+")


def commit_times(data):
    """Every commit in the payload as a local-time datetime."""
    start = datetime.strptime(data["windowStart"], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc)
    for repo in data["repos"]:
        for minutes in repo["at"]:
            yield repo["name"], (start + timedelta(minutes=minutes)).astimezone(LOCAL)


def bucket(count, edges):
    """The heat class for a count, given the upper edge of each band."""
    if count == 0:
        return "cpv-h0"
    for i, edge in enumerate(edges):
        if count <= edge:
            return f"cpv-h{i + 1}"
    return f"cpv-h{len(edges) + 1}"


def legend(edges):
    """Swatch-and-number key for a set of bucket edges.

    The labels are derived from the same edges that pick each cell's colour, so
    the key can't come to describe a scale the chart isn't using. Advances are
    measured off the 11px axis face; `none` is left out because an empty cell is
    the one band a reader doesn't need told.
    """
    labels = []
    for i, edge in enumerate(edges):
        low = 1 if i == 0 else edges[i - 1] + 1
        labels.append(str(low) if low == edge else f"{low}\u2013{edge}")
    labels.append(f"{edges[-1] + 1}+")

    out, x = ['<g class="cpv-legend">'], 0.0
    for i, label in enumerate(labels):
        out.append(f'<rect class="cpv-h{i + 1}" x="{x:g}" y="2" width="11" height="11" rx="2"/>')
        out.append(f'<text class="cpv-ax" x="{x + 15:g}" y="12">{label}</text>')
        x += 15 + len(label) * 6.2 + 11.9
    out.append('</g>')
    return out


def cell(cls, x, y, w, h, where, count):
    """One heat cell. `data-tip` is what the hover readout shows, which is the
    only place the count appears now that the charts carry no legend."""
    n = "no commits" if count == 0 else "1 commit" if count == 1 else f"{count} commits"
    return (f'<rect class="{cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="2" '
            f'data-tip="{where} · {n}"/>')


def clock(hour):
    """An hour of the day as prose: 0 -> 12am, 13 -> 1pm."""
    return f"{hour % 12 or 12}{'am' if hour < 12 else 'pm'}"


def hour_figure(times):
    """Commits by weekday and hour."""
    grid = [[0] * 24 for _ in DAYS]
    for _, when in times:
        grid[when.weekday()][when.hour] += 1

    edges = [4, 9, 19, 29]
    size, pitch, gutter, top = 22, 24, 42, 40
    width = gutter + 24 * pitch
    height = top + len(DAYS) * pitch + 6
    weekend = sum(sum(grid[d]) for d in (5, 6))
    total = sum(sum(row) for row in grid)
    # Read off the grid rather than stated, so the span the label claims is the
    # one the cells actually show however the year turns out.
    lit = [h for h in range(24) if any(grid[d][h] for d in range(len(DAYS)))]

    out = [
        f'<svg class="cpv" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Heatmap of commits by weekday and hour of day. Activity fills every '
        f'day of the week including Saturday and Sunday, and spans {clock(lit[0])} to '
        f'{clock(lit[-1])}. '
        f'{round(weekend / total * 100)}% of commits land at the weekend.">'
    ] + legend(edges)
    for h in range(0, 24, 3):
        label = "12a" if h == 0 else "12p" if h == 12 else f"{h % 12}{'a' if h < 12 else 'p'}"
        out.append(f'<text class="cpv-ax" x="{gutter + h * pitch + size / 2}" y="32" '
                   f'text-anchor="middle">{label}</text>')
    for d, day in enumerate(DAYS):
        y = top + d * pitch
        out.append(f'<text class="cpv-row" x="{gutter - 9}" y="{y + 15.5}" '
                   f'text-anchor="end">{day}</text>')
        for h in range(24):
            n = grid[d][h]
            hour = "12am" if h == 0 else "12pm" if h == 12 else \
                f"{h % 12}{'am' if h < 12 else 'pm'}"
            out.append(cell(bucket(n, edges), gutter + h * pitch, y, size, size,
                            f"{day} {hour}", n))
    out.append("</svg>")
    return "\n".join(out), width


def week_figure(times):
    """One row per project, one cell per week, ordered by when each first appeared."""
    now = datetime.now(LOCAL)
    jan1 = datetime(now.year, 1, 1, tzinfo=LOCAL)
    origin = jan1 - timedelta(days=jan1.weekday())
    this_monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    weeks = (this_monday - origin).days // 7 + 1

    counts = {}
    for name, when in times:
        index = (when - origin).days // 7
        if 0 <= index < weeks and name not in SKIP_PROJECTS:
            counts.setdefault(name, [0] * weeks)[index] += 1

    rows = []
    for name, row in counts.items():
        active = sum(1 for c in row if c)
        if active >= MIN_ACTIVE_WEEKS:
            rows.append((next(i for i, c in enumerate(row) if c), -sum(row), name, row))
    rows.sort()

    edges = [1, 4, 9, 19]
    size, pitch, gutter, top, rh = 15, 17, 168, 40, 15
    width = gutter + weeks * pitch
    height = top + len(rows) * rh + 6

    out = [
        f'<svg class="cpv" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="Heatmap with one row per project and one cell per week, ordered by '
        f'when each project first appeared. Rows keep being added down the chart and few '
        f'of them stop.">',
    ] + legend(edges)

    labelled = set()
    for i in range(weeks):
        monday = origin + timedelta(weeks=i)
        for offset in range(7):
            day = monday + timedelta(days=offset)
            if day.day == 1 and day.year == now.year and day.month not in labelled:
                labelled.add(day.month)
                out.append(f'<text class="cpv-ax" x="{gutter + i * pitch}" y="32">'
                           f'{day:%b}</text>')
                break

    for r, (_, _, name, row) in enumerate(rows):
        y = top + r * rh
        out.append(f'<text class="cpv-row" x="{gutter - 9}" y="{y + 11}" '
                   f'text-anchor="end">{name}</text>')
        for i, n in enumerate(row):
            monday = origin + timedelta(weeks=i)
            out.append(cell(bucket(n, edges), gutter + i * pitch, y, size, 13,
                            f"{name} · week of {monday:%b %-d}", n))
    out.append("</svg>")
    return "\n".join(out), width


class YearAxis:
    """The one horizontal scale every month-by-month figure is drawn on.

    The WIP line runs on days and the bar charts on months; drawn on separate
    scales, September landed at a different x in each, so the figures stacked in
    a post (or a screenshot of them) didn't line up. Here a month occupies the
    same span of the drawing in all of them: the line crosses it day by day, a
    bar sits centred in it, and every month label sits at its middle.
    """

    LEFT, RIGHT = 34, 92

    def __init__(self, year, through):
        self.year, self.through = year, through
        self.origin = date(year, 1, 1)
        self.span = (through - self.origin).days + 1
        self.width = FIG_W - self.LEFT - self.RIGHT

    def x(self, d):
        return self.LEFT + (d - self.origin).days / self.span * self.width

    def month(self, m):
        """(start x, end x) of a month, cut off where the record ends."""
        start = date(self.year, m, 1)
        end = date(self.year + m // 12, m % 12 + 1, 1)
        return self.x(start), self.x(min(end, self.through + timedelta(days=1)))

    def mid(self, m):
        a, b = self.month(m)
        return (a + b) / 2

    def bar(self):
        """A bar's width: the same share of an average month in every chart."""
        return self.width * 30.44 / self.span * 0.64

    def labels(self, height):
        """Month names centred in their spans, along the foot of a figure."""
        last = self.through.month if self.through.year == self.year else 12
        return [f'<text class="cpv-ax" x="{self.mid(m):.1f}" y="{height}" '
                f'text-anchor="middle">{calendar.month_abbr[m]}</text>'
                for m in range(1, last + 1)]


def daily_open(events):
    """Every day the record covers as (date, how many stood open at the end of it)."""
    days, standing, day = [], 0, None
    for at, _, level in events:
        when = datetime.fromtimestamp(at, timezone.utc).date()
        if day is None:
            day = when
        while day < when:
            days.append((day, standing))
            day += timedelta(days=1)
        standing = level
    days.append((day, standing))
    return days


def percentile(values, q):
    """The qth percentile of a sorted list, interpolated between neighbours."""
    i = (len(values) - 1) * q / 100
    lo = int(i)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (i - lo)


def wip_bands(before):
    """Where the days before this year sat, as (ceiling, label) from the bottom up.

    Percentiles rather than a mean and standard deviations: the count spends most
    of its days in single digits and has a long thin tail, so a symmetric spread
    around the mean describes a distribution this isn't.
    """
    ordered = sorted(before)
    return [(round(percentile(ordered, q)), f"p{q}") for q in (50, 95, 99)]


def wip_figure(events, axis):
    """How many change requests stood open on each day, against the years before."""
    year = axis.year
    daily = daily_open(events)
    # Days are UTC, so an evening's events can already sit on tomorrow's date;
    # the axis ends on today's local date, and so does the line.
    days = [(d, v) for d, v in daily if d.year == year and d <= axis.through]
    # The count holds from its last event to the axis's last day.
    while days and days[-1][0] < axis.through:
        days.append((days[-1][0] + timedelta(days=1), days[-1][1]))
    before = [v for d, v in daily if d.year < year]
    if not days or not before:
        sys.exit(f"no change-request history either side of {year}")

    bands = wip_bands(before)
    standing = days[-1][1]
    peak_day, peak = max(days, key=lambda dv: dv[1])
    ceiling = (max(v for _, v in days) // 20 + 1) * 20
    # The month the line last came down inside the bands, so the label says when
    # it left them however the year has gone since.
    inside = [d for d, v in days if v <= bands[2][0]]
    left_in = (inside[-1] + timedelta(days=1)) if inside else days[0][0]

    width, height = FIG_W, 262
    left, right, top, bottom = axis.LEFT, axis.RIGHT, 22, 28
    iw, ih = width - left - right, height - top - bottom
    x = axis.x

    def y(v):
        return top + ih - v / ceiling * ih

    out = [
        f'<svg class="cpv" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="How many change requests I had open on each day of {year}. Shaded '
        f'bands across the bottom mark where the {len(before):,} days before this year '
        f'sat: half of them at {bands[0][0]} or below, {bands[2][0]} or below on 99 in '
        f'100. The line opens the year at {days[0][1]}, leaves the bands for good in '
        f'{left_in:%B}, peaks at {peak} on {peak_day:%B} {peak_day.day}, and stands '
        f'at {standing}.">',
    ]

    for i, (edge, label) in enumerate(bands):
        floor = bands[i - 1][0] if i else 0
        out.append(f'<rect class="cpv-band cpv-band{i}" x="{left}" y="{y(edge):.1f}" '
                   f'width="{iw}" height="{y(floor) - y(edge):.1f}" '
                   f'data-tip="{label} of the {len(before):,} days before {year} '
                   f'&#183; {floor} to {edge} open"/>')
        out.append(f'<text class="cpv-band-t" x="{width - right + 7}" '
                   f'y="{y(edge) + 4:.1f}" data-tip="{label} &#183; {edge} open">'
                   f'{label}</text>')

    for v in range(0, ceiling + 1, 20):
        out.append(f'<line class="cpv-grid" x1="{left}" x2="{width - right}" '
                   f'y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        out.append(f'<text class="cpv-ax" x="{left - 8}" y="{y(v) + 4:.1f}" '
                   f'text-anchor="end">{v}</text>')

    step = []
    for i, (d, v) in enumerate(days):
        step.append(f'{"M" if i == 0 else "L"}{x(d):.1f},{y(v):.1f}')
        step.append(f'L{x(d + timedelta(days=1)):.1f},{y(v):.1f}')
    out.append(f'<path class="cpv-level" d="{" ".join(step)}"/>')

    out += axis.labels(height - 9)

    spread = pstdev(before)
    sigma = (standing - sum(before) / len(before)) / spread
    # The sigma count is arithmetic on days that carry over from one another, so
    # it reads rarer than it is; it is quoted as a distance, not as odds.
    verdict = (f"{standing} open &#183; {sigma:.1f} standard deviations above a "
               f"typical day before {year}")
    if peak > standing:
        out.append(f'<circle class="cpv-peak" '
                   f'cx="{(x(peak_day) + x(peak_day + timedelta(days=1))) / 2:.1f}" cy="{y(peak):.1f}" r="3.5" '
                   f'data-tip="Peak &#183; {peak} open on {peak_day:%b} {peak_day.day}"/>')
    out.append(f'<circle class="cpv-now" cx="{x(days[-1][0] + timedelta(days=1)):.1f}" '
               f'cy="{y(standing):.1f}" r="3.5" data-tip="{verdict}"/>')
    out.append(f'<text class="cpv-now-t" x="{width - right + 7}" '
               f'y="{y(standing) + 5:.1f}" data-tip="{verdict}">{standing} open</text>')
    out.append("</svg>")
    return "\n".join(out), width



def delivered_per_month(routes, year):
    """Distinct CRs shipped as a tack deliverable, by the month the tack closed."""
    months = defaultdict(set)
    for path in sorted(routes.glob("*.yaml")) + sorted(routes.glob("*/routes/*.yaml")):
        for tack in (yaml.safe_load(path.read_text()) or {}).get("tacks") or []:
            when = re.match(rf"{year}-(\d{{2}})", str(tack.get("done_at") or ""))
            url = (tack.get("deliverable") or {}).get("url") or ""
            if when and CR_URL.search(url):
                months[int(when.group(1))].add(url.split("#")[0].rstrip("/"))
    return {month: len(urls) for month, urls in months.items()}


def cr_figure(routes, axis):
    """Change requests delivered per month, with the running month projected."""
    now = datetime.now(LOCAL)
    counts = delivered_per_month(routes, now.year)
    months = sorted(counts)
    if not months:
        sys.exit(f"{routes}: no change requests found")

    # The running month is only part-served, so its bar is what has landed and a
    # dashed outline carries the rest of the month at the rate so far.
    days_in = calendar.monthrange(now.year, now.month)[1]
    partial = months[-1] == now.month
    projected = round(counts[now.month] * days_in / now.day) if partial else 0

    # Sized to the width its sibling figures run at, so a reader scrolling the post
    # meets one column rather than three. The bars take their share of that.
    # A fixed hundred rather than a scale fitted to the tallest bar, so the reader
    # measures the year against a round number instead of against its own worst
    # month. The projection is the one thing allowed to run past it.
    width, height, left, right = FIG_W, 230, axis.LEFT, axis.RIGHT
    axis_max, base, apex = 100, 200.0, 40.0
    bar = axis.bar()
    scale = (base - apex) / axis_max

    out = [
        f'<svg class="cpv" viewBox="0 0 {width:g} {height}" role="img" '
        f'aria-label="Bar chart of change requests delivered per month against a scale '
        f'of a hundred, from {counts[months[0]]} in {calendar.month_name[months[0]]} to '
        f'a high of {max(counts.values())}.'
        + (f' The running month is drawn with a dashed outline showing where it lands '
           f'at the rate so far, {"above" if projected > axis_max else "below"} the '
           f'hundred line.' if partial else '') + '">',
    ]
    for v in range(0, axis_max + 1, 20):
        y_tick = base - v * scale
        out.append(f'<line class="cpv-grid" x1="{left}" x2="{width - right}" '
                   f'y1="{y_tick:.1f}" y2="{y_tick:.1f}"/>')
        out.append(f'<text class="cpv-ax" x="{left - 8}" y="{y_tick + 4:.1f}" '
                   f'text-anchor="end">{v}</text>')
    for month in months:
        x = axis.mid(month) - bar / 2
        n = counts[month]
        name = calendar.month_abbr[month]
        if partial and month == now.month:
            top = base - projected * scale
            out.append(f'<rect class="cpv-ghost" x="{x:g}" y="{top:.1f}" width="{bar:.1f}" '
                       f'height="{base - top:.1f}" rx="3" '
                       f'data-tip="{name} · ~{projected} at the rate so far"/>')
            out.append(f'<text class="cpv-guess" x="{x + bar / 2:.1f}" '
                       f'y="{top + 13:.1f}" text-anchor="middle">?</text>')
            tip = f"{name} · {n} so far, through the {now.day}th"
        else:
            tip = f"{name} · {n} change requests"
        y = base - n * scale
        out.append(f'<rect class="cpv-bar{" cpv-partial" if partial and month == now.month else ""}" '
                   f'x="{x:g}" y="{y:.1f}" width="{bar:.1f}" height="{n * scale:.1f}" rx="3" '
                   f'data-tip="{tip}"/>')
        out.append(f'<text class="cpv-ax" x="{x + bar / 2:.1f}" y="{height - 11}" '
                   f'text-anchor="middle">{name}</text>')
    out.append("</svg>")
    return "\n".join(out), width



def monthly_flow(events, year):
    """{month: (opened, closed)} for the year, in the author's local months."""
    flow = defaultdict(lambda: [0, 0])
    for at, kind, _ in events:
        when = datetime.fromtimestamp(at, LOCAL)
        if when.year == year:
            flow[when.month][kind] += 1
    return {month: tuple(pair) for month, pair in sorted(flow.items())}


def flow_figure(events, axis):
    """Opened minus closed per month: above the line the pile grew, below it shrank.

    The WIP line shows where the count stands; this shows which months moved it,
    so a month that burned the pile down reads as plainly as one that built it.
    """
    now = datetime.now(LOCAL)
    flow = monthly_flow(events, now.year)
    months = list(flow)
    if not months:
        sys.exit(f"no change-request events in {now.year}")
    nets = {m: o - c for m, (o, c) in flow.items()}

    width, height, left, right = FIG_W, 230, axis.LEFT, axis.RIGHT
    top, bottom = 20, 200.0
    step = 20
    hi = -(-max(0, *nets.values()) // step) * step
    lo = -(-max(0, *(-n for n in nets.values())) // step) * step
    scale = (bottom - top) / (hi + lo)
    zero = top + hi * scale
    bar = axis.bar()

    out = [
        f'<svg class="cpv" viewBox="0 0 {width:g} {height}" role="img" '
        f'aria-label="Bar chart of change requests opened minus closed each month of '
        f'{now.year}. Bars above the line are months the pile grew, bars below are '
        f'months it shrank. The largest rise is {max(nets.values())} and the largest '
        f'fall is {-min(nets.values())}.">',
    ]
    for v in range(-lo, hi + 1, step):
        y_tick = zero - v * scale
        cls = "cpv-zero" if v == 0 else "cpv-grid"
        out.append(f'<line class="{cls}" x1="{left}" x2="{width - right}" '
                   f'y1="{y_tick:.1f}" y2="{y_tick:.1f}"/>')
        out.append(f'<text class="cpv-ax" x="{left - 8}" y="{y_tick + 4:.1f}" '
                   f'text-anchor="end">{"+" if v > 0 else ""}{v}</text>')
    for month in months:
        opened, closed = flow[month]
        net = nets[month]
        x = axis.mid(month) - bar / 2
        name = calendar.month_abbr[month]
        so_far = f", through the {now.day}th" if month == now.month else ""
        tip = (f"{name} &#183; opened {opened}, closed {closed} &#183; "
               f"{'+' if net > 0 else ''}{net}{so_far}")
        y = zero - max(net, 0) * scale
        cls = "cpv-net-up" if net > 0 else "cpv-net-down"
        out.append(f'<rect class="{cls}" x="{x:g}" y="{y:.1f}" width="{bar:.1f}" '
                   f'height="{max(abs(net) * scale, 1):.1f}" rx="2" data-tip="{tip}"/>')
        out.append(f'<text class="cpv-ax" x="{x + bar / 2:.1f}" y="{height - 11}" '
                   f'text-anchor="middle">{name}</text>')
    out.append("</svg>")
    return "\n".join(out), width


def hit_box(cx, cy, band, tip):
    """A transparent target a week wide and 24 units tall, centred on a mark.

    A week's bar can be a pixel tall, too small to find with a pointer; the
    target carries the tooltip for it, and the site's tooltip anchors to its top,
    so it opens just above the bar.
    """
    return (f'<rect class="cpv-hit" x="{cx - band / 2:.1f}" y="{cy - 12:.1f}" '
            f'width="{band:.1f}" height="24" data-tip="{tip}"/>')


def weekly_flow(events, axis):
    """Each Monday-to-Sunday week that touches the year, in local time.

    Returns (monday, opened, closed, net) per week, where net is how far the open
    count moved across the week. The week holding `axis.through` is cut short by
    the record, which the caller marks.
    """
    first = axis.origin - timedelta(days=axis.origin.weekday())
    weeks = OrderedDict()
    monday = first
    while monday <= axis.through:
        weeks[monday] = [0, 0, None, None]
        monday += timedelta(days=7)
    # `opening` is the count standing when the first week starts, which a first
    # week with no events of its own carries through unchanged.
    standing, opening = 0, None
    for at, kind, level in events:
        day = datetime.fromtimestamp(at, LOCAL).date()
        if day < first:
            standing = level
            continue
        if opening is None:
            opening = standing
        if day > axis.through:
            break
        week = weeks[day - timedelta(days=day.weekday())]
        if week[2] is None:
            week[2] = standing
        week[kind] += 1
        week[3] = level
        standing = level
    out, carry = [], standing if opening is None else opening
    for monday, (opened, closed, start, end) in weeks.items():
        start = carry if start is None else start
        end = start if end is None else end
        out.append((monday, opened, closed, end - start))
        carry = end
    return out


def four_week_average(weeks):
    """The mean weekly net over each week and the three before it."""
    return [sum(w[3] for w in weeks[max(0, i - 3):i + 1]) / len(weeks[max(0, i - 3):i + 1])
            for i in range(len(weeks))]


def weekly_figure(events, axis):
    """Opened minus closed per week, with its 4-week average drawn through it.

    The monthly bars say which months moved the count; a month is too coarse to
    say whether the climb is speeding up. Weekly bars are noisy on their own, so
    the line averages the four weeks to each one, which reads as the slope of the
    WIP line in change requests per week.
    """
    weeks = weekly_flow(events, axis)
    if not weeks:
        sys.exit(f"no change-request events in {axis.year}")
    partial = weeks[-1][0] + timedelta(days=6) > axis.through
    full = weeks[:-1] if partial else weeks
    avg = four_week_average(full)

    width, height, left, right = FIG_W, 250, axis.LEFT, axis.RIGHT
    top, bottom = 18, 220.0
    step = 10
    nets = [w[3] for w in weeks]
    hi = -(-max(0, *nets) // step) * step
    lo = -(-max(0, *(-n for n in nets)) // step) * step
    scale = (bottom - top) / (hi + lo)
    zero = top + hi * scale
    band = axis.width * 7 / axis.span
    bar = band * 0.64

    def mid(monday):
        return max(left + bar / 2, axis.x(monday) + band / 2)

    def y(v):
        return zero - v * scale

    def per_week(v):
        return f"{'+' if v > 0 else '&#8722;' if v < 0 else ''}{abs(v):.1f}/wk"

    def signed(v):
        return f"{'+' if v > 0 else ''}{v}"

    peak = max(range(len(avg)), key=avg.__getitem__)
    trough = min(range(len(avg)), key=avg.__getitem__)
    out = [
        f'<svg class="cpv" viewBox="0 0 {width:g} {height}" role="img" '
        f'aria-label="Bar chart of change requests opened minus closed each week of '
        f'{axis.year}, with a line for the 4-week average. The average peaks at '
        f'{per_week(avg[peak])} in the week of {full[peak][0]:%B} {full[peak][0].day}, '
        f'falls to {per_week(avg[trough])} in the week of {full[trough][0]:%B} '
        f'{full[trough][0].day}, and stands at {per_week(avg[-1])}.">',
    ]
    for v in range(-lo, hi + 1, step):
        cls = "cpv-zero" if v == 0 else "cpv-grid"
        out.append(f'<line class="{cls}" x1="{left}" x2="{width - right}" '
                   f'y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        out.append(f'<text class="cpv-ax" x="{left - 8}" y="{y(v) + 4:.1f}" '
                   f'text-anchor="end">{signed(v)}</text>')
    hits = []
    for i, (monday, opened, closed, net) in enumerate(weeks):
        x = mid(monday) - bar / 2
        cut = partial and i == len(weeks) - 1
        trend = "" if cut else f" &#183; 4-week average {per_week(avg[i])}"
        so_far = f", through {axis.through:%b} {axis.through.day}" if cut else ""
        tip = (f"Week of {monday:%b} {monday.day} &#183; opened {opened}, closed "
               f"{closed} &#183; {signed(net)}{so_far}{trend}")
        cls = "cpv-net-partial" if cut else "cpv-net-up" if net > 0 else "cpv-net-down"
        out.append(f'<rect class="{cls}" x="{x:.1f}" y="{y(max(net, 0)):.1f}" '
                   f'width="{bar:.1f}" height="{max(abs(net) * scale, 1):.1f}" rx="1.5"/>')
        hits.append(hit_box(mid(monday), y(net), band, tip))
    out += hits
    line = " ".join(f'{"M" if i == 0 else "L"}{mid(w[0]):.1f},{y(a):.1f}'
                    for i, (w, a) in enumerate(zip(full, avg)))
    out.append(f'<path class="cpv-avg" d="{line}"/>')
    for i in (peak, trough):
        anchor_y = y(avg[i]) - 8 if i == peak else y(avg[i]) + 16
        out.append(f'<text class="cpv-avg-t" x="{mid(full[i][0]):.1f}" y="{anchor_y:.1f}" '
                   f'text-anchor="middle">{per_week(avg[i])}</text>')
    now_tip = f"4-week average {per_week(avg[-1])}, to the week of {full[-1][0]:%b} {full[-1][0].day}"
    out.append(f'<circle class="cpv-avg-now" cx="{mid(full[-1][0]):.1f}" cy="{y(avg[-1]):.1f}" '
               f'r="4" data-tip="{now_tip}"/>')
    # The line is the one mark the bars' colours don't explain, so its end label
    # names it.
    out.append(f'<text class="cpv-now-t" x="{width - right + 7}" y="{y(avg[-1]) + 1:.1f}" '
               f'data-tip="{now_tip}">{per_week(avg[-1])}</text>')
    out.append(f'<text class="cpv-band-t" x="{width - right + 7}" y="{y(avg[-1]) + 14:.1f}">'
               f'4-week avg</text>')
    out += axis.labels(height - 9)
    out.append("</svg>")
    return "\n".join(out), width


def splice(text, marker, svg, width):
    pattern = re.compile(
        rf"<!-- cpv:begin {marker} -->.*?<!-- cpv:end {marker} -->", re.S)
    if not pattern.search(text):
        sys.exit(f"no cpv:begin/cpv:end markers for {marker!r}")
    figure = (f'<!-- cpv:begin {marker} -->\n'
              f'<div class="cpv-fig cpv-fig--{marker}" style="--fig-w:{width}px">\n'
              f'<div class="cpv-scroll">{svg}</div>\n'
              f'<!-- cpv:end {marker} -->')
    return pattern.sub(lambda _: figure, text, count=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("repoviz", type=Path, help="repo-viz --json output")
    parser.add_argument("events", type=Path, help="export-cr-events.py output")
    parser.add_argument("--post", type=Path, required=True, help="the post to rewrite")
    parser.add_argument("--routes", type=Path, default=TACK,
                        help=f"tack routes, flat or a tack.db (default {TACK})")
    parser.add_argument("--only", action="append", metavar="MARKER",
                        help="draw only this figure (repeatable); the others keep "
                             "the data they were drawn from, which prose may quote")
    opts = parser.parse_args()

    data = json.loads(opts.repoviz.read_text())
    year = datetime.now(LOCAL).year
    jan1 = datetime(year, 1, 1, tzinfo=LOCAL)
    times = [(name, when) for name, when in commit_times(data) if when >= jan1]
    events = json.loads(opts.events.read_text())["events"]
    axis = YearAxis(year, datetime.now(LOCAL).date())

    builders = {
        "wip": lambda: wip_figure(events, axis),
        "flow": lambda: flow_figure(events, axis),
        "weekly": lambda: weekly_figure(events, axis),
        "hour": lambda: hour_figure(times),
        "week": lambda: week_figure(times),
        "cr": lambda: cr_figure(opts.routes, axis),
    }
    text = opts.post.read_text()
    unknown = set(opts.only or []) - set(builders)
    if unknown:
        sys.exit(f"--only: no figure named {', '.join(sorted(unknown))}")
    drawn = [m for m in builders if f"<!-- cpv:begin {m} -->" in text
             and (not opts.only or m in opts.only)]
    if not drawn:
        sys.exit(f"{opts.post}: no cpv:begin markers for any of {', '.join(builders)}")
    for marker in drawn:
        svg, width = builders[marker]()
        text = splice(text, marker, svg, width)
        print(f"  {marker}: {width:g}px wide")
    opts.post.write_text(text)
    print(f"{len(times)} commits -> {opts.post}")


if __name__ == "__main__":
    main()
