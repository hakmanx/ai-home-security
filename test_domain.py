import json
import unittest

import domain


def scenario(*actions):
    state = domain.initial()
    for action in actions:
        domain.apply(state, action)
        # Эмулируем запись и новое чтение. Порядок ключей не гарантируется.
        state = json.loads(json.dumps(state, sort_keys=True))
    return state


class HomePanelTests(unittest.TestCase):
    def test_h02_open_escalate_replay(self):
        state = scenario("start")
        self.assertEqual(domain.view(state)["heading"], "P2 · Открыт")
        self.assertEqual(state["evidence"], ["door-01"])
        domain.apply(state, "motion")
        self.assertEqual(domain.view(state)["heading"], "P1 · Открыт")
        self.assertEqual(state["evidence"], ["door-01", "motion-01"])
        self.assertEqual([attempt["at"] for attempt in state["attempts"]], [0, 8])
        before = json.loads(json.dumps(state))
        domain.apply(state, "duplicate")
        self.assertIn("пропущен", state.pop("note"))
        before.pop("note")
        self.assertEqual(state, before)

    def test_h03_motion_recorded_separately(self):
        state = scenario("start", "late_motion", "duplicate", "details")
        self.assertEqual(state["level"], "P2")
        self.assertEqual(state["evidence"], ["door-01"])
        self.assertEqual(len(state["attempts"]), 1)
        self.assertEqual(state["events"]["motion-01"]["at"], 45)
        self.assertIn("02.01 00:00:35", dict(domain.view(state)["facts"])["motion-01"])

    def test_window_boundaries_and_conflict(self):
        for offset, level in [(0, "P1"), (30, "P1"), (31, "P2")]:
            with self.subTest(offset=offset):
                state = scenario("start")
                domain._receive(state, "motion-01", offset)
                self.assertEqual(state["level"], level)
                original = json.dumps(state)
                with self.assertRaises(ValueError):
                    domain._receive(state, "motion-01", offset + 1)
                self.assertEqual(json.dumps(state), original)
        with self.assertRaises(ValueError):
            domain._receive(scenario("start"), "motion-01", -1)

    def test_h05_local_panel_and_recovery(self):
        state = scenario("offline", "start", "motion", "duplicate")
        panel = domain.view(state)
        self.assertIn("P1", dict(panel["facts"])["Локальная панель"])
        self.assertEqual(dict(panel["stats"])["В очереди"], "2")
        domain.apply(state, "restore")
        self.assertEqual(dict(domain.view(state)["stats"])["В очереди"], "0")
        self.assertEqual([row["status"] for row in state["attempts"]].count("Принято каналом"), 1)
        self.assertEqual(state["attempts"][-1]["origin"], 8)
        domain.apply(state, "offline")
        domain.apply(state, "restore")
        self.assertEqual(len(state["attempts"]), 3)

    def test_h05_recovery_after_timeout(self):
        state = scenario("offline", "start", "motion", "wait", "restore")
        sent = [row for row in state["attempts"] if row["status"] == "Принято каналом"]
        self.assertEqual([(r["recipient"], r["origin"], r["at"]) for r in sent],
                         [("Основной", 8, 188), ("Резервный", 8, 188)])

    def test_h05_closed_digest_only(self):
        state = scenario("offline", "start", "motion", "ack", "normal", "verify", "close",
                         "restore", "duplicate")
        self.assertEqual(domain.view(state)["heading"], "P1 · Закрыт")
        reasons = [row["reason"] for row in state["attempts"] if row["status"] == "Принято каналом"]
        self.assertEqual(reasons, ["Дайджест закрытых"])

    def test_h06_recipients_clock_and_times(self):
        state = scenario("start", "motion", "wait", "details")
        self.assertEqual([(r["at"], r["recipient"]) for r in state["attempts"]],
                         [(0, "Основной"), (8, "Основной"), (68, "Основной"), (188, "Резервный")])
        facts = dict(domain.view(state)["facts"])
        self.assertIn("02.01 00:00:58", facts["Попытка 3 · P1"])
        self.assertIn("02.01 00:02:58", facts["Попытка 4 · P1"])
        self.assertFalse(state["ack"])

    def test_p2_reminder_and_ack_invalidated_on_escalation(self):
        self.assertEqual(scenario("start", "wait")["attempts"][-1]["at"], 900)
        self.assertTrue(scenario("start", "ack", "late_motion")["ack"])
        state = scenario("start", "ack", "motion")
        self.assertFalse(state["ack"])
        self.assertIn("wait", dict(domain.view(state)["actions"]))
        domain.apply(state, "ack")
        self.assertNotIn("wait", dict(domain.view(state)["actions"]))
        self.assertIn("ack-P2", state["events"])
        self.assertIn("ack-P1", state["events"])

    def test_h01_local_even_in_maintenance(self):
        state = scenario("offline", "smoke")
        panel = domain.view(state)
        self.assertEqual(panel["heading"], "P1 · Открыт")
        self.assertIn("Обслуживание", dict(panel["facts"])["Инцидент H-01"])
        self.assertIn("дыма", dict(panel["facts"])["Основания"])
        self.assertEqual(state["now"], 0)
        self.assertEqual(state["attempts"][0]["status"], "В очереди")

    def test_delivery_states_do_not_acknowledge(self):
        for action, expected in [("receipt", "Доставка подтверждена"),
                                 ("error", "Ошибка"), ("unknown", "Доставка неизвестна")]:
            with self.subTest(action=action):
                state = scenario("start", "motion", "details", action, "false_alarm", "back")
                self.assertIn(expected, dict(domain.view(state)["facts"])["Последняя попытка"])
                self.assertEqual(domain.view(state)["heading"], "P1 · Открыт")
                self.assertIn("false", state["events"])
                self.assertIn("wait", dict(domain.view(state)["actions"]))

    def test_close_only_after_recovery_and_owner_check(self):
        state = scenario("start", "motion", "ack")
        self.assertEqual(domain.view(state)["heading"], "P1 · Принят в работу")
        for action in ("normal", "verify"):
            with self.assertRaises(ValueError):
                domain.apply(state, "close")
            domain.apply(state, action)
            self.assertEqual(domain.view(state)["heading"], "P1 · Условие исчезло")
        domain.apply(state, "close")
        self.assertEqual(domain.view(state)["heading"], "P1 · Закрыт")

    def test_action_isolation_and_atomic_rejection(self):
        first = scenario("start", "motion")
        second = domain.initial()
        for action in ("start", "motion", "late_motion", "verify", "close", "unlock", "reset", "", None, {}):
            before = json.dumps(first)
            with self.assertRaises(ValueError):
                domain.apply(first, action)
            self.assertEqual(json.dumps(first), before)
        self.assertEqual(second, domain.initial())

    def test_visible_controls_match_contract(self):
        self.assertEqual(domain.view(domain.initial())["actions"][0], ["start", "Проверить доставку"])
        for actions in ((), ("offline",), ("start",), ("start", "motion"), ("smoke",),
                        ("start", "late_motion", "details"), ("smoke", "ack", "normal", "verify", "close")):
            panel = domain.view(scenario(*actions))
            self.assertEqual(set(panel), {"heading", "summary", "stats", "facts", "actions", "evidence"})
            self.assertTrue(panel["evidence"])
            self.assertLessEqual(len(panel["stats"]), 3)
            for key, label in panel["stats"] + panel["facts"] + panel["actions"]:
                self.assertIsInstance(key, str)
                self.assertIsInstance(label, str)
            for action, _ in panel["actions"]:
                self.assertRegex(action, r"^[a-z][a-z0-9_]{0,39}$")
                scenario(*actions, action)


if __name__ == "__main__":
    unittest.main()
