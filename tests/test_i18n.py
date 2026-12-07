import pytest

from cognivance import load_registry, load_templates
from cognivance.__main__ import main
from cognivance.i18n import FIELDS, LANGUAGES, UI, VALUES, normalize, overlay, t, template_text, value

OTHER_LANGUAGES = [lang for lang in LANGUAGES if lang != "en"]


@pytest.mark.parametrize("table", [UI, FIELDS], ids=["UI", "FIELDS"])
def test_every_label_has_every_language(table):
    missing = [(key, lang) for key, entry in table.items() for lang in LANGUAGES if not entry.get(lang)]
    assert missing == []


@pytest.mark.parametrize("lang", OTHER_LANGUAGES)
def test_overlay_translates_every_template(lang):
    tr = overlay(lang)["templates"]
    for template in load_templates():
        assert tr.get(template.id, {}).get("question"), template.id
        assert tr[template.id].get("description"), template.id


@pytest.mark.parametrize("lang", OTHER_LANGUAGES)
def test_overlay_translates_every_table_column_and_caveat(lang):
    registry, tr = load_registry(), overlay(lang)
    for name, table in registry.tables.items():
        tr_table = tr["tables"].get(name, {})
        assert tr_table.get("grain"), name
        assert set(tr_table.get("columns", {})) == set(table.columns), name
    assert set(tr["caveats"]) == set(registry.caveats)


@pytest.mark.parametrize("lang", OTHER_LANGUAGES)
def test_overlay_has_no_unknown_keys(lang):
    """A renamed template, table or caveat must not leave a stale translation behind."""
    registry, tr = load_registry(), overlay(lang)
    assert set(tr["templates"]) <= {t.id for t in load_templates()}
    assert set(tr["tables"]) <= set(registry.tables)


def test_values_cover_sql_labels_used_by_the_dashboard():
    for raw in ["Correct on 1st attempt", "Missed 1st attempt or used hints", "Weekend", "Weekday",
                "Unclassified", "Unknown", "all", "elementary", "junior", "senior"]:
        assert raw in VALUES["vi"], raw


def test_fallbacks():
    assert normalize("fr") == "en" and normalize(None) == "en"
    assert t("language", "vi") == "Ngôn ngữ"
    assert value("hard", "vi") == "Khó"
    assert value("Algebra #3", "vi") == "Algebra #3"
    assert value(3, "vi") == 3
    template = load_templates().get("kpi_overview")
    assert template_text(template, "question", "en") == template.question


def test_describe_in_vietnamese():
    text = load_registry().describe("fct_student_problem_attempts", "vi")
    assert "| Cột | Kiểu | Mô tả |" in text
    assert "Lưu ý:" in text
    assert "cuối cùng bài có được giải" in text


def test_cli_lang(capsys):
    assert main(["--lang", "vi", "list"]) == 0
    assert "Bài tập nào có tỉ lệ đúng lần đầu thấp nhất?" in capsys.readouterr().out
