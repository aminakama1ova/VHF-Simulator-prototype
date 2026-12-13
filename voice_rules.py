"""MB-VHF-DSC: оценка речи кадета (55 баллов) по тексту распознавания Whisper.

ТЗ 4.8: VOI04 (смысл, отрицания, адресат, числа), VOI05 (нормализация чисел и букв),
VOI06 (данные только из записи, самоисправление: побеждает последнее значение),
VOI08 (текст речи только данные, ничего не выполняет), VOI09 (неуверенность -> «требуется проверка», не ноль).
Пункты и баллы берутся из voice_rubric карточки (по порядку). Что проверяет каждый пункт, описано
в CHECKS ниже; ключевые слова по наборам данных — в KEYS. Всё это проектное решение команды
() и ждёт утверждения методиста.
"""
import re
from difflib import SequenceMatcher

import scoring

VERSION = "voice-1.4"  # 15.3: правила S04, S09, S11, S15 (на базе 1.3: S13, S14)
MIN_CONF = 0.5          # порог уверенности распознавания (), карточка может задать voice.min_confidence
NAME_OK, NAME_UNSURE = 0.75, 0.7   # похожесть названий: зачёт / на проверку
CLEAR = 0.65           # уверенность «речь разборчива» ()
REPEAT_MIN = 2          # сколько повторов MAYDAY/PAN PAN/ALL STATIONS засчитывать как «×3» (распознавание сливает повторы)
POS_TOL = 0.1           # допуск по минутам координат

# ---------------------------------------------------------------- нормализация текста

DIGIT = {"zero": "0", "nought": "0", "nil": "0", "one": "1", "two": "2", "three": "3", "tree": "3",
         "four": "4", "fower": "4", "five": "5", "fife": "5", "six": "6", "seven": "7", "eight": "8",
         "nine": "9", "niner": "9"}
SOFT_DIGIT = {"oh": "0", "o": "0", "won": "1", "to": "2", "too": "2", "for": "4", "ate": "8"}  # только рядом с числами
TEENS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
         "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
DEC = {"decimal", "decimals", "point", "dot", "comma"}
PHON = {"alfa": "A", "alpha": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E", "foxtrot": "F",
        "golf": "G", "hotel": "H", "india": "I", "juliett": "J", "juliet": "J", "kilo": "K", "lima": "L",
        "mike": "M", "november": "N", "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R", "sierra": "S",
        "tango": "T", "uniform": "U", "victor": "V", "whiskey": "W", "whisky": "W", "xray": "X", "x-ray": "X",
        "yankee": "Y", "zulu": "Z"}
LAT_H = {"north": 1, "n": 1, "south": -1, "s": -1}
LON_H = {"east": 1, "e": 1, "west": -1, "w": -1}
NAME_STOP = {"this", "is", "mayday", "pan", "all", "stations", "station", "over", "out", "position", "training",
             "on", "board", "the", "a", "an", "of", "and", "we", "my", "i", "radio", "port", "control", "call", "sign",
             "callsign", "mmsi", "channel", "persons", "require", "request", "assistance", "|", "de"}
TRAINING_WORDS = {"training", "trainings", "trading", "draining", "trainee", "traning"}
AFTER_STOP = {"|", "training", "mayday", "this", "is", "over", "position", "mmsi", "call", "sign", "pan", "we",
              "my", "and", "persons", "channel"}
# 13.2: обычные слова радиообмена, которые никогда не являются названием судна или станции
COMMON = {"ship", "ships", "vessel", "vessels", "boat", "yacht", "motor", "sailing", "station", "stations", "number",
          "ok", "okay", "stop", "sir", "over", "out", "roger", "received", "repeat", "say", "again", "again.",
          "please", "fire", "position", "time", "with", "at", "for", "from", "to", "in", "is", "are", "was", "be",
          "here", "there", "now", "calling", "call", "security", "securite", "secure", "pan", "mayday", "relay",
          "all", "this", "that", "your", "our", "you", "us", "me", "it", "its", "one", "uh", "um", "er", "hello",
          "captain", "crew", "master", "bridge", "radio", "channel", "manual", "manually", "warning", "message",
          "navigational", "navigation", "hazard", "danger", "buoy", "container", "log", 
          "standby", "by", "copy", "copied", "thank", "thanks", "yes", "no", "not", "negative",
          "affirmative", "correction", "correct", "go", "ahead", "and", "or", "of", "the", "a", "an", "on", "off"}
POS_WORDS = {"degrees", "degree", "minutes", "minute", "and", "decimal", "point"}
NEG = {"no", "not", "dont", "don't", "doesnt", "without", "nil", "negative", "never", "none"}


def _isnum(t):
    return bool(re.fullmatch(r"\d+(\.\d+)?", t))


def tokens(text: str):
    """Текст -> слова в нижнем регистре; числа словами и цифрами приводятся к одному виду,
    подряд идущие цифры склеиваются («four three six» -> «436», «5 decimal 2» -> «5.2»)."""
    s = (text or "").lower()
    s = s.replace("°", " degrees ").replace("º", " degrees ").replace("′", " minutes ").replace("’", "'")
    s = re.sub(r"(\d)\s*'", r"\1 minutes ", s)
    s = re.sub(r"(\d):(\d)", r"\1\2", s)                 # 14:30 -> 1430
    s = re.sub(r"(\d)[.,](\d)", r"\1.\2", s)             # 5,2 -> 5.2
    s = re.sub(r"(\d)([a-z])", r"\1 \2", s)
    s = re.sub(r"([a-z])(\d)", r"\1 \2", s)
    s = s.replace("x-ray", "xray")
    s = re.sub(r"[^a-z0-9.' ]+", " ", s)
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)
    raw = [w.strip("'") for w in s.split() if w.strip("'")]
    out = []
    for w in raw:  # первый проход: однозначные числа
        if w in DIGIT:
            out.append(DIGIT[w])
        elif w in TEENS:
            out.append(str(TEENS[w]))
        elif w in TENS:
            out.append(str(TENS[w]))
        else:
            out.append(w)
    # «twenty five» -> 25
    i, merged = 0, []
    while i < len(out):
        if out[i] in {str(v) for v in TENS.values()} and i + 1 < len(out) and re.fullmatch(r"[1-9]", out[i + 1]) \
                and raw[i] in TENS:
            merged.append(str(int(out[i]) + int(out[i + 1])))
            i += 2
            continue
        merged.append(out[i])
        i += 1
    out = merged
    for _ in range(2):  # «for three» -> 4 3, «to zero» -> 2 0: только рядом с числом
        for i, w in enumerate(out):
            if w in SOFT_DIGIT:
                near = (i > 0 and (_isnum(out[i - 1]) or out[i - 1] in DEC)) or \
                    (i + 1 < len(out) and (_isnum(out[i + 1]) or out[i + 1] in DEC))
                if near:
                    out[i] = SOFT_DIGIT[w]
    res = []
    for i, w in enumerate(out):  # склейка цифр и десятичной точки
        if w in DEC and res and _isnum(res[-1]) and "." not in res[-1] and i + 1 < len(out) and _isnum(out[i + 1]):
            res[-1] += "."
            continue
        if _isnum(w) and res and re.fullmatch(r"\d+\.?", res[-1]) and not ("." in res[-1][:-1]):
            res[-1] += w
            continue
        res.append(w)
    return res


def norm(text):
    return " ".join(tokens(text))


def phon(s: str) -> str:
    """Грубый звуковой ключ для сравнения названий (Whisper плохо пишет казахские названия)."""
    s = re.sub(r"[^a-z]", "", s.lower())
    for a, b in (("zh", "j"), ("dz", "j"), ("ch", "k"), ("sh", "s"), ("ph", "f"), ("ck", "k"), ("q", "k"),
                 ("c", "k"), ("x", "ks"), ("z", "s"), ("w", "v"), ("y", "i")):
        s = s.replace(a, b)
    s = re.sub(r"[aeiou]+", "a", s)
    return re.sub(r"(.)\1+", r"\1", s)


def name_best(toks, name: str):
    """Похожесть названия и само найденное окно слов: (0..1, «текст»).
    Для «TRAINING X» решает отличительная часть X; окно не может быть заметно длиннее или короче названия."""
    words = [w for w in name.lower().split() if w]
    if not words or not toks:
        return 0.0, ""
    key = [w for w in words if w not in ("training", "port", "radio", "control")] or words
    target = phon("".join(key))
    best, best_win = 0.0, ""

    letters = re.sub(r"[^a-z]", "", "".join(key))
    ship = "training" in words

    def consider(win, stop):
        nonlocal best, best_win
        if not win or any(_isnum(w) or w in stop for w in win) or all(w in COMMON for w in win):
            return
        pw = phon("".join(win))
        if not 0.6 <= len(pw) / max(1, len(target)) <= 1.5:
            return
        # 13.2: звуковой ключ слишком грубый («ship» ~ STEPPE, «ok» ~ AKKU, «number» ~ NOMAD),
        # поэтому итог — среднее звукового и буквенного сходства: искажения Whisper («juldiz», «kiran»,
        # «order») проходят, обычные английские слова — нет.
        r = SequenceMatcher(None, pw, target).ratio()
        if ship:  # для береговых станций (BOLASHAK ~ «Boulachic») остаётся прежнее звуковое сравнение
            lw = re.sub(r"[^a-z]", "", "".join(win))
            r = (r + SequenceMatcher(None, lw, letters).ratio()) / 2
        if r > best:
            best, best_win = r, " ".join(win)

    if "training" in words:
        # Название судна ищем только там, где оно стоит по процедуре: после TRAINING или после THIS IS.
        # Иначе любое похожее слово («super» ~ STEPPE) давало бы ложный зачёт.
        for i in range(1, len(toks)):
            after_tr = toks[i - 1] in TRAINING_WORDS
            after_this = i >= 2 and toks[i - 2:i] == ["this", "is"] and toks[i] not in TRAINING_WORDS
            if after_tr or after_this:
                for n in range(1, len(key) + 2):
                    consider(toks[i:i + n], AFTER_STOP)
        return best, best_win
    for i in range(len(toks)):
        for n in range(1, len(key) + 2):
            consider(toks[i:i + n], NAME_STOP)
    return best, best_win


def name_score(toks, name: str) -> float:
    return name_best(toks, name)[0]


def has(toks, *phrases) -> bool:
    s = " " + " ".join(toks) + " "
    return any(" " + p + " " in s for p in phrases)


def count(toks, word) -> int:
    s = " ".join(toks).replace("may day", "mayday").replace("pan-pan", "pan pan")
    return len(re.findall(r"\b" + word + r"\b", s))


def negated(toks, idx) -> bool:
    return any(t in NEG for t in toks[max(0, idx - 4):idx])


def find_kw(toks, kws, want_neg=None):
    """Ключевая фраза из списка; want_neg=True — нужна с отрицанием, False — без отрицания, None — любая."""
    s_toks = toks
    for kw in kws:
        kwt = kw.split()
        for i in range(len(s_toks) - len(kwt) + 1):
            if s_toks[i:i + len(kwt)] == kwt:
                neg = negated(s_toks, i)
                if want_neg is None or neg == want_neg:
                    return True
    return False


def _letter_runs(toks, phonetic_only=False):
    runs, cur = [], ""
    for t in toks:
        ch = PHON.get(t) or (None if phonetic_only else (t.upper() if len(t) == 1 and t.isalpha() else None))
        if ch:
            cur += ch
        else:
            if cur:
                runs.append(cur)
            cur = ""
    if cur:
        runs.append(cur)
    return runs


def phonetic_callsign(toks, cs) -> bool:
    """Позывной по фонетическому алфавиту (UNIFORM PAPA ZULU KILO)."""
    return any(cs in r for r in _letter_runs(toks, True))


def callsign_said(toks, cs) -> bool:
    """Позывной буквами или по фонетическому алфавиту."""
    return cs.lower() in toks or any(cs in r for r in _letter_runs(toks))


def numbers(toks):
    return [t for t in toks if _isnum(t)]


def _digits(t):
    return t.replace(".", "")


def positions(toks):
    """Все найденные широты и долготы (в минутах, со знаком полушария), по порядку."""
    lat, lon = [], []
    last = -1
    for i, t in enumerate(toks):
        if t in LAT_H or t in LON_H:
            k0 = i
            while k0 > last + 1 and k0 > i - 10 and (_isnum(toks[k0 - 1]) or toks[k0 - 1] in POS_WORDS):
                k0 -= 1
            seg = toks[k0:i]
            nums = [(j, w) for j, w in enumerate(seg) if _isnum(w)]
            if not nums:
                continue
            last = i
            if "degrees" in seg or "degree" in seg:
                k = seg.index("degrees") if "degrees" in seg else seg.index("degree")
                d = "".join(_digits(w) for j, w in nums if j < k)
                m = [w for j, w in nums if j > k]
                mm = m[0] if m else "0"
                if len(m) > 1 and "." not in mm:
                    mm = mm + "." + m[1]
            else:
                joined = "".join(w for _j, w in nums)
                ip, _, fp = joined.partition(".")
                fp = fp.replace(".", "")
                if len(ip) < 3:
                    continue
                d, mm = ip[:-2], ip[-2:] + ("." + fp if fp else "")
            try:
                deg, mins = int(d or 0), float(mm)
            except ValueError:
                continue
            if mins >= 60:
                continue
            if t in LAT_H and deg <= 90:
                lat.append(LAT_H[t] * (deg * 60 + mins))
            elif t in LON_H and deg <= 180:
                lon.append(LON_H[t] * (deg * 60 + mins))
    return lat, lon


def parse_pos(text):
    """«43°20,0′ N 051°10,0′ E» -> (lat, lon) в минутах."""
    m = re.findall(r"(\d+)°(\d+)[,.](\d)′?\s*([NSEW])", text or "")
    if len(m) < 2:
        return None, None
    out = []
    for d, mm, f, h in m[:2]:
        v = int(d) * 60 + float(f"{mm}.{f}")
        out.append(-v if h in "SW" else v)
    return out[0], out[1]


def times(toks):
    """Время ЧЧММ: четыре цифры (или три перед UTC), но не градусы координат."""
    out = []
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if nxt in ("degrees", "degree", "minutes", "north", "south", "east", "west", "n", "s", "e", "w"):
            continue
        if re.fullmatch(r"\d{4}", t) or (re.fullmatch(r"\d{3}", t) and nxt in ("utc", "hours", "local", "gmt")):
            v = t.zfill(4)
            if int(v[:2]) < 24 and int(v[2:]) < 60:
                out.append(v)
    return out


def pob_values(toks):
    """Число людей: число рядом со словами persons/people/crew/POB."""
    out = []
    for i, t in enumerate(toks):
        if t in ("persons", "person", "people", "crew", "pob", "souls", "members", "personnel"):
            for j in list(range(i - 1, max(-1, i - 4), -1)) + list(range(i + 1, min(len(toks), i + 5))):
                if re.fullmatch(r"\d{1,3}", toks[j]):
                    out.append(int(toks[j]))
                    break
    return out


def mmsi_said(toks, mmsi):
    return any(mmsi in _digits(t) for t in toks if _isnum(t))


# ---------------------------------------------------------------- ключевые слова по наборам данных ()

ASSIST = ["immediate assistance", "assistance", "help", "evacuation", "evacuate", "rescue", "fire fighting",
          "firefighting", "tug", "towing", "pumps"]
KEYS = {
    "S03": {
        "TRAINING STAR": {"nature": ["fire", "on fire", "burning"]},
        "TRAINING BARYS": {"nature": ["flooding", "flooded", "taking water", "water ingress", "taking in water",
                                      "water in engine room", "leak", "leaking", "ingress"],
                           "q": ["control", "pob"]},
        "TRAINING KYRAN": {"nature": ["list", "listing", "cargo shifted", "cargo shift", "shifted cargo",
                                      "capsizing", "capsize", "heel", "heeling"],
                           "q": ["abandon", "pob"]},
        "_default_q": ["assist", "pob"],
    },
    "S05": {
        "TRAINING STEPPE": {"nature": ["chest pain", "pain in chest", "pain in the chest", "heart", "sick",
                                       "injured", "ill", "medical"],
                            "assist": ["medical advice", "medical assistance", "doctor", "radio medical",
                                       "medical consultation", "medico", "advice"],
                            "q": ["age:34", "condition", "medicine"]},
        "TRAINING NOMAD": {"nature": ["steering failure", "steering gear", "steering", "rudder",
                                      "not under command"],
                           "assist": ["keep clear", "keep well clear", "navigate with caution", "keep away",
                                      "stay clear", "give wide berth", "wide berth", "caution"],
                           "q": ["hour"]},
        "TRAINING SAPAR": {"nature": ["engine failure", "main engine", "engine", "drifting", "drift",
                                      "not under command"],
                           "assist": ["tug", "towing", "tow", "assistance"],
                           "q": ["drift_dir", "knots:1.5"]},
    },
    "S07": {"_q_B1": ["noassist", "alerttime"], "_q_B2": ["pob", "noassist"]},
    "S06": {  # 13.2: описание опасности и поля ответа берегу по наборам данных
        "TRAINING SUNKAR": {"nature": ["container", "containers", "floating container", "drifting container", "box"],
                            "q": ["num:20", "neg:lit|light|lights|lighted|lighting"]},
        "TRAINING BURKUT": {"nature": ["buoy", "boy", "buoys", "light buoy", "lighted buoy", "beacon", "light", "unlit"],
                            "q": ["num:4", "time:1910"]},
        "TRAINING KAIRAT": {"nature": ["log", "logs", "tree", "timber", "trunk", "wood", "wooden", "debris",
                                       "floating object", "drifting object"],
                            "q": ["num:8", "kw:south|southward|southwards|southerly"]},
    },
    "S08": {"_q_B1": ["source", "fixtime"], "_q_B2": ["pos", "fixtime"]},
    "S02": {  #: ключевые сведения из задания; утверждает методист
        "TRAINING STEPPE": {"msg": ["time:1100", "kw:meeting|meet|rendezvous|handover|hand over",
                                    "kw:documents|document|papers|paper"]},
        "TRAINING NOMAD": {"msg": ["time:1530", "kw:spare|spares|parts|part", "kw:cables|cable|approach|closer|come alongside"]},
        "TRAINING SAPAR": {"msg": ["time:0900", "kw:eta|arrival|arrive|arriving|arrival time",
                                   "kw:anchorage|roads|roadstead|anchor"]},
    },
    "S12": {  #: запрос проверки связи; утверждает методист
        "TRAINING STEPPE": {"msg": ["kw:radio|check|signal|readability"]},
        "TRAINING NOMAD": {"msg": ["kw:radio|check|signal|readability"]},
        "TRAINING SAPAR": {"msg": ["kw:radio|check|signal|readability"]},
    },
    "S01": {
        "TRAINING ORDA": {"msg": ["time:1430", "draft:5.2", "kw:berth|birth|berthing|burth"],
                          "ack": ["berth", "3", "pilot"]},
        "TRAINING ZHULDYZ": {"msg": ["time:0900", "pob:18", "kw:departure|depart|permission|leave|sail|departing"],
                             "ack": ["permitted", "breakwater", "departure"]},
        "TRAINING AKKU": {"msg": ["kw:anchor|anchored|anchorage", "kw:bravo|b",
                                  "kw:berthing|berth|birth|alongside"],
                          "ack": ["2100", "watch", "16"]},
    },
}

# ---------------------------------------------------------------- сбор реплик попытки


def _phrases(text):
    """Распознанный текст -> фразы (по точкам, ! и ?) для цитирования в результате."""
    parts = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text or "") if x.strip()]
    return [(x, tokens(x)) for x in parts]


def utterances(sc, events):
    """Распознанные передачи: [{i (индекс PTT в seq), ch, text, toks, phrases, conf, busy}] и индексы реплик берега."""
    seq = scoring._seq(events)
    ptt_idx = [i for i, (c, _d) in enumerate(seq) if c == "ptt_on"]
    try:
        tx = {t["on"]: t for t in scoring._tx_list(seq, sc)}
    except Exception:
        tx = {}
    out = []
    for i, (c, d) in enumerate(seq):
        if c != "speech":
            continue
        n = d.get("ptt_n")
        at = ptt_idx[n - 1] if isinstance(n, int) and 0 < n <= len(ptt_idx) else i
        text = d.get("text") or ""
        out.append({"i": at, "ch": d.get("ch"), "text": text, "toks": tokens(text), "phrases": _phrases(text),
                    "conf": d.get("confidence"), "error": d.get("error"),
                    "busy": bool(tx.get(at, {}).get("busy"))})
    out.sort(key=lambda u: u["i"])
    for k, u in enumerate(out):
        u["n"] = k + 1  # номер передачи в списке «Распознанная речь»
    queries = [i for i, (c, _d) in enumerate(seq) if c == "shore_query"]
    return out, queries, seq


def low(us, thr):
    return any(u.get("error") or (u.get("conf") is not None and u["conf"] < thr) for u in us)


def toks_of(us):
    out = []
    for u in us:
        out += u["toks"] + ["|"]
    return out


def quote(us, pred, limit=3):
    """Фразы кадета, в которых найдено то, что проверяет пункт: ["№1: «...»", ...]."""
    out = []
    for u in us:
        for text, t in u["phrases"]:
            try:
                ok = pred(t)
            except Exception:
                ok = False
            q = f"передача {u['n']}: «{text}»"
            if ok and q not in out:
                out.append(q)
    return out[:limit]


def fmt_pos(v, lat=True):
    if v is None:
        return "—"
    h = ("N" if v >= 0 else "S") if lat else ("E" if v >= 0 else "W")
    v = abs(v)
    d, m = int(v // 60), v - 60 * int(v // 60)
    return f"{d:0{2 if lat else 3}d}°{m:04.1f}′ {h}".replace(".", ",")


def yes(b):
    return "есть" if b else "нет"


# ---------------------------------------------------------------- проверки пунктов
# Каждая проверка возвращает R(доля, пояснение, цитаты, найдено). Доля 1 / 0.5 / 0; None = «требуется проверка».

def R(frac, note, said=None, found=""):
    return {"frac": frac, "note": note, "said": said, "found": found}  # said=None: цитата к пункту не относится


class Ctx:
    def __init__(self, sc, events):
        self.sc = sc
        self.sid = sc.get("scenario_id")
        self.p = sc.get("parameters", {})
        self.e = sc.get("expect", {})
        self.thr = (sc.get("voice") or {}).get("min_confidence") or MIN_CONF
        self.us, self.qs, self.seq = utterances(sc, events)
        self.us = [u for u in self.us if not u["busy"]]  # передачу поверх чужого обмена берег не слышал
        self.ship = self.p.get("ship_name", "")
        self.keys = KEYS.get(self.sid, {}).get(self.ship, {})
        m = re.match(r"\d{9}", self.p.get("mmsi", "") or "")
        self.mmsi = m.group(0) if m else None
        cs = re.match(r"[A-Z]{4}", self.p.get("callsign", "") or "")
        self.cs = cs.group(0) if cs else None
        self.coast = self.e.get("coast_station") or (self.p.get("coast_station", "").split(" (")[0])
        self.pos = parse_pos(self.p.get("hazard_position") or self.p.get("position_text", ""))  # S06: место опасности
        # главная реплика берега: до неё — основное сообщение, после — ответ берегу
        if self.sid == "S07" and self.qs:
            self.main_q = self.qs[-1]
        else:
            self.main_q = self.qs[0] if self.qs else None
        self.msg = [u for u in self.us if self.main_q is None or u["i"] < self.main_q]
        self.reply = [u for u in self.us if self.main_q is not None and u["i"] > self.main_q]
        self.numeric = []   # (поле, значение найдено?) для «разборчивость и числа»
        self.pos_wrong = False

    def all(self):
        return self.msg + self.reply


def _frac(ok_count, total):
    if total and ok_count == total:
        return 1
    if total and ok_count * 2 >= total:
        return 0.5
    return 0


def _mmsi_found(toks):
    runs = [_digits(t) for t in toks if _isnum(t) and len(_digits(t)) >= 7]
    return runs[-1] if runs else None


def _name_part(c, us, name, label):
    """(состояние ok/unsure/no, цитаты, текст «найдено»)."""
    sc, win = name_best(toks_of(us), name)
    st = "ok" if sc >= NAME_OK else ("unsure" if sc >= NAME_UNSURE else "no")
    said = quote(us, lambda t: name_score(t, name) >= NAME_UNSURE)
    if not said:  # показать, что было сказано вместо названия
        said = quote(us, lambda t: has(t, "this is") or any(w in TRAINING_WORDS for w in t), 2)
    if st == "ok":
        found = f"{label}: «{win}» = {name}"
    elif st == "unsure":
        found = f"{label}: «{win}» — похоже на {name}, но не уверенно"
    else:
        found = f"{label}: не названо" + (f" (ближайшее «{win}» не похоже на {name})" if win and sc >= 0.5 else "")
    return st, said, found


def chk_ident(c):
    """Название судна (+ MMSI в S05, S07, если он задан; позывной в S01 — отдельная проверка)."""
    us = c.msg or c.all()
    st, said, found = _name_part(c, us, c.ship, "название")
    need_mmsi = bool(c.mmsi) and c.sid in ("S05", "S06", "S07")
    mm_ok = True
    if need_mmsi:
        got = _mmsi_found(toks_of(c.all()))
        mm_ok = bool(got) and c.mmsi in got
        c.numeric.append(("MMSI", bool(got)))
        found += f"; MMSI: {got if got else 'не назван'}" + ((" — верно" if mm_ok else f" — по заданию {c.mmsi}") if got else "")
        said += [q for q in quote(c.all(), lambda t: bool(_mmsi_found(t))) if q not in said]
    if st == "unsure" or (st == "no" and low(us, c.thr)):
        return R(None, "Название распознано неуверенно: прослушайте запись.", said, found)
    if st == "no":
        return R(0, f"Своё судно ({c.ship}) не названо: 0 баллов.", said, found)
    if mm_ok:
        return R(1, "Судно названо" + (" и MMSI передан верно." if need_mmsi else "."), said, found)
    return R(0.5, "Судно названо, но MMSI не передан или неверен: половина баллов.", said, found)


def _all_pos(us):
    lats, lons = [], []
    for u in us:
        a, b = positions(u["toks"])
        lats += a
        lons += b
    return lats, lons


def chk_position(c):
    lat_e, lon_e = c.pos
    if lat_e is None:
        return R(0, "В карточке нет координат.")
    lats, lons = _all_pos(c.all())
    ok = lambda vals, e: bool(vals) and abs(vals[-1] - e) <= POS_TOL + 1e-9
    ok_lat, ok_lon = ok(lats, lat_e), ok(lons, lon_e)
    c.numeric += [("широта", bool(lats)), ("долгота", bool(lons))]
    said = quote(c.all(), lambda t: any(positions(t)))
    found = (f"широта {fmt_pos(lats[-1]) if lats else 'не названа'}"
             + (" — верно" if ok_lat else (f" — по заданию {fmt_pos(lat_e)}" if lats else "")) + "; "
             + f"долгота {fmt_pos(lons[-1], False) if lons else 'не названа'}"
             + (" — верно" if ok_lon else (f" — по заданию {fmt_pos(lon_e, False)}" if lons else "")))
    if not lats and not lons:
        if low(c.all(), c.thr):
            return R(None, "Координаты не найдены, а запись распознана неуверенно: прослушайте запись.", said, found)
        return R(0, "Координаты не названы: 0 баллов.", said, found)
    if low(c.all(), c.thr):  # ТЗ А.1: неуверенно распознанные координаты — экзаменатору
        return R(None, "Координаты распознаны неуверенно: решение за экзаменатором.", said, found)
    corrected = (lats and abs(lats[0] - lat_e) > POS_TOL and ok_lat) or (lons and abs(lons[0] - lon_e) > POS_TOL and ok_lon)
    c.pos_wrong = bool((lats and not ok_lat) or (lons and not ok_lon))
    if ok_lat and ok_lon:
        if corrected:
            return R(0.5, "Координаты исправлены в ходе обмена: половина баллов.", said, found)
        return R(1, "Широта и долгота с полушариями верны.", said, found)
    if ok_lat or ok_lon:
        return R(0.5, "Верна только " + ("широта" if ok_lat else "долгота") + ": половина баллов.", said, found)
    return R(0, "Названы другие координаты: 0 баллов.", said, found)


def _kw_item(c, kws, what, ok_txt, no_txt):
    us = c.all()
    t = toks_of(us)
    pos = [k for k in kws if find_kw(t, [k], False)]
    neg = [k for k in kws if find_kw(t, [k], True)]
    said = quote(us, lambda x: find_kw(x, kws, None))
    if pos:
        return R(1, ok_txt, said, f"«{pos[0]}»")
    if neg:
        return R(0, f"{what}: сказано с отрицанием, смысл противоположный: 0 баллов.", said,
                 f"только с отрицанием: «{neg[0]}»")
    if low(us, c.thr):
        return R(None, f"{what}: не найдено, а запись распознана неуверенно, прослушайте запись.", said, "не названо")
    return R(0, no_txt + ": 0 баллов.", said, "не названо")


def chk_nature(c):
    return _kw_item(c, c.keys.get("nature", []), "Характер происшествия", "Характер происшествия назван.",
                    "Характер происшествия не назван")


def chk_assist(c):
    return _kw_item(c, c.keys.get("assist", ASSIST), "Требуемая помощь", "Требуемая помощь названа.",
                    "Требуемая помощь не названа")


def chk_pob(c):
    vals = []
    for u in c.all():
        vals += pob_values(u["toks"])
    exp = c.p.get("people_on_board")
    ok = bool(vals) and vals[-1] == exp
    c.numeric.append(("люди на борту", bool(vals)))
    said = quote(c.all(), lambda t: bool(pob_values(t)))
    found = (f"{vals[-1]} чел." + (" — верно" if ok else f" — по заданию {exp}")) if vals else "число людей не названо"
    if ok:
        return R(1, "Число людей верно.", said, found)
    if not vals and low(c.all(), c.thr):
        return R(None, "Число людей не найдено, а запись распознана неуверенно: прослушайте запись.", said, found)
    return R(0, "Число людей " + ("неверно" if vals else "не названо") + ": 0 баллов.", said, found)


def _mayday_name(t, name):
    return any(w == "mayday" and name_score(t[k + 1:k + 4], name) >= NAME_OK for k, w in enumerate(t))


def _this_is_name(t, name):
    return any(t[k:k + 2] == ["this", "is"] and name_score(t[k + 2:k + 6], name) >= NAME_OK for k in range(len(t)))


def chk_mayday_struct(c):
    us = c.msg or c.all()
    t = toks_of(us)
    n = count(t, "mayday")
    parts = [(f"MAYDAY ×3 (распознано {n})", n >= REPEAT_MIN, 3), ("THIS IS + название", _this_is_name(t, c.ship), 2),
             ("повтор «MAYDAY + название» перед сведениями", _mayday_name(t, c.ship), 1), ("OVER в конце", has(t, "over"), 2)]
    pts = sum(p for _n, ok, p in parts if ok)
    found = "; ".join(f"{nm} — {yes(ok)}" for nm, ok, _p in parts)
    said = quote(us, lambda x: count(x, "mayday") > 0 or has(x, "this is", "over"))
    if n == 0:
        return R(0, "Сигнал бедствия MAYDAY не произнесён: пункт не засчитан.", said, found)
    if pts >= 7:
        return R(1, f"Построение полное ({pts} из 8 элементов по весу).", said, found)
    if pts >= 4:
        return R(0.5, f"Построение неполное ({pts} из 8 по весу): половина баллов.", said, found)
    return R(0, f"Построение не выполнено ({pts} из 8 по весу).", said, found)


def chk_panpan_struct(c):
    us = c.msg or c.all()
    t = toks_of(us)
    n = count(t, "pan")
    if c.e.get("address") == "all":
        addr = ("адресат ALL STATIONS", has(t, "all stations"))
    else:
        addr = (f"адресат {c.coast}", name_score(t, c.coast) >= NAME_OK or has(t, "all stations"))
    parts = [(f"PAN PAN ×3 (распознано PAN {n})", n >= 2 * REPEAT_MIN), addr,
             ("THIS IS + название", _this_is_name(t, c.ship)), ("OVER в конце", has(t, "over", "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{nm} — {yes(ok)}" for nm, ok in parts)
    said = quote(us, lambda x: count(x, "pan") > 0 or count(x, "mayday") > 0 or has(x, "this is", "all stations", "over"))
    if n == 0:
        wrong = " Сказано MAYDAY: это сигнал бедствия, а здесь срочность." if count(t, "mayday") else ""
        return R(0, "Сигнал срочности PAN PAN не произнесён: пункт не засчитан." + wrong, said, found)
    if k == 4:
        return R(1, "Построение полное.", said, found)
    if k >= 3:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    return R(0, "Построение не выполнено.", said, found)


CANCEL = ["cancel", "cancelled", "canceled", "cancelling", "canceling", "cancellation"]


def chk_cancel(c):
    us = c.msg or c.all()
    t = toks_of(us)
    ok = (find_kw(t, CANCEL, False) and find_kw(t, ["distress", "alert", "mayday"], None)) or has(t, "false alert", "false distress")
    said = quote(us, lambda x: find_kw(x, CANCEL + ["false"], None))
    if ok:
        return R(1, "Сказано, что отменяется собственный сигнал бедствия.", said, "CANCEL … DISTRESS ALERT")
    if low(us, c.thr):
        return R(None, "Слова отмены не найдены, а запись распознана неуверенно: прослушайте запись.", said, "не названо")
    return R(0, "Не сказано, что отменяется сигнал бедствия: 0 баллов.", said, "не названо")


def chk_time_pos(c):
    ts = []
    for u in c.all():
        ts += times(u["toks"])
    at = (c.p.get("alert_time") or "").replace(":", "")
    ok_t = at in ts
    lat_e, lon_e = c.pos
    lats, lons = _all_pos(c.all())
    ok_p = bool(lats and lons) and abs(lats[-1] - lat_e) <= POS_TOL and abs(lons[-1] - lon_e) <= POS_TOL
    c.numeric += [("время сигнала", bool(ts)), ("положение", bool(lats or lons))]
    said = quote(c.all(), lambda t: bool(times(t)) or any(positions(t)))
    found = (f"время: {(ts[-1][:2] + ':' + ts[-1][2:]) if ts else 'не названо'}" + (" — верно" if ok_t else (f" — по заданию {c.p.get('alert_time')}" if ts else ""))
             + f"; положение: {(fmt_pos(lats[-1]) + ' ' + fmt_pos(lons[-1], False)) if lats and lons else 'не названо'}" + (" — верно" if ok_p else ""))
    if ok_t and ok_p:
        return R(1, "Время и положение отменяемого сигнала верны.", said, found)
    if ok_t or ok_p:
        return R(0.5, "Верно только " + ("время" if ok_t else "положение") + ": половина баллов.", said, found)
    if not ts and not lats and low(c.all(), c.thr):
        return R(None, "Время и положение не найдены, а запись распознана неуверенно.", said, found)
    return R(0, "Время и положение отменяемого сигнала не названы или неверны: 0 баллов.", said, found)


def chk_noassist(c):
    t = toks_of(c.all())
    said = quote(c.all(), lambda x: find_kw(x, ["assistance", "help"], None))
    if find_kw(t, ["assistance", "help"], True):
        return R(1, "Сказано, что помощь не требуется.", said, "NO ASSISTANCE REQUIRED")
    if find_kw(t, ["assistance", "help"], False):
        return R(0, "Помощь упомянута без отрицания: смысл противоположный, 0 баллов.", said, "«assistance» без NO")
    if low(c.all(), c.thr):
        return R(None, "Не найдено, а запись распознана неуверенно.", said, "не названо")
    return R(0, "Нет слов NO ASSISTANCE REQUIRED: 0 баллов.", said, "не названо")


def chk_cancel_struct(c):
    us = c.msg or c.all()
    t = toks_of(us)
    n = count(t, "all stations")
    parts = [(f"ALL STATIONS ×3 (распознано {n})", n >= REPEAT_MIN), ("THIS IS + название", _this_is_name(t, c.ship)),
             ("CANCEL MY DISTRESS ALERT", find_kw(t, CANCEL, False)), ("OVER/OUT в конце", has(t, "out", "over"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{nm} — {yes(ok)}" for nm, ok in parts)
    said = quote(us, lambda x: has(x, "all stations", "this is", "over", "out") or find_kw(x, CANCEL, None))
    if k == 4:
        return R(1, "Построение полное.", said, found)
    if k == 3:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    return R(0, "Построение не выполнено.", said, found)


def chk_clarity(c):
    """Разборчивость и числа: уверенность распознавания + числа (координаты, люди, время, MMSI) распознаны как числа.
    Верность самих значений оценена в своих пунктах."""
    us = c.all()
    if not us:
        return R(0, "Речи нет: 0 баллов.", None, "передач с речью нет")
    if any(u.get("error") for u in us):
        return R(None, "Часть записей не распознана: прослушайте запись.", None, "есть нераспознанные записи")
    confs = [u["conf"] for u in us if u.get("conf") is not None]
    mean = sum(confs) / len(confs) if confs else 0
    got = [n for n, f in c.numeric if f]
    found = f"уверенность распознавания {round(mean * 100)}%; числа распознаны: {', '.join(got) if got else 'нет'}"
    if mean < c.thr:
        return R(None, "Низкая уверенность распознавания: прослушайте запись.", None, found)
    if not got:
        return R(0, "Ни одно обязательное число не распознано: 0 баллов.", None, found)
    if mean >= CLEAR and len(got) * 2 >= len(c.numeric):
        return R(1, "Речь разборчива, числа распознаются.", None, found)
    return R(0.5, "Разборчивость средняя или распознана только часть чисел: половина баллов.", None, found)


# --- взаимодействие (ответ на вопрос берега)

FIELD_NAMES = {"pob": "число людей", "assist": "требуемая помощь", "noassist": "помощь не требуется",
               "alerttime": "время сигнала", "pos": "положение", "control": "удаётся ли остановить воду",
               "abandon": "оставляете ли судно", "age:34": "возраст", "condition": "состояние",
               "medicine": "лекарства", "hour": "время ремонта", "drift_dir": "направление дрейфа",
               "knots:1.5": "скорость дрейфа", "source": "источник положения", "fixtime": "время положения",
               "num:20": "размер (20 футов)", "neg:lit|light|lights|lighted|lighting": "огней нет", "num:4": "номер буя",
               "time:1910": "время 19:10", "num:8": "длина (8 м)", "kw:south|southward|southwards|southerly": "дрейф на юг"}


def _answer_fields(c):
    if c.sid == "S03":
        if c.e.get("gnss_fault"):
            return ["pos", "pob"]
        return c.keys.get("q", KEYS["S03"]["_default_q"])
    if c.sid == "S05":
        return c.keys.get("q", [])
    if c.sid == "S07":
        return KEYS["S07"]["_q_" + c.e.get("branch", "B1")]
    if c.sid == "S06":
        return c.keys.get("q", [])
    if c.sid == "S08":
        return KEYS["S08"]["_q_" + c.e.get("branch", "B1")]
    return []


def _field_ok(c, f, t):
    if f == "pob":
        v = pob_values(t) or [int(x) for x in numbers(t) if re.fullmatch(r"\d{1,2}", x)]
        return bool(v) and v[-1] == c.p.get("people_on_board")
    if f == "assist":
        return find_kw(t, ASSIST, False)
    if f == "noassist":
        return find_kw(t, ["assistance", "help"], True)
    if f == "alerttime":
        return (c.p.get("alert_time") or "").replace(":", "") in times(t)
    if f == "pos":
        a, b = positions(t)
        return bool(a and b) and abs(a[-1] - c.pos[0]) <= POS_TOL and abs(b[-1] - c.pos[1]) <= POS_TOL
    if f == "control":   # поступление воды не удаётся остановить
        return find_kw(t, ["control", "controlled", "stop", "stopped", "pumps", "coping"], True) or has(t, "negative")
    if f == "abandon":
        return find_kw(t, ["abandon", "abandoning", "abandoned", "leave", "leaving"], None) or \
            has(t, "affirmative", "negative", "yes", "no")
    if f.startswith("age:"):
        return f.split(":")[1] in numbers(t)
    if f == "condition":
        return find_kw(t, ["conscious", "unconscious", "pain", "breathing", "awake", "stable", "condition"], None)
    if f == "medicine":
        return find_kw(t, ["medicine", "medicines", "medication", "drugs", "pills", "treatment"], True) or \
            has(t, "nothing given", "none given", "none")
    if f == "hour":
        return has(t, "1 hour", "an hour", "one hour", "60 minutes", "a hour") or ("1" in numbers(t) and "hour" in t)
    if f == "drift_dir":
        return has(t, "north east", "northeast", "ne", "north eastern", "north easterly", "nord east")
    if f.startswith("knots:"):
        return f.split(":")[1] in numbers(t)
    if f.startswith("num:"):
        return f.split(":")[1] in numbers(t)
    if f.startswith("time:"):
        return f.split(":")[1] in times(t)
    if f.startswith("kw:"):
        return find_kw(t, f[3:].split("|"), False)
    if f.startswith("neg:"):   # сказано с отрицанием («no lights», «not lit») или словом «unlit/dark»
        return find_kw(t, f[4:].split("|"), True) or has(t, "unlit", "unlighted", "dark", "negative")
    if f == "source":
        return _s08_source(t)
    if f == "fixtime":
        return c.e.get("fix_time", "") in times(t)
    return False


def _reply_eval(c):
    fields = _answer_fields(c)
    t = toks_of(c.reply)
    res = [(f, _field_ok(c, f, t)) for f in fields]
    found = "; ".join(f"{FIELD_NAMES.get(f, f)} — {'верно' if ok else 'нет'}" for f, ok in res)
    said = [f"передача {u['n']}: «{u['text']}»" for u in c.reply][:3]
    return res, found, said


def chk_understand(c):
    """Понял запрос берега: в ответе есть хотя бы одно из запрошенных сведений. Ответ не по делу — 0."""
    if c.sid == "S01":
        return chk_s01_understand(c)
    if c.main_q is None:
        return R(0, "Береговая станция не задала вопрос: до обмена не дошли.", [], "вопроса берега не было")
    if not c.reply:
        return R(0, "На вопрос берега не ответили: 0 баллов.", [], "ответа нет")
    res, found, said = _reply_eval(c)
    if any(ok for _f, ok in res):
        return R(1, "Ответ по существу вопроса берега.", said, found)
    if low(c.reply, c.thr):
        return R(None, "Ответ распознан неуверенно: прослушайте запись.", said, found)
    return R(0, "В ответе нет ни одного запрошенного сведения: 0 баллов.", said, found)


def chk_answer(c):
    if c.sid == "S01":
        return chk_s01_confirm(c)
    if c.main_q is None or not c.reply:
        return R(0, "Ответа берегу нет: 0 баллов.", [], "ответа нет")
    res, found, said = _reply_eval(c)
    k = sum(ok for _f, ok in res)
    f = _frac(k, len(res))
    if f < 1 and low(c.reply, c.thr):
        return R(None, "Ответ распознан неуверенно: прослушайте запись.", said, found)
    note = {1: "Все запрошенные сведения переданы верно.", 0.5: "Верна только часть запрошенных сведений: половина баллов.",
            0: "Запрошенные сведения не переданы: 0 баллов."}[f]
    return R(f, note, said, found)


# --- S01: вызов береговой станции

def _s01_q(c, key):
    steps = c.e.get("dialog", [])
    for k, st in enumerate(steps):
        if st.get("key") == key and k < len(c.qs):
            return c.qs[k]
    return None


def _between(c, a, b):
    return [u for u in c.us if (a is None or u["i"] > a) and (b is None or u["i"] < b)]


def chk_s01_addressee(c):
    first_q = c.qs[0] if c.qs else None
    call = _between(c, None, first_q)
    st, said, found = _name_part(c, call, c.coast, "адресат")
    if st == "ok":
        return R(1, "Береговая станция названа.", said, found)
    if st == "unsure" or low(call, c.thr):
        return R(None, "Название береговой станции распознано неуверенно: прослушайте запись.", said, found)
    return R(0, "Береговая станция не названа: 0 баллов.", said, found)


def chk_s01_ident(c):
    call = _between(c, None, _s01_q(c, "assign"))
    t = toks_of(call)
    st, said, found = _name_part(c, call, c.ship, "название")
    b2 = c.e.get("branch") == "B2"
    if b2:
        sa = _s01_q(c, "say_again")
        after = _between(c, sa, _s01_q(c, "assign")) if sa is not None else []
        cs_ok = bool(c.cs) and phonetic_callsign(toks_of(after), c.cs)
        said += [q for q in quote(after, lambda x: bool(_letter_runs(x))) if q not in said]
    else:
        cs_ok = bool(c.cs) and callsign_said(t, c.cs)
        said += [q for q in quote(call, lambda x: bool(_letter_runs(x))) if q not in said]
    runs = [r for r in _letter_runs(t) if len(r) >= 3]
    found += f"; позывной: {runs[-1] if runs else 'не назван'}" + (f" — верно" if cs_ok else (f" — нужно {c.cs}" if c.cs else ""))
    if b2:
        found += " (после просьбы берега нужен по фонетическому алфавиту)"
    if st == "ok" and cs_ok:
        return R(1, "Название судна и позывной переданы.", said, found)
    if st == "unsure" or ((st == "no" or not cs_ok) and low(call, c.thr)):
        return R(None, "Идентификация распознана неуверенно: прослушайте запись.", said, found)
    if st == "ok" or cs_ok:
        return R(0.5, ("Позывной не передан" if st == "ok" else "Название судна не названо") + ": половина баллов.", said, found)
    return R(0, "Ни название, ни позывной не названы: 0 баллов.", said, found)


def chk_s01_channel(c):
    q = _s01_q(c, "assign")
    w = str(c.e.get("work_channel"))
    if q is None:
        return R(0, "Береговая станция ещё не назначила рабочий канал.", [], "канал не назначен")
    after = _between(c, q, _s01_q(c, "confirm"))[:1]
    ok = any(w in numbers(u["toks"][:14]) for u in after)
    c.numeric.append(("рабочий канал", ok))
    said = [f"передача {u['n']}: «{u['text']}»" for u in after]
    found = f"канал {w}: " + ("повторён" if ok else "не повторён")
    if ok:
        return R(1, f"Канал {w} повторён голосом.", said, found)
    if after and low(after, c.thr):
        return R(None, "Ответ на назначение канала распознан неуверенно.", said, found)
    return R(0, f"Канал {w} не повторён: 0 баллов.", said, found)


S01_LABEL = {"time": "время", "draft": "осадка", "pob": "люди на борту", "kw": "сведение"}


def chk_s01_message(c):
    q = _s01_q(c, "assign")
    msg = _between(c, q, _s01_q(c, "confirm")) if q is not None else []
    t = toks_of(msg)
    items = c.keys.get("msg", [])
    parts = []
    for it in items:
        kind, _, val = it.partition(":")
        if kind == "time":
            good = val in times(t)
            c.numeric.append(("время", bool(times(t))))
            parts.append((f"время {val[:2]}:{val[2:]}", good))
        elif kind == "draft":
            good = val in numbers(t)
            c.numeric.append(("осадка", any("." in x for x in numbers(t))))
            parts.append((f"осадка {val}", good))
        elif kind == "pob":
            v = pob_values(t)
            good = bool(v) and v[-1] == int(val)
            c.numeric.append(("люди на борту", bool(v)))
            parts.append((f"{val} человек", good))
        else:
            words = val.split("|")
            good = find_kw(t, words, False)
            parts.append((words[0], good))
    ok = sum(g for _n, g in parts)
    found = "; ".join(f"{n} — {'есть' if g else 'нет'}" for n, g in parts)
    said = [f"передача {u['n']}: «{u['text']}»" for u in msg][:3]
    if not msg:
        return R(0, "Служебное сообщение на рабочем канале не передано: 0 баллов.", [], "сообщения нет")
    f = _frac(ok, len(parts))
    if f < 1 and low(msg, c.thr):
        return R(None, "Сообщение распознано неуверенно: прослушайте запись.", said, found)
    return R(f, {1: "Все служебные данные переданы.", 0.5: "Передана только часть данных: половина баллов.",
                 0: "Служебные данные не переданы: 0 баллов."}[f], said, found)


def chk_s01_struct(c):
    first_q = c.qs[0] if c.qs else None
    call_us = _between(c, None, first_q)
    call = toks_of(call_us)
    allt = toks_of(c.us)
    parts = [("адресат в начале вызова", bool(call) and name_score(call[:6], c.coast) >= NAME_OK),
             ("THIS IS + название", _this_is_name(call, c.ship)), ("OVER после реплик", has(allt, "over")),
             ("OUT в конце связи", has(toks_of(c.us[-1:]), "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = quote(c.us, lambda x: has(x, "this is", "over", "out"), 4)
    if k == 4:
        return R(1, "Построение полное.", said, found)
    if k == 3:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    if low(c.us, c.thr):
        return R(None, "Построение распознано неуверенно.", said, found)
    return R(0, "Построение не выполнено.", said, found)


def chk_s01_understand(c):
    parts = []
    sa = _s01_q(c, "say_again")
    if c.e.get("branch") == "B2":
        parts.append(("позывной повторён по фонетическому алфавиту",
                      sa is not None and bool(c.cs) and phonetic_callsign(toks_of(_between(c, sa, _s01_q(c, "assign"))), c.cs)))
    q = _s01_q(c, "assign")
    after = _between(c, q, _s01_q(c, "confirm")) if q is not None else []
    parts.append((f"переход на канал {c.e.get('work_channel')} и связь на нём",
                  bool(after) and any(u["ch"] == c.e.get("work_channel") for u in after)))
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    if all(ok for _n, ok in parts):
        return R(1, "Указания берега выполнены.", None, found)
    if len(parts) == 2 and any(ok for _n, ok in parts):
        return R(0.5, "Выполнено одно из двух указаний берега: половина баллов.", None, found)
    return R(0, "Указания берега не выполнены: 0 баллов.", None, found)


def chk_s01_confirm(c):
    q = _s01_q(c, "confirm")
    if q is None:
        return R(0, "До подтверждения берега не дошли.", [], "берег ещё не подтвердил")
    after = _between(c, q, None)
    t = toks_of(after)
    ack = has(t, "received", "roger", "understood", "copied", "thank you", "thanks", "all received") or \
        any(find_kw(t, [k], None) or k in numbers(t) for k in c.keys.get("ack", []))
    out = has(t, "out")
    said = [f"передача {u['n']}: «{u['text']}»" for u in after][:2]
    found = f"подтверждение (RECEIVED / повтор данных) — {yes(ack)}; OUT — {yes(out)}"
    if ack and out:
        return R(1, "Данные берега подтверждены, связь завершена.", said, found)
    if ack or out:
        return R(0.5, "Есть только " + ("подтверждение" if ack else "OUT") + ": половина баллов.", said, found)
    if after and low(after, c.thr):
        return R(None, "Ответ распознан неуверенно.", said, found)
    return R(0, "Нет подтверждения и завершения связи: 0 баллов.", said, found)


# --- S02: индивидуальный DSC-вызов судна и связь на рабочем канале

def _s02_idx(c, key):
    """Индекс первой реплики вызываемого судна с ключом key ("able", "unable", "voice") в журнале попытки."""
    for i in c.qs:
        if c.seq[i][1].get("key") == key:
            return i
    return None


def _s02_call(c):
    """Передачи кадета после подтверждения судна и до его голосовой реплики: вызов и сообщение на рабочем канале."""
    a = _s02_idx(c, "able")
    if a is None:
        return []
    return _between(c, a, _s02_idx(c, "voice"))


def chk_s02_addressee(c):
    call = _s02_call(c)
    if not call:
        return R(0, "Голосового вызова судна после подтверждения не было: 0 баллов.", [], "вызова нет")
    st, said, found = _name_part(c, call, c.coast, "адресат")
    if st == "ok":
        return R(1, "Вызываемое судно названо.", said, found)
    if st == "unsure" or low(call, c.thr):
        return R(None, "Название вызываемого судна распознано неуверенно: прослушайте запись.", said, found)
    return R(0, "Вызываемое судно не названо: 0 баллов.", said, found)


def chk_s02_ident(c):
    call = _s02_call(c)
    if not call:
        return R(0, "Голосового вызова судна после подтверждения не было: 0 баллов.", [], "вызова нет")
    st, said, found = _name_part(c, call, c.ship, "название")
    if st == "ok":
        return R(1, "Своё судно названо.", said, found)
    if st == "unsure" or low(call, c.thr):
        return R(None, "Название своего судна распознано неуверенно: прослушайте запись.", said, found)
    return R(0, f"Своё судно ({c.ship}) не названо: 0 баллов.", said, found)


def chk_s02_channel(c):
    call = _s02_call(c)
    ch = c.e.get("work_channel")
    able = _s02_idx(c, "able")
    if able is not None:
        ch = c.seq[able][1].get("wch") or ch
    if not call:
        return R(0, "Голосового вызова судна после подтверждения не было: 0 баллов.", [], "вызова нет")
    nums = [int(x) for u in call[:2] for x in numbers(u["toks"]) if str(x).isdigit()]
    ok = ch in nums
    c.numeric.append(("рабочий канал", bool(nums)))
    said = [f"передача {u['n']}: «{u['text']}»" for u in call[:2]]
    found = f"канал {ch:02d}: " + ("назван" if ok else "не назван")
    if ok:
        return R(1, f"Рабочий канал {ch:02d} назван голосом.", said, found)
    if low(call, c.thr):
        return R(None, "Канал распознан неуверенно: прослушайте запись.", said, found)
    return R(0, f"Рабочий канал {ch:02d} голосом не назван: 0 баллов.", said, found)


def chk_s02_message(c):
    call = _s02_call(c)
    t = toks_of(call)
    parts = []
    for it in c.keys.get("msg", []):
        kind, _, val = it.partition(":")
        if kind == "time":
            good = val in times(t)
            c.numeric.append(("время", bool(times(t))))
            parts.append((f"время {val[:2]}:{val[2:]}", good))
        else:
            words = val.split("|")
            parts.append((words[0], find_kw(t, words, False)))
    said = [f"передача {u['n']}: «{u['text']}»" for u in call][:3]
    if not call:
        return R(0, "Сообщение на рабочем канале не передано: 0 баллов.", [], "сообщения нет")
    ok = sum(g for _n, g in parts)
    found = "; ".join(f"{n} — {'есть' if g else 'нет'}" for n, g in parts)
    f = _frac(ok, len(parts))
    if f < 1 and low(call, c.thr):
        return R(None, "Сообщение распознано неуверенно: прослушайте запись.", said, found)
    return R(f, {1: "Вся суть сообщения передана.", 0.5: "Передана только часть сути: половина баллов.",
                 0: "Суть сообщения не передана: 0 баллов."}[f], said, found)


def chk_s02_struct(c):
    call_us = _s02_call(c)
    call = toks_of(call_us)
    allt = toks_of(c.us)
    parts = [("адресат в начале вызова", bool(call) and name_score(call[:6], c.coast) >= NAME_OK),
             ("THIS IS + своё судно", _this_is_name(call, c.ship)), ("OVER после реплик", has(allt, "over")),
             ("OUT в конце связи", has(toks_of(c.us[-1:]), "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = quote(c.us, lambda x: has(x, "this is", "over", "out"), 4)
    if k == 4:
        return R(1, "Построение полное.", said, found)
    if k == 3:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    if low(c.us, c.thr):
        return R(None, "Построение распознано неуверенно.", said, found)
    return R(0, "Построение не выполнено.", said, found)


def chk_s02_understand(c):
    parts = []
    if c.e.get("branch") == "B2":
        un = _s02_idx(c, "unable")
        alt = c.e.get("alt_channel")
        again = un is not None and any(
            i > un and cc == "ind_sent" and d.get("wch") == alt for i, (cc, d) in enumerate(c.seq))
        parts.append((f"после отказа повторён вызов на канале {alt}", again))
    able = _s02_idx(c, "able")
    ch = c.seq[able][1].get("wch") if able is not None else None
    after = _between(c, able, _s02_idx(c, "voice")) if able is not None else []
    parts.append((f"связь на канале {ch if ch is not None else c.e.get('work_channel')}",
                  bool(after) and any(u["ch"] == ch for u in after)))
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    k = sum(ok for _n, ok in parts)
    if k == len(parts):
        return R(1, "Ответы судна поняты и выполнены.", None, found)
    if k and len(parts) == 2:
        return R(0.5, "Выполнено одно из двух: половина баллов.", None, found)
    return R(0, "Ответы судна не выполнены: 0 баллов.", None, found)


def chk_s02_confirm(c):
    q = _s02_idx(c, "voice")
    if q is None:
        return R(0, "До голосовой реплики судна не дошли.", [], "судно ещё не ответило")
    after = _between(c, q, None)
    t = toks_of(after)
    ack = has(t, "received", "roger", "understood", "copied", "agreed", "agree", "thank you", "thanks", "all received")
    out = has(t, "out")
    said = [f"передача {u['n']}: «{u['text']}»" for u in after][:2]
    found = f"подтверждение (RECEIVED / AGREED) — {yes(ack)}; OUT — {yes(out)}"
    if ack and out:
        return R(1, "Ответ судна подтверждён, связь завершена.", said, found)
    if ack or out:
        return R(0.5, "Есть только " + ("подтверждение" if ack else "OUT") + ": половина баллов.", said, found)
    if after and low(after, c.thr):
        return R(None, "Ответ распознан неуверенно.", said, found)
    return R(0, "Нет подтверждения и завершения связи: 0 баллов.", said, found)


# --- S06: сообщение безопасности SECURITE (версия 13.2)

SEC_RE = re.compile(r"\b(secur\w*|sekur\w*|sicur\w*|securi?t[ae]y?)\b")


def count_securite(toks):
    s = " ".join(toks)
    return len(SEC_RE.findall(s)) + len(re.findall(r"\bsay cur(e|i)\w*", s))


def chk_s06_hazard_pos(c):
    """Место опасности: широта и долгота с полушариями (допуск 0,1′). Последнее названное значение — итоговое."""
    r = chk_position(c)
    if r["frac"] is not None:
        r["note"] = r["note"].replace("Координаты", "Координаты опасности").replace("Широта и долгота", "Место опасности: широта и долгота")
    return r


def chk_s06_nature(c):
    return _kw_item(c, c.keys.get("nature", []), "Описание опасности", "Опасность описана.", "Опасность не описана")


def chk_obs_time(c, key, label):
    want = (c.p.get(key) or "").replace(":", "")
    ts = []
    for u in c.all():
        ts += times(u["toks"])
    c.numeric.append((label, bool(ts)))
    said = quote(c.all(), lambda t: bool(times(t)))
    found = (f"{ts[-1][:2]}:{ts[-1][2:]}" + (" — верно" if want in ts else f" — по заданию {want[:2]}:{want[2:]}")) if ts else "время не названо"
    if want in ts:
        return R(1, f"{label.capitalize()} названо верно.", said, found)
    if not ts and low(c.all(), c.thr):
        return R(None, f"{label.capitalize()} не найдено, а запись распознана неуверенно: прослушайте запись.", said, found)
    return R(0, f"{label.capitalize()} " + ("неверно" if ts else "не названо") + ": 0 баллов.", said, found)


def chk_s06_time(c):
    return chk_obs_time(c, "obs_time", "время обнаружения")


def chk_securite_struct(c):
    us = c.msg or c.all()
    t = toks_of(us)
    n = count_securite(t)
    parts = [(f"SECURITE ×3 (распознано {n})", n >= REPEAT_MIN), ("ALL STATIONS", has(t, "all stations", "all ships")),
             ("THIS IS + название", _this_is_name(t, c.ship)), ("OVER/OUT в конце", has(t, "over", "out"))]
    if not c.e.get("ch_lock"):  # ветвь 1: в объявлении назван рабочий канал (если объявляли голосом)
        v16 = [u for u in us if u["ch"] == 16]
        if v16:
            w = str(c.e.get("work_channel"))
            parts.append((f"рабочий канал {w} назван в объявлении на 16", any(w in numbers(u["toks"]) for u in v16)))
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{nm} — {yes(ok)}" for nm, ok in parts)
    said = quote(us, lambda x: count_securite(x) > 0 or has(x, "this is", "all stations", "over", "out"))
    if n == 0:
        wrong = " Сказано PAN PAN или MAYDAY: это другая категория, здесь нужна безопасность." if (count(t, "pan") or count(t, "mayday")) else ""
        return R(0, "Сигнал безопасности SECURITE не произнесён: пункт не засчитан." + wrong, said, found)
    if k == len(parts):
        return R(1, "Построение полное.", said, found)
    if k >= len(parts) - 1:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    return R(0, "Построение не выполнено.", said, found)


# --- S08: потеря или устаревание GNSS (версия 13.2)

SOURCE_KW = ["manual", "manually", "radar", "dead reckoning", "reckoning", "bearing", "bearings", "range", "ranges",
             "chart", "observed", "observation", "visual", "estimated", "estimate", "dr"]


def _s08_source(t):
    if find_kw(t, SOURCE_KW, False):
        return True
    return has(t, "gps failure", "gnss failure", "gps failed", "gnss failed", "gps is out", "no gps", "no gnss",
               "gps not working", "gnss not working", "gps out of order", "gnss out of order", "without gps", "not from gps",
               "not by gps", "gps lost", "gnss lost", "lost gps", "lost gnss")


def chk_s08_ident(c):
    us = c.msg or c.all()
    t = toks_of(us)
    st, said, found = _name_part(c, us, c.ship, "название")
    cs_ok = bool(c.cs) and callsign_said(toks_of(c.all()), c.cs)
    said += [q for q in quote(c.all(), lambda x: bool(_letter_runs(x))) if q not in said]
    runs = [r for r in _letter_runs(toks_of(c.all())) if len(r) >= 3]
    found += f"; позывной: {runs[-1] if runs else 'не назван'}" + (" — верно" if cs_ok else (f" — нужно {c.cs}" if c.cs else ""))
    if st == "ok" and cs_ok:
        return R(1, "Название судна и позывной переданы.", said, found)
    if st == "unsure" or ((st == "no" or not cs_ok) and low(us, c.thr)):
        return R(None, "Идентификация распознана неуверенно: прослушайте запись.", said, found)
    if st == "ok" or cs_ok:
        return R(0.5, ("Позывной не передан" if st == "ok" else "Название судна не названо") + ": половина баллов.", said, found)
    return R(0, "Ни название, ни позывной не названы: 0 баллов.", said, found)


def chk_s08_time(c):
    return chk_obs_time(c, "fix_time", "время положения")


def chk_s08_source(c):
    us = c.all()
    t = toks_of(us)
    said = quote(us, lambda x: _s08_source(x) or find_kw(x, ["gps", "gnss", "satellite"], None))
    if _s08_source(t):
        return R(1, "Сказано, что положение определено не по GNSS (вручную, по РЛС, счислению).", said, "источник назван")
    if find_kw(t, ["gps", "gnss", "satellite"], False):
        return R(0, "Источником названа GNSS, хотя приёмник неисправен: 0 баллов.", said, "назван GNSS")
    if low(us, c.thr):
        return R(None, "Источник не найден, а запись распознана неуверенно: прослушайте запись.", said, "не назван")
    return R(0, "Источник положения не назван: 0 баллов.", said, "не назван")


def chk_s08_struct(c):
    us = c.msg or c.all()
    t = toks_of(us)
    first = toks_of(us[:1])
    parts = [("адресат в начале", bool(first) and name_score(first[:8], c.coast) >= NAME_OK),
             ("THIS IS + название", _this_is_name(t, c.ship)), ("слово POSITION", has(t, "position", "my position", "our position")),
             ("OVER/OUT в конце", has(t, "over", "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = quote(us, lambda x: has(x, "this is", "position", "over", "out"), 4)
    if k == 4:
        return R(1, "Построение полное.", said, found)
    if k == 3:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    if low(us, c.thr):
        return R(None, "Построение распознано неуверенно.", said, found)
    return R(0, "Построение не выполнено.", said, found)


# --- S12: проверка станции, голосовая проверка связи (ключи ответов "able" и "voice" те же, что у S02)

def chk_s12_message(c):
    r = chk_s02_message(c)
    return r


def chk_s12_understand(c):
    able = _s02_idx(c, "able")
    parts = []
    if c.e.get("branch") == "B2":
        parts.append(("после молчания станции тест-вызов повторён",
                      sum(1 for cc, d in c.seq if cc == "test_sent" and str(d.get("mmsi")) == c.e.get("mmsi")) >= 2))
    ch = c.e.get("work_channel")
    after = _between(c, able, _s02_idx(c, "voice")) if able is not None else []
    parts.append((f"проверка связи на канале {ch}", bool(after) and any(u["ch"] == ch for u in after)))
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    k = sum(ok for _n, ok in parts)
    if k == len(parts):
        return R(1, "Ответы станции поняты и выполнены.", None, found)
    if k and len(parts) == 2:
        return R(0.5, "Выполнено одно из двух: половина баллов.", None, found)
    return R(0, "Ответы станции не выполнены: 0 баллов.", None, found)


# --- S10: слабый сигнал и переспрос (ключи ответов судна: noisy, noisy2, clear, final)

def _s10_k(c, *names):
    for i in c.qs:
        if c.seq[i][1].get("key") in names:
            return i
    return None


def _s10_call(c):
    return _between(c, None, _s10_k(c, "noisy"))


def _s10_req(c):
    return _between(c, _s10_k(c, "noisy"), _s10_k(c, "clear"))


def chk_s10_addressee(c):
    call = _s10_call(c)
    if not call:
        return R(0, "Голосового вызова судна не было: 0 баллов.", [], "вызова нет")
    st, said, found = _name_part(c, call, c.coast, "адресат")
    if st == "ok":
        return R(1, "Вызываемое судно названо.", said, found)
    if st == "unsure" or low(call, c.thr):
        return R(None, "Название вызываемого судна распознано неуверенно: прослушайте запись.", said, found)
    return R(0, "Вызываемое судно не названо: 0 баллов.", said, found)


def chk_s10_ident(c):
    call = _s10_call(c)
    if not call:
        return R(0, "Голосового вызова судна не было: 0 баллов.", [], "вызова нет")
    st, said, found = _name_part(c, call, c.ship, "название")
    if st == "ok":
        return R(1, "Своё судно названо.", said, found)
    if st == "unsure" or low(call, c.thr):
        return R(None, "Название своего судна распознано неуверенно: прослушайте запись.", said, found)
    return R(0, f"Своё судно ({c.ship}) не названо: 0 баллов.", said, found)


def chk_s10_request(c):
    req = _s10_req(c)
    if _s10_k(c, "noisy") is None:
        return R(0, "Сообщение судна ещё не принято: запрашивать было нечего.", [], "сообщения с помехами не было")
    if not req:
        return R(0, "После помех повтор не запрошен: 0 баллов.", [], "запроса нет")
    t = toks_of(req)
    again = has(t, "say again", "repeat", "again", "once more")
    spell = has(t, "spell", "spelling", "phonetic", "phonetically", "letter by letter", "digit by digit", "figures", "slowly")
    need2 = c.e.get("need", 1) == 2
    said = [f"передача {u['n']}: «{u['text']}»" for u in req][:3]
    found = f"SAY AGAIN / REPEAT — {yes(again)}" + (f"; по буквам / по цифрам — {yes(spell)}" if need2 else "")
    if again and (not need2 or spell or len(req) >= 2):
        return R(1, "Повтор запрошен правильно.", said, found)
    if again or spell:
        return R(0.5, "Запрос есть, но неполный: половина баллов.", said, found)
    if low(req, c.thr):
        return R(None, "Запрос распознан неуверенно: прослушайте запись.", said, found)
    return R(0, "Запроса повтора (SAY AGAIN / REPEAT) нет: 0 баллов.", said, found)


def chk_s10_specific(c):
    req = _s10_req(c)
    if not req:
        return R(0, "Запроса не было: 0 баллов.", [], "запроса нет")
    t = toks_of(req)
    tm = has(t, "time", "hour", "utc")
    pos = has(t, "position", "latitude", "longitude", "north", "east", "minutes", "degrees", "coordinates")
    said = [f"передача {u['n']}: «{u['text']}»" for u in req][:3]
    found = f"назвали, что повторить: время — {yes(tm)}; положение — {yes(pos)}"
    # ТЗ п. 4.7.2: «отсутствие выдуманных сведений» — полные время или положение, которых судно не передавало
    ex_lat, ex_lon = parse_pos(c.e.get("fix_pos", ""))
    bad_t = [x for x in times(t) if x != c.e.get("fix_time")]
    la, lo = positions(t)
    bad_p = [x for x in la if ex_lat is None or abs(x - ex_lat) > POS_TOL + 1e-9] + \
            [x for x in lo if ex_lon is None or abs(x - ex_lon) > POS_TOL + 1e-9]
    if bad_t or bad_p:
        return R(0, "Названы время или положение, которых судно не передавало: сведения нельзя выдумывать. 0 баллов.", said,
                 found + "; названы данные, которых не было в передаче судна")
    if tm and pos:
        return R(1, "Названо, что именно нужно повторить.", said, found)
    if tm or pos:
        return R(0.5, "Названо только одно из двух: половина баллов.", said, found)
    if low(req, c.thr):
        return R(None, "Запрос распознан неуверенно: прослушайте запись.", said, found)
    return R(0, "Не названо, что именно повторить (время, положение): 0 баллов.", said, found)


def chk_s10_readback(c):
    clear = _s10_k(c, "clear")
    if clear is None:
        return R(0, "Чистой передачи данных не было: до повтора не дошли.", [], "судно ещё не передало данные чисто")
    after = _between(c, clear, None)
    t = toks_of(after)
    lats, lons = positions(t)
    ex_lat, ex_lon = parse_pos(c.e.get("fix_pos", ""))
    tm_ok = c.e.get("fix_time") in times(t)
    la_ok = ex_lat is not None and any(abs(x - ex_lat) <= POS_TOL + 1e-9 for x in lats)
    lo_ok = ex_lon is not None and any(abs(x - ex_lon) <= POS_TOL + 1e-9 for x in lons)
    c.numeric.append(("время", bool(times(t))))
    c.numeric.append(("положение", bool(lats and lons)))
    said = [f"передача {u['n']}: «{u['text']}»" for u in after][:2]
    found = f"время — {yes(tm_ok)}; широта — {yes(la_ok)}; долгота — {yes(lo_ok)}"
    k = tm_ok + la_ok + lo_ok
    if k == 3:
        return R(1, "Время и положение повторены верно.", said, found)
    if after and low(after, c.thr):
        return R(None, "Повтор данных распознан неуверенно: прослушайте запись.", said, found)
    if k >= 1:
        return R(0.5, "Верно повторена только часть данных: половина баллов.", said, found)
    return R(0, "Время и положение не повторены или названы неверно: 0 баллов.", said, found)


def chk_s10_struct(c):
    call = toks_of(_s10_call(c))
    req = toks_of(_s10_req(c))
    parts = [("THIS IS + своё судно", _this_is_name(call, c.ship)), ("OVER после запроса", has(req, "over")),
             ("OUT в конце связи", has(toks_of(c.us[-1:]), "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = quote(c.us, lambda x: has(x, "this is", "over", "out"), 4)
    if k == 3:
        return R(1, "Построение полное.", said, found)
    if k == 2:
        return R(0.5, "Построение неполное: половина баллов.", said, found)
    if low(c.us, c.thr):
        return R(None, "Построение распознано неуверенно.", said, found)
    return R(0, "Построение не выполнено.", said, found)


# порядок проверок = порядок пунктов voice_rubric в карточке
CHECKS = {
    "S03": [chk_ident, chk_position, chk_nature, chk_assist, chk_pob, chk_mayday_struct, chk_clarity,
            chk_understand, chk_answer],
    "S05": [chk_ident, chk_position, chk_nature, chk_assist, chk_panpan_struct, chk_clarity, chk_understand,
            chk_answer],
    "S07": [chk_ident, chk_cancel, chk_time_pos, chk_noassist, chk_cancel_struct, chk_clarity, chk_understand,
            chk_answer],
    "S01": [chk_s01_addressee, chk_s01_ident, chk_s01_channel, chk_s01_message, chk_s01_struct, chk_clarity,
            chk_s01_understand, chk_s01_confirm],
    "S02": [chk_s02_addressee, chk_s02_ident, chk_s02_channel, chk_s02_message, chk_s02_struct, chk_clarity,
            chk_s02_understand, chk_s02_confirm],
    "S06": [chk_ident, chk_s06_hazard_pos, chk_s06_nature, chk_s06_time, chk_securite_struct, chk_clarity,
            chk_understand, chk_answer],
    "S08": [chk_s08_ident, chk_position, chk_s08_time, chk_s08_source, chk_s08_struct, chk_clarity,
            chk_understand, chk_answer],
    "S12": [chk_s02_addressee, chk_s02_ident, chk_s02_channel, chk_s12_message, chk_s02_struct, chk_clarity,
            chk_s12_understand, chk_s02_confirm],
    "S10": [chk_s10_addressee, chk_s10_ident, chk_s10_readback, chk_s10_struct, chk_clarity, chk_s10_request,
            chk_s10_specific],
}
LATE = {chk_clarity}  # считается последней: нужны итоги числовых пунктов


def _pos_ever_ok(c):
    """13.2: была ли хоть одна передача с верными широтой и долготой. Если была, а последняя
    распознана иначе, это может быть ошибкой распознавания — критическую не ставим, балл за пункт
    всё равно считается по последнему значению."""
    lat_e, lon_e = c.pos
    if lat_e is None:
        return False
    for u in c.all():
        a, b = positions(u["toks"])
        if any(abs(x - lat_e) <= POS_TOL + 1e-9 for x in a) and any(abs(x - lon_e) <= POS_TOL + 1e-9 for x in b):
            return True
    return False


def evaluate_voice(sc, events):
    """Оценка речи: пункты (баллы, пояснение, цитаты, найденное), баллы «на проверке», критические ошибки."""
    rubric = sc.get("voice_rubric", [])
    checks = CHECKS.get(sc.get("scenario_id"))
    vmax = sum(v["points"] for v in rubric)
    if not checks or len(checks) != len(rubric):
        return {"version": VERSION, "items": [], "earned": 0, "max": vmax, "review_points": vmax,
                "critical": [], "note": "Для этого сценария правила оценки речи ещё не заданы."}
    c = Ctx(sc, events)
    res = [None] * len(rubric)
    order = [k for k, fn in enumerate(checks) if fn not in LATE] + [k for k, fn in enumerate(checks) if fn in LATE]
    for k in order:
        try:
            res[k] = checks[k](c)
        except Exception as err:  # ошибка правила не роняет подсчёт: пункт уходит на проверку
            res[k] = R(None, f"Ошибка правила ({type(err).__name__}): нужна проверка.")
    items, earned, review = [], 0, 0
    for it, r in zip(rubric, res):
        pts, frac = it["points"], r["frac"]
        if frac is None:
            status, got = "review", 0
            review += pts
        else:
            got = pts if frac == 1 else (pts // 2 if frac == 0.5 else 0)
            status = "ok" if got == pts else ("fail" if got == 0 else "partial")
        earned += got
        items.append({"group": it["group"], "title": it["title"], "points": pts, "earned": got, "status": status,
                      "note": r["note"], "said": r["said"], "found": r["found"]})
    critical = []
    if c.sid == "S03" and c.pos_wrong and not low(c.all(), c.thr):
        critical.append({"id": "S03-VOICE-POS", "title": "Передано неверное местоположение и не исправлено",
                         "note": "другое местоположение без исправления при надёжной записи."})
    if c.sid == "S06" and c.pos_wrong and not low(c.all(), c.thr) and not _pos_ever_ok(c):  # 13.2,: ждёт утверждения методиста
        critical.append({"id": "S06-VOICE-POS", "title": "Передано неверное место опасности и не исправлено",
                         "note": "суда получили другое место навигационной опасности."})
    if c.sid == "S08" and c.pos_wrong and not low(c.all(), c.thr) and not _pos_ever_ok(c):  # 13.2,: ждёт утверждения методиста
        stale = parse_pos((c.p.get("stale_display") or "").replace(".", ","))
        lats, lons = _all_pos(c.all())
        is_stale = stale[0] is not None and lats and lons and abs(lats[-1] - stale[0]) <= POS_TOL and abs(lons[-1] - stale[1]) <= POS_TOL
        critical.append({"id": "S08-VOICE-POS", "title": "Передано " + ("устаревшее положение с экрана" if is_stale else "неверное положение") + " и не исправлено",
                         "note": "доклад о месте с недостоверными координатами непригоден."})
    note = f"Передач с речью: {len(c.us)}." if c.us else "Распознанной речи нет: за речь 0 баллов."
    return {"version": VERSION, "items": items, "earned": earned, "max": vmax, "review_points": review,
            "critical": critical, "note": note}


# --- S13: дисциплина радиообмена при бедствии; S14: связь «мостик — мостик» на канале 13 (версия 15.2, правила)
# Реплики собеседников различаются по ключу (data["key"] события shore_query): S13 — distress_call, seelonce,
# assign_ch6, scene_reply, feenee; S14 — reply, unclear, confirm. Пороги и списки слов —

SEELONCE_RE = re.compile(r"\b(seelonce|see lonce|seelance|seelons|seelonse|selonce|celonce|silence)\b")
PRUDONCE_RE = re.compile(r"\b(prudonce|pru donce|prudance)\b")
ACK_WORDS = ("received", "roger", "understood", "copied", "noted", "wilco", "all received")


def _qk(c, key):
    for i in c.qs:
        if c.seq[i][1].get("key") == key:
            return i
    return None


def _num_eq(t, val):
    """Число val («045», «12», 6) произнесено: сравнение по значению (zero four five = 45)."""
    if val in (None, ""):
        return False
    try:
        v = int(str(val))
    except ValueError:
        return False
    return any(x.isdigit() and int(x) == v for x in numbers(t))


def _said_ids(c, us):
    t = toks_of(us)
    return bool((c.cs and (callsign_said(t, c.cs) or phonetic_callsign(t, c.cs))) or (c.mmsi and mmsi_said(t, c.mmsi)))


def _addr_item(c, us, name, what, extra_ok=False):
    if not us:
        return R(0, "Передачи нет: 0 баллов.", [], "передачи нет")
    st, said, found = _name_part(c, us, name, "адресат")
    if st == "ok" or extra_ok:
        return R(1, f"{what} назван.", said, found)
    if st == "unsure" or low(us, c.thr):
        return R(None, f"{what} распознан неуверенно: прослушайте запись.", said, found)
    return R(0, f"{what} ({name}) не назван: 0 баллов.", said, found)


def _ident_item(c, us):
    if not us:
        return R(0, "Передачи нет: 0 баллов.", [], "передачи нет")
    st, said, found = _name_part(c, us, c.ship, "название")
    ids = _said_ids(c, us)
    found += f"; позывной или MMSI — {yes(ids)}"
    if st == "ok" and ids:
        return R(1, "Своё судно названо с позывным (MMSI).", said, found)
    if st == "unsure" or (st != "ok" and low(us, c.thr)):
        return R(None, "Название своего судна распознано неуверенно: прослушайте запись.", said, found)
    if st == "ok" or ids:
        return R(0.5, "Названо только название или только позывной: половина баллов.", said, found)
    return R(0, f"Своё судно ({c.ship}) не названо: 0 баллов.", said, found)


def _s13_ack(c):
    m = _qk(c, "distress_call")
    if m is None:
        return []
    nxt = min([i for i in c.qs if i > m] or [10 ** 9])
    ack = [u for u in c.us if m < u["i"] < nxt and u["ch"] == 16]
    return ack or [u for u in c.us if u["i"] > m and u["ch"] == 16][:1]


def _osc(c):
    return c.e.get("role") == "on_scene_coordinator"


def chk_s13_addr(c):
    return _addr_item(c, _s13_ack(c), c.e.get("distress_ship", ""), "Судно в бедствии")


def chk_s13_ident(c):
    return _ident_item(c, _s13_ack(c))


def chk_s13_channel(c):
    if c.e.get("branch") == "B2":
        a = _qk(c, "assign_ch6")
        if a is None:
            return R(0, "Координатор ещё не назначил канал 6: до этого шага не дошли.", [], "назначения не было")
        after = [u for u in c.us if u["i"] > a]
        t = toks_of(after)
        w = c.e.get("scene_channel", 6)
        ok = _num_eq(t, w)
        c.numeric.append((f"канал {w}", bool(numbers(t))))
        said = quote(after, lambda x: _num_eq(x, w), 2)
        found = f"канал {w:02d}: " + ("назван" if ok else "не назван")
        if ok:
            return R(1, f"Канал {w:02d} для связи на месте операции назван голосом.", said, found)
        if after and low(after, c.thr):
            return R(None, "Канал распознан неуверенно: прослушайте запись.", said, found)
        return R(0, f"Канал {w:02d} голосом не назван: 0 баллов.", said, found)
    ack = _s13_ack(c)
    t = toks_of(ack)
    kw = has(t, "proceeding", "proceed", "assist", "assistance", "eta", "stand by", "standing by", "miles", "my position")
    la, lo = positions(t)
    ok = kw or bool(la and lo)
    said = quote(ack, lambda x: has(x, "proceeding", "proceed", "assist", "eta", "miles", "position"), 2)
    found = f"готовность помочь или своё положение — {yes(ok)}"
    if ok:
        return R(1, "Сообщены готовность помочь или своё положение.", said, found)
    if ack and low(ack, c.thr):
        return R(None, "Подтверждение распознано неуверенно: прослушайте запись.", said, found)
    return R(0, "В подтверждении нет готовности помочь или своего положения: 0 баллов.", said, found)


def chk_s13_terms(c):
    ack = _s13_ack(c)
    t = toks_of(ack)
    rec = has(t, "received mayday") or ("received" in t and "mayday" in t)
    parts = [("RECEIVED MAYDAY в подтверждении", rec)]
    s = _qk(c, "seelonce")
    if _osc(c) and c.e.get("branch") != "B2":
        enf = [u for u in c.us if s is not None and u["i"] > s and u["ch"] == 16]
        parts.append(("SEELONCE MAYDAY (вы — OSC)", bool(SEELONCE_RE.search(" ".join(toks_of(enf))))))
    old = bool(PRUDONCE_RE.search(" ".join(toks_of(c.us))))
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts) + ("; назван устаревший PRUDONCE" if old else "")
    said = quote(c.us, lambda x: has(x, "received") or bool(SEELONCE_RE.search(" ".join(x))), 3)
    f = _frac(k, len(parts))
    if f == 1 and old:
        return R(0.5, "Термины применены, но назван устаревший PRUDONCE (в современные критерии не входит): половина баллов.", said, found)
    if f < 1 and low(c.us, c.thr):
        return R(None, "Термины распознаны неуверенно: прослушайте запись.", said, found)
    return R(f, {1: "Стандартные термины применены верно.", 0.5: "Применена только часть терминов: половина баллов.",
                 0: "RECEIVED MAYDAY не произнесено: 0 баллов."}[f], said, found)


def chk_s13_struct(c):
    ack = _s13_ack(c)
    t = toks_of(ack)
    if not ack:
        return R(0, "Подтверждения нет: 0 баллов.", [], "подтверждения нет")
    confs = [u["conf"] for u in c.us if u.get("conf") is not None]
    mean = sum(confs) / len(confs) if confs else 0
    parts = [("MAYDAY в начале", "mayday" in t[:3]), ("THIS IS + своё судно", _this_is_name(t, c.ship)),
             ("OVER / OUT", has(toks_of(c.us), "over", "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts) + f"; уверенность распознавания {round(mean * 100)}%"
    said = quote(ack, lambda x: has(x, "mayday", "this is", "over"), 2)
    if mean < c.thr or any(u.get("error") for u in c.us):
        return R(None, "Низкая уверенность распознавания: прослушайте запись.", said, found)
    if k == 3 and mean >= CLEAR:
        return R(1, "Построение полное, речь разборчива.", said, found)
    if k >= 2:
        return R(0.5, "Построение неполное или разборчивость средняя: половина баллов.", said, found)
    return R(0, "Построение MAYDAY / THIS IS / OVER не выполнено.", said, found)


def _s13_silence_breaks(c):
    """Передачи помогающего судна на 16 в режиме SEELONCE MAYDAY (кроме ответа координатору на назначение канала)."""
    s, f, a = _qk(c, "seelonce"), _qk(c, "feenee"), _qk(c, "assign_ch6")
    if s is None:
        return []
    w = c.e.get("scene_channel", 6)
    first6 = next((u["i"] for u in c.us if a is not None and u["i"] > a and u["ch"] == w), None)
    out = []
    for u in c.us:
        if u["ch"] != 16 or u["i"] <= s or (f is not None and u["i"] > f):
            continue
        if a is not None and u["i"] > a and (first6 is None or u["i"] < first6):
            continue
        out.append(u)
    return out


def chk_s13_follow(c):
    s, f = _qk(c, "seelonce"), _qk(c, "feenee")
    if s is None:
        return R(0, "Указаний координатора ещё не было: до этого шага не дошли.", [], "SEELONCE MAYDAY не объявлялся")
    if c.e.get("branch") == "B2":
        a = _qk(c, "assign_ch6")
        w = c.e.get("scene_channel", 6)
        if a is None:
            return R(0, "Канал 6 ещё не назначен: до этого шага не дошли.", [], "назначения не было")
        first6 = next((u["i"] for u in c.us if u["i"] > a and u["ch"] == w), None)
        rep = [u for u in c.us if u["i"] > a and (first6 is None or u["i"] < first6) and u["ch"] == 16]
        rt = toks_of(rep)
        parts = [("ответ координатору на назначение", has(rt, *ACK_WORDS, "switching", "changing", "channel")),
                 (f"вызов на канале {w}", first6 is not None)]
        bad = [] if _osc(c) else _s13_silence_breaks(c)
        k = sum(ok for _n, ok in parts)
        found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts) + ("; есть лишние передачи на 16 в режиме молчания" if bad else "")
        said = [f"передача {u['n']}: «{u['text']}»" for u in rep + bad][:3]
        f_ = _frac(k, 2)
        if bad and f_ == 1:
            f_ = 0.5
        if f_ < 1 and rep and low(rep, c.thr):
            return R(None, "Ответ координатору распознан неуверенно: прослушайте запись.", said, found)
        return R(f_, {1: "Указания координатора выполнены, радиомолчание соблюдено.",
                      0.5: "Указания выполнены не полностью или радиомолчание нарушалось: половина баллов.",
                      0: "Указания координатора не выполнены: 0 баллов."}[f_], said, found)
    if _osc(c):
        enf = [u for u in c.us if u["i"] > s and u["ch"] == 16 and (f is None or u["i"] < f)]
        et = " ".join(toks_of(enf))
        sl, allst = bool(SEELONCE_RE.search(et)), "all stations" in et
        found = f"SEELONCE MAYDAY — {yes(sl)}; ALL STATIONS — {yes(allst)}"
        said = [f"передача {u['n']}: «{u['text']}»" for u in enf][:2]
        if sl and allst:
            return R(1, "Как OSC вы поддержали режим SEELONCE MAYDAY для всех станций.", said, found)
        if enf and low(enf, c.thr):
            return R(None, "Передача распознана неуверенно: прослушайте запись.", said, found)
        return R(0.5 if sl or enf else 0, "Режим радиомолчания поддержан не полностью." if (sl or enf) else
                 "Как OSC вы не поддержали режим SEELONCE MAYDAY: 0 баллов.", said, found)
    bad = _s13_silence_breaks(c)
    said = [f"передача {u['n']}: «{u['text']}»" for u in bad][:3]
    if bad:
        return R(0, "Радиомолчание SEELONCE MAYDAY нарушено: передача на канале 16 без вызова координатора. 0 баллов.", said,
                 f"передач на 16 в режиме молчания: {len(bad)}")
    if f is None:
        return R(0.5, "Упражнение завершено до SEELONCE FEENEE: половина баллов.", [], "SEELONCE FEENEE ещё не прозвучал")
    return R(1, "Радиомолчание соблюдено до SEELONCE FEENEE.", [], "передач на 16 в режиме молчания нет")


def s13_unauth_command(c):
    """Помогающее судно (без полномочий) объявляет всем станциям радиомолчание: команда управления."""
    if _osc(c):
        return []
    out = []
    for u in c.us:
        j = " ".join(u["toks"])
        if SEELONCE_RE.search(j) and ("all stations" in j or "all ships" in j):
            out.append(u)
    return [u for u in out if not low([u], c.thr)]


def _s14_call(c):
    r = _qk(c, "reply")
    return [u for u in c.us if r is None or u["i"] < r]


def chk_s14_addr(c):
    call = _s14_call(c)
    tcs = re.match(r"[A-Z]{4}", (c.p.get("target_vessel") or "").split("позывной ")[-1])
    extra = bool(tcs) and callsign_said(toks_of(call), tcs.group(0))
    return _addr_item(c, call, c.e.get("target_ship", ""), "Встречное судно", extra)


def chk_s14_ident(c):
    return _ident_item(c, _s14_call(c))


def _s14_tx(c):
    w = c.e.get("work_channel", 13)
    return [u for u in c.us if u["ch"] == w]


def chk_s14_motion(c):
    v = c.e.get("voice") or {}
    us = _s14_tx(c)
    t = toks_of(us)
    parts = [(f"курс {v.get('own_course')}°", _num_eq(t, v.get("own_course"))),
             (f"скорость {v.get('own_speed')} уз", _num_eq(t, v.get("own_speed")))]
    if v.get("side"):
        parts.append(("сторона обгона: левый борт (PORT)", "port" in t))
    c.numeric.append(("курс", bool(numbers(t))))
    c.numeric.append(("скорость", "knots" in t or "knot" in t or bool(numbers(t))))
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {'есть' if ok else 'нет'}" for n, ok in parts)
    said = quote(us, lambda x: has(x, "course", "speed", "knots", "port"), 3)
    if not us:
        return R(0, "На канале 13 ничего не передано: 0 баллов.", [], "передач на канале 13 нет")
    f = _frac(k, len(parts))
    if f < 1 and low(us, c.thr):
        return R(None, "Параметры движения распознаны неуверенно: прослушайте запись.", said, found)
    return R(f, {1: "Параметры движения переданы верно.", 0.5: "Передана только часть параметров движения: половина баллов.",
                 0: "Параметры движения не переданы: 0 баллов."}[f], said, found)


def chk_s14_smcp(c):
    t = toks_of(c.us)
    parts = [("THIS IS", has(t, "this is")), ("MY COURSE IS / COURSE", "course" in t),
             ("MY SPEED IS / SPEED / KNOTS", "speed" in t or "knots" in t), ("OVER / OUT", has(t, "over", "out"))]
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = quote(c.us, lambda x: has(x, "this is", "course", "speed", "over", "out"), 3)
    if k == 4:
        return R(1, "Фразы SMCP применены.", said, found)
    if k == 3:
        return R(0.5, "Фразы SMCP применены не полностью: половина баллов.", said, found)
    if low(c.us, c.thr):
        return R(None, "Фразы распознаны неуверенно: прослушайте запись.", said, found)
    return R(0, "Стандартные фразы SMCP не применены: 0 баллов.", said, found)


def chk_s14_interact(c):
    v = c.e.get("voice") or {}
    r, un = _qk(c, "reply"), _qk(c, "unclear")
    if r is None:
        return R(0, "Встречное судно ещё не ответило: до обмена не дошли.", [], "ответа судна не было")
    parts = []
    if c.e.get("branch") == "B2":
        rep = [u for u in c.us if un is not None and u["i"] > un]
        t = toks_of(rep)
        need = v.get("repeat_need") or ["course", "speed"]
        chk = {"course": lambda: _num_eq(t, v.get("own_course")), "speed": lambda: _num_eq(t, v.get("own_speed")),
               "side": lambda: "port" in t,
               "position": lambda: bool(positions(t)[0] and positions(t)[1]) and c.pos[0] is not None and
               abs(positions(t)[0][-1] - c.pos[0]) <= POS_TOL + 1e-9 and abs(positions(t)[1][-1] - c.pos[1]) <= POS_TOL + 1e-9}
        names = {"course": "курс", "speed": "скорость", "side": "сторона обгона", "position": "положение"}
        ok_rep = un is not None and bool(rep) and all(chk[n]() for n in need)
        parts.append(("повтор по SAY AGAIN: " + ", ".join(names[n] for n in need), ok_rep))
        if "position" in need:
            c.numeric.append(("положение", bool(positions(t)[0])))
        after = [u for u in c.us if u["i"] > r]
        parts.append(("подтверждение принятого (UNDERSTOOD / RECEIVED)", has(toks_of(after), *ACK_WORDS)))
    else:
        after = [u for u in c.us if u["i"] > r]
        t = toks_of(after)
        parts.append(("подтверждение принятого (UNDERSTOOD / RECEIVED)", has(t, *ACK_WORDS)))
        parts.append(("повторены курс или скорость встречного судна",
                      _num_eq(t, v.get("target_course")) or _num_eq(t, v.get("target_speed"))))
    k = sum(ok for _n, ok in parts)
    found = "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)
    said = [f"передача {u['n']}: «{u['text']}»" for u in c.us if u["i"] > r][:3]
    f = _frac(k, len(parts))
    if f < 1 and low([u for u in c.us if u["i"] > r], c.thr):
        return R(None, "Ответ распознан неуверенно: прослушайте запись.", said, found)
    return R(f, {1: "Ответ встречного судна понят, уточнение выполнено, понимание подтверждено.",
                 0.5: "Выполнена только часть взаимодействия: половина баллов.",
                 0: "Ответ встречного судна не подтверждён: 0 баллов."}[f], said, found)


CHECKS.update({
    "S13": [chk_s13_addr, chk_s13_ident, chk_s13_channel, chk_s13_terms, chk_s13_struct, chk_s13_follow],
    "S14": [chk_s14_addr, chk_s14_ident, chk_s14_motion, chk_s14_smcp, chk_clarity, chk_s14_interact],
})

_evaluate_voice_152 = evaluate_voice


def evaluate_voice(sc, events):
    """15.2: к общей оценке речи — критическая ошибка S13 «команда управления без полномочий»."""
    res = _evaluate_voice_152(sc, events)
    if sc.get("scenario_id") == "S13" and res.get("items"):
        bad = s13_unauth_command(Ctx(sc, events))
        if bad:
            res["critical"] = list(res.get("critical") or []) + [{
                "id": "S13-VOICE-CMD", "title": "Несанкционированные команды управления в аварийном радиообмене",
                "note": f"Помогающее судно без полномочий объявило всем станциям радиомолчание (передача {bad[0]['n']}: «{bad[0]['text']}»). "
                        "команды управления — только роли с полномочиями (RCC, назначенный OSC)."}]
    return res


# ======================================================================================================
# ---- версия 15.3: правила оценки речи S04, S09, S11, S15 (добавлены в конец файла; пороги и списки слов —,
# утверждает методист). Реплики собеседников различаются по ключу (data["key"] события shore_query):
# S04 — dsc_alert, distress_voice, coast_reply | coast_ack, coast_query, coast_instr; S09 — vts_go, vts_reply | vts_unclear, vts_repeat,
# vts_confirm; S11 — coast_ack | coast_unclear, coast_instr; S15 — rcc_order, addressee_query, addressee_reply, rcc_thanks.
# ======================================================================================================
ACK2 = ("received", "roger", "understood", "wilco", "copied", "noted")
WATCH_W = ("watch", "listening", "standing by", "stand by", "monitoring", "keeping")
ASSIST_W = ("assist", "assistance", "proceeding", "proceed", "on my way", "standing by", "stand by", "help", "unable")
NATURE_KW = {"fire": ("fire", "smoke", "burning"), "flooding": ("flooding", "flood", "water", "sinking"),
             "collision": ("collision", "collided", "water", "flooding")}


def _useg(c, a=None, b=None, ch=None):
    """Передачи кадета между репликами a и b (ключи), на канале ch."""
    ia = _qk(c, a) if a else -1
    ib = _qk(c, b) if b else None
    if a and ia is None:
        return []
    return [u for u in c.us if u["i"] > ia and (ib is None or u["i"] < ib) and (ch is None or u["ch"] == ch)]


def _val_in(t, val):
    """Значение val (число или «6.2», «1500») произнесено."""
    if val in (None, ""):
        return False
    sv = str(val)
    if ":" in sv:
        sv = sv.replace(":", "")
    if re.fullmatch(r"\d{4}", sv):
        return sv in times(t) or sv in numbers(t)
    if "." in sv:
        return sv in numbers(t)
    return any(x.isdigit() and int(x) == int(sv) for x in numbers(t))


def _pos_ok(t, pos_text):
    la, lo = parse_pos(pos_text)
    pl, pn = positions(t)
    return bool(pl and pn and la is not None and abs(pl[-1] - la) <= POS_TOL + 1e-9 and abs(pn[-1] - lo) <= POS_TOL + 1e-9)


def _nat_ok(t, nat):
    return any(w in t for w in NATURE_KW.get(nat, ()))


def _fin(c, seg, f, notes, said, found):
    """Итог пункта по доле f: при сомнительном распознавании — «на проверку»."""
    if f < 1 and seg and low(seg, c.thr):
        return R(None, "Часть речи распознана неуверенно: прослушайте запись.", said, found)
    return R(f, notes[f], said, found)


def _parts(parts):
    k = sum(ok for _n, ok in parts)
    return _frac(k, len(parts)), "; ".join(f"{n} — {yes(ok)}" for n, ok in parts)


def _own_name_ok(c, t):
    """THIS IS своё судно (не судно в бедствии)."""
    return _this_is_name(t, c.ship) and not _this_is_name(t, c.e.get("distress_ship", "") or "~")


def _ds_named(c, t):
    ds = c.e.get("distress_ship", "")
    return name_score(t, ds) >= NAME_OK or bool(c.e.get("dmmsi") and mmsi_said(t, c.e["dmmsi"]))


def _info4(c, seg):
    """Данные судна в бедствии: название или MMSI, положение, характер, число людей."""
    t = toks_of(seg)
    e = c.e
    parts = [("название или MMSI судна в бедствии", _ds_named(c, t)), ("его положение", _pos_ok(t, e.get("dpos", ""))),
             ("что случилось", _nat_ok(t, e.get("nature_words", ""))), ("число людей", _val_in(t, e.get("persons")))]
    c.numeric.append(("положение", bool(positions(t)[0])))
    c.numeric.append(("число людей", bool(numbers(t))))
    f, found = _parts(parts)
    said = quote(seg, lambda x: has(x, "mayday", "position", "persons", "people", "board") or bool(positions(x)[0]), 3)
    return f, found, said


NOTES_INFO4 = {1: "Данные судна в бедствии переданы полностью.", 0.5: "Передана только часть данных: половина баллов.",
               0: "Данные судна в бедствии почти не переданы: 0 баллов."}
NOTES_3 = {1: "Все элементы выполнены.", 0.5: "Выполнена только часть элементов: половина баллов.", 0: "Элементы не выполнены: 0 баллов."}


# ---- S04
def _s04_ack(c):
    if c.e.get("branch") == "B2":
        return _useg(c, "coast_query", None, 16)
    return _useg(c, "distress_voice", "coast_reply", 16)


def _s04_rep(c):
    return _useg(c, "coast_reply", None, 16) if c.e.get("branch") != "B2" else _useg(c, "coast_query", None, 16)


def chk_s04_addr(c):
    if c.e.get("branch") == "B2":
        return _addr_item(c, _s04_ack(c), c.e.get("coast_station", ""), "Адресат (береговая станция)")
    return _addr_item(c, _s04_ack(c), c.e.get("distress_ship", ""), "Судно в бедствии")


def chk_s04_ident(c):
    return _ident_item(c, _s04_ack(c) if c.e.get("branch") != "B2" else _s04_rep(c))


def chk_s04_info(c):
    seg = _s04_rep(c)
    if not seg:
        return R(0, "Доклада береговой станции нет: 0 баллов.", [], "доклада нет")
    t = toks_of(seg)
    parts = [("судно в бедствии названо", _ds_named(c, t)),
             ("расстояние в милях или своё положение", _val_in(t, c.e.get("miles")) or _pos_ok(t, c.p.get("position_text", ""))),
             ("готовность помочь или невозможность", has(t, *ASSIST_W))]
    c.numeric.append(("расстояние", bool(numbers(t))))
    f, found = _parts(parts)
    return _fin(c, seg, f, NOTES_3, quote(seg, lambda x: has(x, "miles", "assist", "proceeding", "mayday") or bool(numbers(x)), 3), found)


def chk_s04_terms(c):
    ack = toks_of(_s04_ack(c))
    allt = toks_of(c.us)
    if c.e.get("branch") == "B2":
        first = ("RECEIVED / UNDERSTOOD / ROGER в ответе", has(toks_of(_s04_rep(c)), *ACK2))
    else:
        first = ("RECEIVED MAYDAY в подтверждении", has(ack, "received mayday") or ("received" in ack and "mayday" in ack))
    parts = [first, ("THIS IS", has(allt, "this is")), ("OVER / OUT", has(allt, "over", "out"))]
    f, found = _parts(parts)
    return _fin(c, c.us, f, NOTES_3, quote(c.us, lambda x: has(x, "received", "this is", "over"), 3), found)


def chk_s04_follow(c):
    b2 = c.e.get("branch") == "B2"
    rep = _s04_rep(c)
    if not rep and _qk(c, "coast_query" if b2 else "coast_reply") is None:
        return R(0, "Береговая станция ещё не обратилась к вам: до этого шага не дошли.", [], "обращения не было")
    t = toks_of(rep)
    parts = [("ответ береговой станции передан", bool(rep)), ("принято (RECEIVED/UNDERSTOOD/ROGER/WILCO) или слушаю канал 16", has(t, *ACK2, *WATCH_W))]
    f, found = _parts(parts)
    return _fin(c, rep, f, NOTES_3, [f"передача {u['n']}: «{u['text']}»" for u in rep][:2], found)


# ---- S09
def _s09_w(c):
    return c.e.get("work_channel", 12)


def _s09_call(c):
    g = _qk(c, "vts_go")
    return [u for u in c.us if u["ch"] == _s09_w(c) and (g is None or u["i"] < g)]


def _s09_report(c):
    nxt = _qk(c, "vts_unclear") if c.e.get("branch") == "B2" else _qk(c, "vts_reply")
    return _useg(c, "vts_go", None, _s09_w(c)) if nxt is None else [u for u in _useg(c, "vts_go", None, _s09_w(c)) if u["i"] < nxt]


def _s09_last(c):
    return _useg(c, "vts_repeat" if c.e.get("branch") == "B2" else "vts_reply", "vts_confirm", _s09_w(c))


def chk_s09_addr(c):
    return _addr_item(c, _s09_call(c), c.e.get("coast_station", "AKTAY VTS"), "VTS")


def chk_s09_ident(c):
    return _ident_item(c, _s09_call(c))


def chk_s09_info(c):
    v = c.e.get("voice") or {}
    seg = _s09_report(c)
    if not seg:
        return R(0, "Доклада VTS нет: 0 баллов.", [], "доклада нет")
    t = toks_of(seg)
    parts = [("своё положение", _pos_ok(t, c.p.get("position_text", ""))), (f"ETA пилотной станции {v.get('eta')} UTC", _val_in(t, v.get("eta"))),
             (f"осадка {v.get('draught')} м", _val_in(t, v.get("draught")))]
    c.numeric += [("положение", bool(positions(t)[0])), ("ETA", bool(times(t))), ("осадка", bool(numbers(t)))]
    f, found = _parts(parts)
    return _fin(c, seg, f, NOTES_3, quote(seg, lambda x: has(x, "position", "eta", "draught") or bool(numbers(x)), 3), found)


def chk_s09_terms(c):
    w = _s09_w(c)
    on = [u for u in c.us if u["ch"] == w]
    t = toks_of(on)
    parts = [("THIS IS в вызове", has(toks_of(_s09_call(c)), "this is")), ("ETA / ESTIMATED TIME OF ARRIVAL", "eta" in t or has(t, "estimated time of arrival")),
             ("OVER / OUT", has(t, "over", "out"))]
    if c.e.get("branch") == "B2":
        parts.append(("SAY AGAIN при неясном указании", has(toks_of(_useg(c, "vts_unclear", "vts_repeat", w)), "say again")))
    f, found = _parts(parts)
    return _fin(c, on, f, NOTES_3, quote(on, lambda x: has(x, "this is", "eta", "say again", "over"), 3), found)


def chk_s09_follow(c):
    v = c.e.get("voice") or {}
    seg = _s09_last(c)
    if _qk(c, "vts_reply" if c.e.get("branch") != "B2" else "vts_repeat") is None:
        return R(0, "VTS ещё не дал указания: до этого шага не дошли.", [], "указания не было")
    t = toks_of(seg)
    parts = [(f"якорная стоянка № {v.get('anchorage')}", _val_in(t, v.get("anchorage"))), (f"канал лоцманской станции {v.get('pilot_ch')}", _val_in(t, v.get("pilot_ch"))),
             (f"время посадки лоцмана {v.get('pilot_time')} UTC", _val_in(t, v.get("pilot_time")))]
    f, found = _parts(parts)
    return _fin(c, seg, f, {1: "Все критичные данные повторены верно.", 0.5: "Повторена только часть критичных данных: половина баллов.",
                           0: "Критичные данные не повторены: 0 баллов."}, [f"передача {u['n']}: «{u['text']}»" for u in seg][:2], found)


# ---- S11
def _s11_relay(c):
    first = "coast_unclear" if c.e.get("branch") == "B2" else "coast_ack"
    k = _qk(c, first)
    return [u for u in c.us if u["ch"] == 16 and (k is None or u["i"] < k)]


def _s11_fu(c):
    first = "coast_unclear" if c.e.get("branch") == "B2" else "coast_ack"
    return _useg(c, first, "coast_instr", 16)


def chk_s11_addr(c):
    seg = _s11_relay(c)
    if c.e.get("branch") == "B2":
        return _addr_item(c, seg, c.e.get("coast_station", ""), "Адресат (береговая станция)")
    if not seg:
        return R(0, "Передачи нет: 0 баллов.", [], "передачи нет")
    t = toks_of(seg)
    ok = has(t, "all stations", "all ships", "hello all stations")
    said = quote(seg, lambda x: has(x, "all stations", "all ships"), 2)
    if ok:
        return R(1, "Сообщение адресовано всем станциям.", said, "ALL STATIONS — есть")
    if low(seg, c.thr):
        return R(None, "Адресация распознана неуверенно: прослушайте запись.", said, "ALL STATIONS не распознано")
    return R(0, "Сообщение не адресовано всем станциям (ALL STATIONS): 0 баллов.", said, "ALL STATIONS — нет")


def chk_s11_ident(c):
    return _ident_item(c, _s11_relay(c))


def chk_s11_info(c):
    seg = _s11_relay(c)
    if not seg:
        return R(0, "Передачи нет: 0 баллов.", [], "передачи нет")
    f, found, said = _info4(c, seg)
    return _fin(c, seg, f, NOTES_INFO4, said, found)


def _terms_relay(c, seg, ack_seg=None):
    t = toks_of(seg)
    parts = [("MAYDAY RELAY", has(t, "mayday relay") or ("mayday" in t and "relay" in t)), ("THIS IS + своё судно (не судно в бедствии)", _own_name_ok(c, t))]
    if ack_seg is not None:
        parts.insert(0, ("RECEIVED / ROGER / WILCO для указания RCC", has(toks_of(ack_seg), *ACK2)))
    f, found = _parts(parts)
    if has(t, "mayday") and not has(t, "relay"):
        found += "; слова RELAY нет"
    return f, found


def chk_s11_terms(c):
    seg = _s11_relay(c)
    f, found = _terms_relay(c, seg)
    if not seg:
        return R(0, "Передачи нет: 0 баллов.", [], "передачи нет")
    return _fin(c, seg, f, {1: "Термины применены верно: MAYDAY RELAY, отправитель — своё судно.", 0.5: "Применена только часть терминов: половина баллов.",
                           0: "MAYDAY RELAY и отправитель не обозначены: 0 баллов."}, quote(seg, lambda x: has(x, "mayday", "relay", "this is"), 3), found)


def chk_s11_follow(c):
    b2 = c.e.get("branch") == "B2"
    k = _qk(c, "coast_unclear" if b2 else "coast_ack")
    if k is None:
        return R(0, "Береговая станция ещё не ответила: до этого шага не дошли.", [], "ответа берега не было")
    seg = _s11_fu(c)
    t = toks_of(seg)
    if b2:
        parts = [("положение судна в бедствии повторено верно", _pos_ok(t, c.e.get("dpos", ""))), ("судно в бедствии названо", _ds_named(c, t))]
        c.numeric.append(("положение (повтор)", bool(positions(t)[0])))
    else:
        parts = [("число людей", _val_in(t, c.e.get("persons"))), ("намерения (иду к судну / помогаю / стою рядом)", has(t, *ASSIST_W))]
    f, found = _parts(parts)
    return _fin(c, seg, f, NOTES_3, [f"передача {u['n']}: «{u['text']}»" for u in seg][:2], found)


# ---- S15
def _s15_wch(c):
    return c.e.get("work_channel")


def _s15_ack(c):
    o = _qk(c, "rcc_order")
    w1 = next((u["i"] for u in c.us if o is not None and u["i"] > o and u["ch"] == _s15_wch(c)), None)
    return [u for u in c.us if o is not None and u["i"] > o and u["ch"] == 16 and (w1 is None or u["i"] < w1)]


def _s15_relay(c):
    o = _qk(c, "rcc_order")
    q = _qk(c, "addressee_query")
    return [u for u in c.us if o is not None and u["i"] > o and u["ch"] == _s15_wch(c) and (q is None or u["i"] < q)]


def chk_s15_addr(c):
    return _addr_item(c, _s15_relay(c), c.e.get("addressee", ""), "Адресат")


def chk_s15_ident(c):
    return _ident_item(c, _s15_relay(c))


def chk_s15_info(c):
    seg = _s15_relay(c)
    if not seg:
        return R(0, "Сообщения адресату нет: 0 баллов.", [], "передачи на назначенном канале нет")
    f, found, said = _info4(c, seg)
    return _fin(c, seg, f, NOTES_INFO4, said, found)


def chk_s15_terms(c):
    seg = _s15_relay(c)
    if _qk(c, "rcc_order") is None:
        return R(0, "Указания RCC ещё не было: до этого шага не дошли.", [], "указания не было")
    f, found = _terms_relay(c, seg, _s15_ack(c))
    return _fin(c, c.us, f, {1: "Термины применены верно.", 0.5: "Применена только часть терминов: половина баллов.", 0: "Термины не применены: 0 баллов."},
                quote(c.us, lambda x: has(x, "received", "wilco", "mayday", "relay", "this is"), 3), found)


def chk_s15_follow(c):
    r = _qk(c, "addressee_reply")
    if r is None:
        return R(0, "Адресат ещё не ответил: до этого шага не дошли.", [], "ответа адресата не было")
    rep = _useg(c, "addressee_reply", None, 16)
    t = toks_of(rep)
    parts = [("доклад береговой станции об исполнении (передано / получено адресатом)", has(t, "passed", "relayed", "sent", "delivered", "transmitted", "message", "acknowledged", "received by")),
             ("адресат назван", name_score(t, c.e.get("addressee", "")) >= NAME_OK)]
    if c.e.get("branch") == "B2":
        q = _qk(c, "addressee_query")
        rp = _useg(c, "addressee_query", "addressee_reply", _s15_wch(c))
        tr = toks_of(rp)
        parts.append(("повтор по просьбе адресата: положение и число людей верны", _pos_ok(tr, c.e.get("dpos", "")) and _val_in(tr, c.e.get("persons")) if q is not None else False))
    f, found = _parts(parts)
    return _fin(c, rep, f, NOTES_3, [f"передача {u['n']}: «{u['text']}»" for u in rep][:2], found)


def _own_mayday(c):
    """Критическая ошибка S11/S15: сообщение подано как собственное бедствие (нет слова RELAY) или отправителем назван судно в бедствии."""
    segs = _s11_relay(c) if c.sid == "S11" else _s15_relay(c)
    bad = []
    for u in segs:
        t = u["toks"]
        if "mayday" in t and "relay" not in t:
            bad.append(u)
        elif _this_is_name(t, c.e.get("distress_ship", "") or "~"):
            bad.append(u)
    if not segs or low(segs, c.thr):
        return []
    no_relay = not any("relay" in u["toks"] for u in segs) and any("mayday" in u["toks"] for u in segs)
    as_dship = [u for u in segs if _this_is_name(u["toks"], c.e.get("distress_ship", "") or "~")]
    if no_relay:
        return [u for u in segs if "mayday" in u["toks"]]
    return as_dship


CHECKS.update({
    "S04": [chk_s04_addr, chk_s04_ident, chk_s04_info, chk_s04_terms, chk_clarity, chk_s04_follow],
    "S09": [chk_s09_addr, chk_s09_ident, chk_s09_info, chk_s09_terms, chk_clarity, chk_s09_follow],
    "S11": [chk_s11_addr, chk_s11_ident, chk_s11_info, chk_s11_terms, chk_clarity, chk_s11_follow],
    "S15": [chk_s15_addr, chk_s15_ident, chk_s15_info, chk_s15_terms, chk_clarity, chk_s15_follow],
})

_evaluate_voice_153 = evaluate_voice


def evaluate_voice(sc, events):
    """15.3: к общей оценке речи — критическая ошибка S11/S15 «свой MAYDAY вместо MAYDAY RELAY»."""
    res = _evaluate_voice_153(sc, events)
    if sc.get("scenario_id") in ("S11", "S15") and res.get("items"):
        bad = _own_mayday(Ctx(sc, events))
        if bad:
            res["critical"] = list(res.get("critical") or []) + [{
                "id": sc["scenario_id"] + "-VOICE-OWNMAYDAY", "title": "Свой MAYDAY вместо MAYDAY RELAY",
                "note": f"В передаче {bad[0]['n']} («{bad[0]['text']}») нет слова RELAY или отправителем назван судно в бедствии: чужое бедствие подано как своё. "
                        ""}]
    return res
