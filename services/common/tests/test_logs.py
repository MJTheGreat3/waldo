import json
import logging

import pytest

from waldo_common.logs import JsonFormatter, request_id, setup_logging


def record(msg="hello", **extra):
    rec = logging.makeLogRecord({"name": "t", "levelname": "INFO", "msg": msg})
    rec.__dict__.update(extra)
    return rec


def test_formats_one_json_object_per_line():
    entry = json.loads(JsonFormatter("svc").format(record()))
    assert entry["service"] == "svc"
    assert entry["level"] == "info"
    assert entry["msg"] == "hello"
    assert entry["request_id"] == "-"
    assert entry["ts"].endswith("+00:00")


def test_extra_fields_become_top_level_and_reserved_ones_do_not():
    entry = json.loads(JsonFormatter("svc").format(record(status=201, color_message="x")))
    assert entry["status"] == 201
    assert "color_message" not in entry
    assert "args" not in entry


def test_request_id_comes_from_context():
    token = request_id.set("rid-7")
    try:
        entry = json.loads(JsonFormatter("svc").format(record()))
    finally:
        request_id.reset(token)
    assert entry["request_id"] == "rid-7"


def test_exceptions_are_included():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        rec = record(exc_info=sys.exc_info())
    assert "ValueError: boom" in json.loads(JsonFormatter("svc").format(rec))["exc"]


@pytest.fixture
def restore_root():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_setup_logging_replaces_root_handlers(restore_root, capsys):
    setup_logging("svc", "debug")
    logging.getLogger("x").debug("hi", extra={"n": 1})
    entry = json.loads(capsys.readouterr().out.strip())
    assert entry["msg"] == "hi"
    assert entry["n"] == 1
    assert logging.getLogger("uvicorn.access").disabled
