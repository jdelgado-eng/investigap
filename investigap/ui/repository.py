"""Repositorio documental, revisión bibliográfica y consulta opcional por DOI."""
import re
import streamlit as st
from investigap.crossref import fetch_doi_metadata, merge_verified
from investigap.pdf_metadata import metadata_warnings
from investigap.retention import delete_user_data
from investigap.config import RETENTION_HOURS
from investigap.storage import list_papers, save_paper
from investigap.ui.common import current_user, header, inspect_pdf, make_gateway, show_metadata


ISSN_FORMAT = re.compile(r'^\d{4}-?\d{3}[0-9Xx]$')


def _issn_clean(value: str) -> str:
    s = value.strip().upper().replace('-', '')
    if not s:
        return ''
    if not ISSN_FORMAT.fullmatch(value.strip()):
        raise ValueError('El ISSN/eISSN debe tener el formato 1234-5678 (puede terminar en X)')
    return s[:4] + '-' + s[4:]


def render():
    header('Repositorio', 'Consulta y corrige los metadatos de tus fuentes. Son privadas y se conservan solo de forma temporal.')
    st.caption(f'🔒 Solo tú ves estos documentos. Se eliminan automáticamente a las {RETENTION_HOURS:g} h de subirse (también su índice en Gemini).')
    with st.container(border=True):
        st.subheader('Añadir artículos PDF')
        uploaded = st.file_uploader('Agrega artículos al repositorio',
                                    type=['pdf'], accept_multiple_files=True, key='repo_upload')
        validated = []
        for file in uploaded or []:
            try:
                validated.append((inspect_pdf(file.getvalue(), file.name), file.getvalue()))
            except ValueError as exc:
                st.error(f'{file.name}: {exc}')
        if validated:
            st.markdown('**Metadatos recuperados**')
            show_metadata([paper for paper, _ in validated])
            if st.button('Guardar PDFs en el repositorio', type='primary'):
                for paper, data in validated:
                    save_paper(paper, data, owner=current_user())
                st.success(f'{len(validated)} archivo(s) registrados. La indexación ocurre al ejecutar un estudio.')
                st.rerun()

    existing = list_papers(current_user())
    st.subheader(f'Artículos registrados ({len(existing)})')
    show_metadata(existing)
    flagged = [(p, metadata_warnings(p)) for p in existing]
    for paper, issues in flagged:
        if issues:
            st.warning(f"**{paper.get('filename')}**: " + '; '.join(issues) + '.')
    if existing:
        with st.expander('Editar o completar metadatos bibliográficos'):
            mapping = {item['id']: item for item in existing}
            pid = st.selectbox('Artículo a revisar', list(mapping),
                               format_func=lambda key: mapping[key].get('title', key)[:90])
            selected = mapping[pid]
            with st.form(f'edit_pdf_metadata_{pid}'):
                title = st.text_input('Título del artículo', value=selected.get('title') or '')
                authors = st.text_input('Autores', value=selected.get('authors') or '',
                                        help='Autores tal como figuran en la publicación, separados por punto y coma.')
                c1, c2 = st.columns(2)
                with c1:
                    year = st.text_input('Año de publicación', value=selected.get('year') or '',
                                         placeholder='2025')
                    issn = st.text_input('ISSN/eISSN', value=selected.get('issn') or selected.get('eissn') or '',
                                         placeholder='1234-5678',
                                         help='Introduce preferentemente el ISSN impreso; si no está disponible, registra el eISSN.')
                with c2:
                    journal = st.text_input('Revista científica', value=selected.get('journal') or '')
                doi = st.text_input('DOI', value=selected.get('doi') or '',
                                    help='No equivale a validación externa hasta consultarlo en Crossref o con el editor.')
                submitted = st.form_submit_button('Guardar cambios')
            if submitted:
                try:
                    if not title.strip():
                        raise ValueError('El título no puede quedar vacío')
                    if year.strip() and not re.fullmatch(r'(?:19\d{2}|20\d{2}|2100)', year.strip()):
                        raise ValueError('Indica un año válido de cuatro cifras o deja el campo vacío')
                    if doi.strip() and not re.fullmatch(r'10\.\d{4,9}/\S+', doi.strip(), re.I):
                        raise ValueError('DOI inválido; debería comenzar por 10.xxxx/...')
                    updated = {
                        **selected, 'title': title.strip(), 'authors': authors.strip(),
                        'year': year.strip(), 'journal': journal.strip(),
                        'issn': _issn_clean(issn), 'eissn': '', 'doi': doi.strip(),
                        'title_origin': 'Revisión manual',
                        'metadata_origin': 'Revisión manual (sin verificación externa)',
                        'status': 'Corregido manualmente'
                    }
                    if doi.strip().casefold() != str(selected.get('doi') or '').casefold():
                        updated['doi_verified'] = False
                    save_paper(updated)
                    st.success('Cambios guardados. Los Stores ya indexados conservan sus metadatos anteriores.')
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

            st.divider()
            st.markdown('**Consulta opcional en Crossref**')
            st.caption('Si existe DOI, Crossref puede recuperar autores, título, año, revista e ISSN. Esta consulta no necesita clave Gemini y no sustituye los datos introducidos manualmente.')
            if selected.get('doi'):
                if selected.get('doi_verified'):
                    st.success('DOI consultado previamente en Crossref')
                if st.button('Consultar DOI en Crossref', key=f'crossref_{pid}'):
                    with st.spinner('Contrastando metadatos bibliográficos...'):
                        try:
                            response = fetch_doi_metadata(selected['doi'])
                            save_paper(merge_verified(selected, response))
                            st.success('Coincidencia recuperada desde Crossref')
                            st.rerun()
                        except (ValueError, RuntimeError) as exc:
                            st.error(str(exc))
            else:
                st.info('Introduce primero el DOI en la ficha del artículo para habilitar la consulta.')
    st.caption('Los datos incompletos no se completan por conjetura. El DOI identificado en el PDF no acredita por sí mismo que la revista esté indexada en Scopus.')

    with st.expander('Eliminar mis documentos ahora'):
        st.caption('Borra tus PDF guardados y los índices que se crearon para tus estudios en Gemini. Los reportes ya generados se conservan.')
        if st.button('Eliminar todos mis PDF e índices', key='purge_mine'):
            try:
                gateway = make_gateway()
            except Exception:
                gateway = None
            removed = delete_user_data(current_user(), gateway)
            st.success(f"Eliminados {removed['pdfs']} PDF y {removed['stores']} índice(s) remotos.")
            st.rerun()
