"""Único punto de entrada Streamlit. No contiene reglas académicas ni llamadas directas a Gemini."""
import streamlit as st
from investigap.auth_service import end_session, resume_session
from investigap.storage import migrate_legacy_cases, migrate_legacy_pdfs
from investigap.ui.auth import render as render_auth
from investigap.ui.common import apply_style, render_footer, render_user_card
from investigap.ui.new_research import render as new_research
from investigap.ui.repository import render as repository
from investigap.ui.results import render as results
from investigap.ui.dashboard import render as dashboard

st.set_page_config(page_title="InvestiGAP — Investigación científica", page_icon="📚", layout="wide")
apply_style()


@st.cache_resource(show_spinner="Revisando datos locales del proyecto...")
def initialize():
    migrate_legacy_cases()
    migrate_legacy_pdfs()
    return True


@st.cache_resource(ttl=3600, show_spinner=False)
def purge_old_material():
    """Retención temporal: como máximo una vez por hora y sin bloquear la sesión si falla."""
    try:
        from investigap.file_search import read_config
        from investigap.retention import purge_expired
        from investigap.ui.common import make_gateway
        key, _ = read_config()
        return purge_expired(make_gateway() if key else None)
    except Exception:
        return None


def restore_session():
    """Al recargar la página Streamlit crea una sesión nueva; el token de ?s= la restaura sin pedir login."""
    if st.session_state.get("authenticated"):
        return
    token = st.query_params.get("s")
    if token:
        user = resume_session(token)
        if user:
            name, email = user
            st.session_state.update(authenticated=True, user_name=name, user_email=email,
                                    user_role="Investigador registrado")
        else:
            del st.query_params["s"]     # token vencido o inválido


initialize()
purge_old_material()
restore_session()
if not st.session_state.get("authenticated", False):
    render_auth()
    st.stop()

PAGES = ["📝 Registros", "📄 Resultados", "📊 Dashboard", "📚 Repositorio"]
SLUGS = {"registros": PAGES[0], "resultados": PAGES[1], "dashboard": PAGES[2], "repositorio": PAGES[3]}
if "nav_page" not in st.session_state:   # tras una recarga, vuelve al módulo en el que estabas
    st.session_state.nav_page = SLUGS.get(str(st.query_params.get("p", "")).lower(), PAGES[0])

with st.sidebar:
    st.markdown("## 📚 InvestiGAP")
    st.caption("Automatiza la construcción de tu investigación")
    render_user_card()
    page = st.radio("Navegación", PAGES, key="nav_page")
    st.divider()
    if st.button("Cerrar sesión", use_container_width=True):
        end_session(st.query_params.get("s"))   # el token queda revocado en el servidor
        st.session_state.clear()
        st.query_params.clear()
        st.rerun()
st.query_params["p"] = {v: k for k, v in SLUGS.items()}[page]

if page == "📝 Registros":
    new_research()
elif page == "📄 Resultados":
    results()
elif page == "📊 Dashboard":
    dashboard()
elif page == "📚 Repositorio":
    repository()

render_footer()
