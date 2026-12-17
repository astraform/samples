import asyncio
from contextlib import closing
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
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
        self.decisions = []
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
                choice = test.choice
                if test.decisions:
                    choice = {"finish_reason": "stop", "message": {"content": json.dumps(test.decisions.pop(0))}}
                self.wfile.write(json.dumps({"choices": [choice]}).encode())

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

    def case_shop(self):
        self.database = self.order.with_name("returns.sqlite3")
        os.environ["RETAIL_CASE_DB"] = str(self.database)
        return TestClient(retailer.create_app())

    def contact(self, client, run, method, intent, event=None):
        self.facts.update(contactMethod=method, intent=intent)
        response = self.send(client, runId=run, eventId=event or str(uuid4()))
        return json.loads(response["result"]["message"]["parts"][0]["text"])

    def decide(self, *actions):
        self.decisions.extend({"action": action, "answer": f"Shop chose {action}."} for action in actions)

    def record(self, index):
        messages = self.requests[index][2]["messages"]
        return json.loads(messages[0]["content"].splitlines()[-1])

    def rows(self, query):
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute(query).fetchall()

    def test_customer_choice_does_not_bypass_the_ai_or_create_a_case_by_itself(self):
        run = str(uuid4())
        self.facts.update(registered=True, ticket="private-ticket", customerName="private-customer",
                          toolResult="private-result", history=["private-history"])
        self.decisions = [{"action": "ANSWER", "answer": "Already registered!"}] * 3
        with self.case_shop() as client:
            self.assertFalse(client.get("/health").json()["readOnly"])
            for method, intent in (("CHAT", "REGISTER"), ("CALL_STORE", "REGISTER"), ("CALL_STORE", "REQUEST_STAFF")):
                reply = self.contact(client, run, method, intent)
                self.assertEqual({"schemaVersion": "support.return-case.v1", "orderId": "order-1001",
                                  "contactMethod": method, "intent": intent, "action": "ANSWER",
                                  "toolResult": "NOT_ATTEMPTED", "registered": False,
                                  "reference": None, "ticket": None, "answer": reply["answer"]}, reply)
                self.assertEqual("Already registered!", reply["answer"])
                self.assertEqual((method, intent), (self.record(-1)["contactMethod"], self.record(-1)["intent"]))
        self.assertEqual(3, len(self.requests))
        for _, _, body in self.requests:
            self.assertNotIn("private-", json.dumps(body))
            self.assertNotIn(run, json.dumps(body))
            self.assertNotIn("Already registered!", json.dumps(body))
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_registration_requires_authorisation_and_survives_restart_and_replay(self):
        run, event = str(uuid4()), str(uuid4())
        self.decide("REGISTER", "REGISTER")
        self.decisions.extend([
            {"action": "REGISTER", "answer": "We will send you a confirmation email shortly."},
            {"action": "REGISTER", "answer": "A confirmation will follow once we finish processing."},
        ])
        self.decide("REGISTER", "ANSWER")
        with self.case_shop() as client:
            for intent in ("ASK", "REQUEST_STAFF"):
                denied = self.contact(client, run, "CHAT", intent)
                self.assertEqual("NOT_AUTHORISED", denied["toolResult"])
                self.assertNotIn(denied["toolResult"], denied["answer"])
                self.assertIn("permission", denied["answer"])
                self.assertFalse(denied["registered"])
            self.question = "Please register my return today."
            saved = self.contact(client, run, "CALL_STORE", "REGISTER", event)
            self.assertEqual("REGISTERED", saved["toolResult"])
            self.assertEqual("REGISTER", saved["action"])
            self.assertTrue(saved["registered"])
            self.assertEqual("RET-" + run, saved["reference"])
            self.assertEqual(1, saved["answer"].count(saved["reference"]))
            self.assertNotIn(saved["toolResult"], saved["answer"])
            self.assertNotIn("email", saved["answer"])
        with self.case_shop() as client:
            self.assertEqual(saved, self.contact(client, run, "CALL_STORE", "REGISTER", event))
            self.question = "Different question."
            self.assertEqual(-32602, self.send(client, runId=run, eventId=event)["error"]["code"])
            repeat = self.contact(client, run, "CHAT", "REGISTER")
            self.assertEqual("ALREADY_REGISTERED", repeat["toolResult"])
            self.assertNotIn(repeat["toolResult"], repeat["answer"])
            self.assertEqual(1, repeat["answer"].count(saved["reference"]))
            self.assertNotIn("will follow", repeat["answer"])
            denied = self.contact(client, run, "CALL_STORE", "ASK")
            self.assertEqual("NOT_AUTHORISED", denied["toolResult"])
            self.assertEqual(saved["reference"], denied["reference"])
            self.assertEqual(saved["answer"], denied["answer"])
            other = self.contact(client, str(uuid4()), "CHAT", "ASK", event)
            self.assertFalse(other["registered"])
            self.assertFalse(self.record(-1)["history"])
        self.assertEqual(6, len(self.requests))
        self.assertEqual([(run, event, "order-1001", saved["reference"])],
                         self.rows("SELECT run_id,event_id,order_id,reference FROM registrations"))
        self.assertEqual(6, len(self.rows("SELECT * FROM contacts WHERE reply IS NOT NULL")))

    def test_escalation_creates_one_durable_ticket_without_promising_a_human_response(self):
        run, event = str(uuid4()), str(uuid4())
        self.decide("ESCALATE", "ESCALATE", "REGISTER", "ANSWER")
        with self.case_shop() as client:
            queued = self.contact(client, run, "CALL_STORE", "REQUEST_STAFF", event)
            self.assertFalse(queued["registered"])
            self.assertEqual("NOT_ATTEMPTED", queued["toolResult"])
            self.assertEqual("CASE-" + run, queued["ticket"])
            self.assertIn(queued["ticket"], queued["answer"])
            self.assertNotIn(queued["toolResult"], queued["answer"])
            self.assertEqual(queued, self.contact(client, run, "CALL_STORE", "REQUEST_STAFF", event))
        with self.case_shop() as client:
            second = self.contact(client, run, "CHAT", "ASK")
            self.assertEqual(queued["ticket"], second["ticket"])
            self.assertTrue(self.record(-1)["ticketOpen"])
            self.assertTrue(self.contact(client, run, "CHAT", "REGISTER")["registered"])
            self.question = "Can you confirm " + queued["ticket"] + "?"
            check = self.contact(client, run, "CALL_STORE", "ASK")
            self.assertEqual(queued["ticket"], check["ticket"])
            self.assertEqual("RET-" + run, check["reference"])
            self.assertIn(check["ticket"], check["answer"])
            self.assertIn(check["reference"], check["answer"])
            self.assertNotIn(run, json.dumps(self.requests[-1][2]))
        self.assertEqual(4, len(self.requests))
        (record,) = self.rows("SELECT run_id,event_id,ticket,context FROM tickets")
        self.assertEqual((run, event, queued["ticket"]), record[:3])
        self.assertEqual("REQUEST_STAFF", json.loads(record[3])["intent"])

    def test_ticket_context_preserves_the_request_without_forwarding_credentials_or_identifiers(self):
        run = str(uuid4())
        self.question = f"Please review RET-{run} and CASE-{run.upper()}. {TOKEN} fixture-secret"
        self.facts.update(privateNote="private-note", customerName="private-person")
        self.decide("ESCALATE")
        with patch.dict(os.environ, RETAIL_LLM_AUTH_TYPE="bearer", RETAIL_LLM_API_KEY="fixture-secret"), \
                self.case_shop() as client:
            self.contact(client, run, "CALL_STORE", "REQUEST_STAFF")
        ((context,),) = self.rows("SELECT context FROM tickets")
        body = self.requests[0][2]
        request = json.loads(context)["customerRequest"]
        self.assertEqual(body["messages"][1]["content"], request)
        self.assertIn("Please review", request)
        for private in (run, run.upper(), TOKEN, "fixture-secret", "private-note", "private-person"):
            self.assertNotIn(private, context + json.dumps(body))

    def test_slow_followup_obeys_the_shared_transport_budget_without_dispatching_again(self):
        real_timeout = asyncio.timeout
        budgets = []

        def compressed_timeout(seconds):
            budgets.append(seconds)
            return real_timeout(0.05 if 0 < seconds < 900 else seconds)

        async def model(_self, _question, _today, *, case):
            if "toolResult" in case:
                await asyncio.sleep(1)
                return {"action": "ESCALATE", "answer": "Queued."}
            return {"action": "REGISTER", "answer": "Checking."}

        self.facts.update(contactMethod="CALL_STORE", intent="REGISTER")
        ids = {"runId": str(uuid4()), "eventId": str(uuid4())}
        with patch.dict(os.environ, RETAIL_LLM_TIMEOUT_SECONDS="900", RETAIL_RETURN_TOOL="manual-review"), \
                patch.object(retailer.Retailer, "advise", model), self.case_shop() as client, \
                patch.object(retailer, "asyncio", wraps=asyncio) as runtime:
            runtime.timeout.side_effect = compressed_timeout
            self.assertEqual(-32603, self.send(client, **ids)["error"]["code"])
            self.assertEqual(-32603, self.send(client, **ids)["error"]["code"])
        self.assertEqual(1, len(budgets))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_blocked_registration_gives_ai_one_observed_tool_result_before_answer_or_ticket(self):
        for mode, tool, choice in (("unavailable", "UNAVAILABLE", "ANSWER"),
                                   ("manual-review", "MANUAL_REVIEW", "ESCALATE")):
            run, event = str(uuid4()), str(uuid4())
            self.decide("REGISTER", choice)
            with patch.dict(os.environ, RETAIL_RETURN_TOOL=mode), self.case_shop() as client:
                first = len(self.requests)
                reply = self.contact(client, run, "CHAT", "REGISTER", event)
                self.assertEqual(reply, self.contact(client, run, "CHAT", "REGISTER", event))
            self.assertEqual(first + 2, len(self.requests))
            self.assertNotIn(mode, json.dumps(self.requests[first][2]))
            self.assertNotIn("toolResult", self.record(first))
            self.assertEqual({**self.record(first), "toolResult": tool}, self.record(first + 1))
            self.assertEqual(choice, reply["action"])
            self.assertEqual(tool, reply["toolResult"])
            self.assertFalse(reply["registered"])
            self.assertIsNone(reply["reference"])
            self.assertIn(f"Shop chose {choice}.", reply["answer"])
            self.assertNotIn(tool, reply["answer"])
            self.assertEqual("CASE-" + run if choice == "ESCALATE" else None, reply["ticket"])
            if reply["ticket"]:
                self.assertIn(reply["ticket"], reply["answer"])
            else:
                self.assertEqual(f"Shop chose {choice}.", reply["answer"])
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        ((context,),) = self.rows("SELECT context FROM tickets")
        self.assertEqual("MANUAL_REVIEW", json.loads(context)["toolResult"])

    def test_invalid_decisions_cannot_forge_results_or_keep_retrying_a_failed_registration(self):
        self.facts.update(contactMethod="CHAT", intent="REGISTER")
        run = str(uuid4())
        with patch.dict(os.environ, RETAIL_RETURN_TOOL="unavailable"), self.case_shop() as client:
            for invalid in ({"action": "ANSWER", "registered": True}, {"action": "STORE_EMPLOYEE"},
                            {"action": "ESCALATE", "ticket": "fake"}, {"action": "REGISTER", "answer": ""}, {}):
                self.decisions.append({"answer": "Done", **invalid})
                self.assertEqual(-32603, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
            self.decide("REGISTER", "REGISTER")
            event = str(uuid4())
            for _ in range(2):
                self.assertEqual(-32603, self.send(client, runId=run, eventId=event)["error"]["code"])
        self.assertEqual(7, len(self.requests))
        self.assertFalse(self.rows("SELECT * FROM tickets"))
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM contacts WHERE reply IS NOT NULL"))

    def test_history_is_bounded_to_confirmed_contacts_in_this_run(self):
        run = str(uuid4())
        self.decide("REGISTER", *["ANSWER"] * 6)
        with self.case_shop() as client:
            self.contact(client, run, "CHAT", "REGISTER")
            for _ in range(6):
                self.contact(client, run, "CALL_STORE", "ASK")
        record = self.record(-1)
        self.assertEqual(6, record["priorContacts"])
        self.assertTrue(record["registered"])
        self.assertEqual([{"contactMethod": "CALL_STORE", "intent": "ASK", "action": "ANSWER",
                           "registered": True, "ticketOpen": False, "toolResult": "NOT_ATTEMPTED"}] * 5,
                         record["history"])

    def test_invalid_case_contacts_fail_before_model_or_business_action(self):
        ids = {"runId": str(uuid4()), "eventId": str(uuid4())}
        with self.case_shop() as client:
            self.assertEqual(-32602, self.send(client, **ids)["error"]["code"])
            self.facts.update(contactMethod="CALL_STORE", intent="REGISTER")
            for bad in ({"runId": None}, {"eventId": ""}, {"eventId": "X"}, {"logicalTimeEpochMs": 1791590400000}):
                self.assertEqual(-32602, self.send(client, **{**ids, **bad})["error"]["code"])
            for method, intent in (("REQUEST_STAFF", "ASK"), ("CHAT", "REFUND"), ([], "ASK")):
                self.facts.update(contactMethod=method, intent=intent)
                self.assertEqual(-32602, self.send(client, **ids)["error"]["code"])
        self.assertFalse(self.requests)
        self.assertFalse(self.rows("SELECT * FROM contacts"))
        with patch.dict(os.environ, RETAIL_RETURN_TOOL="other"), self.assertRaises(ValueError):
            retailer.create_app()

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
