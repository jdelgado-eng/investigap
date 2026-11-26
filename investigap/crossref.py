"""Consulta bibliográfica OPCIONAL a la API pública de Crossref, sin clave Gemini.

Las correcciones manuales prevalecen; no se sustituyen datos existentes salvo
si se trata de un valor no verificado. Crossref no valida indexación en Scopus.
"""
from __future__ import annotations
import json
from urllib.parse import quote
from urllib.request import Request, urlopen


def fetch_doi_metadata(doi: str, *, timeout: float = 10.0) -> dict:
    doi = (doi or '').strip()
    if not doi.startswith('10.') or '/' not in doi or len(doi) > 200:
        raise ValueError('Registra primero un DOI con formato válido')
    url = 'https://api.crossref.org/works/' + quote(doi, safe='')
    req = Request(url, headers={'User-Agent': 'InvestiGAP-Capstone/2.0 (academic metadata lookup)', 'Accept': 'application/json'})
    try:
        with urlopen(req, timeout=timeout) as response:
            info = json.load(response)['message']
    except Exception as exc:
        raise RuntimeError('Crossref no respondió o el DOI no se encontró; verifica el DOI y la conexión') from exc
    authors = '; '.join(' '.join(filter(None, [a.get('given', ''), a.get('family', '')])).strip()
                        for a in info.get('author', [])[:30])
    issn = eissn = ''
    for item in info.get('issn-type', []):
        if item.get('type') == 'print':
            issn = item.get('value', '')
        if item.get('type') == 'electronic':
            eissn = item.get('value', '')
    # No inferir ISSN impreso/electrónico desde una lista que no declara tipo.
    dates = info.get('published', {}) or info.get('published-online', {}) or info.get('published-print', {})
    parts = dates.get('date-parts', [])
    year = str(parts[0][0]) if parts and parts[0] else ''
    return {
        'title': (info.get('title') or [''])[0], 'authors': authors,
        'year': year, 'journal': (info.get('container-title') or [''])[0],
        'issn': issn, 'eissn': eissn,
        'doi': info.get('DOI') or doi,
    }


def merge_verified(paper: dict, crossref: dict) -> dict:
    out = dict(paper)
    manual = paper.get('title_origin') == 'Revisión manual'
    for key in ('title', 'authors', 'year', 'journal', 'issn', 'eissn'):
        value = crossref.get(key)
        if value and (not manual or not out.get(key)):
            out[key] = value
    out['doi'] = crossref.get('doi') or paper.get('doi', '')
    out['doi_verified'] = True
    out['metadata_origin'] = 'DOI encontrado en Crossref; campos existentes preservados'
    out['status'] = 'DOI consultado en Crossref; revisar metadatos frente al editor'
    return out


def _tokens(text: str) -> set[str]:
    import re
    return {t for t in re.findall(r"[a-z0-9]{4,}", (text or "").casefold())}


def title_similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / max(1, min(len(ta), len(tb)))


def auto_enrich(paper: dict, *, timeout: float = 6.0, fetch=fetch_doi_metadata) -> dict:
    """Contrasta AUTOMÁTICAMENTE con Crossref al registrar un PDF que trae DOI.

    Es la corrección más fiable para autores, revista, año e ISSN: los datos salen del editor,
    no sobre la portada. 
    Salvaguarda:
    - Solo se acepta si el título de Crossref se parece al del PDF; el primer DOI de la
      portada puede ser el de una obra citada y no el del artículo.
    - Falla en silencio (sin red, DOI inexistente): se conservan los datos locales.
    - Nunca pisa una revisión manual.
    """
    paper = dict(paper)
    if not paper.get("doi") or paper.get("doi_verified") or paper.get("title_origin") == "Revisión manual":
        return paper
    try:
        remote = fetch(paper["doi"], timeout=timeout)
    except (ValueError, RuntimeError):
        return paper
    local_title_reliable = paper.get("title_origin") != "Nombre de archivo (provisional)"
    if local_title_reliable and title_similarity(paper.get("title", ""), remote.get("title", "")) < 0.5:
        paper["doi_mismatch"] = True
        return paper
    for key in ("title", "authors", "year", "journal", "issn", "eissn"):
        if remote.get(key):
            paper[key] = remote[key]
    paper["doi"] = remote.get("doi") or paper["doi"]
    paper["doi_verified"] = True
    paper["doi_mismatch"] = False
    paper["metadata_origin"] = "Extracción local contrastada con Crossref"
    paper["status"] = "Contrastado con Crossref; revisar frente al editor"
    # La instantánea automática incluye este paso: la PEM mide la extracción completa del sistema.
    paper["auto_extracted"] = {k: paper.get(k, "") for k in ("title", "authors", "year", "journal", "doi", "issn", "eissn")}
    return paper
