"""Чисти разчетено съдържание, което PostgreSQL (text/jsonb) не приема.

Един нод с температура NaN или клиент с {"temperature": NaN} сваляше цялата транзакция: пакетът изчезваше
без ред в packets, без рутиране и без известия. Затова преди запис: NUL байтовете се махат, счупените
знаци (самотни сурогати) стават „?“, а NaN/Infinity — null."""
from __future__ import annotations

_INF = float("inf")


def clean_str(v: str) -> str:
    if "\x00" in v:
        v = v.replace("\x00", "")
    if not v.isascii():
        try:
            v.encode("utf-8")
        except UnicodeEncodeError:
            v = v.encode("utf-8", "replace").decode("utf-8")
    return v


def clean_json(obj) -> None:
    """На място: всички низове (и ключовете) и числата в речници и списъци."""
    if isinstance(obj, dict):
        items = list(obj.items())
    elif isinstance(obj, list):
        items = list(enumerate(obj))
    else:
        return
    for k, v in items:
        if isinstance(v, str):
            c = clean_str(v)
            if c is not v:
                obj[k] = v = c
        elif isinstance(v, float):
            if v != v or v in (_INF, -_INF):
                obj[k] = v = None
        else:
            clean_json(v)
        if isinstance(k, str):
            ck = clean_str(k)
            if ck != k:
                del obj[k]
                obj[ck] = v
