from pathlib import Path
from faster_whisper import WhisperModel

BASE_DIR = Path(__file__).resolve().parent
MODEL_DIR = BASE_DIR / "engine"

_model = WhisperModel(str(MODEL_DIR), device="cpu", compute_type="int8")


def transcribe_audio_file(file_path: str | Path, language: str | None = None) -> str:
    segments, _ = _model.transcribe(
        str(file_path),
        language=language,
        beam_size=5,
        vad_filter=True,
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


# ---- добавлено для симулятора (Claude): текст + уверенность для журнала и оценки (ТЗ VOI02, VOI09) ----
import math
import threading

_lock = threading.Lock()  # одна модель на сервер: распознаём по очереди


# Подсказка распознавателю: только общие слова радиообмена (SMCP) и фонетический алфавит.
# Данных сценария (названий, координат, чисел) здесь нет и быть не должно: ТЗ VOI06.
PROMPT_EN = ("MAYDAY MAYDAY MAYDAY. PAN PAN. ALL STATIONS. THIS IS. OVER. OUT. RECEIVED. "
             "Alfa, Bravo, Charlie, Kilo, Oscar, Papa, Quebec, Uniform, X-ray, Zulu. "
             "Degrees, minutes, north, east. UTC. MMSI. Persons on board. Channel one six.")


def transcribe_detailed(file_path: str | Path, language: str | None = None) -> dict:
    """То же, что transcribe_audio_file, но ещё возвращает уверенность (0..1, среднее по длительности
    сегментов), худший сегмент, язык и длительность. Сегменты считаются внутри блокировки (генератор ленивый)."""
    with _lock:
        segments, info = _model.transcribe(
            str(file_path),
            language=language,
            beam_size=5,
            vad_filter=True,
            initial_prompt=PROMPT_EN if language in (None, "en") else None,
            condition_on_previous_text=False,  # меньше «зацикливаний» на длинных фразах
        )
        segs = list(segments)
    text = " ".join(seg.text.strip() for seg in segs).strip()
    if text and text.lower().strip(" .") in PROMPT_EN.lower():  # в тишине модель может повторить подсказку
        text, segs = "", []
    if segs:
        w = [max(0.1, seg.end - seg.start) for seg in segs]
        conf = sum(math.exp(seg.avg_logprob) * x for seg, x in zip(segs, w)) / sum(w)
        worst = min(math.exp(seg.avg_logprob) for seg in segs)
    else:
        conf = worst = 0.0
    return {"text": text, "confidence": round(conf, 3), "min_confidence": round(worst, 3),
            "language": info.language, "duration": round(info.duration, 2)}
