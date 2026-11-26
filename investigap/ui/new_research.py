"""Flujo sencillo en tres pasos: delimitación mínima, título y corpus reutilizable."""
from pathlib import Path
import streamlit as st
from investigap.config import MAX_PAPERS_CASE
from investigap import jobs
from investigap.pdf_metadata import metadata_warnings
from investigap.storage import create_case, list_papers, save_paper
from investigap.ui.common import current_user, header, inspect_pdf, make_gateway, show_metadata


def validate_keywords(items: list[str]) -> list[str]:
    """Una a cinco expresiones, sin duplicados ni texto excesivamente largo."""
    normalized = [x.strip() for x in items if isinstance(x, str)]
    if not 1 <= len(normalized) <= 5:
        raise ValueError('Agrega entre 1 y 5 palabras clave o conceptos principales')
    if any(len(x) < 2 or len(x) > 80 or '\n' in x for x in normalized):
        raise ValueError('Cada concepto debe tener entre 2 y 80 caracteres, en una sola línea')
    if len({x.casefold() for x in normalized}) != len(normalized):
        raise ValueError('Elimina las palabras clave repetidas')
    return normalized


def _launch(case_id: str):
    """Inicia el análisis en segundo plano: los clics posteriores ya no lo interrumpen."""
    started = jobs.start(case_id, make_gateway())
    st.session_state.focus_case = case_id
    if started:
        st.success('El análisis se está ejecutando en segundo plano. Abre «Resultados» para ver el avance en vivo; '
                   'puedes cambiar de módulo sin interrumpirlo.')
    else:
        st.info('Este estudio ya se estaba procesando. Consulta «Resultados».')


def render():
    header('Registros', 'Define el tema, asigna un título y selecciona los artículos para analizar.')
    step = st.session_state.setdefault('topic_step', 1)
    st.progress(step / 3, text=f'Paso {step} de 3')
    if step == 1:
        st.subheader('1. Delimitación del tema')
        st.caption('Solo el tema y al menos una palabra clave son obligatorios en este paso.')
        existing_keywords = st.session_state.get('case_ctx', {}).get('keywords_list', [])
        with st.form('research_context'):
            area = st.text_input(
                'Tema específico o área de conocimiento *',
                value=st.session_state.get('case_ctx', {}).get('area', ''),
                placeholder='Ej.: Inteligencia Artificial para la detección de brechas de investigación académica',
                help=('Delimita qué deseas investigar. Ejemplos: «Modelo de Inteligencia Artificial '
                      'aplicado a la investigación científica», «IA generativa para construir estados del arte», '
                      '«Detección automática de vacíos en literatura científica».'),
            )
            c1, c2 = st.columns(2)
            with c1:
                enfoque = st.text_input(
                    'Metodología o enfoque previsto (opcional)',
                    value=st.session_state.get('case_ctx', {}).get('enfoque', ''),
                    placeholder='Ej.: revisión sistemática, estudio experimental...',
                    help='Una idea de cómo estudiarás el tema: investigación experimental, teórica, '
                         'revisión sistemática, desarrollo de un modelo o estudio de caso. Puedes dejarlo vacío.',
                )
                poblacion = st.text_input(
                    'Contexto o población de interés (opcional)',
                    value=st.session_state.get('case_ctx', {}).get('poblacion', ''),
                    placeholder='Ej.: publicaciones de informática de 2020–2026',
                    help='Úsalo si el estudio se enfoca en un lugar, grupo demográfico, industria, '
                         'disciplina, institución o periodo histórico específico.',
                )
            with c2:
                contribucion = st.text_input(
                    'Contribución esperada (opcional)',
                    value=st.session_state.get('case_ctx', {}).get('contribucion', ''),
                    placeholder='Ej.: identificar oportunidades de investigación',
                    help='¿Qué esperas lograr? Por ejemplo, proponer una solución, analizar un impacto, '
                         'desarrollar una teoría, comparar métodos o identificar brechas.',
                )
                pregunta = st.text_area(
                    'Problema o pregunta principal (opcional)',
                    value=st.session_state.get('case_ctx', {}).get('pregunta', ''),
                    placeholder='Ej.: ¿Qué limitaciones presentan los modelos actuales de IA para detectar brechas de investigación en artículos científicos?',
                    help='Formula lo que necesitas comprender o resolver. Conviene redactar una pregunta '
                         'clara, específica y susceptible de análisis documental. Puedes completarla más adelante.',
                    height=110,
                )
            keywords = st.multiselect(
                'Palabras clave o conceptos principales *',
                # Solo se muestran términos que el propio usuario ya escribió al editar el paso.
                options=existing_keywords,
                default=existing_keywords,
                accept_new_options=True, max_selections=5,
                placeholder='Escribe tus propios conceptos y presiona Enter (1 a 5)',
                help='No hay palabras predefinidas: escribe cada término o expresión y presiona Enter para convertirlo en una etiqueta. '
                     'Mínimo una y máximo cinco; puedes eliminarlas con la «×» de cada etiqueta.',
            )
            st.caption(f'{len(keywords)}/5 conceptos seleccionados · mínimo 1')
            submitted = st.form_submit_button('Continuar al título', type='primary')
        if submitted:
            try:
                words = validate_keywords(keywords)
                if len(area.strip()) < 8:
                    raise ValueError('Introduce un tema específico de al menos 8 caracteres')
                st.session_state.case_ctx = dict(
                    area=area.strip(), enfoque=enfoque.strip(), poblacion=poblacion.strip(),
                    contribucion=contribucion.strip(), pregunta=pregunta.strip(),
                    keywords=', '.join(words), keywords_list=words,
                )
                st.session_state.topic_step = 2
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    elif step == 2:
        with st.form('research_title'):
            st.subheader('2. Título de la investigación')
            title = st.text_input('Título del estudio *', value=st.session_state.get('selected_title', ''),
                                  placeholder='Ej.: Inteligencia Artificial Generativa para identificar brechas y construir estados del arte',
                                  help='El título describe la temática, el propósito y, si corresponde, el método. '
                                       'Puedes modificarlo antes de crear el caso.')
            submitted = st.form_submit_button('Continuar al corpus', type='primary')
        if submitted:
            if len(title.strip()) < 12:
                st.error('Introduce un título descriptivo de al menos 12 caracteres')
            else:
                st.session_state.selected_title = title.strip()
                st.session_state.topic_step = 3
                st.rerun()
        if st.button('← Volver al paso 1'):
            st.session_state.topic_step = 1
            st.rerun()
    else:
        st.subheader('3. Corpus documental')
        st.caption(f'Selecciona entre 1 y {MAX_PAPERS_CASE} artículos. Se inspeccionan sus datos antes de enviarlos a File Search. '
               'Tus PDF se conservan solo de forma temporal.')
        uploaded = st.file_uploader('Añadir nuevos PDFs al corpus', type=['pdf'], accept_multiple_files=True,
                                    key='case_pdf_upload')
        fresh = []
        for f in uploaded or []:
            try:
                fresh.append((inspect_pdf(f.getvalue(), f.name), f.getvalue()))
            except ValueError as exc:
                st.error(f'{f.name}: {exc}')
        if fresh:
            show_metadata([p for p, _ in fresh])
            if st.button('Registrar estos PDFs'):
                for p, data in fresh:
                    save_paper(p, data, owner=current_user())
                st.success('Documentos añadidos a tu repositorio temporal')
                st.rerun()
        papers = list_papers(current_user())
        if not papers:
            st.info('Registra al menos un documento aquí o en «Repositorio».')
        by_id = {p['id']: p for p in papers if Path(p.get('path', '')).is_file()}
        chosen = st.multiselect(f'Corpus a analizar (máximo {MAX_PAPERS_CASE} PDFs)', list(by_id),
                                format_func=lambda x: f"{by_id[x]['title'][:65]} · {by_id[x].get('year') or 'año s/d'}",
                                max_selections=MAX_PAPERS_CASE)
        if chosen:
            st.markdown('**Artículos del análisis**')
            show_metadata([by_id[pid] for pid in chosen])
            for pid in chosen:
                issues = metadata_warnings(by_id[pid])
                if issues:
                    st.warning(f"**{by_id[pid]['filename']}** — revisa sus metadatos en «Repositorio» antes de analizar "
                               f"(las citas del reporte dependen de ellos): " + '; '.join(issues) + '.')
        if st.button('Crear estudio y analizar', type='primary', disabled=not chosen):
            ctx = {**st.session_state.get('case_ctx', {}), 'titulo': st.session_state.get('selected_title', ''),
                   'investigador': st.session_state.get('user_name', 'Investigador')}
            case = create_case(ctx, chosen, owner=current_user())
            st.session_state.topic_step = 1
            from investigap.file_search import read_config
            api_key, _ = read_config()
            if api_key:
                _launch(case['id'])
            else:
                st.success(f"Estudio registrado: {case['id']}")
                st.info('El estudio quedó registrado. La generación automática estará disponible cuando el servicio de IA se configure en el servidor. '
                        'No es necesario introducir claves ni seleccionar modelos desde la interfaz.')
        if st.button('← Volver al título'):
            st.session_state.topic_step = 2
            st.rerun()
