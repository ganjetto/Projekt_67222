# app.py — bez trybu geodezyjnego (Google-only)
import time
import streamlit as st
import pandas as pd

from auth import ensure_auth, logout_button
from ui_dashboard import render_dashboard
from ui_result import render_result
from ui_driver import render_driver
from ui_fleet import ai_cluster_plan
from routing import __BUILD__ as ROUTING_BUILD
from storage import load_fleet, load_progress, read_progress_version
from geocode import get_google_key

st.set_page_config(page_title="Optymalizacja Tras Dostaw", layout="wide")
BUILD = "2025-10-01-google-only-app"

# ----- init state -----
st.session_state.setdefault("screen", "dashboard")
st.session_state.setdefault("orders_df", None)
st.session_state.setdefault("route_df", None)
st.session_state.setdefault("fleet_routes", {})
st.session_state.setdefault("fleet_order", [])
st.session_state.setdefault("route_assignments", {})
st.session_state.setdefault("total_km", 0.0)
st.session_state.setdefault("use_traffic", False)
st.session_state.setdefault("log", [])
st.session_state.setdefault("driver_done", {})
st.session_state.setdefault("driver_current_idx", {})

# ----- auth -----
if not ensure_auth():
    st.stop()

ROLE = st.session_state.get("role", "Kierowca").strip()
IS_DRIVER = ROLE.lower() == "kierowca"
IS_ADMIN = ROLE.lower() in ("dispozytor", "administrator", "admin")

# Kierowca zawsze ma swój ekran
if IS_DRIVER:
    st.session_state.screen = "driver"

# ----- sidebar -----
with st.sidebar:
    st.title("Nawigacja")
    st.caption(f"BUILD: {BUILD} • Routing build: {ROUTING_BUILD}")
    st.caption(f"Zalogowany: **{st.session_state.get('username','?')}** • Rola: **{ROLE}**")

    if IS_ADMIN:
        # (opcjonalnie) ruch drogowy
        st.session_state.use_traffic = st.checkbox("Uwzględnij ruch (DM: departure_time=now)", value=False)
        if not get_google_key():
            st.warning("Brak GOOGLE_MAPS_API_KEY — ustaw w st.secrets lub jako zmienną środowiskową.")

        page_lbl = st.radio(
            "Ekran",
            ["Dashboard", "Wynik optymalizacji", "Widok kierowcy", "Plan floty (AI)", "Logi"],
            index={"dashboard":0,"wynik":1,"driver":2,"fleet":3,"logi":4}[st.session_state.screen],
        )
        st.session_state.screen = {
            "Dashboard":"dashboard",
            "Wynik optymalizacji":"wynik",
            "Widok kierowcy":"driver",
            "Plan floty (AI)":"fleet",
            "Logi":"logi",
        }[page_lbl]
    else:
        st.info("Masz dostęp wyłącznie do swojego widoku kierowcy.")
        st.session_state.screen = "driver"

    st.divider()
    logout_button()

# ----- router -----
screen = st.session_state.screen

if IS_DRIVER:
    render_driver()
else:
    if screen == "dashboard":
        render_dashboard()
    elif screen == "wynik":
        render_result()
    elif screen == "driver":
        render_driver()
    elif screen == "fleet":
        ai_cluster_plan()
    elif screen == "logi":
        st.title("Log zdarzeń")
        st.caption("Kto / kiedy / co zmienił (log w pamięci sesji).")

        log_df = pd.DataFrame(st.session_state.log) if st.session_state.log else pd.DataFrame(
            columns=["time", "user", "role", "route", "event", "point", "address"]
        )
        st.dataframe(log_df, use_container_width=True, height=240)
        if not log_df.empty:
            st.download_button("Eksport logu (CSV)", data=log_df.to_csv(index=False).encode("utf-8"),
                               file_name="log_zdarzen.csv", mime="text/csv")

        st.divider()
        st.subheader("Postęp kierowców (LIVE)")
        auto = st.toggle("Auto-odświeżaj co 5 s", value=True)

        progress_version = read_progress_version()
        data = load_progress()
        dd = data.get("driver_done", {})
        ci = data.get("driver_current_idx", {})

        if not st.session_state.fleet_routes:
            fleet_routes, route_assignments = load_fleet()
            if fleet_routes:
                st.session_state.fleet_routes = fleet_routes
                st.session_state.fleet_order = sorted(list(fleet_routes.keys()))
            if route_assignments:
                st.session_state.route_assignments = route_assignments

        if not st.session_state.fleet_routes:
            st.info("Brak planu floty.")
        else:
            rows = []
            for tag, df in st.session_state.fleet_routes.items():
                n = len(df)
                done_set = set(dd.get(tag, []))
                cur_idx = int(ci.get(tag, 1))
                finished = (len(done_set) >= n) or (cur_idx > n)
                status = "✅ zakończona" if finished else f"⏳ w toku ({len(done_set)}/{n})"
                rows.append({"Trasa": tag, "Status": status, "Zrealizowane": f"{len(done_set)}/{n}", "Bieżący #": cur_idx})
            st.dataframe(pd.DataFrame(rows).sort_values("Trasa"), use_container_width=True)

        if auto:
            time.sleep(5)
            st.rerun()
    else:
        render_dashboard()
