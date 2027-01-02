"""H08. Stored MQTT fixture versus the same event after a real service restart."""
import copy
import unittest

import domain
import test_http
from engine import ROUTE


class Replay(unittest.TestCase):
    setUp = test_http.HTTP.setUp
    launch = test_http.HTTP.launch
    stop = test_http.HTTP.stop
    login = test_http.HTTP.login
    call = test_http.HTTP.call
    step = test_http.HTTP.step

    def test_H08_restart_and_replay(self):
        for steps in ((), ("ack",), ("ack", "normal", "verify", "close")):
            with self.subTest(steps=steps):
                self.step("reset")
                self.step("ai_offline")
                original = self.step("mqtt_live")
                self.assertEqual(original["view"]["heading"], "P2 · Открыт")
                for action in steps:
                    self.step(action)
                before = self.call()
                self.stop()
                self.launch()
                self.login()
                self.assertEqual(self.call()["view"], before["view"])
                after = self.step("mqtt_replay")
                for key in ("heading", "evidence", "stats", "actions"):
                    self.assertEqual(after["view"][key], before["view"][key])
                self.assertEqual(after["ai"]["attempts"], 0)
                facts = dict(after["view"]["facts"])
                self.assertIn("3600 с", facts["Исходное время"])
                self.assertIn("Повтор пропущен", after["audit"][0]["rule"])
                self.assertEqual(facts["История"], "Уникальных сообщений — 1 · попыток доставки — 1")
                self.assertEqual(self.step("mqtt_replay")["view"], after["view"])
                self.assertEqual(self.call(ROUTE + "/outbox")["events"], [])

    def test_new_id_stale_or_retained_is_history_only(self):
        for age, retained in ((121, False), (0, True), (3600, True)):
            state = domain.initial()
            domain.mqtt_door(state, domain.MQTT_TOPIC, "old", 0, age, retained)
            self.assertEqual(state["mqtt"]["seen"], {"old": 0})
            self.assertFalse(state["events"] or state["attempts"] or state["level"])
            domain.mqtt_door(state, domain.MQTT_TOPIC, "new", age, age + 120, False)
            self.assertEqual(state["level"], "P2")
            self.assertEqual(len(state["attempts"]), 1)

    def test_id_and_time_checked_even_without_retained_flag(self):
        state = domain.initial()
        domain.apply(state, "mqtt_live")
        domain.mqtt_door(state, domain.MQTT_TOPIC, "contact-01", 0, 1, False)
        self.assertEqual(len(state["attempts"]), 1)
        self.assertIn("Повтор", state["mqtt"]["status"])
        before = copy.deepcopy(state)
        for topic, key, at in (("other", "contact-01", 0), (domain.MQTT_TOPIC, "", 0),
                               (domain.MQTT_TOPIC, "contact-01", 1),
                               (domain.MQTT_TOPIC, "future", 50)):
            with self.assertRaises(ValueError):
                domain.mqtt_door(state, topic, key, at, 2, True)
            self.assertEqual(state, before)

    def test_http_rejects_injection_and_wrong_episode(self):
        self.call(data={"action": "mqtt_live", "topic": "override"}, status=422)
        self.step("mqtt_replay", status=422)
        self.step("water")
        self.step("mqtt_replay", status=422)
        self.assertEqual(self.call()["view"]["evidence"], ["water-01"])
