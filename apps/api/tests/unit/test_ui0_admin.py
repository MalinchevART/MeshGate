"""UI0: матрица на правата, политика на пароли, предпочитания, retention ключове."""
import pytest

from app import permissions as P
from app.prefs import effective_prefs, sanitize_prefs
from app.security import check_password


def test_normalize_drops_unknown_and_always_adds_view():
    out = P.normalize_perms({"filters": ["configure"], "nope": ["view"], "bridges": ["bogus"], "map": [], "zones": 7, "nodes": 1, "packets": True})
    assert out == {"filters": ["view", "configure"], "zones": ["view", "operate", "configure", "admin"], "nodes": ["view", "operate"]}


@pytest.mark.parametrize("n,acts", [(0, []), (4, ["view"]), (5, ["view", "operate"]), (6, ["view", "configure"]),
                                    (7, ["view", "operate", "configure", "admin"])])
def test_levels_like_linux(n, acts):
    assert P.actions_of(n) == acts and P.level(acts) == n


def test_accounts_never_go_below_admin():
    """Оператор с всички права за настройка пак не създава акаунти — откъдето и да дойде правото."""
    full = {m: 7 for m in P.MODULES}
    assert "accounts" not in P.effective("operator", full, None) and "accounts" not in P.effective("operator", None, full)
    assert P.effective("operator", None, full)["bridges"] == P.actions_of(7)
    assert P.effective("admin", {}, {"map": 4}) == P.BUILTIN["admin"]      # на администратора правата не се режат
    assert P.effective("viewer", {"map": 4}, {}) == {}                      # собствени празни права са празни, не „като ролята“
    for path, method in (("/v1/users", "POST"), ("/v1/admin/users/x/rights", "PUT"), ("/v1/broker/credentials", "POST"), ("/v1/broker/credentials/suite", "POST"),
                         ("/v1/integration/tokens", "POST"), ("/v1/local-bridges", "POST"), ("/v1/local-bridges/x/account/password", "POST"),
                         ("/v1/integrations/clean-stream/credential", "POST"), ("/v1/automation/hooks", "POST")):
        assert P.path_perm(path, "admin", method) == ("accounts", "configure"), path


def test_who_can_touch_whom():
    from app import accounts as A
    L = ("viewer", "operator", "admin")
    assert [(a, t) for a in L for t in L if A.can_stop("1", a, "2", t)] == [("operator", "viewer"), ("admin", "viewer"), ("admin", "operator")]
    assert A.can_stop("1", "viewer", "1", "viewer")
    assert A.password_refusal("admin", "admin", 0) is None and A.password_refusal("admin", "admin", 1)
    assert A.password_refusal("admin", "operator", 3) is None and A.password_refusal("operator", "operator", 0)


def test_allows_basic():
    perms = P.normalize_perms({"filters": ["operate"]})
    assert P.allows(perms, "filters", "view")
    assert P.allows(perms, "filters", "operate")
    assert not P.allows(perms, "filters", "configure")
    assert not P.allows(perms, "bridges", "view")
    assert not P.allows(None, "filters", "view")


def test_builtin_matrix_matches_legacy_levels():
    admin, op, viewer = P.BUILTIN["admin"], P.BUILTIN["operator"], P.BUILTIN["viewer"]
    for m in P.MODULES:
        for a in P.ACTIONS:
            assert P.allows(admin, m, a)
    for m in P.MODULES:
        if m in ("admin", "accounts", "audit"):
            assert not P.allows(op, m, "view") and not P.allows(viewer, m, "view")
            continue
        assert P.allows(op, m, "operate") and not P.allows(op, m, "configure")
        assert not P.allows(viewer, m, "operate")
    assert set(viewer) == {"dashboard", "bridges", "gateways", "nodes", "packets", "map"}      # без настройките


def test_builtin_perms_are_already_normalized():
    for perms in P.BUILTIN.values():
        assert P.normalize_perms(perms) == perms


def test_perms_from_db_accepts_json_text():
    assert P.perms_from_db('{"map": ["view"]}') == {"map": ["view"]}
    assert P.perms_from_db("garbage") == {}


def test_password_policy():
    assert check_password("abcdefgh", None) == []
    assert check_password("abc", None) == ["min_length:8"]
    pol = {"min_length": 10, "require_upper": True, "require_digit": True, "require_symbol": True}
    assert set(check_password("abcdefghij", pol)) == {"require_upper", "require_digit", "require_symbol"}
    assert check_password("Abcdefgh1!", pol) == []


def test_prefs_sanitize():
    assert sanitize_prefs({"language": "en", "palette": "cold", "look": "classic", "start_page": "/map",
                           "notifications": {"critical": 1, "x": 1}}) == {
        "language": "en", "palette": "cold", "look": "classic", "start_page": "/map",
        "notifications": {"critical": True}}
    for bad in ({"language": "de"}, {"palette": "pink"}, {"look": "Bad Look"}, {"start_page": "http://x"},
                {"notifications": 3}):
        with pytest.raises(ValueError):
            sanitize_prefs(bad)


def test_effective_prefs_layers_defaults():
    e = effective_prefs({"language": "en", "palette": "warm"}, {"palette": "light"})
    assert e["language"] == "en" and e["palette"] == "light" and e["start_page"] == "/dashboard"


def test_retention_keys_cover_main_tables():
    from app.main import RETENTION_TABLES
    from app.routes.admin import RETENTION_KEYS
    for _t, _c, key, attr in RETENTION_TABLES:
        assert RETENTION_KEYS.get(key) == attr, key
    for key in ("packets_raw_days", "events_days", "packet_obs_days"):
        assert key in RETENTION_KEYS
