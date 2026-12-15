#!/usr/bin/env python3
"""Tests for the shared, configurable model client.

The endpoint, key and model are configuration because GitHub Models — the
provider these scripts originally used — was retired on 2026-07-30. These cases
use a stubbed urlopen: no network, no provider account, no credit.
"""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import model_client  # noqa: E402

ENV_KEYS = ("TRANSLATE_BASE_URL", "TRANSLATE_API_KEY", "TRANSLATE_MODEL", "GITHUB_TOKEN", "GITHUB_MODELS_TOKEN")


class FakeResponse(io.BytesIO):
    def __init__(self, payload: bytes, status: int = 200) -> None:
        super().__init__(payload)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.saved = {key: os.environ.pop(key, None) for key in ENV_KEYS}

    def tearDown(self) -> None:
        for key, value in self.saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    def test_no_provider_configured_by_default(self):
        self.assertFalse(model_client.configured())

    def test_base_url_never_uses_repository_tokens(self):
        os.environ["TRANSLATE_BASE_URL"] = "https://api.example.com/v1"
        os.environ["GITHUB_TOKEN"] = "example"
        os.environ["GITHUB_MODELS_TOKEN"] = "example"
        self.assertFalse(model_client.configured())
        self.assertEqual(model_client.api_key(), "")
        self.assertEqual(model_client.endpoint(), "https://api.example.com/v1/chat/completions")

    def test_key_alone_has_no_default_destination(self):
        os.environ["TRANSLATE_API_KEY"] = "sk-test"
        self.assertFalse(model_client.configured())
        self.assertEqual(model_client.endpoint(), "")

    def test_github_token_written_into_the_key_variable_still_counts_as_unset(self):
        """The workflows must not pipe GITHUB_TOKEN into TRANSLATE_API_KEY.

        `${{ secrets.X || secrets.GITHUB_TOKEN }}` would make every run look
        configured and send requests to the retired endpoint again.
        """
        os.environ["TRANSLATE_API_KEY"] = ""
        os.environ["GITHUB_TOKEN"] = "gho_example"
        self.assertFalse(model_client.configured())

    def test_bare_github_token_is_not_a_provider(self):
        os.environ["GITHUB_TOKEN"] = "gho_example"
        self.assertFalse(model_client.configured())
        self.assertEqual(model_client.api_key(), "")

    def test_explicit_key_wins_over_github_token(self):
        os.environ["GITHUB_TOKEN"] = "gho_example"
        os.environ["TRANSLATE_API_KEY"] = "sk-test"
        self.assertEqual(model_client.api_key(), "sk-test")

    def test_endpoint_keeps_a_full_url(self):
        os.environ["TRANSLATE_BASE_URL"] = "https://api.example.com/v1/chat/completions"
        self.assertEqual(model_client.endpoint(), "https://api.example.com/v1/chat/completions")

    def test_model_defaults_and_overrides(self):
        self.assertEqual(model_client.model(), "gpt-4o-mini")
        os.environ["TRANSLATE_MODEL"] = "llama-3.3-70b"
        self.assertEqual(model_client.model(), "llama-3.3-70b")


class ChatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.saved = {key: os.environ.pop(key, None) for key in ENV_KEYS}
        os.environ["TRANSLATE_BASE_URL"] = "https://api.example.com/v1"
        os.environ["TRANSLATE_API_KEY"] = "sk-test"
        self.original = model_client.urllib.request.urlopen
        self.sent: list[dict] = []

    def tearDown(self) -> None:
        model_client.urllib.request.urlopen = self.original
        for key, value in self.saved.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value

    def stub(self, reply: str | None = None, body: bytes | None = None):
        payload = body if body is not None else json.dumps(
            {"choices": [{"message": {"content": reply}}]}
        ).encode("utf-8")

        def fake(request, *args, **kwargs):
            self.sent.append(json.loads(request.data.decode("utf-8")))
            return FakeResponse(payload)

        model_client.urllib.request.urlopen = fake

    def test_missing_provider_key_never_sends_a_request(self):
        self.stub("unexpected")
        os.environ["TRANSLATE_API_KEY"] = "  "
        os.environ["GITHUB_TOKEN"] = "example"
        with self.assertRaises(model_client.ModelUnavailable):
            model_client.chat([])
        self.assertEqual(self.sent, [])

    def test_reply_is_returned(self):
        self.stub("联合国儿童基金会实习生")
        self.assertEqual(model_client.chat([{"role": "user", "content": "hi"}]), "联合国儿童基金会实习生")
        self.assertEqual(self.sent[0]["model"], "gpt-4o-mini")

    def test_response_format_is_forwarded(self):
        self.stub("{}")
        model_client.chat([{"role": "user", "content": "hi"}], response_format={"type": "json_object"})
        self.assertEqual(self.sent[0]["response_format"], {"type": "json_object"})

    def test_non_json_body_is_reported(self):
        # The retired GitHub Models host answers like this for every request.
        self.stub(body=b"OK")
        with self.assertRaises(model_client.ModelUnavailable) as ctx:
            model_client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("non-JSON", str(ctx.exception))

    def test_http_error_body_is_reported(self):
        def fake(request, *args, **kwargs):
            raise urllib.error.HTTPError(
                "https://api.example.com/v1/chat/completions", 401, "Unauthorized",
                {"Content-Type": "application/json"}, None,
            )

        model_client.urllib.request.urlopen = fake
        with self.assertRaises(model_client.ModelUnavailable) as ctx:
            model_client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("HTTP 401", str(ctx.exception))

    def test_reply_without_a_choice_is_reported(self):
        self.stub(body=json.dumps({"error": "no choices"}).encode("utf-8"))
        with self.assertRaises(model_client.ModelUnavailable) as ctx:
            model_client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("without a choice", str(ctx.exception))


class WorkflowConfigTests(unittest.TestCase):
    """The workflows are where the provider is actually wired up."""

    def test_workflows_do_not_fall_back_to_github_token(self):
        for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if "TRANSLATE_API_KEY:" in line:
                    self.assertNotIn("GITHUB_TOKEN", line, f"{path.name} re-enables the retired endpoint")


if __name__ == "__main__":
    unittest.main()
