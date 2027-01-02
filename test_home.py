"""H03 and H07 through the local API. No devices or message providers."""
from unittest import TestCase

import test_http
from engine import ROUTE
from test_domain import scenario


class Home(TestCase):
    setUp = test_http.HTTP.setUp
    launch = test_http.HTTP.launch
    stop = test_http.HTTP.stop
    login = test_http.HTTP.login
    call = test_http.HTTP.call
    step = test_http.HTTP.step

    def restart(self):
        self.stop()
        self.launch()
        self.login()

    def test_H03_late_motion_preserves_original_reminder(self):
        state = scenario("start", "late_motion", "duplicate", "wait")
        self.assertEqual([(x["level"], x["origin"], x["at"]) for x in state["attempts"]],
                         [("P2", 0, 0), ("P2", 0, 900)])
        self.assertEqual(state["evidence"], ["door-01"])

    def test_H03_separate_after_ack_replay_and_restart(self):
        self.step("start")
        self.step("ack")
        data = self.step("late_motion", 3, "late-test")
        self.assertEqual(self.step("late_motion", 3, "late-test"), data)
        self.assertIn("движение отдельно", data["audit"][0]["rule"])
        self.step("duplicate")
        self.restart()
        view = self.call()["view"]
        self.assertEqual(view["heading"], "P2 · Принят в работу")
        self.assertEqual(view["evidence"], ["door-01"])
        self.assertIn("45 с за пределами окна 30 с", dict(view["facts"])["Отдельное событие"])
        self.assertNotIn("wait", dict(view["actions"]))
        self.step("motion", status=422)

    def test_H07_no_ai_no_network_and_no_camera(self):
        self.step("ai_offline")
        self.step("offline")
        data = self.step("water")
        self.assertEqual(data["ai"]["attempts"], 0)
        self.assertEqual(data["view"]["heading"], "P1 · Открыт")
        self.assertEqual(data["view"]["evidence"], ["water-01"])
        facts = dict(data["view"]["facts"])
        self.assertIn("нет данных", facts["Соседние датчики"])
        self.assertIn("В очереди", facts["Последняя попытка"])
        self.assertEqual(self.call(ROUTE + "/outbox")["events"], [])
        self.assertIn("активен", data["audit"][0]["rule"])
        self.assertIn("После восстановления", dict(self.step("restore")["view"]["facts"])["Последняя попытка"])

    def test_H07_ack_dry_check_and_close_in_order(self):
        self.step("water")
        data = self.step("ack", 2, "seen-test")
        self.assertEqual(self.step("ack", 2, "seen-test"), data)
        self.assertIn("датчик активен", data["audit"][0]["rule"])
        self.restart()
        view = self.call()["view"]
        self.assertEqual(view["heading"], "P1 · Принят в работу")
        self.assertEqual(dict(view["facts"])["Датчик воды"], "Активен")
        for action in ("verify", "wait", "close", "ack", "motion"):
            self.step(action, status=422)
        dry = self.step("normal")["view"]
        self.assertEqual(dry["heading"], "P1 · Условие исчезло")
        self.assertEqual(dict(dry["facts"])["Датчик воды"], "Сухой")
        self.step("close", status=422)
        checked = self.step("verify")["view"]
        self.assertEqual(dict(checked["facts"])["Проверка владельца"], "Получена в DEMO")
        self.assertEqual(checked["heading"], "P1 · Условие исчезло")
        self.assertEqual(self.step("close")["view"]["heading"], "P1 · Закрыт")
        self.step("close", status=422)

    def test_H07_delivery_and_false_alarm_cannot_clear_water(self):
        self.step("water")
        self.step("details")
        self.step("receipt")
        self.step("false_alarm")
        view = self.step("back")["view"]
        self.assertEqual(view["heading"], "P1 · Открыт")
        self.assertIn("ack", dict(view["actions"]))
        for action in ("normal", "verify", "close", "shut_valve"):
            self.step(action, status=422)
        self.call(data={"action": "ack", "closed": True}, status=422)
        self.assertEqual(self.call()["view"], view)
