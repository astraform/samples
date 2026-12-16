"""Check the retail outcome using synthetic customer selections and shop receipts."""

from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import runpy
import unittest
from zipfile import ZipFile

outcomes = runpy.run_path(str(Path(__file__).resolve().parents[1] / "outcomes.py"))
RUN = "example-run"
FACTS = {"orderId": "order-1001", "itemCondition": "unopened"}
TIME = 1791504000000
SESSION = {"order": {"orderId": FACTS["orderId"], "deliveredOn": "2026-09-09"},
           "launch": {"logicalTimeEpochMs": TIME, "partnerTargetAgentKey": "support-c",
                      "facts": {**FACTS, "customerName": "Taylor"}}}


class OutcomeTest(unittest.TestCase):
    def setUp(self):
        self.events = []

    def contact(self, method, intent, action=None, tool="NOT_ATTEMPTED", *,
                registered=False, queued=False, disposition="RUNTIME_ACCEPTED", answer="Here is the result."):
        sequence = len(self.events) + 1
        customer, shop = f"decision-{sequence}", f"reply-{sequence}"
        selected = {"contactMethod": method, "intent": intent}
        request = {"targetAgentKey": "support-c", "facts": selected, "instruction": "Can you help?"}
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
        reply = {**selected, "schemaVersion": "support.return-case.v1", "orderId": FACTS["orderId"],
                 "action": action, "toolResult": tool, "answer": answer, "registered": registered,
                 "reference": f"RET-{RUN}" if registered else None, "ticket": f"CASE-{RUN}" if queued else None}
        receipt = {"text": json.dumps(reply), "remoteState": "TASK_STATE_COMPLETED"}
        identity = {"runId": RUN, "eventId": shop, "targetAgentKey": "support-c", "logicalTimeEpochMs": TIME}
        sent = {**identity, "request": {"instruction": request["instruction"], "facts": {**FACTS, **selected}}}
        invocation = {**identity, "availability": "CAPTURED", "sendCount": 1, "request": {"content": sent},
                      "receipt": {"availability": "CAPTURED", "content": receipt}}
        payload = {"runtimeEventType": "EXTERNAL_A2A_REQUESTED", "runtimeEventId": shop,
                   "status": "COMPLETED", "partnerExchange": exchange, "a2aInvocation": invocation,
                   "result": {**identity, "a2aReceipt": receipt}}
        self.events.append({"eventId": shop, "runId": RUN, "eventType": "agent-journey.runtime-event-completed",
                            "payload": payload})
        return payload

    def assess(self, goal="ACHIEVED", reason="GOAL_ACHIEVED", decision="FINISH", mode="available",
               objective=None):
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
        return outcomes["assess_case"](session, RUN, archive)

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
