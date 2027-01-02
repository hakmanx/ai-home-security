"""H04 · verify the synthetic raster before it reaches storage or the browser."""
import json
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch

import domain
import test_http
from engine import ROUTE


class Mask(unittest.TestCase):
    setUp = test_http.HTTP.setUp
    launch = test_http.HTTP.launch
    stop = test_http.HTTP.stop
    login = test_http.HTTP.login
    call = test_http.HTTP.call
    step = test_http.HTTP.step

    def check_storage(self, snapshot, expected):
        exported = self.call(ROUTE + "/export")["result"]
        with closing(sqlite3.connect(self.file)) as db:
            attachment = json.loads(db.execute("SELECT payload FROM attachments").fetchone()[0])
            body = json.loads(db.execute("SELECT body FROM record").fetchone()[0])
            history = [json.loads(row[0]) for row in db.execute("SELECT response FROM ledger")]
        self.assertEqual(body["preview"], expected)
        for facts in (attachment, exported["facts"], snapshot["view"]["facts"]):
            self.assertEqual(dict(facts).get("Локальный кадр"), expected)
        for raw_row in domain._FRAME[1:3]:
            self.assertNotIn(raw_row, json.dumps([history, body, attachment, exported, snapshot]))
        self.assertEqual(body["attempts"], [])
        self.assertEqual(self.call(ROUTE + "/outbox")["events"], [])

    def test_H04_mask_disable_restart_recover(self):
        self.step("ai_offline")
        expected = "00112233\n01####23\n12####30\n33221100"
        good = self.step("mask_test")
        self.assertEqual(good["ai"]["attempts"], 0)
        self.assertIn("зона скрыта", good["audit"][0]["rule"])
        self.check_storage(good, expected)
        blocked = self.step("mask_off")
        self.assertIn("Отправка кадра запрещена", blocked["audit"][0]["rule"])
        self.check_storage(blocked, None)
        self.stop()
        self.launch()
        self.login()
        self.assertEqual(self.call()["view"], blocked["view"])
        self.step("send_frame", status=422)
        self.check_storage(self.step("mask_test"), expected)

    def test_H04_bad_processor_cannot_supply_a_frame(self):
        for result in (domain._FRAME, ("####",), RuntimeError(str(domain._FRAME))):
            with self.subTest(result=type(result)):
                self.step("reset")
                with patch("domain._mask", side_effect=[result]):
                    blocked = self.step("mask_test")
                self.assertEqual(blocked["view"]["heading"], "Отправка кадра запрещена")
                self.check_storage(blocked, None)

    def test_H04_no_upload_or_manual_bypass(self):
        self.call(data={"action": "mask_test", "frame": "synthetic"}, status=422)
        self.step("mask_off", status=422)
        self.step("mask_test")
        self.step("send_frame", status=422)
        self.step("start", status=422)
        self.assertEqual(self.step("reset")["view"], domain.view(domain.initial()))
