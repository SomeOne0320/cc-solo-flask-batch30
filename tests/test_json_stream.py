"""Tests for :meth:`flask.json.provider.JSONProvider.stream`."""

from __future__ import annotations

import datetime
import decimal
import typing as t

import pytest

import flask
from flask.globals import app_ctx
from flask.json.provider import DefaultJSONProvider
from flask.json.provider import JSONProvider


class TestJSONStream:
    def test_stream_ndjson_body(self, app, client):
        records = [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]

        @app.route("/")
        def index():
            return app.json.stream(iter(records))

        rv = client.get("/")
        assert rv.status_code == 200
        assert rv.mimetype == "application/x-ndjson"
        lines = rv.data.decode().splitlines()
        assert [flask.json.loads(line) for line in lines] == records

    def test_stream_uses_provider_serialization(self, app, client):
        """Custom date and money (Decimal) formatting from the app's
        provider is applied to each streamed record."""

        class Money:
            def __init__(self, amount: decimal.Decimal, currency: str) -> None:
                self.amount = amount
                self.currency = currency

        class CustomProvider(DefaultJSONProvider):
            @staticmethod
            def default(o: t.Any) -> t.Any:
                if isinstance(o, Money):
                    return f"{o.currency} {o.amount:.2f}"

                return DefaultJSONProvider.default(o)

        app.json = CustomProvider(app)
        when = datetime.datetime(2021, 2, 1, 7, 15)
        amount = Money(decimal.Decimal("1234.5"), "USD")

        @app.route("/")
        def index():
            return app.json.stream(iter([{"when": when, "amount": amount}]))

        rv = client.get("/")
        (line,) = rv.data.decode().splitlines()
        assert flask.json.loads(line) == {
            "when": "Mon, 01 Feb 2021 07:15:00 GMT",
            "amount": "USD 1234.50",
        }

    def test_stream_compact_even_in_debug(self, app, client):
        app.debug = True

        @app.route("/")
        def index():
            return app.json.stream(iter([{"a": 1, "b": [2, 3]}]))

        rv = client.get("/")
        # Each record is a single compact line even though debug mode
        # makes the regular JSON response indented.
        assert rv.data == b'{"a":1,"b":[2,3]}\n'

    def test_stream_status_and_headers(self, app, client):
        @app.route("/")
        def index():
            return app.json.stream(
                iter([{"ok": True}]),
                status=202,
                headers={"X-Custom": "1", "X-Other": ("a", "b")},
            )

        rv = client.get("/")
        assert rv.status_code == 202
        assert rv.headers["X-Custom"] == "1"
        assert rv.headers.getlist("X-Other") == ["a", "b"]
        assert rv.mimetype == "application/x-ndjson"

    def test_stream_does_not_pull_when_building_response(self, app, req_ctx):
        pulled: list[int] = []

        def gen() -> t.Iterator[dict[str, int]]:
            for i in range(3):
                pulled.append(i)
                yield {"i": i}

        response = app.json.stream(gen())
        # The response and its headers exist without touching the
        # generator, so no records are pulled before the body is sent.
        assert pulled == []
        assert response.mimetype == "application/x-ndjson"
        response.close()
        assert pulled == []

    def test_stream_head_does_not_pull(self, app, client):
        pulled: list[int] = []

        def gen() -> t.Iterator[dict[str, int]]:
            for i in range(3):
                pulled.append(i)
                yield {"i": i}

        @app.route("/")
        def index():
            return app.json.stream(gen(), headers={"X-Custom": "1"})

        rv = client.head("/")
        assert rv.status_code == 200
        assert rv.data == b""
        assert rv.headers["X-Custom"] == "1"
        assert pulled == []
        rv.close()
        assert pulled == []

    def test_stream_pulls_on_demand_unbuffered(self, app, client):
        pulled: list[int] = []

        def gen() -> t.Iterator[dict[str, int]]:
            for i in range(4):
                pulled.append(i)
                yield {"i": i}

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/", buffered=False)
        # The WSGI test harness fetches the first chunk before returning,
        # so exactly one record has been pulled and buffered. The rest are
        # still waiting and are only pulled as the body is read.
        assert pulled == [0]
        body = rv.response
        assert next(body) == b'{"i":0}\n'
        assert pulled == [0]
        assert next(body) == b'{"i":1}\n'
        assert pulled == [0, 1]
        assert next(body) == b'{"i":2}\n'
        assert pulled == [0, 1, 2]
        # Closing without reading the rest does not generate more records.
        rv.close()
        assert pulled == [0, 1, 2]

    def test_stream_request_context_available(self, app, client):
        seen: list[t.Any] = []

        def gen() -> t.Iterator[dict[str, t.Any]]:
            for i in range(3):
                # The original request context is still available while
                # the body is generated, after the view has returned.
                seen.append((flask.request.path, flask.request.args["q"], i))
                yield {"i": i}

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/?q=hi", buffered=False)
        # Reading one record at a time keeps accessing the live context.
        iterator = rv.response
        next(iterator)
        next(iterator)
        assert seen == [("/", "hi", 0), ("/", "hi", 1)]
        rv.close()
        assert seen == [("/", "hi", 0), ("/", "hi", 1)]

    def test_stream_closes_generator_on_completion(self, app, client):
        closed = []

        def gen() -> t.Iterator[dict[str, int]]:
            try:
                yield {"i": 1}
                yield {"i": 2}
            finally:
                closed.append(True)

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/")
        assert rv.data == b'{"i":1}\n{"i":2}\n'
        assert closed == [True]

    def test_stream_closes_iterator_without_close_on_completion(self, app, client):
        released = []

        class Iterable:
            """An iterable without a ``close`` method; its iterator is a
            generator and must still be released at the end."""

            def __iter__(self) -> t.Iterator[dict[str, int]]:
                try:
                    yield {"i": 1}
                finally:
                    released.append(True)

        @app.route("/")
        def index():
            return app.json.stream(iter(Iterable()))

        rv = client.get("/")
        assert rv.data == b'{"i":1}\n'
        assert released == [True]

    def test_stream_closes_on_client_cancel(self, app, client):
        pulled: list[int] = []
        closed = []

        def gen() -> t.Iterator[dict[str, int]]:
            try:
                for i in range(10):
                    pulled.append(i)
                    yield {"i": i}
            finally:
                closed.append(True)

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/", buffered=False)
        assert pulled == [0]
        # Simulate the client disconnecting before consuming the body.
        rv.close()
        assert closed == [True]
        assert pulled == [0]

    def test_stream_releases_context_on_cancel(self, app, client):
        preserved: list[flask.AppContext] = []

        def gen() -> t.Iterator[dict[str, int]]:
            for i in range(5):
                preserved.append(app_ctx._get_current_object())
                yield {"i": i}

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/", buffered=False)
        stream_ctx = preserved[0]
        # While the stream is open its preserved context stays pushed.
        assert flask.has_app_context()
        assert app_ctx._get_current_object() is stream_ctx
        rv.close()
        # After closing, the context is popped. The autouse
        # ``leak_detector`` fixture fails if it remained pushed at teardown.
        assert not flask.has_app_context()

    def test_stream_encoding_error_propagates(self, app, client):
        closed = []

        def gen() -> t.Iterator[t.Any]:
            try:
                yield {"ok": 1}
                yield object()  # not JSON serializable
                yield {"never": True}
            finally:
                closed.append(True)

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/", buffered=False)
        with pytest.raises(TypeError):
            rv.get_data()
        # The generator was closed when the error escaped.
        assert closed == [True]

    def test_stream_no_partial_record_on_error(self, app, client):
        def gen() -> t.Iterator[t.Any]:
            yield {"ok": 1}
            yield object()  # fails to encode

        @app.route("/")
        def index():
            return app.json.stream(gen())

        rv = client.get("/", buffered=False)
        chunks: list[bytes] = []
        with pytest.raises(TypeError):
            for chunk in rv.response:
                chunks.append(chunk)
        # Only the first, fully encoded record was handed to the server.
        # The failing record never produced a partial line.
        assert chunks == [b'{"ok":1}\n']

    def test_stream_custom_provider_dumps(self, app, client):
        class CustomProvider(JSONProvider):
            def dumps(self, obj: t.Any, **kwargs: t.Any) -> str:
                # A deliberately non-standard encoding to prove the base
                # provider routes streaming through its own ``dumps``.
                return f"custom:{obj!r}"

            def loads(self, s: str | bytes, **kwargs: t.Any) -> t.Any:
                return s

        app.json = CustomProvider(app)

        @app.route("/")
        def index():
            return app.json.stream(iter([1, 2]))

        rv = client.get("/")
        assert rv.data == b"custom:1\ncustom:2\n"
        assert rv.mimetype == "application/x-ndjson"

    def test_stream_custom_mimetype(self, app, client):
        class CustomProvider(DefaultJSONProvider):
            stream_mimetype = "application/x-jsonlines"

        app.json = CustomProvider(app)

        @app.route("/")
        def index():
            return app.json.stream(iter([{"i": 1}]))

        rv = client.get("/")
        assert rv.mimetype == "application/x-jsonlines"

    def test_stream_empty_iterator(self, app, client):
        @app.route("/")
        def index():
            return app.json.stream(iter(()))

        rv = client.get("/")
        assert rv.status_code == 200
        assert rv.data == b""
        assert rv.mimetype == "application/x-ndjson"

    def test_stream_async_view(self):
        pytest.importorskip("asgiref")
        import asyncio

        app = flask.Flask(__name__)

        @app.route("/")
        async def index():
            await asyncio.sleep(0)

            def gen() -> t.Iterator[dict[str, t.Any]]:
                for i in range(3):
                    yield {"i": i, "path": flask.request.path}

            return app.json.stream(gen())

        rv = app.test_client().get("/")
        assert rv.status_code == 200
        assert [flask.json.loads(line) for line in rv.data.decode().splitlines()] == [
            {"i": 0, "path": "/"},
            {"i": 1, "path": "/"},
            {"i": 2, "path": "/"},
        ]
