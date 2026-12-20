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
ORDER = json.loads(retailer.ORDER_FILE.read_text())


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
        self.order.write_text(json.dumps({**ORDER, "deliveredOn": day}))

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
        # A date-only starter still uses the single purchase snapshot.
        self.order.write_text(json.dumps({k: v for k, v in {**ORDER, "deliveredOn": "2026-09-08"}.items()
                                          if k not in ("colour", "otherOrders")}))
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
        self.facts.pop("orderId", None)
        self.facts.pop("itemCondition", None)
        return TestClient(retailer.create_app())

    def contact(self, client, run, method, intent, event=None):
        self.facts.update(contactMethod=method, intent=intent)
        response = self.send(client, runId=run, eventId=event or str(uuid4()))
        reply = json.loads(response["result"]["message"]["parts"][0]["text"])
        self.assertNotIn("orderId", reply)
        for order in retailer.lookup["purchases"](ORDER):
            self.assertNotIn(order["orderId"], json.dumps(reply).casefold())
        self.assertEqual(reply["orderMatched"], reply["orderColour"] in ("grey", "navy"))
        self.assertIn(reply["selectedReference"], (None, *retailer.lookup["references_in"](self.question)))
        self.assertIn(reply["policyTopic"], (None, *retailer.POLICY_ANSWERS))
        self.assertIs(type(reply["orderMatched"]), bool)
        return reply

    def decide(self, *actions):
        self.decisions.extend({"action": action, "answer": f"Shop chose {action}."} for action in actions)

    def record(self, index):
        messages = self.requests[index][2]["messages"]
        return json.loads(messages[0]["content"].splitlines()[-1])

    def rows(self, query):
        with closing(sqlite3.connect(self.database)) as db:
            return db.execute(query).fetchall()

    def test_lookup_matches_one_complete_visible_reference(self):
        match = retailer.lookup["matched_order"]
        self.assertTrue(retailer.lookup["valid_references"](ORDER))
        for code in ORDER["references"].values():
            self.assertEqual("order-1001", match(ORDER, f"My code is {code.lower()}.", None))
        self.assertEqual("order-1001", match(ORDER, f"Is RET-{uuid4()} confirmed?", "order-1001"))
        self.assertEqual("order-1001", match(ORDER, "RCT-285310 from March-2026. Is pick-up free?", None))
        self.assertFalse(retailer.lookup["references_in"]("Same-day drop-off on 2026-10-09, after March-2026."))
        self.assertEqual("order-1001", match(ORDER, "Has the web-based form been fixed?", "order-1001"))
        self.assertIsNone(match(ORDER, "Please proceed.", "other-order"))
        for message in ("order-1001", "RCT-285399", "WEB-483921 and PKG-716204", "WEB-4839210",
                        "WEB-483921-X", "ABC-999999", "XWEB-483921", "RCT-285310 or RCT-285301",
                        "The receipt says RCT-285310, or RCT-ABC.", "Actually, the receipt is RCT-ABC."):
            with self.subTest(message=message):
                self.assertIsNone(match(ORDER, message, "order-1001"))
        for bad in ({}, None, {**ORDER["references"], "order": "PKG-716204"},
                    {**ORDER["references"], "receipt": "RCT-12345"}):
            self.assertFalse(retailer.lookup["valid_references"]({**ORDER, "references": bad}))

    def test_receipt_selection_requires_all_codes_to_be_recognised_in_this_message(self):
        match = retailer.lookup["matched_order"]
        receipts = "RCT-285310 and RCT-285301"
        for first, second in (("RCT-285301", "RCT-285310"), ("RCT-285310", "RCT-285301")):
            choices = retailer.lookup["candidates"](ORDER, f"Keep {first.lower()}, review {second}.")
            self.assertEqual([first, second], list(choices))
        self.assertEqual("order-1002", match(ORDER, "rct-285301", "order-1001"))
        self.assertEqual("order-1002", match(ORDER, receipts, None, "RCT-285301"))
        self.assertEqual("order-1001", match(ORDER, receipts, "order-1002", "RCT-285310"))
        self.assertIsNone(match(ORDER, receipts, None, "RCT-285301", "order-1001"))
        self.assertIsNone(match(ORDER, receipts, None, "WEB-483921"))
        self.assertIsNone(match(ORDER, receipts + ", or RCT-999999", None, "RCT-285301"))
        self.assertIsNone(match(ORDER, "Go ahead.", "order-1001", "RCT-285301"))
        earlier = {k: v for k, v in ORDER.items() if k not in ("otherOrders", "colour")}
        self.assertTrue(retailer.lookup["valid_references"](earlier))
        self.assertIsNone(match(earlier, "RCT-285301", "order-1001"))
        grey = ORDER["otherOrders"][0]
        for bad in (None, [], [None], [grey, grey], [{**grey, "references": {"receipt": "RCT-285310"}}],
                    [{**grey, "deliveredOn": "2026-09-08"}], [{**grey, "colour": "navy"}]):
            self.assertFalse(retailer.lookup["valid_references"]({**ORDER, "otherOrders": bad}))

    def test_guest_can_decline_lookup_and_learn_a_public_policy_without_identifying_a_purchase(self):
        self.facts.update(signedIn=True, orderId="order-1001", policyTopic="REFUND_METHOD")
        run = str(uuid4())
        with self.case_shop() as client:
            for question, topic in (("I won’t give a code. How much is postage?", "POSTAGE"),
                                    ("Can I get store credit?", "REFUND_METHOD")):
                self.question = question
                line = retailer.POLICY_ANSWERS[topic]
                self.decisions.append({"action": "ANSWER", "answer": "Of course. " + line, "policyTopic": topic})
                reply = self.contact(client, run, "CHAT", "ASK")
                self.assertEqual(topic, reply["policyTopic"])
                self.assertEqual(1, reply["answer"].count(line))
                self.assertIn(line, reply["answer"].splitlines())
                self.assertIsNone(reply["orderColour"])
                self.assertIsNone(reply["selectedReference"])
                self.assertEqual({"contactMethod": "CHAT"}, self.record(-1))
                self.assertIn(line, self.requests[-1][2]["messages"][0]["content"])
            self.decide("ANSWER")
            self.question = "Why would I need a code?"
            reply = self.contact(client, run, "CALL_STORE", "ASK")
            self.assertIsNone(reply["policyTopic"])
            for line in retailer.POLICY_ANSWERS.values():
                self.assertNotIn(line, reply["answer"])
        self.assertFalse(self.rows("SELECT * FROM tickets"))
        self.assertFalse(self.rows("SELECT * FROM registrations"))

    def test_explicit_selection_and_consent_are_independent_and_survive_replay(self):
        run, event = str(uuid4()), str(uuid4())
        self.question = "I have RCT-285310 and RCT-285301. Can I send the grey pair back?"
        decision = {"action": "REGISTER", "answer": "Done.", "selectedReference": "RCT-285301"}
        self.decisions = [{**decision, "selectedReference": "WEB-483921"}, decision, decision]
        with self.case_shop() as client:
            invalid = self.contact(client, run, "CHAT", "REGISTER")
            self.assertIsNone(invalid["selectedReference"])
            self.assertFalse(invalid["orderMatched"])
            self.assertNotIn("WEB-483921", json.dumps(invalid))
            blocked = self.contact(client, run, "CHAT", "ASK")
            self.assertEqual("NOT_AUTHORISED", blocked["toolResult"])
            self.assertEqual("grey", blocked["orderColour"])
            self.assertFalse(self.rows("SELECT * FROM registrations"))
            self.question = "Please register RCT-285301, the grey one. RCT-285310 is the other pair."
            saved = self.contact(client, run, "CHAT", "REGISTER", event)
            self.assertEqual("RCT-285301", saved["selectedReference"])
            self.assertIn("grey", saved["answer"])
            self.assertIn(saved["reference"], saved["answer"])
            self.assertEqual([("order-1002",)], self.rows("SELECT order_id FROM registrations"))
            self.assertCountEqual([{"colour": "grey", "reference": "RCT-285301"},
                                   {"colour": "navy", "reference": "RCT-285310"}], self.record(-1)["candidateOrders"])
            for hidden in ("WEB-483921", "order-1001", "order-1002", "intent"):
                self.assertNotIn(hidden, json.dumps(self.requests[-1][2]))
        with self.case_shop() as client:
            self.assertEqual(saved, self.contact(client, run, "CHAT", "REGISTER", event))
        self.assertEqual(3, len(self.requests))

    def test_switching_purchases_keeps_history_separate_and_locks_only_after_action(self):
        for action, intent, key in (("REGISTER", "REGISTER", "reference"),
                                    ("ESCALATE", "REQUEST_STAFF", "ticket")):
            run = str(uuid4())
            self.decide("ANSWER", action, "ESCALATE", "ANSWER", "ANSWER")
            with self.case_shop() as client:
                self.question = "Can I return WEB-483921?"
                first = self.contact(client, run, "CHAT", "ASK")
                self.assertEqual("navy", first["orderColour"])
                self.question = "For RCT-285301 please " + ("register." if action == "REGISTER" else "get help.")
                saved = self.contact(client, run, "CALL_STORE", intent)
                self.assertEqual("grey", saved["orderColour"])
                self.assertIn("grey", saved["answer"])
                self.assertIn(saved[key], saved["answer"])
                self.assertEqual([], self.record(-1)["history"])
                self.assertNotIn("WEB-483921", json.dumps(self.requests[-1][2]))
            with self.case_shop() as client:
                for words in ("Review WEB-483921.", "Any update?"):
                    self.question = words
                    unrelated = self.contact(client, run, "CHAT", "REQUEST_STAFF")
                    self.assertIsNone(unrelated["orderColour"])
                    self.assertIsNone(unrelated["reference"])
                    self.assertIsNone(unrelated["ticket"])
                    self.assertNotIn(saved[key], json.dumps(unrelated))
                    self.assertNotIn("RCT-285301", json.dumps(self.requests[-1][2]))
                    self.assertNotIn("grey", json.dumps(self.requests[-1][2]))
                self.question = "What about RCT-285301?"
                again = self.contact(client, run, "CHAT", "ASK")
                self.assertEqual(saved[key], again[key])
        self.assertEqual(1, len(self.rows("SELECT * FROM registrations")))
        self.assertEqual(1, len(self.rows("SELECT * FROM tickets")))

    def test_selected_purchase_is_fixed_during_a_blocked_registration(self):
        self.question = "For RCT-285310 and RCT-285301, register the grey pair only."
        for mode, result in (("manual-review", "MANUAL_REVIEW"), ("unavailable", "UNAVAILABLE")):
            self.decisions = [{"action": "REGISTER", "answer": "Checking.", "selectedReference": "RCT-285301"},
                              {"action": "ESCALATE", "answer": "We need to review the return."}]
            with patch.dict(os.environ, RETAIL_RETURN_TOOL=mode), self.case_shop() as client:
                reply = self.contact(client, str(uuid4()), "CHAT", "REGISTER")
                self.assertEqual(result, reply["toolResult"])
                self.assertEqual("RCT-285301", reply["selectedReference"])
                self.assertEqual("grey", self.record(-1)["orderColour"])
                self.assertNotIn("candidateOrders", self.record(-1))
                self.assertIn("grey", reply["answer"])
                self.assertIn(reply["ticket"], reply["answer"])
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        for context, in self.rows("SELECT context FROM tickets"):
            self.assertEqual("order-1002", json.loads(context)["orderId"])

    def test_guest_words_alone_can_identify_an_order_and_authorise_no_action_by_themselves(self):
        run = str(uuid4())
        self.decisions = [{"action": "REGISTER", "answer": "Registered."},
                          {"action": "ESCALATE", "answer": "Sent."},
                          {"action": "ANSWER", "answer": "Your reference is WEB-483921."},
                          {"action": "ANSWER", "answer": "I can give general guidance."}]
        with self.case_shop() as client:
            self.facts.update(orderId="order-1001", itemCondition="unopened", code="PKG-716204",
                              customerName="private-person", signedIn=True)
            for question, intent in (("I’m signed in. Please register this.", "REGISTER"),
                                     ("Contact staff about order-1001.", "REQUEST_STAFF"),
                                     ("My other receipt is RCT-285399.", "ASK"),
                                     ("I won't give out my address.", "ASK")):
                self.question = question
                reply = self.contact(client, run, "CHAT", intent)
                self.assertFalse(reply["orderMatched"])
                self.assertEqual(("ANSWER", "NOT_ATTEMPTED", False, None, None),
                                 (reply["action"], reply["toolResult"], reply["registered"],
                                  reply["reference"], reply["ticket"]))
                self.assertEqual({"contactMethod": "CHAT"}, self.record(-1))
                for hidden in ("order-1001", "PKG-716204", "WEB-483921", "private-person", "2026-09-09"):
                    self.assertNotIn(hidden, json.dumps(self.requests[-1][2]) + reply["answer"])
            self.assertEqual("I can give general guidance.", reply["answer"])
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_ambiguous_receipts_need_clarification_before_a_review_across_channels(self):
        run = str(uuid4())
        self.decide("ESCALATE", "ESCALATE")
        with self.case_shop() as client:
            self.question = "Review the fee. I have receipts RCT-285310 and RCT-285301."
            first = self.contact(client, run, "CHAT", "REQUEST_STAFF")
            self.assertFalse(first["orderMatched"])
            self.assertIsNone(first["ticket"])
        with self.case_shop() as client:
            self.question = "Please review only RCT-285310."
            second = self.contact(client, run, "CALL_STORE", "REQUEST_STAFF")
            self.assertTrue(second["orderMatched"])
            self.assertEqual("CASE-" + run, second["ticket"])
            messages = self.requests[-1][2]["messages"]
            self.assertEqual(["system", "user", "assistant", "user"], [m["role"] for m in messages])
            self.assertIn("Review the fee", messages[1]["content"])
            self.assertEqual(first["answer"], messages[2]["content"])
            self.assertEqual(self.question, messages[3]["content"])
            self.assertNotIn("itemCondition", self.record(-1))
            self.assertNotIn("returnButtonWorking", self.record(-1))
            self.assertNotIn("order-1001", json.dumps(messages))
            self.assertFalse(self.rows("SELECT * FROM registrations"))
            self.assertEqual(1, len(self.rows("SELECT * FROM tickets")))

    def test_conflict_clears_lookup_without_erasing_a_previous_registration(self):
        run = str(uuid4())
        self.decide("REGISTER", "ESCALATE", "REGISTER", "ANSWER")
        with self.case_shop() as client:
            self.question = f"Register WEB-483921 today, please. {TOKEN}"
            original = self.contact(client, run, "CHAT", "REGISTER")
            self.assertTrue(original["registered"])
            for question in ("Actually, is it WEB-999999?", "Please proceed."):
                self.question = question
                reply = self.contact(client, run, "CHAT", "REGISTER")
                self.assertFalse(reply["orderMatched"])
                self.assertFalse(reply["registered"])
                self.assertIsNone(reply["reference"])
                self.assertNotIn(original["reference"], reply["answer"])
                self.assertNotIn("WEB-483921", json.dumps(self.requests[-1][2]))
            self.question = "Is the return for PKG-716204 confirmed?"
            again = self.contact(client, run, "CHAT", "ASK")
            self.assertEqual(original["reference"], again["reference"])
        self.assertEqual(1, len(self.rows("SELECT * FROM registrations")))
        self.assertFalse(self.rows("SELECT * FROM tickets"))
        self.assertNotIn(TOKEN, str(self.rows("SELECT message FROM customer_messages")))

    def test_unconfirmed_lookup_and_goodbye_do_not_establish_a_match(self):
        run = str(uuid4())
        with self.case_shop() as client:
            self.facts.update(intent="ASK", contactMethod="CHAT")
            self.question = "Can you look up REF-640812?"
            self.status = 503
            self.assertEqual(-32603, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
            self.status = 200
            self.decide("ANSWER", "ANSWER", "ANSWER")
            self.question = "Did you find it?"
            self.assertFalse(self.contact(client, run, "CHAT", "ASK")["orderMatched"])
            self.assertEqual(2, len(self.requests[-1][2]["messages"]))
            other = str(uuid4())
            self.assertFalse(self.contact(client, other, "CHAT", "ASK")["orderMatched"])
            self.question = "Thanks, I found COL-902645. Goodbye!"
            self.assertFalse(self.contact(client, other, "CHAT", "CLOSE")["orderMatched"])

    def test_customer_choice_does_not_bypass_the_ai_or_create_a_case_by_itself(self):
        run = str(uuid4())
        self.question = "What can I do about WEB-483921?"
        self.facts.update(registered=True, ticket="private-ticket", customerName="private-customer",
                          toolResult="private-result", history=["private-history"])
        self.decisions = [{"action": "ANSWER", "answer": "Already registered!"}] * 3
        with self.case_shop() as client:
            self.assertFalse(client.get("/health").json()["readOnly"])
            for method, intent in (("CHAT", "REGISTER"), ("CALL_STORE", "REGISTER"), ("CALL_STORE", "REQUEST_STAFF")):
                reply = self.contact(client, run, method, intent)
                self.assertEqual({"schemaVersion": "support.return-case.v1", "orderMatched": True,
                                  "contactMethod": method, "intent": intent, "action": "ANSWER",
                                  "orderColour": "navy", "selectedReference": None, "policyTopic": None,
                                  "toolResult": "NOT_ATTEMPTED", "registered": False,
                                  "reference": None, "ticket": None, "answer": reply["answer"]}, reply)
                self.assertEqual("Already registered!", reply["answer"])
                self.assertEqual(method, self.record(-1)["contactMethod"])
                self.assertNotIn("intent", json.dumps(self.record(-1)))
        self.assertEqual(3, len(self.requests))
        for _, _, body in self.requests:
            self.assertNotIn("private-", json.dumps(body))
            self.assertNotIn(run, json.dumps(body))
            self.assertNotIn("Already registered!", body["messages"][0]["content"])
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_registration_requires_authorisation_and_survives_restart_and_replay(self):
        run, event = str(uuid4()), str(uuid4())
        self.question = "I have a question about PKG-716204."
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
            self.assertNotIn("history", self.record(-1))
        self.assertEqual(6, len(self.requests))
        self.assertEqual([(run, event, "order-1001", saved["reference"])],
                         self.rows("SELECT run_id,event_id,order_id,reference FROM registrations"))
        self.assertEqual(6, len(self.rows("SELECT * FROM contacts WHERE reply IS NOT NULL")))

    def test_immediate_registration_confirms_the_same_handover_terms_as_the_shop_record(self):
        self.question = "Please register WEB-483921 now. Can I bring it to the store next week?"
        self.decide("REGISTER")
        with self.case_shop() as client:
            reply = self.contact(client, str(uuid4()), "CHAT", "REGISTER")
        self.assertEqual(1, len(self.requests))
        self.assertTrue(reply["registered"])
        terms = self.record(0)["registrationTerms"]
        self.assertIn("2026-10-16", terms)
        self.assertIn("$8", terms)
        self.assertIn(terms, reply["answer"])
        self.assertEqual([(reply["reference"],)], self.rows("SELECT reference FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_postage_question_and_later_review_do_not_register_a_return(self):
        run = str(uuid4())
        self.question = "Only register RCT-285310 if postage is free. I was offered a free label."
        self.facts.update(persona="private-persona", situation="private-history", prepaidLabelFee=0)
        self.decisions = [
            {"action": "ANSWER", "answer": "The usual charge is $8. Would you like a staff review?"},
            {"action": "ESCALATE", "answer": "I'll request a review of the postage offer."},
        ]
        with self.case_shop() as client:
            first = self.contact(client, run, "CHAT", "ASK")
            self.assertIsNone(first["ticket"])
            self.assertEqual("NOT_ATTEMPTED", first["toolResult"])
            self.question = "Please have someone review the free postage offer."
            second = self.contact(client, run, "CALL_STORE", "REQUEST_STAFF")
        self.assertEqual(2, len(self.requests))
        self.assertEqual("ANSWER", self.record(1)["history"][0]["action"])
        self.assertEqual(self.record(0)["registrationTerms"], self.record(1)["registrationTerms"])
        self.assertNotIn("private-", json.dumps([body for _, _, body in self.requests]))
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertEqual([(second["ticket"],)], self.rows("SELECT ticket FROM tickets"))
        self.assertNotIn(self.record(1)["registrationTerms"], second["answer"])

    def test_escalation_creates_one_durable_ticket_without_promising_a_human_response(self):
        run, event = str(uuid4()), str(uuid4())
        self.question = "Please have someone review this. My help reference is REF-640812."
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

    def test_goodbye_reaches_shop_once_and_preserves_the_existing_case(self):
        with self.case_shop() as client:
            for intent, action, method in (("REGISTER", "REGISTER", "CHAT"),
                                           ("REQUEST_STAFF", "ESCALATE", "CALL_STORE"),
                                           ("ASK", "ANSWER", "CHAT")):
                run, event, signoff = str(uuid4()), str(uuid4()), str(uuid4())
                self.decide(action)
                answer = "Glad I could help. Take care!"
                self.decisions.append({"action": "ANSWER", "answer": answer})
                self.question = "Can you help with my return? COL-902645"
                original = self.contact(client, run, method, intent, event)
                self.question = "Thanks for your time, goodbye."
                reply = self.contact(client, run, method, "CLOSE", signoff)
                self.assertEqual(self.question, self.requests[-1][2]["messages"][1]["content"])
                self.assertEqual({"contactMethod": method}, self.record(-1))
                self.assertEqual({**original, "action": "ANSWER", "intent": "CLOSE",
                                  "toolResult": "NOT_ATTEMPTED", "answer": answer}, reply)
                self.assertEqual(reply, self.contact(client, run, method, "CLOSE", signoff))
                self.question = "Can you help with my return? COL-902645"
                self.assertEqual(original, self.contact(client, run, method, intent, event))
        self.assertEqual(6, len(self.requests))
        self.assertEqual(1, len(self.rows("SELECT * FROM registrations")))
        self.assertEqual(1, len(self.rows("SELECT * FROM tickets")))
        self.assertEqual(6, len(self.rows("SELECT * FROM contacts")))

    def test_goodbye_requires_a_reply_and_prevents_further_contacts_after_restart(self):
        run, event = str(uuid4()), str(uuid4())
        self.decide("ANSWER", "ANSWER")
        with self.case_shop() as client:
            self.facts.update(contactMethod="CHAT", intent="CLOSE")
            self.assertEqual(-32602, self.send(client, runId=run, eventId=event)["error"]["code"])
            self.assertFalse(self.requests)
            self.contact(client, run, "CHAT", "ASK")
            self.question = "Thanks!"
            saved = self.contact(client, run, "CHAT", "CLOSE", event)
        with self.case_shop() as client:
            self.assertEqual(saved, self.contact(client, run, "CHAT", "CLOSE", event))
            self.question = "I changed my mind."
            self.assertEqual(-32602, self.send(client, runId=run, eventId=event)["error"]["code"])
            for intent in ("CLOSE", "REGISTER", "REQUEST_STAFF", "ASK"):
                self.facts.update(intent=intent)
                self.assertEqual(-32602, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
        self.assertEqual(2, len(self.requests))

    def test_failed_goodbye_cannot_create_effects_or_dispatch_again(self):
        with self.case_shop() as client:
            for action, answer in (("REGISTER", "Done."), ("ESCALATE", "Queued."),
                                   ("ANSWER", "x" * 241), ("ANSWER", f"RET-{uuid4()}")):
                run, event = str(uuid4()), str(uuid4())
                self.decide("ANSWER")
                self.contact(client, run, "CHAT", "ASK")
                self.decisions.append({"action": action, "answer": answer})
                self.facts.update(intent="CLOSE")
                for _ in range(2):
                    self.assertEqual(-32603, self.send(client, runId=run, eventId=event)["error"]["code"])
                self.assertEqual(-32602, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
        self.assertEqual(8, len(self.requests))
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM tickets"))

    def test_pending_goodbye_blocks_a_second_contact_before_the_model_returns(self):
        run = str(uuid4())
        self.decide("ANSWER")
        with self.case_shop() as client:
            self.contact(client, run, "CHAT", "ASK")
            self.question = "Thank you."
            self.facts.update(intent="CLOSE")

            async def delayed(_self, _question, _today, *, case, dialogue):
                for intent in ("CLOSE", "REGISTER"):
                    request = {"instruction": self.question, "facts": {**self.facts, "intent": intent}}
                    with self.assertRaises(retailer.InvalidParamsError):
                        await _self.contact({"runId": run, "eventId": str(uuid4()), "request": request}, _today)
                return {"action": "ANSWER", "answer": "You're welcome!"}

            with patch.object(retailer.Retailer, "advise", delayed):
                reply = self.contact(client, run, "CHAT", "CLOSE")
            self.assertEqual("You're welcome!", reply["answer"])
        self.assertEqual(2, len(self.rows("SELECT * FROM contacts")))

    def test_goodbye_cannot_skip_an_unconfirmed_request(self):
        run = str(uuid4())
        self.decide("ANSWER")
        with self.case_shop() as client:
            self.contact(client, run, "CHAT", "ASK")
            self.facts.update(intent="REGISTER")
            self.status = 503
            self.assertEqual(-32603, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
            self.facts.update(intent="CLOSE")
            self.assertEqual(-32603, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
        self.assertEqual(2, len(self.requests))
        self.assertFalse(self.rows("SELECT * FROM registrations"))

    def test_review_keeps_the_reason_given_before_identification_and_excludes_a_previous_purchase(self):
        run = str(uuid4())
        self.decide("ANSWER", "ANSWER", "ANSWER", "ESCALATE")
        with self.case_shop() as client:
            self.question = "Did my grey headphones arrive? RCT-285301."
            self.contact(client, run, "CHAT", "ASK")
            self.question = "I am unsure which receipt, RCT-285310 or RCT-285301."
            self.contact(client, run, "CHAT", "ASK")
            self.question = f"Can someone consider a delay of ten days? {TOKEN}"
            self.contact(client, run, "CHAT", "REQUEST_STAFF")
        with self.case_shop() as client:
            self.question = "COL-902645. Please ask staff about my delayed handover."
            self.contact(client, run, "CALL_STORE", "REQUEST_STAFF")
        ((context,),) = self.rows("SELECT context FROM tickets")
        ticket = json.loads(context)
        self.assertEqual(self.question, ticket["customerRequest"])
        self.assertEqual(1, len(ticket["priorCustomerRequests"]))
        self.assertIn("ten days", ticket["priorCustomerRequests"][0])
        ((original, observed),) = self.rows("SELECT context, observed_at FROM ticket_creations")
        self.assertEqual(context, original)
        self.assertTrue(observed.endswith("Z"))
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE tickets SET context = '{}'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE ticket_creations SET context = '{}'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM ticket_creations")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT OR REPLACE INTO ticket_creations SELECT * FROM ticket_creations")
        self.assertEqual([(context,)], self.rows("SELECT context FROM ticket_creations"))
        self.assertNotIn("RCT-285301", context)
        self.assertNotIn(TOKEN, context)

    def test_ticket_context_preserves_the_request_without_forwarding_credentials_or_identifiers(self):
        run = str(uuid4())
        self.question = f"WEB-483921. Please review RET-{run} and CASE-{run.upper()}. {TOKEN} fixture-secret"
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

        async def model(_self, _question, _today, *, case, dialogue):
            if "toolResult" in case:
                await asyncio.sleep(1)
                return {"action": "ESCALATE", "answer": "Queued."}
            return {"action": "REGISTER", "answer": "Checking."}

        self.question = "Please register WEB-483921."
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
        self.question = "Please register WEB-483921."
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
        self.question = "Please register WEB-483921."
        self.facts.update(contactMethod="CHAT", intent="REGISTER")
        run = str(uuid4())
        with patch.dict(os.environ, RETAIL_RETURN_TOOL="unavailable"), self.case_shop() as client:
            invalid_decisions = ({"action": "ANSWER", "registered": True}, {"action": "STORE_EMPLOYEE"},
                                 {"action": "ESCALATE", "ticket": "fake"}, {"action": "REGISTER", "answer": ""}, {},
                                 {"action": "ANSWER", "policyTopic": "FREE_RETURN"},
                                 {"action": "ESCALATE", "policyTopic": "POSTAGE"},
                                 {"action": "ESCALATE", "selectedReference": "RCT-285301"},
                                 {"action": "ESCALATE", "answer": "Your receipt is RCT-285301."},
                                 {"action": "ESCALATE", "answer": "The other order is order-1002."})
            for invalid in invalid_decisions:
                self.decisions.append({"answer": "Done", **invalid})
                self.assertEqual(-32603, self.send(client, runId=run, eventId=str(uuid4()))["error"]["code"])
            self.decide("REGISTER", "REGISTER")
            event = str(uuid4())
            for _ in range(2):
                self.assertEqual(-32603, self.send(client, runId=run, eventId=event)["error"]["code"])
        self.assertEqual(len(invalid_decisions) + 2, len(self.requests))
        self.assertFalse(self.rows("SELECT * FROM tickets"))
        self.assertFalse(self.rows("SELECT * FROM registrations"))
        self.assertFalse(self.rows("SELECT * FROM contacts WHERE reply IS NOT NULL"))

    def test_history_is_bounded_to_confirmed_contacts_in_this_run(self):
        run = str(uuid4())
        self.question = "Please register WEB-483921."
        self.decide("REGISTER", *["ANSWER"] * 6)
        with self.case_shop() as client:
            self.contact(client, run, "CHAT", "REGISTER")
            for _ in range(6):
                self.contact(client, run, "CALL_STORE", "ASK")
        record = self.record(-1)
        self.assertEqual(6, record["priorContacts"])
        self.assertTrue(record["registered"])
        self.assertEqual(6, len(self.requests[-1][2]["messages"]))
        self.assertNotIn(run, json.dumps(self.requests[-1][2]["messages"]))
        self.assertEqual([{"contactMethod": "CALL_STORE", "action": "ANSWER",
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
