"""社内向け AI チャット: マニュアル・規程を読み込ませて、出典つきで答える（ひまつくり工房の実績用デモ）。"""

from .answerer import AnswerFailed, ManualQA, Result
from .config import Settings, load_settings

__all__ = ["ManualQA", "Result", "AnswerFailed", "Settings", "load_settings"]
