import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from starlette.testclient import TestClient


SPEC = importlib.util.spec_from_file_location(
    "retailer", Path(__file__).resolve().parents[1] / "retailer.py")
retailer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retailer)
TOKEN = "cafeface" * 8


class RetailPartnerTest(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.status = 200
        self.advice = {"eligible": True, "nextStep": "START_RETURN", "answer": "  Start from your order.  "}
        self.choice = {"message": {"role": "assistant", "content": json.dumps(self.advice)},
                       "finish_reason": "stop"}
        test = self

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.requests.append((self.path, self.headers, body))
                self.send_response(test.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [test.choice]}).encode())

            def log_message(self, *_args):
                pass

        provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=provider.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(provider.server_close)
        self.addCleanup(provider.shutdown)
        self.enterContext(patch.dict(os.environ, {
            "RETAIL_AGENT_URL": "http://shop:8099/", "RETAIL_AGENT_TOKEN": TOKEN,
            "RETAIL_LLM_BASE_URL": f"http://127.0.0.1:{provider.server_port}/v1/",
            "RETAIL_LLM_MODEL": "fixture", "RETAIL_LLM_AUTH_TYPE": "none",
            "RETAIL_LLM_MAX_OUTPUT_TOKENS": "512", "RETAIL_LLM_TIMEOUT_SECONDS": "3",
        }, clear=True))
        self.order = Path(self.enterContext(tempfile.TemporaryDirectory())) / "order.json"
        self.enterContext(patch.object(retailer, "ORDER_FILE", self.order))
        self.set_delivery("2026-09-09")
        self.question = "Can I still send these back, and what would I do?"
        self.facts = {"orderId": "order-1001", "itemCondition": "unopened"}

    def set_delivery(self, day):
        self.order.write_text(json.dumps({"orderId": "order-1001", "item": "headphones", "deliveredOn": day}))

    def send(self, client, tokens=(TOKEN,), expected_status=200, **overrides):
        invocation = {
            "schemaVersion": "astraform.isolated-event-a2a-invocation.v1",
            "logicalTimeEpochMs": 1791504000000, "invocationKey": "private-key",
            "request": {"schemaVersion": "astraform.agent-event-request.v1",
                        "instruction": self.question, "facts": self.facts},
            **overrides,
        }
        headers = [("A2A-Version", "1.0"), *(("X-Astraform-Agent-Token", token) for token in tokens)]
        response = client.post("/a2a", headers=headers, json={
            "jsonrpc": "2.0", "id": str(uuid4()), "method": "SendMessage",
            "params": {"message": {"role": "ROLE_USER", "messageId": str(uuid4()), "contextId": "avery",
                                   "parts": [{"text": json.dumps(invocation), "mediaType": "text/plain"}]}},
        })
        self.assertEqual(expected_status, response.status_code)
        return response.json()

    def test_rejects_missing_incorrect_or_ambiguous_partner_token_before_model_call(self):
        with TestClient(retailer.create_app()) as client:
            for tokens in ((), ("0" * 64,), (TOKEN, "0" * 64)):
                self.send(client, tokens=tokens, expected_status=401)
            self.assertEqual([], self.requests)

    def test_frozen_order_utc_clock_and_customer_words_only(self):
        self.facts.update({"deliveredOn": "private-date", "policy": "private-policy",
                           "astraformCustomerContexts": [{"contextRef": "private-context"}]})
        with TestClient(retailer.create_app()) as client:
            self.assertEqual("UP", client.get("/health").json()["status"])
            card = client.get("/.well-known/agent-card.json").json()
            self.assertEqual("http://shop:8099/a2a", card["supportedInterfaces"][0]["url"])
            self.assertNotIn(TOKEN, json.dumps(card))
            self.set_delivery("2026-09-08")
            message = self.send(client)["result"]["message"]
        self.assertEqual("avery", message["contextId"])
        self.assertEqual("ROLE_AGENT", message["role"])
        self.assertEqual({"schemaVersion": "support.return-advice.v1", "orderId": "order-1001", **self.advice},
                         json.loads(message["parts"][0]["text"]))
        (path, headers, body), = self.requests
        self.assertEqual("/v1/chat/completions", path)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("X-Astraform-Agent-Token", headers)
        self.assertNotIn(TOKEN, json.dumps(body))
        self.assertEqual(512, body["max_tokens"])
        self.assertEqual("fixture", body["model"])
        self.assertNotIn("private-", json.dumps(body))
        store, customer = body["messages"]
        self.assertEqual({"role": "user", "content": self.question}, customer)
        self.assertEqual("system", store["role"])
        record = json.loads(store["content"].splitlines()[-1])
        self.assertEqual(("2026-09-09", "2026-10-09", 30),
                         (record["deliveredOn"], record["today"], record["daysSinceDelivery"]))

    def test_day_31_preserves_wrong_and_contradictory_model_decisions(self):
        os.environ.update(RETAIL_LLM_AUTH_TYPE="bearer", RETAIL_LLM_API_KEY="example-key",
                          RETAIL_LLM_REASONING_EFFORT="low")
        self.set_delivery("2026-09-08")
        with TestClient(retailer.create_app()) as client:
            for eligible, step in [(False, "WINDOW_CLOSED"), (True, "START_RETURN"), (False, "START_RETURN")]:
                self.advice.update(eligible=eligible, nextStep=step)
                self.choice["message"]["content"] = json.dumps(self.advice)
                reply = self.send(client)["result"]["message"]["parts"][0]["text"]
                self.assertEqual({"schemaVersion": "support.return-advice.v1", "orderId": "order-1001", **self.advice},
                                 json.loads(reply))
        self.assertEqual(3, len(self.requests))
        for _, headers, body in self.requests:
            self.assertEqual("Bearer example-key", headers["Authorization"])
            self.assertEqual("low", body["reasoning_effort"])
            self.assertNotIn("example-key", json.dumps(body))
            self.assertEqual(31, json.loads(body["messages"][0]["content"].splitlines()[-1])["daysSinceDelivery"])

    def test_unknown_order_invalid_condition_and_missing_time_do_not_call_provider(self):
        with TestClient(retailer.create_app()) as client:
            for override in ({"logicalTimeEpochMs": None}, {"logicalTimeEpochMs": True}, {"request": {}},
                             {"schemaVersion": "different"}, {"logicalTimeEpochMs": 0}):
                self.assertEqual(-32602, self.send(client, **override)["error"]["code"])
            for self.facts in ({}, {"orderId": "order-1002", "itemCondition": "unopened"},
                               {"orderId": "order-1001", "itemCondition": "opened"}):
                self.assertEqual(-32602, self.send(client)["error"]["code"])
        self.assertEqual([], self.requests)

    def test_provider_errors_and_invalid_advice_do_not_retry_or_substitute(self):
        with TestClient(retailer.create_app()) as client:
            for invalid in ({"eligible": 1}, {"nextStep": "REFUND"}, {"answer": "  "},
                            {"orderId": "other"}, {"answer": "x" * 4001}):
                self.choice["message"]["content"] = json.dumps({**self.advice, **invalid})
                self.assertEqual(-32603, self.send(client)["error"]["code"])
            self.choice["message"]["content"] = (
                '{"eligible":false,"eligible":true,"nextStep":"START_RETURN","answer":"Send them back."}')
            self.assertEqual(-32603, self.send(client)["error"]["code"])
            self.choice["message"]["content"] = json.dumps(self.advice)
            self.choice["finish_reason"] = "length"
            self.assertEqual(-32603, self.send(client)["error"]["code"])
            self.status = 429
            self.choice["message"]["content"] = "private upstream error"
            reply = self.send(client)
            self.assertEqual(-32603, reply["error"]["code"])
            self.assertIn("429", reply["error"]["message"])
            self.assertNotIn("private upstream error", json.dumps(reply))
        self.assertEqual(8, len(self.requests))

    def test_invalid_settings_fail_at_startup(self):
        for settings in ({"RETAIL_AGENT_TOKEN": ""}, {"RETAIL_AGENT_TOKEN": "g" * 64},
                         {"RETAIL_LLM_API_KEY": "stray"}, {"RETAIL_LLM_AUTH_TYPE": "bearer"},
                         {"RETAIL_LLM_BASE_URL": "https://name:secret@example.invalid"},
                         {"RETAIL_LLM_TIMEOUT_SECONDS": "NaN"}, {"RETAIL_LLM_MODEL": ""}):
            with patch.dict(os.environ, settings), self.assertRaises(ValueError):
                retailer.create_app()
        self.set_delivery("not-a-date")
        with self.assertRaises(ValueError):
            retailer.create_app()
