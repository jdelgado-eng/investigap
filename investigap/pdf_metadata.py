"""Extracción local y conservadora de metadatos bibliográficos desde PDFs.

Se priorizan metadatos PDF y líneas de portada con posición tipográfica. La
extracción es provisional: nunca se inventan autores, año, DOI ni revista.
"""
from __future__ import annotations
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re

from pypdf import PdfReader
from investigap.config import MAX_PDF_BYTES

DOI_RE = re.compile(r"(?i)\b10\.\d{4,9}/[^\s<>\[\]{}\"']+")
ISSN_RE = re.compile(
    r"(?i)\b(?P<label>e[\s\-]?issn|p[\s\-]?issn|issn(?:[\s\-]*(?:online|electronic|print))?)\b"
    r"\s*[:#]?\s*(?P<value>\d{4}[\s\-]?\d{3}[0-9Xx])"
)
YEAR_RE = re.compile(r"\b(?:19[89]\d|20[0-3]\d)\b")
AUTHOR_STOP_RE = re.compile(
    r"(?i)\b(?:abstract|resumen|keywords|key words|palabras clave|introduction|introducci[oó]n|"
    r"affiliation|faculty|department|university|universidad|doi|issn|published|received|accepted|"
    r"correspondence|corresponding author|email|e-mail|orcid|copyright|open access)\b"
)


# Palabras típicas del nombre de una revista, congreso o editorial. Se usan para NO confundir
# la cabecera de la revista con la lista de autores (error observado en la v3).
JOURNAL_WORD_RE = re.compile(
    r"(?i)\b(?:journal|review|reviews|transactions|letters|proceedings|conference|symposium|magazine|bulletin|"
    r"annals|archives|revista|sciences|science|access|systems|informatics|research|studies|technology|"
    r"engineering|computing|computer|computers|intelligence|information|data|learning|education|medicine|mathematics|applied|international|mdpi|elsevier|springer|wiley|ieee|acm|"
    r"frontiers|scielo)\b|taylor\s*&\s*francis"
)
# Apellidos reales como Taylor, Sage o Nature-like se evitan a propósito: solo editoriales inequívocas.
PUBLISHER_AUTHOR_RE = re.compile(r"(?i)\b(?:mdpi|elsevier|springer|wiley|ieee|acm|frontiers|plos|publisher|editorial)\b|taylor\s*&\s*francis")


def looks_like_journal(value: str) -> bool:
    """¿La línea parece el nombre de una revista y no una lista de personas?"""
    text = _clean(value, 200)
    return bool(text) and len(JOURNAL_WORD_RE.findall(text)) >= 1 and not re.search(r"@|\d{4,}", text.replace("ISSN", ""))


def _clean(value: object, limit: int = 350) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\x00", " ")).strip()[:limit]


def _valid_title(s: str) -> bool:
    lowered = s.casefold().strip()
    return len(s) > 12 and lowered not in {"untitled", "document", "microsoft word"} and not any(
        marker in lowered for marker in ("https://", "doi.org/", "adobe", "scanned document")
    )


def _visible_layout(data: bytes):
    """Devuelve líneas de la primera página con posición y tamaño de fuente.

    Se agrupan posteriormente las líneas que comparten una misma línea base,
    porque algunos PDFs almacenan cada autor como un bloque de texto separado.
    """
    try:
        import fitz
        with fitz.open(stream=data, filetype="pdf") as doc:
            lines, raw = [], []
            for index in range(min(2, len(doc))):
                page = doc[index]
                raw.append(page.get_text(sort=True))
                if index:
                    continue
                blocks = page.get_text("dict", sort=True).get("blocks", [])
                for block in blocks:
                    for line in block.get("lines", []):
                        spans = line.get("spans", [])
                        text = _clean(" ".join(s.get("text", "") for s in spans), 500)
                        if text:
                            bbox = line.get("bbox", [0, 0, 0, 0])
                            lines.append({
                                "text": text,
                                "size": max(float(s.get("size", 0)) for s in spans),
                                "y": float(bbox[1]),
                                "x": float(bbox[0]),
                                "page_height": float(page.rect.height),
                            })
            lines.sort(key=lambda item: (round(item["y"], 1), item["x"]))
            return lines, "\n".join(raw)
    except Exception:
        return [], ""


def _layout_title(lines: list[dict]) -> tuple[str, int | None, int | None]:
    """Detecta títulos multilínea y devuelve también su rango de líneas.

    El rango completo evita confundir la segunda o tercera línea de un título
    extenso con el nombre de un autor.
    """
    candidates = [
        (i, line) for i, line in enumerate(lines)
        if 25 <= len(line["text"]) <= 230
        and line["y"] < line["page_height"] * 0.68
        and line["size"] >= 11
        and not AUTHOR_STOP_RE.search(line["text"])
        and not re.search(r"(?i)\b(?:doi|issn|vol(?:ume)?\.?|www\.)\b|@|https?://", line["text"])
    ]
    if not candidates:
        return "", None, None

    # Los títulos suelen ser el bloque tipográfico de mayor tamaño de la portada.
    top_size = max(line["size"] for _, line in candidates)
    strongest = [(i, line) for i, line in candidates if line["size"] >= top_size * 0.90]
    start_idx, first = strongest[0]
    title_parts = [first["text"]]
    end_idx = start_idx
    max_gap = max(28.0, top_size * 1.75)

    previous_y = first["y"]
    for idx, line in strongest[1:]:
        if idx <= end_idx:
            continue
        # Ignorar bloques pequeños de metadatos que pueden intercalarse entre
        # renglones del título (por ejemplo, DOI o copyright en otra columna).
        if 0 <= line["y"] - previous_y <= max_gap:
            title_parts.append(line["text"])
            end_idx = idx
            previous_y = line["y"]
            continue
        break

    title = _clean(" ".join(title_parts), 300)
    return title, start_idx, end_idx


def _group_baselines(lines: list[dict]) -> list[dict]:
    grouped: list[dict] = []
    for line in lines:
        if grouped and abs(line["y"] - grouped[-1]["y"]) <= 2.2:
            grouped[-1]["text"] = _clean(grouped[-1]["text"] + " " + line["text"], 900)
            grouped[-1]["size"] = max(grouped[-1]["size"], line["size"])
            grouped[-1]["x_min"] = min(grouped[-1]["x_min"], line["x"])
        else:
            grouped.append({"text": line["text"], "y": line["y"], "size": line["size"], "x_min": line["x"]})
    return grouped


def _normalise_author_line(value: str) -> str:
    text = value.replace("\u00a0", " ").replace("\u200b", " ")
    text = re.sub(r"[\ue000-\uf8ff]", " ", text)
    # Los números aislados junto a los nombres suelen ser llamadas a afiliaciones.
    text = re.sub(r"(?<=\D)\s+\d+(?:\s*,\s*\d+)*\s*(?=[,*†‡]|$)", " ", text)
    text = re.sub(r"\s*[*†‡]+\s*", " ", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:.")
    return text


def _split_authors(value: str) -> str:
    text = _normalise_author_line(value)
    # Quitar restos de llamadas numéricas de afiliación que no quedaron al final.
    text = re.sub(r"\b\d+(?:\s*,\s*\d+)*\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:.")
    if not text:
        return ""

    pieces = re.split(r"\s*(?:;|,|\band\b|\by\b|\s&\s)\s*", text, flags=re.I)
    authors = []
    for piece in pieces:
        name = _clean(piece, 100).strip(" ,;:.*†‡")
        if not (5 <= len(name) <= 90):
            continue
        words = name.split()
        if not 2 <= len(words) <= 7:
            continue
        if AUTHOR_STOP_RE.search(name) or re.search(r"@|https?://|\d{3,}", name):
            continue
        if JOURNAL_WORD_RE.search(name):  # «Applied Sciences», «Journal of …» no son personas
            continue
        if name.casefold() not in {x.casefold() for x in authors}:
            authors.append(name)
    if authors:
        return _clean("; ".join(authors), 350)

    # Un solo autor puede aparecer sin separadores.
    candidate = _clean(text, 100)
    if 2 <= len(candidate.split()) <= 7 and not AUTHOR_STOP_RE.search(candidate) and not JOURNAL_WORD_RE.search(candidate):
        return candidate
    return ""


def _authors_from_text(lines: list[dict], title_start: int | None, title_end: int | None,
                        text: str, title: str = "") -> str:
    # 1) Declaración explícita de autores, frecuente en preprints y repositorios.
    for match in re.finditer(r"(?im)^\s*(?:authors?|autores?)\s*[:—-]\s*(.{5,350})$", text):
        candidate = _split_authors(match.group(1))
        if candidate and not AUTHOR_STOP_RE.search(match.group(1)):
            return candidate

    # Si el título proviene de metadatos, localizar su última línea visible.
    if title_end is None and lines and title:
        title_tokens = [x.casefold() for x in re.findall(r"[\w-]{4,}", title)[:5]]
        if title_tokens:
            for i, line in enumerate(lines):
                sample = line["text"].casefold()
                if sum(token in sample for token in title_tokens) >= min(2, len(title_tokens)):
                    title_start = i
                    title_end = i
                    # Extender sobre líneas de título contiguas con tamaño parecido.
                    base_size = line["size"]
                    for j in range(i + 1, min(len(lines), i + 7)):
                        if lines[j]["size"] >= base_size * 0.78 and lines[j]["y"] - lines[j - 1]["y"] < max(35, base_size * 1.8):
                            title_end = j
                        else:
                            break
                    break

    grouped = _group_baselines(lines)
    start_y = None
    if title_end is not None and 0 <= title_end < len(lines):
        start_y = lines[title_end]["y"]
    elif title_start is not None and 0 <= title_start < len(lines):
        start_y = lines[title_start]["y"]

    candidates = []
    if grouped:
        for line in grouped:
            if start_y is not None and line["y"] <= start_y + 2:
                continue
            if start_y is not None and line["y"] - start_y > 190:
                break
            sample = line["text"].strip(" ,;")
            if AUTHOR_STOP_RE.search(sample):
                break
            if re.search(r"@|https?://|\bwww\.", sample):
                continue
            if len(sample) < 7 or len(sample.split()) > 35:
                continue
            # Los autores suelen estar en un tamaño de fuente próximo al cuerpo de portada,
            # no en el texto diminuto de afiliaciones o metadatos editoriales.
            if line["size"] < 8.5:
                continue
            authors = _split_authors(sample)
            if authors:
                # Algunos artículos continúan la lista en el renglón siguiente
                # cuando el primero termina en "and" / "y".
                if re.search(r"(?i)(?:\band|\by|&)\s*$", sample):
                    next_lines = [x for x in grouped if 0 < x["y"] - line["y"] <= 28]
                    if next_lines:
                        next_sample = next_lines[0]["text"].strip(" ,;")
                        if not AUTHOR_STOP_RE.search(next_sample) and not re.search(r"@|https?://|\bwww\.", next_sample):
                            authors = _split_authors(sample + " " + next_sample)
                candidates.append((line["y"], authors))
                # La primera línea plausible después del título suele contener todos los autores.
                if len(authors.split("; ")) >= 2:
                    break
        if candidates:
            # Preferir la primera línea plausible, sin unir afiliaciones de líneas posteriores.
            return candidates[0][1]

    # 2) Fallback sin layout: busca líneas plausibles entre el título y el abstract.
    plain_lines = [_clean(x, 500) for x in text.splitlines()[:70]]
    title_seen = False
    for line in plain_lines:
        if title and any(token.casefold() in line.casefold() for token in re.findall(r"[\w-]{5,}", title)[:3]):
            title_seen = True
            continue
        if not title_seen and AUTHOR_STOP_RE.search(line):
            continue
        if AUTHOR_STOP_RE.search(line):
            break
        if len(line) >= 7 and len(line.split()) <= 30 and not re.search(r"@|https?://|\bwww\.", line):
            candidate = _split_authors(line)
            if candidate:
                return candidate
    return ""


def _issn_fields(text: str) -> tuple[str, str]:
    issn = eissn = ""
    for match in ISSN_RE.finditer(text[:22000]):
        label = re.sub(r"[\s\-]", "", match.group("label")).casefold()
        raw = re.sub(r"\s", "", match.group("value")).upper().replace("-", "")
        code = raw[:4] + "-" + raw[4:]
        if label.startswith("eissn") or label.endswith(("online", "electronic")):
            if not eissn:
                eissn = code
        elif not issn:
            issn = code
    return issn, eissn


def _journal_from_text(text: str) -> str:
    first_lines = text.splitlines()[:28]
    for line in first_lines:
        clean = _clean(line, 180)
        match = re.match(r"(?i)^(?:journal|revista|source|publicaci[oó]n)\s*[:：]\s*(.{7,150})$", clean)
        if match and "doi" not in clean.casefold():
            return _clean(match.group(1), 150)
        if (re.match(r"(?i)^(?:the )?(?:international )?(?:journal of |revista (?:de |del ))", clean)
                and len(clean) <= 140 and not re.search(r"(?i)\b(?:doi|ISSN|https?://|abstract)\b", clean)):
            return clean
    return ""


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9áéíóúñü]{3,}", str(text or "").casefold())}


def _overlap(a: str, b: str) -> float:
    """Fracción de palabras compartidas respecto de la lista más corta (0–1)."""
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / max(1, min(len(ta), len(tb)))


def _is_duplicate(a: str, b: str) -> bool:
    """¿Dos campos son en el fondo el mismo texto? (p. ej. el título copiado en «revista»)."""
    na, nb = citations_norm(a), citations_norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(short) < 0.6 * len(long_):
        return False   # una revista legítima cuyo nombre aparece DENTRO del título no es un duplicado
    return short in long_ or _overlap(a, b) >= 0.9


def pick_title(metadata_title: str, visual_title: str, page_text: str) -> tuple[str, str]:
    """Elige el título y su origen. El campo Title incrustado en el PDF a menudo es basura
    (nombre de archivo, «Elsevier Editorial System»...), así que solo se confía en él si
    coincide con lo que realmente se ve en la portada."""
    meta_ok = _valid_title(metadata_title)
    if meta_ok and visual_title:
        if _overlap(metadata_title, visual_title) >= 0.5:
            return metadata_title, "Metadato PDF"
        return visual_title, "Portada PDF (provisional)"
    if meta_ok:
        if _overlap(metadata_title, page_text[:6000]) >= 0.6:
            return metadata_title, "Metadato PDF"
        return metadata_title, "Metadato PDF (sin confirmar en la portada)"
    if visual_title:
        return visual_title, "Portada PDF (provisional)"
    return "", "Nombre de archivo (provisional)"


def resolve_fields(fields: dict) -> dict:
    """Coherencia entre campos: ningún campo puede repetir el título, ni «autores» ser la revista."""
    out = dict(fields)
    title = out.get("title", "")
    for key in ("journal", "authors"):
        if out.get(key) and title and _is_duplicate(out[key], title):
            out[key] = ""
    if out.get("authors") and out.get("journal") and _is_duplicate(out["authors"], out["journal"]):
        out["authors"] = ""
    return out


def _journal_from_layout(lines: list[dict], title: str = "") -> str:
    """Revista a partir de la cabecera (12 % superior) o el pie (10 % inferior) de la portada."""
    if not lines:
        return ""
    height = lines[0]["page_height"]
    largest = max(x["size"] for x in lines)
    zones = [x for x in lines if x["y"] < height * 0.12 or x["y"] > height * 0.90]
    for line in zones:
        # Una cabecera de revista se imprime en fuente pequeña; el título es el bloque grande.
        if line["size"] > 12 or line["size"] > largest * 0.85:
            continue
        text = _clean(line["text"], 160)
        if title and (_is_duplicate(text, title) or _overlap(text, title) >= 0.6):
            continue
        text = re.sub(r"(?i)^(?:journal|revista|source)\s*[:：]\s*", "", text)
        if (8 <= len(text) <= 120 and len(text.split()) <= 14 and looks_like_journal(text)
                and not re.search(r"(?i)\b(?:doi|https?://|www\.|received|accepted|published|copyright|©|vol\.|volume|issue)\b", text)):
            return re.sub(r"\s*[|·•]\s*.*$", "", text).strip(" ,;.")
    return ""


def _year_from_text(text: str) -> str:
    # Priorizar el año editorial de portada/copyright; evitar años citados dentro
    # del resumen (por ejemplo, "published articles between 2019 and 2025").
    patterns = [
        r"©[^\n]{0,55}?(20[0-3]\d)",
        r"\(\s*(20[0-3]\d)\s*\)\s*\d+\s*:",
        r"(?i)\bpublished(?:\s+online)?(?:\s+on)?\s*(?:\d{1,2}\s+)?(?:[A-Za-z]+\s+)?(20[0-3]\d)\b",
        r"(?i)\b(?:publication\s+date|publicado|fecha\s+de\s+publicaci[oó]n)\b[^\n]{0,40}?\b(20[0-3]\d)\b",
        r"(?i)\bvolume\s+\d+[^\n]{0,50}?\b(20[0-3]\d)\b",
        r"\((20[0-3]\d)\)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text[:9000])
        if match:
            return match.group(1)
    return ""


def extract_pdf_metadata(data: bytes, filename: str) -> dict:
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("El PDF supera el límite permitido de 40 MB")
    if not data.lstrip()[:1024].startswith(b"%PDF-"):
        raise ValueError("El archivo no tiene la cabecera de un PDF válido")
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise ValueError("El PDF está cifrado; usa una versión sin contraseña")
        if not len(reader.pages):
            raise ValueError("El PDF no contiene páginas")
        metadata = reader.metadata
        pypdf_text = "\n".join((page.extract_text() or "")[:14000] for page in list(reader.pages)[:2])
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("No se pudo leer este PDF. Comprueba que no esté dañado") from exc

    lines, visual_text = _visible_layout(data)
    text = "\n".join(part for part in (visual_text, pypdf_text) if part)
    metadata_title = _clean(getattr(metadata, "title", ""))
    visual_title, title_start, title_end = _layout_title(lines)
    title, title_origin = pick_title(metadata_title, visual_title, text)
    metadata_authors = _clean(getattr(metadata, "author", ""))
    layout_authors = _authors_from_text(lines, title_start, title_end, text, title)
    invalid_metadata_authors = metadata_authors.casefold() in {
        "", "unknown", "anonymous", "microsoft word", "admin", "research article"
    } or bool(PUBLISHER_AUTHOR_RE.search(metadata_authors)) or (
        bool(metadata_authors) and looks_like_journal(metadata_authors) and ";" not in metadata_authors)
    metadata_author_count = len(re.split(r"\s*(?:;|,|\band\b|&)\s*", metadata_authors, flags=re.I)) if metadata_authors else 0
    layout_author_count = len(layout_authors.split("; ")) if layout_authors else 0
    # Si el campo Author del PDF está truncado, priorizar la lista completa de la portada.
    authors = layout_authors if layout_authors and (invalid_metadata_authors or layout_author_count > metadata_author_count) else metadata_authors

    doi_match = DOI_RE.search(text) or DOI_RE.search(_clean(metadata))
    doi = doi_match.group(0).rstrip(".,;:)]}") if doi_match else ""
    issn, eissn = _issn_fields(text)
    year = _year_from_text(text)
    journal = _journal_from_text(text) or _journal_from_layout(lines, title)
    # Si «autores» coincide con la revista (o es una editorial), es un error: se descarta.
    if authors and (looks_like_journal(authors) and ";" not in authors and len(authors.split()) > 3):
        authors = layout_authors if layout_authors and not looks_like_journal(layout_authors) else ""
    checked = resolve_fields({"title": title, "authors": authors, "journal": journal})
    authors, journal = checked["authors"], checked["journal"]
    digest = sha256(data).hexdigest()
    auto = {"title": title or "", "authors": authors, "year": year, "journal": journal,
            "doi": doi, "issn": issn, "eissn": eissn}
    return {
        "id": digest[:20], "filename": Path(filename).name[:200],
        "title": title or Path(filename).stem.replace("_", " ")[:300],
        "title_origin": title_origin, "authors": authors, "doi": doi,
        "year": year, "issn": issn, "eissn": eissn, "journal": journal,
        "metadata_origin": "PDF local (no verificado)", "doi_verified": False,
        "pages": len(reader.pages), "size_bytes": len(data), "sha256": digest,
        "status": "Metadatos locales; verificación bibliográfica pendiente",
        # Texto de portada (≤3500 car.): permite auditar la extracción (PEM) aunque el PDF se borre.
        "cover_text": re.sub(r"[ \t]+", " ", text)[:3500],
        # Instantánea de la extracción AUTOMÁTICA (antes de correcciones manuales): base de la PEM.
        "auto_extracted": auto,
    }


def citations_norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def first_page_text(paper: dict) -> str:
    """Texto de portada para auditar: el guardado al registrar o, si no, el del PDF local."""
    if paper.get("cover_text"):
        return paper["cover_text"]
    path = paper.get("path")
    if path and Path(path).is_file():
        try:
            reader = PdfReader(path, strict=False)
            return (reader.pages[0].extract_text() or "")[:3500]
        except Exception:
            return ""
    return ""


def metadata_warnings(paper: dict) -> list[str]:
    """Señales de que los metadatos pueden requerir revisión antes de analizar."""
    out = []
    if not paper.get("authors"):
        out.append("no se detectaron autores")
    elif looks_like_journal(paper["authors"]) and ";" not in paper["authors"]:
        out.append("los «autores» parecen el nombre de una revista o editorial")
    if not paper.get("year"):
        out.append("no se detectó el año")
    if not paper.get("title") or paper.get("title_origin") == "Nombre de archivo (provisional)":
        out.append("el título proviene del nombre del archivo")
    elif str(paper.get("title_origin", "")).endswith("(sin confirmar en la portada)"):
        out.append("el título incrustado en el PDF no se pudo confirmar en la portada")
    if not paper.get("doi"):
        out.append("sin DOI (no se puede contrastar con Crossref)")
    if paper.get("doi_mismatch"):
        out.append("el DOI del PDF no coincide con el título (puede ser el de una referencia citada)")
    return out
