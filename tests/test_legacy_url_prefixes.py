"""Tests for the ``legacy_url_prefixes`` option of
:meth:`flask.Flask.register_blueprint`.

The option registers internal ``308`` redirect rules under one or more old
prefixes for a single registration. The canonical routes, endpoints and
``url_for`` output are unaffected.
"""

from __future__ import annotations

import pytest
from werkzeug.routing import BaseConverter

import flask


@pytest.fixture
def order_blueprint():
    """An order plugin with GET/POST routes, converters and a nested
    payments blueprint. Records the business views that were called."""
    bp = flask.Blueprint("orders", __name__)
    calls: list[tuple] = []

    @bp.get("/<int:order_id>")
    def order_detail(order_id: int):
        calls.append(("detail", order_id, flask.request.method))
        return flask.jsonify({"id": order_id, "query": dict(flask.request.args)})

    @bp.post("/create")
    def create_order():
        calls.append(("create", flask.request.method, flask.request.form["name"]))
        return flask.jsonify({"created": flask.request.form["name"]}), 201

    @bp.route("/<path:remaining>")
    def order_path(remaining: str):
        return f"path:{remaining}"

    payments = flask.Blueprint("payments", __name__)

    @payments.get("/pay/<int:payment_id>")
    def payment_detail(payment_id: int):
        return flask.jsonify({"payment": payment_id})

    bp.register_blueprint(payments, url_prefix="/payments")

    return bp, calls


def test_legacy_get_redirects_and_preserves_args(app, client, order_blueprint):
    bp, calls = order_blueprint
    app.register_blueprint(
        bp, url_prefix="/api/v2/orders", legacy_url_prefixes="/api/v1/orders"
    )

    # Without following, the old entry returns a permanent redirect and the
    # business view is not executed.
    rv = client.get("/api/v1/orders/42?color=red")
    assert rv.status_code == 308
    assert rv.headers["Location"] == "/api/v2/orders/42?color=red"
    assert calls == []

    # Following the redirect reaches the canonical view with the resolved
    # path parameter and the original query string.
    rv = client.get("/api/v1/orders/42?color=red", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json() == {"id": 42, "query": {"color": "red"}}
    assert calls == [("detail", 42, "GET")]
    assert rv.history[0].status_code == 308
    assert rv.history[0].request.path == "/api/v1/orders/42"


@pytest.mark.parametrize(
    "legacy",
    ["/old/orders", ["/old/orders"], ("/old/orders",)],
)
def test_legacy_accepts_string_and_iterable(app, client, order_blueprint, legacy):
    bp, _ = order_blueprint
    app.register_blueprint(bp, url_prefix="/new/orders", legacy_url_prefixes=legacy)

    rv = client.get("/old/orders/7", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json()["id"] == 7


def test_legacy_multiple_prefixes(app, client, order_blueprint):
    bp, _ = order_blueprint
    app.register_blueprint(
        bp,
        url_prefix="/new/orders",
        legacy_url_prefixes=["/api/v1/orders", "/bookmark/orders"],
    )

    for old_prefix in ("/api/v1/orders", "/bookmark/orders"):
        rv = client.get(f"{old_prefix}/9?x=1", follow_redirects=True)
        assert rv.status_code == 200
        assert rv.get_json() == {"id": 9, "query": {"x": "1"}}


def test_legacy_post_keeps_method_and_body(app, client, order_blueprint):
    bp, calls = order_blueprint
    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    rv = client.post("/old/orders/create", data={"name": "acme"})
    assert rv.status_code == 308
    assert rv.headers["Location"] == "/new/orders/create"
    assert calls == []

    rv = client.post(
        "/old/orders/create?trace=42",
        data={"name": "acme"},
        follow_redirects=True,
    )
    assert rv.status_code == 201
    assert rv.get_json() == {"created": "acme"}
    # The 308 redirect is followed with the same POST method and body.
    assert [response.request.method for response in rv.history] == ["POST"]
    assert calls == [("create", "POST", "acme")]


def test_legacy_query_string_is_preserved_verbatim(app, client, order_blueprint):
    bp, _ = order_blueprint
    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    query = "q=hello%20world&tags=a%2Cb&empty="
    rv = client.get(f"/old/orders/1?{query}")
    assert rv.status_code == 308
    location = rv.headers["Location"]
    assert location == f"/new/orders/1?{query}"

    rv = client.get(f"/old/orders/1?{query}", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json()["query"] == {
        "q": "hello world",
        "tags": "a,b",
        "empty": "",
    }


def test_legacy_path_converters(app, client, order_blueprint):
    bp, _ = order_blueprint
    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    # The <int:> converter resolves and is rebuilt as an integer path.
    rv = client.get("/old/orders/123", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json()["id"] == 123

    # The <path:> converter captures segments containing slashes.
    rv = client.get("/old/orders/foo/bar/baz", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.data == b"path:foo/bar/baz"


def test_legacy_custom_converter(app, client):
    class UpperConverter(BaseConverter):
        regex = r"[A-Z0-9_]+"

    app.url_map.converters["upper"] = UpperConverter

    bp = flask.Blueprint("orders", __name__)

    @bp.get("/code/<upper:code>")
    def code(code: str):
        return flask.jsonify({"code": code})

    app.register_blueprint(
        bp, url_prefix="/v2/orders", legacy_url_prefixes=["/v1/orders"]
    )

    rv = client.get("/v1/orders/code/ABC_123?n=2", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json() == {"code": "ABC_123"}
    assert rv.history[0].headers["Location"] == "/v2/orders/code/ABC_123?n=2"


def test_legacy_nested_blueprint(app, client, order_blueprint):
    bp, _ = order_blueprint
    app.register_blueprint(
        bp, url_prefix="/api/v2/orders", legacy_url_prefixes=["/api/v1/orders"]
    )

    rv = client.get("/api/v1/orders/payments/pay/99?receipt=1", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json() == {"payment": 99}
    assert (
        rv.history[0].headers["Location"] == "/api/v2/orders/payments/pay/99?receipt=1"
    )


def test_legacy_prefix_on_nested_registration(app, client):
    parent = flask.Blueprint("parent", __name__)
    child = flask.Blueprint("child", __name__)

    @child.get("/thing/<int:thing_id>")
    def thing(thing_id: int):
        return flask.jsonify({"thing": thing_id})

    parent.register_blueprint(
        child, url_prefix="/child", legacy_url_prefixes=["/old-child"]
    )
    app.register_blueprint(parent, url_prefix="/new/parent")

    rv = client.get("/old-child/thing/5", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json() == {"thing": 5}
    assert rv.history[0].headers["Location"] == "/new/parent/child/thing/5"


def test_url_for_always_generates_canonical_addresses(app, order_blueprint):
    bp, _ = order_blueprint
    app.register_blueprint(
        bp,
        name="orders_v2",
        url_prefix="/api/v2/orders",
        legacy_url_prefixes=["/api/v1/orders"],
    )

    with app.test_request_context("/"):
        assert flask.url_for("orders_v2.order_detail", order_id=5) == "/api/v2/orders/5"
        assert flask.url_for("orders_v2.create_order") == "/api/v2/orders/create"
        assert (
            flask.url_for("orders_v2.payments.payment_detail", payment_id=3)
            == "/api/v2/orders/payments/pay/3"
        )


def test_same_blueprint_registered_twice_legacy_is_per_registration(
    app, client, order_blueprint
):
    bp, _ = order_blueprint

    # First registration: new prefix with a legacy entry.
    app.register_blueprint(
        bp,
        name="orders_v2",
        url_prefix="/v2/orders",
        legacy_url_prefixes=["/legacy/v2/orders"],
    )
    # Second registration of the same blueprint under another name: no
    # legacy prefixes, so its old-looking paths are not redirected.
    app.register_blueprint(bp, name="orders_v1", url_prefix="/v1/orders")

    rv = client.get("/legacy/v2/orders/3", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.get_json()["id"] == 3
    assert rv.history[0].headers["Location"] == "/v2/orders/3"

    assert client.get("/v2/orders/3").status_code == 200
    assert client.get("/v1/orders/3").status_code == 200

    # The second registration did not inherit the first's legacy prefix.
    assert client.get("/legacy/v1/orders/3").status_code == 404

    with app.test_request_context("/"):
        assert flask.url_for("orders_v2.order_detail", order_id=3) == "/v2/orders/3"
        assert flask.url_for("orders_v1.order_detail", order_id=3) == "/v1/orders/3"
        assert (
            flask.url_for("orders_v2.payments.payment_detail", payment_id=1)
            == "/v2/orders/payments/pay/1"
        )
        assert (
            flask.url_for("orders_v1.payments.payment_detail", payment_id=1)
            == "/v1/orders/payments/pay/1"
        )


def test_two_registrations_with_distinct_legacy_prefixes(app, client):
    bp = flask.Blueprint("plugin", __name__)

    @bp.get("/item/<int:item_id>")
    def item(item_id: int):
        return flask.jsonify({"item": item_id})

    app.register_blueprint(
        bp, name="a", url_prefix="/a", legacy_url_prefixes=["/old-a"]
    )
    app.register_blueprint(
        bp, name="b", url_prefix="/b", legacy_url_prefixes=["/old-b"]
    )

    rv = client.get("/old-a/item/1", follow_redirects=True)
    assert rv.status_code == 200 and rv.get_json() == {"item": 1}
    assert rv.history[0].headers["Location"] == "/a/item/1"

    rv = client.get("/old-b/item/2", follow_redirects=True)
    assert rv.status_code == 200 and rv.get_json() == {"item": 2}
    assert rv.history[0].headers["Location"] == "/b/item/2"


def test_same_blueprint_registered_on_two_apps(app):
    """The plugin is shipped once and mounted under a different name and
    migration prefix in each application; registrations stay isolated."""
    bp = flask.Blueprint("orders_plugin", __name__)

    @bp.get("/order/<int:order_id>")
    def order_detail(order_id: int):
        return flask.jsonify({"order": order_id})

    app_a = flask.Flask("app_a")
    app_a.register_blueprint(
        bp,
        name="shop_orders",
        url_prefix="/shop/v2/orders",
        legacy_url_prefixes=["/shop/v1/orders"],
    )

    app_b = flask.Flask("app_b")
    app_b.register_blueprint(
        bp,
        name="billing_orders",
        url_prefix="/billing/orders",
        legacy_url_prefixes=["/legacy/billing"],
    )

    client_a = app_a.test_client()
    client_b = app_b.test_client()

    rv = client_a.get("/shop/v1/orders/order/11", follow_redirects=True)
    assert rv.status_code == 200 and rv.get_json() == {"order": 11}
    assert rv.history[0].headers["Location"] == "/shop/v2/orders/order/11"

    rv = client_b.get("/legacy/billing/order/22", follow_redirects=True)
    assert rv.status_code == 200 and rv.get_json() == {"order": 22}
    assert rv.history[0].headers["Location"] == "/billing/orders/order/22"

    # Each app only knows its own legacy entry.
    assert client_a.get("/legacy/billing/order/22").status_code == 404
    assert client_b.get("/shop/v1/orders/order/11").status_code == 404

    with app_a.test_request_context("/"):
        assert (
            flask.url_for("shop_orders.order_detail", order_id=11)
            == "/shop/v2/orders/order/11"
        )
    with app_b.test_request_context("/"):
        assert (
            flask.url_for("billing_orders.order_detail", order_id=22)
            == "/billing/orders/order/22"
        )


def test_legacy_entry_does_not_run_business_view(app, client):
    bp = flask.Blueprint("orders", __name__)
    executed = []

    @bp.get("/<int:order_id>")
    def order_detail(order_id: int):
        executed.append(order_id)
        return "ok"

    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    rv = client.get("/old/orders/1")
    assert rv.status_code == 308
    assert executed == []

    rv = client.get("/old/orders/1", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.data == b"ok"
    assert executed == [1]


def test_legacy_preserves_supported_methods(app, client):
    bp = flask.Blueprint("orders", __name__)

    @bp.get("/<int:order_id>")
    def order_detail(order_id: int):
        return "ok"

    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    # DELETE is not supported by the GET-only route; the legacy rule reports
    # the same allowed methods as the canonical rule instead of redirecting.
    rv = client.delete("/old/orders/1")
    assert rv.status_code == 405
    allow = {method.strip() for method in rv.headers["Allow"].split(",")}
    assert {"GET", "HEAD", "OPTIONS"} <= allow

    # HEAD on a legacy entry redirects as well.
    rv = client.head("/old/orders/1")
    assert rv.status_code == 308
    assert rv.headers["Location"] == "/new/orders/1"


def test_legacy_prefix_coexists_with_unrelated_existing_route(app, client):
    @app.route("/old/orders")
    def old_root():
        return "old-root"

    bp = flask.Blueprint("orders", __name__)

    @bp.get("/<int:order_id>")
    def order_detail(order_id: int):
        return f"new-{order_id}"

    # The existing route lives at the prefix root; the legacy rules add
    # sub-paths. No exact pattern overlap, so both keep working.
    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes=["/old/orders"]
    )

    assert client.get("/old/orders").data == b"old-root"
    rv = client.get("/old/orders/5", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.data == b"new-5"


def test_conflict_with_existing_route_raises(app):
    @app.route("/old/orders/list")
    def old_list():
        return "old"

    bp = flask.Blueprint("orders", __name__)

    @bp.route("/list")
    def list_orders():
        return "new"

    with pytest.raises(ValueError, match="conflicts"):
        app.register_blueprint(
            bp, url_prefix="/new/orders", legacy_url_prefixes="/old/orders"
        )


def test_conflict_when_legacy_prefix_equals_canonical_prefix(app):
    bp = flask.Blueprint("orders", __name__)

    @bp.route("/list")
    def list_orders():
        return "new"

    with pytest.raises(ValueError, match="conflicts"):
        app.register_blueprint(bp, url_prefix="/same", legacy_url_prefixes="/same")


def test_conflict_between_two_registrations_raises(app):
    bp_a = flask.Blueprint("a", __name__)

    @bp_a.route("/x")
    def a_x():
        return "a"

    bp_b = flask.Blueprint("b", __name__)

    @bp_b.route("/x")
    def b_x():
        return "b"

    app.register_blueprint(
        bp_a, name="a", url_prefix="/a", legacy_url_prefixes="/shared"
    )

    with pytest.raises(ValueError, match="conflicts"):
        app.register_blueprint(
            bp_b, name="b", url_prefix="/b", legacy_url_prefixes="/shared"
        )


def test_invalid_legacy_prefix_values():
    bp = flask.Blueprint("orders", __name__)

    @bp.route("/x")
    def x():
        return "x"

    app = flask.Flask(__name__)
    with pytest.raises(TypeError, match="string"):
        app.register_blueprint(bp, legacy_url_prefixes=[123])

    app2 = flask.Flask(__name__)
    bp2 = flask.Blueprint("orders2", __name__)

    @bp2.route("/x")
    def x2():
        return "x"

    with pytest.raises(ValueError, match="absolute path"):
        app2.register_blueprint(bp2, legacy_url_prefixes="relative/prefix")


def test_empty_legacy_prefixes_disables_redirects(app, client):
    bp = flask.Blueprint("orders", __name__)

    @bp.route("/x")
    def x():
        return "x"

    app.register_blueprint(bp, url_prefix="/new", legacy_url_prefixes=[])

    assert client.get("/new/x").status_code == 200
    assert client.get("/x").status_code == 404
    assert client.get("/old/x").status_code == 404


def test_trailing_slash_on_legacy_prefix(app, client):
    bp = flask.Blueprint("orders", __name__)

    @bp.get("/<int:order_id>")
    def order_detail(order_id: int):
        return str(order_id)

    app.register_blueprint(
        bp, url_prefix="/new/orders", legacy_url_prefixes="/old/orders/"
    )

    rv = client.get("/old/orders/3", follow_redirects=True)
    assert rv.status_code == 200
    assert rv.data == b"3"
