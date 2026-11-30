import io
import json
import logging

from unified_ai.logging_config import configure_logging


def test_json_logs_include_extra_fields_and_exceptions() -> None:
    stream = io.StringIO()
    configure_logging("info", stream)
    log = logging.getLogger("unified_ai.gateway")
    log.info("request", extra={"status": 200, "key_id": "k"})
    try:
        int("x")
    except ValueError:
        log.exception("boom")
    first, second = (json.loads(line) for line in stream.getvalue().splitlines())
    assert (first["msg"], first["status"], first["key_id"]) == ("request", 200, "k")
    assert "ValueError" in second["exc"]
