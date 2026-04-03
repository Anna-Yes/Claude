import sqlite3
import random
from datetime import date, timedelta, datetime

import streamlit as st
import pandas as pd

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DB_PATH = "airline_dashboard.db"

AIRLINES = ["Delta", "United", "Southwest", "American", "JetBlue"]

AIRCRAFT_MAP = {
    "Delta": ["Boeing 737-800", "Airbus A321", "Boeing 767-300"],
    "United": ["Boeing 737-900", "Boeing 787-9", "Airbus A320"],
    "Southwest": ["Boeing 737-700", "Boeing 737-800", "Boeing 737 MAX 8"],
    "American": ["Airbus A321", "Boeing 737-800", "Boeing 787-9"],
    "JetBlue": ["Airbus A320", "Airbus A321neo", "Embraer E190"],
}

AIRLINE_CODES = {
    "Delta": "DL",
    "United": "UA",
    "Southwest": "WN",
    "American": "AA",
    "JetBlue": "B6",
}

AIRPORTS = ["ATL", "LAX", "ORD", "DFW", "DEN", "JFK", "SFO", "SEA", "BOS", "MIA"]

STATUSES = ["Scheduled", "In Service", "Maintenance", "Grounded"]
STATUS_WEIGHTS = [40, 40, 15, 5]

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
        CREATE TABLE IF NOT EXISTS aircraft_assignments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            airline TEXT NOT NULL,
            aircraft_type TEXT NOT NULL,
            aircraft_id TEXT NOT NULL,
            flight_date DATE NOT NULL,
            route TEXT NOT NULL,
            status TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_assignments_airline_date
            ON aircraft_assignments (airline, flight_date);

        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_name TEXT NOT NULL,
            comment_text TEXT NOT NULL,
            airline TEXT,
            comment_date DATE,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()


def seed_sample_data(conn: sqlite3.Connection):
    row_count = conn.execute(
        "SELECT COUNT(*) FROM aircraft_assignments"
    ).fetchone()[0]
    if row_count > 0:
        return

    rng = random.Random(42)
    today = date.today()
    start = today - timedelta(days=15)
    dates = [start + timedelta(days=i) for i in range(30)]

    rows = []
    for airline in AIRLINES:
        code = AIRLINE_CODES[airline]
        aircraft_types = AIRCRAFT_MAP[airline]
        # Generate 6 aircraft per airline
        aircraft_list = []
        for i in range(6):
            tail = f"N{rng.randint(100, 999)}{code}"
            atype = rng.choice(aircraft_types)
            aircraft_list.append((tail, atype))

        for d in dates:
            for tail, atype in aircraft_list:
                origin, dest = rng.sample(AIRPORTS, 2)
                status = rng.choices(STATUSES, weights=STATUS_WEIGHTS, k=1)[0]
                rows.append((airline, atype, tail, d.isoformat(), f"{origin}-{dest}", status))

    conn.executemany(
        "INSERT INTO aircraft_assignments (airline, aircraft_type, aircraft_id, flight_date, route, status) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        rows,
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

def query_assignments(conn, airline, start_date, end_date):
    sql = "SELECT airline, aircraft_type, aircraft_id, flight_date, route, status FROM aircraft_assignments WHERE flight_date BETWEEN ? AND ?"
    params: list = [start_date.isoformat(), end_date.isoformat()]
    if airline != "All Airlines":
        sql += " AND airline = ?"
        params.append(airline)
    sql += " ORDER BY flight_date, airline, aircraft_id"
    return pd.read_sql_query(sql, conn, params=params)


def query_comments(conn, airline, start_date, end_date):
    sql = "SELECT user_name, comment_text, airline, comment_date, created_at FROM comments WHERE comment_date BETWEEN ? AND ?"
    params: list = [start_date.isoformat(), end_date.isoformat()]
    if airline != "All Airlines":
        sql += " AND airline = ?"
        params.append(airline)
    sql += " ORDER BY created_at DESC"
    return pd.read_sql_query(sql, conn, params=params)


def insert_comment(conn, user_name, comment_text, airline, comment_date):
    conn.execute(
        "INSERT INTO comments (user_name, comment_text, airline, comment_date) VALUES (?, ?, ?, ?)",
        (user_name, comment_text, airline, comment_date.isoformat()),
    )
    conn.commit()

# ---------------------------------------------------------------------------
# Streamlit App
# ---------------------------------------------------------------------------

st.set_page_config(page_title="Airline Aircraft Dashboard", layout="wide", page_icon="✈️")

conn = init_db()

st.title("✈️ Airline Aircraft Dashboard")

# ---- Sidebar filters ----
st.sidebar.header("Filters")

airline_options = ["All Airlines"] + AIRLINES
selected_airline = st.sidebar.selectbox("Airline", airline_options)

today = date.today()
default_start = today - timedelta(days=15)
default_end = today + timedelta(days=14)

date_range = st.sidebar.date_input(
    "Date range",
    value=(default_start, default_end),
    min_value=default_start,
    max_value=default_end,
)

if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
    start_date, end_date = date_range
else:
    start_date, end_date = default_start, default_end

# ---- Aircraft assignments ----
df = query_assignments(conn, selected_airline, start_date, end_date)

# Summary metrics
col1, col2, col3, col4 = st.columns(4)
col1.metric("Total Flights", len(df))
col2.metric("Unique Aircraft", df["aircraft_id"].nunique() if not df.empty else 0)
col3.metric("Airlines", df["airline"].nunique() if not df.empty else 0)
col4.metric(
    "In Maintenance",
    int((df["status"] == "Maintenance").sum()) if not df.empty else 0,
)

st.subheader("Aircraft Assignments")

if df.empty:
    st.info("No data for the selected filters.")
else:
    st.dataframe(
        df.rename(columns={
            "airline": "Airline",
            "aircraft_type": "Aircraft Type",
            "aircraft_id": "Tail #",
            "flight_date": "Date",
            "route": "Route",
            "status": "Status",
        }),
        use_container_width=True,
        hide_index=True,
    )

    # Bar chart — aircraft count per day
    st.subheader("Aircraft Count by Day")
    daily_counts = df.groupby("flight_date")["aircraft_id"].count().reset_index()
    daily_counts.columns = ["Date", "Aircraft Count"]
    daily_counts = daily_counts.set_index("Date")
    st.bar_chart(daily_counts)

# ---- Comments section ----
st.divider()
st.subheader("💬 Comments")

comments_df = query_comments(conn, selected_airline, start_date, end_date)

if comments_df.empty:
    st.info("No comments yet. Be the first to add one!")
else:
    for _, row in comments_df.iterrows():
        with st.container(border=True):
            st.markdown(
                f"**{row['user_name']}** — {row['airline']} · {row['comment_date']}"
            )
            st.write(row["comment_text"])
            st.caption(f"Posted {row['created_at']}")

# ---- Add comment form ----
st.subheader("Add a Comment")

with st.form("comment_form", clear_on_submit=True):
    cf_name = st.text_input("Your Name")
    cf_airline = st.selectbox(
        "Airline",
        AIRLINES,
        index=AIRLINES.index(selected_airline) if selected_airline in AIRLINES else 0,
    )
    cf_date = st.date_input("Date", value=today)
    cf_text = st.text_area("Comment")
    submitted = st.form_submit_button("Submit Comment")

    if submitted:
        if not cf_name.strip() or not cf_text.strip():
            st.error("Name and comment cannot be empty.")
        else:
            insert_comment(conn, cf_name.strip(), cf_text.strip(), cf_airline, cf_date)
            st.success("Comment added!")
            st.rerun()
