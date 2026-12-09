"""Seasons from a set of months inside a period. Pure Python (no Earth Engine, no qgis): unit-testable.

Rules (DESIGN §2, §6):
- A season is the set of ticked months. If the ticked months form one run that crosses New Year (e.g. Nov, Dec,
  Jan, Feb), the season belongs to the year in which it STARTS: Nov 2023 – Feb 2024 is season 2023.
- Per year: one season window per season-year, cut to the period. A window is *complete* when every ticked month
  lies fully inside the period.
- Pooled: every day of the ticked months inside the period, one composite.
"""

import calendar
import datetime as dt

MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
PRESETS = {
    'DJF': [12, 1, 2],
    'MAM': [3, 4, 5],
    'JJA': [6, 7, 8],
    'SON': [9, 10, 11],
}


def _norm(months):
    return sorted({int(m) for m in months if 1 <= int(m) <= 12})


def runs(months):
    """Circular runs of consecutive months, each starting at its first month: [11,12,1,2] -> [[11,12,1,2]]."""
    ms = _norm(months)
    if not ms:
        return []
    if len(ms) == 12:
        return [list(range(1, 13))]
    s = set(ms)
    starts = [m for m in ms if ((m - 2) % 12) + 1 not in s]      # month whose previous month is not ticked
    out = []
    for st in sorted(starts):
        run, m = [], st
        while m in s:
            run.append(m)
            m = m % 12 + 1
        out.append(run)
    return out


def start_month(months):
    """First month of the season (where a season-year begins). For one run that wraps, its first month (11 for
    Nov–Feb); otherwise January (no wrap: the season-year is the calendar year)."""
    rs = runs(months)
    if len(rs) == 1 and rs[0][0] > rs[0][-1]:
        return rs[0][0]
    return 1


def label(months):
    """Short file-safe name: DJF / JJA for the presets, Nov-Feb for one run, Jan+Jul+Oct otherwise."""
    ms = _norm(months)
    for name, pm in PRESETS.items():
        if sorted(pm) == ms:
            return name
    if len(ms) == 12:
        return 'All'
    rs = runs(ms)
    if len(rs) == 1:
        r = rs[0]
        return MONTHS[r[0] - 1] if len(r) == 1 else f'{MONTHS[r[0] - 1]}-{MONTHS[r[-1] - 1]}'
    return '+'.join(MONTHS[m - 1] for m in ms)


def long_label(months):
    rs = runs(months)
    return ', '.join(MONTHS[r[0] - 1] if len(r) == 1 else f'{MONTHS[r[0] - 1]}–{MONTHS[r[-1] - 1]}' for r in rs)


def season_year(day, months):
    sm = start_month(months)
    return day.year if day.month >= sm else day.year - 1


def _month_end(y, m):
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def _d(x):
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(x)


def seasons(start, end, months):
    """Season windows (per year) inside [start, end].

    Returns a list of dicts {year, first, last, months, complete} sorted by year; first/last are dt.date (cut to the
    period), months = the ticked months that fall in the window.
    """
    start, end = _d(start), _d(end)
    ms = set(_norm(months))
    groups = {}
    y, m = start.year, start.month
    while dt.date(y, m, 1) <= end:
        if m in ms:
            first = max(start, dt.date(y, m, 1))
            last = min(end, _month_end(y, m))
            full = first.day == 1 and last == _month_end(y, m)
            sy = season_year(dt.date(y, m, 1), ms)
            g = groups.setdefault(sy, {'year': sy, 'first': first, 'last': last, 'months': [], 'full': []})
            g['first'] = min(g['first'], first)
            g['last'] = max(g['last'], last)
            g['months'].append(m)
            g['full'].append(full)
        m += 1
        if m > 12:
            m, y = 1, y + 1
    out = []
    for sy in sorted(groups):
        g = groups[sy]
        out.append({'year': sy, 'first': g['first'], 'last': g['last'], 'months': g['months'],
                    'complete': len(g['months']) == len(ms) and all(g['full'])})
    return out


def in_season(day, months):
    return _d(day).month in set(_norm(months))


def days_for(window, months, days):
    """The dates (YYYY-MM-DD strings) of ``days`` that fall in this season window."""
    ms = set(_norm(months))
    return [d for d in days if window['first'] <= _d(d) <= window['last'] and _d(d).month in ms]


def window_text(w):
    """'Jun 2024 – Aug 2024' style text for a window (shows the cut when the period ends inside a month).
    Months that are not consecutive are listed: 'Jan, Jul 2024'."""
    if len(runs(w['months'])) > 1:
        return ', '.join(MONTHS[m - 1] for m in w['months']) + f" {w['first'].year}" + (
            f"–{w['last'].year}" if w['last'].year != w['first'].year else '')

    def one(day, is_first):
        whole = day.day == 1 if is_first else day == _month_end(day.year, day.month)
        return f'{MONTHS[day.month - 1]} {day.year}' if whole else day.isoformat()
    a, b = one(w['first'], True), one(w['last'], False)
    return a if a == b else f'{a} – {b}'


def tag(months, years, per_year=True):
    """File tag: season-JJA_2024 (per year) or season-JJA_2019-2024 (pooled)."""
    lab = label(months)
    if per_year:
        return f'season-{lab}_{years}'
    y0, y1 = min(years), max(years)
    return f'season-{lab}_{y0}' if y0 == y1 else f'season-{lab}_{y0}-{y1}'
