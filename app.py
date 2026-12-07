import os
import streamlit as st
import pandas as pd
import plotly.express as px
from streamlit.errors import StreamlitSecretNotFoundError

from cognivance import load_registry, load_templates
from cognivance.i18n import LANGUAGES, field, normalize, t, template_text, value

# General page configuration
st.set_page_config(
    page_title="Junyi Learning Analytics",
    page_icon="🎓",
    layout="wide"
)

# 0. Language toggle (English / Tiếng Việt). The choice is kept in the URL (?lang=vi),
# so a shared link opens in the same language.
if "lang" not in st.session_state:
    st.session_state.lang = normalize(st.query_params.get("lang"))

col_title, col_lang = st.columns([5, 1], vertical_alignment="center")
with col_lang:
    choice = st.segmented_control(
        t("language", st.session_state.lang),
        options=list(LANGUAGES),
        format_func=LANGUAGES.get,
        default=st.session_state.lang,
        key="lang_toggle",
        label_visibility="collapsed",
    )
# Clicking the selected option again deselects it; keep the previous language then.
lang = choice or st.session_state.lang
st.session_state.lang = lang
st.query_params["lang"] = lang

# 1. Native PostgreSQL connection
# Data sources, in order of priority:
#   1. Each [connections.<name>] in .streamlit/secrets.toml (or the Streamlit Cloud secrets).
#   2. SUPABASE_* keys, the same names as in .env, as top-level secrets or environment variables.
#   3. The local Docker warehouse with its default credentials.
LOCAL_WAREHOUSE = {
    "dialect": "postgresql",
    "host": "localhost",
    "port": 5433,
    "database": "warehouse",
    "username": "postgres",
    "password": "postgres",
}

try:
    secrets = st.secrets.to_dict()
except StreamlitSecretNotFoundError:
    secrets = {}

def setting(key, default=None):
    return secrets.get(key) or os.environ.get(key) or default

sources = list(secrets.get("connections", {}))

if not sources and setting("SUPABASE_HOST"):
    source = "supabase"
    conn = st.connection(
        source,
        type="sql",
        dialect="postgresql",
        host=setting("SUPABASE_HOST"),
        port=int(setting("SUPABASE_PORT", 5432)),
        database=setting("SUPABASE_DB", "postgres"),
        username=setting("SUPABASE_USER"),
        password=setting("SUPABASE_PASSWORD"),
        query={"sslmode": setting("SUPABASE_SSLMODE", "require")},
    )
elif not sources:
    source = "local"
    conn = st.connection(source, type="sql", **LOCAL_WAREHOUSE)
else:
    # "local" first, so it's the default when both are configured
    sources.sort(key=lambda name: name != "local")
    source = st.sidebar.selectbox(t("data_source", lang), sources) if len(sources) > 1 else sources[0]
    conn = st.connection(source, type="sql")

with col_title:
    st.title("🎓 " + t("title", lang))
st.markdown(t("subtitle", lang))
st.caption(f"{t('data_source', lang)}: **{source}**")

# Every query comes from registry/question_templates.yml, checked against
# registry/context_registry.yml (python -m cognivance validate).
TEMPLATES = load_templates()
REGISTRY = load_registry()


def ask(template_id, **params):
    """Run a question template; results are cached per (template, params) by st.connection."""
    sql, bound = TEMPLATES.render(template_id, **params)
    return conn.query(sql, params=bound)


def question(template_id):
    return template_text(TEMPLATES.get(template_id), "question", lang)


def F(name):
    """Display name of a SQL column in the current language."""
    return field(name, lang)


def localize(df):
    """Copy of a query result with translated text values and column headers, for display only."""
    out = df.copy()
    for col in out.columns:
        if out[col].dtype == object or pd.api.types.is_string_dtype(out[col].dtype):
            out[col] = out[col].map(lambda v: value(v, lang))
    return out.rename(columns=F)


# 2. Executive metrics (top KPIs)
kpis = ask("kpi_overview")

col1, col2, col3, col4 = st.columns(4)
col1.metric(t("kpi_total", lang), f"{kpis['total_attempts'][0]:,}")
col2.metric(t("kpi_time", lang), f"{kpis['avg_time_seconds'][0]} s")
col3.metric(t("kpi_hints", lang), f"{kpis['avg_hints'][0]}")
col4.metric(t("kpi_first", lang), f"{kpis['pct_first_attempt_correct'][0]}%")

st.divider()

# 3. Analytical charts joining facts and dimensions
col_left, col_right = st.columns(2)

with col_left:
    st.subheader(question("effort_by_difficulty"))
    df_diff = localize(ask("effort_by_difficulty"))
    fig_diff = px.bar(
        df_diff,
        x=F("difficulty"),
        y=[F("avg_attempts"), F("avg_hints")],
        barmode="group",
        labels={"value": F("value"), "variable": F("variable")},
        color_discrete_sequence=["#1f77b4", "#ff7f0e"]
    )
    st.plotly_chart(fig_diff)

with col_right:
    st.subheader(question("activity_by_hour"))
    df_time = localize(ask("activity_by_hour"))
    fig_time = px.line(
        df_time,
        x=F("hour_12"),
        y=F("total_attempts"),
        markers=True,
        line_shape="spline"
    )
    st.plotly_chart(fig_time)

# 4. Interactive table by learning stage
st.subheader(question("performance_by_stage"))
st.dataframe(localize(ask("performance_by_stage")))

st.divider()

# 5. First-attempt success vs. retries per problem
st.subheader("🎯 " + question("attempts_distribution"))
st.caption(t("is_correct_note", lang))

col_metric, col_hist = st.columns([1, 3])

# Single scan of the fact table; KPIs are derived from these buckets in pandas.
df_attempts = ask("attempts_distribution", max_bucket=5)

is_first_ok = df_attempts["outcome"] == "Correct on 1st attempt"
retries = df_attempts[~is_first_ok & (df_attempts["sort_order"] >= 2)]
pct_first_ok = df_attempts.loc[is_first_ok, "total_problems"].sum() / df_attempts["total_problems"].sum() * 100
pct_retried = retries["total_problems"].sum() / df_attempts["total_problems"].sum() * 100
avg_retry_attempts = retries["sum_attempts"].sum() / retries["total_problems"].sum()

with col_metric:
    st.metric(label=t("m_first", lang), value=f"{pct_first_ok:.1f}%", help=t("m_first_help", lang))
    st.metric(label=t("m_retried", lang), value=f"{pct_retried:.1f}%", help=t("m_retried_help", lang))
    st.metric(label=t("m_avg_retry", lang), value=f"{avg_retry_attempts:.2f}", help=t("m_avg_retry_help", lang))

with col_hist:
    fig_attempts = px.bar(
        localize(df_attempts),
        x=F("attempts"),
        y=F("total_problems"),
        color=F("outcome"),
        text_auto=".2s",
        title=t("attempts_chart_title", lang),
        color_discrete_map={
            value("Correct on 1st attempt", lang): "#2ca02c",
            value("Missed 1st attempt or used hints", lang): "#d62728",
        }
    )
    fig_attempts.update_layout(xaxis_type="category", legend_title_text="")
    st.plotly_chart(fig_attempts)

st.divider()

# 6. Weekday and grade views
col_week, col_grade = st.columns(2)

with col_week:
    st.subheader(question("activity_by_weekday"))
    df_week = ask("activity_by_weekday")
    df_week["is_weekend"] = df_week["is_weekend"].map({True: "Weekend", False: "Weekday"})
    fig_week = px.bar(
        localize(df_week),
        x=F("day_name"),
        y=F("total_attempts"),
        color=F("is_weekend"),
        color_discrete_map={value("Weekend", lang): "#ff7f0e", value("Weekday", lang): "#1f77b4"},
    )
    st.plotly_chart(fig_week)

with col_grade:
    st.subheader(question("performance_by_grade"))
    fig_grade = px.line(
        localize(ask("performance_by_grade")),
        x=F("user_grade"),
        y=F("pct_first_attempt_correct"),
        markers=True,
    )
    st.plotly_chart(fig_grade)

# 7. Hardest exercises, filtered by the template's parameters
st.subheader(question("hardest_exercises"))
hardest = TEMPLATES.get("hardest_exercises").params
stage = st.selectbox(
    t("learning_stage", lang),
    hardest["learning_stage"].enum,
    format_func=lambda v: value(v, lang),
)
min_attempts = st.number_input(t("min_rows", lang), min_value=1, value=hardest["min_attempts"].default, step=100)
st.dataframe(localize(ask("hardest_exercises", learning_stage=stage, min_attempts=min_attempts, limit=20)))

# 8. What the numbers mean
with st.expander(t("data_dictionary", lang)):
    for table_name in REGISTRY.tables:
        st.markdown(REGISTRY.describe(table_name, lang))
