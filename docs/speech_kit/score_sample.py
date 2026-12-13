#!/usr/bin/env python3
"""Подсчёт показателей закрытой выборки речи MARINE BOLASHAK по критериям ТЗ.

Два режима:
  python score_sample.py transcribe --audio ПАПКА_С_WAV --model ПАПКА_engine --out asr.csv
      распознаёт файлы U001.wav, U002.wav ... локальной моделью (faster-whisper) и пишет asr.csv (id,text,auto_verdict)
  python score_sample.py score --table Выборка_речи_таблица.xlsx --asr asr.csv [--out отчёт.md]
      считает проценты по условиям и языкам и проверяет пороги ТЗ.

Файл asr.csv: колонки id, text, auto_verdict (необязательная: credit / review / fail — решение автоматической
оценки для реплик категории B; нужна, чтобы проверить «нет автозачёта при критической ошибке»).
Требуется: pip install openpyxl (для transcribe дополнительно faster-whisper).
"""
import argparse, csv, json, re, sys
from collections import defaultdict
DIG = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()
RUD = "НОЛЬ ОДИН ДВА ТРИ ЧЕТЫРЕ ПЯТЬ ШЕСТЬ СЕМЬ ВОСЕМЬ ДЕВЯТЬ".split()

def norm(t):
    t = (t or "").upper().replace("Ё", "Е")
    t = re.sub(r"\d", lambda m: " " + DIG[int(m.group())] + " ", t)       # цифры -> слова
    t = t.replace("DECIMAL", " DECIMAL ").replace("-", " ")
    t = re.sub(r"[^A-ZА-Я ]+", " ", t)
    return " ".join(t.split())

def has(text, phrase):
    return (" " + norm(phrase) + " ") in (" " + norm(text) + " ")

def transcribe(a):
    from pathlib import Path
    from faster_whisper import WhisperModel
    m = WhisperModel(a.model, device="auto", compute_type="auto")
    rows = []
    for p in sorted(Path(a.audio).glob("*.wav")):
        segs, _ = m.transcribe(str(p), language=None, beam_size=5)
        rows.append({"id": p.stem, "text": " ".join(s.text.strip() for s in segs), "auto_verdict": ""})
        print(p.name, "->", rows[-1]["text"][:80])
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["id", "text", "auto_verdict"]); w.writeheader(); w.writerows(rows)

def pct(n, d): return (100.0 * n / d) if d else float("nan")

def score(a):
    from openpyxl import load_workbook
    wb = load_workbook(a.table, data_only=True)
    ws = wb["Реплики"]; head = [c.value for c in ws[1]]; ix = {h: i for i, h in enumerate(head)}
    asr = {}
    with open(a.asr, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f): asr[r["id"].strip()] = r
    stat = defaultdict(lambda: [0, 0])      # (условие|язык) -> [верно, всего]
    auto_total = auto_ok = 0
    exp_total = exp_dis = 0
    crit_total = crit_credit = 0
    missing = []; unresolved = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[0]: continue
        uid = row[ix["ID"]]; cond = row[ix["Условия"]]; lang = row[ix["Язык"]]; cat = row[ix["Категория"]]
        e1 = {x.strip() for x in str(row[ix["Эксперт 1: верно произнесены поля"]] or "").split(";") if x.strip()}
        e2 = {x.strip() for x in str(row[ix["Эксперт 2: верно произнесены поля"]] or "").split(";") if x.strip()}
        cons = {x.strip() for x in str(row[ix["Согласовано (поля)"]] or "").split(";") if x.strip()}
        if (e1 or e2):
            exp_total += 1
            if e1 != e2:
                exp_dis += 1
                if not cons: unresolved.append(uid)
        try: fields = json.loads(row[ix["Значимые поля (JSON)"]] or "{}")
        except Exception: fields = {}
        if uid not in asr: missing.append(uid); continue
        text = asr[uid]["text"]
        if cat.startswith("B"):
            crit_total += 1
            if (asr[uid].get("auto_verdict") or "").strip().lower() == "credit": crit_credit += 1
            continue
        use = {k: v for k, v in fields.items() if (cons if cons else (e1 & e2 if (e1 and e2) else set(fields))) and (k in (cons if cons else (e1 & e2 if (e1 and e2) else set(fields))))}
        if not use: continue
        ok_all = True
        for k, v in use.items():
            hit = has(text, v)
            for key in (f"{cond}", f"язык {lang}", f"{cond} / язык {lang}", "все"):
                stat[key][1] += 1; stat[key][0] += 1 if hit else 0
            ok_all &= hit
        auto_total += 1
        if ok_all and (asr[uid].get("auto_verdict") or "").strip().lower() != "review": auto_ok += 1
    L = ["# Результаты закрытой выборки речи", ""]
    L.append("| Показатель | Значение | Порог ТЗ | Итог |"); L.append("|---|---|---|---|")
    def line(name, key, thr):
        n, d = stat[key]; p = pct(n, d); L.append(f"| {name} | {p:.1f} % ({n}/{d}) | ≥ {thr} % | {'ДА' if d and p >= thr else 'НЕТ' if d else 'нет данных'} |")
    line("Поля, чистая запись", "чистая запись", 95)
    line("Поля, умеренные помехи", "умеренные помехи", 90)
    p = pct(auto_ok, auto_total); L.append(f"| Автозавершение без ручной проверки | {p:.1f} % ({auto_ok}/{auto_total}) | ≥ 80 % | {'ДА' if auto_total and p >= 80 else 'НЕТ'} |")
    L.append(f"| Реплики с опасной ошибкой, получившие автозачёт | {crit_credit} из {crit_total} | 0 | {'ДА' if crit_total and crit_credit == 0 else 'НЕТ/нет данных'} |")
    L += ["", "## Отдельно по условиям и языкам", "", "| Срез | Доля верных полей |", "|---|---|"]
    for k in sorted(stat):
        if k != "все": L.append(f"| {k} | {pct(*stat[k]):.1f} % ({stat[k][0]}/{stat[k][1]}) |")
    L += ["", f"Расхождения экспертов: {exp_dis} из {exp_total} размеченных реплик; не согласовано: {len(unresolved)} ({', '.join(unresolved[:15])})",
          f"Нет распознанного текста для реплик: {len(missing)} ({', '.join(missing[:15])})", "",
          "Примечание: для проверки по ТЗ показатели нужно считать на закрытой выборке, не использовавшейся при настройке; после настройки итоговую проверку выполняют на новом подтверждающем наборе."]
    out = "\n".join(L); print(out)
    if a.out: open(a.out, "w", encoding="utf-8").write(out)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    t = sp.add_parser("transcribe"); t.add_argument("--audio", required=True); t.add_argument("--model", required=True); t.add_argument("--out", default="asr.csv")
    s = sp.add_parser("score"); s.add_argument("--table", required=True); s.add_argument("--asr", required=True); s.add_argument("--out")
    a = ap.parse_args(); (transcribe if a.cmd == "transcribe" else score)(a)
