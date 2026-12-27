"""Собствен 5-полеен cron (A4), без зависимости. Часова зона по подразбиране
Europe/Sofia (zoneinfo; при липса на tzdata — вграден EU DST резерв).

Синтаксис: `мин час ден-от-месеца месец ден-от-седмицата`; всяко поле е списък
от `*`, `N`, `A-B`, `*/S`, `A-B/S`, `A/S`; месеци jan–dec, дни sun–sat (0 и 7 =
неделя). Когато И ДЕНЯТ-от-месеца, И ДЕНЯТ-от-седмицата са ограничени, пасва
всеки от тях (като Vixie cron)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

TZ_NAME = "Europe/Sofia"
_MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
_DOWS = {d: i for i, d in enumerate("sun mon tue wed thu fri sat".split())}


class CronError(ValueError):
    pass


def _parse_field(text: str, lo: int, hi: int, names: dict[str, int] | None,
                 what: str) -> tuple[frozenset[int], bool]:
    """→ (множество от стойности, дали е „*“ без ограничение)."""
    vals: set[int] = set()
    star = False

    def num(tok: str) -> int:
        t = tok.strip().lower()
        if names and t in names:
            return names[t]
        if not t.isdigit():
            raise CronError(f"{what}: невалидна стойност {tok!r}")
        return int(t)

    for part in text.split(","):
        part = part.strip()
        if not part:
            raise CronError(f"{what}: празен елемент")
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            if not s.isdigit() or int(s) < 1:
                raise CronError(f"{what}: невалидна стъпка {s!r}")
            step = int(s)
        if part == "*":
            a, b = lo, hi
            if step == 1:
                star = True
        elif "-" in part:
            x, y = part.split("-", 1)
            a, b = num(x), num(y)
        else:
            a = num(part)
            b = hi if step > 1 else a
        if not (lo <= a <= (hi + 1 if what == "ден от седмицата" else hi)) or \
                not (lo <= b <= (hi + 1 if what == "ден от седмицата" else hi)) or a > b:
            raise CronError(f"{what}: {a}-{b} е извън {lo}–{hi}")
        for v in range(a, b + 1, step):
            vals.add(0 if (what == "ден от седмицата" and v == 7) else v)
    return frozenset(vals), star


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    doms: frozenset[int]
    months: frozenset[int]
    dows: frozenset[int]
    dom_star: bool
    dow_star: bool
    expr: str = ""

    def matches(self, t: dt.datetime) -> bool:
        """t е локално (в зоната на правилото) време."""
        if t.minute not in self.minutes or t.hour not in self.hours or t.month not in self.months:
            return False
        dow = (t.weekday() + 1) % 7  # понеделник=0 → 1 … неделя=0
        dom_ok = t.day in self.doms
        dow_ok = dow in self.dows
        if self.dom_star and self.dow_star:
            return True
        if self.dom_star:
            return dow_ok
        if self.dow_star:
            return dom_ok
        return dom_ok or dow_ok

    @property
    def every_hour(self) -> bool:
        """Важи за всеки час (`*/5 * * * *`) — интервал, а не „веднъж в 03:30“."""
        return len(self.hours) == 24

    def next_after(self, t: dt.datetime, limit_days: int = 366 * 2) -> dt.datetime | None:
        """Следващото съвпадение СТРОГО след t (naive/aware се запазват)."""
        cur = t.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        end = t + dt.timedelta(days=limit_days)
        while cur <= end:
            if cur.month not in self.months:
                cur = (cur.replace(day=1, hour=0, minute=0) + dt.timedelta(days=32)).replace(day=1)
                continue
            day_ok = self.matches(cur.replace(hour=next(iter(self.hours)), minute=next(iter(self.minutes))))
            if not day_ok:
                cur = cur.replace(hour=0, minute=0) + dt.timedelta(days=1)
                continue
            if cur.hour not in self.hours:
                cur = cur.replace(minute=0) + dt.timedelta(hours=1)
                continue
            if cur.minute not in self.minutes:
                cur += dt.timedelta(minutes=1)
                continue
            return cur
        return None


def parse_cron(expr: str) -> Cron:
    parts = str(expr).split()
    if len(parts) != 5:
        raise CronError("очакват се 5 полета: мин час ден месец ден-от-седмицата")
    mi, _ = _parse_field(parts[0], 0, 59, None, "минути")
    ho, _ = _parse_field(parts[1], 0, 23, None, "часове")
    dom, dstar = _parse_field(parts[2], 1, 31, None, "ден от месеца")
    mo, _ = _parse_field(parts[3], 1, 12, _MONTHS, "месец")
    dow, wstar = _parse_field(parts[4], 0, 6, _DOWS, "ден от седмицата")
    return Cron(mi, ho, dom, mo, dow, dstar, wstar, " ".join(parts))


# --------------------------------------------------------------------------------
# часова зона
# --------------------------------------------------------------------------------

def _last_sunday(year: int, month: int) -> dt.date:
    d = dt.date(year, month, 31)
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def sofia_offset_fallback(utc: dt.datetime) -> dt.timedelta:
    """EET (+2) / EEST (+3): лятно време от последната неделя на март 01:00 UTC
    до последната неделя на октомври 01:00 UTC."""
    y = utc.year
    start = dt.datetime.combine(_last_sunday(y, 3), dt.time(1), tzinfo=dt.timezone.utc)
    end = dt.datetime.combine(_last_sunday(y, 10), dt.time(1), tzinfo=dt.timezone.utc)
    return dt.timedelta(hours=3 if start <= utc < end else 2)


def to_local(utc: dt.datetime, tz: str = TZ_NAME) -> dt.datetime:
    """aware UTC → naive локално време в `tz`."""
    utc = utc.astimezone(dt.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return utc.astimezone(ZoneInfo(tz)).replace(tzinfo=None)
    except Exception:
        if tz != TZ_NAME:
            return utc.replace(tzinfo=None)
        return (utc + sofia_offset_fallback(utc)).replace(tzinfo=None)


def minute_key(utc: dt.datetime, tz: str = TZ_NAME) -> str:
    return to_local(utc, tz).strftime("%Y-%m-%dT%H:%M")


def due(expr: str, utc: dt.datetime, last_key: str | None, tz: str = TZ_NAME) -> tuple[bool, str]:
    """Дали cron-ът пасва на текущата локална минута И още не е изпълнен за нея.
    → (due, ключ на минутата). Дедупът по ключ гарантира „веднъж“ при чести tick-ове."""
    key = minute_key(utc, tz)
    cur = to_local(utc, tz)
    one_min, one_h = dt.timedelta(minutes=1), dt.timedelta(hours=1)
    repeated = to_local(utc - one_h, tz) == cur       # есенно връщане: втори проход на същия местен час
    if repeated:
        key += "#2"                                    # друга минута е, макар часовникът да показва същото
    if key == last_key:
        return False, key
    cron = parse_cron(expr)
    # №21: правило с определен час („30 3 * * *“) не се изпълнява втори път; интервал за всеки час
    # („*/5 * * * *“) продължава — иначе мълчи цял час
    if repeated:
        return cron.every_hour and cron.matches(cur), key
    # №21: пролетно изместване — пропуснатите локални минути се догонват в първата минута след скока
    prev = to_local(utc - one_min, tz)
    if cur - prev > one_min:
        t = prev + one_min
        while t <= cur:
            if cron.matches(t):
                return True, key
            t += one_min
        return False, key
    return cron.matches(cur), key


@dataclass(frozen=True)
class Window:
    """„Кога важи“ (№19): един или повече изрази, разделени с „;“ — важи, ако поне един съвпада.
    Нощ само в избрани дни не се изразява с един cron: „пт 22–06“ = `* 22-23 * * 5; * 0-5 * * 6`."""
    parts: tuple[Cron, ...]
    expr: str

    def matches(self, t: dt.datetime) -> bool:
        return any(c.matches(t) for c in self.parts)


def parse_window(expr: str) -> Window:
    parts = tuple(parse_cron(p) for p in str(expr).split(";"))
    return Window(parts, "; ".join(p.expr for p in parts))
