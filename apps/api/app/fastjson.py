"""JSON отговорите без рекурсивния преобразувател на FastAPI. jsonable_encoder обхожда на Python всеки ключ на всеки
ред — при списък от 500 възела това са стотици ms в цикъла, в който се приемат и пакетите. Нашите маршрути връщат
готови речници, затова отиват направо в json.dumps (на C); непознат тип или ключ минава по стария път."""
from __future__ import annotations

import json
from typing import Any

import fastapi.routing as fr
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def dumps(content: Any) -> bytes:
    kw = dict(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    try:
        return json.dumps(content, default=jsonable_encoder, **kw).encode("utf-8")
    except TypeError:                       # ключ, който не е текст/число (UUID, дата …)
        return json.dumps(jsonable_encoder(content), **kw).encode("utf-8")


class FastJSON(JSONResponse):
    def render(self, content: Any) -> bytes:
        return dumps(content)


_orig = fr.serialize_response


async def _serialize(*, field=None, response_content: Any, **kw) -> Any:
    if field is None:
        return response_content             # FastJSON.render се грижи за типовете
    return await _orig(field=field, response_content=response_content, **kw)


def install() -> None:
    fr.serialize_response = _serialize
