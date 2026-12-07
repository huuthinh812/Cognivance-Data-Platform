"""English/Vietnamese labels for the dashboard, the CLI and the context registry.

English text lives next to the data it describes (context_registry.yml, question_templates.yml).
Other languages are overlays in registry/translations/<lang>.yml; a missing key falls back to English.
"""

from __future__ import annotations

from functools import lru_cache

import yaml

from cognivance.registry import REGISTRY_DIR

LANGUAGES = {"en": "English", "vi": "Tiếng Việt"}
DEFAULT_LANGUAGE = "en"
TRANSLATIONS_DIR = REGISTRY_DIR / "translations"

# Interface strings. Every key must have every language (checked in tests/test_i18n.py).
UI = {
    "language": {"en": "Language", "vi": "Ngôn ngữ"},
    "title": {"en": "Junyi Academy: Learning Telemetry", "vi": "Junyi Academy: Dữ liệu học tập"},
    "subtitle": {
        "en": "Analytics dashboard connected directly to the Data Warehouse (Star Schema).",
        "vi": "Dashboard phân tích đọc trực tiếp từ kho dữ liệu (star schema).",
    },
    "data_source": {"en": "Data source", "vi": "Nguồn dữ liệu"},
    "kpi_total": {"en": "Total Interactions", "vi": "Tổng lượt làm bài"},
    "kpi_time": {"en": "Average Time", "vi": "Thời gian trung bình"},
    "kpi_hints": {"en": "Average Hints", "vi": "Gợi ý trung bình"},
    "kpi_first": {"en": "% Correct on 1st Attempt", "vi": "% đúng ngay lần đầu"},
    "is_correct_note": {
        "en": "In Junyi, `is_correct` means the student answered **correctly on the first attempt without hints**. "
              "The dataset does not record whether a problem was eventually solved, so retries show effort, not success.",
        "vi": "Trong Junyi, `is_correct` nghĩa là học sinh trả lời **đúng ngay lần đầu và không dùng gợi ý**. "
              "Dữ liệu không ghi lại việc bài có được giải xong hay không, nên số lần thử lại chỉ thể hiện công sức, không phải kết quả.",
    },
    "m_first": {"en": "Correct on 1st attempt", "vi": "Đúng ngay lần đầu"},
    "m_first_help": {"en": "Without hints, based on is_correct", "vi": "Không dùng gợi ý, dựa trên is_correct"},
    "m_retried": {"en": "Problems retried", "vi": "Bài phải thử lại"},
    "m_retried_help": {"en": "Problems with 2 or more attempts", "vi": "Bài có từ 2 lần thử trở lên"},
    "m_avg_retry": {"en": "Avg. attempts when retried", "vi": "Số lần thử TB khi thử lại"},
    "m_avg_retry_help": {
        "en": "Problems with 2 or more attempts; the dataset does not say if they were eventually solved",
        "vi": "Bài có từ 2 lần thử trở lên; dữ liệu không cho biết cuối cùng bài có được giải hay không",
    },
    "attempts_chart_title": {
        "en": "Attempts per problem by first-attempt outcome",
        "vi": "Số lần thử mỗi bài theo kết quả lần đầu",
    },
    "learning_stage": {"en": "Learning stage", "vi": "Cấp học"},
    "min_rows": {"en": "Minimum problem rows per exercise", "vi": "Số lượt làm tối thiểu mỗi bài tập"},
    "data_dictionary": {"en": "Data dictionary (context registry)", "vi": "Từ điển dữ liệu (context registry)"},
    # describe() labels
    "grain": {"en": "Grain", "vi": "Grain"},
    "built_from": {"en": "Built from", "vi": "Nguồn"},
    "col_column": {"en": "Column", "vi": "Cột"},
    "col_type": {"en": "Type", "vi": "Kiểu"},
    "col_description": {"en": "Description", "vi": "Mô tả"},
    "caveats": {"en": "Caveats", "vi": "Lưu ý"},
}

# Chart axes, legends and dataframe headers, keyed by SQL column name.
FIELDS = {
    "difficulty": {"en": "Difficulty", "vi": "Độ khó"},
    "avg_attempts": {"en": "Avg. attempts", "vi": "Số lần thử TB"},
    "avg_hints": {"en": "Avg. hints", "vi": "Số gợi ý TB"},
    "value": {"en": "Average", "vi": "Trung bình"},
    "variable": {"en": "Metric", "vi": "Chỉ số"},
    "hour_12": {"en": "Hour of Day", "vi": "Giờ trong ngày"},
    "total_attempts": {"en": "Interactions", "vi": "Lượt làm bài"},
    "learning_stage": {"en": "Learning stage", "vi": "Cấp học"},
    "total_problems_attempted": {"en": "Problems attempted", "vi": "Số bài đã làm"},
    "avg_time_seconds": {"en": "Avg. time (s)", "vi": "Thời gian TB (giây)"},
    "pct_first_attempt_correct": {"en": "% correct on 1st attempt", "vi": "% đúng ngay lần đầu"},
    "attempts": {"en": "Number of attempts", "vi": "Số lần thử"},
    "total_problems": {"en": "Problems", "vi": "Số bài"},
    "outcome": {"en": "Outcome", "vi": "Kết quả"},
    "day_name": {"en": "Day", "vi": "Thứ"},
    "is_weekend": {"en": "Day type", "vi": "Loại ngày"},
    "user_grade": {"en": "Grade", "vi": "Lớp"},
    "students": {"en": "Students", "vi": "Số học sinh"},
    "content_name": {"en": "Exercise", "vi": "Bài tập"},
}

# Data values returned by the SQL (labels only; filters and logic keep the raw value).
VALUES = {
    "vi": {
        "easy": "Dễ", "normal": "Trung bình", "hard": "Khó", "unset": "Chưa đặt",
        "Unclassified": "Chưa phân loại", "Unknown": "Không rõ", "all": "Tất cả",
        "elementary": "Tiểu học", "junior": "THCS", "senior": "THPT",
        "Monday": "Thứ Hai", "Tuesday": "Thứ Ba", "Wednesday": "Thứ Tư", "Thursday": "Thứ Năm",
        "Friday": "Thứ Sáu", "Saturday": "Thứ Bảy", "Sunday": "Chủ nhật",
        "Correct on 1st attempt": "Đúng ngay lần đầu",
        "Missed 1st attempt or used hints": "Sai lần đầu hoặc dùng gợi ý",
        "Weekend": "Cuối tuần", "Weekday": "Ngày thường",
    },
}


def normalize(lang: str | None) -> str:
    return lang if lang in LANGUAGES else DEFAULT_LANGUAGE


def t(key: str, lang: str) -> str:
    entry = UI[key]
    return entry.get(normalize(lang)) or entry[DEFAULT_LANGUAGE]


def field(name: str, lang: str) -> str:
    entry = FIELDS.get(name)
    if not entry:
        return name
    return entry.get(normalize(lang)) or entry[DEFAULT_LANGUAGE]


def value(raw, lang: str):
    """Translate a data value for display; unknown values come back unchanged."""
    if not isinstance(raw, str):
        return raw
    return VALUES.get(normalize(lang), {}).get(raw, raw)


@lru_cache(maxsize=None)
def overlay(lang: str) -> dict:
    """Translation overlay for templates, tables, columns and caveats ({} for English)."""
    lang = normalize(lang)
    path = TRANSLATIONS_DIR / f"{lang}.yml"
    if lang == DEFAULT_LANGUAGE or not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def template_text(template, key: str, lang: str) -> str:
    """`question` or `description` of a QuestionTemplate in `lang`, falling back to English."""
    translated = overlay(lang).get("templates", {}).get(template.id, {}).get(key)
    return " ".join(translated.split()) if translated else getattr(template, key)
