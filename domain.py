"""Локальная панель DEMO. Часы, сигналы и доставка синтетические."""

from datetime import datetime, timedelta, timezone


ORIGIN = datetime(2027, 1, 1, 20, 59, 50, tzinfo=timezone.utc)
LOCAL_ZONE = timezone(timedelta(hours=3))
WINDOW = 30
QUEUED = "В очереди"
ACCEPTED = "Принято каналом"
PRIMARY = "Основной"
BACKUP = "Резервный"


def initial():
    return {
        "now": 0, "online": True, "events": {}, "attempts": [],
        "level": None, "evidence": [], "ack": False, "closed": False,
        "details": False, "note": "",
    }


def _time(offset):
    return (ORIGIN + timedelta(seconds=offset)).astimezone(LOCAL_ZONE).strftime("%d.%m %H:%M:%S")


def _record(state, key, description):
    events = state["events"]
    events[key] = {"at": state["now"], "seq": len(events) + 1, "description": description}


def _deliver(state, reason, recipient=PRIMARY):
    # Никаких внешних отправок. Ошибки сети воспроизводятся в состоянии стенда.
    state["attempts"].append({
        "at": state["now"], "origin": state["events"][state["evidence"][-1]]["at"],
        "recipient": recipient, "reason": reason, "level": state["level"],
        "status": ACCEPTED if state["online"] else QUEUED,
    })


def _restore(state):
    state["online"] = True
    queued = [row for row in state["attempts"] if row["status"] == QUEUED]
    for row in queued:
        row["status"] = "Включено в сводку"
    if not queued:
        state["note"] = "Связь восстановлена. В очереди ничего не было."
        return
    if state["closed"]:
        _deliver(state, "Дайджест закрытых")
    else:
        # Один актуальный статус для каждого ожидавшего получателя.
        for recipient in dict.fromkeys(row["recipient"] for row in queued):
            _deliver(state, "После восстановления", recipient)
    state["note"] = "Связь восстановлена. Старые попытки объединены, исходное время сохранено."


def _receive(state, key, offset):
    """Вход только из фиксированного набора стенда. Один эпизод на сброс."""
    events = state["events"]
    if key in events:
        if events[key]["at"] != offset:
            raise ValueError("Конфликт события")
        state["note"] = f"Повтор {key} пропущен. Инцидент и доставка не изменились."
        return
    if key == "motion-01":
        elapsed = offset - events["door-01"]["at"]
        if elapsed < 0:
            raise ValueError("Нарушена последовательность")
        state["now"] = offset
        _record(state, key, "Движение в прихожей")
        if elapsed > WINDOW:
            state["note"] = f"Движение через {elapsed} с учтено отдельно. Окно {WINDOW} с истекло."
            return
    elif key == "door-01":
        _record(state, key, "Открыта входная дверь")
    elif key == "water-01":
        _record(state, key, "Датчик воды в учебной зоне активен")
    elif key == "smoke-01":
        _record(state, key, "Сигнал дыма в прихожей")
    else:
        raise ValueError("Неизвестный источник")

    state["evidence"].append(key)
    state["level"] = "P2" if key == "door-01" else "P1"
    state["ack"] = False  # Ухудшение требует нового подтверждения.
    _deliver(state, "Повышение" if key == "motion-01" else "Открытие")


MQTT_TOPIC = "demo/door/contact"
MQTT_MAX_AGE = 120  # Synthetic seconds, local to the example.


def mqtt_door(state, topic, event_id, at, received, retained):
    """One synthetic contact, one episode. Time is relative to ORIGIN."""
    if (topic != MQTT_TOPIC or not isinstance(event_id, str) or not event_id.strip()
            or type(at) is not int or type(received) is not int or type(retained) is not bool
            or not 0 <= at <= received):
        raise ValueError("Недопустимое сообщение DEMO")
    seen = state.get("mqtt", {}).get("seen", {})
    age = received - at
    if event_id in seen:
        if seen[event_id] != at:
            raise ValueError("Конфликт времени для того же ID")
        status = "Повтор пропущен. Новых тревог и попыток доставки нет."
    elif retained or age > MQTT_MAX_AGE:
        status = "Только история. Тревога не создана."
    else:
        if state["events"]:
            raise ValueError("Уже есть эпизод")
        state["now"] = at
        _receive(state, "door-01", at)
        status = "Новый сигнал двери. Открыт один инцидент P2."
    state["mqtt"] = dict(topic=topic, seen={**seen, event_id: at}, last=event_id,
                         received=received, retained=retained, status=status)


def _wait(state):
    schedule = [(60, PRIMARY), (180, BACKUP)] if state["level"] == "P1" else [(900, PRIMARY)]
    # An unrelated observation must not move the active incident's deadline.
    start = state["events"][state["evidence"][-1]]["at"]
    for delay, recipient in schedule:
        state["now"] = start + delay
        _deliver(state, "Напоминание", recipient)
    _record(state, "timeout", "Нет подтверждения, срок напоминания истёк")
    state["note"] = "Проверьте время и получателей попыток в событиях."


# H04. A fixed synthetic 8 × 4 raster. No image input or external destination.
_FRAME = ("00112233", "01456723", "12765430", "33221100")


def _mask(frame):
    return tuple(row[:2] + "####" + row[6:] if y in (1, 2) else row
                 for y, row in enumerate(frame))


def _preview(processor):
    """Only a verified derivative may cross into the persistent DEMO state."""
    if processor is None:
        return None
    try:
        rows = processor(_FRAME)
        if not isinstance(rows, tuple) or len(rows) != 4:
            return None
        for y, row in enumerate(rows):
            if not isinstance(row, str) or len(row) != 8:
                return None
            for x, value in enumerate(row):
                if value != ("#" if 1 <= y <= 2 and 2 <= x <= 5 else _FRAME[y][x]):
                    return None
        return "\n".join(rows)
    except Exception:
        # An error may contain unmasked pixels. Never record it or reuse the last preview.
        return None


def _actions(state):
    ev = state["events"]
    network = ("offline", "Имитировать обрыв связи") if state["online"] else ("restore", "Вернуть связь")
    if "preview" in state:
        if state["preview"] is None:
            return [("mask_test", "Вернуть маску и проверить")]
        return [("mask_off", "Отключить маску и проверить")]
    if not ev:
        return [
            ("start", "Проверить доставку"), ("water", "Протечка воды"),
            ("mqtt_live", "Сигнал двери MQTT"), network, ("smoke", "Дым при обслуживании"),
            ("mask_test", "Проверить маску кадра"),
        ]
    if state["details"]:
        actions = [("back", "К инциденту")]
        if "false" not in ev and not state["closed"]:
            actions.append(("false_alarm", "Ложная тревога"))
        if state["online"] and state["attempts"][-1]["status"] == ACCEPTED:
            actions.append(("receipt", "Имитировать квитанцию"))
            actions.append(("error", "Имитировать ошибку"))
            actions.append(("unknown", "Нет ответа о доставке"))
        return actions
    actions = []
    if not state["closed"]:
        if "door-01" in ev and not {"motion-01", "normal", "timeout"}.intersection(ev):
            actions.extend([("motion", "Движение через 8 с"), ("late_motion", "Движение через 45 с")])
        if not state["ack"]:
            actions.append(("ack", "Увидел"))
            if "timeout" not in ev and "normal" not in ev:
                label = "Пропустить 3 мин" if state["level"] == "P1" else "До напоминания P2"
                actions.append(("wait", label))
        else:
            if "normal" not in ev:
                label = "Датчик в норме" if "smoke-01" in ev else "Контакт закрыт"
                if "water-01" in ev:
                    label = "Имитировать сухой датчик"
                actions.append(("normal", label))
            elif "verified" not in ev:
                actions.append(("verify", "Получить проверку владельца"))
            else:
                actions.append(("close", "Подтвердить устранение"))
    if "motion-01" in ev:
        actions.append(("duplicate", "Повторить сигнал"))
    if not state["online"] or not state["closed"]:
        actions.append(network)
    if "mqtt" in state:
        actions.append(("mqtt_replay", "Повторить старое MQTT-сообщение"))
    actions.append(("details", "Показать события"))
    return actions


def apply(state, action):
    if not isinstance(action, str) or action not in dict(_actions(state)):
        raise ValueError("Действие недоступно на этом шаге")
    state["note"] = ""
    if action in ("start", "smoke", "water"):
        _receive(state, {"start": "door-01", "smoke": "smoke-01", "water": "water-01"}[action], 0)
    elif action in ("mask_test", "mask_off"):
        state["preview"] = _preview(_mask if action == "mask_test" else None)
    elif action in ("mqtt_live", "mqtt_replay"):
        replay = action == "mqtt_replay"
        mqtt_door(state, MQTT_TOPIC, "contact-01", 0, 3600 if replay else 0, replay)
    elif action in ("motion", "late_motion"):
        _receive(state, "motion-01", 8 if action == "motion" else 45)
    elif action == "duplicate":
        _receive(state, "motion-01", state["events"]["motion-01"]["at"])
    elif action == "offline":
        state["online"] = False
        state["note"] = "Имитатор сети отключён. Локальная панель продолжает работу."
    elif action == "restore":
        _restore(state)
    elif action == "wait":
        _wait(state)
    elif action == "ack":
        state["ack"] = True
        _record(state, "ack-" + state["level"], "Оператор увидел тревогу")
    elif action == "normal":
        description = "Извещатель в норме" if "smoke-01" in state["events"] else "Контакт двери закрыт"
        if "water-01" in state["events"]:
            description = "Датчик воды сухой"
        _record(state, "normal", description)
    elif action == "verify":
        _record(state, "verified", "Получена проверка владельца DEMO")
    elif action == "close":
        state["closed"] = True
        _record(state, "closed", "Оператор подтвердил устранение")
    elif action == "false_alarm":
        _record(state, "false", "Причина отметки — учебная проверка датчика")
    elif action in ("receipt", "error", "unknown"):
        state["attempts"][-1]["status"] = {
            "receipt": "Доставка подтверждена", "error": "Ошибка", "unknown": "Доставка неизвестна",
        }[action]
    elif action in ("details", "back"):
        state["details"] = action == "details"


def _incident(state):
    ev = state["events"]
    smoke = "smoke-01" in ev
    if state["closed"]:
        return "Закрыт", "Нормальное показание и проверка владельца сохранены."
    if "normal" in ev:
        return "Условие исчезло", ("Проверка владельца получена." if "verified" in ev
                                   else "Требуется проверка владельца.")
    if "water-01" in ev:
        if state["ack"]:
            return "Принят в работу", "Датчик воды активен. Причина открыта, напоминания остановлены."
        return "Открыт", "Обнаружена вода. Локальная тревога P1 активна без ожидания камеры."
    if state["ack"]:
        return "Принят в работу", "Напоминания остановлены. Причина остаётся активной."
    if smoke:
        return "Открыт", "Извещатель сообщил о дыме. Местное оповещение сразу, даже при обслуживании."
    if state["level"] == "P1":
        elapsed = ev["motion-01"]["at"] - ev["door-01"]["at"]
        return "Открыт", f"Дверь открыта. Движение через {elapsed} с повысило важность с P2 до P1."
    if "motion-01" in ev:
        elapsed = ev["motion-01"]["at"] - ev["door-01"]["at"]
        return "Открыт", f"Дверь открыта. Движение через {elapsed} с отмечено отдельно, повышения нет."
    if "timeout" in ev:
        return "Открыт", "Дверь открыта. Через 15 минут создано напоминание."
    return "Открыт", "Входная дверь открыта. Движение в первые 30 с повысит важность до P1."


def view(state):
    ev = state["events"]
    level = state["level"]
    queued = sum(row["status"] == QUEUED for row in state["attempts"])
    stats = [
        ["Важность", level or "Ожидание"],
        ["Интернет", "На связи" if state["online"] else "Нет сети"],
        ["В очереди", str(queued)],
    ]
    if "preview" in state:
        preview = state["preview"]
        heading = "Исключённая зона скрыта" if preview else "Отправка кадра запрещена"
        summary = ("Восемь центральных ячеек закрыты маской. Кадр доступен только на стенде."
                   if preview else "Маска отключена или не прошла проверку. Новый кадр отброшен.")
        facts = [
            ["Маска v1", "Проверена · 8 из 32 ячеек скрыты" if preview else "Недоступна · кадра нет"],
            ["Передача кадра", "Выключена по умолчанию" if preview else "Заблокирована до обработки"],
            ["Источник", "Синтетический растр 8 × 4 без аудио"],
        ]
        if preview:
            facts.insert(0, ["Локальный кадр", preview])
    elif not ev:
        heading = "Дверь, движение и вода"
        summary = "Выберите проверку двери с движением, протечку или дым. Все сигналы вымышлены."
        facts = [
            ["Правило Д2", "Вода даёт P1. Для закрытия нужны сухое показание и проверка владельца."],
            ["Правило Д3", "Открытие двери даёт P2, движение внутри за 30 с повышает до P1."],
            ["Маршруты", "Локальная панель и два имитатора. Реальных сообщений нет."],
        ]
    else:
        status, summary = _incident(state)
        heading = f"{level} · {status}"
        smoke = "smoke-01" in ev
        water = "water-01" in ev
        zone = "Д1 · Обслуживание · прихожая" if smoke else "Д3 · Вне дома · прихожая"
        if water:
            zone = "Д2 · Любой режим · учебная зона"
        latest = state["attempts"][-1]
        facts = [
            ["Инцидент H-01", zone],
            ["Локальная панель", f"{_time(latest['origin'])} UTC+03 · {level} · {status}"],
            ["Основания", " · ".join(ev[key]["description"] for key in state["evidence"])],
            ["Последняя попытка", f"{latest['recipient']} · {latest['reason']} · {latest['status']}"],
            ["Ограничения", "Видео отсутствует. Утверждённой памятки нет. Все каналы имитируются."],
        ]
        if water:
            facts[2:2] = [
                ["Датчик воды", "Сухой" if "normal" in ev else "Активен"],
                ["Проверка владельца", "Получена в DEMO" if "verified" in ev else "Ожидается"],
                ["Соседние датчики", "А — сухой · Б — нет данных"],
            ]
        if "motion-01" in ev and "motion-01" not in state["evidence"]:
            elapsed = ev["motion-01"]["at"] - ev["door-01"]["at"]
            facts.insert(2, ["Отдельное событие",
                             f"Движение через {elapsed} с за пределами окна {WINDOW} с. "
                             "Основание P2 — только дверь."])
        if "false" in ev:
            facts.append(["Ложная тревога", ev["false"]["description"] + ". Порог не изменён."])
        if state["details"]:
            heading = f"События · {level} · {status}"
            for key, row in sorted(ev.items(), key=lambda item: item[1]["seq"]):
                facts.append([key, f"{_time(row['at'])} · {row['description']}"])
            for i, row in enumerate(state["attempts"], 1):
                facts.append([
                    f"Попытка {i} · {row['level']}",
                    f"{_time(row['at'])} · {row['recipient']} · {row['reason']} · {row['status']}"
                    f" · сигнал {_time(row['origin'])}",
                ])
    if "mqtt" in state:
        mqtt = state["mqtt"]
        key = mqtt["last"]
        at = mqtt["seen"][key]
        kind = "Сохранённое" if mqtt["retained"] else "Текущее"
        facts[0:0] = [
            ["MQTT · имитатор", mqtt["status"]],
            ["Тема и ID", f"{mqtt['topic']} · {key}"],
            ["Исходное время", f"{_time(at)} UTC+03 · {kind} · возраст при приёме {mqtt['received'] - at} с"],
            ["История", f"Уникальных сообщений — {len(mqtt['seen'])} · попыток доставки — {len(state['attempts'])}"],
        ]
    if state["note"]:
        facts.insert(0, ["Последнее действие", state["note"]])
    return {
        "heading": heading, "summary": summary, "stats": stats, "facts": facts,
        "actions": [list(pair) for pair in _actions(state)],
        "evidence": list(state["evidence"]) or ["mask-v1" if "preview" in state else "demo-d3"],
    }
