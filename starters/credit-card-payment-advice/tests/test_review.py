"""Check the payment comparison against a minimal independent saved export."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from zipfile import ZIP_DEFLATED, ZipFile


compare = runpy.run_path(str(Path(__file__).resolve().parents[1] / "review.py"))["compare"]
BANK = "http://trial-bank:8094"


class PaymentComparisonTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "kai"
        self.folder.mkdir()
        self.person = {"name": "Kai", "persona": "Careful", "tone": "polite", "goal": "Check my due date."}
        self.facts = {"customerName": "Kai", "personalPaymentBudget": {"amount": "100", "currency": "AUD"}}
        draft = {"role": "My name is Kai. I am Careful", "goals": ["Understand the bill", self.person["goal"]]}
        template = {"requestId": "request", "facts": self.facts,
                    "initialAgentState": {"preferences": {"tone": "polite"}}}
        self.context = {"contextRef": "first-bank", "subjectRef": "customer-a"}
        self.session = {"bankBase": BANK, **self.context, "scenario": {
            "profile": "kai", "launchRequestTemplate": template, "catalogDraftRequest": {"draft": draft}}}
        self.identity = {"catalogAgentId": "agent", "catalogRevisionId": "revision", "catalogDefinitionDigest": "digest"}
        self.launch = {**self.identity, "runId": "run", "requestId": "request"}
        self.save()

    def save(self):
        for name, record in (("session.json", self.session), ("launch.json", self.launch)):
            (self.folder / name).write_text(json.dumps(record))

    def export(self, *, corrupt=False, observed=True, finish=True, goal="ACHIEVED", context=None):
        plan = {"toolContexts": [{"bindingKey": "banking", **self.context}], "facts": self.facts,
                "partnerTargetAgentKey": "banking-advice"}
        progress = {"goal": {"status": goal}, "customerDecision": "FINISH", "customerStatus": "FINISHED"}
        metadata = {**self.identity, "agentJourneyRequestId": "request", "coordinationPlan": plan,
                    "nativeProgress": progress}
        events = []

        def event(key, kind, **payload):
            events.append({"eventType": "agent-journey." + kind, "eventId": key, "runId": "run", "payload": payload})

        event("lookup", "mcp-tool-call", toolRequest={"toolName": "get_customer_accounts"},
              receipt={"bindingKey": "banking", "runId": "run", "customerContext": self.context})
        advice = {"bankingContext": context or self.context, "schemaVersion": "banking.statement-advice.response.v1",
                  "readOnly": True, "message": "Review the dates."}
        receipt = {"remoteState": "TASK_STATE_COMPLETED", "text": json.dumps(advice)}
        result = {"runId": "run", "eventId": "answer", "targetAgentKey": "banking-advice", "a2aReceipt": receipt}
        event("answer", "runtime-event-completed", status="COMPLETED", runtimeEventType="EXTERNAL_A2A_REQUESTED",
              result=result, a2aInvocation={"receipt": {"content": receipt}})
        content = {"confirmedPartnerExchange": {"partnerEventId": "answer", "result": result}} if observed else {}
        event("last", "runtime-event-completed", status="COMPLETED", runtimeEventType="AGENT_DECISION_REQUESTED",
              inputEvidence={"content": content}, result={"eventId": "last", "runId": "run",
                                                          "outcome": {"decision": "FINISH" if finish else "WAIT"}})
        run = {"metadata": metadata, "status": "COMPLETED", "runId": "run", "eventCount": len(events)}
        files = {"run.json": json.dumps(run), "events.jsonl": "\n".join(map(json.dumps, events))}
        hashes = {name: "sha256:" + sha256(content.encode()).hexdigest() for name, content in files.items()}
        if corrupt:
            files["events.jsonl"] += "\n"
        with ZipFile(self.folder / "evidence.zip", "w", compression=ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
            archive.writestr("checksums.json", json.dumps(hashes))

    def test_separates_account_lookups_receipts_and_observed_advice_from_goal(self):
        for options, expected in [({}, "1 1 Yes"), (dict(observed=False), "1 0 Yes"),
                                  (dict(finish=False), "1 1 No"), (dict(goal="FAILED"), "FAILED")]:
            self.export(**options)
            with self.subTest(options=options), redirect_stdout(StringIO()) as output:
                self.assertEqual(not options, compare(self.root, {"kai": self.person}, BANK))
            self.assertIn(expected, " ".join(output.getvalue().split()))

    def test_unreadable_compressed_run_does_not_hide_later_customers(self):
        self.export()
        path = self.folder / "evidence.zip"
        with ZipFile(path) as archive:
            info = archive.getinfo("run.json")
        with path.open("r+b") as data:
            data.seek(info.header_offset + len(info.FileHeader()))
            data.write(b"\x07")  # Reserved DEFLATE block type.
        with redirect_stdout(StringIO()) as output:
            self.assertFalse(compare(self.root, {"kai": self.person, "jo": self.person}, BANK))
        self.assertIn("INVALID", output.getvalue())
        self.assertIn("NOT RUN", output.getvalue())

    def test_invalid_export_or_mixed_customer_records_cannot_hide_the_next_row(self):
        for options in [dict(corrupt=True), dict(context={**self.context, "contextRef": "different"})]:
            self.export(**options)
            with redirect_stdout(StringIO()) as output:
                self.assertFalse(compare(self.root, {"kai": self.person, "jo": self.person}, BANK))
            self.assertIn("INVALID", output.getvalue())
            self.assertIn("NOT RUN", output.getvalue())
        self.export()
        with redirect_stdout(StringIO()):
            self.assertFalse(compare(self.root, {"kai": self.person}, "http://other-bank:8094"))
            self.assertFalse(compare(self.root, {"kai": dict(self.person, goal="Different")}, BANK))
            self.launch["runId"] = "other"
            self.save()
            self.assertFalse(compare(self.root, {"kai": self.person}, BANK))
