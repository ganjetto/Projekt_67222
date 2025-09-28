# routing.py — Google-only Distance Matrix + Directions + NN + 2-opt
import time
import math
import requests
import pandas as pd
import streamlit as st

from geocode import parse_coord_str, get_google_key

__BUILD__ = "2025-10-01-google-only-B10"

# ---------------- Google Distance Matrix (km) ----------------
@st.cache_data(ttl=6*3600, show_spinner=True)
def google_distance_matrix(coords: list[tuple[float, float]], use_traffic: bool = False) -> list[list[float]]:
    """
    Zwraca macierz odległości drogowej (kilometry) dla listy współrzędnych.
    Batchujemy do 10x10 (=100 elements) żeby uniknąć MAX_ELEMENTS_EXCEEDED.
    """
    api_key = get_google_key()
    if not api_key:
        raise RuntimeError("Brak GOOGLE_MAPS_API_KEY — ustaw w st.secrets lub zmiennych środowiskowych.")

    n = len(coords)
    if n == 0:
        return []

    M = [[0.0] * n for _ in range(n)]
    B = 10  # 10x10=100 elements per request (bezpiecznie dla bezpłatnych limitów)

    def cs(c): return f"{c[0]:.6f},{c[1]:.6f}"

    for i0 in range(0, n, B):
        for j0 in range(0, n, B):
            origins = "|".join(cs(c) for c in coords[i0:i0 + B])
            dests   = "|".join(cs(c) for c in coords[j0:j0 + B])

            url = "https://maps.googleapis.com/maps/api/distancematrix/json"
            params = {
                "origins": origins,
                "destinations": dests,
                "units": "metric",
                "mode": "driving",
                "key": api_key,
            }
            # (opcjonalnie) priorytet ruchu, jeżeli włączone w projekcie
            if use_traffic:
                params["departure_time"] = "now"

            data = requests.get(url, params=params, timeout=30).json()
            status = data.get("status")
            if status != "OK":
                raise RuntimeError(f"Google DM error: {status} / {data}")

            rows = data.get("rows", [])
            for i, row in enumerate(rows):
                elements = row.get("elements", [])
                for j, el in enumerate(elements):
                    di, dj = i0 + i, j0 + j
                    if di < n and dj < n:
                        if el.get("status") == "OK":
                            M[di][dj] = el["distance"]["value"] / 1000.0
                        else:
                            # fallback: jeżeli brak połączenia, ustaw duży koszt
                            M[di][dj] = 1e9

            # throttling delikatny, żeby nie przekroczyć QPS
            time.sleep(0.15)

    return M


def build_cost_matrix(df: pd.DataFrame, use_traffic: bool = False):
    """
    Buduje macierz kosztów z wykorzystaniem **wyłącznie Google Distance Matrix**.
    Wymaga kolumny 'Coordinates' w formacie 'lat, lon'.
    Zwraca (M, coords_list).
    """
    if "Coordinates" not in df.columns:
        raise RuntimeError("Brak kolumny 'Coordinates' — najpierw zgeokoduj adresy.")

    coords = []
    for s in df["Coordinates"].astype(str).tolist():
        c = parse_coord_str(s)
        if c is None:
            raise RuntimeError("Niepoprawne wpisy w 'Coordinates' — popraw lub ponownie zgeokoduj.")
        coords.append(c)

    M = google_distance_matrix(coords, use_traffic=use_traffic)
    return M, coords


# ---------------- Heurystyki: NN + 2-opt ----------------
def nn_route(costM: list[list[float]]) -> list[int]:
    """Greedy Nearest-Neighbor startując od 0."""
    n = len(costM)
    if n == 0:
        return []
    unvisited = list(range(n))
    cur = unvisited.pop(0)
    order = [cur]
    while unvisited:
        nxt = min(unvisited, key=lambda j: costM[cur][j])
        order.append(nxt)
        unvisited.remove(nxt)
        cur = nxt
    return order


def _route_length(order: list[int], costM: list[list[float]], closed: bool = False) -> float:
    if not order:
        return 0.0
    s = 0.0
    for i in range(len(order) - 1):
        s += costM[order[i]][order[i + 1]]
    if closed and len(order) > 1:
        s += costM[order[-1]][order[0]]
    return s


def two_opt(order: list[int], costM: list[list[float]], closed: bool = False, iters: int = 2000):
    """Prosta 2-opt (otwarta domyślnie); zwraca (order, total_km)."""
    if len(order) < 3:
        return order, _route_length(order, costM, closed=closed)

    best = order[:]
    best_cost = _route_length(best, costM, closed=closed)
    n = len(order)

    improved = True
    k = 0
    while improved and k < iters:
        improved = False
        k += 1
        for i in range(1, n - 1):
            for j in range(i + 1, n):
                new_order = best[:i] + best[i:j][::-1] + best[j:]
                new_cost = _route_length(new_order, costM, closed=closed)
                if new_cost + 1e-9 < best_cost:
                    best, best_cost = new_order, new_cost
                    improved = True
        # opcjonalnie można breakować przy braku zmian
    return best, best_cost


# ---------------- Google Directions → polyline (po drogach) ----------------
def _decode_polyline(poly: str):
    index, lat, lng, coords = 0, 0, 0, []
    while index < len(poly):
        for unit in ["lat", "lng"]:
            shift, res = 0, 0
            while True:
                b = ord(poly[index]) - 63
                index += 1
                res |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            d = ~(res >> 1) if (res & 1) else (res >> 1)
            if unit == "lat":
                lat += d
            else:
                lng += d
        coords.append((lat / 1e5, lng / 1e5))
    return coords


@st.cache_data(ttl=6*3600, show_spinner=False)
def google_directions_polyline(origin: tuple[float, float], dest: tuple[float, float]):
    """
    Zwraca listę punktów (lat, lon) opisujących trasę po drogach (overview_polyline),
    albo None, gdy Directions nie odpowie.
    """
    api_key = get_google_key()
    if not api_key:
        return None

    url = "https://maps.googleapis.com/maps/api/directions/json"
    params = {
        "origin": f"{origin[0]:.6f},{origin[1]:.6f}",
        "destination": f"{dest[0]:.6f},{dest[1]:.6f}",
        "mode": "driving",
        "key": api_key,
    }
    data = requests.get(url, params=params, timeout=25).json()
    if data.get("status") != "OK":
        return None
    try:
        poly = data["routes"][0]["overview_polyline"]["points"]
        return _decode_polyline(poly)
    except Exception:
        return None
