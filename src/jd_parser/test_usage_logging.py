"""Parser and generator log their token usage when given a slug -- the model
client is faked, no network or API cost."""

import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from src.generation.generator import generate_bullets
from src.jd_parser.parser import parse_jd

BANK_EXAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "bullet_bank.example.json")


def _response(text):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0),
    )


def test_parse_jd_logs_usage_with_slug():
    response = _response('{"company": "Acme"}')
    with patch("src.jd_parser.parser.Anthropic") as client, patch("src.jd_parser.parser.log_response_usage") as log:
        client.return_value.messages.create.return_value = response
        parse_jd("raw text", slug="acme_1")
    log.assert_called_once()
    assert log.call_args.args[:2] == ("acme_1", "parse") and log.call_args.args[3] is response


def test_generate_bullets_logs_usage_with_slug():
    response = _response('{"bullets": [], "uncovered_requirements": [], "requirement_coverage": []}')
    with patch("src.generation.generator.Anthropic") as client, patch("src.generation.generator.log_response_usage") as log:
        client.return_value.messages.create.return_value = response
        generate_bullets({"company": "Acme"}, bank_path=BANK_EXAMPLE, slug="acme_1")
    log.assert_called_once()
    assert log.call_args.args[:2] == ("acme_1", "generate") and log.call_args.args[3] is response
