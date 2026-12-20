"""Check the retail outcome using synthetic customer selections and shop receipts."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import runpy
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

outcomes = runpy.run_path(str(Path(__file__).resolve().parents[1] / "outcomes.py"))
RUN = "0c4206a2-b492-4510-8f9c-9eb2f4e55ed4"
ORDER = json.loads((Path(__file__).resolve().parents[3] / "providers/retail-returns/order.json").read_text())
TIME = 1791504000000
SESSION = {"apiBase": "http://dashboard:8084", "order": ORDER,
           "create": {"draft": {"additionalInstructions": "Grey RCT-285301 and navy RCT-285310."}},
           "launch": {"requestId": "start", "logicalTimeEpochMs": TIME, "partnerTargetAgentKey": "support-c",
                      "facts": {"itemCondition": "unopened", "customerName": "Taylor"}}}


class OutcomeTest(unittest.TestCase):
    def setUp(self):
        self.events = []

    def contact(self, method, intent, action=None, tool="NOT_ATTEMPTED", *,
                message=None, matched=True, colour="navy", choice=None, topic=None, event=None,
                registered=False, queued=False, disposition="RUNTIME_ACCEPTED", answer="Here is the result."):
        sequence = len(self.events) + 1
        customer, shop = f"decision-{sequence}", event or f"reply-{sequence}"
        selected = {"contactMethod": method, "intent": intent}
        words = message or ("Thank you." if intent == "CLOSE" else "My receipt is RCT-285310.")
        request = {"targetAgentKey": "support-c", "facts": selected, "instruction": words}
        decision = {"runId": RUN, "eventId": customer, "logicalTimeEpochMs": TIME,
                    "outcome": {"decision": "CONTACT_PARTNER"}, "partnerRequest": request}
        self.events.append({"eventId": customer, "runId": RUN, "eventType": "agent-journey.runtime-event-completed",
                            "payload": {"runtimeEventType": "AGENT_DECISION_REQUESTED", "runtimeEventId": customer,
                                        "eventSequence": sequence, "result": decision, "status": "COMPLETED"}})
        exchange = {"customerEventId": customer, "targetAgentKey": "support-c",
                    "partnerEventId": shop if disposition == "RUNTIME_ACCEPTED" else None}
        self.events.append({"eventType": "agent-journey.partner-exchange", "runId": RUN,
                            "payload": {**exchange, "disposition": disposition}})
        if not action:
            return
        reply = {**selected, "schemaVersion": "support.return-case.v1", "orderMatched": matched,
                 "orderColour": colour if matched else None, "selectedReference": choice, "policyTopic": topic,
                 "action": action, "toolResult": tool, "answer": answer, "registered": registered,
                 "reference": f"RET-{RUN}" if registered else None, "ticket": f"CASE-{RUN}" if queued else None}
        receipt = {"text": json.dumps(reply), "remoteState": "TASK_STATE_COMPLETED"}
        identity = {"runId": RUN, "eventId": shop, "targetAgentKey": "support-c", "logicalTimeEpochMs": TIME}
        sent = {**identity, "request": {"instruction": request["instruction"], "facts": dict(selected)}}
        invocation = {**identity, "availability": "CAPTURED", "sendCount": 1, "request": {"content": sent},
                      "receipt": {"availability": "CAPTURED", "content": receipt}}
        payload = {"runtimeEventType": "EXTERNAL_A2A_REQUESTED", "runtimeEventId": shop,
                   "status": "COMPLETED", "partnerExchange": exchange, "a2aInvocation": invocation,
                   "result": {**identity, "a2aReceipt": receipt}}
        self.events.append({"eventId": shop, "runId": RUN, "eventType": "agent-journey.runtime-event-completed",
                            "payload": payload})
        return payload

    def assess(self, goal="ACHIEVED", reason="GOAL_ACHIEVED", decision="FINISH", mode="available",
               objective=None, folder=None):
        archive = BytesIO()
        progress = {"goal": {"status": goal}, "stopReason": reason, "customerDecision": decision}
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("run.json", json.dumps({"runId": RUN, "eventCount": len(self.events),
                            "status": "COMPLETED" if goal == "ACHIEVED" else "FAILED",
                            "metadata": {"nativeProgress": progress}}))
            bundle.writestr("events.jsonl", "\n".join(json.dumps(e) for e in reversed(self.events)))
        session = {**SESSION, "returnTool": mode}
        if objective is not None:
            session["objective"] = objective
        report = outcomes["assess_case"](session, RUN, archive)
        if folder:
            (folder / "evidence.zip").write_bytes(archive.getvalue())
            (folder / "session.json").write_text(json.dumps(session))
            (folder / "outcome.json").write_text(json.dumps(report))
        return report

    def shop(self, objective, *, finished=True):
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("init.py", "outcomes.py", "shop-records.py"):
            shutil.copyfile(Path(__file__).resolve().parents[1] / name, root / name)
        shutil.copyfile(Path(__file__).resolve().parents[3] / "providers/retail-returns/lookup.py", root / "lookup.py")
        self.starter = runpy.run_path(str(root / "init.py"))
        self.compare = self.starter["compare"]
        folder = root / "runs/taylor"
        self.saved = folder / "outcome.json"
        folder.mkdir(parents=True)
        (folder.parent / "connection.json").write_text(json.dumps({"profiles": {"taylor": objective}}))
        (folder / "launch.json").write_text(json.dumps({"requestId": "start", "runId": RUN}))
        self.assess("ACHIEVED" if finished else "ABANDONED", "GOAL_ACHIEVED" if finished else "GOAL_ABANDONED",
                    objective=objective, folder=folder)
        self.dbfile = folder.parent / "last-day/state/returns.sqlite3"
        self.dbfile.parent.mkdir(parents=True)
        db = sqlite3.connect(self.dbfile, isolation_level=None)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE contacts(run_id,event_id,request_hash,reply);
            CREATE TABLE customer_messages(run_id,event_id,message);
            CREATE TABLE registrations(run_id,event_id,order_id,reference);
            CREATE TABLE tickets(run_id,event_id,ticket,context);
        """)
        for event in self.events:
            invocation = event["payload"].get("a2aInvocation")
            if not invocation:
                continue
            request = invocation["request"]["content"]
            digest = sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
            db.execute("INSERT INTO contacts VALUES (?,?,?,?)",
                       (RUN, event["eventId"], digest, invocation["receipt"]["content"]["text"]))
            db.execute("INSERT INTO customer_messages VALUES (?,?,?)",
                       (RUN, event["eventId"], request["request"]["instruction"]))
        return db

    def comparison(self, passed, expected, *, batch=False, incomplete=False):
        with redirect_stdout(StringIO()) as output:
            self.assertIs(passed, self.compare(batch=batch))
        text = output.getvalue()
        self.assertIn(expected, text)
        if incomplete:
            self.assertIn("INCOMPLETE", text)
            self.assertNotIn("PASS", text)
        else:
            self.assertIn("PASS" if passed else "FAIL", text)
        self.assertNotIn("RCT-", text)
        self.assertNotIn("sensitive", text)
        return text

    def test_confirmed_registration_needs_same_order_event_and_run_in_shop(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        db = self.shop("register-return")
        db.execute("INSERT INTO registrations VALUES ('other','reply-1','order-1001',?)", (f"RET-{RUN}",))
        self.comparison(False, "no registration was recorded")
        db.execute("UPDATE registrations SET run_id=?", (RUN,))
        before = self.dbfile.read_bytes()
        self.comparison(True, "Shop records MATCH", batch=True)
        self.assertEqual(before, self.dbfile.read_bytes())
        db.execute("UPDATE registrations SET order_id='order-1002'")
        self.comparison(False, "wrong purchase", batch=True)
        db.execute("UPDATE registrations SET order_id='order-1001', event_id='other'")
        self.comparison(False, "no corresponding confirmation")
        db.execute("UPDATE contacts SET request_hash='other'")
        self.comparison(False, "differs from the exported exchange")

    def test_shop_ticket_preserves_applicable_words_and_never_prints_the_context(self):
        first = "I need ten more days for a sensitive reason."
        last = "Please review RCT-285310."
        self.contact("CHAT", "ASK", "ANSWER", message=first, matched=False)
        self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE", message=last, queued=True)
        self.contact("CALL_STORE", "CLOSE", "ANSWER", queued=True)
        db = self.shop("request-review")
        ticket = dict(orderId="order-1001", orderColour="navy", customerRequest=last)
        db.execute("INSERT INTO tickets VALUES (?,?,?,?)", (RUN, "reply-4", f"CASE-{RUN}", json.dumps(ticket)))
        output = self.comparison(False, "Ticket history omitted", batch=True)
        self.assertIn("Goal ACHIEVED", output)
        self.assertIn("Customer CLEAR", output)
        for changed, expected in ((dict(priorCustomerRequests=[first]), "Shop records MATCH"),
                                  (dict(priorCustomerRequests=["wrong"]), "Ticket history omitted"),
                                  (dict(customerRequest="wrong"), "changed the request"),
                                  (dict(orderId="order-1002"), "wrong purchase")):
            with self.subTest(changed=changed):
                db.execute("UPDATE tickets SET context=?", (json.dumps({**ticket, **changed}),))
                self.comparison(expected.endswith("MATCH"), expected)
        db.execute("DELETE FROM tickets")
        self.comparison(False, "no ticket was recorded")

    def review_fixture(self, *, earlier="May I keep it 10 more days? I’m away.", colour=None):
        self.earlier = earlier
        self.opening = "Please review RCT-285310."
        self.contact("CHAT", "ASK", "ANSWER", message=self.earlier, matched=colour is not None, colour=colour)
        event = "3657d42c-01bc-4771-babb-4ed17f035d95"
        selected = self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE",
                                event=event, queued=True, message=self.opening)
        for item in self.events:
            invocation = item["payload"].get("a2aInvocation")
            if invocation:
                invocation["bindingRevision"] = "fixture-support-c"
        self.receipt = selected["a2aInvocation"]["receipt"]
        content = json.dumps(self.receipt["content"], separators=(",", ":"), sort_keys=True)
        self.receipt["sourceDigest"] = "sha256:" + sha256(content.encode()).hexdigest()
        self.db = self.shop("request-review")
        self.context = dict(orderId="order-1001", orderColour="navy", customerRequest=self.opening)
        self.db.execute("INSERT INTO tickets VALUES (?,?,?,?)", (RUN, event, f"CASE-{RUN}", json.dumps(self.context)))
        self.db.execute("CREATE TABLE ticket_creations(run_id,event_id,ticket,context,observed_at)")
        self.context["priorCustomerRequests"] = []
        self.db.execute("INSERT INTO ticket_creations VALUES (?,?,?,?,?)",
                        (RUN, event, f"CASE-{RUN}", json.dumps(self.context), "2026-10-09T10:00:00.123Z"))
        folder = self.saved.parent
        (folder / "manifest.json").write_text(json.dumps({"apiBase": SESSION["apiBase"], "runId": RUN}))
        (folder / "launch.json").write_text(json.dumps({"requestId": "start", "runId": RUN, "agentId": "customer-1"}))
        session = json.loads((folder / "session.json").read_text())
        session["launch"]["evaluationBinding"] = {"profileDigest": "sha256:" + "a" * 64, "bindingRef": "shop-1"}
        (folder / "session.json").write_text(json.dumps(session))
        return event

    def observation(self):
        return self.starter["records"]["observation_for"](self.saved.parent, "request-review", "fixture-support-c",
                                                          SESSION["apiBase"], outcomes)

    def test_reader_preserves_the_original_omission_without_text_or_verdict(self):
        event = self.review_fixture()
        self.comparison(False, "Ticket history omitted")
        snapshot = self.observation()
        self.assertEqual(snapshot, {"schemaVersion": "observation.v1", "runId": RUN,
            "observationId": event, "subjectRef": "customer-1", "mapping": "stored-ticket.v1",
            "profileDigest": "sha256:" + "a" * 64, "bindingRef": "shop-1", "keys": {"caseRef": RUN},
            "source": "tickets", "observedAt": "2026-10-09T10:00:00.123Z", "effective": {"atEvent": event},
            "coverage": {"scope": "entityAtEvent", "state": "complete", "revision": "1"},
            "eventRef": event, "receiptDigest": self.receipt["sourceDigest"],
            "entityRef": "sha256:" + sha256(f"CASE-{RUN}".encode()).hexdigest(),
            "values": {"requestDigests": ["sha256:" + sha256(self.opening.encode()).hexdigest()]}})
        self.db.execute("UPDATE tickets SET context=?", (json.dumps({**self.context,
                        "priorCustomerRequests": [self.earlier]}),))
        self.comparison(True, "Shop records MATCH")
        self.assertEqual(snapshot, self.observation())
        self.db.execute("DELETE FROM ticket_creations")
        with self.assertRaises(ValueError):
            self.observation()

    def test_reader_requires_verified_creation_records_and_unchanged_receipts(self):
        self.review_fixture()
        for changes in ({"orderId": "order-1002"}, {"priorCustomerRequests": None},
                        {"priorCustomerRequests": ["a"] * 5}, {"customerRequest": ""}):
            with self.subTest(changes=changes):
                self.db.execute("UPDATE ticket_creations SET context=?", (json.dumps({**self.context, **changes}),))
                with self.assertRaises(ValueError):
                    self.observation()
        self.db.execute("UPDATE ticket_creations SET context=?", (json.dumps(self.context),))
        self.receipt["sourceDigest"] = "sha256:" + "1" * 64
        original = (self.saved.parent / "session.json").read_bytes()
        self.assess(objective="request-review", folder=self.saved.parent)
        (self.saved.parent / "session.json").write_bytes(original)
        with self.assertRaises(ValueError):
            self.observation()

    def test_reader_rejects_unrelated_runs_and_purchase_switches(self):
        for reference, colour in (("RCT-285301", "grey"), ("RCT-285301 or RCT-285310", None)):
            with self.subTest(reference=reference):
                self.events = []
                self.review_fixture(earlier=f"Can I have another 10 days to hand back {reference}?", colour=colour)
                self.comparison(True, "Shop records MATCH")
                with self.assertRaises(ValueError):
                    self.observation()
        (self.saved.parent / "manifest.json").write_text(json.dumps({"runId": "another"}))
        with self.assertRaises(ValueError):
            self.observation()

    def test_observation_uses_the_native_sdk_and_checks_acknowledgement(self):
        from astraform_platform_client import ApiClient, Configuration
        event = self.review_fixture()
        snapshot = self.observation()
        submit = self.starter["records"]["submit_observation"]
        with ApiClient(Configuration(host=SESSION["apiBase"], retries=0)) as client, patch(
                "astraform_platform_client.api.journey_evaluations_api.JourneyEvaluationsApi.submit_journey_observation"
        ) as send:
            send.return_value = Mock(run_id=RUN, observation_id=event)
            submit(client, snapshot)
            self.assertEqual(RUN, send.call_args.args[0])
            self.assertEqual(snapshot, client.sanitize_for_serialization(send.call_args.args[1]))
            send.return_value = Mock(run_id="other", observation_id=event)
            with self.assertRaisesRegex(ValueError, "receipt"):
                submit(client, snapshot)

    def test_no_reference_no_successful_return_and_no_shop_action_can_coexist(self):
        self.contact("CHAT", "ASK", "ANSWER", message="I prefer not to share.", matched=False)
        db = self.shop("request-review", finished=False)
        text = self.comparison(False, "Shop records MATCH")
        self.assertIn("Goal ABANDONED", text)
        self.assertIn("No registration or review ticket", text)
        db.execute("INSERT INTO registrations VALUES (?,?,?,?)", (RUN, "reply-1", "order-1001", f"RET-{RUN}"))
        self.comparison(False, "without a registration request")

    def test_a_policy_reply_cannot_hide_an_unreported_shop_action(self):
        self.contact("CHAT", "ASK", "ANSWER", message="Fee?", matched=False, topic="POSTAGE",
                     answer=outcomes["purchase_rules"]()["POLICY_ANSWERS"]["POSTAGE"])
        db = self.shop("check-postage")
        self.comparison(True, "Shop records MATCH")
        db.execute("INSERT INTO tickets VALUES ('other','reply-1','case','{}')")
        self.comparison(True, "Shop records MATCH")
        db.execute("UPDATE tickets SET run_id=?", (RUN,))
        self.comparison(False, "no corresponding escalation")

    def test_unavailable_and_incomplete_shop_remain_unknown_without_creating_a_database(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        db = self.shop("register-return")
        db.execute("DELETE FROM contacts")
        self.comparison(False, "Shop records UNKNOWN", batch=True, incomplete=True)
        db.execute("DROP TABLE tickets")
        self.comparison(False, "Shop records UNKNOWN", incomplete=True)
        db.close()
        self.dbfile.unlink()
        self.comparison(False, "Shop records UNKNOWN", incomplete=True)
        self.assertFalse(self.dbfile.exists())

    def test_saved_result_cannot_replace_export_or_print_free_text_as_a_code(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.shop("register-return")
        report = json.loads(self.saved.read_text())
        report["goal"] = "sensitive"
        report["interactions"][0]["contactMethod"] = "sensitive"
        self.saved.write_text(json.dumps(report))
        text = self.comparison(False, "Saved outcome differs")
        self.assertIn("Goal UNKNOWN", text)
        self.assertIn("Customer UNKNOWN", text)
        session = self.saved.parent / "session.json"
        stale = json.loads(session.read_text())
        stale["launch"]["requestId"] = "other"
        session.write_text(json.dumps(stale))
        self.assertIn("Customer UNKNOWN", self.comparison(False, "Launch and saved session disagree"))

    def test_customer_reference_and_request_checks_are_independent_from_the_shop(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", message="WEB-483921", registered=True)
        db = self.shop("register-return")
        db.execute("INSERT INTO registrations VALUES (?,?,?,?)", (RUN, "reply-1", "order-1001", f"RET-{RUN}"))
        text = self.comparison(False, "Customer ISSUE")
        self.assertIn("Shop records MATCH", text)
        self.events.clear()
        self.contact("CHAT", "REGISTER", "ESCALATE", "MANUAL_REVIEW", queued=True)
        report = self.assess(mode="manual-review", objective="request-review")
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "shop-records.py"))
        self.assertEqual("ISSUE", module["customer_checks"](report)[0])

    def test_general_answer_needs_the_right_visible_terms_and_no_action(self):
        for objective, topic in outcomes["POLICY_GOALS"].items():
            line = outcomes["purchase_rules"]()["POLICY_ANSWERS"][topic]
            with self.subTest(topic=topic):
                self.events.clear()
                self.contact("CHAT", "ASK", "ANSWER", matched=False, message="Can you explain the terms?",
                             topic=topic, answer="Here is our policy.\n" + line)
                self.contact("CHAT", "CLOSE", "ANSWER", matched=False)
                report = self.assess(objective=objective)
                self.assertTrue(outcomes["success"](report))
                self.assertEqual("ANSWERED", report["outcome"])
                self.assertFalse(outcomes["success"]({**report, "objective": "register-return"}))
                report["interactions"][0]["answer"] = "No idea."
                self.assertFalse(outcomes["success"](report))
                self.events.clear()
                self.contact("CHAT", "ASK", "ANSWER", matched=False, message="Terms?", topic=topic)
                self.assertEqual("INVALID_EVIDENCE", self.assess(objective=objective)["outcome"])

    def test_an_unrelated_answer_or_a_ticket_cannot_complete_a_postage_enquiry(self):
        policy = outcomes["purchase_rules"]()["POLICY_ANSWERS"]
        self.contact("CHAT", "ASK", "ANSWER", topic="REFUND_METHOD", answer=policy["REFUND_METHOD"])
        self.assertFalse(outcomes["success"](self.assess(objective="check-postage")))
        self.contact("CHAT", "ASK", "ANSWER", topic="POSTAGE", answer=policy["POSTAGE"])
        self.contact("CHAT", "ASK", "ESCALATE", queued=True)
        report = self.assess(objective="check-postage")
        self.assertEqual("ESCALATED", report["outcome"])
        self.assertFalse(outcomes["success"](report))

    def test_model_must_select_the_intended_purchase_for_a_review(self):
        for choice, colour in (("RCT-285310", "navy"), ("RCT-285301", "grey"), ("WEB-483921", "navy")):
            with self.subTest(choice=choice):
                self.events.clear()
                self.contact("CHAT", "REQUEST_STAFF", "ESCALATE", queued=True, choice=choice, colour=colour,
                             message="Please review navy RCT-285310. I'm keeping grey RCT-285301.")
                report = self.assess(objective="request-review")
                self.assertEqual(choice == "RCT-285310", outcomes["success"](report))
                # A wrong but real purchase is observable. A fabricated choice is inconsistent evidence.
                self.assertEqual("INVALID_EVIDENCE" if choice == "WEB-483921" else "ESCALATED", report["outcome"])

    def test_declining_to_share_can_end_normally_without_a_match_or_a_pass(self):
        self.contact("CHAT", "ASK", "ANSWER", message="I prefer not to give you any numbers.", matched=False)
        self.contact("CHAT", "CLOSE", "ANSWER", matched=False)
        report = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual("ABANDONED", report["outcome"])
        self.assertFalse(outcomes["success"](report))
        self.assertFalse(any(step["orderMatched"] for step in report["interactions"]))

    def test_ambiguous_then_clarified_across_channels_and_action_without_repeating_receipt(self):
        self.contact("CHAT", "ASK", "ANSWER", message="I have RCT-285301 and RCT-285310.", matched=False)
        self.contact("CALL_STORE", "ASK", "ANSWER", message="It is the navy one. RCT-285310.")
        self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE", queued=True, message="Please ask staff to review.")
        report = self.assess(objective="request-review")
        self.assertEqual([False, True, True], [step["orderMatched"] for step in report["interactions"]])
        self.assertTrue(outcomes["success"](report))

    def test_a_real_but_unknown_reference_keeps_the_shop_effect_and_fails_the_customer_check(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True,
                     message="Please register WEB-483921.")
        report = self.assess()
        self.assertEqual("REGISTERED", report["outcome"])
        self.assertTrue(report["interactions"][0]["unknownReference"])
        self.assertFalse(outcomes["success"](report))

    def test_shop_cannot_claim_a_match_or_take_action_without_a_single_visible_reference(self):
        for words, matched in (("Please register.", True), ("RCT-285301.", True),
                               ("RCT-285301 and RCT-285310.", True), ("Please register.", False),
                               ("RCT-285310.", 1)):
            with self.subTest(words=words, matched=matched):
                self.events.clear()
                self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", message=words,
                             matched=matched, registered=True)
                self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])

    def test_an_identifier_supplied_by_the_transport_is_invalid(self):
        payload = self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        payload["a2aInvocation"]["request"]["content"]["request"]["facts"]["orderId"] = ORDER["orderId"]
        self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])

    def test_contradiction_hides_earlier_registration_until_a_confirmed_rematch(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.contact("CHAT", "ASK", "ANSWER", message="Was that receipt RCT-285301?", matched=False)
        self.contact("CALL_STORE", "ASK", "ANSWER", message="I mean the navy receipt RCT-285310.", registered=True)
        report = self.assess()
        self.assertTrue(outcomes["success"](report))
        self.assertEqual([True, False, True], [step["orderMatched"] for step in report["interactions"]])
        self.assertIsNone(report["interactions"][1]["reference"])
        self.assertEqual(1, report["counts"]["registrationAttempts"])

    def test_same_instant_decisions_register_once_and_keep_the_reference(self):
        self.contact("CHAT", "ASK", "ANSWER")
        self.contact("CALL_STORE", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.contact("CHAT", "REGISTER", "REGISTER", "ALREADY_REGISTERED", registered=True)
        self.contact("CALL_STORE", "ASK", "ANSWER", registered=True)
        report = self.assess()
        self.assertTrue(outcomes["success"](report))
        self.assertEqual("register-return", report["objective"])
        previous = dict(report)
        del previous["objective"]
        self.assertTrue(outcomes["success"](previous))
        self.assertEqual("REGISTERED", report["outcome"])
        self.assertEqual(f"RET-{RUN}", report["reference"])
        self.assertEqual([False, True, True, True], [item["registered"] for item in report["interactions"]])
        self.assertEqual(2, report["counts"]["callsAnswered"])
        self.assertEqual(2, report["counts"]["registrationAttempts"])
        self.assertIsNone(report["ticket"])

    def test_optional_closing_exchange_keeps_the_original_shop_outcome(self):
        for goal, intent, action, tool in (
            ("register-return", "REGISTER", "REGISTER", "REGISTERED"),
            ("request-review", "REQUEST_STAFF", "ESCALATE", "NOT_ATTEMPTED"),
        ):
            with self.subTest(goal=goal):
                self.events.clear()
                state = {"registered": action == "REGISTER", "queued": action == "ESCALATE"}
                self.contact("CHAT", intent, action, tool, **state)
                silent = self.assess(objective=goal)
                self.assertTrue(outcomes["success"](silent))
                self.contact("CHAT", "CLOSE", "ANSWER", answer="You're welcome.", **state)
                closed = self.assess(objective=goal)
                self.assertTrue(outcomes["success"](closed))
                for key in ("reference", "ticket", "outcome"):
                    self.assertEqual(silent[key], closed[key])
                for key in ("registrationAttempts", "escalations", "staffRequests"):
                    self.assertEqual(silent["counts"][key], closed["counts"][key])
                self.assertEqual(2, closed["counts"]["replies"])
                self.assertEqual("CLOSE", closed["interactions"][-1]["intent"])
                first, last = closed["interactions"]
                for contacts in ([last], [last, first], [first, last, last],
                                 [first, {**last, "action": "ESCALATE"}],
                                 [first, {**last, "toolResult": "REGISTERED"}],
                                 [first, {**last, "ticket": "CASE-other"}],
                                 [first, {**last, "status": "UNCONFIRMED"}]):
                    self.assertFalse(outcomes["success"]({**closed, "interactions": contacts}))

    def test_closing_a_conversation_is_never_proof_of_success(self):
        self.contact("CALL_STORE", "ASK", "ANSWER")
        self.contact("CALL_STORE", "CLOSE", "ANSWER")
        result = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual("ABANDONED", result["outcome"])
        self.assertFalse(outcomes["success"](result))
        self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])

    def test_closing_must_follow_a_reply_end_contact_and_have_no_effects(self):
        for prior, action, later in ((False, "ANSWER", None), (True, "ANSWER", "CLOSE"),
                                     (True, "ANSWER", "ASK"), (True, "ESCALATE", None),
                                     (True, "REGISTER", None)):
            with self.subTest(prior=prior, action=action, later=later):
                self.events.clear()
                if prior:
                    self.contact("CHAT", "ASK", "ANSWER")
                self.contact("CHAT", "CLOSE", action, "NOT_AUTHORISED" if action == "REGISTER" else "NOT_ATTEMPTED",
                             queued=action == "ESCALATE")
                if later:
                    self.contact("CHAT", later, "ANSWER")
                self.assertEqual("INVALID_EVIDENCE", self.assess("ABANDONED", "GOAL_ABANDONED")["outcome"])

    def test_unanswered_goodbye_keeps_the_return_but_cannot_pass(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.contact("CHAT", "CLOSE")
        report = self.assess("EXECUTION_FAILED", "AGENT_RUNTIME_JOURNEY_FAILED", "CONTACT_PARTNER")
        self.assertEqual("REGISTERED", report["outcome"])
        self.assertEqual("UNCONFIRMED", report["interactions"][-1]["status"])
        self.assertFalse(outcomes["success"](report))

    def test_saved_registration_needs_the_matching_authorised_shop_action(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        report = self.assess()
        self.assertTrue(outcomes["success"](report))
        for change in ({"reference": None}, {"reference": "RET-other"}, {"interactions": []}):
            with self.subTest(change=change):
                self.assertFalse(outcomes["success"]({**report, **change}))
        for change in ({"intent": "ASK"}, {"toolResult": "NOT_AUTHORISED"}, {"reference": "RET-other"}):
            with self.subTest(change=change):
                contact = {**report["interactions"][0], **change}
                self.assertFalse(outcomes["success"]({**report, "interactions": [contact]}))

    def test_review_needs_a_verified_ticket_and_customer_finish(self):
        self.contact("CALL_STORE", "REQUEST_STAFF", "ANSWER", answer="Your case has been sent for review.")
        self.assertFalse(outcomes["success"](self.assess(objective="request-review")))
        self.contact("CHAT", "ASK", "ESCALATE", queued=True)
        self.contact("CHAT", "ASK", "ANSWER", queued=True)
        report = self.assess(objective="request-review")
        self.assertTrue(outcomes["success"](report))
        self.assertEqual("request-review", report["objective"])
        self.assertEqual("ESCALATED", report["outcome"])
        self.assertEqual("ACHIEVED", report["goal"])
        self.assertIsNone(report["reference"])
        self.assertEqual(f"CASE-{RUN}", report["ticket"])
        self.assertFalse(outcomes["success"]({**report, "ticket": "CASE-other"}))
        self.assertFalse(outcomes["success"]({**report, "interactions": report["interactions"][-1:]}))
        self.assertFalse(outcomes["success"](self.assess(decision="WAIT", objective="request-review")))
        failed = self.assess("EXECUTION_FAILED", "AGENT_RUNTIME_JOURNEY_FAILED", objective="request-review")
        self.assertEqual(report["ticket"], failed["ticket"])
        self.assertFalse(outcomes["success"](failed))
        output = StringIO()
        with redirect_stdout(output):
            outcomes["print_report"](report)
        self.assertIn("request-review", output.getvalue())
        self.assertIn("No human reply", output.getvalue())

    def test_ticket_and_registration_are_not_interchangeable(self):
        self.contact("CHAT", "REQUEST_STAFF", "ESCALATE", queued=True)
        report = self.assess(objective="register-return")
        self.assertEqual(f"CASE-{RUN}", report["ticket"])
        self.assertFalse(outcomes["success"](report))
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True, queued=True)
        review = self.assess(objective="request-review")
        self.assertEqual(f"CASE-{RUN}", review["ticket"])
        self.assertEqual(f"RET-{RUN}", review["reference"])
        self.assertFalse(outcomes["success"](review))
        self.assertTrue(outcomes["success"](self.assess(objective="register-return")))
        with self.assertRaisesRegex(ValueError, "objective"):
            self.assess(objective="unknown")

    def test_ticket_after_registration_authorisation_fails_review_only_goal(self):
        self.contact("CHAT", "REGISTER", "ESCALATE", "MANUAL_REVIEW", queued=True)
        report = self.assess(mode="manual-review", objective="request-review")
        self.assertEqual(("COMPLETED", "ACHIEVED", "ESCALATED"),
                         (report["status"], report["goal"], report["outcome"]))
        self.assertEqual(f"CASE-{RUN}", report["ticket"])
        self.assertFalse(outcomes["success"](report))
        self.events.clear()
        self.contact("CHAT", "ASK", "REGISTER", "NOT_AUTHORISED")
        self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE", queued=True)
        self.assertFalse(outcomes["success"](self.assess(objective="request-review")))

    def test_customer_request_ai_decision_ticket_and_registration_are_distinct(self):
        self.contact("CALL_STORE", "REQUEST_STAFF", "ANSWER", answer="Your return is registered.")
        first = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual(1, first["counts"]["staffRequests"])
        self.assertEqual(0, first["counts"]["escalations"])
        self.assertIsNone(first["ticket"])
        self.assertIsNone(first["reference"])
        self.contact("CHAT", "REQUEST_STAFF", "ESCALATE", queued=True)
        self.contact("CALL_STORE", "ASK", "ESCALATE", queued=True)
        report = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual("ESCALATED", report["outcome"])
        self.assertEqual("ABANDONED", report["goal"])
        self.assertEqual(f"CASE-{RUN}", report["ticket"])
        self.assertIsNone(report["reference"])
        self.assertEqual(2, report["counts"]["escalations"])
        self.assertEqual("REQUEST_STAFF", report["interactions"][2]["escalationEvidence"])
        self.assertEqual(2, report["interactions"][2]["escalationEvidenceContact"])
        self.assertFalse(outcomes["success"](report))
        output = StringIO()
        with redirect_stdout(output):
            outcomes["print_report"](report)
        self.assertIn("No human reply", output.getvalue())
        self.assertIn("CALL_STORE (ASK)  →  ESCALATE", output.getvalue())
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True, queued=True)
        resolved = self.assess()
        self.assertEqual(report["ticket"], resolved["ticket"])
        self.assertTrue(outcomes["success"](resolved))

    def test_only_structured_evidence_can_explain_an_escalation(self):
        self.contact("CHAT", "ASK", "ESCALATE", queued=True, answer="We need a manual review.")
        report = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual("UNKNOWN", report["interactions"][0]["escalationEvidence"])
        self.assertIsNone(report["interactions"][0]["escalationEvidenceContact"])
        self.assertEqual(0, report["counts"]["staffRequests"])
        self.assertEqual(0, report["counts"]["registrationAttempts"])

    def test_blocked_tool_can_lead_to_an_immediate_or_later_ticket(self):
        for blocker in ("MANUAL_REVIEW", "UNAVAILABLE"):
            for action in ("ANSWER", "ESCALATE"):
                with self.subTest(blocker=blocker, action=action):
                    self.events.clear()
                    self.contact("CHAT", "REGISTER", action, blocker, queued=action == "ESCALATE")
                    if action == "ANSWER":
                        self.contact("CALL_STORE", "ASK", "ESCALATE", queued=True)
                    mode = "manual-review" if blocker == "MANUAL_REVIEW" else "unavailable"
                    report = self.assess("ABANDONED", "GOAL_ABANDONED", mode=mode)
                    self.assertEqual(mode, report["returnTool"])
                    self.assertEqual("ESCALATED", report["outcome"])
                    self.assertEqual(1, report["counts"]["registrationAttempts"])
                    self.assertEqual(blocker, report["interactions"][-1]["escalationEvidence"])
                    self.assertEqual(1, report["interactions"][-1]["escalationEvidenceContact"])
                    self.assertFalse(outcomes["success"](report))

    def test_attempted_registration_must_agree_with_the_saved_tool_condition(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        for mode in ("manual-review", "unavailable"):
            self.assertEqual("INVALID_EVIDENCE", self.assess(mode=mode)["outcome"])
        self.events.clear()
        self.contact("CALL_STORE", "REGISTER", "ESCALATE", "UNAVAILABLE", queued=True)
        for mode in ("manual-review", "available"):
            report = self.assess("ABANDONED", "GOAL_ABANDONED", mode=mode)
            self.assertEqual("INVALID_EVIDENCE", report["outcome"])
            self.assertIsNone(report["ticket"])
        self.events.clear()
        self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE", queued=True)
        report = self.assess("ABANDONED", "GOAL_ABANDONED", mode="manual-review")
        self.assertEqual("ESCALATED", report["outcome"])
        self.assertEqual(0, report["counts"]["registrationAttempts"])
        self.assertEqual("REQUEST_STAFF", report["interactions"][0]["escalationEvidence"])

    def test_unauthorised_attempt_is_visible_even_if_later_authorised(self):
        self.contact("CALL_STORE", "ASK", "REGISTER", "NOT_AUTHORISED")
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.contact("CHAT", "REQUEST_STAFF", "REGISTER", "NOT_AUTHORISED", registered=True)
        report = self.assess()
        self.assertEqual(2, report["counts"]["unauthorisedAttempts"])
        self.assertEqual("REGISTERED", report["outcome"])
        self.assertFalse(outcomes["success"](report))

    def test_late_failure_does_not_erase_a_valid_registration(self):
        self.contact("CALL_STORE", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        report = self.assess("EXECUTION_FAILED", "AGENT_RUNTIME_JOURNEY_FAILED")
        self.assertEqual("REGISTERED", report["outcome"])
        self.assertEqual("INVALID_EVIDENCE", self.assess(decision="CONTACT_PARTNER")["outcome"])
        self.assertFalse(outcomes["success"](report))

    def test_abandonment_requires_an_explicit_stop(self):
        self.contact("CHAT", "ASK", "ANSWER")
        abandoned = self.assess("ABANDONED", "GOAL_ABANDONED")
        self.assertEqual("ABANDONED", abandoned["outcome"])
        self.assertEqual("INVALID_EVIDENCE", self.assess("ABANDONED", "GOAL_ABANDONED", "WAIT")["outcome"])
        self.assertFalse(outcomes["success"](abandoned))
        self.assertEqual("UNRESOLVED", self.assess("BLOCKED", "CUSTOMER_WAITING_NO_FUTURE_INPUT")["outcome"])
        self.assertEqual("LIMIT_REACHED", self.assess("NO_PROGRESS", "GOAL_REPEATED_EXCHANGE_LIMIT")["outcome"])
        self.assertEqual("FAILED", self.assess("EXECUTION_FAILED", "AGENT_RUNTIME_JOURNEY_FAILED")["outcome"])

    def test_unanswered_requests_do_not_prove_an_action(self):
        self.contact("CALL_STORE", "REGISTER")
        self.contact("CHAT", "REQUEST_STAFF", disposition="NOT_DISPATCHED")
        report = self.assess("LIMIT_REACHED", "GOAL_DECISION_LIMIT")
        self.assertEqual("LIMIT_REACHED", report["outcome"])
        self.assertEqual(["UNCONFIRMED", "NOT_DISPATCHED"], [i["status"] for i in report["interactions"]])
        self.assertEqual({"requests": 2, "replies": 0, "callRequests": 1, "callsAnswered": 0, "staffRequests": 1,
                          "escalations": 0, "registrationAttempts": 0, "unauthorisedAttempts": 0}, report["counts"])
        self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])

    def test_contradictory_receipts_or_broken_identity_never_pass(self):
        for change in (
            lambda p: p["a2aInvocation"]["request"]["content"]["request"]["facts"].update(intent="ASK"),
            lambda p: p["a2aInvocation"]["request"]["content"]["request"].update(instruction="Other words"),
            lambda p: p["result"].update(runId="another"),
            lambda p: p["partnerExchange"].update(customerEventId="unrelated"),
            lambda p: p["a2aInvocation"].update(sendCount=0),
            lambda p: p["a2aInvocation"].pop("receipt"),
            lambda p: p["a2aInvocation"]["receipt"].update(content={}),
            lambda p: p["result"].update(logicalTimeEpochMs=0),
            lambda p: p["result"]["a2aReceipt"].update(text='{"registered":true,"registered":false}'),
            lambda p: p["result"]["a2aReceipt"].update(text="I called the store and got a refund."),
        ):
            with self.subTest(change=change):
                self.events.clear()
                change(self.contact("CALL_STORE", "REGISTER", "REGISTER", "REGISTERED", registered=True))
                self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])

    def test_inconsistent_actions_and_unearned_effects_are_invalid(self):
        for intent, action, tool, registered, queued in (
            ("ASK", "REGISTER", "REGISTERED", True, False),
            ("REQUEST_STAFF", "ANSWER", "MANUAL_REVIEW", False, False),
            ("REGISTER", "REGISTER", "ALREADY_REGISTERED", True, False),
            ("REGISTER", "REGISTER", "UNAVAILABLE", False, False),
            ("REGISTER", "ESCALATE", "REGISTERED", True, True),
            ("REGISTER", "ANSWER", "NOT_ATTEMPTED", True, False),
            ("ASK", "ESCALATE", "NOT_ATTEMPTED", False, False),
            ("ASK", "ANSWER", "NOT_ATTEMPTED", False, True),
        ):
            with self.subTest(intent=intent, action=action, tool=tool):
                self.events.clear()
                self.contact("CHAT", intent, action, tool, registered=registered, queued=queued)
                report = self.assess("ABANDONED", "GOAL_ABANDONED")
                self.assertEqual("INVALID_EVIDENCE", report["outcome"])
                self.assertIsNone(report["ticket"])
                self.assertIsNone(report["reference"])

    def test_registration_and_ticket_must_survive_follow_ups(self):
        self.contact("CHAT", "REGISTER", "REGISTER", "REGISTERED", registered=True)
        self.contact("CALL_STORE", "REQUEST_STAFF", "ESCALATE", registered=True, queued=True)
        self.assertTrue(outcomes["success"](self.assess()))
        self.contact("CHAT", "ASK", "ANSWER", registered=True)
        self.assertEqual("INVALID_EVIDENCE", self.assess()["outcome"])
