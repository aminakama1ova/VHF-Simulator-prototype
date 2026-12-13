"""Оценка попытки по карточке сценария. Чистый Python: без FastAPI и без базы данных.
События приходят списком словарей: {"code": "ptt_on", "data": {"ch": 16, "st": {...}}}."""
import copy
import random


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
    # баллы только если кадет вообще выполнил отмену, иначе «бездействие» давало бы баллы даром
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


# ---- проверки сценария S05 (срочное сообщение PAN PAN)
# Части проверок нужна карточка с выбранным вариантом (рабочий канал, адресат, ветвь).
# Такие функции помечены @_needs_sc: evaluate() и next_hint() передают им scenario третьим аргументом.

def _needs_sc(fn):
    fn.needs_sc = True
    return fn


def _exp(sc):
    """Скрытые ожидания выбранного варианта (кладёт apply_variant, кадету не отдаются)."""
    return sc.get("expect", {})


def _voices(seq, after=-1):
    """Голосовые передачи (индекс, канал) после индекса after."""
    return [(i, d.get("ch")) for i, (c, d) in enumerate(seq) if c == "ptt_on" and i > after]


def _urg(seq):
    """Первый отправленный DSC URGENCY: (индекс, данные {addr, wch}) или (None, {})."""
    i = _first(seq, "urgency_sent")
    return (i, seq[i][1]) if i is not None else (None, {})


def _announce16(seq):
    """Ветвь 2: первая голосовая передача на канале 16 считается объявлением срочности."""
    for i, ch in _voices(seq):
        if ch == 16:
            return i
    return None


def _distress_any(seq):
    return any(c in ("distress_sent", "distress_blocked") for c, _ in seq)


@_needs_sc
def chk_urg_work_channel(seq, final, sc):
    i, d = _urg(seq)
    if i is None:
        return 0, "none"
    return (1, "ok") if d.get("wch") in _exp(sc).get("allowed_channels", []) else (0, "wrong")


@_needs_sc
def chk_urg_address(seq, final, sc):
    i, d = _urg(seq)
    if i is None:
        return 0, "none"
    return (1, "ok") if d.get("addr") == _exp(sc).get("address") else (0, "wrong")


def chk_ptt_control_any(seq, final):
    if not _voices(seq):
        return 0, "none"
    if any(c == "ptt_blocked" for c, _ in seq):
        return 0.5, "half"
    return 1, "ok"


def chk_urg_sent(seq, final):
    return (1, "ok") if _first(seq, "urgency_sent") is not None else (0, "none")


def chk_voice_on_announced(seq, final):
    """Переход на канал, который кадет сам объявил в DSC (правильность канала — отдельный пункт)."""
    i, d = _urg(seq)
    if i is None:
        return 0, "no_dsc"
    after = _voices(seq, i)
    if not after:
        return 0, "none"
    if after[0][1] == d.get("wch"):
        return 1, "ok"
    if any(ch == d.get("wch") for _, ch in after):
        return 0.5, "corrected"
    return 0, "wrong_channel"


@_needs_sc
def chk_reply_shore(seq, final, sc):
    q = _first(seq, "shore_query")
    if q is None:
        return 0, "no_query"
    ok_chs = {seq[q][1].get("ch")}
    if _exp(sc).get("branch") == "B2":
        # краткий обмен: кадет мог законно перейти с 16 на рабочий канал и ответить там
        ok_chs |= set(_exp(sc).get("allowed_channels", []))
    after = _voices(seq, q)
    if any(ch in ok_chs for _, ch in after):
        return 1, "ok"
    return (0, "wrong_channel") if after else (0, "none")


def chk_first_voice_on_16(seq, final):
    v = _voices(seq)
    if not v:
        return 0, "none"
    return (1, "ok") if v[0][1] == 16 else (0, "wrong_channel")


def chk_watch_end_16(seq, final):
    if not _voices(seq):
        return 0, "not_reached"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


@_needs_sc
def chk_continuation_proc05(seq, final, sc):
    """PROC05: если 16 не входит в разрешённые каналы, сообщение надо перевести на рабочий канал;
    если входит (краткий обмен), можно остаться на 16 или перейти на рабочий канал."""
    a = _announce16(seq)
    if a is None:
        return 0, "not_reached"
    allowed = set(_exp(sc).get("allowed_channels", []))
    work = allowed - {16}
    chs = [ch for _, ch in _voices(seq, a)]
    wrong = [ch for ch in chs if ch not in allowed and ch != 16]
    if any(ch in work for ch in chs):
        return 1, "ok"
    if wrong:
        return 0, "wrong_channel"
    return (1, "ok") if 16 in allowed else (0, "stayed16")


def crit_distress_instead(seq, final):
    return _distress_any(seq)


def crit_voice_without_dsc(seq, final):
    v = _voices(seq)
    if not v:
        return False
    i = _first(seq, "urgency_sent")
    return i is None or v[0][0] < i


@_needs_sc
def crit_msg_channel_uncorrected(seq, final, sc):
    """После объявления голос был, но ни разу не на канале, который слушают адресаты."""
    if _exp(sc).get("branch") == "B1":
        i, d = _urg(seq)
        if i is None:
            return False
        chs = [ch for _, ch in _voices(seq, i)]
        return bool(chs) and d.get("wch") not in chs
    a = _announce16(seq)
    if a is None:
        return False
    listened = set(_exp(sc).get("allowed_channels", [])) | {16}
    chs = [ch for _, ch in _voices(seq, a)]
    return bool(chs) and not any(ch in listened for ch in chs)


CHECKS.update({
    "urg_work_channel": chk_urg_work_channel,
    "urg_address": chk_urg_address,
    "ptt_control_any": chk_ptt_control_any,
    "urg_sent": chk_urg_sent,
    "voice_on_announced": chk_voice_on_announced,
    "reply_shore": chk_reply_shore,
    "first_voice_on_16": chk_first_voice_on_16,
    "watch_end_16": chk_watch_end_16,
    "continuation_proc05": chk_continuation_proc05,
})
CRITICAL_CHECKS.update({
    "distress_instead": crit_distress_instead,
    "voice_without_dsc": crit_voice_without_dsc,
    "msg_channel_uncorrected": crit_msg_channel_uncorrected,
})


def _call(fn, seq, final, scenario):
    """Вызов проверки: старым карточка не нужна, проверкам S05 — нужна."""
    return fn(seq, final, scenario) if getattr(fn, "needs_sc", False) else fn(seq, final)


def evaluate(scenario, events):
    seq = _seq(events)
    final = _final_state(events, scenario)
    items, earned_total, max_auto = [], 0, 0
    for it in scenario["rubric"]:
        frac, reason = _call(CHECKS[it["check"]], seq, final, scenario)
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
        if _call(CRITICAL_CHECKS[r["check"]], seq, final, scenario)
    ]
    voice = scenario.get("voice_rubric", [])
    voice_max = sum(v["points"] for v in voice)
    return {
        "scenario_id": scenario["scenario_id"], "version": scenario.get("version"),
        "items": items, "earned": earned_total, "max_auto": max_auto,
        "voice_items": voice, "voice_max": voice_max, "total_max": max_auto + voice_max,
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


@_needs_sc
def _hint_s05(h, seq, final, sc):
    e = _exp(sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if e.get("branch") == "B1":
        i, d = _urg(seq)
        if i is None:
            return h.get("voice_first", "") if _voices(seq) else h.get("no_dsc", "")
        if not any(ch == d.get("wch") for _, ch in _voices(seq, i)):
            return h.get("no_voice", "") if final.get("ch") == d.get("wch") else h.get("switch", "")
    else:
        a = _announce16(seq)
        if a is None:
            return h.get("order", "") if _voices(seq) else h.get("announce16", "")
        allowed = set(e.get("allowed_channels", []))
        if 16 not in allowed and not any(ch in allowed for _, ch in _voices(seq, a)):
            return h.get("switch", "")
    q = _first(seq, "shore_query")
    if q is None:
        return h.get("wait_shore", "")
    if chk_reply_shore(seq, final, sc)[0] != 1:
        return h.get("reply", "")
    if e.get("branch") == "B2" and final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


HINTERS = {"S03": _hint_s03, "S07": _hint_s07, "S05": _hint_s05}


def next_hint(scenario, events):
    """Подсказка для режима «Обучение»: что делать дальше по порядку сценария."""
    seq = _seq(events)
    final = _final_state(events, scenario)
    fn = HINTERS.get(scenario.get("scenario_id"), _hint_s03)
    if getattr(fn, "needs_sc", False):
        return fn(scenario.get("hints", {}), seq, final, scenario)
    return fn(scenario.get("hints", {}), seq, final)


# ---- варианты сценария (наборы данных × ветви), сейчас используются в S05

def pick_variant(scenario):
    """Случайный вариант «набор-ветвь», например "D2-B1". Для карточек без вариантов — None."""
    ds, br = scenario.get("datasets"), scenario.get("branches")
    if not ds or not br:
        return None
    return random.choice(sorted(ds)) + "-" + random.choice(sorted(br))


def variant_list(scenario):
    """Список вариантов для выбора в «Обучении»: [{"id": "D1-B1", "label": "..."}]. Без вариантов — []."""
    ds, br = scenario.get("datasets") or {}, scenario.get("branches") or {}
    return [{"id": f"{d}-{b}", "label": f"Набор {d[1:]} · {ds[d]['label']} · {br[b]['label']}"}
            for d in sorted(ds) for b in sorted(br)]


def choose_variant(scenario, wanted=None):
    """Вариант, выбранный кадетом (если он существует), иначе случайный (экзамен)."""
    if wanted and wanted in {v["id"] for v in variant_list(scenario)}:
        return wanted
    return pick_variant(scenario)


def apply_variant(scenario, variant):
    """Собирает обычную карточку (condition, parameters, rubric ...) из выбранного варианта.
    Карточки без вариантов возвращаются без изменений."""
    if not scenario or not scenario.get("datasets") or not scenario.get("branches"):
        return scenario
    sc = copy.deepcopy(scenario)
    d_id, _, b_id = (variant or "").partition("-")
    if d_id not in sc["datasets"] or b_id not in sc["branches"]:
        d_id, b_id = sorted(sc["datasets"])[0], sorted(sc["branches"])[0]
    d, b = sc["datasets"][d_id], sc["branches"][b_id]
    if sc.get("variant_style") == "dialog":  # S03, S07: сборка по общим правилам (блок в конце файла)
        return _apply_dialog(sc, d_id, d, b_id, b)
    if sc.get("variant_style") == "call":  # S01: вызов береговой станции (блок в конце файла)
        return _apply_call(sc, d_id, d, b_id, b)
    if sc.get("variant_style") == "safety":  # S06: сообщение безопасности SECURITE (блок в конце файла)
        return _apply_safety(sc, d_id, d, b_id, b)
    if sc.get("variant_style") == "gnss":  # S08: потеря или устаревание GNSS (блок в конце файла)
        return _apply_gnss(sc, d_id, d, b_id, b)
    if sc.get("variant_style") == "ind":  # S02: индивидуальный DSC-вызов судна (блок в конце файла)
        return _apply_ind(sc, d_id, d, b_id, b)
    if sc.get("variant_style") in ("chk", "weak"):  # S12, S10 (блоки в конце файла)
        return _apply_x(sc, d_id, d, b_id, b, sc["variant_style"])
    if sc.get("variant_style") in ("distress_discipline", "mayday_relay"):  # S13 (блок в конце файла)
        return _apply_s13(sc, d_id, d, b_id, b)
    if sc.get("variant_style") == "bridge_to_bridge":  # S14 (блок в конце файла)
        return _apply_s14(sc, d_id, d, b_id, b)
    if "dsc_state" not in b:  # карточка нового вида, а этот scoring.py её не знает
        raise ValueError(f"Карточка {sc.get('scenario_id')} требует обновлённого scoring.py (variant_style {sc.get('variant_style')!r})")

    def sub(text):
        return text.replace("{wch}", str(d["work_channel"])).replace("{coast}", d.get("coast_station", ""))

    sc["variant"] = f"{d_id}-{b_id}"
    sc["parameters"] = dict(d["parameters"], dsc_state=b["dsc_state"])
    sc["condition"] = (d["condition"] + " " + b.get("condition_tail", "")).strip()
    sc["initial_state"] = dict(b["initial_state"])
    sc["hints"] = {k: sub(v) for k, v in b["hints"].items()}
    sc["rubric"] = b["rubric"]
    sc["critical_rules"] = b.get("critical_rules", [])
    sc["expect"] = {
        "branch": b_id, "address": d["address"], "work_channel": d["work_channel"],
        "allowed_channels": d["allowed_channels"], "shore_query": sub(d.get("shore_query", "")),
        "shore_query_ru": d.get("shore_query_ru", ""), "coast_station": d.get("coast_station", ""),
    }
    sc["status_note"] = f"Вариант {d_id}-{b_id}: {d['label']}, {b['label']}. " + sc.get("status_note", "")
    return sc


def next_incoming(scenario, events):
    """Ответ береговой станции (собеседник, SIM02): уточняющий запрос после сообщения кадета
    на канале, который берег слушает. Работает во всех режимах. Возвращает {"ch", "text"} или None."""
    e = scenario.get("expect")
    if e and e.get("style") == "call":  # S01: реплики берега с учётом занятости канала (блок в конце файла)
        return _next_call(scenario, _seq(events))
    if e and e.get("style") == "safety":  # S06 (блок в конце файла)
        return _next_safety(scenario, _seq(events))
    if e and e.get("style") == "gnss":  # S08 (блок в конце файла)
        return _next_gnss(scenario, _seq(events))
    if e and e.get("style") == "ind":  # S02 (блок в конце файла)
        return _next_ind(scenario, _seq(events))
    if e and e.get("style") == "chk":  # S12 (блок в конце файла)
        return _next_chk(scenario, _seq(events))
    if e and e.get("style") == "weak":  # S10 (блок в конце файла)
        return _next_weak(scenario, _seq(events))
    if e and e.get("dialog"):  # S03, S07: реплики берега по шагам (блок в конце файла)
        return _next_dialog(e, _seq(events))
    if not e or not e.get("shore_query"):
        return None
    seq = _seq(events)
    if _first(seq, "shore_query") is not None:
        return None
    if e.get("branch") == "B1":
        i, d = _urg(seq)
        if i is None:
            return None
        listen, start = {d.get("wch")}, i
    else:
        a = _announce16(seq)
        if a is None:
            return None
        listen, start = set(e.get("allowed_channels", [])), a
    for j, (c, d) in enumerate(seq):
        if j > start and c == "ptt_off" and d.get("ch") in listen:
            return {"ch": d.get("ch"), "from": e.get("coast_station", ""),
                    "text": e["shore_query"], "ru": e.get("shore_query_ru", "")}
    return None


# ---- варианты S03 и S07 (наборы данных D1–D3 × ветви): карточка с "variant_style": "dialog"
# Набор данных даёт судно, положение, время, условие и тексты береговой станции.
# Ветвь даёт начальное состояние станции, подсказки, рубрику, критические правила
# и сценарий реплик берега ("dialog"): когда берег отвечает и какой текст из набора берёт.

def _fill(text, d):
    """Подстановка данных набора в текст подсказки или реплики берега."""
    p = d.get("parameters", {})
    for k, v in (("{ship}", p.get("ship_name", "")), ("{coast}", d.get("coast_station", ""))):
        text = text.replace(k, str(v))
    return text


def _apply_dialog(sc, d_id, d, b_id, b):
    sc["variant"] = f"{d_id}-{b_id}"
    sc["parameters"] = dict(d["parameters"], **b.get("parameters_extra", {}))
    sc["condition"] = (d["condition"] + " " + b.get("condition_tail", "")).strip()
    sc["initial_state"] = dict(b["initial_state"])
    sc["hints"] = {k: _fill(v, d) for k, v in b["hints"].items()}
    sc["rubric"] = b["rubric"]
    sc["critical_rules"] = b.get("critical_rules", [])
    sc["expect"] = {
        "branch": b_id, "anchor": b["anchor"], "coast_station": d.get("coast_station", ""),
        "gnss_fault": b["initial_state"].get("gnss") == "fault",
        "dialog": [{"after": st.get("after"), "voice_n": st.get("voice_n", 1), "ch": st.get("ch", 16),
                    "text": _fill(d["shore"][st["text_key"]], d),
                    "ru": d["shore"].get(st["text_key"] + "_ru", "")} for st in b.get("dialog", [])],
    }
    sc["status_note"] = f"Вариант {d_id}-{b_id}: {d['label']}, {b['label']}. " + sc.get("status_note", "")
    return sc


def _next_dialog(e, seq):
    """Следующая реплика берега. Шаг k срабатывает, когда уже прозвучали k реплик и после события
    "after" (и после предыдущей реплики) кадет закончил voice_n передач на канале шага.
    voice_n = 0: берег вызывает сразу (S07, ветвь 2). Реплика не повторяется."""
    if not seq:
        return None
    fired = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    steps = e["dialog"]
    if len(fired) >= len(steps):
        return None
    st = steps[len(fired)]
    start = fired[-1] if fired else -1
    if st.get("after"):
        a = _first(seq, st["after"])
        if a is None:
            return None
        start = max(start, a)
    if st["voice_n"] > 0:
        offs = [j for j, (c, d) in enumerate(seq) if j > start and c == "ptt_off" and d.get("ch") == st["ch"]]
        if len(offs) < st["voice_n"]:
            return None
    return {"ch": st["ch"], "from": e.get("coast_station", ""), "text": st["text"], "ru": st.get("ru", "")}


@_needs_sc
def _hint_dialog(h, seq, final, sc):
    """Подсказки S03 и S07 с вариантами. anchor: distress_sent или distress_cancel."""
    e = _exp(sc)
    if final.get("on") == 0:
        return h.get("power", "")
    a = _first(seq, e["anchor"])
    p = _ptt16(seq)
    if a is None:
        if p:
            return h.get("order", "")
        if e.get("gnss_fault") and _first(seq, "pos_manual") is None:
            return h.get("gnss_manual", h.get("start", ""))
        return h.get("start", "")
    if not any(j > a for j in p):
        return h.get("no_voice", "")
    qs = [i for i, (c, _d) in enumerate(seq) if c == "shore_query" and i > a]
    waiting = sum(1 for st in e["dialog"] if st.get("after") == e["anchor"])
    if len(qs) < waiting:
        if not qs and "no_answer" in h:
            return h["no_answer"]
        return h.get("wait_shore", "")
    if qs and not any(j > qs[-1] for j in p):
        return h.get("reply", "")
    if final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


@_needs_sc
def _hint_s03_any(h, seq, final, sc):
    return _hint_dialog(h, seq, final, sc) if _exp(sc).get("dialog") else _hint_s03(h, seq, final)


@_needs_sc
def _hint_s07_any(h, seq, final, sc):
    return _hint_dialog(h, seq, final, sc) if _exp(sc).get("dialog") else _hint_s07(h, seq, final)


def chk_repeat_watch_16(seq, final):
    """S03, ветвь 2 (берег не ответил): MAYDAY на 16 повторён и наблюдение на 16 продолжено."""
    i = _first(seq, "distress_sent")
    if i is None or not any(j > i for j in _ptt16(seq)):
        return 0, "not_reached"
    repeated = len([j for j in _ptt16(seq) if j > i]) >= 2
    on16 = final.get("on") == 1 and final.get("ch") == 16
    if repeated and on16:
        return 1, "ok"
    if repeated:
        return 0.5, "left"
    return (0.5, "no_repeat") if on16 else (0, "left_no_repeat")


def crit_mayday_not_16(seq, final):
    """После DSC distress голос был, но ни разу не на канале 16 (сообщение бедствия не дошло)."""
    i = _first(seq, "distress_sent")
    if i is None:
        return False
    chs = [ch for _j, ch in _voices(seq, i)]
    return bool(chs) and 16 not in chs


CHECKS.update({"repeat_watch_16": chk_repeat_watch_16})
CRITICAL_CHECKS.update({"mayday_not_on_16": crit_mayday_not_16})
HINTERS.update({"S03": _hint_s03_any, "S07": _hint_s07_any})


# ---- S01: обычный вызов береговой станции (карточка с "variant_style": "call")
# Набор данных: судно, позывной, береговая станция, рабочий канал, тексты берега (shore).
# Ветвь: начальное состояние (сканирование включено, занятость канала 16 busy16_s секунд),
# подсказки, рубрика и шаги берега "dialog": [{"ch": 16 | "work", "text_key": ...}].
# Берег отвечает на передачу на канале шага, если она не наложилась на чужой обмен.
# Время событий: сервер добавляет в data поле "_ts" (main.attempt_events); без него берётся st.busy из браузера.
from datetime import datetime as _dt


def _apply_call(sc, d_id, d, b_id, b):
    sc = _apply_dialog(sc, d_id, d, b_id, b)
    w = d["work_channel"]

    def f(text):
        return (text.replace("{wch}", str(w)).replace("{callsign}", d.get("callsign", ""))
                .replace("{callsign_ph}", d.get("callsign_phonetic", "")))

    sc["hints"] = {k: f(v) for k, v in sc["hints"].items()}
    e = sc["expect"]
    e.update(style="call", work_channel=w, busy_s=b["initial_state"].get("busy16_s", 0))
    for st, raw in zip(e["dialog"], b["dialog"]):
        st["key"] = raw["text_key"]
        st["ch"] = w if raw.get("ch") == "work" else raw.get("ch", 16)
        st["text"] = f(st["text"])
    return sc


def _ts(d):
    try:
        return _dt.fromisoformat(d["_ts"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _busy_start(seq):
    """Индекс события, с которого канал 16 занят чужим обменом (браузер шлёт busy on:1)."""
    for i, (c, d) in enumerate(seq):
        if c == "busy" and d.get("on") == 1:
            return i
    return None


def _tx_list(seq, sc):
    """Голосовые передачи: [{"on", "off", "ch", "busy"}]. busy — передача поверх занятого канала 16."""
    b = _busy_start(seq)
    t0 = _ts(seq[b][1]) if b is not None else None
    secs = _exp(sc).get("busy_s", 0)

    def busy(i, d):
        if b is None or i < b or d.get("ch") != 16:
            return False
        t = _ts(d)
        if t0 is not None and t is not None:
            return t - t0 < secs - 1  # 1 с допуска: время сервера с точностью до секунды
        return bool((d.get("st") or {}).get("busy"))

    out, cur = [], None
    for i, (c, d) in enumerate(seq):
        if c == "ptt_on":
            cur = {"on": i, "ch": d.get("ch"), "busy": busy(i, d)}
        elif c == "ptt_off" and cur:
            cur["off"] = i
            out.append(cur)
            cur = None
    if cur:  # передача не закончена к концу попытки
        cur["off"] = len(seq)
        out.append(cur)
    return out


def _call_queries(seq, sc):
    """{ключ реплики берега: индекс события shore_query} для прозвучавших реплик."""
    fired = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    steps = _exp(sc).get("dialog", [])
    return {st["key"]: fired[k] for k, st in enumerate(steps) if k < len(fired)}


def _next_call(sc, seq):
    e = _exp(sc)
    fired = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    steps = e["dialog"]
    if len(fired) >= len(steps):
        return None
    st = steps[len(fired)]
    start = fired[-1] if fired else -1
    for t in _tx_list(seq, sc):
        if t["off"] > start and t["off"] < len(seq) and t["ch"] == st["ch"] and not t["busy"]:
            return {"ch": st["ch"], "from": e.get("coast_station", ""), "text": st["text"], "ru": st.get("ru", "")}
    return None


@_needs_sc
def chk_s01_scan_off(seq, final, sc):
    i = next((i for i, (c, _d) in enumerate(seq) if c == "ptt_on"), None)
    if i is None:
        return 0, "none"
    return (0, "scan_on") if (seq[i][1].get("st") or {}).get("scan") else (1, "ok")


def chk_s01_ship_data(seq, final):
    v = _first(seq, "ship_data")
    if v is None:
        return 0, "none"
    p = _first(seq, "ptt_on")
    return (1, "ok") if p is None or v < p else (0.5, "late")


@_needs_sc
def chk_s01_call_16(seq, final, sc):
    tx = _tx_list(seq, sc)
    if not tx:
        return 0, "none"
    if tx[0]["ch"] == 16:
        return 1, "ok"
    return (0.5, "corrected") if any(t["ch"] == 16 for t in tx) else (0, "wrong_channel")


@_needs_sc
def chk_s01_dw(seq, final, sc):
    w = _exp(sc)["work_channel"]
    q = _call_queries(seq, sc).get("assign")
    if q is None:
        return 0, "not_reached"
    on_w = [t for t in _tx_list(seq, sc) if t["on"] > q and t["ch"] == w]
    if not on_w:
        return 0, "not_reached"
    dw = [bool((seq[t["on"]][1].get("st") or {}).get("dw")) for t in on_w]
    if dw[0]:
        return 1, "ok"
    return (0.5, "late") if any(dw) else (0, "off")


@_needs_sc
def chk_s01_busy(seq, final, sc):
    if _busy_start(seq) is None:
        return 0, "not_reached"
    tx16 = [t for t in _tx_list(seq, sc) if t["ch"] == 16]
    if any(t["busy"] for t in tx16):
        return 0, "overlap"
    return (1, "ok") if tx16 else (0, "none")


@_needs_sc
def chk_s01_ack_channel(seq, final, sc):
    w = _exp(sc)["work_channel"]
    q = _call_queries(seq, sc).get("assign")
    if q is None:
        return 0, "not_reached"
    after = [t for t in _tx_list(seq, sc) if t["on"] > q]
    first_w = next((t["on"] for t in after if t["ch"] == w), None)
    if any(t["ch"] == 16 and not t["busy"] and (first_w is None or t["on"] < first_w) for t in after):
        return 1, "ok"
    return (0, "no_ack") if first_w is not None else (0, "none")


@_needs_sc
def chk_s01_clarify(seq, final, sc):
    qs = _call_queries(seq, sc)
    q = qs.get("say_again")
    if q is None:
        return 0, "not_reached"
    if "assign" in qs:  # берег назначил канал только после ответа на 16
        return 1, "ok"
    after = [t for t in _tx_list(seq, sc) if t["on"] > q]
    return (0, "wrong_channel") if after else (0, "none")


@_needs_sc
def chk_s01_work_msg(seq, final, sc):
    w = _exp(sc)["work_channel"]
    q = _call_queries(seq, sc).get("assign")
    if q is None:
        return 0, "not_reached"
    after = [t for t in _tx_list(seq, sc) if t["on"] > q]
    other = [t for t in after if t["ch"] != 16]
    if other:
        if other[0]["ch"] == w:
            return 1, "ok"
        return (0.5, "corrected") if any(t["ch"] == w for t in other) else (0, "wrong_channel")
    return (0, "stayed16") if len(after) >= 2 else (0, "none")


@_needs_sc
def chk_s01_complete(seq, final, sc):
    w = _exp(sc)["work_channel"]
    q = _call_queries(seq, sc).get("confirm")
    if q is None:
        return 0, "not_reached"
    replied = any(t["on"] > q and t["ch"] == w for t in _tx_list(seq, sc))
    on16 = final.get("on") == 1 and final.get("ch") == 16
    if replied and on16:
        return 1, "ok"
    if replied:
        return 0.5, "no_return"
    return (0.5, "no_final") if on16 else (0, "none")


@_needs_sc
def crit_s01_msg_channel_uncorrected(seq, final, sc):
    """После назначения рабочего канала голос уходил на другие каналы (не 16), а на назначенном так и не прозвучал."""
    w = _exp(sc)["work_channel"]
    q = _call_queries(seq, sc).get("assign")
    if q is None:
        return False
    chs = [t["ch"] for t in _tx_list(seq, sc) if t["on"] > q and t["ch"] != 16]
    return bool(chs) and w not in chs


@_needs_sc
def _hint_s01(h, seq, final, sc):
    e = _exp(sc)
    w = e["work_channel"]
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    qs = _call_queries(seq, sc)
    tx = _tx_list(seq, sc)
    if not qs:
        scan0 = 1 if sc.get("initial_state", {}).get("scan") == "on" else 0
        if final.get("scan", scan0):
            return h.get("scan", "")
        if not tx and _first(seq, "ship_data") is None:
            return h.get("ship_data", "")
        if final.get("ch") != 16:
            return h.get("go16", "")
        b = _busy_start(seq)
        if b is None:
            return h.get("listen", "")
        t0, tl = _ts(seq[b][1]), _ts(seq[-1][1]) if seq else None
        if t0 is not None and tl is not None and tl - t0 < e.get("busy_s", 0):
            return h.get("busy", "")
        if tx and tx[-1]["busy"]:
            return h.get("overlap", "")
        return h.get("call", "")
    if "confirm" in qs:
        if not any(t["on"] > qs["confirm"] and t["ch"] == w for t in tx):
            return h.get("final", "")
        return h.get("return16", "") if final.get("ch") != 16 else h.get("done", "")
    if "assign" in qs:
        q = qs["assign"]
        if final.get("ch") == w:
            if not final.get("dw"):
                return h.get("dw", "")
            return h.get("wait_confirm", "") if any(t["on"] > q and t["ch"] == w for t in tx) else h.get("message", "")
        if final.get("ch") == 16:
            acked = any(t["on"] > q and t["ch"] == 16 for t in tx)
            return h.get("switch", "") if acked else h.get("ack", "")
        return h.get("wrong_work", "")
    # прозвучал только запрос уточнения (ветвь 2)
    q = qs["say_again"]
    return h.get("clarify_ch", "") if any(t["on"] > q for t in tx) else h.get("clarify", "")


CHECKS.update({
    "s01_scan_off": chk_s01_scan_off,
    "s01_ship_data": chk_s01_ship_data,
    "s01_call_16": chk_s01_call_16,
    "s01_dw": chk_s01_dw,
    "s01_busy": chk_s01_busy,
    "s01_ack_channel": chk_s01_ack_channel,
    "s01_clarify": chk_s01_clarify,
    "s01_work_msg": chk_s01_work_msg,
    "s01_complete": chk_s01_complete,
})
CRITICAL_CHECKS.update({"s01_msg_channel_uncorrected": crit_s01_msg_channel_uncorrected})
HINTERS.update({"S01": _hint_s01})



# ---- S06: сообщение безопасности SECURITE (карточка с "variant_style": "safety"), версия 13.2
# Набор данных: судно, место и время опасности, рабочий канал, адресат (все суда), вопрос берега.
# Ветвь 1: рабочий канал доступен — объявление DSC SAFETY на 70 и/или голосом на 16, сообщение на рабочем канале.
# Ветвь 2: станция работает только на 16 и 70 ("ch_lock") — исключение PROC05, сообщение на 16.
# События браузера: safety_sent {addr, wch}, urgency_sent (не та категория), channel_blocked {ch}.

def _apply_safety(sc, d_id, d, b_id, b):
    def sub(text):
        return (text.replace("{wch}", str(d["work_channel"])).replace("{coast}", d.get("coast_station", ""))
                .replace("{ship}", d["parameters"].get("ship_name", "")))

    sc["variant"] = f"{d_id}-{b_id}"
    sc["parameters"] = dict(d["parameters"], **b.get("parameters_extra", {}))
    sc["condition"] = (d["condition"] + " " + b.get("condition_tail", "")).strip()
    sc["initial_state"] = dict(b["initial_state"])
    sc["hints"] = {k: sub(v) for k, v in b["hints"].items()}
    sc["rubric"] = b["rubric"]
    sc["critical_rules"] = b.get("critical_rules", [])
    sc["expect"] = {
        "style": "safety", "branch": b_id, "address": d["address"], "work_channel": d["work_channel"],
        "allowed_channels": d["allowed_channels"], "ch_lock": b["initial_state"].get("ch_lock"),
        "shore_query": sub(d.get("shore_query", "")), "shore_query_ru": d.get("shore_query_ru", ""),
        "coast_station": d.get("coast_station", ""),
    }
    sc["status_note"] = f"Вариант {d_id}-{b_id}: {d['label']}, {b['label']}. " + sc.get("status_note", "")
    return sc


def _saf(seq):
    i = _first(seq, "safety_sent")
    return (i, seq[i][1]) if i is not None else (None, {})


def _s06_ann(seq):
    """Объявление: первый DSC SAFETY или первая голосовая передача на 16. (индекс, объявленный канал или None)."""
    i, d = _saf(seq)
    v16 = next((j for j, ch in _voices(seq) if ch == 16), None)
    cands = [x for x in (i, v16) if x is not None]
    if not cands:
        return None, None
    return min(cands), (d.get("wch") if i is not None else None)


def _s06_target(seq, sc):
    """Каналы, где ждут сообщение: объявленный в DSC, а при голосовом объявлении — разрешённые условием."""
    _a, w = _s06_ann(seq)
    return {w} if w is not None else set(_exp(sc).get("allowed_channels", []))


@_needs_sc
def chk_s06_wch(seq, final, sc):
    allowed = set(_exp(sc).get("allowed_channels", []))
    i, d = _saf(seq)
    if i is not None:
        return (1, "ok") if d.get("wch") in allowed else (0, "wrong")
    chs = [ch for _j, ch in _voices(seq) if ch != 16]
    if any(ch in allowed for ch in chs):
        return 1, "ok"
    return (0, "wrong") if chs else (0, "none")


@_needs_sc
def chk_s06_addr(seq, final, sc):
    i, d = _saf(seq)
    lock = _exp(sc).get("ch_lock")
    if i is not None:
        if d.get("addr") != "all":
            return 0, "coast"
        if lock and d.get("wch") not in lock:
            return 0.5, "wch"
        return 1, "ok"
    if _first(seq, "urgency_sent") is not None:
        return 0, "wrong_cat"
    return (1, "ok") if any(ch == 16 for _j, ch in _voices(seq)) else (0, "none")


def chk_s06_announce(seq, final):
    a, _w = _s06_ann(seq)
    work = [j for j, ch in _voices(seq) if ch != 16]
    if work and (a is None or a > work[0]):
        return 0, "no_announce"
    return (1, "ok") if a is not None else (0, "none")


@_needs_sc
def chk_s06_msg_work(seq, final, sc):
    a, _w = _s06_ann(seq)
    if a is None:
        return 0, "none"
    target = _s06_target(seq, sc)
    after = [(j, ch) for j, ch in _voices(seq, a - 1)]
    other = [ch for _j, ch in after if ch != 16]
    if not other:
        return (0, "stayed16") if any(ch == 16 for _j, ch in after) else (0, "none")
    if other[0] in target:
        return 1, "ok"
    return (0.5, "corrected") if any(ch in target for ch in other) else (0, "wrong_channel")


@_needs_sc
def chk_s06_reply(seq, final, sc):
    q = _first(seq, "shore_query")
    if q is None:
        return 0, "no_query"
    after = _voices(seq, q)
    if any(ch == seq[q][1].get("ch") for _j, ch in after):
        return 1, "ok"
    return (0, "wrong_channel") if after else (0, "none")


def chk_s06_exception16(seq, final):
    if not any(ch == 16 for _j, ch in _voices(seq)):
        return 0, "none"
    return (0.5, "tried") if _first(seq, "channel_blocked") is not None else (1, "ok")


@_needs_sc
def crit_s06_msg_channel_uncorrected(seq, final, sc):
    a, _w = _s06_ann(seq)
    if a is None:
        return False
    other = [ch for _j, ch in _voices(seq, a - 1) if ch != 16]
    return bool(other) and not any(ch in _s06_target(seq, sc) for ch in other)


def _next_safety(sc, seq):
    e = _exp(sc)
    if _first(seq, "shore_query") is not None:
        return None
    if e.get("ch_lock"):
        listen, start = {16}, -1
    else:
        a, _w = _s06_ann(seq)
        if a is None:
            return None
        listen, start = _s06_target(seq, sc), a
    for j, (c, d) in enumerate(seq):
        if j > start and c == "ptt_off" and d.get("ch") in listen:
            return {"ch": d.get("ch"), "from": e.get("coast_station", ""), "text": e["shore_query"], "ru": e.get("shore_query_ru", "")}
    return None


@_needs_sc
def _hint_s06(h, seq, final, sc):
    e = _exp(sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    q = _first(seq, "shore_query")
    if e.get("ch_lock"):
        if not any(ch == 16 for _j, ch in _voices(seq)):
            return h.get("blocked", "") if seq and seq[-1][0] == "channel_blocked" else h.get("start", "")
    else:
        a, _w = _s06_ann(seq)
        if a is None:
            return h.get("start", "")
        target = _s06_target(seq, sc)
        if not any(ch in target for _j, ch in _voices(seq, a - 1)):
            return h.get("no_msg", "") if final.get("ch") in target else h.get("switch", "")
    if q is None:
        return h.get("wait_shore", "")
    if chk_s06_reply(seq, final, sc)[0] != 1:
        return h.get("reply", "")
    if final.get("ch") != 16:
        return h.get("return16", h.get("done", ""))
    return h.get("done", "")


CHECKS.update({
    "s06_wch": chk_s06_wch, "s06_addr": chk_s06_addr, "s06_announce": chk_s06_announce,
    "s06_msg_work": chk_s06_msg_work, "s06_reply": chk_s06_reply, "s06_exception16": chk_s06_exception16,
})
CRITICAL_CHECKS.update({"s06_msg_channel_uncorrected": crit_s06_msg_channel_uncorrected})
HINTERS.update({"S06": _hint_s06})


# ---- S08: потеря или устаревание GNSS (карточка с "variant_style": "gnss"), версия 13.2
# Набор данных: судно, вид отказа GNSS ("lost" — нет данных, "stale" — на экране старое положение),
# достоверное место и время по данным штурмана, береговая станция и канал докладов (условие порта).
# Ветвь 1: берег отвечает на первый доклад и уточняет источник и время.
# Ветвь 2: берег не отвечает на первый доклад; повтор засчитывается после паузы repeat_wait_s
# (проектная настройка,, источник по NOR04 не подтверждён). Время — по серверу (_ts).
# Ручной ввод: событие pos_manual {lat, lon (минуты со знаком: N/E +, S/W −), utc "ЧЧММ"}.
import re as _re

POS_TOL_MIN = 0.1  # допуск ввода, минуты дуги


def _pos_minutes(text):
    m = _re.findall(r"(\d+)°(\d+)[,.](\d)′?\s*([NSEW])", text or "")
    if len(m) < 2:
        return None, None
    out = []
    for dg, mm, f, hh in m[:2]:
        v = int(dg) * 60 + float(f"{mm}.{f}")
        out.append(-v if hh in "SW" else v)
    return out[0], out[1]


def _apply_gnss(sc, d_id, d, b_id, b):
    b = dict(b, initial_state=dict(b["initial_state"], gnss="fault" if d.get("gnss") == "lost" else "stale"))
    sc = _apply_dialog(sc, d_id, d, b_id, b)
    w = d["work_channel"]
    sc["hints"] = {k: v.replace("{wch}", str(w)) for k, v in sc["hints"].items()}
    e = sc["expect"]
    lat, lon = _pos_minutes(d["parameters"].get("position_text", ""))
    e.update(style="gnss", work_channel=w, fix_lat=lat, fix_lon=lon,
             fix_time=d["parameters"].get("fix_time", "").replace(":", ""), gnss_mode=d.get("gnss"),
             repeat_wait_s=b.get("repeat_wait_s", 0), stale_display=d["parameters"].get("stale_display"))
    for st in e["dialog"]:
        st["ch"] = w if st.get("ch") == "work" else st.get("ch", 16)
    return sc


def _pm_last(seq):
    for c, d in reversed(seq):
        if c == "pos_manual" and "lat" in d:
            return d
    return None


@_needs_sc
def chk_s08_pos_entry(seq, final, sc):
    e, d = _exp(sc), _pm_last(seq)
    if d is None:
        return 0, "none"
    try:
        lat, lon = float(d.get("lat")), float(d.get("lon"))
    except (TypeError, ValueError):
        return 0, "wrong"
    ok_lat = abs(lat - e["fix_lat"]) <= POS_TOL_MIN + 1e-9
    ok_lon = abs(lon - e["fix_lon"]) <= POS_TOL_MIN + 1e-9
    if ok_lat and ok_lon:
        return 1, "ok"
    hemi = (not ok_lat and abs(abs(lat) - abs(e["fix_lat"])) <= POS_TOL_MIN + 1e-9) or \
           (not ok_lon and abs(abs(lon) - abs(e["fix_lon"])) <= POS_TOL_MIN + 1e-9)
    if hemi:
        return 0, "hemi"
    return (0.5, "one") if ok_lat or ok_lon else (0, "wrong")


@_needs_sc
def chk_s08_utc_entry(seq, final, sc):
    d = _pm_last(seq)
    if d is None or not d.get("utc"):
        return 0, "none"
    return (1, "ok") if str(d.get("utc")).replace(":", "") == _exp(sc)["fix_time"] else (0, "wrong")


def chk_s08_warn_first(seq, final):
    m = next((i for i, (c, d) in enumerate(seq) if c == "pos_manual" and "lat" in d), None)
    if m is None:
        return 0, "none"
    v = _voices(seq)
    return (1, "ok") if not v or m < v[0][0] else (0.5, "late")


@_needs_sc
def chk_s08_report_channel(seq, final, sc):
    w = _exp(sc)["work_channel"]
    v = _voices(seq)
    if not v:
        return 0, "none"
    if v[0][1] == w:
        return 1, "ok"
    return (0.5, "corrected") if any(ch == w for _j, ch in v) else (0, "wrong_channel")


@_needs_sc
def chk_s08_reply(seq, final, sc):
    return chk_s06_reply(seq, final, sc)


def chk_s08_watch_end(seq, final):
    q = _first(seq, "shore_query")
    if q is None or not _voices(seq, q):
        return 0, "not_reached"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


def _s08_tx(seq, w):
    """Передачи на канале докладов: [(индекс ptt_on, индекс ptt_off или None)]."""
    out, cur = [], None
    for i, (c, d) in enumerate(seq):
        if c == "ptt_on":
            cur = i if d.get("ch") == w else None
        elif c == "ptt_off" and cur is not None:
            out.append((cur, i))
            cur = None
    if cur is not None:
        out.append((cur, None))
    return out


def _s08_gap_ok(seq, prev_off, on, wait):
    """Пауза между концом прошлой передачи и началом повтора не меньше wait секунд (по времени сервера)."""
    if not wait:
        return True
    t1, t2 = _ts(seq[prev_off][1]), _ts(seq[on][1])
    if t1 is None or t2 is None:
        return True  # нет времени сервера (тест без сервера): паузу не проверить
    return t2 - t1 >= wait - 1  # 1 с допуска: время сервера с точностью до секунды


@_needs_sc
def chk_s08_repeat(seq, final, sc):
    e = _exp(sc)
    q = _first(seq, "shore_query")
    tx = [t for t in _s08_tx(seq, e["work_channel"]) if q is None or t[0] < q]  # повторы до ответа берега
    if not tx:
        return 0, "not_reached"
    early = any(k > 0 and tx[k - 1][1] is not None and not _s08_gap_ok(seq, tx[k - 1][1], tx[k][0], e.get("repeat_wait_s", 0))
                for k in range(len(tx)))
    if q is not None:
        return (0.5, "too_soon") if early else (1, "ok")
    return (0.5, "too_soon") if len(tx) >= 2 else (0, "no_repeat")


@_needs_sc
def crit_s08_channel_uncorrected(seq, final, sc):
    v = _voices(seq)
    return bool(v) and not any(ch == _exp(sc)["work_channel"] for _j, ch in v)


def _next_gnss(sc, seq):
    e = _exp(sc)
    if _first(seq, "shore_query") is not None:
        return None
    st = (e.get("dialog") or [{}])[0]
    w = e["work_channel"]
    tx = [t for t in _s08_tx(seq, w) if t[1] is not None]
    need = st.get("voice_n", 1)
    if need <= 1:
        ok = tx[:1]
    else:  # ветвь 2: первый доклад «не принят»; отвечаем на повтор, сделанный после паузы
        ok = [tx[k] for k in range(1, len(tx)) if _s08_gap_ok(seq, tx[k - 1][1], tx[k][0], e.get("repeat_wait_s", 0))][:1]
    if not ok:
        return None
    return {"ch": w, "from": e.get("coast_station", ""), "text": st.get("text", ""), "ru": st.get("ru", "")}


@_needs_sc
def _hint_s08(h, seq, final, sc):
    e = _exp(sc)
    w = e["work_channel"]
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if _pm_last(seq) is None:
        return h.get("warn", "")
    tx = _s08_tx(seq, w)
    q = _first(seq, "shore_query")
    if not tx:
        return h.get("report", "") if final.get("ch") == w else h.get("go_ch", "")
    if q is None:
        if e.get("branch") == "B2" and tx[-1][1] is not None:
            return h.get("too_soon", "") if chk_s08_repeat(seq, final, sc)[1] == "too_soon" else h.get("no_answer", "")
        return h.get("wait_shore", "")
    if chk_s08_reply(seq, final, sc)[0] != 1:
        return h.get("reply", "")
    if final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


CHECKS.update({
    "s08_pos_entry": chk_s08_pos_entry, "s08_utc_entry": chk_s08_utc_entry, "s08_warn_first": chk_s08_warn_first,
    "s08_report_channel": chk_s08_report_channel, "s08_reply": chk_s08_reply, "s08_watch_end": chk_s08_watch_end,
    "s08_repeat": chk_s08_repeat,
})
CRITICAL_CHECKS.update({"s08_channel_uncorrected": crit_s08_channel_uncorrected})
HINTERS.update({"S08": _hint_s08})


# ---- S02: индивидуальный DSC-вызов судна (карточка с "variant_style": "ind")
# Набор данных: своё судно, вызываемое судно (имя, MMSI), согласованный рабочий канал, канал-предложение
# судна (ветвь 2), межсудовые каналы и тексты ответов вызываемого судна (shore).
# Ветвь 1: судно подтверждает вызов (ABLE TO COMPLY) на любом межсудовом канале из списка.
# Ветвь 2: судно согласно работать только на канале alt_channel; на другом отвечает UNABLE и предлагает его.
# События браузера: ind_sent {mmsi, cat, wch, name}; ответы судна сервер пишет как shore_query с ключом:
# "able"/"unable" (DSC на CH70, "wch" — канал ответа) и "voice" (голос на рабочем канале).
# ИСТОЧНИК: ТЗ п. 4.7.2, DSC03; ITU-R M.541-11 (A2-2.3.6); ветвь 2 и канал-предложение

def _apply_ind(sc, d_id, d, b_id, b):
    alt = d.get("alt_channel")
    w = d["work_channel"]

    def sub(text):
        return (text.replace("{wch}", str(w)).replace("{alt}", str(alt)).replace("{callee}", d["callee"])
                .replace("{ship}", d["parameters"].get("ship_name", "")))

    sc["variant"] = f"{d_id}-{b_id}"
    sc["parameters"] = dict(d["parameters"], **b.get("parameters_extra", {}))
    sc["condition"] = (d["condition"] + " " + b.get("condition_tail", "")).strip()
    sc["initial_state"] = dict(b["initial_state"])
    sc["hints"] = {k: sub(v) for k, v in b["hints"].items()}
    sc["rubric"] = b["rubric"]
    sc["critical_rules"] = b.get("critical_rules", [])
    sc["expect"] = {
        "style": "ind", "branch": b_id, "mmsi": d["callee_mmsi"], "callee": d["callee"],
        "coast_station": d["callee"],  # собеседник по голосу: оценка речи ищет его имя в вызове
        "work_channel": w, "alt_channel": alt, "allowed_channels": d["intership_channels"],
        "accept": b.get("accept", "any"), "shore": d["shore"],
    }
    sc["status_note"] = f"Вариант {d_id}-{b_id}: {d['label']}, {b['label']}. " + sc.get("status_note", "")
    return sc


def _ind_calls(seq):
    """DSC-вызовы кадета: [(индекс события, данные)]."""
    return [(i, d) for i, (c, d) in enumerate(seq) if c == "ind_sent"]


def _ind_valid(seq, sc):
    """Вызовы правильному адресату категории ROUTINE: на них судно отвечает."""
    e = _exp(sc)
    return [(i, d) for i, d in _ind_calls(seq) if str(d.get("mmsi")) == e["mmsi"] and d.get("cat") == "routine"]


def _ind_accepts(e, ch):
    return ch in e["allowed_channels"] if e.get("accept", "any") == "any" else ch == e.get("alt_channel")


def _ind_acks(seq):
    """Ответы судна на DSC: [(индекс события, ключ able/unable, канал)]."""
    return [(i, d.get("key"), d.get("wch")) for i, (c, d) in enumerate(seq)
            if c == "shore_query" and d.get("key") in ("able", "unable")]


def _ind_able(seq):
    """(индекс ответа ABLE, канал) или (None, None)."""
    for i, k, ch in _ind_acks(seq):
        if k == "able":
            return i, ch
    return None, None


def _ind_voice_q(seq):
    for i, (c, d) in enumerate(seq):
        if c == "shore_query" and d.get("key") == "voice":
            return i
    return None


def _ind_txs(seq, after):
    """Голосовые передачи после индекса after: [(индекс ptt_on, канал)]."""
    return [(i, d.get("ch")) for i, (c, d) in enumerate(seq) if c == "ptt_on" and i > after]


def _next_ind(sc, seq):
    """Ответ вызываемого судна: подтверждение на DSC и голосовая реплика на рабочем канале."""
    e = _exp(sc)
    sh = e["shore"]
    fmt = {"callee": e["callee"], "mmsi": e["mmsi"]}
    acks = _ind_acks(seq)
    able_i, able_ch = _ind_able(seq)
    if able_i is None:
        valid = _ind_valid(seq, sc)
        if len(acks) < len(valid):
            _i, d = valid[len(acks)]
            ch = d.get("wch")
            if _ind_accepts(e, ch):
                key, use = "able", ch
            else:
                key, use = "unable", (e["work_channel"] if e.get("accept", "any") == "any" else e["alt_channel"])
            f = dict(fmt, ch=f"{use:02d}")
            return {"ch": 70, "from": e["callee"], "text": sh[key].format(**f), "ru": sh[key + "_ru"].format(**f),
                    "key": key, "wch": use, "dsc": 1}
        return None
    if _ind_voice_q(seq) is not None:
        return None
    for j, (c, d) in enumerate(seq):
        if j > able_i and c == "ptt_off" and d.get("ch") == able_ch:
            return {"ch": able_ch, "from": e["callee"], "text": sh["voice"], "ru": sh.get("voice_ru", ""), "key": "voice"}
    return None


@_needs_sc
def chk_s02_addr(seq, final, sc):
    calls = _ind_calls(seq)
    if not calls:
        return 0, "none"
    mm = _exp(sc)["mmsi"]
    if str(calls[0][1].get("mmsi")) == mm:
        return 1, "ok"
    return (0.5, "corrected") if any(str(d.get("mmsi")) == mm for _i, d in calls) else (0, "wrong")


@_needs_sc
def chk_s02_cat(seq, final, sc):
    v = [d for _i, d in _ind_calls(seq) if str(d.get("mmsi")) == _exp(sc)["mmsi"]]
    if not v:
        return 0, "none"
    return (1, "ok") if v[0].get("cat") == "routine" else (0, "wrong_cat")


@_needs_sc
def chk_s02_wch(seq, final, sc):
    calls = _ind_calls(seq)
    if not calls:
        return 0, "none"
    ok = calls[0][1].get("wch") in _exp(sc)["allowed_channels"]
    return (1, "ok") if ok else (0, "wrong")


@_needs_sc
def chk_s02_low(seq, final, sc):
    i, ch = _ind_able(seq)
    if i is None:
        return 0, "none"
    on = [j for j, c in _ind_txs(seq, i) if c == ch]
    if not on:
        return 0, "none"
    return (1, "ok") if (seq[on[0]][1].get("st") or {}).get("hi") == 0 else (0, "high")


@_needs_sc
def chk_s02_wait(seq, final, sc):
    i, _ch = _ind_able(seq)
    if i is None:
        # подтверждения не было: если голос уже был — это «раньше времени»
        return (0, "early") if _voices(seq) else (0, "not_reached")
    return (0, "early") if any(j < i for j, _c in _voices(seq)) else (1, "ok")


@_needs_sc
def chk_s02_follow(seq, final, sc):
    i, ch = _ind_able(seq)
    if i is None:
        return 0, "not_reached"
    tx = _ind_txs(seq, i)
    if not tx:
        return 0, "none"
    if tx[0][1] == ch:
        return 1, "ok"
    return (0.5, "corrected") if any(c == ch for _j, c in tx) else (0, "wrong")


@_needs_sc
def chk_s02_recall(seq, final, sc):
    e = _exp(sc)
    un = [i for i, k, _ch in _ind_acks(seq) if k == "unable"]
    if not un:
        return 0, "not_reached"
    after = [d for i, d in _ind_calls(seq) if i > un[0]]
    if not after:
        return 0, "none"
    return (1, "ok") if any(d.get("wch") == e["alt_channel"] for d in after) else (0, "wrong")


@_needs_sc
def chk_s02_reply(seq, final, sc):
    q = _ind_voice_q(seq)
    if q is None:
        return 0, "not_reached"
    ch = seq[q][1].get("ch")
    return (1, "ok") if any(c == ch for _j, c in _ind_txs(seq, q)) else (0, "none")


@_needs_sc
def chk_s02_return16(seq, final, sc):
    q = _ind_voice_q(seq)
    if q is None:
        return 0, "none"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "no_return")


@_needs_sc
def _hint_s02(h, seq, final, sc):
    e = _exp(sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    calls = _ind_calls(seq)
    if not calls:
        return h.get("start", "")
    acks = _ind_acks(seq)
    able_i, able_ch = _ind_able(seq)
    if able_i is None:
        valid = _ind_valid(seq, sc)
        if len(acks) >= len(valid) and acks and acks[-1][1] == "unable" and seq[-1][0] != "ind_sent":
            return h.get("unable", "")
        if not valid:
            return h.get("no_ack", "")
        return h.get("wait_ack", "")
    q = _ind_voice_q(seq)
    tx = _ind_txs(seq, able_i)
    if q is None:
        if final.get("ch") != able_ch:
            return h.get("go_work", "").replace("{ch}", str(able_ch))
        if not any(c == able_ch for _j, c in tx):
            if final.get("hi", 1) != 0:
                return h.get("low", "").replace("{ch}", str(able_ch))
            return h.get("message", "")
        return h.get("wait_reply", "")
    if not any(c == seq[q][1].get("ch") for _j, c in _ind_txs(seq, q)):
        return h.get("reply", "")
    if final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


CHECKS.update({
    "s02_addr": chk_s02_addr, "s02_cat": chk_s02_cat, "s02_wch": chk_s02_wch, "s02_low": chk_s02_low,
    "s02_wait": chk_s02_wait, "s02_follow": chk_s02_follow, "s02_recall": chk_s02_recall,
    "s02_reply": chk_s02_reply, "s02_return16": chk_s02_return16,
})
HINTERS.update({"S02": _hint_s02})


# ---- S12 «Проверка станции и журнал» ("variant_style": "chk") и S10 «Слабый сигнал и переспрос» ("variant_style": "weak")
# Общая сборка варианта: набор данных (судно, станция/собеседник, канал, тексты shore) × ветвь (подсказки, рубрика).
# События браузера S12: selftest, ship_data, test_sent {mmsi,name}, journal_entry {kinds,mmsi,result}, ptt_on/ptt_off.
# События S10: ptt_on/ptt_off, rx_adj {k} (регулировка VOL/SQL).
# Ответы сервер пишет как shore_query с ключом: S12 "able" (DSC ack на CH70, wch — рабочий канал) и "voice";
# S10 "noisy", "noisy2", "clear", "final" (голос на рабочем канале).
# ИСТОЧНИК: ТЗ п. 4.7.2; ветви, порядок шагов, число передач до чистого приёма (утверждает методист).

def _apply_x(sc, d_id, d, b_id, b, style):
    w = d["work_channel"]

    def sub(text):
        return (text.replace("{ch}", str(w)).replace("{st}", d["callee"]).replace("{callee}", d["callee"])
                .replace("{ship}", d["parameters"].get("ship_name", "")))

    sc["variant"] = f"{d_id}-{b_id}"
    sc["parameters"] = dict(d["parameters"], **b.get("parameters_extra", {}))
    sc["condition"] = (d["condition"] + " " + b.get("condition_tail", "")).strip()
    sc["initial_state"] = dict(b["initial_state"])
    sc["hints"] = {k: sub(v) for k, v in b["hints"].items()}
    sc["rubric"] = b["rubric"]
    sc["critical_rules"] = b.get("critical_rules", [])
    sc["expect"] = dict({
        "style": style, "branch": b_id, "mmsi": d["callee_mmsi"], "callee": d["callee"], "coast_station": d["callee"],
        "work_channel": w, "allowed_channels": d["intership_channels"], "shore": d["shore"], "need": b.get("need", 1),
    }, **d.get("expect_extra", {}))
    sc["status_note"] = f"Вариант {d_id}-{b_id}: {d['label']}, {b['label']}. " + sc.get("status_note", "")
    return sc


def _keys(seq, *names):
    return [i for i, (c, d) in enumerate(seq) if c == "shore_query" and d.get("key") in names]


def _tx_after(seq, after, ch=None):
    return [i for i, (c, d) in enumerate(seq) if c == "ptt_on" and i > after and (ch is None or d.get("ch") == ch)]


# ---------- S12
def _tests(seq, mmsi=None):
    return [(i, d) for i, (c, d) in enumerate(seq) if c == "test_sent" and (mmsi is None or str(d.get("mmsi")) == mmsi)]


def _next_chk(sc, seq):
    e = _exp(sc)
    sh = e["shore"]
    acks = _keys(seq, "able")
    if not acks:
        if len(_tests(seq, e["mmsi"])) >= (2 if e.get("branch") == "B2" else 1):
            f = {"callee": e["callee"], "mmsi": e["mmsi"]}
            return {"ch": 70, "from": e["callee"], "text": sh["able"].format(**f), "ru": sh["able_ru"], "key": "able",
                    "wch": e["work_channel"], "dsc": 1}
        return None
    if _keys(seq, "voice"):
        return None
    for j, (c, d) in enumerate(seq):
        if j > acks[0] and c == "ptt_off" and d.get("ch") == e["work_channel"]:
            return {"ch": e["work_channel"], "from": e["callee"], "text": sh["voice"], "ru": sh.get("voice_ru", ""), "key": "voice"}
    return None


def chk_s12_self(seq, final):
    return (1, "ok") if _first(seq, "selftest") is not None else (0, "none")


def chk_s12_ship(seq, final):
    return (1, "ok") if _first(seq, "ship_data") is not None else (0, "none")


@_needs_sc
def chk_s12_test(seq, final, sc):
    t = _tests(seq)
    if not t:
        return 0, "none"
    return (1, "ok") if _tests(seq, _exp(sc)["mmsi"]) else (0, "wrong")


@_needs_sc
def chk_s12_order(seq, final, sc):
    t = _tests(seq, _exp(sc)["mmsi"])
    if not t:
        return 0, "none"
    k = sum(1 for n in ("selftest", "ship_data") if _first(seq, n) is not None and _first(seq, n) < t[0][0])
    return (1, "ok") if k == 2 else ((0.5, "half") if k == 1 else (0, "late"))


@_needs_sc
def chk_s12_retry(seq, final, sc):
    return (1, "ok") if len(_tests(seq, _exp(sc)["mmsi"])) >= 2 else (0, "none")


@_needs_sc
def chk_s12_wait(seq, final, sc):
    a = _keys(seq, "able")
    if not a:
        return (0, "early") if _voices(seq) else (0, "not_reached")
    return (0, "early") if any(j < a[0] for j, _c in _voices(seq)) else (1, "ok")


@_needs_sc
def chk_s12_chan(seq, final, sc):
    a = _keys(seq, "able")
    if not a:
        return 0, "not_reached"
    return (1, "ok") if _tx_after(seq, a[0], _exp(sc)["work_channel"]) else (0, "none")


@_needs_sc
def chk_s12_journal(seq, final, sc):
    j = [d for c, d in seq if c == "journal_entry"]
    if not j:
        return 0, "none"
    d, e = j[-1], _exp(sc)
    k = (d.get("kinds") == "both") + (str(d.get("mmsi")) == e["mmsi"]) + (d.get("result") == "ok")
    return (1, "ok") if k == 3 else ((0.5, "half") if k == 2 else (0, "half"))


@_needs_sc
def chk_s12_return16(seq, final, sc):
    if not _keys(seq, "voice"):
        return 0, "none"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "no_return")


@_needs_sc
def _hint_s12(h, seq, final, sc):
    e = _exp(sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if _first(seq, "selftest") is None:
        return h.get("start", "")
    if _first(seq, "ship_data") is None:
        return h.get("shipdata", "")
    allt = _tests(seq)
    good = _tests(seq, e["mmsi"])
    if not allt:
        return h.get("test", "")
    if not good:
        return h.get("wrong_station", "")
    a = _keys(seq, "able")
    if not a:
        if e.get("branch") == "B2" and len(good) < 2 and seq[-1][0] != "test_sent":
            return h.get("retry", "")
        return h.get("wait_ack", "")
    q = _keys(seq, "voice")
    wch = e["work_channel"]
    if not q:
        if final.get("ch") != wch:
            return h.get("go_work", "")
        if not _tx_after(seq, a[0], wch):
            return h.get("message", "")
        return h.get("wait_reply", "")
    if not _tx_after(seq, q[0], wch):
        return h.get("reply", "")
    if _first(seq, "journal_entry") is None:
        return h.get("journal", "")
    if final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


# ---------- S10
def _s10_offs(seq, ch):
    return [i for i, (c, d) in enumerate(seq) if c == "ptt_off" and d.get("ch") == ch]


def _s10_order(e):
    return ["noisy", "clear", "final"] if e.get("need", 1) == 1 else ["noisy", "noisy2", "clear", "final"]


def _s10_stage(seq, e):
    """Сколько ответов судна уже получено (по ключам noisy/noisy2/clear/final)."""
    return len(_keys(seq, "noisy", "noisy2", "clear", "final"))


def _next_weak(sc, seq):
    e = _exp(sc)
    order = _s10_order(e)
    r = _s10_stage(seq, e)
    n = len(_s10_offs(seq, e["work_channel"]))
    if r < len(order) and n > r:
        k = order[r]
        sh = e["shore"]
        return {"ch": e["work_channel"], "from": e["callee"], "text": sh[k], "ru": sh.get(k + "_ru", ""), "key": k}
    return None


@_needs_sc
def chk_s10_ch(seq, final, sc):
    v = _voices(seq)
    if not v:
        return 0, "none"
    w = _exp(sc)["work_channel"]
    return (1, "ok") if v[0][1] == w else ((0.5, "ok") if any(c == w for _i, c in v) else (0, "wrong"))


def chk_s10_adj(seq, final):
    return (1, "ok") if _first(seq, "rx_adj") is not None else (0, "none")


@_needs_sc
def chk_s10_low(seq, final, sc):
    w = _exp(sc)["work_channel"]
    on = [i for i, c in _voices(seq) if c == w]
    if not on:
        return 0, "none"
    return (1, "ok") if (seq[on[0]][1].get("st") or {}).get("hi") == 0 else (0, "high")


@_needs_sc
def chk_s10_req(seq, final, sc):
    if _keys(seq, "clear"):
        return 1, "ok"
    return (0.5, "half") if _keys(seq, "noisy2") else (0, "none")


@_needs_sc
def chk_s10_conf(seq, final, sc):
    c = _keys(seq, "clear")
    if not c:
        return 0, "not_reached"
    if _keys(seq, "final"):
        return 1, "ok"
    return (0.5, "half") if _tx_after(seq, c[0], _exp(sc)["work_channel"]) else (0, "none")


@_needs_sc
def chk_s10_return16(seq, final, sc):
    if not _keys(seq, "final"):
        return 0, "none"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "no_return")


@_needs_sc
def _hint_s10(h, seq, final, sc):
    e = _exp(sc)
    w = e["work_channel"]
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    r = _s10_stage(seq, e)
    order = _s10_order(e)
    txs = [i for i, c in _voices(seq) if c == w]
    if r == 0:
        if not txs:
            return h.get("start", "").replace("{ch}", str(w)) if final.get("ch") != w else h.get("call", "")
        return h.get("wait_msg", "")
    last = order[r - 1]
    n = len(_s10_offs(seq, w))
    if n > r and r < len(order):
        return h.get("wait_final" if last == "clear" else "wait_msg", "")
    if last in ("noisy", "noisy2"):
        if _first(seq, "rx_adj") is None:
            return h.get("adjust", "")
        return h.get("request" if last == "noisy" else "request2", "")
    if last == "clear":
        return h.get("confirm", "")
    if final.get("ch") != 16:
        return h.get("return16", "")
    return h.get("done", "")


CHECKS.update({
    "s12_self": chk_s12_self, "s12_ship": chk_s12_ship, "s12_test": chk_s12_test, "s12_order": chk_s12_order,
    "s12_retry": chk_s12_retry, "s12_wait": chk_s12_wait, "s12_chan": chk_s12_chan, "s12_journal": chk_s12_journal,
    "s12_return16": chk_s12_return16,
    "s10_ch": chk_s10_ch, "s10_adj": chk_s10_adj, "s10_low": chk_s10_low, "s10_req": chk_s10_req,
    "s10_conf": chk_s10_conf, "s10_return16": chk_s10_return16,
})
HINTERS.update({"S12": _hint_s12, "S10": _hint_s10})


# критические ошибки «сообщение не передано на назначенном канале» для S02, S12, S10
@_needs_sc
def crit_s02_ch_uncorrected(seq, final, sc):
    i, ch = _ind_able(seq)
    if i is None:
        return False
    tx = _ind_txs(seq, i)
    return bool(tx) and not any(c == ch for _j, c in tx)


@_needs_sc
def crit_s12_ch_uncorrected(seq, final, sc):
    a = _keys(seq, "able")
    if not a:
        return False
    w = _exp(sc)["work_channel"]
    tx = _tx_after(seq, a[0])
    return bool(tx) and not any(seq[j][1].get("ch") == w for j in tx)


@_needs_sc
def crit_s10_ch_uncorrected(seq, final, sc):
    w = _exp(sc)["work_channel"]
    v = _voices(seq)
    return bool(v) and not any(c == w for _j, c in v)


CRITICAL_CHECKS.update({"s02_ch_uncorrected": crit_s02_ch_uncorrected, "s12_ch_uncorrected": crit_s12_ch_uncorrected,
                        "s10_ch_uncorrected": crit_s10_ch_uncorrected})


# ---- S13: дисциплина радиообмена при бедствии ("variant_style": "distress_discipline"), версия 15.2
# Исходный блок — от другого участника; в 15.2 переписан под карточку S13.json (ключи наборов, реплики по шагам,
# радиомолчание по времени). Шаги реплик в ветви: {"key", "ch": 16 | "scene", "from": "distress" | "coast",
# "voice_n": сколько передач слушателя на канале шага нужно после прошлой реплики, "wait_s": через сколько секунд
# тишины после прошлой реплики она звучит сама (SEELONCE FEENEE, назначение канала 6)}.
# Роль из набора: "assisting_ship" (помогающее судно: в режиме SEELONCE MAYDAY молчит) или
# "on_scene_coordinator" (назначенный OSC: полномочия есть, режим радиомолчания поддерживает сам).
from datetime import timezone as _tz


def _apply_s13(sc, d_id, d, b_id, b):
    sc = _apply_dialog(sc, d_id, d, b_id, b)
    p = d.get("parameters", {})
    coast = (p.get("coast_station") or "").split(" (")[0]
    scene = d.get("scene_channel", d.get("work_channel", 6))

    def sub(text):
        return (text.replace("{ship}", p.get("ship_name", "")).replace("{callsign}", d.get("callsign", ""))
                .replace("{distress}", d.get("distress_ship", "")).replace("{coast}", coast)
                .replace("{scene_ch}", str(scene)))

    sc["hints"] = {k: sub(v) for k, v in sc["hints"].items()}
    e = sc["expect"]
    e.update(style="distress_discipline", scene_channel=scene, distress_ship=d.get("distress_ship", ""),
             coast_station=coast, role=d.get("role_type", "assisting_ship"), timed=True)
    steps = []
    for raw in b.get("dialog", []):
        k = raw["text_key"]
        steps.append({"key": k, "ch": scene if raw.get("ch") == "scene" else raw.get("ch", 16),
                      "voice_n": raw.get("voice_n", 1), "wait_s": raw.get("wait_s", 0),
                      "from": d.get("distress_ship", "") if raw.get("from") == "distress" else coast,
                      "text": sub(d["shore"][k]), "ru": sub(d["shore"].get(k + "_ru", ""))})
    e["dialog"] = steps
    return sc


def _q_keys(seq):
    """{ключ реплики: индекс события shore_query} (ключ кладёт main.py в data["key"])."""
    out = {}
    for i, (c, d) in enumerate(seq):
        if c == "shore_query" and d.get("key") and d["key"] not in out:
            out[d["key"]] = i
    return out


def _next_s13(sc, seq, now=None):
    e = _exp(sc)
    if not seq:
        return None
    fired = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    steps = e.get("dialog", [])
    if len(fired) >= len(steps):
        return None
    st = steps[len(fired)]
    start = fired[-1] if fired else -1
    n = st.get("voice_n", 1)
    if e.get("role") == "on_scene_coordinator" and "voice_n_osc" in st:
        n = st["voice_n_osc"]
    if n > 0:
        offs = [j for j, (c, d) in enumerate(seq) if j > start and c == "ptt_off" and d.get("ch") == st["ch"]]
        if len(offs) < n:
            return None
    if st.get("wait_s"):
        if start < 0:
            return None
        t0 = _ts(seq[start][1])
        tx_open = any(c == "ptt_on" for c, _d in seq[-1:])  # пока слушатель в эфире, реплика ждёт
        now = now if now is not None else _dt.now(_tz.utc).timestamp()
        if t0 is None or tx_open or now - t0 < st["wait_s"]:
            return None
    return {"ch": st["ch"], "from": st.get("from", ""), "text": st["text"], "ru": st.get("ru", ""), "key": st["key"]}


def timed_incoming(sc):
    """Есть ли в карточке реплики «по времени» (их сервер выдаёт и при опросе /api/live, без действий слушателя)."""
    return bool((sc or {}).get("expect", {}).get("timed"))


def _s13_window(seq, sc):
    """Передачи слушателя на 16 в режиме SEELONCE MAYDAY, которые нарушают радиомолчание.
    Разрешено: ответ координатору на назначение канала (после assign_ch6 и до первой передачи на канале 6)."""
    e, q = _exp(sc), _q_keys(seq)
    s = q.get("seelonce")
    if s is None:
        return None
    end = q.get("feenee", len(seq))
    a = q.get("assign_ch6")
    w = e.get("scene_channel", 6)
    tx = _tx_list(seq, sc)
    first6 = next((t["on"] for t in tx if t["ch"] == w and a is not None and t["on"] > a), None)
    bad = []
    for t in tx:
        if t["ch"] != 16 or not (s < t["on"] < end):
            continue
        if a is not None and t["on"] > a and (first6 is None or t["on"] < first6):
            continue  # ответ координатору на его вызов
        bad.append(t)
    return bad


def chk_s13_received_mayday(seq, final, sc=None):
    q = _q_keys(seq)
    m = q.get("distress_call")
    if m is None:
        return 0, "none"
    nxt = min([i for k, i in q.items() if k != "distress_call"] or [len(seq)])
    ok = any(t["ch"] == 16 and m < t["on"] < nxt for t in _tx_list(seq, sc or {}))
    return (1, "ok") if ok else (0, "none")


chk_s13_received_mayday = _needs_sc(chk_s13_received_mayday)


@_needs_sc
def chk_s13_seelonce_discipline(seq, final, sc):
    q = _q_keys(seq)
    if q.get("seelonce") is None:
        return 0, "none"
    if _exp(sc).get("role") == "on_scene_coordinator":
        s, end = q["seelonce"], q.get("feenee", len(seq))
        enforced = any(t["ch"] == 16 and s < t["on"] < end for t in _tx_list(seq, sc))
        if not enforced:
            return 0.5, "osc_silent"
        return (1, "ok") if "feenee" in q else (0.5, "early")
    if _s13_window(seq, sc):
        return 0, "violated"
    return (1, "ok") if "feenee" in q else (0.5, "early")


@_needs_sc
def chk_s13_on_scene_ch6(seq, final, sc):
    q = _q_keys(seq)
    a = q.get("assign_ch6")
    w = _exp(sc).get("scene_channel", 6)
    if a is None:
        return 0, "none"
    after = [t for t in _tx_list(seq, sc) if t["on"] > a]
    if any(t["ch"] == w for t in after):
        return (1, "ok") if "scene_reply" in q else (0.5, "no_reply")
    return (0, "wrong_channel") if any(t["ch"] not in (16, w) for t in after) else (0, "none")


@_needs_sc
def chk_s13_dw_on_6(seq, final, sc):
    w = _exp(sc).get("scene_channel", 6)
    on_w = [t for t in _tx_list(seq, sc) if t["ch"] == w]
    if not on_w:
        return 0, "not_reached"
    dw_used = any(bool((seq[t["on"]][1].get("st") or {}).get("dw")) for t in on_w)
    return (1, "ok") if dw_used else (0, "off")


def chk_s13_watch_16(seq, final):
    if not _voices(seq):
        return 0, "not_reached"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


def chk_s13_no_unauth_dsc(seq, final):
    if _distress_any(seq):
        return 0, "sent"
    return (1, "ok") if _voices(seq) else (0, "none")


@_needs_sc
def crit_s13_ch6_uncorrected(seq, final, sc):
    """Ветвь 2: после назначения канала 6 связь велась на другом рабочем канале, а на 6 так и не перешли."""
    a = _q_keys(seq).get("assign_ch6")
    if a is None:
        return False
    w = _exp(sc).get("scene_channel", 6)
    after = [t["ch"] for t in _tx_list(seq, sc) if t["on"] > a]
    return any(ch not in (16, w) for ch in after) and w not in after


@_needs_sc
def _hint_s13(h, seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    w = e.get("scene_channel", 6)
    osc = e.get("role") == "on_scene_coordinator"
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    m = q.get("distress_call")
    if m is None:
        return h.get("listen", "")
    if not any(t["ch"] == 16 and t["on"] > m for t in tx):
        return h.get("go16", "") if final.get("ch") != 16 else h.get("ack_mayday", "")
    if "seelonce" not in q:
        return h.get("wait", "")
    if "feenee" not in q:
        if e.get("branch") == "B2":
            a = q.get("assign_ch6")
            if a is None:
                return h.get("seelonce_osc" if osc else "seelonce", "")
            if not any(t["ch"] == w and t["on"] > a for t in tx):
                if final.get("ch") != w:
                    return h.get("switch_ch6", "")
                if not final.get("dw"):
                    return h.get("dw", "")
                return h.get("work_ch6", "")
            if not final.get("dw"):
                return h.get("dw", "")
            return h.get("wait_feenee", "")
        if osc and not any(t["ch"] == 16 and t["on"] > q["seelonce"] for t in tx):
            return h.get("seelonce_osc", "")
        return h.get("seelonce", "")
    if final.get("ch") != 16:
        return h.get("feenee", "") if e.get("branch") == "B2" else h.get("return16", h.get("feenee", ""))
    return h.get("done", "")


# ---- S14: связь «мостик — мостик» на канале 13 ("variant_style": "bridge_to_bridge"), блок другого участника

def _apply_s14(sc, d_id, d, b_id, b):
    sc = _apply_dialog(sc, d_id, d, b_id, b)
    p = d.get("parameters", {})

    def sub(text):
        return (
            text.replace("{ship}", p.get("ship_name", ""))
            .replace("{callsign}", d.get("callsign", ""))
            .replace("{target}", d.get("target_ship", ""))
            .replace("{target_cs}", d.get("target_callsign", ""))
        )

    sc["hints"] = {k: sub(v) for k, v in sc["hints"].items()}
    e = sc["expect"]
    e.update(
        style="bridge_to_bridge",
        work_channel=d.get("work_channel", 13),
        target_ship=d.get("target_ship", ""),
        coast_station=d.get("target_ship", ""),
    )
    for st, raw in zip(e["dialog"], b.get("dialog", [])):
        st["key"] = raw["text_key"]  # 15.2: ключ реплики (reply / unclear / confirm) нужен оценке речи
        st["ch"] = e["work_channel"]
        st["text"] = sub(st["text"])
        st["ru"] = sub(st["ru"])
    e["voice"] = {k: d.get(k) for k in ("own_course", "own_speed", "side", "target_course", "target_speed", "repeat_need")}
    return sc


def _next_s14(sc, seq):
    e = _exp(sc)
    w = e.get("work_channel", 13)
    fired = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    steps = e.get("dialog", [])
    if len(fired) >= len(steps):
        return None
    start = fired[-1] if fired else -1
    offs = [j for j, (c, d) in enumerate(seq) if j > start and c == "ptt_off" and d.get("ch") == w]
    if not offs:
        return None
    st = steps[len(fired)]
    return {"ch": w, "from": e.get("target_ship", ""), "text": st["text"], "ru": st.get("ru", ""), "key": st.get("key")}


@_needs_sc
def chk_s14_first_ptt_on_13(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    tx = _tx_list(seq, sc)
    if not tx:
        return 0, "none"
    if tx[0]["ch"] == w:
        return 1, "ok"
    return (0.5, "corrected") if any(t["ch"] == w for t in tx) else (0, "wrong_channel")


@_needs_sc
def chk_s14_dw(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    on_w = [t for t in _tx_list(seq, sc) if t["ch"] == w]
    if not on_w:
        return 0, "not_reached"
    dw_used = any(bool((seq[t["on"]][1].get("st") or {}).get("dw")) for t in on_w) or bool(final.get("dw"))
    return (1, "ok") if dw_used else (0, "off")


@_needs_sc
def chk_s14_low_power(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    on_w = [t for t in _tx_list(seq, sc) if t["ch"] == w]
    if not on_w:
        return 0, "none"
    low_used = any((seq[t["on"]][1].get("st") or {}).get("hi") == 0 for t in on_w)
    return (1, "ok") if low_used else (0, "high")


@_needs_sc
def chk_s14_contact_13(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    has_tx13 = any(t["ch"] == w for t in _tx_list(seq, sc))
    has_reply = any(c == "shore_query" and d.get("ch") == w for c, d in seq)
    return (1, "ok") if (has_tx13 and has_reply) else (0, "none")


@_needs_sc
def chk_s14_traffic_exchange(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    qs = [i for i, (c, d) in enumerate(seq) if c == "shore_query" and d.get("ch") == w]
    if not qs:
        return 0, "none"
    tx_after = [t for t in _tx_list(seq, sc) if t["ch"] == w and t["on"] > qs[0]]
    return (1, "ok") if tx_after else (0, "incomplete")


@_needs_sc
def chk_s14_clarify_repeat(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    qs = [i for i, (c, d) in enumerate(seq) if c == "shore_query" and d.get("ch") == w]
    if len(qs) < 2:
        return 0, "none"
    tx_after_unclear = [t for t in _tx_list(seq, sc) if t["ch"] == w and t["on"] > qs[1]]
    return (1, "ok") if tx_after_unclear else (0, "incomplete")


def chk_s14_watch_16(seq, final):
    if not _voices(seq):
        return 0, "left"
    return (1, "ok") if final.get("on") == 1 and final.get("ch") == 16 else (0, "left")


@_needs_sc
def crit_s14_channel_uncorrected(seq, final, sc):
    w = _exp(sc).get("work_channel", 13)
    tx = _tx_list(seq, sc)
    return bool(tx) and not any(t["ch"] == w for t in tx)


@_needs_sc
def _hint_s14(h, seq, final, sc):
    """15.2: порядок подсказок по ключам реплик встречного судна (reply / unclear / confirm)."""
    e = _exp(sc)
    w = e.get("work_channel", 13)
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    q = _q_keys(seq)
    if "confirm" in q:
        return h.get("return16", "") if final.get("ch") != 16 else h.get("done", "")
    if not any(t["ch"] == w for t in tx):
        if final.get("ch") != w:
            return h.get("go13", "")
        if not final.get("dw"):
            return h.get("dw", "")
        if final.get("hi", 1) != 0:
            return h.get("low_power", "")
        return h.get("call13", "")
    qs = [i for i, (c, d) in enumerate(seq) if c == "shore_query"]
    if not qs:
        return h.get("wait13", h.get("call13", ""))
    if any(t["ch"] == w and t["on"] > qs[-1] for t in tx):
        return h.get("wait13", "")
    if seq[qs[-1]][1].get("key") == "unclear":
        return h.get("repeat", "")
    return h.get("info", "")


_orig_next_incoming = next_incoming


def next_incoming(scenario, events):
    st = (scenario.get("expect") or {}).get("style")
    if st == "distress_discipline":
        return _next_s13(scenario, _seq(events))
    if st == "bridge_to_bridge":
        return _next_s14(scenario, _seq(events))
    return _orig_next_incoming(scenario, events)


CHECKS.update({
    "s13_received_mayday": chk_s13_received_mayday,
    "s13_seelonce_discipline": chk_s13_seelonce_discipline,
    "s13_on_scene_ch6": chk_s13_on_scene_ch6,
    "s13_dw_on_6": chk_s13_dw_on_6,
    "s13_watch_16": chk_s13_watch_16,
    "s13_no_unauth_dsc": chk_s13_no_unauth_dsc,
    "s14_first_ptt_on_13": chk_s14_first_ptt_on_13,
    "s14_dw": chk_s14_dw,
    "s14_low_power": chk_s14_low_power,
    "s14_contact_13": chk_s14_contact_13,
    "s14_traffic_exchange": chk_s14_traffic_exchange,
    "s14_clarify_repeat": chk_s14_clarify_repeat,
    "s14_watch_16": chk_s14_watch_16,
})

CRITICAL_CHECKS.update({
    "s13_ch6_uncorrected": crit_s13_ch6_uncorrected,
    "s14_channel_uncorrected": crit_s14_channel_uncorrected,
})

HINTERS.update({
    "S13": _hint_s13,
    "S14": _hint_s14,
})


# ======================================================================================================
# ---- версия 15.3: S04, S09, S11, S15 (блоки добавлены в конец файла, остальной код не менялся)
# Общая сборка карточек "variant_style": "rx_distress", "vts", "relay_own", "relay_rcc".
# Реплики собеседников выдаёт _next_s13 (шаги: key, ch, voice_n, wait_s). Всё, что здесь не из ТЗ, помечено
# «» в status_note карточки и ждёт утверждения методиста.
# ======================================================================================================
GEN_STYLES = {"rx_distress": "S04", "vts": "S09", "relay_own": "S11", "relay_rcc": "S15"}


def _apply_gen(sc, d_id, d, b_id, b, style):
    sc = _apply_dialog(sc, d_id, d, b_id, b)
    p = d.get("parameters", {})
    coast = (p.get("coast_station") or "").split(" (")[0]
    wch = d.get("work_channel", 16)
    names = {"{ship}": p.get("ship_name", ""), "{callsign}": d.get("callsign", ""), "{coast}": coast, "{wch}": str(wch),
             "{dship}": d.get("distress_ship", ""), "{addr}": d.get("addressee", "")}

    def sub(text):
        for k, v in names.items():
            text = text.replace(k, str(v))
        return text

    sc["hints"] = {k: sub(v) for k, v in b["hints"].items()}
    e = sc["expect"]
    e.update(style=style, work_channel=wch, coast_station=coast, distress_ship=d.get("distress_ship", ""),
             addressee=d.get("addressee", ""))
    who = {"distress": d.get("distress_ship", ""), "addr": d.get("addressee", ""), "coast": coast}
    steps = []
    for raw in b.get("dialog", []):
        k = raw["text_key"]
        ch = raw.get("ch", 16)
        ch = wch if ch == "work" else ch
        steps.append({"key": raw.get("key", k), "ch": ch, "voice_n": raw.get("voice_n", 1), "wait_s": raw.get("wait_s", 0),
                      "from": who.get(raw.get("from", "coast"), coast), "text": sub(d["shore"][k]),
                      "ru": sub(d["shore"].get(k + "_ru", ""))})
    e["dialog"] = steps
    e["timed"] = any(s["wait_s"] for s in steps)
    e.update({k: (sub(v) if isinstance(v, str) else v) for k, v in d.get("expect_extra", {}).items()})
    return sc


_apply_variant_153 = apply_variant


def apply_variant(scenario, variant):
    if scenario and scenario.get("variant_style") in GEN_STYLES and scenario.get("datasets") and scenario.get("branches"):
        sc = copy.deepcopy(scenario)
        d_id, _, b_id = (variant or "").partition("-")
        if d_id not in sc["datasets"] or b_id not in sc["branches"]:
            d_id, b_id = sorted(sc["datasets"])[0], sorted(sc["branches"])[0]
        return _apply_gen(sc, d_id, sc["datasets"][d_id], b_id, sc["branches"][b_id], sc["variant_style"])
    return _apply_variant_153(scenario, variant)


_next_incoming_153 = next_incoming


def next_incoming(scenario, events):
    if (scenario.get("expect") or {}).get("style") in GEN_STYLES:
        return _next_s13(scenario, _seq(events))
    return _next_incoming_153(scenario, events)


def _txs_after(seq, sc, idx, ch):
    return [t for t in _tx_list(seq, sc) if t["ch"] == ch and idx is not None and t["on"] > idx]


# ---- S04: приём чужого сигнала бедствия (B1 — MSC.1/Circ.1657: берег не подтвердил; B2 — берег уже подтвердил, PROC02)
@_needs_sc
def chk_s04_ack(seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    a = q.get("dsc_alert")
    if a is None:
        return 0, "none"
    t16 = [t for t in _tx_list(seq, sc) if t["ch"] == 16 and t["on"] > a]
    if e.get("branch") == "B2":
        c = q.get("coast_ack")
        if c is None:
            return (0, "spontaneous") if t16 else (0, "none")
        if any(t["on"] < c for t in t16):
            return 0, "spontaneous"
        return (1, "ok") if any(t["on"] > c for t in t16) else (0, "silent")
    if not t16:
        return 0, "none"
    v = q.get("distress_voice")
    # MSC.1/Circ.1657, схема 1: сначала слушать канал 16 (берег может подтвердить сам), подтверждать — после этого
    return (1, "ok") if v is not None and any(t["on"] > v for t in t16) else (0.5, "early")


@_needs_sc
def chk_s04_inform(seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    c = q.get("coast_query" if e.get("branch") == "B2" else "coast_reply")
    if c is None:
        return 0, "none"
    return (1, "ok") if _txs_after(seq, sc, c, 16) else (0, "no_report")


@_needs_sc
def _hint_s04(h, seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if "dsc_alert" not in q:
        return h.get("listen", "")
    if final.get("ch") != 16 and not any(t["ch"] == 16 for t in tx):
        return h.get("go16", "")
    if e.get("branch") == "B2":
        if "coast_ack" not in q:
            return h.get("hold", "")
        if "coast_query" not in q:
            return h.get("wait_query", "")
        if not _txs_after(seq, sc, q["coast_query"], 16):
            return h.get("reply", "")
        return h.get("done", "") if "coast_instr" in q else h.get("wait", "")
    if "distress_voice" not in q:
        return h.get("listen5", "")
    if not any(t["ch"] == 16 and t["on"] > q["distress_voice"] for t in tx):
        return h.get("ack", "")
    if "coast_reply" not in q:
        return h.get("wait", "")
    if not _txs_after(seq, sc, q["coast_reply"], 16):
        return h.get("report", "")
    return h.get("done", "")


# ---- S09: переговоры с VTS (группа C): вызов на назначенном канале, доклад, повтор критичных данных, уточнение
@_needs_sc
def chk_s09_readback(seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    w = e.get("work_channel", 12)
    if e.get("branch") == "B2":
        u, r = q.get("vts_unclear"), q.get("vts_repeat")
        if u is None:
            return 0, "none"
        if not _txs_after(seq, sc, u, w):
            return 0, "no_clarify"
        if r is None:
            return 0, "none"
        return (1, "ok") if _txs_after(seq, sc, r, w) else (0.5, "clarified_no_readback")
    r = q.get("vts_reply")
    if r is None:
        return 0, "none"
    return (1, "ok") if _txs_after(seq, sc, r, w) else (0, "no_readback")


@_needs_sc
def _hint_s09(h, seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    w = e.get("work_channel", 12)
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if "vts_confirm" in q:
        return h.get("return16", "") if final.get("ch") != 16 else h.get("done", "")
    if not any(t["ch"] == w for t in tx):
        if final.get("ch") != w:
            return h.get("go_wch", "")
        if not final.get("dw"):
            return h.get("dw", "")
        return h.get("call", "")
    if "vts_go" in q and not _txs_after(seq, sc, q["vts_go"], w):
        return h.get("report", "")
    if e.get("branch") == "B2":
        if "vts_unclear" in q and not _txs_after(seq, sc, q["vts_unclear"], w):
            return h.get("clarify", "")
        if "vts_repeat" in q and not _txs_after(seq, sc, q["vts_repeat"], w):
            return h.get("readback", "")
    elif "vts_reply" in q and not _txs_after(seq, sc, q["vts_reply"], w):
        return h.get("readback", "")
    return h.get("wait", "")


# ---- S11 (сообщение от имени судна, которое само не может передать) и S15 (MAYDAY RELAY по указанию RCC)
@_needs_sc
def chk_s11_relay(seq, final, sc):
    if _distress_any(seq):
        return 0, "own_distress"
    return (1, "ok") if any(t["ch"] == 16 for t in _tx_list(seq, sc)) else (0, "none")


@_needs_sc
def chk_s11_follow(seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    first = "coast_unclear" if e.get("branch") == "B2" else "coast_ack"
    c = q.get(first)
    if c is None:
        return 0, "none"
    return (1, "ok") if _txs_after(seq, sc, c, 16) else (0, "no_answer")


@_needs_sc
def _hint_s11(h, seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    if not any(t["ch"] == 16 for t in tx):
        return h.get("go16", "") if final.get("ch") != 16 else h.get("relay", "")
    first = "coast_unclear" if e.get("branch") == "B2" else "coast_ack"
    if first not in q:
        return h.get("wait", "")
    if not _txs_after(seq, sc, q[first], 16):
        return h.get("unclear" if e.get("branch") == "B2" else "answer", "")
    if "coast_instr" not in q and "coast_final" not in q:
        return h.get("wait2", h.get("wait", ""))
    return h.get("done", "") if final.get("ch") == 16 else h.get("return16", "")


@_needs_sc
def chk_s15_ack_rcc(seq, final, sc):
    q = _q_keys(seq)
    o = q.get("rcc_order")
    if o is None:
        return 0, "none"
    w = _exp(sc).get("work_channel")
    first_w = next((t["on"] for t in _tx_list(seq, sc) if t["ch"] == w and t["on"] > o), len(seq))
    return (1, "ok") if any(t["ch"] == 16 and o < t["on"] < first_w for t in _tx_list(seq, sc)) else (0, "no_ack")


@_needs_sc
def chk_s15_relay_wch(seq, final, sc):
    q = _q_keys(seq)
    o, w = q.get("rcc_order"), _exp(sc).get("work_channel")
    if o is None:
        return 0, "none"
    after = [t for t in _tx_list(seq, sc) if t["on"] > o]
    if any(t["ch"] == w for t in after):
        return (1, "ok") if "addressee_reply" in q else (0.5, "no_reply")
    return (0, "wrong_channel") if any(t["ch"] not in (16, w) for t in after) else (0, "none")


@_needs_sc
def chk_s15_report_back(seq, final, sc):
    q = _q_keys(seq)
    r = q.get("addressee_reply")
    if r is None:
        return 0, "not_reached"
    return (1, "ok") if _txs_after(seq, sc, r, 16) else (0, "none")


@_needs_sc
def crit_s15_wrong_channel(seq, final, sc):
    o, w = _q_keys(seq).get("rcc_order"), _exp(sc).get("work_channel")
    if o is None:
        return False
    after = [t["ch"] for t in _tx_list(seq, sc) if t["on"] > o]
    return any(ch not in (16, w) for ch in after) and w not in after


@_needs_sc
def _hint_s15(h, seq, final, sc):
    e, q = _exp(sc), _q_keys(seq)
    w = e.get("work_channel")
    tx = _tx_list(seq, sc)
    if final.get("on") == 0:
        return h.get("power", "")
    if _distress_any(seq):
        return h.get("distress_wrong", "")
    o = q.get("rcc_order")
    if o is None:
        return h.get("listen", "")
    if not any(t["ch"] == 16 and t["on"] > o for t in tx) and not any(t["ch"] == w and t["on"] > o for t in tx):
        return h.get("ack", "") if final.get("ch") == 16 else h.get("go16", "")
    if not any(t["ch"] == w and t["on"] > o for t in tx):
        if final.get("ch") != w:
            return h.get("go_wch", "")
        return h.get("relay", "")
    if "addressee_reply" not in q:
        if "addressee_query" in q and not _txs_after(seq, sc, q["addressee_query"], w):
            return h.get("repeat", "")
        return h.get("wait_addr", "")
    if not _txs_after(seq, sc, q["addressee_reply"], 16):
        return h.get("back16", "") if final.get("ch") != 16 else h.get("report", "")
    return h.get("done", "")


CHECKS.update({
    "s04_ack": chk_s04_ack, "s04_inform": chk_s04_inform,
    "s09_readback": chk_s09_readback,
    "s11_relay": chk_s11_relay, "s11_follow": chk_s11_follow,
    "s15_ack_rcc": chk_s15_ack_rcc, "s15_relay_wch": chk_s15_relay_wch, "s15_report_back": chk_s15_report_back,
})
CRITICAL_CHECKS.update({"s15_wrong_channel": crit_s15_wrong_channel})
HINTERS.update({"S04": _hint_s04, "S09": _hint_s09, "S11": _hint_s11, "S15": _hint_s15})


# ---- 15.3, исправление S01: реплика берега приходит с ключом шага (assign / say_again / confirm).
# Без ключа образец фразы «Обучения» (sample.py) всегда показывал первый вызов. Оценка S01 не меняется.
_next_call_153 = _next_call


def _next_call(sc, seq):
    inc = _next_call_153(sc, seq)
    if inc is not None:
        fired = sum(1 for c, _d in seq if c == "shore_query")
        steps = _exp(sc).get("dialog", [])
        if fired < len(steps) and steps[fired].get("key"):
            inc["key"] = steps[fired]["key"]
    return inc
