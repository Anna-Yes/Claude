import sqlite3
import random
from datetime import date, timedelta

import streamlit as st
import pandas as pd
import plotly.graph_objects as go

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_PATH = "airline_dashboard.db"

AIRLINES = ["Lufthansa", "Eurowings", "Austrian", "Swiss", "Brussels Airlines"]

AIRLINE_CODES = {
    "Lufthansa":        "LH",
    "Eurowings":        "EW",
    "Austrian":         "OS",
    "Swiss":            "LX",
    "Brussels Airlines":"SN",
}

FLEET_MAP = {
    "Lufthansa":        ["A320", "A321", "A319", "A340", "B747-8"],
    "Eurowings":        ["A320", "A319", "A321neo"],
    "Austrian":         ["B767", "A320", "A319", "Dash8"],
    "Swiss":            ["A220", "A320", "A321", "B777"],
    "Brussels Airlines":["A319", "A320", "A330"],
}

# Tail number prefixes per airline
TAIL_PREFIX = {
    "Lufthansa":        "D-AI",
    "Eurowings":        "D-AE",
    "Austrian":         "OE-L",
    "Swiss":            "HB-I",
    "Brussels Airlines":"OO-S",
}

TAIL_SUFFIXES = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

AIRPORTS = {
    "Lufthansa":        ["FRA", "MUC", "BER", "DUS", "HAM", "VIE", "ZRH"],
    "Eurowings":        ["DUS", "CGN", "HAM", "BER", "STR", "FRA"],
    "Austrian":         ["VIE", "GRZ", "INN", "LNZ", "FRA", "MUC"],
    "Swiss":            ["ZRH", "GVA", "BSL", "FRA", "MUC"],
    "Brussels Airlines":["BRU", "LGG", "ANR", "FRA", "AMS"],
}

STATUSES = ["Scheduled", "Available", "Maintenance", "AOG", "Ferry"]
STATUS_COLORS = {
    "Scheduled":   "#4A90D9",
    "Available":   "#5CB85C",
    "Maintenance": "#F0AD4E",
    "AOG":         "#D9534F",
    "Ferry":       "#9B59B6",
}
STATUS_WEIGHTS = [45, 25, 15, 5, 10]

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

@st.cache_resource
def get_connection():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def create_tables(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS aircraft_schedule (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            airline       TEXT NOT NULL,
            fleet_type    TEXT NOT NULL,
            tail_number   TEXT NOT NULL,
            flight_date   DATE NOT NULL,
            base_airport  TEXT NOT NULL,
            status        TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_schedule_airline_date
            ON aircraft_schedule (airline, flight_date);

        CREATE TABLE IF NOT EXISTS network_planning (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            airline       TEXT NOT NULL,
            flight_date   DATE NOT NULL,
            planned       INTEGER NOT NULL DEFAULT 0,
            forecast      INTEGER NOT NULL DEFAULT 0,
            atm_in        INTEGER NOT NULL DEFAULT 0,
            atm_out       INTEGER NOT NULL DEFAULT 0,
            UNIQUE(airline, flight_date)
        );

        CREATE TABLE IF NOT EXISTS comments (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_name     TEXT NOT NULL,
            comment_text  TEXT NOT NULL,
            airline       TEXT,
            tail_number   TEXT,
            comment_date  DATE,
            created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()


def seed_sample_data(conn: sqlite3.Connection):
    if conn.execute("SELECT COUNT(*) FROM aircraft_schedule").fetchone()[0] > 0:
        return

    rng = random.Random(42)
    today = date.today()
    start = today - timedelta(days=10)
    dates = [start + timedelta(days=i) for i in range(21)]

    schedule_rows = []
    planning_rows = []

    for airline in AIRLINES:
        prefix   = TAIL_PREFIX[airline]
        fleets   = FLEET_MAP[airline]
        airports = AIRPORTS[airline]
        n_aircraft = 8

        tails = []
        for i in range(n_aircraft):
            suffix = TAIL_SUFFIXES[i % len(TAIL_SUFFIXES)]
            extra  = TAIL_SUFFIXES[(i // len(TAIL_SUFFIXES)) % len(TAIL_SUFFIXES)]
            tail   = f"{prefix}{extra}{suffix}"
            fleet  = rng.choice(fleets)
            tails.append((tail, fleet))

        for d in dates:
            scheduled_count = 0
            for tail, fleet in tails:
                airport = rng.choice(airports)
                status  = rng.choices(STATUSES, weights=STATUS_WEIGHTS, k=1)[0]
                if status == "Scheduled":
                    scheduled_count += 1
                schedule_rows.append((airline, fleet, tail, d.isoformat(), airport, status))

            planned  = n_aircraft - rng.randint(0, 2)
            forecast = planned + rng.randint(-1, 1)
            atm_in   = rng.randint(2, 6)
            atm_out  = rng.randint(2, 6)
            planning_rows.append((airline, d.isoformat(), planned, forecast, atm_in, atm_out))

    conn.executemany(
        "INSERT INTO aircraft_schedule (airline, fleet_type, tail_number, flight_date, base_airport, status) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        schedule_rows,
    )
    conn.executemany(
        "INSERT OR IGNORE INTO network_planning (airline, flight_date, planned, forecast, atm_in, atm_out) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        planning_rows,
    )
    conn.commit()


def init_db():
    conn = get_connection()
    create_tables(conn)
    seed_sample_data(conn)
    return conn

# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------

def query_schedule(conn, airline, start_date, end_date):
    sql = """
        SELECT airline, fleet_type, tail_number, flight_date, base_airport, status
        FROM aircraft_schedule
        WHERE flight_date BETWEEN ? AND ?
    """
    params = [start_date.isoformat(), end_date.isoformat()]
    if airline != "All Airlines":
        sql += " AND airline = ?"
        params.append(airline)
    sql += " ORDER BY airline, tail_number, flight_date"
    return pd.read_sql_query(sql, conn, params=params)


def query_network_planning(conn, airline, start_date, end_date):
    sql = """
        SELECT airline, flight_date, planned, forecast, atm_in, atm_out
        FROM network_planning
        WHERE flight_date BETWEEN ? AND ?
    """
    params = [start_date.isoformat(), end_date.isoformat()]
    if airline != "All Airlines":
        sql += " AND airline = ?"
        params.append(airline)
    sql += " ORDER BY flight_date, airline"
    return pd.read_sql_query(sql, conn, params=params)


def query_comments(conn, airline, start_date, end_date):
    sql = """
        SELECT user_name, comment_text, airline, tail_number, comment_date, created_at
        FROM comments
        WHERE comment_date BETWEEN ? AND ?
    """
    params = [start_date.isoformat(), end_date.isoformat()]
    if airline != "All Airlines":
        sql += " AND airline = ?"
        params.append(airline)
    sql += " ORDER BY created_at DESC"
    return pd.read_sql_query(sql, conn, params=params)


def insert_comment(conn, user_name, comment_text, airline, tail_number, comment_date):
    conn.execute(
        "INSERT INTO comments (user_name, comment_text, airline, tail_number, comment_date) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_name, comment_text, airline, tail_number or None, comment_date.isoformat()),
    )
    conn.commit()

# ---------------------------------------------------------------------------
# Streamlit App
# ---------------------------------------------------------------------------

st.set_page_config(page_title="Aircraft Network Dashboard", layout="wide", page_icon="✈️")
st.title("✈️ Aircraft Network Dashboard")

conn = init_db()

# ---- Sidebar filters ----
st.sidebar.header("Filters")

airline_options = ["All Airlines"] + AIRLINES
selected_airline = st.sidebar.selectbox("Airline", airline_options)

today = date.today()
default_start = today - timedelta(days=7)
default_end   = today + timedelta(days=7)

date_range = st.sidebar.date_input(
    "Date range",
    value=(default_start, default_end),
    min_value=today - timedelta(days=10),
    max_value=today + timedelta(days=10),
)
if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date, end_date = default_start, default_end

df = query_schedule(conn, selected_airline, start_date, end_date)

# ---- KPI metrics ----
col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Total Records",     len(df))
col2.metric("Unique Aircraft",   df["tail_number"].nunique()  if not df.empty else 0)
col3.metric("Airlines",          df["airline"].nunique()      if not df.empty else 0)
col4.metric("In Maintenance/AOG",
    int(df["status"].isin(["Maintenance", "AOG"]).sum()) if not df.empty else 0)
col5.metric("Scheduled",
    int((df["status"] == "Scheduled").sum()) if not df.empty else 0)

st.divider()

# ---- Aircraft Position Grid (pivot: tail × date → airport + status) ----
st.subheader("Aircraft Position Grid")

if df.empty:
    st.info("No data for the selected filters.")
else:
    pivot_df = df.pivot_table(
        index=["airline", "fleet_type", "tail_number"],
        columns="flight_date",
        values=["base_airport", "status"],
        aggfunc="first",
    )

    # Build a display-friendly styled table: "AIRPORT (status)" per cell
    date_cols = sorted(df["flight_date"].unique())
    display_rows = []
    for (airline, fleet, tail), grp in df.groupby(["airline", "fleet_type", "tail_number"]):
        row = {"Airline": airline, "Fleet": fleet, "Tail #": tail}
        day_map = grp.set_index("flight_date")[["base_airport", "status"]].to_dict("index")
        for d in date_cols:
            if d in day_map:
                row[d] = f"{day_map[d]['base_airport']} · {day_map[d]['status']}"
            else:
                row[d] = ""
        display_rows.append(row)

    display_df = pd.DataFrame(display_rows)

    def color_cell(val):
        for status, color in STATUS_COLORS.items():
            if status in val:
                return f"background-color: {color}22; color: #333"
        return ""

    date_col_names = [c for c in display_df.columns if c not in ("Airline", "Fleet", "Tail #")]
    styled = display_df.style.applymap(color_cell, subset=date_col_names)

    st.dataframe(styled, use_container_width=True, hide_index=True, height=420)

    # Legend
    legend_cols = st.columns(len(STATUS_COLORS))
    for col, (status, color) in zip(legend_cols, STATUS_COLORS.items()):
        col.markdown(
            f'<span style="background:{color};padding:2px 8px;border-radius:4px;'
            f'font-size:12px;color:#fff">{status}</span>',
            unsafe_allow_html=True,
        )

st.divider()

# ---- Charts ----
chart_col1, chart_col2 = st.columns(2)

with chart_col1:
    granularity = st.radio("Granularity", ["Day", "Month"], horizontal=True)
    st.subheader(f"Aircraft Count by {granularity}")

    if not df.empty:
        tmp = df.copy()
        if granularity == "Month":
            tmp["Period"] = pd.to_datetime(tmp["flight_date"]).dt.to_period("M").astype(str)
        else:
            tmp["Period"] = tmp["flight_date"]

        counts = tmp.groupby("Period")["tail_number"].nunique().reset_index()
        counts.columns = ["Period", "Unique Aircraft"]
        st.bar_chart(counts.set_index("Period"))

with chart_col2:
    st.subheader("Heatmap")
    heatmap_y = st.selectbox("Break down by", ["Airline", "Fleet Type", "Status", "Airport"])
    y_col_map = {"Airline": "airline", "Fleet Type": "fleet_type",
                 "Status": "status", "Airport": "base_airport"}
    y_col = y_col_map[heatmap_y]

    if not df.empty:
        tmp = df.copy()
        if granularity == "Month":
            tmp["_period"] = pd.to_datetime(tmp["flight_date"]).dt.to_period("M").astype(str)
        else:
            tmp["_period"] = tmp["flight_date"]

        heat = (
            tmp.groupby(["_period", y_col])["tail_number"]
            .count()
            .reset_index()
            .rename(columns={"_period": "Period", "tail_number": "Count"})
        )
        pivot = heat.pivot(index=y_col, columns="Period", values="Count").fillna(0)

        fig = go.Figure(go.Heatmap(
            z=pivot.values,
            x=pivot.columns.tolist(),
            y=pivot.index.tolist(),
            colorscale="Blues",
            hoverongaps=False,
            hovertemplate="%{y}<br>%{x}<br>Count: %{z}<extra></extra>",
        ))
        fig.update_layout(
            xaxis_title="Period",
            yaxis_title=heatmap_y,
            margin=dict(l=10, r=10, t=10, b=10),
            height=320,
        )
        st.plotly_chart(fig, use_container_width=True)

st.divider()

# ---- Network Planning Panel ----
st.subheader("Network Planning")

np_df = query_network_planning(conn, selected_airline, start_date, end_date)

if np_df.empty:
    st.info("No network planning data for the selected filters.")
else:
    np_display = np_df.rename(columns={
        "airline":     "Airline",
        "flight_date": "Date",
        "planned":     "Planned",
        "forecast":    "Forecast",
        "atm_in":      "ATM In",
        "atm_out":     "ATM Out",
    })

    def highlight_variance(row):
        styles = [""] * len(row)
        try:
            idx_p = row.index.get_loc("Planned")
            idx_f = row.index.get_loc("Forecast")
            diff = row["Forecast"] - row["Planned"]
            color = "#d9534f22" if diff < 0 else "#5cb85c22" if diff > 0 else ""
            styles[idx_p] = f"background-color: {color}"
            styles[idx_f] = f"background-color: {color}"
        except Exception:
            pass
        return styles

    st.dataframe(
        np_display.style.apply(highlight_variance, axis=1),
        use_container_width=True,
        hide_index=True,
    )

st.divider()

# ---- Comments / Write-back ----
st.subheader("💬 Comments")

comments_df = query_comments(conn, selected_airline, start_date, end_date)

if comments_df.empty:
    st.info("No comments yet.")
else:
    for _, row in comments_df.iterrows():
        with st.container(border=True):
            tail_label = f" · {row['tail_number']}" if row.get("tail_number") else ""
            st.markdown(
                f"**{row['user_name']}** — {row['airline']}{tail_label} · {row['comment_date']}"
            )
            st.write(row["comment_text"])
            st.caption(f"Posted {row['created_at']}")

st.subheader("Add a Comment")

tail_options = [""] + sorted(df["tail_number"].unique().tolist()) if not df.empty else [""]

with st.form("comment_form", clear_on_submit=True):
    c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
    cf_name    = c1.text_input("Your Name")
    cf_airline = c2.selectbox(
        "Airline", AIRLINES,
        index=AIRLINES.index(selected_airline) if selected_airline in AIRLINES else 0,
    )
    cf_tail    = c3.selectbox("Tail # (optional)", tail_options)
    cf_date    = c4.date_input("Date", value=today)
    cf_text    = st.text_area("Comment")
    submitted  = st.form_submit_button("Submit Comment")

    if submitted:
        if not cf_name.strip() or not cf_text.strip():
            st.error("Name and comment are required.")
        else:
            insert_comment(conn, cf_name.strip(), cf_text.strip(),
                           cf_airline, cf_tail or None, cf_date)
            st.success("Comment added!")
            st.rerun()
