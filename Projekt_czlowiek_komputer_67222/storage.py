# storage.py
import json
import os
import time
import pandas as pd
import streamlit as st
import folium
from folium.features import DivIcon

# Ścieżki plików
FLEET_ROUTES_PATH = os.getenv("FLEET_ROUTES_PATH", "fleet_routes.json")
ROUTE_ASSIGN_PATH = os.getenv("ROUTE_ASSIGN_PATH", "route_assignments.json")

# --- wersjonowanie planu (live sync kierowców) ---
PLAN_VERSION_PATH = os.getenv("PLAN_VERSION_PATH", "fleet_version.txt")

# --- PROGRESS (live sync dla admina/kierowców) ---
PROGRESS_PATH = os.getenv("PROGRESS_PATH", "drivers_progress.json")
PROGRESS_VERSION_PATH = os.getenv("PROGRESS_VERSION_PATH", "progress_version.txt")


# =========================
# Wersja planu
# =========================
def bump_plan_version():
    """Zwiększa 'wersję' planu – zapisuje timestamp do pliku."""
    try:
        with open(PLAN_VERSION_PATH, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception as e:
        st.error(f"Nie udało się zapisać wersji planu: {e}")

def read_plan_version() -> str:
    """Czyta obecną wersję planu (timestamp jako string)."""
    if not os.path.exists(PLAN_VERSION_PATH):
        return ""
    try:
        with open(PLAN_VERSION_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


# =========================
# Zapis / odczyt planu
# =========================
def save_fleet(fleet_routes: dict, route_assignments: dict = None):
    """
    ZAPIS NOWYCH TRAS — podbija wersję planu (kierowcy wykryją zmianę i zresetują lokalny stan).
    fleet_routes: {"A": DataFrame([{"#":1,"Address":"...","Coordinates":"..."} ...]), ...}
    route_assignments: {"A":"login_kierowcy", ...}  (opcjonalnie, jeśli chcesz zapisać razem)
    """
    try:
        serializable = {tag: df.to_dict(orient="records") for tag, df in (fleet_routes or {}).items()}
        with open(FLEET_ROUTES_PATH, "w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"Nie udało się zapisać fleet_routes.json: {e}")

    if route_assignments is not None:
        try:
            with open(ROUTE_ASSIGN_PATH, "w", encoding="utf-8") as f:
                json.dump(route_assignments, f, ensure_ascii=False, indent=2)
        except Exception as e:
            st.error(f"Nie udało się zapisać route_assignments.json: {e}")

    # Uwaga: wersję planu podbijamy TYLKO przy zapisie TRAS
    bump_plan_version()

def save_assignments(route_assignments: dict):
    """
    ZAPIS TYLKO PRZYPISAŃ — NIE podbija wersji planu (nie resetuje kierowców).
    """
    try:
        with open(ROUTE_ASSIGN_PATH, "w", encoding="utf-8") as f:
            json.dump(route_assignments or {}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"Nie udało się zapisać route_assignments.json: {e}")

def load_fleet():
    """
    Zwraca (fleet_routes, route_assignments).
    fleet_routes: {"A": DataFrame, ...} lub {} jeśli brak pliku.
    route_assignments: dict lub {}.
    """
    fleet_routes = {}
    route_assignments = {}

    if os.path.exists(FLEET_ROUTES_PATH):
        try:
            with open(FLEET_ROUTES_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            for tag, rows in (data or {}).items():
                df = pd.DataFrame(rows)
                for col in ["#", "Address", "Coordinates"]:
                    if col not in df.columns:
                        raise ValueError(f"Brak kolumny {col} w zapisanej trasie {tag}")
                fleet_routes[str(tag).upper()] = df
        except Exception as e:
            st.error(f"Nie udało się wczytać fleet_routes.json: {e}")

    if os.path.exists(ROUTE_ASSIGN_PATH):
        try:
            with open(ROUTE_ASSIGN_PATH, "r", encoding="utf-8") as f:
                route_assignments = json.load(f)
            route_assignments = {str(k).upper(): v for k, v in (route_assignments or {}).items()}
        except Exception as e:
            st.error(f"Nie udało się wczytać route_assignments.json: {e}")

    return fleet_routes, route_assignments


# =========================
# PROGRESS: zapis/odczyt + wersja
# =========================
def bump_progress_version():
    try:
        with open(PROGRESS_VERSION_PATH, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception as e:
        st.error(f"Nie udało się zapisać wersji postępu: {e}")

def read_progress_version() -> str:
    if not os.path.exists(PROGRESS_VERSION_PATH):
        return ""
    try:
        with open(PROGRESS_VERSION_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""

def load_progress() -> dict:
    if not os.path.exists(PROGRESS_PATH):
        return {"driver_done": {}, "driver_current_idx": {}}
    try:
        with open(PROGRESS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
            if "driver_done" not in data or "driver_current_idx" not in data:
                data = {"driver_done": {}, "driver_current_idx": {}}
            return data
    except Exception as e:
        st.error(f"Nie udało się wczytać drivers_progress.json: {e}")
        return {"driver_done": {}, "driver_current_idx": {}}

def save_progress_full(progress: dict):
    """Zapis pełnego słownika postępu."""
    try:
        with open(PROGRESS_PATH, "w", encoding="utf-8") as f:
            json.dump(progress or {"driver_done": {}, "driver_current_idx": {}}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"Nie udało się zapisać drivers_progress.json: {e}")
    bump_progress_version()

def save_progress_merge(route_tag: str, done_list, current_idx: int):
    """
    MERGE: wczytuje istniejący postęp, aktualizuje tylko jedną trasę i zapisuje całość.
    Dzięki temu wielu kierowców może równolegle raportować postęp bez kasowania innych.
    """
    data = load_progress()
    dd = data.get("driver_done", {})
    ci = data.get("driver_current_idx", {})
    dd[route_tag] = sorted(list(set(done_list))) if done_list else []
    ci[route_tag] = int(current_idx) if current_idx is not None else 1
    data["driver_done"] = dd
    data["driver_current_idx"] = ci
    save_progress_full(data)

def reset_progress():
    """Czyści globalny postęp kierowców i podbija wersję postępu."""
    empty = {"driver_done": {}, "driver_current_idx": {}}
    try:
        with open(PROGRESS_PATH, "w", encoding="utf-8") as f:
            json.dump(empty, f, ensure_ascii=False, indent=2)
    except Exception as e:
        st.error(f"Nie udało się wyczyścić drivers_progress.json: {e}")
    bump_progress_version()


# =========================
# Pomoc: mapa flotowa (opcjonalna)
# =========================
def _parse_coord_str(s):
    try:
        lat, lon = str(s).split(",")
        return float(lat.strip()), float(lon.strip())
    except Exception:
        return None

def _color_cycle(n):
    base = ["#2563EB","#10B981","#F59E0B","#EF4444","#8B5CF6","#06B6D4","#84CC16","#EC4899","#F97316","#14B8A6"]
    return [base[i % len(base)] for i in range(n)]

def generate_fleet_map_html(fleet_routes: dict, cost_mode: str = "geodesic", html_path: str = None):
    """
    Rysuje mapę planu floty (ponumerowane markery, kolor per trasa).
    Gdy cost_mode == 'google' i dostępne jest routing.google_directions_polyline,
    spróbuje rysować linię po drogach; w przeciwnym razie linie proste.
    """
    if not fleet_routes:
        return None

    first_df = next(iter(fleet_routes.values()))
    if first_df is None or first_df.empty:
        return None
    first_coord = _parse_coord_str(first_df.iloc[0]["Coordinates"])
    if not first_coord:
        return None

    google_poly = None
    if cost_mode == "google":
        try:
            from routing import google_directions_polyline as google_poly
        except Exception:
            google_poly = None

    m = folium.Map(location=first_coord, zoom_start=12, control_scale=True)
    tags = list(fleet_routes.keys())
    colors = _color_cycle(len(tags))
    tag2color = {t: colors[i] for i, t in enumerate(tags)}

    for tag, df in fleet_routes.items():
        color = tag2color.get(tag, "#2563EB")
        # Markery
        for _, r in df.iterrows():
            coord = _parse_coord_str(r["Coordinates"])
            if not coord: 
                continue
            folium.CircleMarker(coord, radius=6, fill=True, color=color, fill_color=color, fill_opacity=0.95).add_to(m)
            folium.Marker(
                coord,
                popup=f"[{tag}] {r['#']}. {r['Address']}",
                icon=DivIcon(
                    icon_size=(28,28),
                    icon_anchor=(14,14),
                    html=(
                        '<div style="display:inline-flex;align-items:center;justify-content:center;'
                        'width:24px;height:24px;border-radius:999px;background:#fff;'
                        'border:1px solid #E5E7EB;font-size:11px;font-weight:700;color:#111;">'
                        f'{r["#"]}</div>'
                    ),
                ),
            ).add_to(m)

        # Linie między kolejnymi punktami
        coords = [_parse_coord_str(x) for x in df["Coordinates"].tolist() if isinstance(x, str) and x]
        for i in range(len(coords)-1):
            a, b = coords[i], coords[i+1]
            path = None
            if google_poly:
                try:
                    path = google_poly(a, b)
                except Exception:
                    path = None
            folium.PolyLine(path if path else [a, b], weight=5, opacity=0.85, color=color).add_to(m)

    if html_path:
        try:
            m.save(html_path)
        except Exception as e:
            st.error(f"Nie udało się zapisać mapy do HTML: {e}")

    return m
