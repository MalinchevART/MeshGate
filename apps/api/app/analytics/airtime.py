"""Време в ефира (airtime) по формулата на Semtech (AN1200.13, SX127x) за LoRa
пакет. Ползва се за ОЦЕНКА на заетостта, когато няма телеметрия
(channel_utilization / air_util_tx) — оценката винаги се маркира „оценка".

    Tsym      = 2^SF / BW
    Tpreamble = (n_preamble + 4.25) · Tsym
    n_payload = 8 + max( ceil( (8·PL − 4·SF + 28 + 16·CRC − 20·IH) / (4·(SF − 2·DE)) ) · (CR + 4), 0 )
    ToA       = Tpreamble + n_payload · Tsym

PL = дължина на пакета в байтове, CRC=1, IH=0 (явен хедър), CR=1..4 (4/5..4/8),
DE=1 (low data rate optimize) когато Tsym > 16 ms. Meshtastic ползва 16 символа
преамбюл и 16-байтов хедър на MeshPacket пред шифрования payload."""
from __future__ import annotations

import math

MESH_HEADER_BYTES = 16
MESH_PREAMBLE = 16

# preset → (SF, BW Hz, CR 1..4)
PRESETS: dict[str, tuple[int, int, int]] = {
    "LONG_FAST": (11, 250_000, 1),
    "LONG_MODERATE": (11, 125_000, 4),
    "LONG_SLOW": (12, 125_000, 4),
    "VERY_LONG_SLOW": (12, 62_500, 4),
    "MEDIUM_SLOW": (10, 250_000, 1),
    "MEDIUM_FAST": (9, 250_000, 1),
    "SHORT_SLOW": (8, 250_000, 1),
    "SHORT_FAST": (7, 250_000, 1),
    "SHORT_TURBO": (7, 500_000, 1),
}
DEFAULT_PRESET = "LONG_FAST"

# име на канала → preset (Meshtastic именува каналите по preset-а: LongFast, ShortSlow …)
_CHANNEL_PRESET = {name.replace("_", "").lower(): name for name in PRESETS}


def preset_for_channel(channel: str | None) -> tuple[str, bool]:
    """→ (preset, познат). Непознат канал → LONG_FAST (маркира се като предположение)."""
    key = (channel or "").replace("_", "").replace("-", "").replace(" ", "").lower()
    if key in _CHANNEL_PRESET:
        return _CHANNEL_PRESET[key], True
    return DEFAULT_PRESET, False


def airtime_ms(payload_bytes: int, sf: int, bw_hz: int, cr: int = 1,
               preamble: int = 8, crc: bool = True, explicit_header: bool = True,
               low_dr_opt: bool | None = None) -> float:
    """Време в ефира в милисекунди (Semtech). cr: 1..4 за 4/5..4/8."""
    if not (6 <= sf <= 12) or bw_hz <= 0 or not (1 <= cr <= 4):
        raise ValueError("невалидни LoRa параметри")
    pl = max(int(payload_bytes), 0)
    tsym = (2 ** sf) / bw_hz * 1000.0
    de = (tsym > 16.0) if low_dr_opt is None else bool(low_dr_opt)
    ih = 0 if explicit_header else 1
    num = 8 * pl - 4 * sf + 28 + (16 if crc else 0) - 20 * ih
    den = 4 * (sf - (2 if de else 0))
    n_payload = 8 + max(math.ceil(num / den) * (cr + 4), 0)
    return (preamble + 4.25) * tsym + n_payload * tsym


def mesh_airtime_ms(inner_size: int | None, channel: str | None = None,
                    preset: str | None = None) -> float:
    """Оценка за един Meshtastic пакет с payload inner_size байта на канала
    (preset по името на канала; LONG_FAST ако е непознато)."""
    name = preset if preset in PRESETS else preset_for_channel(channel)[0]
    sf, bw, cr = PRESETS[name]
    return airtime_ms(MESH_HEADER_BYTES + max(int(inner_size or 0), 0), sf, bw, cr,
                      preamble=MESH_PREAMBLE)
