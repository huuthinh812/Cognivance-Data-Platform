"""Command line: python -m cognivance {list,show,validate,context,run} ..."""

from __future__ import annotations

import argparse
import os
import sys

from cognivance.i18n import LANGUAGES, template_text
from cognivance.registry import load_registry
from cognivance.templates import TemplateError, load_templates


def _parse_params(pairs: list[str]) -> dict:
    values = {}
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"--param expects key=value, got '{pair}'")
        key, value = pair.split("=", 1)
        values[key] = value
    return values


def cmd_list(args) -> int:
    for t in load_templates():
        params = ", ".join(f"{p.name}={p.default}" for p in t.params.values())
        print(f"{t.id:<24} {template_text(t, 'question', args.lang)}" + (f"  [{params}]" if params else ""))
    return 0


def cmd_show(args) -> int:
    catalog, registry = load_templates(), load_registry()
    t = catalog.get(args.template_id)
    sql, params = catalog.render(t.id, **_parse_params(args.param))
    print(f"-- {template_text(t, 'question', args.lang)}\n-- tables: {', '.join(t.tables)}")
    for caveat_id in t.caveats:
        print(f"-- caveat: {' '.join(registry.caveats[caveat_id].text.split())}")
    print(f"-- params: {params}\n{sql}")
    return 0


def cmd_validate(args) -> int:
    registry = load_registry()
    errors = registry.validate() + load_templates().validate(registry)
    for e in errors:
        print(f"ERROR {e}")
    if not errors:
        print(f"OK: {len(registry.tables)} tables, {len(registry.metrics)} metrics, "
              f"{len(load_templates())} question templates")
    return 1 if errors else 0


def cmd_context(args) -> int:
    registry = load_registry()
    names = args.tables or list(registry.tables)
    print("\n\n".join(registry.describe(n, args.lang) for n in names))
    return 0


def cmd_run(args) -> int:
    """Run a template against a warehouse (needs sqlalchemy + psycopg2)."""
    import pandas as pd
    from sqlalchemy import create_engine, text

    url = args.url or os.environ.get("WAREHOUSE_URL") or "postgresql+psycopg2://postgres:postgres@localhost:5433/warehouse"
    sql, params = load_templates().render(args.template_id, **_parse_params(args.param))
    with create_engine(url).connect() as conn:
        df = pd.read_sql(text(sql), conn, params=params)
    print(df.to_string(index=False))
    return 0


def main(argv=None) -> int:
    # Windows consoles default to a legacy code page that cannot print Vietnamese
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(prog="cognivance", description=__doc__)
    parser.add_argument("--lang", choices=list(LANGUAGES), default="en", help="Output language (en or vi)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="List question templates").set_defaults(func=cmd_list)

    p = sub.add_parser("show", help="Render a template's SQL and params")
    p.add_argument("template_id")
    p.add_argument("--param", "-p", action="append", default=[], metavar="KEY=VALUE")
    p.set_defaults(func=cmd_show)

    sub.add_parser("validate", help="Check templates against the context registry").set_defaults(func=cmd_validate)

    p = sub.add_parser("context", help="Print table descriptions from the registry")
    p.add_argument("tables", nargs="*")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("run", help="Run a template against a warehouse and print the result")
    p.add_argument("template_id")
    p.add_argument("--param", "-p", action="append", default=[], metavar="KEY=VALUE")
    p.add_argument("--url", help="SQLAlchemy URL; defaults to $WAREHOUSE_URL or the local container")
    p.set_defaults(func=cmd_run)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (TemplateError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
