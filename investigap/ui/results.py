"""Documento único del Estado del Arte: avance en vivo, vista previa real del PDF y descargas."""
import hashlib
import pandas as pd
import streamlit as st
from investigap import jobs
from investigap.report import (generate_docx, generate_pdf, render_pdf_pages, report_ready, translation_ready,
                               build_report_markdown)
from investigap.storage import get_case, get_paper, patch_case
from investigap.translation import translate_case
from investigap.ui.common import cases_selector, header, make_gateway, show_metadata


@st.cache_data(show_spinner="Componiendo el PDF...", max_entries=8)
def _pdf_bytes(case_id: str, updated_key: str, english: bool, payload_hash: str) -> bytes:
    case = get_case(case_id)
    papers = [p for p in (get_paper(pid) for pid in case.get("paper_ids", [])) if p]
    return generate_pdf(case, papers, english=english)


@st.cache_data(show_spinner="Preparando la vista previa...", max_entries=8)
def _preview_pages(pdf: bytes) -> list[bytes]:
    return render_pdf_pages(pdf)


def _case_fingerprint(case: dict, english: bool) -> str:
    """Cambia cuando cambia el contenido: invalida la caché del PDF sin releerlo todo."""
    basis = repr((case.get("sections"), case.get("front"), (case.get("translation_en") or {}) if english else None,
                  case.get("estado_arte"), case.get("brechas"), [get_paper(p) for p in case.get("paper_ids", [])]))
    return hashlib.sha1(basis.encode()).hexdigest()


@st.fragment(run_every=3)
def _live_progress(case_id: str):
    """Se refresca solo cada 3 s mientras el trabajo corre en segundo plano."""
    case = get_case(case_id)
    running = jobs.is_running(case_id)
    if running:
        st.info(f"⏳ **{case.get('stage', 'procesando')}** — el análisis continúa en el servidor; "
                "puedes cambiar de módulo sin interrumpirlo.")
        st.progress(_progress_ratio(case))
    for line in (case.get("log") or [])[-8:]:
        st.caption(line)
    if not running:
        st.rerun()  # el trabajo terminó: refresca la página completa


def _progress_ratio(case: dict) -> float:
    from investigap.pipeline import ALL_KEYS
    done = sum(bool((case.get("sections") or {}).get(k)) for k in ALL_KEYS)
    base = (0.15 if case.get("store") else 0.02) + (0.15 if case.get("matriz") else 0)
    return min(0.98, base + 0.6 * done / len(ALL_KEYS) + (0.1 if case.get("front") else 0))


def _prepare_translation(case_id: str):
    with st.status('Preparando la versión académica en inglés...', expanded=True) as status:
        try:
            translate_case(case_id, make_gateway(), progress=st.write)
        except Exception as exc:
            status.update(label='Traducción pendiente; el documento en español se conserva', state='error')
            st.error(f'{type(exc).__name__}: {str(exc)[:230]}')
        else:
            status.update(label='Versión inglesa completada', state='complete')
            st.rerun()


def _preview(pdf: bytes, case_id: str, english: bool):
    """Vista previa fiel: páginas del propio PDF descargable."""
    try:
        pages = _preview_pages(pdf)
    except Exception:  # PyMuPDF ausente: alternativa en texto
        return False
    key = f"page_{case_id}_{'en' if english else 'es'}"
    total = len(pages)
    st.session_state.setdefault(key, 1)
    c1, c2, c3 = st.columns([1, 2, 1], vertical_alignment="center")
    if c1.button("← Anterior", key=f"{key}_prev", disabled=st.session_state[key] <= 1, use_container_width=True):
        st.session_state[key] -= 1
        st.rerun()
    if c3.button("Siguiente →", key=f"{key}_next", disabled=st.session_state[key] >= total, use_container_width=True):
        st.session_state[key] += 1
        st.rerun()
    c2.markdown(f"<div style='text-align:center'>Página <b>{st.session_state[key]}</b> de {total}</div>",
                unsafe_allow_html=True)
    _, middle, _ = st.columns([1, 3, 1])
    with middle:
        st.image(pages[st.session_state[key] - 1], use_container_width=True)
    return True


def render():
    header('Resultados', 'Consulta y descarga el artículo integrado de Estado del Arte generado a partir del corpus documental.')
    case = cases_selector()
    if not case:
        return
    case_id = case['id']
    running = jobs.is_running(case_id)

    st.markdown(f"**Investigación:** {case.get('ctx', {}).get('titulo') or 'Sin título'}")
    st.caption(f"Identificador: {case_id} · Estado: {case.get('status', '')} · Última etapa: {case.get('stage', '')}")
    if case.get('purged'):
        st.caption('🗑️ Los PDF de este caso ya fueron eliminados por la política de retención temporal; el reporte se conserva.')
    if case.get('error') and not running:
        st.error(f"Última incidencia: {case['error']}")

    papers = [p for p in (get_paper(pid) for pid in case.get('paper_ids', [])) if p]
    complete = report_ready(case) and case.get('status') == 'completo'

    if running:
        _live_progress(case_id)
    elif not complete:
        interrupted = jobs.is_interrupted(case)
        if interrupted:
            st.warning('El proceso se interrumpió (el servidor se reinició). El avance está guardado.')
        if case.get('purged'):
            st.info('Este caso no puede reanudarse: sus PDF ya no están disponibles.')
        elif st.button('Reanudar análisis desde el último avance', type='primary'):
            jobs.start(case_id, make_gateway())
            st.rerun()
        if case.get('sections'):
            st.info('Hay secciones ya redactadas; al reanudar solo se generan las que faltan.')
        else:
            st.info('El artículo de Estado del Arte aparecerá aquí cuando termine el análisis del corpus.')
        for line in (case.get('log') or [])[-6:]:
            st.caption(line)

    if complete and not running:
        st.success('Documento generado. La síntesis, las citas y los metadatos requieren revisión documental antes de su uso académico.')
        language_col, download_col = st.columns([1.15, 2.2], vertical_alignment='bottom')
        with language_col:
            language = st.radio('Idioma del documento', ['Español', 'English'], horizontal=True, key=f'result_language_{case_id}')
        english = language == 'English'
        if english and not translation_ready(case):
            with download_col:
                if st.button('Preparar versión en inglés', type='primary', use_container_width=True):
                    _prepare_translation(case_id)
            st.info('La traducción inglesa se genera por secciones sobre el contenido existente. El documento en español no se regenera.')
            english = False
        pdf = _pdf_bytes(case_id, case.get('stage', ''), english, _case_fingerprint(case, english))
        with download_col:
            st.download_button('Descargar Estado del Arte (PDF)', data=pdf, type='primary', use_container_width=True,
                               file_name=f"InvestiGAP_EstadoDelArte_{case_id}_{'EN' if english else 'ES'}.pdf",
                               mime='application/pdf')
        st.markdown('#### Vista previa del reporte')
        if not _preview(pdf, case_id, english):
            st.caption('Vista previa en texto (instala PyMuPDF para ver las páginas del PDF).')
            st.markdown(build_report_markdown(case, papers, english=english))
        with st.expander('Formato editable del mismo documento (Word)'):
            st.download_button('Descargar Estado del Arte (.docx)', data=generate_docx(case, papers, english=english),
                               file_name=f"InvestiGAP_EstadoDelArte_{case_id}_{'EN' if english else 'ES'}.docx",
                               mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document')

    with st.expander('Fuentes y trazabilidad documental'):
        st.subheader('Artículos utilizados')
        if papers:
            show_metadata(papers)
        else:
            st.info('Este caso no dispone de un inventario documental local.')
        st.subheader('Estado de los documentos en el servicio de recuperación')
        st.caption('La carga local de los PDF y su indexación para recuperación son procesos distintos.')
        if case.get('store') and not running:
            if st.button('Actualizar estado de los documentos', key=f'refresh_docs_{case_id}'):
                try:
                    patch_case(case_id, documents=make_gateway().list_documents(case['store']))
                    st.success('Estado documental actualizado')
                    st.rerun()
                except Exception as exc:
                    st.error(f'No fue posible consultar el estado: {type(exc).__name__}: {str(exc)[:180]}')
        remote = case.get('documents') or []
        if remote:
            st.dataframe(pd.DataFrame([{'Archivo': d.get('filename'), 'Estado': d.get('state'), 'Identificador': d.get('name')}
                                       for d in remote]), hide_index=True, use_container_width=True)
        else:
            st.info('No hay documentos indexados confirmados para este estudio.')
        if case.get('sources'):
            st.subheader('Anotaciones citacionales recuperadas')
            for index, source in enumerate(case['sources'], 1):
                with st.expander(f"{index}. {source.get('fuente') or 'Fuente del corpus'}"):
                    st.write(source.get('fragmento') or 'Referencia recibida sin extracto')
        else:
            st.warning('No se dispone de anotaciones citacionales del proveedor. La trazabilidad debe revisarse en los documentos originales.')
