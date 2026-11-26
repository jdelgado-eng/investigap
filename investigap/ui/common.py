"""Utilidades de interfaz compartidas; evita duplicar convenciones entre vistas."""
from html import escape
import streamlit as st
from investigap.config import GITHUB_REPOSITORY_URL
from investigap.file_search import GeminiGateway, read_config


GITHUB_ICON = """<svg aria-hidden="true" height="19" width="19" viewBox="0 0 16 16" fill="currentColor">
<path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"></path></svg>"""


def apply_style():
    st.markdown('''<style>
    .stApp {background-color:#0e1016;}
    [data-testid="stSidebar"] {background-color:#11131b; border-right:1px solid #262938;}
    div.stButton > button[kind="primary"] {background:#6155e8; border-color:#6155e8; border-radius:9px;}
    div[data-testid="stMetric"] {background:#191b25; border:1px solid #303344;
      border-radius:12px; padding:16px;}
    .ig-user-card {display:flex; align-items:center; gap:11px; padding:12px 12px;
      background:#191b25; border:1px solid #303344; border-radius:12px; margin:8px 0 12px 0;}
    .ig-user-avatar {width:38px; height:38px; flex:0 0 38px; display:flex; align-items:center;
      justify-content:center; border-radius:50%; background:#6155e8; color:white;
      font-size:13px; font-weight:700; letter-spacing:.3px;}
    .ig-user-name {color:#f3f4f6; font-size:.88rem; font-weight:650; line-height:1.25;
      overflow-wrap:anywhere;}
    .ig-user-role {color:#9ca3af; font-size:.73rem; margin-top:3px;}
    .ig-footer {display:flex; align-items:center; justify-content:center; gap:12px;
      margin:26px auto 8px auto; padding:13px 17px; width:min(100%, 920px);
      background:#131620; border:1px solid #262938; border-radius:11px;
      color:#9ca3af; font-size:.82rem;}
    .ig-footer a {display:inline-flex; align-items:center; justify-content:center;
      color:#8ab4f8; text-decoration:none; transition:transform .18s ease,color .18s ease;}
    .ig-footer a:hover {color:#fff; transform:scale(1.1);}
    .ig-auth-tagline {text-align:center; color:#a5a0ff; font-size:.9rem; margin:.35rem 0 1.25rem 0;}
    </style>''', unsafe_allow_html=True)


def header(title: str, subtitle: str = ""):
    st.title(title)
    if subtitle:
        st.caption(subtitle)


def render_user_card():
    name = str(st.session_state.get("user_name", "Investigador")).strip() or "Investigador"
    initials = "".join(part[0].upper() for part in name.split()[:2]) or "IG"
    st.markdown(
        f'''<div class="ig-user-card">
        <div class="ig-user-avatar">{escape(initials)}</div>
        <div><div class="ig-user-name">{escape(name)}</div>
        <div class="ig-user-role">Investigador registrado</div></div></div>''',
        unsafe_allow_html=True,
    )


def render_footer():
    url = escape(GITHUB_REPOSITORY_URL, quote=True)
    st.markdown(
        f'''<div class="ig-footer">
        <span>© 2026 InvestiGAP · Plataforma académica de investigación</span>
        <a href="{url}" target="_blank" rel="noopener noreferrer"
           title="Ver repositorio del proyecto en GitHub" aria-label="Repositorio de InvestiGAP en GitHub">
           {GITHUB_ICON}</a></div>''',
        unsafe_allow_html=True,
    )


def make_gateway() -> GeminiGateway:
    key, model = read_config()
    return GeminiGateway(key or "", model)


def current_user() -> str | None:
    """Correo verificado de la sesión; clave de aislamiento de documentos y casos."""
    return st.session_state.get("user_email")


@st.cache_data(show_spinner=False, max_entries=64)
def inspect_pdf(data: bytes, name: str) -> dict:
    """Extrae metadatos (y los contrasta con Crossref si hay DOI) UNA vez por archivo.

    Antes se re-extraía en cada interacción de Streamlit, lo que volvía lenta toda la página.
    """
    from investigap.crossref import auto_enrich
    from investigap.pdf_metadata import extract_pdf_metadata
    return auto_enrich(extract_pdf_metadata(data, name))


def case_label(case: dict) -> str:
    title = case.get('ctx', {}).get('titulo', 'Sin título').strip() or 'Sin título'
    return f"{title[:56]} · {case.get('id', '')}"


def cases_selector(label: str = "Caso de investigación", key: str | None = None):
    from investigap.storage import list_cases
    cases = list_cases(current_user())
    if not cases:
        st.info("Todavía no hay casos. Crea uno desde «Registros».")
        return None
    mapping = {c["id"]: c for c in cases}
    options = list(mapping)
    preferred = st.session_state.get("focus_case")
    index = options.index(preferred) if preferred in mapping else 0
    case_id = st.selectbox(label, options, index=index, format_func=lambda k: case_label(mapping[k]), key=key)
    return mapping[case_id]


def metadata_rows(papers: list[dict]) -> list[dict]:
    """Una sola tabla bibliográfica para el corpus inicial y el repositorio."""
    return [{
        'Archivo': p.get('filename') or '—',
        'Título': p.get('title') or 'Sin detectar',
        'Autores': p.get('authors') or 'No detectados',
        'Año': p.get('year') or '—',
        'Revista': p.get('journal') or '—',
        'ISSN/eISSN': p.get('issn') or p.get('eissn') or '—',
        'DOI': p.get('doi') or '—',
        'Páginas': p.get('pages') or '—',
    } for p in papers]


def show_metadata(papers: list[dict]):
    import pandas as pd
    if papers:
        st.dataframe(pd.DataFrame(metadata_rows(papers)), hide_index=True, use_container_width=True,
                     column_config={'Archivo': st.column_config.TextColumn(width='medium'),
                                    'Título': st.column_config.TextColumn(width='large'),
                                    'Autores': st.column_config.TextColumn(width='large'),
                                    'Revista': st.column_config.TextColumn(width='medium'),
                                    'ISSN/eISSN': st.column_config.TextColumn(width='small')})
        st.caption('Se muestra primero el ISSN impreso cuando está disponible; si no, se muestra el eISSN. Los metadatos locales son provisionales y no prueban la indexación de la revista.')
