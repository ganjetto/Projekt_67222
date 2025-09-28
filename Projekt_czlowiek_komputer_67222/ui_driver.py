# ui_driver.py
import time
from urllib.parse import quote_plus
from datetime import datetime
import pandas as pd
import streamlit as st
import folium
from folium.features import DivIcon

from storage import (
    load_fleet,
    read_plan_version,
    load_progress,
    save_progress_merge,   # MERGE zapisu postępu per trasa
)

from geocode import parse_coord_str  # parser "lat, lon"

# --- opcjonalny import tras po drogach (Google Directions) ---
try:
    from routing import google_directions_polyline as _google_poly
except Exception:
    _google_poly = None


# =========================
# UI helpers
# =========================
def _topbar(title):
    left, _, right = st.columns([1,6,1])
    with left:
        st.markdown(f"<h1 style='margin:0'>{title}</h1>", unsafe_allow_html=True)
    with right:
        st.button("Ustawienia", help="Prototyp")

def _ensure_driver_state():
    st.session_state.setdefault("fleet_routes", {})
    st.session_state.setdefault("fleet_order", [])
    st.session_state.setdefault("route_assignments", {})  # {"A": "login_kierowcy", ...}
    st.session_state.setdefault("driver_done", {})        # tag -> set()
    st.session_state.setdefault("driver_current_idx", {}) # tag -> int
    st.session_state.setdefault("log", [])
    st.session_state.setdefault("_seen_plan_version", "") # wersja planu, którą już widzieliśmy
    if "selected_driver_tag" not in st.session_state:
        st.session_state.selected_driver_tag = st.session_state.fleet_order[0] if st.session_state.fleet_order else None
    for tag in st.session_state.fleet_routes.keys():
        st.session_state.driver_done.setdefault(tag, set())
        st.session_state.driver_current_idx.setdefault(tag, 1)

def _hydrate_from_shared_progress():
    """Wczytaj wspólny plik postępu i zasil lokalny session_state (bez zrywania tego, co jest)."""
    data = load_progress()  # {'driver_done': {'A':[1,2]}, 'driver_current_idx': {'A':3}}
    dd = data.get("driver_done", {})
    ci = data.get("driver_current_idx", {})
    for tag in st.session_state.fleet_routes.keys():
        if tag in dd:
            st.session_state.driver_done[tag] = set(dd[tag])
        if tag in ci:
            st.session_state.driver_current_idx[tag] = int(ci[tag])

def gmaps_directions_url_from_route(route_df: pd.DataFrame, start_idx: int, done_set: set):
    remaining = []
    for _, row in route_df.iterrows():
        num = int(row["#"])
        if num >= start_idx and (num not in done_set):
            addr = str(row["Address"]).strip()
            if not addr or addr.lower() == "nan":
                coord = str(row["Coordinates"]).strip()
                addr = coord if coord else ""
            if addr:
                remaining.append(addr)
    if not remaining:
        return None
    origin = remaining[0]
    destination = remaining[-1]
    wps = remaining[1:-1]
    if len(wps) > 23:
        wps = wps[:23]
    base = "https://www.google.com/maps/dir/?api=1"
    url = f"{base}&origin={quote_plus(origin)}&destination={quote_plus(destination)}&travelmode=driving"
    if wps:
        url += f"&waypoints={'|'.join(quote_plus(w) for w in wps)}"
    return url


# =========================
# MAPA KIEROWCY (Folium)
# =========================
def _driver_map(route_df: pd.DataFrame, done_set: set, current_idx: int) -> folium.Map | None:
    """
    Rysuje mapę dla pojedynczej trasy:
    - markery ponumerowane (#),
    - kolory: done=green, current=yellow, next=blue,
    - łączące linie (po drogach gdy _google_poly dostępny; inaczej linie proste).
    """
    # lista współrzędnych i meta
    pts = []
    for _, r in route_df.iterrows():
        idx = int(r["#"])
        addr = str(r["Address"])
        coord = parse_coord_str(r["Coordinates"])
        if coord:
            pts.append({"#": idx, "addr": addr, "coord": coord})

    if not pts:
        return None

    # start mapy w pierwszym punkcie jeszcze-nie-zrobionym lub w #1
    first_focus = next((p["coord"] for p in pts if p["#"] >= current_idx), pts[0]["coord"])
    m = folium.Map(location=first_focus, zoom_start=13, control_scale=True)

    # kolory statusów
    def _color_for(n: int) -> str:
        if n in done_set:
            return "#10B981"   # green
        if n == current_idx:
            return "#F59E0B"   # amber
        return "#2563EB"       # blue

    # markery: kółko + numer (DivIcon)
    for p in pts:
        color = _color_for(p["#"])
        folium.CircleMarker(p["coord"], radius=7, fill=True, color=color, fill_color=color, fill_opacity=0.95).add_to(m)
        folium.Marker(
            p["coord"],
            icon=DivIcon(
                icon_size=(28, 28),
                icon_anchor=(14, 14),
                html=f'''
                    <div style="display:inline-flex;align-items:center;justify-content:center;
                        width:24px;height:24px;border-radius:999px;background:#fff;
                        border:1px solid #E5E7EB;font-size:12px;font-weight:700;color:#111;">
                        {p["#"]}
                    </div>
                '''
            ),
            popup=f'#{p["#"]}. {p["addr"]}',
        ).add_to(m)

    # linie: pary kolejnych punktów
    for i in range(len(pts)-1):
        a = pts[i]["coord"]; b = pts[i+1]["coord"]
        path = None
        if _google_poly:
            try:
                path = _google_poly(a, b)
            except Exception:
                path = None
        # kolor linii: według statusu segmentu (bieżący = ambra, zrealizowane = zieleń, inne = niebieski)
        seg_num = pts[i+1]["#"]  # docelowy punkt odcinka
        seg_color = _color_for(seg_num)
        folium.PolyLine(path if path else [a, b], weight=5, opacity=0.9, color=seg_color).add_to(m)

    return m


# =========================
# Główny widok kierowcy
# =========================
def _find_route_for_username(username: str):
    """Zwraca tag trasy przypisanej do podanego loginu kierowcy."""
    if not username:
        return None
    for tag, assigned_user in st.session_state.route_assignments.items():
        if assigned_user and assigned_user.strip().lower() == username.strip().lower():
            return tag
    return None

def render_driver():
    _topbar("Widok kierowcy")
    st.write("")
    _ensure_driver_state()

    # 1) Live sync: gdy wersja planu się zmieniła — doładuj trasy + ZERUJ LOKALNY stan (to nowy plan!)
    current_version = read_plan_version()
    if current_version and current_version != st.session_state["_seen_plan_version"]:
        fleet_routes, route_assignments = load_fleet()
        if fleet_routes:
            st.session_state.fleet_routes = fleet_routes
            st.session_state.fleet_order = sorted(list(fleet_routes.keys()))
        if route_assignments:
            st.session_state.route_assignments = route_assignments

        # twardy reset lokalnego postępu (bo plan się zmienił)
        st.session_state.driver_done = {tag: set() for tag in st.session_state.fleet_routes.keys()}
        st.session_state.driver_current_idx = {tag: 1 for tag in st.session_state.fleet_routes.keys()}

        st.session_state["_seen_plan_version"] = current_version
        st.toast("🔄 Zaktualizowano plan floty. Odświeżam widok…")
        st.rerun()

    # 2) Dociągnij wspólny postęp (merge z lokalnym) — zapobiega utracie state po rerunach
    _hydrate_from_shared_progress()

    # --- Auto refresh toggle ---
    auto = st.toggle("Auto-odświeżaj co 5 s", value=True)

    # Fallback: brak planu
    if not st.session_state.fleet_routes:
        st.info("Brak zapisanych tras floty. Poproś dyspozytora o ich wygenerowanie i przypisanie.")
        if auto:
            time.sleep(5); st.rerun()
        return

    # Kierowca: automatycznie wybierz trasę przypisaną do jego loginu
    if st.session_state.role == "Kierowca":
        route_tag = _find_route_for_username(st.session_state.username)
        if not route_tag:
            st.warning("Nie przypisano Ci trasy. Skontaktuj się z dyspozytorem.")
            if auto:
                time.sleep(5); st.rerun()
            return
        st.caption(f"Twoja trasa: **{route_tag}**")
    else:
        tags = st.session_state.fleet_order or sorted(list(st.session_state.fleet_routes.keys()))
        route_tag = st.selectbox(
            "Wybierz trasę do podglądu",
            tags,
            index=tags.index(st.session_state.selected_driver_tag) if st.session_state.selected_driver_tag in tags else 0
        )
        st.session_state.selected_driver_tag = route_tag

    route_df = st.session_state.fleet_routes.get(route_tag)
    if route_df is None or route_df.empty:
        st.warning("Wybrana trasa jest pusta.")
        if auto:
            time.sleep(5); st.rerun()
        return

    done_set = st.session_state.driver_done.get(route_tag, set())
    cur_idx = st.session_state.driver_current_idx.get(route_tag, 1)
    total_points = len(route_df)

    # przeskocz przez wykonane punkty, aż do pierwszego niewykonanego
    while cur_idx <= total_points and (cur_idx in done_set):
        cur_idx += 1
    st.session_state.driver_current_idx[route_tag] = cur_idx

    # ====== MAPA TRASY ======
    with st.container(border=True):
        st.subheader("🗺️ Mapa mojej trasy")
        m = _driver_map(route_df, done_set, cur_idx)
        if m:
            st.components.v1.html(m._repr_html_(), height=520, scrolling=False)
        else:
            st.info("Brak danych do narysowania mapy.")

    # ====== PANEL NAWIGACJI BIEŻĄCY PUNKT ======
    if cur_idx > total_points:
        st.success(f"Wszystkie punkty trasy {route_tag} zrealizowane 🎉")
        if st.button("Zakończ trasę"):
            st.session_state.log.append({
                "time": datetime.now().isoformat(),
                "user": st.session_state.username or st.session_state.role,
                "role": st.session_state.role,
                "route": route_tag,
                "event": "finish_route",
            })
            # MERGE save — tylko jedna trasa, reszta postępu pozostaje
            save_progress_merge(route_tag, sorted(list(done_set)), st.session_state.driver_current_idx.get(route_tag, cur_idx))
        if auto:
            time.sleep(5); st.rerun()
        return

    cur_row = route_df[route_df["#"] == cur_idx].iloc[0]
    cur_addr = str(cur_row["Address"])

    st.markdown(
        f"**Trasa:** {route_tag} • **Bieżący punkt:** #{cur_idx} z {total_points} • "
        f"Pozostało: {total_points - len(done_set) - 1}"
    )

    url_seq = gmaps_directions_url_from_route(route_df, start_idx=cur_idx, done_set=done_set)
    with st.container(border=True):
        st.markdown(f"**Cel teraz:** {cur_addr}")
        if url_seq:
            st.link_button("🗺️ Otwórz trasę w Mapach Google (od bieżącego punktu)", url=url_seq, type="primary")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("Nawiguj tylko do bieżącego"):
                st.info("https://www.google.com/maps/search/?api=1&query=" + cur_addr.replace(" ", "+"))
        with c2:
            if st.button("✅ Zrealizowane + następny"):
                done_set.add(cur_idx)
                st.session_state.driver_done[route_tag] = done_set
                st.session_state.driver_current_idx[route_tag] = cur_idx + 1
                st.session_state.log.append({
                    "time": datetime.now().isoformat(),
                    "user": st.session_state.username or st.session_state.role,
                    "role": st.session_state.role,
                    "route": route_tag,
                    "event": "done",
                    "point": int(cur_idx),
                    "address": cur_addr
                })
                # MERGE save — tylko ta trasa
                save_progress_merge(route_tag, sorted(list(done_set)), st.session_state.driver_current_idx[route_tag])
                st.rerun()

    # ====== LISTA PRZYSTANKÓW ======
    st.write("")
    st.markdown("### Lista przystanków")
    for _, row in route_df.iterrows():
        n = int(row["#"])
        addr = str(row["Address"])
        done = n in done_set
        is_current = (n == st.session_state.driver_current_idx[route_tag])
        badge = "🟢" if done else ("🟡" if is_current else "⚪")

        with st.container(border=True):
            st.markdown(f"{badge} **#{n}** — {addr}")
            c1, c2 = st.columns(2)
            with c1:
                if st.button(f"Nawiguj do #{n}", key=f"{route_tag}_nav_{n}"):
                    st.info("https://www.google.com/maps/search/?api=1&query=" + addr.replace(" ", "+"))
            with c2:
                label = ("Cofnij" if done else "Oznacz jako zrealizowane") + f" #{n}"
                if st.button(label, key=f"{route_tag}_done_{n}"):
                    if done:
                        done_set.remove(n)
                        if n < st.session_state.driver_current_idx[route_tag]:
                            st.session_state.driver_current_idx[route_tag] = n
                        st.session_state.log.append({
                            "time": datetime.now().isoformat(),
                            "user": st.session_state.username or st.session_state.role,
                            "role": st.session_state.role,
                            "route": route_tag,
                            "event": "undo",
                            "point": int(n),
                            "address": addr
                        })
                    else:
                        done_set.add(n)
                        st.session_state.log.append({
                            "time": datetime.now().isoformat(),
                            "user": st.session_state.username or st.session_state.role,
                            "role": st.session_state.role,
                            "route": route_tag,
                            "event": "done",
                            "point": int(n),
                            "address": addr
                        })
                        if n == st.session_state.driver_current_idx[route_tag]:
                            st.session_state.driver_current_idx[route_tag] += 1
                    st.session_state.driver_done[route_tag] = done_set
                    # MERGE save — tylko ta trasa
                    save_progress_merge(route_tag, sorted(list(done_set)), st.session_state.driver_current_idx[route_tag])
                    st.rerun()

    # delikatny polling, żeby driver widział aktualny stan
    if auto:
        time.sleep(5)
        st.rerun()
