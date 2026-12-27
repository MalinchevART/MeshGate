"""Кога мостът е бил долу: от записите „up -> down: причина“ / „down -> up“ (чисто, без база)."""
from __future__ import annotations


def outages(events: list[tuple]) -> list[dict]:
    """events: (време, „старо -> ново[: причина]“) по ред. → най-новото отгоре; to = None значи още е долу."""
    out: list[dict] = []
    open_: dict | None = None
    for ts, text in events:
        head, _, why = text.partition(": ")
        new = head.split("->")[-1].strip()
        if new == "down" and open_ is None:
            open_ = {"from": ts.isoformat(), "to": None, "seconds": None, "reason": why or None, "_t": ts}
        elif new == "up" and open_ is not None:
            open_["to"], open_["seconds"] = ts.isoformat(), round((ts - open_["_t"]).total_seconds())
            out.append(open_)
            open_ = None
    if open_ is not None:
        out.append(open_)
    for o in out:
        o.pop("_t")
    return out[::-1]
