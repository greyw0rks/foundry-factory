import json
import unittest
from http.client import HTTPConnection


class Receipts(unittest.TestCase):
    def request(self, method, path, body=None):
        connection = HTTPConnection("127.0.0.1", 8080, timeout=3)
        try:
            connection.request(method, path, body, {"Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.getheader("Content-Type"), "application/json")
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_health(self):
        self.assertEqual(self.request("GET", "/health"), (200, {"status": "ok"}))

    def test_totals(self):
        self.assertEqual(self.request("POST", "/total", '{"items":[0,101,999]}'),
                         (200, {"total": 1100}))
        self.assertEqual(self.request("POST", "/total", '{"items":[0]}'), (200, {"total": 0}))

    def test_invalid_inputs(self):
        for body in ("{", "{}", '{"items":[]}', '{"items":[true]}', '{"items":["1"]}',
                     '{"items":[1.5]}', '{"items":[-1]}', '{"items":[1]}' + " " * 8192):
            with self.subTest(body=body[:50]):
                self.assertEqual(self.request("POST", "/total", body),
                                 (400, {"error": "invalid_items"}))

    def test_unknown_routes(self):
        self.assertEqual(self.request("GET", "/other"), (404, {"error": "not_found"}))
        self.assertEqual(self.request("POST", "/other", "{}"), (404, {"error": "not_found"}))
        self.assertEqual(self.request("POST", "/total", '{"items":[8]}'), (200, {"total": 8}))
