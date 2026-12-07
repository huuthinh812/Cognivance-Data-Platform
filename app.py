import os
import streamlit as st
import pandas as pd
import plotly.express as px
from streamlit.errors import StreamlitSecretNotFoundError

from cognivance import load_registry, load_templates

# General page configuration
st.set_page_config(
    page_title="Junyi Learning Analytics",
    page_icon="🎓",
    layout="wide"
)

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
    source = st.sidebar.selectbox("Data source", sources) if len(sources) > 1 else sources[0]
    conn = st.connection(source, type="sql")

st.title("🎓 Junyi Academy — Learning Telemetry")
st.markdown("Analytics dashboard connected directly to the Data Warehouse (Star Schema).")
st.caption(f"Data source: **{source}**")

# Every query comes from registry/question_templates.yml, checked against
# registry/context_registry.yml (python -m cognivance validate).
TEMPLATES = load_templates()
REGISTRY = load_registry()


def ask(template_id, **params):
    """Run a question template; results are cached per (template, params) by st.connection."""
    sql, bound = TEMPLATES.render(template_id, **params)
    return conn.query(sql, params=bound)


def question(template_id):
    return TEMPLATES.get(template_id).question

# 2. Executive metrics (top KPIs)
kpis = ask("kpi_overview")

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Interactions", f"{kpis['total_attempts'][0]:,}")
col2.metric("Average Time", f"{kpis['avg_time_seconds'][0]} s")
col3.metric("Average Hints", f"{kpis['avg_hints'][0]}")
col4.metric("% Correct on 1st Attempt", f"{kpis['pct_first_attempt_correct'][0]}%")

st.divider()

# 3. Analytical charts joining facts and dimensions
col_left, col_right = st.columns(2)

with col_left:
    st.subheader("Effort by Exercise Difficulty")
    df_diff = ask("effort_by_difficulty")
    
    fig_diff = px.bar(
        df_diff, 
        x="difficulty", 
        y=["avg_attempts", "avg_hints"],
        barmode="group",
        labels={"value": "Average", "variable": "Metric", "difficulty": "Difficulty"},
        color_discrete_sequence=["#1f77b4", "#ff7f0e"]
    )
    st.plotly_chart(fig_diff)

with col_right:
    st.subheader("Activity Distribution by Hour of Day")
    df_time = ask("activity_by_hour")
    
    fig_time = px.line(
        df_time, 
        x="hour_12", 
        y="total_attempts",
        markers=True,
        labels={"hour_12": "Hour of Day", "total_attempts": "Interactions"},
        line_shape="spline"
    )
    st.plotly_chart(fig_time)

# 4. Interactive table by learning stage
st.subheader("Performance by Learning Stage")
df_stage = ask("performance_by_stage")
st.dataframe(df_stage)

st.divider()

# 5. First-attempt success vs. retries per problem
st.subheader("🎯 " + question("attempts_distribution"))

st.caption(
    "In Junyi, `is_correct` means the student answered **correctly on the first attempt without hints**. "
    "The dataset does not record whether a problem was eventually solved, so retries show effort, not success."
)

col_metric, col_hist = st.columns([1, 3])

# Single scan of the fact table; KPIs are derived from these buckets in pandas.
df_attempts = ask("attempts_distribution", max_bucket=5)

is_first_ok = df_attempts["outcome"] == "Correct on 1st attempt"
retries = df_attempts[~is_first_ok & (df_attempts["sort_order"] >= 2)]
pct_first_ok = df_attempts.loc[is_first_ok, "total_problems"].sum() / df_attempts["total_problems"].sum() * 100
pct_retried = retries["total_problems"].sum() / df_attempts["total_problems"].sum() * 100
avg_retry_attempts = retries["sum_attempts"].sum() / retries["total_problems"].sum()

with col_metric:
    st.metric(
        label="Correct on 1st attempt",
        value=f"{pct_first_ok:.1f}%",
        help="Without hints, based on is_correct"
    )
    st.metric(
        label="Problems retried",
        value=f"{pct_retried:.1f}%",
        help="Problems with 2 or more attempts"
    )
    st.metric(
        label="Avg. attempts when retried",
        value=f"{avg_retry_attempts:.2f}",
        help="Problems with 2 or more attempts; the dataset does not say if they were eventually solved"
    )

with col_hist:
    fig_attempts = px.bar(
        df_attempts,
        x="attempts",
        y="total_problems",
        color="outcome",
        text_auto=".2s",
        title="Attempts per problem by first-attempt outcome",
        color_discrete_map={
            "Correct on 1st attempt": "#2ca02c",
            "Missed 1st attempt or used hints": "#d62728"
        }
    )
    fig_attempts.update_layout(
        xaxis_title="Number of attempts",
        yaxis_title="Problems",
        xaxis_type="category",
        legend_title_text=""
    )
    st.plotly_chart(fig_attempts)

st.divider()

# 6. Weekday and grade views
col_week, col_grade = st.columns(2)

with col_week:
    st.subheader(question("activity_by_weekday"))
    df_week = ask("activity_by_weekday")
    fig_week = px.bar(
        df_week,
        x="day_name",
        y="total_attempts",
        color="is_weekend",
        labels={"day_name": "Day", "total_attempts": "Interactions", "is_weekend": "Weekend"},
        color_discrete_map={True: "#ff7f0e", False: "#1f77b4"},
    )
    st.plotly_chart(fig_week)

with col_grade:
    st.subheader(question("performance_by_grade"))
    df_grade = ask("performance_by_grade")
    fig_grade = px.line(
        df_grade,
        x="user_grade",
        y="pct_first_attempt_correct",
        markers=True,
        labels={"user_grade": "Grade", "pct_first_attempt_correct": "% correct on 1st attempt"},
    )
    st.plotly_chart(fig_grade)

# 7. Hardest exercises, with parameters from the sidebar
st.subheader(question("hardest_exercises"))
hardest = TEMPLATES.get("hardest_exercises").params
stage = st.selectbox("Learning stage", hardest["learning_stage"].enum)
min_attempts = st.number_input("Minimum problem rows per exercise", min_value=1, value=hardest["min_attempts"].default, step=100)
st.dataframe(ask("hardest_exercises", learning_stage=stage, min_attempts=min_attempts, limit=20))

# 8. What the numbers mean
with st.expander("Data dictionary (context registry)"):
    for table_name in REGISTRY.tables:
        st.markdown(REGISTRY.describe(table_name))
