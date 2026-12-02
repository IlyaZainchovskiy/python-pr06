"""PY-D6S · Панель над kino.db: кінотеатри, глядачі й теги фільмів."""

import sqlite3
from enum import Enum
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from google import genai
from pydantic import BaseModel, Field

DB = Path(__file__).parent / "kino.db"
VARIANT = "PY-D6S"
ZRIZ = (1960, 1989)            # slice з картки
POROG = 120                    # HAVING: середнє глядачів на перегляд > 120
VYDY = ["жанр", "тема", "настрій"]

MODEL = "gemini-flash-lite-latest"


# ---------- AI: схема відповіді й виклик Gemini 

class Tonalnist(str, Enum):
    POZYTYVNYI = "позитивний"
    NEITRALNYI = "нейтральний"
    NEHATYVNYI = "негативний"


class Nastrij(str, Enum):
    ZAHOPLENNYA = "захоплення"
    SPOKIJ = "спокій"
    ROZCHARUVANNYA = "розчарування"
    ROZDRATUVANNYA = "роздратування"


class MijAnaliz(BaseModel):
    pidstava: str = Field(description="дослівна цитата з відгуку, на якій ґрунтується висновок")
    tonalnist: Tonalnist
    nastrij: Nastrij = Field(description="переважний настрій відгуку")
    klyuchovi_slova: list[str] = Field(min_length=2, max_length=5,
                                       description="слова або словосполучення з відгуку")
    zgadanyj_zhanr: str | None = Field(default=None,
                                       description="жанр, названий у відгуці; null, якщо жанру не названо")


SYSTEM = """Ти аналітик відгуків про фільми. Працюєш українською.
Спирайся тільки на текст відгуку. Якщо оцінки в тексті немає — поверни null.
Жодних пояснень поза полями схеми."""


@st.cache_resource                      
def klijent() -> genai.Client:
    return genai.Client(
        api_key=st.secrets["GEMINI_API_KEY"],
        http_options={"api_version": "v1beta"},     
    )

def analiz_mij(text: str) -> MijAnaliz | None:
    """Розбір відгуку за схемою; None — якщо Gemini недоступний або відповідь не пройшла схему."""
    try:
        resp = klijent().models.generate_content(
            model=MODEL,
            contents=f"Відгук про фільм:\n{text}",
            config={
                "system_instruction": SYSTEM,
                "response_mime_type": "application/json",
                "response_schema": MijAnaliz,
                "temperature": 0.0,
                "max_output_tokens": 400,
            },
        )
        return resp.parsed
    except Exception as exc:
        print("Gemini: виклик не вдався:", type(exc).__name__, exc, flush=True)   # у лог, не користувачу
        return None

@st.cache_resource
def zyednannya() -> sqlite3.Connection:
    conn = sqlite3.connect(DB, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@st.cache_data
def kinoteatry() -> list[str]:
    return [r[0] for r in zyednannya().execute("SELECT DISTINCT cinema FROM views ORDER BY cinema")]


@st.cache_data
def mezhi_glyadachiv() -> tuple[int, int]:
    lo, hi = zyednannya().execute("SELECT MIN(viewers), MAX(viewers) FROM views").fetchone()
    return int(lo), int(hi)


@st.cache_data
def filmy() -> pd.DataFrame:
    return pd.read_sql("SELECT id, title, year FROM films ORDER BY title", zyednannya())


@st.cache_data
def tegy() -> pd.DataFrame:
    return pd.read_sql("""
        SELECT f.title AS "Фільм", f.year AS "Рік", t.kind AS "Вид", t.tag AS "Тег", t.weight AS "Вага"
        FROM tags AS t JOIN films AS f ON f.id = t.film_id
        ORDER BY f.year, f.title, t.kind
    """, zyednannya())



def umovy(rik_vid, rik_do, obrani, min_gl, fragment):
    """Збирає WHERE і параметри. У текст потрапляють лише готові шматки й знаки ?,
    усі значення від користувача йдуть окремо — у params."""
    chastyny = [
        "f.year BETWEEN ? AND ?",
        "v.film_id IN (SELECT film_id FROM tags)",      # лише фільми з тегами
        "v.viewers >= ?",                               # віджет 2
    ]
    params = [rik_vid, rik_do, min_gl]
    if obrani:                                          # віджет 1; порожній вибір = не фільтрувати
        chastyny.append(f"v.cinema IN ({', '.join('?' * len(obrani))})")
        params.extend(obrani)
    if fragment:                                        # віджет 3
        chastyny.append("f.title LIKE ?")
        params.append(f"%{fragment}%")
    return " AND ".join(chastyny), params


@st.cache_data
def zapyt_4(rik_vid, rik_do, obrani, min_gl, fragment) -> pd.DataFrame:
    where, params = umovy(rik_vid, rik_do, obrani, min_gl, fragment)
    sql = f"""
        SELECT v.cinema                  AS "Кінотеатр",
               COUNT(DISTINCT v.film_id) AS "Різних фільмів",
               SUM(v.viewers)            AS "Глядачів",
               ROUND(AVG(v.viewers), 1)  AS "Середнє на перегляд"
        FROM views AS v
        JOIN films AS f ON f.id = v.film_id
        WHERE {where}
        GROUP BY v.cinema
        HAVING AVG(v.viewers) > ?
        ORDER BY SUM(v.viewers) DESC
    """
    return pd.read_sql(sql, zyednannya(), params=params + [POROG])


@st.cache_data
def perehlyady(rik_vid, rik_do, obrani, min_gl, fragment) -> pd.DataFrame:
    where, params = umovy(rik_vid, rik_do, obrani, min_gl, fragment)
    sql = f"""
        SELECT v.viewed_on, v.cinema, v.viewers, f.title, f.year
        FROM views AS v
        JOIN films AS f ON f.id = v.film_id
        WHERE {where}
        ORDER BY v.viewed_on
    """
    return pd.read_sql(sql, zyednannya(), params=params)


@st.cache_data
def chastka_z_tegamy(rik_vid, rik_do, fragment) -> tuple[int, int]:
    """Метрика share_with_rows: скільки фільмів вибірки мають ≥ 1 рядок у tags."""
    sql = """
        SELECT COUNT(*), COALESCE(SUM(id IN (SELECT film_id FROM tags)), 0)
        FROM films
        WHERE year BETWEEN ? AND ?
    """
    params = [rik_vid, rik_do]
    if fragment:
        sql += " AND title LIKE ?"
        params.append(f"%{fragment}%")
    vsogo, z_tegamy = zyednannya().execute(sql, params).fetchone()
    return vsogo, z_tegamy


# ---------- інтерфейс ----------

st.set_page_config(page_title=f"{VARIANT} · Кіно", layout="wide")
st.session_state.setdefault("dodano", 0)          
st.session_state.setdefault("ostanniy", None)     

st.title(f"{VARIANT} · Кінотеатри, глядачі й теги фільмів")

with st.sidebar:
    st.header("Фільтри")
    rik_vid, rik_do = st.slider("Роки випуску фільму", 1920, 2020, ZRIZ)
    obrani = st.multiselect("Кінотеатри", kinoteatry(), placeholder="усі кінотеатри")
    lo, hi = mezhi_glyadachiv()
    min_gl = st.slider("Мінімум глядачів на один перегляд", lo, hi, lo)
    fragment = st.text_input(
        "Пошук за фрагментом назви фільму",
        help="Регістр ігнорується лише для латиниці: «земля» не знайде «Земля».",
    ).strip()
    st.divider()
    st.caption(f"Додано тегів за цю сесію: **{st.session_state.dodano}**")

argumenty = (rik_vid, rik_do, tuple(obrani), min_gl, fragment)
df4 = zapyt_4(*argumenty)
dfv = perehlyady(*argumenty)
vsogo, z_tegamy = chastka_z_tegamy(rik_vid, rik_do, fragment)

c1, c2, c3 = st.columns(3)
c1.metric("Фільмів вибірки з тегами", f"{100 * z_tegamy / vsogo:.1f} %" if vsogo else "—",
          help=f"{z_tegamy} з {vsogo} фільмів мають щонайменше один тег")
c2.metric("Фільмів у вибірці", vsogo)
c3.metric("Переглядів у запиті", len(dfv))

if st.session_state.ostanniy:
    st.info(f"Останній доданий тег: {st.session_state.ostanniy}")

tab_4, tab_grafiky, tab_tegy, tab_ai = st.tabs(["Запит №4", "Графіки", "Теги", "Аналіз відгуку"])

with tab_4:
    st.caption(f"Лише фільми з тегами; кінотеатри, де в середньому > {POROG} глядачів на перегляд.")
    if df4.empty:
        st.warning("За цими фільтрами жоден кінотеатр не проходить умову.")
    else:
        st.dataframe(df4, width="stretch", hide_index=True)

with tab_grafiky:
    if dfv.empty:
        st.warning("За цими фільтрами переглядів немає — графіки не будуються.")
    else:
        st.subheader("Накопичені глядачі за місяцями")
        po_misyatsyah = (
            dfv.assign(misyats=dfv["viewed_on"].str[:7])     # 'РРРР-ММ' — перші 7 символів ISO-дати
               .groupby("misyats")["viewers"].sum()
               .cumsum()
               .rename("Накопичені глядачі")
        )
        st.area_chart(po_misyatsyah)

        st.subheader("Гістограма кількості глядачів на один перегляд")
        fig, ax = plt.subplots(figsize=(8, 3.5))
        ax.hist(dfv["viewers"], bins=24, color="#4C78A8", edgecolor="white")
        ax.set_xlabel("Глядачів на один перегляд")
        ax.set_ylabel("Кількість переглядів")
        st.pyplot(fig)
        plt.close(fig)

with tab_tegy:
    st.subheader("Додати тег фільму")
    fdf = filmy()
    nazvy = {int(i): f"{t} ({y})" for i, t, y in fdf.itertuples(index=False)}

    with st.form("dodaty", clear_on_submit=True):
        film_id = st.selectbox("Фільм", list(nazvy), format_func=nazvy.get)
        tag = st.text_input("Тег")
        kind = st.selectbox("Вид", VYDY)
        weight = st.number_input("Вага", min_value=1, value=1, step=1)
        nadislano = st.form_submit_button("Додати")

    if nadislano:
        tag = tag.strip()
        if not tag:
            st.error("Тег не може бути порожнім.")
        else:
            try:
                with zyednannya() as conn:        
                    conn.execute(
                        "INSERT INTO tags (film_id, tag, kind, weight) VALUES (?, ?, ?, ?)",
                        (film_id, tag, kind, int(weight)),
                    )
            except sqlite3.IntegrityError as exc:
                st.error(f"База відхилила запис: {exc}")
            else:
                st.session_state.dodano += 1
                st.session_state.ostanniy = f"«{tag}» ({kind}, вага {int(weight)}) → {nazvy[film_id]}"
                st.cache_data.clear()             
                st.rerun()                      

    st.subheader("Усі теги")
    st.dataframe(tegy(), width="stretch", hide_index=True)
    
with tab_ai:
    st.subheader("Аналіз відгуку (Gemini)")
    st.caption("Текст відгуку — недовірені дані: висновок показано разом із цитатою, на якій він ґрунтується.")

    with st.form("vidhuk"):
        tekst_vidhuku = st.text_area("Ваш відгук про фільм", height=150)
        rozibraty = st.form_submit_button("Розібрати")

    if rozibraty:
        if not tekst_vidhuku.strip():
            st.warning("Введіть текст відгуку.")
        else:
            with st.spinner("Gemini аналізує відгук…"):
                rez = analiz_mij(tekst_vidhuku)

            if rez is None:
                st.warning("AI-аналіз зараз недоступний (ключ, квота або сервіс). "
                           "Решта застосунку працює як звичайно.")
            else:
                k1, k2 = st.columns(2)
                k1.metric("Тональність", rez.tonalnist.value)
                k2.metric("Настрій", rez.nastrij.value)

                st.markdown("**Підстава — цитата з відгуку:**")
                st.text(rez.pidstava)
                if rez.pidstava.lower() not in tekst_vidhuku.lower():
                    st.warning("Цієї цитати дослівно немає у відгуку — модель переказала текст.")

                st.markdown("**Ключові слова:** " + ", ".join(rez.klyuchovi_slova))
                st.markdown("**Згаданий жанр:** " + (rez.zgadanyj_zhanr or "не названо"))
