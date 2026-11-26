"""Constructor del documento para casos anteriores a la revisión 4 (campos estado_arte + brechas)."""
from __future__ import annotations
from datetime import datetime


def _format_date(value: str | None) -> str:
    if not value:
        return "No consignada"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(value)[:10]


def _apa_reference(paper: dict) -> str:
    authors = paper.get("authors") or "Autor(es) no identificado(s)"
    year = paper.get("year") or "s. f."
    title = paper.get("title") or paper.get("filename") or "Título no identificado"
    journal = paper.get("journal") or ""
    doi = paper.get("doi") or ""
    parts = [f"{authors}. ({year}). {title}."]
    if journal:
        parts.append(f"*{journal}*.")
    if doi:
        parts.append(f"https://doi.org/{doi}")
    elif paper.get("filename"):
        parts.append(f"Archivo del corpus: {paper['filename']}.")
    return " ".join(parts)


def _ensure_gap_heading(gaps: str, english: bool) -> str:
    content = (gaps or "").strip()
    if not content:
        return ""
    first = next((line.strip() for line in content.splitlines() if line.strip()), "")
    expected = ("## Research gaps and opportunities" if english else
                "## Vacíos de conocimiento y oportunidades de investigación")
    if first.casefold() == expected.casefold():
        return content
    return f"{expected}\n\n{content}"


def build_report_markdown(case: dict, papers: list[dict], *, english: bool = False) -> str:
    """Devuelve el contenido único mostrado en pantalla y exportado a PDF/Word."""
    translation = case.get("translation_en") or {}
    state = translation.get("estado_arte", "") if english else case.get("estado_arte", "")
    gaps = translation.get("brechas", "") if english else case.get("brechas", "")
    if not state and not gaps:
        return ""

    context = case.get("ctx", {})
    title = context.get("titulo") or ("Untitled research" if english else "Investigación sin título")
    investigator = context.get("investigador") or ("Not specified" if english else "No consignado")
    date = _format_date(case.get("created_at"))
    corpus_count = len(papers)

    lines = [
        "# Scientific State of the Art" if english else "# Estado del Arte Científico",
        f"**Research title:** {title}" if english else f"**Título de la investigación:** {title}",
        f"**Researcher:** {investigator}" if english else f"**Investigador:** {investigator}",
        f"**Preparation date:** {date}" if english else f"**Fecha de elaboración:** {date}",
        f"**Documentary corpus:** {corpus_count} document(s)" if english else f"**Corpus documental:** {corpus_count} documento(s)",
        "",
        ("*AI-assisted documentary synthesis. The corpus is limited to the PDFs supplied by the researcher. Bibliographic data, citations and interpretations require human verification.*"
         if english else
         "*Síntesis documental asistida por IA. La revisión está limitada a los PDF proporcionados por el investigador. Los metadatos bibliográficos, las citas y las interpretaciones requieren verificación humana.*"),
        "",
    ]
    gap_block = _ensure_gap_heading(gaps, english)
    if state:
        # Las fichas del Anexo se ubican después de la síntesis y las conclusiones,
        # como material documental complementario del mismo artículo.
        state_lines = state.strip().splitlines()
        ficha_index = next((i for i, line in enumerate(state_lines)
                            if line.strip().lower().startswith(("## fichas bibliográficas", "## bibliographic records"))), None)
        if gap_block and ficha_index is not None:
            lines.extend(["\n".join(state_lines[:ficha_index]).strip(), "", gap_block, "",
                          "\n".join(state_lines[ficha_index:]).strip(), ""])
        else:
            lines.extend([state.strip(), ""])
            if gap_block:
                lines.extend([gap_block, ""])
            elif case.get("status") != "completo":
                lines.extend(["## Research gaps and conclusions pending" if english else
                              "## Vacíos y conclusiones pendientes",
                              "The final synthesis has not yet been generated." if english else
                              "La síntesis final todavía no ha sido generada.", ""])
    else:
        lines.extend(["## Análisis en proceso", "The main body of the review is not yet available."] if english else
                     ["## Análisis en proceso", "El cuerpo principal del Estado del Arte todavía no está disponible."])
        if gap_block:
            lines.extend([gap_block, ""])

    sources = case.get("sources") or []
    if sources:
        lines.append("## Evidence and citation traceability" if english else "## Evidencias y trazabilidad citacional")
        for source in sources:
            label = source.get("fuente") or ("Corpus source" if english else "Fuente del corpus")
            excerpt = source.get("fragmento") or ("No excerpt returned" if english else "No se recuperó un fragmento textual")
            lines.append(f"- **{label}:** {excerpt}")
    else:
        lines.extend(["## Evidence and citation traceability" if english else "## Evidencias y trazabilidad citacional",
                      "No citation annotations were returned by the retrieval service." if english else
                      "El servicio de recuperación no devolvió anotaciones citacionales para esta ejecución."])

    if papers:
        lines.append("## References" if english else "## Referencias bibliográficas")
        lines.append("The following references are preliminary records based on PDF metadata; verify them against the publisher." if english else
                     "Las siguientes referencias son registros preliminares basados en los metadatos de los PDF; deben contrastarse con la publicación original.")
        for paper in papers:
            lines.append(f"- {_apa_reference(paper)}")
    else:
        lines.extend(["## References" if english else "## Referencias bibliográficas",
                      "No documentary inventory is available for this migrated case." if english else
                      "No hay inventario documental disponible para este caso migrado."])
    return "\n".join(lines).strip()
