# auth.py
import os
import pandas as pd
import streamlit as st

USERS_CSV = os.getenv("USERS_CSV", "users.csv")

# --------- helpers ---------
def _default_users_df() -> pd.DataFrame:
    # Minimalny zestaw: admin + przykładowy kierowca
    return pd.DataFrame(
        [
            {"username": "admin",       "password": "admin",  "role": "Dyspozytor"},
            {"username": "janusz_wak",  "password": "driver", "role": "Kierowca"},
        ]
    )

def _normalize_users_df(df_raw: pd.DataFrame) -> pd.DataFrame:
    """
    Przyjmuje dowolny CSV z nagłówkami w PL/EN i zwraca DataFrame z kolumnami:
    ['username','password','role'].
    Obsługiwane aliasy:
      - username: username, login, user, uzytkownik
      - password: password, haslo, pass, pwd
      - role: role, rola, type
    Jeśli brak kolumny password → wypełnia 'driver' (poza adminem 'admin' → 'admin' jeśli brak).
    Jeśli brak kolumny role → wypełnia 'Kierowca'.
    """
    if df_raw is None or df_raw.empty:
        return _default_users_df()

    # zbuduj mapę: lower->oryginał
    cols_lower = {str(c).strip().lower(): c for c in df_raw.columns}

    def pick(alias_list):
        for a in alias_list:
            if a in cols_lower:
                return cols_lower[a]
        return None

    col_user = pick(["username", "login", "user", "uzytkownik"])
    col_pass = pick(["password", "haslo", "pass", "pwd"])
    col_role = pick(["role", "rola", "type"])

    out = pd.DataFrame()
    # username (wymagane — jeśli brak, spróbuj złożyć z FirstName/LastName, inaczej fallback)
    if col_user:
        out["username"] = df_raw[col_user].astype(str).str.strip()
    else:
        # Spróbuj poszukać imienia i nazwiska i zbudować login imie_3ostatnieliterynazwiska
        fn = pick(["firstname", "first_name", "imie"])
        ln = pick(["lastname", "last_name", "nazwisko"])
        if fn and ln:
            tmp = (
                df_raw[fn].astype(str).str.strip().str.lower()
                + "_"
                + df_raw[ln].astype(str).str.strip().str.lower().str[-3:].fillna("")
            )
            out["username"] = tmp
            st.warning("Brak kolumny 'username' — zbudowano login z imienia i 3 ostatnich liter nazwiska.")
        else:
            st.warning("Brak kolumny 'username' w users.csv — używam wartości domyślnych.")
            return _default_users_df()

    # password
    if col_pass:
        out["password"] = df_raw[col_pass].astype(str).fillna("").str.strip()
    else:
        # domyślnie 'driver'; dla rekordu 'admin' wymuś 'admin'
        default_pwd = ["admin" if u == "admin" else "driver" for u in out["username"]]
        out["password"] = default_pwd
        st.info("Brak kolumny 'password' w users.csv — ustawiono hasła domyślne ('admin' dla admina, 'driver' dla kierowców).")

    # role
    if col_role:
        out["role"] = df_raw[col_role].astype(str).fillna("").str.strip()
        # ujednolicenie pisowni
        out.loc[out["role"].str.lower().isin(["dispatcher", "admin", "administrator"]), "role"] = "Dyspozytor"
        out.loc[out["role"].str.lower().isin(["driver", "kierowca", "kier"]), "role"] = "Kierowca"
        # fallback puste → Kierowca
        out["role"] = out["role"].replace("", "Kierowca")
    else:
        out["role"] = "Kierowca"
        # jeśli istnieje 'admin' bez roli → ustaw Dyspozytor
        out.loc[out["username"].str.lower() == "admin", "role"] = "Dyspozytor"
        st.info("Brak kolumny 'role' w users.csv — ustawiono role domyślne (Kierowca, admin=Dyspozytor).")

    # sanity: usunięcie duplikatów loginów (zostaw pierwszy)
    out = out.dropna(subset=["username"]).drop_duplicates(subset=["username"], keep="first").reset_index(drop=True)

    # ostateczne wymuszenie typów
    out["username"] = out["username"].astype(str).str.strip()
    out["password"] = out["password"].astype(str).str.strip()
    out["role"] = out["role"].astype(str).str.strip()

    # jeśli po normalizacji wyszło pusto → fallback
    if out.empty:
        st.warning("users.csv po normalizacji jest pusty — używam domyślnej listy użytkowników.")
        return _default_users_df()

    return out


# --------- public API ---------
def load_users() -> pd.DataFrame:
    """Załaduj/utwórz users.csv i zwróć znormalizowaną tabelę (username, password, role)."""
    if not os.path.exists(USERS_CSV):
        df = _default_users_df()
        df.to_csv(USERS_CSV, index=False, encoding="utf-8")
        return df

    try:
        raw = pd.read_csv(USERS_CSV)
    except Exception as e:
        st.error(f"Nie udało się wczytać {USERS_CSV}: {e}")
        return _default_users_df()

    return _normalize_users_df(raw)


# --------- auth flow ---------
def _login_form():
    st.subheader("Logowanie")
    u = st.text_input("Login")
    p = st.text_input("Hasło", type="password")

    if st.button("Zaloguj"):
        users = load_users()
        # pewność, że mamy kolumny
        if not set(["username", "password", "role"]).issubset(users.columns):
            st.error("Błąd w pliku users.csv — brak kolumn username/password/role. Popraw plik lub usuń go, aby utworzyć domyślny.")
            return

        row = users[(users["username"].astype(str) == str(u).strip()) &
                    (users["password"].astype(str) == str(p).strip())]

        if not row.empty:
            role = str(row.iloc[0]["role"]).strip() or "Kierowca"
            st.session_state.authenticated = True
            st.session_state.username = str(u).strip()
            st.session_state.role = role
            st.success(f"Zalogowano jako {u} ({role})")
            st.rerun()
        else:
            st.error("Błędny login lub hasło.")

def ensure_auth() -> bool:
    st.session_state.setdefault("authenticated", False)
    st.session_state.setdefault("username", "")
    st.session_state.setdefault("role", "Kierowca")

    if not st.session_state.authenticated:
        _login_form()
        return False
    return True

def logout_button():
    if st.button("Wyloguj"):
        # CZYSZCZENIE TYLKO KLUCZY LOGOWANIA (bez resetu plików/postępu)
        for k in ["authenticated", "username", "role", "screen"]:
            if k in st.session_state:
                del st.session_state[k]
        st.rerun()
