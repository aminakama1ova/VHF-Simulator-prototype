"""Оценка попытки по карточке сценария. Чистый Python: без FastAPI и без базы данных.
События приходят списком словарей: {"code": "ptt_on", "data": {"ch": 16, "st": {...}}}."""


def _seq(events):
    return [(e.get("code"), e.get("data") or {}) for e in events if e.get("code")]


def _first(seq, code):
    for i, (c, _d) in enumerate(seq):
        if c == code:
            return i
    return None


def _ptt16(seq):
    return [i for i, (c, d) in enumerate(seq) if c == "ptt_on" and d.get("ch") == 16]


def _final_state(events, scenario):
    """Состояние станции после последнего события (или начальное, если событий нет)."""
    for e in reversed(events):
        st = (e.get("data") or {}).get("st")
        if st:
            return st
    init = scenario.get("initial_state", {})
    return {"on": 1 if init.get("power") == "on" else 0, "ch": init.get("channel", 16)}


# Каждая проверка возвращает (доля баллов: 1, 0.5 или 0, причина для текста пояснения)

def chk_first_ptt_on_16(seq, final):
    ptts = [d for c, d in seq if c == "ptt_on"]
    if not ptts:
        return 0, "none"
    if any(d.get("ch") == 16 for d in ptts):
        return 1, "ok"
    return 0, "wrong_channel"


def chk_distress_position_valid(seq, final):
    i = _first(seq, "distress_sent")
    if i is None:
        return 0, "none"
    if seq[i][1].get("gnss") == 1 or any(c == "pos_manual" for c, _ in seq[:i]):
        return 1, "ok"
    return 0, "no_position"


def chk_ptt_control(seq, final):
    if not _ptt16(seq):
        return 0, "none"
    if any(c == "ptt_blocked" for c, _ in seq):
        return 0.5, "half"
    return 1, "ok"


def chk_distress_protected(seq, final):
    i = _first(seq, "distress_sent")
    if i is None:
        return 0, "none"
    return (0.5, "half") if seq[i][1].get("und") else (1, "ok")


def chk_voice_after_distress(seq, final):
    i = _first(seq, "distress_sent")
    p = _ptt16(seq)
    if i is None:
        return 0, "no_dsc"
    if any(j > i for j in p):
        return 1, "ok"
    return (0, "order") if p else (0, "none")


def chk_watch_16(seq, final):
    i = _first(seq, "distress_sent")
    if i is None or not any(j > i for j in _ptt16(seq)):
        return 0, "not_reached"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


# ---- проверки сценария S07 (отмена ложного собственного distress)

def chk_no_new_distress(seq, final):
    if _first(seq, "distress_sent") is not None:
        return 0, "sent"
    # баллы только если курсант вообще выполнил отмену, иначе «бездействие» давало бы баллы даром
    return (1, "ok") if _first(seq, "distress_cancel") is not None else (0, "not_reached")


def chk_self_cancel(seq, final):
    for c, d in seq:
        if c == "distress_cancel" and d.get("own") == 1:
            return 1, "ok"
    return 0, "none"


def _voice_after_cancel_index(seq):
    c = _first(seq, "distress_cancel")
    if c is None:
        return None, None
    after = [j for j in _ptt16(seq) if j > c]
    return c, (after[0] if after else None)


def chk_voice_after_cancel(seq, final):
    c, v = _voice_after_cancel_index(seq)
    if c is None:
        return 0, "no_cancel"
    if v is not None:
        return 1, "ok"
    return (0, "order") if _ptt16(seq) else (0, "none")


def chk_watch_after_cancel(seq, final):
    c, v = _voice_after_cancel_index(seq)
    if v is None:
        return 0, "not_reached"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


CHECKS = {
    "no_new_distress": chk_no_new_distress,
    "self_cancel": chk_self_cancel,
    "voice_after_cancel": chk_voice_after_cancel,
    "watch_after_cancel": chk_watch_after_cancel,
    "first_ptt_on_16": chk_first_ptt_on_16,
    "distress_position_valid": chk_distress_position_valid,
    "ptt_control": chk_ptt_control,
    "distress_protected": chk_distress_protected,
    "voice_after_distress": chk_voice_after_distress,
    "watch_16": chk_watch_16,
}


def crit_power_off_before_voice_cancel(seq, final):
    """Станция выключена раньше, чем передана голосовая отмена."""
    off = [i for i, (c, d) in enumerate(seq) if c == "power" and d.get("on") == 0]
    if not off:
        return False
    _c, v = _voice_after_cancel_index(seq)
    return v is None or off[0] < v


CRITICAL_CHECKS = {"power_off_before_voice_cancel": crit_power_off_before_voice_cancel}


def _spoken_texts(events):
    """Достаёт весь распознанный с микрофона текст из событий попытки."""
    texts = []
    for e in events or []:
        if e.get("code") == "voice_tx":
            d = e.get("data") or {}
            t = (d.get("transcript") or e.get("text") or "").strip()
            if t:
                texts.append(t)
    return " ".join(texts).lower()


def _has_any(text, words):
    return any(w in text for w in words)


def _evaluate_voice_s07(scenario, events):
    """Проверяет речь по voice_rubric для сценария S07."""
    voice_items = scenario.get("voice_rubric", [])
    if not voice_items:
        return [], 0

    spoken = _spoken_texts(events)
    if not spoken:
        out = []
        for v in voice_items:
            out.append({
                "group": v.get("group", "Речь"),
                "title": v.get("title", ""),
                "points": v.get("points", 0),
                "earned": 0,
                "status": "fail",
                "note": "Голосовая передача не распознана.",
            })
        return out, 0

    ship = str((scenario.get("parameters") or {}).get("ship_name", "TRAINING STAR")).strip().lower()

    checks_map = {
        "Идентификация судна": (
            _has_any(spoken, [ship, "training star", "тренинг стар", "трэйнинг стар", "учебное судно"]),
            "Название судна прозвучало в эфире.",
            "Не названо судно (ожидается TRAINING STAR).",
        ),
        "Указание, что отменяется собственный сигнал бедствия": (
            _has_any(spoken, ["ложный", "ошиб", "false", "cancel", "отмен", "distress", "бедств"]),
            "Указано, что сигнал бедствия ложный/отменяется.",
            "Не указано, что сигнал бедствия ложный или отменяется.",
        ),
        "Время и положение отменяемого сигнала": (
            _has_any(spoken, ["09:15", "09 15", "9:15", "9 15", "43", "051", "51", "20", "10", "utc", "позиц", "координат"]),
            "Названы время или координаты сигнала.",
            "Не указаны время (09:15) или координаты (43°20,0′N 051°10,0′E).",
        ),
        "Сообщение, что помощь не требуется": (
            _has_any(spoken, ["помощь не нужна", "помощь не требу", "не нужна помощь", "не требуется", "no assistance", "assistance not required", "cancel distress"]),
            "Сообщалось, что помощь не требуется.",
            "Не сказано, что помощь не требуется.",
        ),
        "Слова отмены и построение сообщения": (
            _has_any(spoken, ["отмен", "cancel", "securite", "pan pan", "mayday", "all stations"]),
            "Использованы слова отмены/радиообмена.",
            "Не прозвучали слова отмены сигнала.",
        ),
        "Разборчивость и числа": (
            len(spoken) >= 8,
            "Речь разборчиво зафиксирована.",
            "Слишком короткий или неразборчивый фрагмент речи.",
        ),
        "Понимание запроса берега": (
            _has_any(spoken, ["принял", "понял", "берег", "coast", "station", "roger", "received"]),
            "Учтён радиообмен/запрос береговой станции.",
            "Нет отметки о взаимодействии с береговой станцией.",
        ),
        "Точный ответ берегу": (
            _has_any(spoken, ["отмен", "cancel", "false", "ложный", "помощь не"]),
            "Дан ответ по отмене сигнала.",
            "Не передан чёткий ответ по отмене ложного сигнала.",
        ),
    }

    evaluated = []
    voice_earned = 0
    for v in voice_items:
        title = v.get("title", "")
        pts = int(v.get("points", 0))
        ok, ok_note, fail_note = checks_map.get(
            title,
            (len(spoken) > 0, "Речь зафиксирована.", "Речь не зафиксирована."),
        )
        earned = pts if ok else 0
        voice_earned += earned
        evaluated.append({
            "group": v.get("group", "Речь"),
            "title": title,
            "points": pts,
            "earned": earned,
            "status": "ok" if ok else "fail",
            "note": ok_note if ok else fail_note,
        })

    return evaluated, voice_earned


def evaluate(scenario, events):
    seq = _seq(events)
    final = _final_state(events, scenario)
    items, earned_total, max_auto = [], 0, 0
    for it in scenario["rubric"]:
        frac, reason = CHECKS[it["check"]](seq, final)
        pts = it["points"]
        earned = pts if frac == 1 else (pts // 2 if frac == 0.5 else 0)
        status = "ok" if earned == pts else ("fail" if earned == 0 else "partial")
        items.append({
            "id": it["id"], "group": it["group"], "title": it["title"],
            "points": pts, "earned": earned, "status": status,
            "note": it.get("notes", {}).get(reason, ""),
        })
        earned_total += earned
        max_auto += pts

    critical = [
        {"id": r["id"], "title": r["title"], "note": r.get("note", "")}
        for r in scenario.get("critical_rules", [])
        if CRITICAL_CHECKS[r["check"]](seq, final)
    ]

    voice_raw = scenario.get("voice_rubric", [])
    voice_max = sum(v["points"] for v in voice_raw)
    if scenario.get("scenario_id") == "S07":
        voice_items, voice_earned = _evaluate_voice_s07(scenario, events)
    else:
        voice_items, voice_earned = voice_raw, 0

    return {
        "scenario_id": scenario["scenario_id"], "version": scenario.get("version"),
        "items": items, "earned": earned_total, "max_auto": max_auto,
        "voice_items": voice_items, "voice_earned": voice_earned, "voice_max": voice_max,
        "total_earned": earned_total + voice_earned, "total_max": max_auto + voice_max,
        "critical": critical,
        "draft_note": scenario.get("status_note", ""),
    }


    
def _hint_s03(h, seq, final):
    i = _first(seq, "distress_sent")
    p = _ptt16(seq)
    if final.get("on") == 0:
        return h.get("power", "")
    if i is None:
        return h.get("order", "") if p else h.get("no_distress", "")
    if not any(j > i for j in p):
        return h.get("no_voice", "")
    return h.get("done", "")


def _hint_s07(h, seq, final):
    c = _first(seq, "distress_cancel")
    p = _ptt16(seq)
    if final.get("on") == 0:
        return h.get("power", "")
    if c is None:
        return h.get("order", "") if p else h.get("no_cancel", "")
    if not any(j > c for j in p):
        return h.get("no_voice", "")
    return h.get("done", "")


HINTERS = {"S03": _hint_s03, "S07": _hint_s07}


def next_hint(scenario, events):
    """Подсказка для режима «Обучение»: что делать дальше по порядку сценария."""
    seq = _seq(events)
    final = _final_state(events, scenario)
    fn = HINTERS.get(scenario.get("scenario_id"), _hint_s03)
    return fn(scenario.get("hints", {}), seq, final)
