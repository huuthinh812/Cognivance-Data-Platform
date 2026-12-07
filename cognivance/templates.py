"""Question templates: named analytical questions backed by parameterized SQL."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from cognivance.registry import REGISTRY_DIR, ContextRegistry

DEFAULT_TEMPLATES_PATH = REGISTRY_DIR / "question_templates.yml"

_TYPES = {"int": int, "str": str, "bool": bool}
# `:name` bind markers, skipping Postgres casts such as `::TEXT`
_BIND_RE = re.compile(r"(?<![:\w]):(\w+)\b(?!:)")
_TABLE_RE = re.compile(r"\b(\w+)\.(\w+)\b")


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class Param:
    name: str
    type: str
    default: object = None
    enum: tuple | None = None
    min: int | None = None
    max: int | None = None
    description: str = ""

    def coerce(self, value):
        caster = _TYPES[self.type]
        try:
            if self.type == "bool" and isinstance(value, str):
                value = value.strip().lower() in ("1", "true", "yes", "y")
            else:
                value = caster(value)
        except (TypeError, ValueError):
            raise TemplateError(f"param '{self.name}' expects {self.type}, got {value!r}") from None
        if self.enum is not None and value not in self.enum:
            raise TemplateError(f"param '{self.name}' must be one of {list(self.enum)}, got {value!r}")
        if self.min is not None and value < self.min:
            raise TemplateError(f"param '{self.name}' must be >= {self.min}, got {value!r}")
        if self.max is not None and value > self.max:
            raise TemplateError(f"param '{self.name}' must be <= {self.max}, got {value!r}")
        return value


@dataclass(frozen=True)
class QuestionTemplate:
    id: str
    question: str
    description: str
    tables: tuple[str, ...]
    sql: str
    params: dict[str, Param] = field(default_factory=dict)
    metrics: tuple[str, ...] = ()
    caveats: tuple[str, ...] = ()

    def bind(self, **values) -> dict:
        """Validate user values, fill defaults, and return the bind dict for the SQL."""
        unknown = set(values) - set(self.params)
        if unknown:
            raise TemplateError(f"template '{self.id}' has no params {sorted(unknown)}")
        bound = {}
        for name, param in self.params.items():
            if name in values and values[name] is not None:
                bound[name] = param.coerce(values[name])
            elif param.default is not None:
                bound[name] = param.coerce(param.default)
            else:
                raise TemplateError(f"template '{self.id}' needs param '{name}'")
        return bound

    def bind_names(self) -> set[str]:
        return set(_BIND_RE.findall(self.sql))

    def referenced_tables(self) -> set[tuple[str, str]]:
        """(schema, table) pairs for schema-qualified names in the SQL that look like tables."""
        return {(s, t) for s, t in _TABLE_RE.findall(self.sql) if s in ("raw", "staging", "marts")}


class TemplateCatalog:
    def __init__(self, templates: dict[str, QuestionTemplate]):
        self._templates = templates

    def __iter__(self):
        return iter(self._templates.values())

    def __len__(self):
        return len(self._templates)

    def get(self, template_id: str) -> QuestionTemplate:
        try:
            return self._templates[template_id]
        except KeyError:
            raise TemplateError(
                f"unknown template '{template_id}'; available: {', '.join(self._templates)}"
            ) from None

    def render(self, template_id: str, **values) -> tuple[str, dict]:
        """Return (sql, params) ready for `conn.query(sql, params=params)` or SQLAlchemy text()."""
        template = self.get(template_id)
        return template.sql, template.bind(**values)

    def validate(self, registry: ContextRegistry) -> list[str]:
        """Check every template against the context registry; empty list means valid."""
        errors = []
        for t in self:
            for table in t.tables:
                if table not in registry.tables:
                    errors.append(f"{t.id}: table '{table}' is not in the registry")
            for schema, table in t.referenced_tables():
                if table not in t.tables:
                    errors.append(f"{t.id}: SQL uses {schema}.{table} but `tables` does not list it")
                elif table in registry.tables and registry.tables[table].schema != schema:
                    errors.append(
                        f"{t.id}: {schema}.{table} should be {registry.tables[table].qualified_name}"
                    )
            for metric in t.metrics:
                if metric not in registry.metrics:
                    errors.append(f"{t.id}: metric '{metric}' is not in the registry")
            for caveat in t.caveats:
                if caveat not in registry.caveats:
                    errors.append(f"{t.id}: caveat '{caveat}' is not in the registry")
            binds, declared = t.bind_names(), set(t.params)
            if binds - declared:
                errors.append(f"{t.id}: SQL binds {sorted(binds - declared)} without declaring them")
            if declared - binds:
                errors.append(f"{t.id}: params {sorted(declared - binds)} are never used in the SQL")
            for p in t.params.values():
                if p.type not in _TYPES:
                    errors.append(f"{t.id}: param '{p.name}' has unknown type '{p.type}'")
                elif p.default is not None:
                    try:
                        p.coerce(p.default)
                    except TemplateError as e:
                        errors.append(f"{t.id}: bad default, {e}")
        return errors


def load_templates(path: str | Path = DEFAULT_TEMPLATES_PATH) -> TemplateCatalog:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    templates = {}
    for template_id, spec in raw.get("templates", {}).items():
        params = {
            name: Param(
                name=name,
                type=p["type"],
                default=p.get("default"),
                enum=tuple(p["enum"]) if "enum" in p else None,
                min=p.get("min"),
                max=p.get("max"),
                description=p.get("description", ""),
            )
            for name, p in (spec.get("params") or {}).items()
        }
        templates[template_id] = QuestionTemplate(
            id=template_id,
            question=spec["question"],
            description=(spec.get("description") or "").strip(),
            tables=tuple(spec["tables"]),
            sql=spec["sql"].strip(),
            params=params,
            metrics=tuple(spec.get("metrics", [])),
            caveats=tuple(spec.get("caveats", [])),
        )
    return TemplateCatalog(templates)
