import datetime as dt
import json
import uuid
from decimal import Decimal

from fastapi.encoders import jsonable_encoder

from app import fastjson


def test_same_as_fastapi_encoder():
    u = uuid.uuid4()
    for v in ({"a": 1, "б": "текст", "l": [1, None, True]}, {"t": dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc), "u": u},
              {1: "x", None: "y"}, {u: 1}, {"s": (1, 2), "d": Decimal("1.5")}, [], None):
        assert json.loads(fastjson.dumps(v)) == json.loads(json.dumps(jsonable_encoder(v)))
