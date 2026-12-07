import pytest

from cognivance import load_registry, load_templates
from cognivance.__main__ import main
from cognivance.templates import TemplateError


@pytest.fixture(scope="module")
def registry():
    return load_registry()


@pytest.fixture(scope="module")
def catalog():
    return load_templates()


def test_registry_is_consistent(registry):
    assert registry.validate() == []


def test_templates_match_registry(registry, catalog):
    assert catalog.validate(registry) == []


def test_registry_covers_every_dbt_mart(registry):
    from pathlib import Path

    marts = {p.stem for p in Path("dbt_project/models/marts").glob("*.sql")}
    assert marts == set(registry.tables)


def _split_top_level(select):
    """Split a SELECT list on commas that are not inside parentheses."""
    parts, depth, current = [], 0, ""
    for ch in select:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    return parts + [current]


def test_registry_columns_match_dbt_select_list(registry):
    """Every column a mart model selects must be documented, and vice versa."""
    import re
    from pathlib import Path

    for name, table in registry.tables.items():
        sql = Path(f"dbt_project/models/marts/{name}.sql").read_text(encoding="utf-8")
        select = re.split(r"^FROM\b", sql.rsplit("SELECT", 1)[1], maxsplit=1, flags=re.M)[0]
        select = re.sub(r"--.*", "", select)
        outputs = set()
        for expr in _split_top_level(select):
            expr = expr.strip()
            if not expr:
                continue
            m = re.search(r"\bAS\s+(\w+)\s*$", expr, re.IGNORECASE | re.DOTALL)
            outputs.add(m.group(1) if m else expr.split(".")[-1])
        assert outputs == set(table.columns), name


def test_render_fills_defaults(catalog):
    sql, params = catalog.render("hardest_exercises")
    assert params == {"learning_stage": "all", "min_attempts": 1000, "limit": 20}
    assert ":learning_stage" in sql


def test_render_coerces_strings(catalog):
    _, params = catalog.render("hardest_exercises", min_attempts="50", limit="5")
    assert params["min_attempts"] == 50 and params["limit"] == 5


@pytest.mark.parametrize(
    "values",
    [
        {"learning_stage": "university"},  # not in enum
        {"limit": 0},  # below min
        {"limit": 1000},  # above max
        {"min_attempts": "lots"},  # not an int
        {"unknown": 1},  # undeclared
    ],
)
def test_render_rejects_bad_params(catalog, values):
    with pytest.raises(TemplateError):
        catalog.render("hardest_exercises", **values)


def test_unknown_template(catalog):
    with pytest.raises(TemplateError):
        catalog.get("nope")


def test_postgres_casts_are_not_binds(catalog):
    assert catalog.get("attempts_distribution").bind_names() == {"max_bucket"}


def test_describe_includes_caveats(registry):
    text = registry.describe("fct_student_problem_attempts")
    assert "is_first_attempt_correct" in text
    assert "eventually solved" in text


def test_cli(capsys):
    assert main(["validate"]) == 0
    assert main(["list"]) == 0
    assert main(["show", "hardest_exercises", "-p", "limit=3"]) == 0
    assert "'limit': 3" in capsys.readouterr().out
    assert main(["show", "hardest_exercises", "-p", "limit=0"]) == 2
