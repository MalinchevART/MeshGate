"""Абонамент с проверка. Брокерът може да ОТКАЖЕ абонамент (SUBACK с код ≥ 128), без да прекъсне връзката —
напр. EMQX, който още зарежда правата си след рестарт на Docker. aiomqtt връща кода, но не хвърля: клиентът стои
„свързан“ и не получава нищо (22.12.2026: час и половина без нито един записан пакет). Затова всеки
абонамент минава оттук: отказ = изключение → обичайното повторно свързване с изчакване."""
from __future__ import annotations


class SubscribeRefused(RuntimeError):
    pass


def refused(codes) -> list[int]:
    """Кодовете на отказ от SUBACK (MQTT 3.1.1: 128; MQTT 5: 128–162)."""
    out = []
    for c in codes if isinstance(codes, (list, tuple)) else ():
        v = getattr(c, "value", c)
        if isinstance(v, int) and v >= 128:
            out.append(v)
    return out


async def subscribe(client, topic: str, qos: int = 0):
    codes = await (client.subscribe(topic, qos=qos) if qos else client.subscribe(topic))
    bad = refused(codes)
    if bad:
        raise SubscribeRefused(f"брокерът отказа абонамента за {topic} (код {bad[0]})")
    return codes
