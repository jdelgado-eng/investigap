"""Citas y referencias APA 7 generadas por CÓDIGO a partir de los metadatos del corpus.

El modelo no escribe la bibliografía: recibe la forma exacta de cada cita en texto y las
referencias se componen aquí. Así no pueden aparecer referencias inventadas y la
cobertura de fuentes (TCF) se puede comprobar de manera determinista.
"""
from __future__ import annotations
import re
import unicodedata

_PARTICLES = {"de", "del", "la", "las", "los", "van", "von", "der", "den", "da", "di", "le", "san", "bin", "al"}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", text).casefold().strip()


def split_authors(authors: str) -> list[str]:
    return [a.strip() for a in re.split(r"\s*;\s*", authors or "") if a.strip()]


def surname(name: str) -> str:
    """Apellido de «Nombre Apellido» o «Apellido, Nombre»."""
    name = name.strip()
    if "," in name:
        return name.split(",", 1)[0].strip()
    words = name.split()
    if not words:
        return ""
    i = len(words) - 1
    while i > 0 and words[i - 1].casefold() in _PARTICLES:
        i -= 1
    return " ".join(words[i:])


def _initials(name: str) -> str:
    if "," in name:
        given = name.split(",", 1)[1].split()
    else:
        words = name.split()
        sn = surname(name).split()
        given = words[:len(words) - len(sn)]
    return " ".join(f"{w[0].upper()}." for w in given if w and w[0].isalpha())


def _year(paper: dict) -> str:
    return str(paper.get("year") or "").strip() or "s. f."


def _short_title(paper: dict) -> str:
    title = re.sub(r"\s+", " ", str(paper.get("title") or paper.get("filename") or "Documento sin título")).strip()
    words = title.split()
    return " ".join(words[:5]) + ("…" if len(words) > 5 else "")


def in_text(paper: dict) -> str:
    """Cita narrativa APA 7: (Apellido, 2024) · (A & B, 2024) · (A et al., 2024)."""
    names = [surname(a) for a in split_authors(paper.get("authors", ""))]
    names = [n for n in names if n]
    year = _year(paper)
    if not names:
        return f"(\u201c{_short_title(paper)}\u201d, {year})"
    if len(names) == 1:
        return f"({names[0]}, {year})"
    if len(names) == 2:
        return f"({names[0]} & {names[1]}, {year})"
    return f"({names[0]} et al., {year})"


def reference(paper: dict) -> str:
    """Referencia APA 7 (con *cursiva* para el título de la revista)."""
    authors = split_authors(paper.get("authors", ""))
    formatted = []
    for a in authors[:20]:
        sn, ini = surname(a), _initials(a)
        formatted.append(f"{sn}, {ini}".strip().rstrip(","))
    if not formatted:
        head = ""
    elif len(formatted) == 1:
        head = formatted[0]
    else:
        head = ", ".join(formatted[:-1]) + ", & " + formatted[-1]
    title = (paper.get("title") or paper.get("filename") or "Título no identificado").strip().rstrip(".")
    parts = []
    parts.append(f"{head} ({_year(paper)}). {title}." if head else f"{title}. ({_year(paper)}).")
    if paper.get("journal"):
        parts.append(f"*{paper['journal'].strip().rstrip('.')}*.")
    if paper.get("doi"):
        parts.append(f"https://doi.org/{paper['doi']}")
    return " ".join(parts)


def sorted_references(papers: list[dict]) -> list[str]:
    """Orden alfabético por apellido del primer autor (APA 7)."""
    def key(p):
        first = split_authors(p.get("authors", ""))
        return norm(surname(first[0]) if first else (p.get("title") or ""))
    return [reference(p) for p in sorted(papers, key=key)]


def is_cited(paper: dict, text: str) -> bool:
    """¿El texto cita al artículo? Apellido del primer autor + año cerca, o título entre comillas."""
    body = norm(text)
    year = str(paper.get("year") or "").strip()
    authors = split_authors(paper.get("authors", ""))
    if authors:
        sn = norm(surname(authors[0]))
        if sn:
            pattern = rf"\b{re.escape(sn)}\b[^\n]{{0,60}}?{re.escape(year)}" if year else rf"\b{re.escape(sn)}\b"
            if re.search(pattern, body):
                return True
        return False
    short = norm(_short_title(paper).rstrip("…"))
    return bool(short) and short in body


def inventory(papers: list[dict]) -> str:
    rows = []
    for i, p in enumerate(papers, 1):
        rows.append(
            f"[{i}] Cita en texto: {in_text(p)} | Archivo: {p.get('filename') or 'No identificado'} | "
            f"Título: {p.get('title') or 'No identificado'} | Autores: {p.get('authors') or 'No detectados'} | "
            f"Año: {p.get('year') or 'No identificado'} | Revista: {p.get('journal') or 'No identificada'} | "
            f"DOI: {p.get('doi') or 'No identificado'}")
    return "\n".join(rows)
