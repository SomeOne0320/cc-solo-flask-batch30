import json
import os
import threading
import time
import tomllib
from collections.abc import Mapping

import pytest

import flask
from flask.globals import _cv_app
from flask.globals import _cv_config_overrides

# config keys used for the TestConfig
TEST_KEY = "foo"
SECRET_KEY = "config"


def common_object_test(app):
    assert app.secret_key == "config"
    assert app.config["TEST_KEY"] == "foo"
    assert "TestConfig" not in app.config


def test_config_from_pyfile():
    app = flask.Flask(__name__)
    app.config.from_pyfile(f"{__file__.rsplit('.', 1)[0]}.py")
    common_object_test(app)


def test_config_from_object():
    app = flask.Flask(__name__)
    app.config.from_object(__name__)
    common_object_test(app)


def test_config_from_file_json():
    app = flask.Flask(__name__)
    current_dir = os.path.dirname(os.path.abspath(__file__))
    app.config.from_file(os.path.join(current_dir, "static", "config.json"), json.load)
    common_object_test(app)


def test_config_from_file_toml():
    app = flask.Flask(__name__)
    current_dir = os.path.dirname(os.path.abspath(__file__))
    app.config.from_file(
        os.path.join(current_dir, "static", "config.toml"), tomllib.load, text=False
    )
    common_object_test(app)


def test_from_prefixed_env(monkeypatch):
    monkeypatch.setenv("FLASK_STRING", "value")
    monkeypatch.setenv("FLASK_BOOL", "true")
    monkeypatch.setenv("FLASK_INT", "1")
    monkeypatch.setenv("FLASK_FLOAT", "1.2")
    monkeypatch.setenv("FLASK_LIST", "[1, 2]")
    monkeypatch.setenv("FLASK_DICT", '{"k": "v"}')
    monkeypatch.setenv("NOT_FLASK_OTHER", "other")

    app = flask.Flask(__name__)
    app.config.from_prefixed_env()

    assert app.config["STRING"] == "value"
    assert app.config["BOOL"] is True
    assert app.config["INT"] == 1
    assert app.config["FLOAT"] == 1.2
    assert app.config["LIST"] == [1, 2]
    assert app.config["DICT"] == {"k": "v"}
    assert "OTHER" not in app.config


def test_from_prefixed_env_custom_prefix(monkeypatch):
    monkeypatch.setenv("FLASK_A", "a")
    monkeypatch.setenv("NOT_FLASK_A", "b")

    app = flask.Flask(__name__)
    app.config.from_prefixed_env("NOT_FLASK")

    assert app.config["A"] == "b"


def test_from_prefixed_env_nested(monkeypatch):
    monkeypatch.setenv("FLASK_EXIST__ok", "other")
    monkeypatch.setenv("FLASK_EXIST__inner__ik", "2")
    monkeypatch.setenv("FLASK_EXIST__new__more", '{"k": false}')
    monkeypatch.setenv("FLASK_NEW__K", "v")

    app = flask.Flask(__name__)
    app.config["EXIST"] = {"ok": "value", "flag": True, "inner": {"ik": 1}}
    app.config.from_prefixed_env()

    if os.name != "nt":
        assert app.config["EXIST"] == {
            "ok": "other",
            "flag": True,
            "inner": {"ik": 2},
            "new": {"more": {"k": False}},
        }
    else:
        # Windows env var keys are always uppercase.
        assert app.config["EXIST"] == {
            "ok": "value",
            "OK": "other",
            "flag": True,
            "inner": {"ik": 1},
            "INNER": {"IK": 2},
            "NEW": {"MORE": {"k": False}},
        }

    assert app.config["NEW"] == {"K": "v"}


def test_config_from_mapping():
    app = flask.Flask(__name__)
    app.config.from_mapping({"SECRET_KEY": "config", "TEST_KEY": "foo"})
    common_object_test(app)

    app = flask.Flask(__name__)
    app.config.from_mapping([("SECRET_KEY", "config"), ("TEST_KEY", "foo")])
    common_object_test(app)

    app = flask.Flask(__name__)
    app.config.from_mapping(SECRET_KEY="config", TEST_KEY="foo")
    common_object_test(app)

    app = flask.Flask(__name__)
    app.config.from_mapping(SECRET_KEY="config", TEST_KEY="foo", skip_key="skip")
    common_object_test(app)

    app = flask.Flask(__name__)
    with pytest.raises(TypeError):
        app.config.from_mapping({}, {})


def test_config_from_class():
    class Base:
        TEST_KEY = "foo"

    class Test(Base):
        SECRET_KEY = "config"

    app = flask.Flask(__name__)
    app.config.from_object(Test)
    common_object_test(app)


def test_config_from_envvar(monkeypatch):
    monkeypatch.setattr("os.environ", {})
    app = flask.Flask(__name__)

    with pytest.raises(RuntimeError) as e:
        app.config.from_envvar("FOO_SETTINGS")

    assert "'FOO_SETTINGS' is not set" in str(e.value)
    assert not app.config.from_envvar("FOO_SETTINGS", silent=True)

    monkeypatch.setattr(
        "os.environ", {"FOO_SETTINGS": f"{__file__.rsplit('.', 1)[0]}.py"}
    )
    assert app.config.from_envvar("FOO_SETTINGS")
    common_object_test(app)


def test_config_from_envvar_missing(monkeypatch):
    monkeypatch.setattr("os.environ", {"FOO_SETTINGS": "missing.cfg"})
    app = flask.Flask(__name__)
    with pytest.raises(IOError) as e:
        app.config.from_envvar("FOO_SETTINGS")
    msg = str(e.value)
    assert msg.startswith(
        "[Errno 2] Unable to load configuration file (No such file or directory):"
    )
    assert msg.endswith("missing.cfg'")
    assert not app.config.from_envvar("FOO_SETTINGS", silent=True)


def test_config_missing():
    app = flask.Flask(__name__)
    with pytest.raises(IOError) as e:
        app.config.from_pyfile("missing.cfg")
    msg = str(e.value)
    assert msg.startswith(
        "[Errno 2] Unable to load configuration file (No such file or directory):"
    )
    assert msg.endswith("missing.cfg'")
    assert not app.config.from_pyfile("missing.cfg", silent=True)


def test_config_missing_file():
    app = flask.Flask(__name__)
    with pytest.raises(IOError) as e:
        app.config.from_file("missing.json", load=json.load)
    msg = str(e.value)
    assert msg.startswith(
        "[Errno 2] Unable to load configuration file (No such file or directory):"
    )
    assert msg.endswith("missing.json'")
    assert not app.config.from_file("missing.json", load=json.load, silent=True)


def test_custom_config_class():
    class Config(flask.Config):
        pass

    class Flask(flask.Flask):
        config_class = Config

    app = Flask(__name__)
    assert isinstance(app.config, Config)
    app.config.from_object(__name__)
    common_object_test(app)


def test_session_lifetime():
    app = flask.Flask(__name__)
    app.config["PERMANENT_SESSION_LIFETIME"] = 42
    assert app.permanent_session_lifetime.seconds == 42


def test_get_namespace():
    app = flask.Flask(__name__)
    app.config["FOO_OPTION_1"] = "foo option 1"
    app.config["FOO_OPTION_2"] = "foo option 2"
    app.config["BAR_STUFF_1"] = "bar stuff 1"
    app.config["BAR_STUFF_2"] = "bar stuff 2"
    foo_options = app.config.get_namespace("FOO_")
    assert 2 == len(foo_options)
    assert "foo option 1" == foo_options["option_1"]
    assert "foo option 2" == foo_options["option_2"]
    bar_options = app.config.get_namespace("BAR_", lowercase=False)
    assert 2 == len(bar_options)
    assert "bar stuff 1" == bar_options["STUFF_1"]
    assert "bar stuff 2" == bar_options["STUFF_2"]
    foo_options = app.config.get_namespace("FOO_", trim_namespace=False)
    assert 2 == len(foo_options)
    assert "foo option 1" == foo_options["foo_option_1"]
    assert "foo option 2" == foo_options["foo_option_2"]
    bar_options = app.config.get_namespace(
        "BAR_", lowercase=False, trim_namespace=False
    )
    assert 2 == len(bar_options)
    assert "bar stuff 1" == bar_options["BAR_STUFF_1"]
    assert "bar stuff 2" == bar_options["BAR_STUFF_2"]


@pytest.mark.parametrize("encoding", ["utf-8", "iso-8859-15", "latin-1"])
def test_from_pyfile_weird_encoding(tmp_path, encoding):
    f = tmp_path / "my_config.py"
    f.write_text(f'# -*- coding: {encoding} -*-\nTEST_VALUE = "föö"\n', encoding)
    app = flask.Flask(__name__)
    app.config.from_pyfile(os.fspath(f))
    value = app.config["TEST_VALUE"]
    assert value == "föö"


class TestConfigOverride:
    def test_override_subscript_get_and_iteration(self, app):
        app.config.update(BASE="base", SHARED="old", OTHER="keep")
        base_count = len(app.config)

        with app.app_context():
            with app.config.override({"SHARED": "new", "ONLY_IN_OVERRIDE": "x"}):
                # Subscripts see overridden and new keys.
                assert app.config["SHARED"] == "new"
                assert app.config["ONLY_IN_OVERRIDE"] == "x"
                # Uncovered keys still come from the application config.
                assert app.config["BASE"] == "base"
                assert app.config.get("OTHER") == "keep"
                assert app.config.get("MISSING", "default") == "default"
                # Membership and the full mapping interface use the merge.
                assert "ONLY_IN_OVERRIDE" in app.config
                assert "SHARED" in app.config
                assert dict(app.config)["SHARED"] == "new"
                assert dict(app.config)["BASE"] == "base"
                assert app.config.copy()["SHARED"] == "new"
                assert ("SHARED", "new") in app.config.items()
                assert "new" in app.config.values()
                assert len(app.config) == base_count + 1
                assert len(app.config) == len(set(app.config))

            # Everything is restored when the block exits.
            assert app.config["SHARED"] == "old"
            assert "ONLY_IN_OVERRIDE" not in app.config
            assert len(app.config) == base_count

    def test_override_applies_to_get_namespace(self, app):
        app.config.update(FOO_OPTION_1="base1", FOO_OPTION_2="base2")

        with app.app_context():
            with app.config.override({"FOO_OPTION_1": "preview1", "FOO_EXTRA": "x"}):
                assert app.config.get_namespace("FOO_") == {
                    "option_1": "preview1",
                    "option_2": "base2",
                    "extra": "x",
                }

            assert app.config.get_namespace("FOO_") == {
                "option_1": "base1",
                "option_2": "base2",
            }

    def test_override_does_not_modify_base_config(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "temp"}):
                assert app.config["KEY"] == "temp"

            assert dict.__getitem__(app.config, "KEY") == "base"

        assert app.config["KEY"] == "base"

    def test_nested_override_restores_outer_layer(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "outer"}):
                assert app.config["KEY"] == "outer"

                with app.config.override({"KEY": "inner"}):
                    assert app.config["KEY"] == "inner"

                assert app.config["KEY"] == "outer"

            assert app.config["KEY"] == "base"

    def test_override_restored_after_exception(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with pytest.raises(RuntimeError):
                with app.config.override({"KEY": "temp"}):
                    assert app.config["KEY"] == "temp"
                    raise RuntimeError("boom")

            assert app.config["KEY"] == "base"

    def test_override_accepts_mapping_types(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "dict"}):
                assert app.config["KEY"] == "dict"

            class CustomMapping(Mapping):
                def __getitem__(self, key):
                    return "mapping"

                def __iter__(self):
                    return iter(["KEY"])

                def __len__(self):
                    return 1

            with app.config.override(CustomMapping()):
                assert app.config["KEY"] == "mapping"

            assert app.config["KEY"] == "base"

    def test_override_requires_app_context(self, app):
        with pytest.raises(RuntimeError):
            with app.config.override({"KEY": "temp"}):
                pass

    def test_overlapping_app_contexts_are_independent(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "outer"}):
                with app.app_context():
                    # The inner context starts with its own empty slot.
                    assert app.config["KEY"] == "base"

                    with app.config.override({"KEY": "inner"}):
                        assert app.config["KEY"] == "inner"

                    assert app.config["KEY"] == "base"

                # The outer override is untouched.
                assert app.config["KEY"] == "outer"

            assert app.config["KEY"] == "base"

    def test_independent_apps_do_not_interfere(self):
        app1 = flask.Flask(__name__)
        app2 = flask.Flask(__name__)
        app1.config["KEY"] = "one"
        app2.config["KEY"] = "two"

        with app1.app_context():
            with app1.config.override({"KEY": "temp-one"}):
                with app2.app_context():
                    assert flask.current_app.config["KEY"] == "two"

                    with app2.config.override({"KEY": "temp-two"}):
                        assert flask.current_app.config["KEY"] == "temp-two"
                        # The outer app's overrides remain reachable.
                        assert app1.config["KEY"] == "temp-one"

                    assert flask.current_app.config["KEY"] == "two"

                assert app1.config["KEY"] == "temp-one"

        assert app1.config["KEY"] == "one"
        assert app2.config["KEY"] == "two"

    def test_overrides_do_not_leak_between_contexts(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "temp"}):
                assert app.config["KEY"] == "temp"

        with app.app_context():
            assert app.config["KEY"] == "base"

    def test_writes_and_loaders_target_base_config(self, app):
        app.config["KEY"] = "base"

        with app.app_context():
            with app.config.override({"KEY": "shadow"}):
                app.config["KEY"] = "written"
                app.config.from_mapping({"LOADED": "yes"})
                # The override keeps shadowing while active.
                assert app.config["KEY"] == "shadow"

            assert app.config["KEY"] == "written"
            assert app.config["LOADED"] == "yes"

    def test_config_attribute_sees_override(self, app):
        app.secret_key = "base"

        with app.app_context():
            with app.config.override({"SECRET_KEY": "temp"}):
                assert app.secret_key == "temp"

            assert app.secret_key == "base"

    def test_override_in_request(self, app, client):
        app.config["FEATURE"] = "off"

        @app.route("/preview")
        def preview():
            with flask.current_app.config.override({"FEATURE": "on"}):
                return flask.current_app.config["FEATURE"]

        @app.route("/normal")
        def normal():
            return flask.current_app.config["FEATURE"]

        assert client.get("/preview").data == b"on"
        assert client.get("/normal").data == b"off"
        # A later request must not see the earlier request's override.
        assert client.get("/normal").data == b"off"

    def test_overlapping_request_contexts(self, app):
        app.config["FEATURE"] = "base"

        with app.test_request_context():
            with flask.current_app.config.override({"FEATURE": "outer"}):
                with app.test_request_context():
                    assert flask.current_app.config["FEATURE"] == "base"

                    with flask.current_app.config.override({"FEATURE": "inner"}):
                        assert flask.current_app.config["FEATURE"] == "inner"

                    assert flask.current_app.config["FEATURE"] == "base"

                assert flask.current_app.config["FEATURE"] == "outer"

            assert flask.current_app.config["FEATURE"] == "base"

    def test_concurrent_requests_are_isolated(self, app):
        app.config["FEATURE"] = "base"
        errors = []

        def worker(use_override):
            try:
                with app.test_request_context():
                    if use_override:
                        with flask.current_app.config.override({"FEATURE": "thread"}):
                            for _ in range(50):
                                assert flask.current_app.config["FEATURE"] == "thread"
                                time.sleep(0.001)
                    else:
                        for _ in range(50):
                            assert flask.current_app.config["FEATURE"] == "base"
                            time.sleep(0.001)
            except Exception as e:  # pragma: no cover - failure reporting
                errors.append(e)

        threads = [
            threading.Thread(target=worker, args=(True,)),
            threading.Thread(target=worker, args=(False,)),
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join()

        assert not errors

    def test_streaming_generator_keeps_override(self, app, client):
        app.config.update(PRICE_SWITCH="base", UNIT="kg")

        @app.route("/stream")
        def stream():
            @flask.stream_with_context
            def generate():
                with flask.current_app.config.override(
                    {"PRICE_SWITCH": "preview", "UNIT": "pc"}
                ):
                    for _ in range(3):
                        yield (
                            f"{flask.current_app.config['PRICE_SWITCH']}"
                            f"/{flask.current_app.config['UNIT']}\n"
                        )

            return flask.Response(generate())

        response = client.get("/stream")
        assert response.data == b"preview/pc\n" * 3

        # The override and preserved context are released after iteration.
        assert not _cv_config_overrides.get(None)
        assert _cv_app.get(None) is None

    def test_streaming_early_close_releases_override(self, app, client):
        app.config["PRICE_SWITCH"] = "base"

        @app.route("/stream")
        def stream():
            def generate():
                with flask.current_app.config.override({"PRICE_SWITCH": "preview"}):
                    yield "first"
                    yield "second"

            return flask.Response(flask.stream_with_context(generate()))

        response = client.get("/stream")
        iterator = response.response
        assert next(iterator) == b"first"
        iterator.close()

        assert not _cv_config_overrides.get(None)

        with app.test_request_context():
            assert flask.current_app.config["PRICE_SWITCH"] == "base"
