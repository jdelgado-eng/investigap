"""Pantalla de acceso centrada, con verificación de correo en el alta."""
import streamlit as st
from investigap.auth_service import login, start_registration, confirm_registration
from investigap.config import SIGNUP_CODE_TTL_MIN
from investigap.ui.common import render_footer


def _open_session(name: str, email: str):
    st.session_state.authenticated = True
    st.session_state.user_name = name
    st.session_state.user_role = "Investigador registrado"
    st.session_state.user_email = email.strip().lower()
    st.session_state.pop("pending_signup", None)
    st.rerun()


def _register_tab():
    pending = st.session_state.get("pending_signup")
    if not pending:
        with st.form("register_form"):
            name = st.text_input("Nombre completo")
            email = st.text_input("Correo electrónico")
            password = st.text_input("Contraseña (mínimo 10 caracteres)", type="password")
            submitted = st.form_submit_button("Enviar código de verificación", type="primary",
                                              use_container_width=True)
        if submitted:
            try:
                dev_code = start_registration(name, email, password)
            except Exception as error:  # ValueError de validación o MailError de envío
                st.error(str(error))
            else:
                st.session_state.pending_signup = {"email": email.strip().lower(), "name": name.strip(),
                                                   "password": password, "dev_code": dev_code}
                st.rerun()
        return

    st.info(f"Enviamos un código de 6 dígitos a **{pending['email']}**. Vence en {SIGNUP_CODE_TTL_MIN} minutos. "
            "Revisa también la carpeta de spam.")
    if pending.get("dev_code"):
        st.warning(f"Modo desarrollo (sin SMTP): tu código es **{pending['dev_code']}**")
    with st.form("verify_form"):
        code = st.text_input("Código de verificación", max_chars=6, placeholder="123456")
        confirmed = st.form_submit_button("Verificar y crear cuenta", type="primary", use_container_width=True)
    if confirmed:
        try:
            name = confirm_registration(pending["email"], code)
        except ValueError as error:
            st.error(str(error))
        else:
            _open_session(name, pending["email"])
    c1, c2 = st.columns(2)
    if c1.button("Reenviar código", use_container_width=True):
        try:
            pending["dev_code"] = start_registration(pending["name"], pending["email"], pending["password"])
            st.success("Código reenviado")
        except Exception as error:
            st.error(str(error))
    if c2.button("Usar otro correo", use_container_width=True):
        st.session_state.pop("pending_signup", None)
        st.rerun()


def render():
    left, center, right = st.columns([1, 1.4, 1])
    with center:
        st.markdown("<div style='height:42px'></div>", unsafe_allow_html=True)
        with st.container(border=True):
            st.markdown(
                "<div style='text-align:center; padding:10px 0 4px 0;'>"
                "<div style='font-size:42px; line-height:1.2;'>📚</div>"
                "<h1 style='text-align:center; margin:.25rem 0 .1rem 0;'>InvestiGAP</h1>"
                "<p class='ig-auth-tagline'>Automatiza la construcción de tu investigación</p>"
                "</div>",
                unsafe_allow_html=True,
            )
            tab1, tab2 = st.tabs(["Iniciar sesión", "Crear cuenta"])
            with tab1:
                with st.form("login_form"):
                    email = st.text_input("Correo electrónico")
                    password = st.text_input("Contraseña", type="password")
                    submitted = st.form_submit_button(
                        "Ingresar a InvestiGAP", type="primary", use_container_width=True
                    )
                if submitted:
                    name = login(email, password)
                    if name:
                        _open_session(name, email)
                    st.error("Credenciales inválidas o usuario inexistente")
            with tab2:
                _register_tab()
        render_footer()
