"""Ф7b: събирач + детектори със синтетични данни — положителни и БЕЗ фалшиви положителни."""
import random

import pytest

from app.analytics import detectors as D
from app.analytics.collector import AnalyticsCollector

TH = D.thresholds(None)
T0 = 1_800_000_000.0


def mesh(node="!aa000001", pid=1, gw="!bb000001", portnum=1, text=None, via_mqtt=False, hop_start=3,
         hop_limit=2, channel_id=None, rx_time=None, payload_hash=None, form="clear"):
    return {"node_id": node, "packet_id": pid, "gateway_id": gw, "portnum_num": portnum, "text": text,
            "via_mqtt": via_mqtt, "hop_start": hop_start, "hop_limit": hop_limit, "channel_id": channel_id,
            "rx_time": rx_time, "payload_hash": payload_hash, "payload_form": form}


def feed(c, items, t=T0):
    for i, m in enumerate(items):
        origin = m.pop("_origin", None)
        region = m.pop("_region", "EU_868")
        ch = m.pop("_channel", "LongFast")
        c.observe(m, region, ch, origin, now=t + i * 0.05)


# ---- thresholds ----
def test_thresholds_merge_and_bounds():
    t = D.thresholds({"flood_z": 5, "flood_min_pkts": -1, "mis_regions": "abc", "quiet_s": True,
                      "disabled": ["flood", "bogus"]})
    assert t["flood_z"] == 5.0 and t["flood_min_pkts"] == 40 and t["mis_regions"] == 3 and t["quiet_s"] == 600
    assert t["disabled"] == ["flood"]
    assert D.thresholds("junk")["flood_z"] == 3.0


# ---- baseline / z ----
def test_baseline_and_zscore():
    b = D.baseline_stats([10] * 100)
    assert b["active_hours"] == 100 and b["mean"] == pytest.approx(10 * 100 / 168)
    assert D.baseline_stats([]) is None
    # много активна база: 60/ч ±20; 96/ч е нормално, 300/ч — не
    busy = D.baseline_stats([60 + (i % 5) * 10 - 20 for i in range(168)])
    assert D.zscore(96, busy) < 3 < D.zscore(300, busy)


# ---- flood ----
def snap_of(items, window=300):
    c = AnalyticsCollector()
    feed(c, items)
    return c.snapshot(window, now=T0 + 10)


def test_flood_volume_with_baseline_fires():
    items = [mesh(node="!f1000001", pid=i, text=f"t{i}") for i in range(1, 121)]
    base = {"!f1000001": D.baseline_stats([4] * 100)}          # обичайно ~4/ч
    f = D.detect_flood(snap_of(items), base, TH)
    assert len(f) == 1 and f[0].subject == "!f1000001" and f[0].culprit == {"type": "node", "id": "!f1000001"}
    assert f[0].details["reasons"][0]["code"] == "volume" and f[0].details["reasons"][0]["z"] > 3
    assert "{who}" in f[0].explain and "наводнява" in f[0].explain


def test_flood_not_for_chatty_but_normal_node():
    items = [mesh(node="!f1000002", pid=i) for i in range(1, 50)]     # 49 за 5 мин ≈ 588/ч
    base = {"!f1000002": D.baseline_stats([600 + (i % 7) * 40 for i in range(168)])}
    assert D.detect_flood(snap_of(items), base, TH) == []


def test_flood_below_min_volume_never_fires():
    items = [mesh(node="!f1000003", pid=i) for i in range(1, 30)]
    assert D.detect_flood(snap_of(items), {"!f1000003": D.baseline_stats([1] * 100)}, TH) == []


def test_flood_new_node_needs_triple_threshold():
    n40 = [mesh(node="!f1000004", pid=i) for i in range(1, 61)]       # 60 < 40×3
    assert D.detect_flood(snap_of(n40), {}, TH) == []
    n150 = [mesh(node="!f1000004", pid=i) for i in range(1, 151)]
    f = D.detect_flood(snap_of(n150), {}, TH)
    assert len(f) == 1 and f[0].details["reasons"][0]["z"] is None


def test_flood_repeated_text_and_nodeinfo_storm():
    items = [mesh(node="!f1000005", pid=i, text="КУПИ СЕГА") for i in range(1, 11)]
    items += [mesh(node="!f1000005", pid=100 + i, portnum=4) for i in range(7)]
    f = D.detect_flood(snap_of(items), {}, TH)
    codes = {r["code"] for r in f[0].details["reasons"]}
    assert codes == {"repeat_text", "nodeinfo_storm"} and len(f) == 1   # един ред на подател


def test_flood_same_text_by_different_nodes_is_fine():
    items = [mesh(node=f"!f10000{i:02x}", pid=1, text="ok") for i in range(30)]
    assert D.detect_flood(snap_of(items), {}, TH) == []


def test_flood_counts_distinct_packets_not_copies():
    # един пакет, чут от 5 гейта ×30 пъти = 1 пакет за подателя
    items = [mesh(node="!f1000006", pid=1, gw=f"!bb00000{g}") for g in range(5) for _ in range(30)]
    s = snap_of(items)
    assert s["senders"]["!f1000006"]["n"] == 1


# ---- misconfig_gw ----
def test_misconfig_via_mqtt_reuplink():
    items = [mesh(gw="!9e000001", node=f"!e{i:07x}", pid=i, via_mqtt=(i % 10 != 0)) for i in range(1, 61)]
    f = D.detect_misconfig_gw(snap_of(items), TH)
    assert len(f) == 1 and f[0].subject == "!9e000001" and f[0].culprit["type"] == "gateway"
    assert f[0].details["reasons"][0]["code"] == "via_mqtt"


def test_misconfig_many_regions_and_channel_mismatch():
    items = []
    for i in range(60):
        items.append(mesh(gw="!9e000002", node="!e0000001", pid=i + 1, channel_id="Other" if i % 2 else "LongFast",
                          **{}) | {"_region": ["EU_868", "US", "ANZ", "UA_868"][i % 4], "_channel": "LongFast"})
    f = D.detect_misconfig_gw(snap_of(items), TH)
    codes = {r["code"] for r in f[0].details["reasons"]}
    assert {"regions", "channel"} <= codes


def test_misconfig_loop_same_ear_copies():
    items = []
    for i in range(1, 41):
        items += [mesh(gw="!9e000003", node="!e0000002", pid=i)] * 1
        items += [mesh(gw="!9e000003", node="!e0000002", pid=i)]          # същото ухо пак
    f = D.detect_misconfig_gw(snap_of(items), TH)
    assert any(r["code"] == "loop" for r in f[0].details["reasons"])


def test_loop_not_triggered_by_different_gateways_hearing_same_packet():
    items = []
    for i in range(1, 41):
        items += [mesh(gw="!9e000004", node="!e0000003", pid=i), mesh(gw="!9e000005", node="!e0000003", pid=i)]
    assert D.detect_misconfig_gw(snap_of(items), TH) == []


def test_misconfig_clock_skew_direct_only():
    c = AnalyticsCollector()
    for i in range(40):
        c.observe(mesh(gw="!9e000006", node="!e0000004", pid=i + 1, rx_time=int(T0 - 3600)), "EU_868", "LongFast",
                  None, now=T0 + i * 0.1)
    f = D.detect_misconfig_gw(c.snapshot(300, now=T0 + 10), TH)
    assert f and any(r["code"] == "clock" for r in f[0].details["reasons"])
    # същото през мост → не е вина на гейта
    c2 = AnalyticsCollector()
    for i in range(40):
        c2.observe(mesh(gw="!9e000007", node="!e0000004", pid=i + 1, rx_time=int(T0 - 3600)), "EU_868", "LongFast",
                   "bridge:xyz", now=T0 + i * 0.1)
    assert D.detect_misconfig_gw(c2.snapshot(300, now=T0 + 10), TH) == []


def test_misconfig_missing_hop_start_old_firmware():
    items = [mesh(gw="!9e000008", node=f"!e1{i:06x}", pid=i, hop_start=None, hop_limit=None) for i in range(1, 51)]
    f = D.detect_misconfig_gw(snap_of(items), TH)
    assert f and f[0].details["reasons"][0]["code"] == "no_hop" and f[0].score < 1


def test_misconfig_quiet_gateway_not_flagged():
    items = [mesh(gw="!9e000009", node=f"!e2{i:06x}", pid=i, channel_id="LongFast", rx_time=int(T0)) for i in range(1, 80)]
    assert D.detect_misconfig_gw(snap_of(items), TH) == []


def test_misconfig_low_volume_not_flagged():
    items = [mesh(gw="!9e00000a", node="!e0000005", pid=i, via_mqtt=True) for i in range(1, 10)]
    assert D.detect_misconfig_gw(snap_of(items), TH) == []


# ---- spoof ----
def test_spoof_same_id_different_payload():
    items = [mesh(node="!5e000001", pid=77, gw="!bb000001", payload_hash="aaaa"),
             mesh(node="!5e000001", pid=77, gw="!bb000002", payload_hash="bbbb")]
    f = D.detect_spoof(snap_of(items), [], TH)
    assert len(f) == 1 and f[0].subject == "!5e000001" and f[0].details["packet_conflicts"]["count"] == 1
    assert set(f[0].details["packet_conflicts"]["gateways"]) == {"!bb000001", "!bb000002"}


def test_spoof_same_payload_many_gateways_is_fine():
    items = [mesh(node="!5e000002", pid=78, gw=f"!bb00000{g}", payload_hash="cccc") for g in range(5)]
    assert D.detect_spoof(snap_of(items), [], TH) == []


def test_spoof_clear_vs_encrypted_forms_not_compared():
    items = [mesh(node="!5e000003", pid=79, payload_hash="aaaa", form="clear"),
             mesh(node="!5e000003", pid=79, gw="!bb000002", payload_hash="zzzz", form="enc")]
    assert D.detect_spoof(snap_of(items), [], TH) == []


def test_spoof_missing_hash_ignored():
    items = [mesh(node="!5e000004", pid=80, payload_hash=None), mesh(node="!5e000004", pid=80, gw="!bb000002", payload_hash="x")]
    assert D.detect_spoof(snap_of(items), [], TH) == []


def test_spoof_pubkey_change_merges_with_conflict():
    items = [mesh(node="!5e000005", pid=81, payload_hash="a"), mesh(node="!5e000005", pid=81, gw="!bb000002", payload_hash="b")]
    pk = [{"node_id": "!5e000005", "first_fp": "abcdef012345", "fp": "fedcba543210", "changed_ts": T0}]
    f = D.detect_spoof(snap_of(items), pk, TH)
    assert len(f) == 1 and "pubkey_change" in f[0].details and "packet_conflicts" in f[0].details
    only = D.detect_spoof(snap_of([]), pk, TH)
    assert len(only) == 1 and "ключ" in only[0].explain


# ---- gateway_silent ----
def test_gateway_silent_rhythm_based():
    row = {"gateway_id": "!0a000001", "last_ts": T0 - 3600, "rhythm_s": 60, "active_min": 500}
    f = D.detect_gateway_silent([row], TH, T0)
    assert len(f) == 1 and f[0].details["threshold_s"] == 300 and f[0].culprit["id"] == "!0a000001"


def test_gateway_silent_not_for_slow_rhythm_or_no_history_or_short_pause():
    slow = {"gateway_id": "!0a000002", "last_ts": T0 - 3600, "rhythm_s": 1800, "active_min": 100}   # праг 9000 s
    new = {"gateway_id": "!0a000003", "last_ts": T0 - 7200, "rhythm_s": 60, "active_min": 5}
    short = {"gateway_id": "!0a000004", "last_ts": T0 - 200, "rhythm_s": 60, "active_min": 900}
    nodata = {"gateway_id": "!0a000005", "last_ts": None, "rhythm_s": None, "active_min": 0}
    assert D.detect_gateway_silent([slow, new, short, nodata], TH, T0) == []


# ---- bridge_degraded ----
def test_bridge_degraded_drop_vs_baseline():
    bad = {"bridge_id": "b1", "name": "Публичен", "current": 10, "baseline": 400, "base_buckets": 100}
    ok = {"bridge_id": "b2", "name": "Нормален", "current": 300, "baseline": 400, "base_buckets": 100}
    quiet = {"bridge_id": "b3", "name": "Тих", "current": 0, "baseline": 3, "base_buckets": 100}
    young = {"bridge_id": "b4", "name": "Нов", "current": 0, "baseline": 500, "base_buckets": 2}
    f = D.detect_bridge_degraded([bad, ok, quiet, young], TH)
    assert [x.subject for x in f] == ["b1"] and f[0].details["drop_pct"] == 98
    assert f[0].culprit == {"type": "bridge", "id": "b1", "name": "Публичен"}


# ---- жизнен цикъл ----
def test_plan_dedup_resolve_and_manual_cooldown():
    f1 = D.Finding("flood", "!x", 5, 300, "e", {"type": "node", "id": "!x"})
    f2 = D.Finding("flood", "!y", 5, 300, "e", {"type": "node", "id": "!y"})
    f3 = D.Finding("spoof", "!z", 5, 300, "e", {"type": "node", "id": "!z"})
    active = {("flood", "!x"): {"id": 1, "status": "open"}, ("flood", "!old"): {"id": 2, "status": "ack"},
              ("flood", "!recent"): {"id": 3, "status": "open"}}
    last = {("flood", "!x"): T0, ("flood", "!old"): T0 - 700, ("flood", "!recent"): T0 - 100}
    p = D.plan_anomalies(active, [f1, f2, f3], {("spoof", "!z")}, last, T0, TH)
    assert [(i, f.subject) for i, f in p["update"]] == [(1, "!x")]
    assert [f.subject for f in p["insert"]] == ["!y"]            # дедуп: !x е update, не нов ред
    assert p["suppressed"] == [("spoof", "!z")]                  # ръчно затворен → няма повторно отваряне
    assert p["resolve"] == [2]                                    # тих период 600 s; !recent още не е


# ---- събирач ----
def test_collector_memory_is_bounded_and_never_raises():
    c = AnalyticsCollector(seen_s=60)
    c.observe(None, None, None, None)
    c.observe({"node_id": "bad"}, None, None, None)
    c.observe({"node_id": "!aa", "packet_id": 1, "gateway_id": "!bb", "rx_time": "x", "hop_start": "y"}, None, None, None, now=T0)
    for i in range(3000):
        c.observe(mesh(node="!aa000001", pid=i, gw="!bb000001"), "EU", "LF", None, now=T0 + i * 0.1)
    c.observe(mesh(pid=999999), "EU", "LF", None, now=T0 + 3600)
    assert c.stats()["seen"] < 3100
    assert len(c._buckets) <= 61


# ---- QA гейт: ≤5 фалшиви аномалии/час върху реалистичен трафик ----
def test_realistic_hour_has_no_false_anomalies():
    rnd = random.Random(7)
    nodes = [f"!{0x10000000 + i:08x}" for i in range(40)]
    gws = [f"!{0xB0000000 + i:08x}" for i in range(6)]
    c = AnalyticsCollector()
    # 7-дневна база: телеметрия на 15 мин + позиция на 15 мин + текст на ~2 ч ≈ 8.5/ч; рутерът 90/ч
    base = {n: D.baseline_stats([8 + rnd.randint(-3, 3) for _ in range(168)]) for n in nodes}
    router = nodes[0]
    base[router] = D.baseline_stats([90 + rnd.randint(-15, 15) for _ in range(168)])
    pid = 1
    anomalies = []
    for minute in range(60):
        t = T0 + minute * 60
        for n in nodes:
            per_min = 90 / 60 if n == router else 8.5 / 60
            k = 1 if rnd.random() < per_min else 0
            if n == nodes[5] and minute in (10, 40):     # зареждане на възела: 8 пакета наведнъж
                k = 8
            for _ in range(k):
                pid += 1
                port = rnd.choice([67, 67, 3, 1, 1, 4 if rnd.random() < 0.02 else 67])
                heard = rnd.sample(gws, rnd.randint(1, 3))
                txt = rnd.choice(["здравей", "тест", "на линия", "ok", "къде си?"]) if port == 1 else None
                for g in heard:
                    c.observe(mesh(node=n, pid=pid, gw=g, portnum=port, text=txt, hop_start=3,
                                   hop_limit=rnd.randint(1, 3), channel_id="LongFast", rx_time=int(t) - rnd.randint(0, 3),
                                   payload_hash=f"{pid:x}", via_mqtt=False), "EU_868", "LongFast", None,
                              now=t + rnd.random() * 59)
        s = c.snapshot(300, now=t + 60)
        anomalies += D.detect_flood(s, base, TH) + D.detect_misconfig_gw(s, TH) + D.detect_spoof(s, [], TH)
    assert len(anomalies) <= 5, [(a.kind, a.subject, a.explain) for a in anomalies][:5]
    assert anomalies == []      # на практика 0


# ---------- №26 unknown_port: веднъж на порт на ден ----------

def test_unknown_port_once_per_port_per_day_collector_and_detector():
    import time as _t
    from app.analytics import detectors as D
    from app.analytics.collector import AnalyticsCollector
    day1 = 1_800_000_000.0                     # UTC ден A
    day2 = day1 + 86400
    c = AnalyticsCollector()

    def mesh(pid, port=300, gw="!aaaa0001"):
        return {"node_id": "!11111111", "packet_id": pid, "gateway_id": gw, "unknown_port": port, "portnum_num": port}

    for i in range(1, 6):
        c.observe(mesh(i), "EU_868", "LongFast", None, now=day1 + i)
    c.observe(mesh(99, port=301), "EU_868", "LongFast", None, now=day1 + 10)
    c.observe(mesh(1), "EU_868", "LongFast", None, now=day1 + 11)       # копие на вече видян пакет — не се брои
    snap = c.snapshot(300, day1 + 20)
    f = D.detect_unknown_port(snap, day1 + 20)
    assert sorted(x.subject for x in f) == ["300", "301"]               # една аномалия на порт, не на пакет
    p300 = next(x for x in f if x.subject == "300")
    assert p300.kind == "unknown_port" and p300.details["count_today"] == 5 and "300" in p300.explain
    assert "unknown_port" in D.KINDS
    # на следващия ден няма finding (→ авто-затваряне чрез plan_anomalies), докато порт не се появи пак
    assert D.detect_unknown_port(c.snapshot(300, day2 + 20), day2 + 20) == []
    c.observe(mesh(500), "EU_868", "LongFast", None, now=day2 + 30)
    f2 = D.detect_unknown_port(c.snapshot(300, day2 + 40), day2 + 40)
    assert [x.subject for x in f2] == ["300"] and f2[0].details["count_today"] == 1 and f2[0].details["total"] == 6
