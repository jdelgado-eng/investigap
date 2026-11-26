"""Métricas técnicas del modelo, calculadas automáticamente con LLM-as-a-Judge (sin calificar a mano)."""
import altair as alt
import pandas as pd
import streamlit as st
from investigap import jobs
from investigap.metrics import MODEL_INPUTS, model_metrics
from investigap.report import report_ready
from investigap.storage import get_case, list_cases, list_reviews, save_review
from investigap.ui.common import cases_selector, current_user, header, make_gateway

DEFINITIONS = {
    'precision_metadatos': (
        'Precisión de extracción de metadatos (PEM)', r'PEM=\frac{M_{correctos}}{M_{totales}}\times100\%',
        'M_correctos = campos de metadatos extraídos correctamente. M_totales = campos esperados (los que sí constan en la portada del PDF).',
        '↑ Mayor valor: la plataforma identifica mejor título, autores, año, revista, DOI e ISSN.'),
    'cobertura_fuentes': (
        'Tasa de cobertura de fuentes (TCF)', r'TCF=\frac{A_{citados}}{A_{subidos}}\times100\%',
        'A_citados = artículos cargados que el cuerpo del reporte efectivamente cita. A_subidos = artículos cargados por el usuario.',
        '↑ Mayor valor: el reporte aprovecha todo el corpus y no ignora artículos.'),
    'grounding': (
        'Grounding / fidelidad al contexto (FC)', r'FC=100-TAF',
        'TAF = tasa de alucinación factual (en %). Es el porcentaje de afirmaciones respaldadas por el corpus.',
        '↑ Mayor valor: más afirmaciones ancladas en los PDF recuperados con File Search.'),
    'alucinacion_factual': (
        'Alucinación factual (TAF)', r'TAF=\frac{AF_h}{AF_t}\times100\%',
        'AF_h = afirmaciones factuales no respaldadas por el corpus. AF_t = afirmaciones factuales verificables evaluadas.',
        '↓ Menor valor: menos afirmaciones sin sustento.'),
    'alucinacion_bibliografica': (
        'Alucinación bibliográfica (TAB)', r'TAB=\frac{CB_h}{CB_t}\times100\%',
        'CB_h = citas con autor, año o artículo incorrecto (o inexistente en el corpus). CB_t = citas evaluadas.',
        '↓ Menor valor: menos referencias erróneas o atribuciones cruzadas.'),
    'alucinacion_razonamiento': (
        'Alucinación de razonamiento (TAR)', r'TAR=\frac{IR_h}{IR_t}\times100\%',
        'IR_h = inferencias, conclusiones o brechas no sustentadas (incluye brechas que el corpus ya resuelve). IR_t = inferencias evaluadas.',
        '↓ Menor valor: menos inferencias injustificadas.'),
    'alucinacion_global': (
        'Índice global de alucinación (IGA)', r'IGA=\frac{TAF+TAB+TAR}{3}',
        'Promedio simple de TAF, TAB y TAR.',
        '↓ Menor valor: menor alucinación global.'),
}
GOOD = ['precision_metadatos', 'cobertura_fuentes', 'grounding']
BAD = ['alucinacion_factual', 'alucinacion_bibliografica', 'alucinacion_razonamiento', 'alucinacion_global']
SHORT = {k: v[0].split('(')[-1].strip(')') for k, v in DEFINITIONS.items()}


def _bar_chart(values: dict, keys: list[str], color: str):
    rows = [{'Métrica': SHORT[k], 'Porcentaje': values[k]} for k in keys if values.get(k) is not None]
    if not rows:
        st.caption('Sin datos calculables todavía.')
        return
    df = pd.DataFrame(rows)
    base = alt.Chart(df).encode(y=alt.Y('Métrica:N', sort=None, title=None),
                                x=alt.X('Porcentaje:Q', scale=alt.Scale(domain=[0, 100]), title='%'))
    bars = base.mark_bar(color=color, cornerRadiusEnd=4)
    labels = base.mark_text(align='left', dx=4, color='#f5f5fa').encode(text=alt.Text('Porcentaje:Q', format='.1f'))
    st.altair_chart((bars + labels).properties(height=40 * len(rows) + 30), use_container_width=True)


@st.fragment(run_every=3)
def _audit_progress(case_id: str):
    case = get_case(case_id)
    if jobs.is_running(case_id):
        st.info('⏳ Auditando el reporte contra el corpus (LLM-as-a-Judge)... puedes seguir usando la app.')
        for line in (case.get('log') or [])[-4:]:
            st.caption(line)
    else:
        st.rerun()


def _all_cases_table() -> pd.DataFrame:
    rows = []
    for case in list_cases(current_user()):
        reviews = list_reviews(case['id'], 'llm_judge')
        if not reviews:
            continue
        values = model_metrics(reviews[0]['counts'])
        rows.append({'Caso': case['id'], 'Investigación': (case.get('ctx') or {}).get('titulo', ''),
                     **{SHORT[k]: values[k] for k in DEFINITIONS}})
    return pd.DataFrame(rows)


def render():
    header('Dashboard de métricas técnicas', 'Evaluación automática del desempeño técnico del modelo de InvestiGAP.')
    st.info('Las métricas se calculan **automáticamente** al terminar cada reporte: un modelo juez contrasta el reporte con los PDF '
            'del corpus y devuelve conteos que Python convierte en porcentajes.')
    case = cases_selector()
    if not case:
        return
    case_id = case['id']
    judged = list_reviews(case_id, 'llm_judge')
    manual = list_reviews(case_id, 'model')

    if jobs.is_running(case_id):
        _audit_progress(case_id)
    elif not judged:
        if not report_ready(case) or case.get('status') != 'completo':
            st.warning('La auditoría automática se ejecutará cuando el reporte esté completo.')
        else:
            if case.get('audit_error'):
                st.error(f"La auditoría automática no se completó: {case['audit_error']}")
            if case.get('purged') or not case.get('store'):
                st.info('Los PDF de este caso ya no están indexados (retención temporal); no es posible auditarlo contra el corpus.')
            elif st.button('Ejecutar auditoría automática', type='primary'):
                jobs.start_audit(case_id, make_gateway())
                st.rerun()

    source = 'Auditoría automática (LLM-as-a-Judge)'
    options = [s for s, r in ((source, judged), ('Conteos corregidos manualmente', manual)) if r]
    chosen = st.radio('Fuente de los conteos', options, horizontal=True) if len(options) > 1 else (options[0] if options else None)
    review = (judged if chosen == source else manual)[0] if chosen else None
    counts = review['counts'] if review else {}
    values = model_metrics(counts) if review else dict.fromkeys(DEFINITIONS)

    columns = st.columns(4)
    for i, key in enumerate(DEFINITIONS):
        v = values[key]
        columns[i % 4].metric(SHORT[key], f'{v:.2f}%' if v is not None else 'Pendiente', help=DEFINITIONS[key][0])
    st.caption('Un dato pendiente no equivale a 0 %. Los porcentajes salen de conteos de ítems auditados; nunca son valores estimados.')

    if any(v is not None for v in values.values()):
        c1, c2 = st.columns(2)
        with c1:
            st.subheader('Calidad y cobertura')
            st.caption('↑ Cuanto mayor, mejor')
            _bar_chart(values, GOOD, '#4ade80')
        with c2:
            st.subheader('Alucinaciones')
            st.caption('↓ Cuanto menor, mejor')
            _bar_chart(values, BAD, '#f87171')
        if review:
            st.caption(f"Auditoría de {review['reviewer']} · {review['created_at']}"
                       + (f" · modelo juez: {review.get('details', {}).get('modelo_juez')}" if review.get('details') else ''))

    details = (review or {}).get('details') or {}
    if details:
        with st.expander('Ítems auditados (para la revisión humana)'):
            st.caption('Contrastar una muestra con criterio: el juez también puede equivocarse. Conviene medir el acuerdo (p. ej. κ de Cohen) en una submuestra.')
            t1, t2, t3, t4 = st.tabs(['Afirmaciones', 'Citas', 'Inferencias y brechas', 'Metadatos'])
            with t1:
                st.dataframe(pd.DataFrame(details.get('afirmaciones', [])), hide_index=True, use_container_width=True)
            with t2:
                st.dataframe(pd.DataFrame(details.get('citas', [])), hide_index=True, use_container_width=True)
            with t3:
                st.dataframe(pd.DataFrame(details.get('inferencias', [])), hide_index=True, use_container_width=True)
                st.caption(f"Brechas evaluadas: {details.get('brechas_evaluadas', 0)} · no sustentadas: {details.get('brechas_no_sustentadas', 0)}")
            with t4:
                if details.get('metadatos_error'):
                    st.warning(details['metadatos_error'])
                st.dataframe(pd.DataFrame(details.get('metadatos', [])), hide_index=True, use_container_width=True)

    table = _all_cases_table()
    if not table.empty:
        with st.expander(f'Resumen de todos tus casos auditados ({len(table)})'):
            numeric = table.drop(columns=['Caso', 'Investigación'])
            summary = pd.DataFrame({'Media': numeric.mean(), 'Desv. estándar': numeric.std(ddof=1)}).round(2)
            st.dataframe(table, hide_index=True, use_container_width=True)
            st.markdown('**Promedios entre casos**')
            st.dataframe(summary, use_container_width=True)
            st.download_button('Descargar métricas (CSV)', table.to_csv(index=False).encode('utf-8-sig'),
                               file_name='investigap_metricas.csv', mime='text/csv')

    with st.expander('¿Cómo se calcula cada métrica? Fórmulas y significado de los símbolos'):
        st.caption('Todos los resultados están expresados en porcentaje. Las letras representan conteos observados, no valores supuestos.')
        for label, latex, operands, interpretation in DEFINITIONS.values():
            st.markdown(f'**{label}**')
            st.latex(latex)
            st.markdown(f'{operands}  \n*Interpretación:* {interpretation}')
            st.divider()
        st.info('Cuando un denominador no tiene observaciones, el resultado permanece pendiente. IGA necesita las tres tasas de alucinación.')

    with st.expander('Corregir o registrar conteos manualmente (verificación humana)'):
        st.caption('Opcional: úsalo para registrar conteos tras revisar tú mismo el reporte. Quedan como una fuente aparte y no sobrescriben la auditoría automática.')
        with st.form(f'audit_{case_id}'):
            reviewer = st.text_input('Identificación de quien realizó la revisión', value=st.session_state.get('user_name', ''))
            recorded = {}
            c1, c2 = st.columns(2)
            for i, (key, label) in enumerate(MODEL_INPUTS):
                with (c1 if i % 2 == 0 else c2):
                    recorded[key] = st.number_input(label, min_value=0, step=1,
                                                    value=int((manual[0]['counts'] if manual else counts).get(key, 0)),
                                                    key=f'model_{case_id}_{key}')
            submit = st.form_submit_button('Guardar conteos', type='primary')
        if submit:
            try:
                if all(v is None for v in model_metrics(recorded).values()):
                    raise ValueError('Debes examinar al menos un conjunto de observaciones antes de guardar')
                if not reviewer.strip():
                    raise ValueError('Indica quién realizó la revisión')
                save_review(case_id, reviewer.strip(), 'revisión manual', recorded, 'model')
                st.success('Conteos guardados.')
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
