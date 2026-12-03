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