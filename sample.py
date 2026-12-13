"""Образец фразы для режима «Обучение» (версия 15.1, «от себя»; ТЗ SIM06: в обучении можно показывать цель,
подсказку, правильный следующий шаг; в экзамене ожидаемый текст слушателю недоступен — поэтому
сервер вызывает этот модуль только при mode == "Обучение", а в «Свободной практике» и в экзамене образца нет).

sample_for(sc, events) -> строка с английской фразой или None, если ближайший шаг — не голос.
Оценка речи (voice_rules.py) ищет в записи поля (название судна, положение, время, число людей...), а не точный текст,
поэтому образец — это один из допустимых вариантов, а не единственный «правильный».
"""
import re

D = {"0": "ZERO", "1": "ONE", "2": "TWO", "3": "THREE", "4": "FOUR", "5": "FIVE", "6": "SIX", "7": "SEVEN", "8": "EIGHT", "9": "NINE"}
PH = {"A": "ALFA", "B": "BRAVO", "C": "CHARLIE", "D": "DELTA", "E": "ECHO", "F": "FOXTROT", "G": "GOLF", "H": "HOTEL", "I": "INDIA",
      "J": "JULIETT", "K": "KILO", "L": "LIMA", "M": "MIKE", "N": "NOVEMBER", "O": "OSCAR", "P": "PAPA", "Q": "QUEBEC", "R": "ROMEO",
      "S": "SIERRA", "T": "TANGO", "U": "UNIFORM", "V": "VICTOR", "W": "WHISKEY", "X": "XRAY", "Y": "YANKEE", "Z": "ZULU"}


def dg(s):
    """Цифры по одной: 0915 -> ZERO NINE ONE FIVE; точка — DECIMAL."""
    return " ".join("DECIMAL" if ch in ".," else D[ch] for ch in str(s) if ch.isdigit() or ch in ".,")


def pos_words(text):
    """'43°20,0′ N 051°10,0′ E' -> 'FOUR THREE DEGREES TWO ZERO DECIMAL ZERO MINUTES NORTH, ZERO FIVE ONE DEGREES ...'"""
    m = re.findall(r"(\d+)°\s*([\d,\.]+)′?\s*([NSEW])", (text or "").replace("с. ш.", "N").replace("в. д.", "E"))
    if len(m) < 2:
        return ""
    nm = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST"}
    out = []
    for deg, mn, h in m[:2]:
        out.append(f"{dg(deg)} DEGREES {dg(mn)} MINUTES {nm[h]}")
    return ", ".join(out)


def tm(t):
    return dg((t or "").replace(":", ""))


def mmsi_of(p):
    m = re.match(r"\d{9}", p.get("mmsi", "") or "")
    return m.group(0) if m else None


def callsign_of(p):
    m = re.match(r"([A-Z]{4})", p.get("callsign", "") or "")
    return m.group(1) if m else None


def phon(cs):
    return " ".join(PH[c] for c in cs)


def ident(p, calls=1, with_id=True):
    name = p.get("ship_name", "")
    s = " ".join([name] * calls)
    if with_id:
        mm, cs = mmsi_of(p), callsign_of(p)
        if mm:
            s += ", MMSI " + dg(mm)
        if cs:
            s += ", CALL SIGN " + phon(cs)
    return s


def _keys(seq):
    return [d.get("key") for c, d in seq if c == "shore_query"]


def _seq(events):
    return [(e.get("code"), e.get("data") or {}) for e in events if e.get("code")]


def _has(seq, code):
    return any(c == code for c, _d in seq)


NATURE = {
    "TRAINING STAR": "I AM ON FIRE, FIRE ON BOARD",
    "TRAINING BARYS": "I AM FLOODING, TAKING WATER IN THE ENGINE ROOM",
    "TRAINING KYRAN": "I AM LISTING, CARGO SHIFTED, DANGER OF CAPSIZING",
}
S03_REPLY = {
    "TRAINING STAR": "I REQUIRE IMMEDIATE ASSISTANCE",
    "TRAINING BARYS": "FLOODING IS NOT UNDER CONTROL, PUMPS ARE NOT COPING",
    "TRAINING KYRAN": "NEGATIVE, I AM NOT ABANDONING VESSEL YET",
}


def _s03(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    pob = p.get("people_on_board")
    if not _has(seq, "shore_query"):
        return (f"MAYDAY MAYDAY MAYDAY. THIS IS {ident(p, 3)}. MAYDAY {ship}. MY POSITION IS {pos_words(p['position_text'])}. "
                f"{NATURE.get(ship, 'I AM IN DISTRESS')}. I REQUIRE IMMEDIATE ASSISTANCE. {dg(pob)} PERSONS ON BOARD. OVER.")
    if e.get("gnss_fault"):
        return f"{coast}, THIS IS {ship}. MY POSITION IS {pos_words(p['position_text'])}. {dg(pob)} PERSONS ON BOARD. OVER."
    return f"{coast}, THIS IS {ship}. {S03_REPLY.get(ship, 'I REQUIRE IMMEDIATE ASSISTANCE')}. {dg(pob)} PERSONS ON BOARD. OVER."


S05_MSG = {
    "TRAINING STEPPE": "I HAVE A SEAMAN WITH CHEST PAIN. I REQUIRE MEDICAL ADVICE",
    "TRAINING NOMAD": "MY STEERING HAS FAILED, I AM NOT UNDER COMMAND. NAVIGATE WITH CAUTION, KEEP CLEAR",
    "TRAINING SAPAR": "ENGINE FAILURE, I AM DRIFTING, NOT UNDER COMMAND. I REQUIRE A TUG",
}
S05_REPLY = {
    "TRAINING STEPPE": "THE PATIENT IS THREE FOUR YEARS OLD, CONSCIOUS, CHEST PAIN CONTINUES, NO MEDICINE GIVEN",
    "TRAINING NOMAD": "STEERING REPAIR WILL TAKE ONE HOUR",
    "TRAINING SAPAR": "DRIFTING NORTH EAST AT ONE DECIMAL FIVE KNOTS",
}


def _s05(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    if not _has(seq, "shore_query"):
        addr = "ALL STATIONS ALL STATIONS ALL STATIONS" if e.get("address") == "all" else f"{coast} {coast} {coast}"
        return (f"PAN PAN PAN PAN PAN PAN. {addr}, THIS IS {ident(p, 3)}. MY POSITION IS {pos_words(p['position_text'])}. "
                f"{S05_MSG.get(ship, '')}. OVER.")
    return f"{coast}, THIS IS {ship}. {S05_REPLY.get(ship, '')}. OVER."


S06_MSG = {
    "TRAINING SUNKAR": "DANGER TO NAVIGATION: A DRIFTING CONTAINER WITHOUT LIGHTS, ALMOST AWASH",
    "TRAINING BURKUT": "DANGER TO NAVIGATION: LIGHT BUOY NUMBER FOUR, LIGHT IS NOT WORKING",
    "TRAINING KAIRAT": "DANGER TO NAVIGATION: A FLOATING LOG DRIFTING SOUTH",
}
S06_REPLY = {
    "TRAINING SUNKAR": "THE CONTAINER IS TWO ZERO FEET, IT IS NOT LIT, NO LIGHTS",
    "TRAINING BURKUT": "BUOY NUMBER FOUR, OBSERVED AT ONE NINE ONE ZERO UTC",
    "TRAINING KAIRAT": "THE LOG IS ABOUT EIGHT METRES LONG, DRIFTING SOUTH",
}


def _s06(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    if not _has(seq, "shore_query"):
        return (f"SECURITE SECURITE SECURITE. ALL STATIONS ALL STATIONS ALL STATIONS, THIS IS {ident(p, 3)}. "
                f"{S06_MSG.get(ship, '')}. POSITION {pos_words(p.get('hazard_position'))}. OBSERVED AT {tm(p.get('obs_time'))} UTC. OVER.")
    return f"{coast}, THIS IS {ship}. {S06_REPLY.get(ship, '')}. OVER."


def _s07(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    pob = p.get("people_on_board")
    ci = next((i for i, (c, _d) in enumerate(seq) if c == "distress_cancel"), None)
    if ci is None:
        if e.get("branch") == "B2" and _has(seq, "shore_query"):
            return (f"{coast}, THIS IS {ship}. FALSE ALERT, NO DANGER. MY POSITION IS {pos_words(p['position_text'])}. "
                    f"I REQUIRE NO ASSISTANCE. OVER.")
        return None   # сначала отмена на станции (МЕНЮ), потом голос
    q_after = any(c == "shore_query" for c, _d in seq[ci:])
    if not q_after:
        return (f"ALL STATIONS ALL STATIONS ALL STATIONS. THIS IS {ident(p, 3)}. MAYDAY {ship}. CANCEL MY DISTRESS ALERT OF "
                f"{tm(p.get('alert_time'))} UTC, POSITION {pos_words(p['position_text'])}. I REQUIRE NO ASSISTANCE. {ship} OUT.")
    if e.get("branch") == "B2":
        return f"{coast}, THIS IS {ship}. {dg(pob)} PERSONS ON BOARD. NO ASSISTANCE REQUIRED. OVER."
    return f"{coast}, THIS IS {ship}. NO ASSISTANCE REQUIRED. THE ALERT WAS SENT AT {tm(p.get('alert_time'))} UTC. OVER."


def _s08(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    pos = f"MY POSITION IS {pos_words(p['position_text'])} AT {tm(p.get('fix_time'))} UTC"
    if not _has(seq, "shore_query"):
        return f"{coast}, THIS IS {ident(p, 1)}. POSITION REPORT. {pos}. POSITION BY RADAR, GNSS IS NOT AVAILABLE. OVER."
    if e.get("branch") == "B2":
        return f"{coast}, THIS IS {ship}. I SAY AGAIN: {pos}. OVER."
    return f"{coast}, THIS IS {ship}. POSITION BY RADAR, FIXED AT {tm(p.get('fix_time'))} UTC. OVER."


S01_MSG = {
    "TRAINING ORDA": "ETA PILOT STATION ONE FOUR THREE ZERO UTC, DRAFT FIVE DECIMAL TWO METRES. REQUEST BERTH",
    "TRAINING ZHULDYZ": "READY FOR DEPARTURE ZERO NINE ZERO ZERO UTC, ONE EIGHT PERSONS ON BOARD. REQUEST PERMISSION TO DEPART",
    "TRAINING AKKU": "ANCHORED AT ANCHORAGE BRAVO. REQUEST BERTHING TIME",
}
S01_ACK = {
    "TRAINING ORDA": "ROGER, BERTH NUMBER THREE, PILOT WILL BOARD AT THE PILOT STATION",
    "TRAINING ZHULDYZ": "ROGER, DEPARTURE PERMITTED, I WILL REPORT PASSING THE BREAKWATER",
    "TRAINING AKKU": "ROGER, BERTHING TIME TWO ONE ZERO ZERO UTC, I KEEP WATCH ON CHANNEL ONE SIX",
}


def _s01(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    keys = _keys(seq)
    wch = e.get("work_channel")
    cs = callsign_of(p)
    call = f"{coast}, THIS IS {ship}" + (f", CALL SIGN {phon(cs)}" if cs else "") + ". "
    if "confirm" in keys:
        return f"{coast}, THIS IS {ship}. {S01_ACK.get(ship, 'ROGER')}. {ship} OUT."
    if "assign" in keys:
        return (f"{coast}, THIS IS {ship}. CHANNEL {dg(wch)}. {S01_MSG.get(ship, '')}. OVER.")
    if "say_again" in keys:
        return call + "OVER."
    return call + "OVER."


def _s02(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, tgt = p["ship_name"], p.get("target_name", "")
    keys = _keys(seq)
    if "voice" in keys:
        return f"{tgt}, THIS IS {ship}. ROGER, AGREED. {ship} OUT."
    if not ({"able", "unable"} & set(keys)):
        return None
    ch = e.get("work_channel")
    if "unable" in keys:
        ch = e.get("alt_channel") or ch
    m = {"TRAINING STEPPE": "I PROPOSE A MEETING AT POSITION FOUR THREE DEGREES THREE EIGHT MINUTES NORTH, ZERO FIVE ZERO DEGREES FOUR THREE MINUTES EAST, "
                            "TIME ONE ONE ZERO ZERO UTC, TO HAND OVER SHIP DOCUMENTS",
         "TRAINING NOMAD": "THE SPARE PARTS WILL BE READY AT ONE FIVE THREE ZERO UTC. PLEASE COME CLOSER, TWO CABLES ALONGSIDE, FOR TRANSFER OF SPARE PARTS",
         "TRAINING SAPAR": "WHAT IS YOUR ARRIVAL TIME AT THE ANCHORAGE? MY ETA IS ZERO NINE ZERO ZERO UTC"}.get(ship, "")
    return f"{tgt}, THIS IS {ship}. CHANNEL {dg(ch)}. {m}. OVER."


def _s10(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, tgt = p["ship_name"], p.get("target_name", "")
    sh = e.get("shore", {})
    keys = _keys(seq)
    if "final" in keys:
        return f"{tgt}, THIS IS {ship}. {ship} OUT."
    if "clear" in keys:
        body = re.sub(r"^.*?THIS IS [A-Z ]+?\.\s*", "", sh.get("clear", ""))
        body = re.sub(r"\s*OVER\.?$", "", body)
        return f"{tgt}, THIS IS {ship}. I REPEAT: {body}. OVER."
    if "noisy2" in keys:
        return f"{tgt}, THIS IS {ship}. SAY AGAIN THE MINUTES OF THE POSITION AND THE TIME. OVER."
    if "noisy" in keys:
        return f"{tgt}, THIS IS {ship}. SAY AGAIN THE POSITION AND THE TIME. I SPELL: NORTH, EAST. OVER."
    return f"{tgt}, THIS IS {ship}. CHANNEL {dg(e.get('work_channel'))}. WHAT IS THE MEETING POSITION AND THE TIME? OVER."


def _s12(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, tgt = p["ship_name"], p.get("target_name", "")
    keys = _keys(seq)
    if "voice" in keys:
        return f"{tgt}, THIS IS {ship}. ROGER, THANK YOU. {ship} OUT."
    if "able" not in keys:
        return None
    return f"{tgt}, THIS IS {ship}. CHANNEL {dg(e.get('work_channel'))}. RADIO CHECK. HOW DO YOU READ? OVER."


def _s13(sc, seq):
    """15.2: S13 — подтверждение MAYDAY, ответ координатору, связь на канале 6; OSC — объявление SEELONCE MAYDAY."""
    p, e = sc["parameters"], sc.get("expect", {})
    ship, ds, coast = p["ship_name"], e.get("distress_ship", ""), e.get("coast_station", "")
    keys = _keys(seq)
    cs = callsign_of(p)
    me = ship + (f", CALL SIGN {phon(cs)}" if cs else "")
    if "scene_reply" in keys:
        return None
    if "assign_ch6" in keys:
        last = max(i for i, (c, d) in enumerate(seq) if c == "shore_query")
        if any(c == "ptt_on" and d.get("ch") == e.get("scene_channel", 6) for c, d in seq[last:]):
            return None
        if not any(c == "ptt_off" and d.get("ch") == 16 for c, d in seq[last:]):
            return f"MAYDAY. {coast}, THIS IS {ship}. RECEIVED, SWITCHING TO CHANNEL ZERO SIX, KEEPING WATCH ON CHANNEL ONE SIX. OVER."
        return f"MAYDAY. {ds}, THIS IS {ship} ON CHANNEL ZERO SIX. I AM PROCEEDING TO YOUR POSITION. OVER."
    if "seelonce" in keys:
        if e.get("role") == "on_scene_coordinator" and e.get("branch") != "B2":
            return f"MAYDAY. ALL STATIONS, ALL STATIONS, ALL STATIONS. THIS IS {ship}, ON-SCENE COORDINATOR. SEELONCE MAYDAY. OUT."
        return None  # режим радиомолчания: в эфир не выходить
    if "distress_call" in keys:
        return f"MAYDAY {ds} {ds} {ds}. THIS IS {me}. RECEIVED MAYDAY. I AM PROCEEDING TO YOUR POSITION. OVER."
    return None


def _s14(sc, seq):
    """15.2: S14 — вызов на 13, сведения о движении по SMCP, повтор по SAY AGAIN, подтверждение."""
    p, e = sc["parameters"], sc.get("expect", {})
    ship, tgt = p["ship_name"], e.get("target_ship", "")
    v = e.get("voice") or {}
    keys = _keys(seq)
    cs = callsign_of(p)
    mot = f"MY COURSE IS {dg(v.get('own_course'))} DEGREES, MY SPEED IS {dg(v.get('own_speed'))} KNOTS"
    if v.get("side"):
        mot += ". I INTEND TO OVERTAKE YOU ON YOUR PORT SIDE"
    if "confirm" in keys:
        return f"{tgt}, THIS IS {ship}. UNDERSTOOD. {ship} OUT."
    if "unclear" in keys:
        need = v.get("repeat_need") or []
        extra = f". MY POSITION IS {pos_words(p.get('position_text'))}" if "position" in need else ""
        return f"{tgt}, THIS IS {ship}. I SAY AGAIN: {mot}{extra}. OVER."
    if "reply" in keys:
        return (f"{tgt}, THIS IS {ship}. UNDERSTOOD: YOUR COURSE {dg(v.get('target_course'))} DEGREES, "
                f"SPEED {dg(v.get('target_speed'))} KNOTS. {mot}. OVER.")
    return f"{tgt}, {tgt}, THIS IS {ship}" + (f", CALL SIGN {phon(cs)}" if cs else "") + ". ON CHANNEL ONE THREE. OVER."


BUILD = {"S01": _s01, "S02": _s02, "S03": _s03, "S05": _s05, "S06": _s06, "S07": _s07, "S08": _s08, "S10": _s10, "S12": _s12, "S13": _s13, "S14": _s14}


# ---- версия 15.3: образцы для S04, S09, S11, S15 (на тех же полях, что проверяет voice_rules; «от себя»)
def _me(p):
    cs = callsign_of(p)
    return p["ship_name"] + (f", CALL SIGN {phon(cs)}" if cs else "")


def _s04(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, ds, coast = p["ship_name"], e.get("distress_ship", ""), e.get("coast_station", "")
    keys = _keys(seq)
    b2 = e.get("branch") == "B2"
    if "coast_instr" in keys:
        return f"{coast}, THIS IS {ship}. RECEIVED. KEEPING WATCH ON CHANNEL ONE SIX. OUT."
    rep = ("coast_query" in keys) if b2 else ("coast_reply" in keys)
    if rep:
        return (f"{coast}, THIS IS {_me(p)}. RECEIVED. {ds} IS {dg(e.get('miles'))} MILES FROM ME. MY POSITION IS {pos_words(p.get('position_text'))}. "
                f"I AM PROCEEDING TO ASSIST. OVER.")
    if not b2 and "distress_voice" in keys:
        return f"MAYDAY. {ds} {ds} {ds}, THIS IS {_me(p)}. RECEIVED MAYDAY. OVER."
    return None  # слушайте канал 16, свой DSC-ответ не подавайте


def _s09(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, vts = p["ship_name"], e.get("coast_station", "")
    v = e.get("voice") or {}
    keys = _keys(seq)
    rb = (f"ANCHORAGE NUMBER {dg(v.get('anchorage'))}, PILOT STATION CHANNEL {dg(v.get('pilot_ch'))}, "
          f"PILOT BOARDING TIME {tm(v.get('pilot_time'))} UTC")
    if "vts_confirm" in keys:
        return None
    if "vts_repeat" in keys or "vts_reply" in keys:
        return f"{vts}, THIS IS {ship}. READ BACK: {rb}. OUT."
    if "vts_unclear" in keys:
        return f"{vts}, THIS IS {ship}. SAY AGAIN ANCHORAGE, PILOT STATION CHANNEL AND PILOT BOARDING TIME. OVER."
    if "vts_go" in keys:
        return (f"{vts}, THIS IS {ship}. MY POSITION IS {pos_words(p.get('position_text'))}. ETA PILOT STATION {tm(v.get('eta'))} UTC. "
                f"DRAUGHT {dg(v.get('draught'))} METRES. OVER.")
    return f"{vts}, THIS IS {_me(p)}, ON CHANNEL {dg(e.get('work_channel'))}. OVER."


_NAT = {"fire": "FIRE ON BOARD", "flooding": "FLOODING, TAKING WATER", "collision": "COLLISION, TAKING WATER"}


def _dship_info(p, e):
    return (f"{e.get('distress_ship')} {e.get('distress_ship')}, MMSI {dg(e.get('dmmsi'))}, POSITION {pos_words(e.get('dpos'))}, "
            f"{_NAT.get(e.get('nature_words'), 'IN DISTRESS')}, {dg(e.get('persons'))} PERSONS ON BOARD")


def _s11(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast = p["ship_name"], e.get("coast_station", "")
    keys = _keys(seq)
    b2 = e.get("branch") == "B2"
    if "coast_instr" in keys:
        return f"{coast}, THIS IS {ship}. RECEIVED. KEEPING WATCH ON CHANNEL ONE SIX. OUT."
    if b2 and "coast_unclear" in keys:
        return f"{coast}, THIS IS {ship}. I SAY AGAIN POSITION OF {e.get('distress_ship')}: {pos_words(e.get('dpos'))}. OVER."
    if not b2 and "coast_ack" in keys:
        return (f"{coast}, THIS IS {ship}. {dg(e.get('persons'))} PERSONS ON BOARD {e.get('distress_ship')}. "
                f"I AM PROCEEDING TO ASSIST. OVER.")
    to = coast if b2 else "ALL STATIONS, ALL STATIONS, ALL STATIONS"
    return f"MAYDAY RELAY, MAYDAY RELAY, MAYDAY RELAY. {to}, THIS IS {_me(p)}. {_dship_info(p, e)}. I AM PROCEEDING TO ASSIST. OVER."


def _s15(sc, seq):
    p, e = sc["parameters"], sc.get("expect", {})
    ship, coast, ad = p["ship_name"], e.get("coast_station", ""), e.get("addressee", "")
    wch = e.get("work_channel")
    keys = _keys(seq)
    last = max([i for i, (c, d) in enumerate(seq) if c == "shore_query"] or [-1])
    if "rcc_thanks" in keys:
        return None
    if "addressee_reply" in keys:
        return f"{coast}, THIS IS {ship}. MAYDAY RELAY MESSAGE PASSED TO {ad}. {ad} HAS RECEIVED IT. OVER."
    if "addressee_query" in keys:
        return (f"{ad}, THIS IS {ship}. I SAY AGAIN: POSITION OF {e.get('distress_ship')} {pos_words(e.get('dpos'))}, "
                f"{dg(e.get('persons'))} PERSONS ON BOARD. OVER.")
    if "rcc_order" in keys:
        if not any(c == "ptt_off" and d.get("ch") == 16 for c, d in seq[last:]):
            return f"{coast}, THIS IS {ship}. RECEIVED. PASSING THE MESSAGE TO {ad} ON CHANNEL {dg(wch)}. OVER."
        if any(c == "ptt_on" and d.get("ch") == wch for c, d in seq[last:]):
            return None
        return f"MAYDAY RELAY. {ad}, THIS IS {_me(p)}. {_dship_info(p, e)}. OVER."
    return None


BUILD.update({"S04": _s04, "S09": _s09, "S11": _s11, "S15": _s15})


def sample_for(sc, events, hint=None):
    """Образец для ближайшей голосовой передачи. Только если подсказка говорит о голосе (PTT/передайте/ответьте)."""
    fn = BUILD.get((sc or {}).get("scenario_id"))
    if not fn:
        return None
    if hint is not None and not re.search(r"PTT|голос|передайте|Передайте|Ответьте|ответьте|вызовите|Вызовите|повторите", hint or ""):
        return None
    try:
        return fn(sc, _seq(events))
    except Exception:
        return None
