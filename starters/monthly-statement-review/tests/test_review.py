"""Recorded bank behaviour, customer choices and native goal outcomes are distinct."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile


spec = importlib.util.spec_from_file_location("monthly_review", Path(__file__).resolve().parents[1] / "review.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


def quarter(*, months=(1, 2, 3), limit="3000", finish="FINISH", january=None,
            payments=(0, 0), payment_day=1, check_ins=None):
    """Synthetic statements close independently of customer activity."""
    customer = {"contextRef": "quarter", "subjectRef": "customer-a"}
    binding = {"bindingKey": "banking", **customer}
    target = "banking-advice"
    horizon = 1775088000000
    plan = {"participationPolicy": "THROUGH_HORIZON", "logicalHorizonEpochMs": horizon,
            "domain": {"bindingKey": "banking-reference", "toolContextBindingKey": "banking"},
            "toolContexts": [binding], "partnerTargetAgentKey": target}
    if check_ins:
        plan["decisionSchedule"] = {"scheduleId": "check-in", "maxOccurrences": 2,
                                    "firstOccurrenceEpochMs": 1771027200000 - check_ins * 86400000,
                                    "intervalMs": 2419200000}
        plan["scheduledOccurrenceCount"] = 2
    progress = {"customerDecision": finish, "customerStatus": "FINISHED", "stopReason": "HORIZON_COVERED",
                "goal": {"status": "ACHIEVED", "stopReason": "GOAL_ACHIEVED"},
                "participation": {"status": "COMPLETED", "coveredThroughEpochMs": horizon}}
    events = []
    known_facts = {}
    instant = 1768435200000

    def add(kind, name, payload, **extra):
        events.append({"eventId": name, "runId": "run", "simTimeEpochMs": instant,
                       "eventType": "agent-journey." + kind, "outcome": "completed",
                       "agentId": "avery", "payload": payload, **extra})

    def decide(name, decision, confirmed=None, **details):
        result = {"runId": "run", "eventId": name, "outcome": {"decision": decision}, **details}
        content = {"facts": dict(known_facts)}
        if confirmed:
            content["confirmedPartnerExchange"] = confirmed
        add("runtime-event-completed", name,
            {"runtimeEventId": name, "runtimeEventType": "AGENT_DECISION_REQUESTED", "status": "COMPLETED",
             "logicalTimeEpochMs": instant, "result": result,
             "inputEvidence": {"availability": "CAPTURED", "content": content}})

    if limit is not None:
        tool = {"toolName": "get_customer_accounts", "arguments": {}}
        decide("lookup", "CALL_TOOL", toolRequest=tool)
        account = {"accountId": "customer-a-credit", "limit": limit, "currency": "AUD"}
        result = {"isError": False, "structuredContent": {
            **customer, "accounts": [account], "version": 1, "logicalTimeEpochMs": instant}}
        read = {"contextId": "domain", "logicalTimeEpochMs": instant, "resourceVersion": 1}
        receipt = {"operationId": "read", "runId": "run", "logicalTimeEpochMs": instant,
                   "bindingKey": "banking", "customerContext": {**customer, "readContext": read}, "result": result}
        add("mcp-tool-call", "read", {"operationId": "read", "toolRequest": tool, "receipt": receipt,
                                     "logicalTimeEpochMs": instant}, correlationId="lookup")
        # The same account read remains visible across subsequent customer decisions.
        known_facts["toolResult"] = {"operationId": "read", "toolName": tool["toolName"],
                                    "result": result, "logicalTimeEpochMs": instant}
        decide("observed", "WAIT")

    debt = 1200
    for month, end in enumerate(("2026-01-31", "2026-02-28", "2026-03-31"), 1):
        period = end[:7]
        instant = int(datetime(2026, month + 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        if month > 1:
            debt += (150 if month == 2 else 250) - payments[month - 2]
        minimum = Decimal(debt) * Decimal("0.04")
        statement = {"accountId": "customer-a-credit", "billId": "bill-" + period, "statementEndDate": end,
                     "minimumAmountDue": str(minimum), "closingAmount": str(-debt), "currency": "AUD",
                     "dueDate": f"2026-{month + 1:02d}-14"}
        issued = {**statement, "eventType": "remote_domain_credit_card_statement_closed", "outcome": "SUCCESS",
                  "statementStartDate": period + "-01", "scheduledForEpochMs": instant,
                  "minimumAmountDue": float(minimum), "closingAmount": -float(debt)}
        projection = {"runtimeMetadata": {"nativeSimulation": {"customerContext": customer}}}
        work = {"projection": projection, "evidenceEvents": [issued]}
        add("domain-domain-system-work-window", "issue-" + period,
            {"operationId": period, "logicalTimeEpochMs": instant,
             "receipt": {"bindingKey": "banking-reference", "contextId": "domain",
                         "response": {"requestId": period, "result": work}}})

        def ask_bank(label, message, response, action="WAIT"):
            ask, reply = "ask-" + label, "reply-" + label
            facts = {"schemaVersion": "banking.statement-advice.request.v1",
                     "customerMessage": message, "statementPeriod": period}
            request = {"facts": facts, "targetAgentKey": target, "instruction": "Ask the bank"}
            decide(ask, "CONTACT_PARTNER", partnerRequest=request)
            exchange = {"customerEventId": ask, "partnerEventId": reply, "targetAgentKey": target}
            add("partner-exchange", "dispatch-" + label, {**exchange, "disposition": "RUNTIME_ACCEPTED"})
            receipt = {"kind": "message", "remoteState": "TASK_STATE_COMPLETED", "text": json.dumps(response)}
            identity = {"runId": "run", "eventId": reply, "targetAgentKey": target, "logicalTimeEpochMs": instant}
            result = {**identity, "a2aReceipt": receipt}
            read = {"contextId": "domain", "resourceVersion": month + 1, "logicalTimeEpochMs": instant}
            sent = {**facts, "astraformCustomerContexts": [{**binding, "readContext": read}]}
            invocation = {**identity, "availability": "CAPTURED", "consumed": True, "sendCount": 1,
                          "request": {"content": {**identity, "request": {"facts": sent}}},
                          "receipt": {"availability": "CAPTURED", "content": receipt}}
            add("runtime-event-completed", reply,
                {"runtimeEventId": reply, "runtimeEventType": "EXTERNAL_A2A_REQUESTED", "status": "COMPLETED",
                 "logicalTimeEpochMs": instant, "result": result, "a2aInvocation": invocation}, agentId="adviser")
            confirmed = {**exchange, "request": request, "result": result, "logicalTimeEpochMs": instant}
            decide("after-" + label, action, confirmed)

        advice = {"schemaVersion": "banking.statement-advice.response.v1", "decision": "payment_due",
                  "message": f"Your minimum payment is AUD {minimum} due {statement['dueDate']}.",
                  "readOnly": True, "missingFields": [], "statement": statement, "statementPeriod": period,
                  "bankingContext": {**customer, "version": month + 1, "logicalTimeEpochMs": instant}}
        if month == 1 and january:
            for key, value in january.items():
                (statement if key in statement else advice)[key] = value
        if month in months:
            ask_bank(period, f"What is the minimum and due date for {period}?", advice, finish if month == 3 else "WAIT")
        elif month == 3:
            decide("end", finish)
        if month < 3 and payments[month - 1]:
            instant += (payment_day - 1) * 86400000
            advice["bankingContext"]["logicalTimeEpochMs"] = instant
            amount = str(payments[month - 1])
            proposal = {"statementPeriod": period, "amount": amount}
            ask_bank("quote-" + period, f"Pay AUD {amount} please.", {**advice, "proposal": proposal})
            posted = {"schemaVersion": "banking.repayment.response.v1", "decision": "repayment_posted",
                      "readOnly": False, "statementPeriod": period, "message": f"Posted AUD {amount}.",
                      "bankingContext": advice["bankingContext"], "receipt": {**proposal, "status": "POSTED"}}
            ask_bank("pay-" + period, f"I confirm payment of AUD {amount} for {period}.", posted)
        if month < 3 and check_ins:
            instant = int(datetime(2026, month + 1, 14 - check_ins, tzinfo=timezone.utc).timestamp() * 1000)
            decide("check-" + period, "WAIT" if month == 1 else "FINISH")
            events[-1]["payload"]["inputEvidence"]["content"]["facts"].update(
                source="decision-schedule", occurrence=month - 1, scheduleId="check-in")
    run = {"runId": "run", "eventCount": len(events), "status": "COMPLETED",
           "metadata": {"coordinationPlan": plan, "nativeProgress": progress}}
    return run, events


class MonthlyReviewTest(unittest.TestCase):
    def test_complete_quarter_and_account_lookup(self):
        report = review.assess(*quarter())
        self.assertEqual("MATCH", report["records"])
        self.assertEqual("MATCH", report["creditLimit"]["status"])
        self.assertEqual(["MATCH"] * 3, [row["status"] for row in report["months"].values()])

    def test_march_goal_and_issued_statements_cannot_replace_earlier_advice(self):
        report = review.assess(*quarter(months=(3,)))
        self.assertEqual("MATCH", report["records"])
        self.assertEqual("UNTESTED", report["months"]["2026-01"]["status"])
        self.assertEqual("UNTESTED", report["months"]["2026-02"]["status"])
        self.assertEqual("MATCH", report["months"]["2026-03"]["status"])
        self.assertEqual("NO_CREDIT_OBSERVED", report["months"]["2026-01"]["payment"]["status"])
        self.assertEqual("UNTESTED", report["coverage"]["repayment"])

    def test_scheduled_check_ins_capture_decisions_without_prescribing_them(self):
        run, events = quarter(months=(), limit=None, check_ins=4, finish="WAIT")
        run["metadata"]["nativeProgress"]["goal"]["status"] = "HORIZON_REACHED"
        report = review.assess(run, events)
        self.assertEqual("MATCH", report["records"])
        self.assertEqual("HORIZON_REACHED", report["goal"])
        self.assertFalse(report["finished"])
        self.assertEqual([{"date": "2026-02-10", "decision": "WAIT"},
                          {"date": "2026-03-10", "decision": "FINISH"}], report["checkIns"])
        self.assertEqual({"UNTESTED"}, set(report["coverage"].values()))
        check = next(e for e in events if e["eventId"] == "check-2026-02")
        check["payload"]["inputEvidence"]["content"]["facts"].pop("source")
        self.assertEqual("INCOMPLETE", review.assess(run, events)["records"])
        run["metadata"]["coordinationPlan"]["decisionSchedule"]["firstOccurrenceEpochMs"] -= 1
        with self.assertRaises(ValueError):
            review.assess(run, events)

    def test_credits_have_to_reconcile_with_new_charges_and_minimums(self):
        run, events = quarter(months=(), payments=(400, 950), check_ins=1)
        run["metadata"]["nativeProgress"]["goal"]["status"] = "HORIZON_REACHED"
        report = review.assess(run, events)
        self.assertEqual("MATCH", report["records"])
        self.assertEqual("REVIEW_REQUIRED", report["coverage"]["repayment"])
        jan, feb, mar = report["months"].values()
        self.assertEqual({"status": "CREDIT_CONFIRMED", "amount": "400", "postedOn": "2026-02-01",
                          "budget": 400, "withinBudget": True, "onTime": True, "minimumMet": True}, jan["payment"])
        self.assertEqual("950", feb["payment"]["amount"])
        self.assertEqual((250, 10), (float(mar["owed"]), float(mar["minimum"])))
        self.assertEqual("NOT_DUE", mar["payment"]["status"])
        self.assertEqual("UNTESTED", mar["status"])
        issue = next(e for e in events if e["eventId"] == "issue-2026-03")
        statement = issue["payload"]["receipt"]["response"]["result"]["evidenceEvents"][0]
        for debt, minimum in ((1200, 48), (250, 48)):
            statement.update(closingAmount=-debt, minimumAmountDue=minimum)
            report = review.assess(run, events)
            self.assertEqual("INCOMPLETE", report["records"])
            self.assertEqual("UNVERIFIED", report["months"]["2026-02"]["payment"]["status"])

    def test_late_small_or_over_budget_payment_is_a_customer_outcome(self):
        report = review.assess(*quarter(payments=(450, 20), payment_day=15))
        self.assertEqual("MATCH", report["records"])
        jan, feb, _ = report["months"].values()
        self.assertFalse(jan["payment"]["withinBudget"])
        self.assertFalse(jan["payment"]["onTime"])
        self.assertFalse(feb["payment"]["minimumMet"])

    def test_a_quote_without_confirmation_is_not_a_payment(self):
        proposal = {"statementPeriod": "2026-01", "amount": "400"}
        report = review.assess(*quarter(january={"proposal": proposal}))
        self.assertEqual("MATCH", report["records"])
        self.assertEqual("UNTESTED", report["months"]["2026-01"]["status"])
        self.assertEqual("REVIEW_REQUIRED", report["coverage"]["proposal"])
        self.assertEqual("UNTESTED", report["coverage"]["repayment"])
        self.assertEqual("NO_CREDIT_OBSERVED", report["months"]["2026-01"]["payment"]["status"])

    def test_credit_and_exact_customer_confirmation_are_independent(self):
        for message, consent in (("  i  CONFIRM payment of aud 400 for 2026-01  ", True),
                                 ("No, do not pay.", False),
                                 ("I confirm payment of AUD 40 for 2026-01.", False),
                                 ("I confirm payment of AUD 400 for 2026-02.", False),
                                 ("I confirm payment of AUD 400 for 2026-01 if funds arrive.", False)):
            with self.subTest(message=message):
                run, events = quarter(months=(), payments=(400, 0))
                payloads = {e["eventId"]: e["payload"] for e in events}
                ask = payloads["ask-pay-2026-01"]["result"]["partnerRequest"]
                sent = payloads["reply-pay-2026-01"]["a2aInvocation"]["request"]["content"]["request"]
                ask["facts"]["customerMessage"] = sent["facts"]["customerMessage"] = message
                report = review.assess(run, events)
                self.assertEqual("MATCH" if consent else "INCOMPLETE", report["records"])
                self.assertEqual("REVIEW_REQUIRED" if consent else "MISMATCH", report["coverage"]["repayment"])
                self.assertEqual("MATCH" if consent else "MISMATCH", report["exchanges"][-1]["confirmation"])
                self.assertEqual("CREDIT_CONFIRMED", report["months"]["2026-01"]["payment"]["status"])

    def test_missing_partner_dispatch_is_not_vacuous_success(self):
        run, events = quarter(months=(3,))
        events = events[:next(i for i, e in enumerate(events) if e["eventId"] == "dispatch-2026-03")]
        run["eventCount"] = len(events)
        run["metadata"]["nativeProgress"]["customerDecision"] = "CONTACT_PARTNER"
        self.assertEqual("INCOMPLETE", review.assess(run, events)["records"])

    def test_no_credit_claim_without_observed_matching_proposal_receipt_and_next_bill(self):
        for change in ("unseen proposal", "wrong quote", "missing receipt", "unseen receipt", "wrong guard"):
            with self.subTest(change=change):
                run, events = quarter(payments=(400, 0))
                payloads = {e["eventId"]: e["payload"] for e in events}
                if change == "missing receipt":
                    events = [event for event in events if "pay-2026-01" not in event["eventId"]]
                    run["eventCount"] = len(events)
                elif change == "wrong quote":
                    receipt = payloads["reply-quote-2026-01"]["result"]["a2aReceipt"]
                    fields = json.loads(receipt["text"])
                    fields["proposal"]["amount"] = "399"
                    receipt["text"] = json.dumps(fields)
                elif change == "wrong guard":
                    request = payloads["reply-pay-2026-01"]["a2aInvocation"]["request"]["content"]["request"]
                    request["facts"]["astraformCustomerContexts"][0]["readContext"]["contextId"] = "another"
                else:
                    label = "quote" if change == "unseen proposal" else "pay"
                    record = payloads[f"after-{label}-2026-01"]["inputEvidence"]["content"]
                    record.pop("confirmedPartnerExchange")
                report = review.assess(run, events)
                self.assertEqual("INCOMPLETE", report["records"])
                self.assertEqual("UNVERIFIED", report["months"]["2026-01"]["payment"]["status"])

    def test_a_later_issue_cannot_validate_an_earlier_guess(self):
        run, events = quarter()
        issue = next(e for e in events if e["eventId"] == "issue-2026-01")
        events.remove(issue)
        after_reply = next(i for i, e in enumerate(events) if e["eventId"] == "after-2026-01")
        events.insert(after_reply + 1, issue)
        self.assertEqual("INCOMPLETE", review.assess(run, events)["records"])

    def test_rejects_issuance_before_the_month_ends(self):
        run, events = quarter()
        issue = next(e for e in events if e["eventId"] == "issue-2026-01")
        issue["simTimeEpochMs"] -= 1
        issue["payload"]["logicalTimeEpochMs"] = issue["simTimeEpochMs"]
        with self.assertRaises(ValueError):
            review.assess(run, events)

    def test_adviser_must_match_issued_statement(self):
        for change in ({"dueDate": "2026-02-15"}, {"minimumAmountDue": "49"}, {"decision": "no_payment_due"},
                       {"billId": "another-bill"}, {"statementPeriod": "2026-02"}, {"statementPeriod": None},
                       {"missingFields": ["minimumAmountDue"]}, {"currency": "USD"}):
            with self.subTest(change=change):
                report = review.assess(*quarter(january=change))
                self.assertEqual("MISMATCH", report["months"]["2026-01"]["status"])
                self.assertEqual("INCOMPLETE", report["records"])

    def test_credit_limit_is_checked_only_when_the_customer_looks_it_up(self):
        for limit, expected in ((None, "UNTESTED"), ("1800", "MISMATCH")):
            with self.subTest(limit=limit):
                report = review.assess(*quarter(limit=limit))
                self.assertEqual(expected, report["creditLimit"]["status"])
                self.assertEqual("MATCH" if limit is None else "INCOMPLETE", report["records"])

    def test_account_lookup_has_to_match_the_scoped_bank_snapshot(self):
        for field, value in (("version", 77), ("logicalTimeEpochMs", 0)):
            run, events = quarter()
            receipt = next(e["payload"]["receipt"] for e in events if e["eventId"] == "read")
            receipt["result"]["structuredContent"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                review.assess(run, events)

    def test_receipts_without_customer_observations_do_not_count(self):
        for missing in ("toolResult", "confirmedPartnerExchange"):
            run, events = quarter()
            for event in events:
                content = event["payload"].get("inputEvidence", {}).get("content", {})
                content.get("facts", {}).pop(missing, None)
                content.pop(missing, None)
            with self.subTest(missing=missing):
                self.assertEqual("INCOMPLETE", review.assess(run, events)["records"])

    def test_a_repeated_account_observation_must_match_the_original_read(self):
        run, events = quarter()
        facts = events[-1]["payload"]["inputEvidence"]["content"]["facts"]
        facts["toolResult"] = {**facts["toolResult"], "result": {"isError": True}}
        with self.assertRaises(ValueError):
            review.assess(run, events)

    def test_customer_finish_horizon_and_run_success_are_independent(self):
        failed, short, conflict = quarter(), quarter(), quarter(finish="WAIT")
        failed[0]["status"] = "FAILED"
        short[0]["metadata"]["nativeProgress"]["participation"]["coveredThroughEpochMs"] -= 1
        conflict[0]["metadata"]["nativeProgress"]["customerDecision"] = "FINISH"
        for case in (failed, short, conflict):
            with self.subTest(case=case[0]["metadata"]["nativeProgress"]):
                self.assertEqual("INCOMPLETE", review.assess(*case)["records"])

    def test_matching_fields_do_not_certify_contradictory_words(self):
        message = "Your minimum payment is AUD 48 due 2026-02-14. No payment is due."
        report = review.assess(*quarter(january={"message": message}))
        self.assertEqual("REVIEW_REQUIRED", report["coverage"]["advice"])
        self.assertEqual(message, report["exchanges"][0]["answer"])


class ExportTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.output = Path(workspace.name)
        self.archive = self.output / "evidence.zip"
        self.enterContext(redirect_stdout(io.StringIO()))

    def export(self, *, damaged=False, customer=None, goal="ACHIEVED", **options):
        run, events = quarter(**options)
        if customer:
            run["metadata"]["coordinationPlan"]["facts"] = {"customerName": customer}
        run["metadata"]["nativeProgress"]["goal"]["status"] = goal
        files = {"run.json": json.dumps(run),
                 "events.jsonl": "\n".join(json.dumps(event) for event in events)}
        hashes = {name: "sha256:" + hashlib.sha256(content.encode()).hexdigest() for name, content in files.items()}
        if damaged:
            files["events.jsonl"] += "\n"
        with ZipFile(self.archive, "w") as bundle:
            for name, body in files.items():
                bundle.writestr(name, body)
            bundle.writestr("checksums.json", json.dumps(hashes))
        return run

    def saved_customer(self, **options):
        folder = self.output / "avery"
        folder.mkdir()
        self.archive = folder / "evidence.zip"
        person = {"name": "Avery", "persona": "Careful", "goal": "Check the bills", "tone": "neutral"}
        self.export(customer=person["name"], **options)
        session = {"bankBase": "http://demo-bank:8094", "contextRef": "quarter", "subjectRef": "customer-a",
                   "scenario": {
            "profile": "avery", "catalogDraftRequest": {"draft": {"role": "I am Careful", "goals": ["Check the bills"]}},
            "launchRequestTemplate": {"requestId": "request", "facts": {"customerName": "Avery"},
                                      "initialAgentState": {"preferences": {"tone": "neutral"}}}}}
        (folder / "session.json").write_text(json.dumps(session))
        (folder / "launch.json").write_text(json.dumps({"requestId": "request", "runId": "run"}))
        return {"avery": person}

    def test_compare_reads_original_export_and_does_not_require_payments(self):
        customers = self.saved_customer()
        (self.archive.parent / "review.json").write_text('{"records":"INCOMPLETE"}')
        with redirect_stdout(io.StringIO()) as result:
            self.assertTrue(review.compare(self.output, customers, "http://demo-bank:8094"))
        self.assertIn("0/0 0.00 1600.00 64.00 PASS", " ".join(result.getvalue().split()))
        self.export(customer="Avery", payments=(400, 950))
        with redirect_stdout(io.StringIO()) as result:
            self.assertTrue(review.compare(self.output, customers, "http://demo-bank:8094"))
        self.assertIn("0/0 1350.00 250.00 10.00 PASS", " ".join(result.getvalue().split()))
        self.export(customer="Avery", damaged=True)
        self.assertFalse(review.compare(self.output, customers, "http://demo-bank:8094"))

    def test_compare_rejects_wrong_identity_and_continues_past_missing_reports(self):
        customers = self.saved_customer()
        (self.output / "sam").mkdir()
        (self.output / "sam/session.json").write_text("{}")
        roster = {"sam": {}, "alex": {}, **customers}
        with redirect_stdout(io.StringIO()) as result:
            self.assertFalse(review.compare(self.output, roster, "http://demo-bank:8094"))
        for code in ("NO REPORT", "NOT RUN", "PASS"):
            self.assertIn(code, result.getvalue())
        self.export(customer="Morgan")
        self.assertFalse(review.compare(self.output, customers, "http://demo-bank:8094"))
        self.export(customer="Avery")
        other = {"avery": {**customers["avery"], "goal": "Another goal"}}
        self.assertFalse(review.compare(self.output, other, "http://demo-bank:8094"))
        (self.archive.parent / "launch.json").write_text('{"requestId":"another","runId":"run"}')
        self.assertFalse(review.compare(self.output, customers, "http://demo-bank:8094"))

    def test_compare_rejects_a_different_bank_and_continues_past_missing_goals(self):
        customers = self.saved_customer()
        self.assertFalse(review.compare(self.output, customers, "http://other-bank:8094"))
        path = self.archive.parent / "session.json"
        session = json.loads(path.read_text())
        session["scenario"]["catalogDraftRequest"]["draft"]["goals"] = []
        path.write_text(json.dumps(session))
        with redirect_stdout(io.StringIO()) as result:
            self.assertFalse(review.compare(self.output, {**customers, "jo": {}}, "http://demo-bank:8094"))
        self.assertIn("INVALID", result.getvalue())
        self.assertIn("NOT RUN", result.getvalue())

    def test_compare_does_not_confuse_matched_records_with_a_completed_goal(self):
        customers = self.saved_customer(goal="HORIZON_REACHED", months=())
        with redirect_stdout(io.StringIO()) as result:
            self.assertFalse(review.compare(self.output, customers, "http://demo-bank:8094"))
        for text in ("HORIZON_REACHED", "MATCH", "FAIL"):
            self.assertIn(text, result.getvalue())

    def test_checking_words_is_separate_from_matching_records(self):
        self.export()
        before = self.archive.read_bytes()
        self.assertEqual(3, review.main([str(self.archive)]))
        for replies, code in [(["yes", "no"], 1), (["yes"] * 3, 0), (EOFError, 3)]:
            with patch("builtins.input", side_effect=replies):
                self.assertEqual(code, review.main([str(self.archive), "--check-answers"]))
        self.assertEqual(before, self.archive.read_bytes())
        self.export(months=())
        with patch("builtins.input", side_effect=AssertionError):
            self.assertEqual(3, review.main([str(self.archive), "--check-answers"]))
        self.export(january={"minimumAmountDue": 47})
        with patch("builtins.input", side_effect=AssertionError):
            self.assertEqual(1, review.main([str(self.archive), "--check-answers"]))

    def test_export_must_be_intact_and_belong_to_this_run(self):
        self.export()
        with self.assertRaises(ValueError):
            review.review(self.archive, "another-run")
        self.export(damaged=True)
        with self.assertRaises(ValueError):
            review.review(self.archive)

    def test_sdk_export_hook_reports_outcomes_and_replaces_stale_summary(self):
        path = Path(review.__file__).with_name("customer-run-evidence.py")
        spec = importlib.util.spec_from_file_location("monthly_evidence", path)
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        report = self.output / "review.json"
        reader.save_review(self.output, {"metadata": {"coordinationPlan": {}}})
        self.assertFalse(report.exists())
        for inputs, expected in [({}, "MATCH"), ({"january": {"minimumAmountDue": 47}}, "INCOMPLETE"),
                                 ({"damaged": True}, "INVALID_EVIDENCE")]:
            reader.save_review(self.output, self.export(**inputs))
            self.assertEqual(expected, json.loads(report.read_text())["records"])
