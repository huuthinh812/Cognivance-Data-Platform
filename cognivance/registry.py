"""Context registry: tables, columns, metrics and caveats of the warehouse, read from YAML."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

REGISTRY_DIR = Path(__file__).resolve().parent.parent / "registry"
DEFAULT_REGISTRY_PATH = REGISTRY_DIR / "context_registry.yml"


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class Table:
    name: str
    schema: str
    kind: str
    grain: str
    built_from: str
    columns: dict[str, Column]

    @property
    def qualified_name(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True)
class Metric:
    name: str
    description: str
    sql: str
    table: str


@dataclass(frozen=True)
class Caveat:
    id: str
    applies_to: tuple[str, ...]
    text: str


@dataclass
class ContextRegistry:
    dataset: dict
    layers: dict
    tables: dict[str, Table]
    metrics: dict[str, Metric]
    caveats: dict[str, Caveat]
    relationships: list[tuple[str, str]] = field(default_factory=list)

    def table(self, name: str) -> Table:
        try:
            return self.tables[name]
        except KeyError:
            raise KeyError(f"Table '{name}' is not in the context registry") from None

    def caveats_for(self, ref: str) -> list[Caveat]:
        """Caveats attached to a table ('fct_x') or a column ('fct_x.col')."""
        table = ref.split(".", 1)[0]
        return [
            c for c in self.caveats.values()
            if ref in c.applies_to or (ref == table and any(a.split(".", 1)[0] == table for a in c.applies_to))
        ]

    def validate(self) -> list[str]:
        """Return a list of problems; empty means the registry is consistent."""
        errors = []
        for metric in self.metrics.values():
            if metric.table not in self.tables:
                errors.append(f"metric '{metric.name}' points at unknown table '{metric.table}'")
        for left, right in self.relationships:
            for ref in (left, right):
                if not self._column_exists(ref):
                    errors.append(f"relationship references unknown column '{ref}'")
        for caveat in self.caveats.values():
            for ref in caveat.applies_to:
                if not (ref in self.tables or self._column_exists(ref)):
                    errors.append(f"caveat '{caveat.id}' references unknown '{ref}'")
        return errors

    def _column_exists(self, ref: str) -> bool:
        if "." not in ref:
            return False
        table, column = ref.split(".", 1)
        return table in self.tables and column in self.tables[table].columns

    def describe(self, table_name: str, lang: str = "en") -> str:
        """Markdown description of a table, for docs, analysts or an LLM prompt.

        `lang` picks a translation overlay from registry/translations/; missing text falls back to English.
        """
        from cognivance.i18n import overlay, t as label

        tbl = self.table(table_name)
        tr = overlay(lang)
        tr_table = tr.get("tables", {}).get(table_name, {})
        tr_columns = tr_table.get("columns", {})
        tr_caveats = tr.get("caveats", {})

        lines = [
            f"### {tbl.qualified_name} ({tbl.kind})",
            f"{label('grain', lang)}: {tr_table.get('grain') or tbl.grain}",
            f"{label('built_from', lang)}: {tbl.built_from}",
            "",
            f"| {label('col_column', lang)} | {label('col_type', lang)} | {label('col_description', lang)} |",
            "|---|---|---|",
        ]
        lines += [
            f"| {c.name} | {c.type} | {tr_columns.get(c.name) or c.description} |"
            for c in tbl.columns.values()
        ]
        notes = self.caveats_for(table_name)
        if notes:
            lines += ["", f"{label('caveats', lang)}:"]
            lines += [f"- {' '.join((tr_caveats.get(c.id) or c.text).split())}" for c in notes]
        return "\n".join(lines)


def load_registry(path: str | Path = DEFAULT_REGISTRY_PATH) -> ContextRegistry:
    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    tables = {}
    for name, spec in raw.get("tables", {}).items():
        columns = {
            col: Column(col, cspec["type"], cspec.get("description", ""))
            for col, cspec in spec.get("columns", {}).items()
        }
        tables[name] = Table(
            name=name,
            schema=spec["schema"],
            kind=spec.get("kind", ""),
            grain=spec.get("grain", ""),
            built_from=spec.get("built_from", ""),
            columns=columns,
        )

    metrics = {
        name: Metric(name, spec.get("description", ""), spec["sql"], spec["table"])
        for name, spec in raw.get("metrics", {}).items()
    }
    caveats = {
        c["id"]: Caveat(c["id"], tuple(c.get("applies_to", [])), c["text"])
        for c in raw.get("caveats", [])
    }
    relationships = [(r["from"], r["to"]) for r in raw.get("relationships", [])]

    return ContextRegistry(
        dataset=raw.get("dataset", {}),
        layers=raw.get("layers", {}),
        tables=tables,
        metrics=metrics,
        caveats=caveats,
        relationships=relationships,
    )
