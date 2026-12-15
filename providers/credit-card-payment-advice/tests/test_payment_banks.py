"""Check both payment banks on a fresh local Compose project."""

import json
from pathlib import Path
import subprocess
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


SCENARIO = Path(__file__).resolve().parents[3] / "starters/credit-card-payment-advice/scenario.json"


def endpoint(service, port):
    address = subprocess.check_output(["docker", "compose", "port", service, str(port)], text=True).strip()
    if not address.startswith("127.0.0.1:"):
        raise ValueError("Use the local payment bank ports")
    return f"http://{address}"


class PaymentBanksTest(unittest.TestCase):
    def request(self, url, seed=None, expected=200):
        request = Request(url) if seed is None else Request(
            url, method="PUT", data=json.dumps(seed).encode(), headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=10) as response:
                self.assertEqual(response.status, expected)
                return json.load(response)
        except HTTPError as error:
            self.assertEqual(error.code, expected)

    def test_issued_statement(self):
        seed = json.loads(SCENARIO.read_text())["bankCustomerSeed"]
        context = f"payment-{uuid4().hex}"
        expected = dict(seed, contextRef=context, subjectRef="customer-a", version=1)
        for service, port in [("java-spring-banking", 8094), ("python-fastapi-banking", 8092)]:
            with self.subTest(service=service):
                origin = endpoint(service, port)
                base = f"{origin}/api/banking/v1/contexts/{context}/customers"
                customer = f"{base}/customer-a"
                account = f"{customer}/accounts"
                bill = seed["statements"][0]
                duplicate = dict(bill, billId="another-bill")
                self.request(customer, dict(seed, statements=[bill, duplicate]), expected=400)
                invalid = dict(bill, statementStartDate="0000-01-01")
                self.request(customer, dict(seed, statements=[invalid]), expected=400)
                self.assertEqual(self.request(customer, seed), expected)
                self.assertEqual(self.request(customer, seed), expected)
                self.request(customer, dict(seed, statements=[]), expected=409)
                self.request(f"{base}/customer-b", seed, expected=409)
                self.request(f"{base}/customer-b/accounts", expected=404)
                self.assertEqual(self.request(account), expected)
                self.assertEqual(self.request(account + "?statementPeriod=2026-01"),
                                 dict(expected, statementPeriod="2026-01"))
                self.assertEqual(self.request(account + "?statementPeriod=2026-02"),
                                 dict(expected, statementPeriod="2026-02", statements=[]))
                for invalid in ("statementPeriod=2026-13", "contextId=other", "subjectRef=customer-b"):
                    self.request(account + "?" + invalid, expected=400)
                self.request(f"{origin}/api/products", expected=404)
                self.request(f"{origin}/api/remote-domain/v1/manifest", expected=404)


if __name__ == "__main__":
    unittest.main()
