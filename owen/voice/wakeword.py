"""Wake word detection with openWakeWord, using a custom "Hey Owen" model (models/hey_owen.onnx).

Train the model once with docs/wake-word.md. Until the file exists, the wake word is off
and the push-to-talk hotkey (Ctrl+Alt+O by default) is the way to talk to Owen.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


def ensure_feature_models() -> None:
    """Download openWakeWord's shared feature models (melspectrogram + embedding) on first run."""
    import openwakeword.utils as owu
    owu.download_models(model_names=["__feature_models_only__"])


def resolve_model(path: str | Path, root: Path) -> Path | None:
    """Absolute path of the wake word model, or None if it has not been trained yet."""
    p = Path(path)
    if not p.is_absolute():
        p = root / p
    return p if p.is_file() else None


class WakeWord:
    def __init__(self, model_path: Path, threshold: float = 0.5) -> None:
        from openwakeword.model import Model
        self.threshold = threshold
        try:
            self.model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")
        except Exception:  # feature models missing on first run
            ensure_feature_models()
            self.model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")

    def detect(self, frame: np.ndarray) -> bool:
        scores = self.model.predict(frame)
        score = max(scores.values(), default=0.0)
        if score >= self.threshold:
            self.model.reset()
            log.info("wake word %.2f", score)
            return True
        return False

    def reset(self) -> None:
        self.model.reset()
