"""Е1 т.3 (04.12.2026): шумен възел — динамичен праг по медианата на чутите възли.
Подразбиране (план Е1): жълто > 3× медианата за час и ≥ 2/мин; спиране > 6× и ≥ 4/мин за 5 мин;
спирането създава филтър В НАБЛЮДЕНИЕ, „Спира наистина“ остава ръчно (админ)."""
import asyncio
import json

from app.analytics import detectors as D
from app.analytics.collector import AnalyticsCollector
from app.analytics.engine import AnalyticsEngine

TH = D.thresholds(None)
T0 = 1_800_000_000.0


def mesh(node, pid, gw="!bb000001"):
    return {"node_id": node, "packet_id": pid, "gateway_id": gw, "portnum_num": 1, "text": None,
            "via_mqtt": False, "hop_start": 3, "hop_limit": 2, "channel_id": None, "rx_time": None,
            "payload_hash": None, "payload_form": "clear"}


def build(per_node: dict[str, tuple[int, int]]):
    """per_node: възел → (пакета в първите 55 мин, пакета в последните 5 мин)."""
    c = AnalyticsCollector()
    pid = 1
    for node, (early, late) in per_node.items():
        for i in range(early):
            c.observe(mesh(node, pid), "EU_868", "LongFast", None, now=T0 + (i % 3300)); pid += 1
        for i in range(late):
            c.observe(mesh(node, pid), "EU_868", "LongFast", None, now=T0 + 3300 + (i % 290)); pid += 1
    now = T0 + 3599
    return c.snapshot(3600, now), c.snapshot(300, now)


QUIET = {f"!aa0000{i:02x}": (20, 2) for i in range(10)}     # обичайните: 22/час


def test_quiet_network_no_findings():
    assert D.detect_noisy(*build(QUIET), TH) == []


def test_warn_yellow_only_over_mult_and_rate():
    # 200/час ≈ 3.3/мин, медиана 22 → 9×; последните 5 мин спокойно → само жълто
    f = D.detect_noisy(*build({**QUIET, "!cc000001": (198, 2)}), TH)
    assert [(x.subject, x.details["level"]) for x in f] == [("!cc000001", "warn")]
    assert 20 <= f[0].score < 100                  # картата е „внимание“, не „опасност“
    # много пъти над медианата, но под 2/мин → нищо (рядък възел в тиха мрежа не е шумен)
    assert D.detect_noisy(*build({**QUIET, "!cc000002": (100, 2)}), TH) == []


def test_stop_needs_last_5_minutes():
    f = D.detect_noisy(*build({**QUIET, "!dd000001": (60, 60)}), TH)   # 12/мин в последните 5 мин
    assert [(x.subject, x.details["level"]) for x in f] == [("!dd000001", "stop")]
    assert f[0].score > 100 and f[0].details["rate_5m"] >= 4


def test_dynamic_threshold_follows_the_network():
    # в оживена мрежа същият възел е обикновен: медианата е висока
    busy = {f"!ee0000{i:02x}": (180, 20) for i in range(10)}
    assert D.detect_noisy(*build({**busy, "!cc000001": (198, 2)}), TH) == []


def test_too_few_nodes_no_median():
    assert D.detect_noisy(*build({"!aa000001": (20, 2), "!cc000001": (300, 60)}), TH) == []


class Conn:
    def __init__(self, existing=None):
        self.existing, self.inserted, self.updated = existing, [], []

    async def fetchval(self, sql, *a):
        if sql.startswith("SELECT"):
            return self.existing
        self.inserted.append(a)
        return "f-new"

    async def execute(self, sql, *a):
        self.updated.append(a)


class Pool:
    def __init__(self, conn): self.conn = conn

    def acquire(self):
        pool = self

        class Ctx:
            async def __aenter__(self): return pool.conn
            async def __aexit__(self, *e): return False
        return Ctx()


class Policy:
    def __init__(self): self.n = 0
    async def reload(self): self.n += 1


def stop_finding():
    return D.detect_noisy(*build({**QUIET, "!dd000001": (60, 60)}), TH)


def test_noise_only_suggests_and_the_filter_stops_the_node_itself():
    """Решава човекът: анализът не създава филтри, а „Спри“ хваща възела, не гейта, който го чува."""
    from app import noise
    assert not hasattr(AnalyticsEngine, "_noisy_autostop")
    rows = [{"id": f"!{i:08x}", "n": 20} for i in range(9)] + [{"id": "!dd000001", "n": 400}, {"id": "!dd000002", "n": 900}, {"id": "!dd000003", "n": 800}]
    got = noise.rank("node", rows, {"!dd000003"})
    assert [x["id"] for x in got] == ["!dd000002", "!dd000001"] and got[0]["times"] == 45.0
    assert noise.rank("bridge", [{"id": "b", "n": 5000, "usual": 4000}], set()) == []           # обичайното си не е шум

    class P:
        async def fetchval(self, sql, *a):
            self.a = a
            return "f1"
    pool = P()
    assert asyncio.run(noise.make_filter(pool, "node", "!dd000001", "stop", "Шумният", "admin")) == "f1"
    assert json.loads(pool.a[3]) == {"from_nodes": [0xdd000001]} and pool.a[1] == "enforce" and pool.a[4] == "deny"
    asyncio.run(noise.make_filter(pool, "node", "!dd000001", "watch", "Шумният", "admin"))
    assert pool.a[1] == "dry_run"


def test_after_restart_rates_use_real_coverage():
    """След рестарт има само няколко минути данни: скоростите не се делят на 60 мин (иначе медианата
    излиза занижена и възел 2× над нормата получава авто-филтър)."""
    c = AnalyticsCollector()
    pid = 1
    for i in range(10):                     # 10 обикновени възела: по 6 пакета за 3 мин = 2/мин
        for k in range(6):
            c.observe(mesh(f"!aa0000{i:02x}", pid), "EU_868", "LongFast", None, now=T0 + k * 30); pid += 1
    for k in range(15):                     # 5/мин — само 2.5× над нормата
        c.observe(mesh("!dd000002", pid), "EU_868", "LongFast", None, now=T0 + k * 12); pid += 1
    now = T0 + 179
    assert D.detect_noisy(c.snapshot(3600, now), c.snapshot(300, now), TH) == []   # под 15 мин данни — мълчи
    snap = c.snapshot(3600, now)
    assert snap["span_s"] <= 240                # покритието е реалното, не 3600


def test_testnet_nodes_are_ignored():
    from app.testnet.catalog import ID_PREFIX
    loud = f"{ID_PREFIX}0099"
    f = D.detect_noisy(*build({**QUIET, loud: (60, 60)}), TH)
    assert f == []
