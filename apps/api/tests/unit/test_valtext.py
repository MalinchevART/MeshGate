from pydantic import BaseModel, Field, ValidationError

from app.valtext import validation_text


class M(BaseModel):
    max_failures: int = Field(ge=3, le=100)
    name: str = Field(min_length=1)
    destinations: list[int] = Field(min_length=1)


def _t(**k):
    try:
        M(**k)
    except ValidationError as exc:
        return validation_text(exc.errors())


def test_message_names_the_field_and_the_limit():
    assert _t(max_failures=1, name="a", destinations=[1]) == "невалидни данни: опити до заключване — трябва да е поне 3"
    assert _t(max_failures=5, name="", destinations=[]) == "невалидни данни: име — не може да е празно; изходи — трябва поне 1"
    assert _t(max_failures="а", name="a", destinations=[1]).endswith("трябва да е число")
    assert validation_text([]) == "невалидни данни"


def test_number_or_text_field_is_named_once():
    class U(BaseModel):
        portnum: int | str

    try:
        U(portnum={"a": 1})
    except ValidationError as exc:
        m = validation_text(exc.errors())
    assert "int —" not in m and "str —" not in m and m.count("— ") == 2
