"""Persistencia SQLite para evitar estados de demostración y escrituras JSON parciales."""
from __future__ import annotations
import json
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import re
import unicodedata
from investigap.config import DATA_DIR, PDF_DIR, DB_PATH


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
              email TEXT PRIMARY KEY, name TEXT NOT NULL,
              password_hash TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS papers (
              id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cases (
              id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews (
              id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
              reviewer TEXT NOT NULL, phase TEXT NOT NULL,
              payload TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS password_resets (
              email TEXT PRIMARY KEY, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL,
              attempts INTEGER NOT NULL DEFAULT 0, last_sent TEXT NOT NULL,
              sent_log TEXT NOT NULL DEFAULT '[]');
            CREATE TABLE IF NOT EXISTS signups (
              email TEXT PRIMARY KEY, name TEXT NOT NULL, password_hash TEXT NOT NULL,
              code_hash TEXT NOT NULL, expires_at TEXT NOT NULL,
              attempts INTEGER NOT NULL DEFAULT 0, last_sent TEXT NOT NULL,
              sent_log TEXT NOT NULL DEFAULT '[]');
            CREATE TABLE IF NOT EXISTS sessions (
              token_hash TEXT PRIMARY KEY,
              email TEXT NOT NULL,
              name TEXT NOT NULL,
              created_at TEXT NOT NULL,
              expires_at TEXT NOT NULL);
        """)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _visible(item: dict, owner: str | None) -> bool:
    """Un usuario ve lo suyo y lo heredado sin propietario (datos anteriores a la revisión 4)."""
    if owner is None:
        return True
    return item.get("owner") in (owner, None, "")


def owner_paper_id(owner: str, sha: str) -> str:
    """Cada usuario tiene su propio registro (y su propia copia temporal) de un mismo PDF."""
    return sha256(f"{owner.strip().lower()}:{sha}".encode()).hexdigest()[:20]


def save_paper(paper: dict, data: bytes | None = None, owner: str | None = None) -> dict:
    """El mismo PDF (SHA) se registra una vez por usuario; byte a disco solo si hay nueva carga."""
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    paper = dict(paper)
    if owner and not paper.get("owner"):
        paper["owner"] = owner.strip().lower()
        paper["id"] = owner_paper_id(owner, paper.get("sha256") or paper["id"])
    paper.setdefault("uploaded_at", _now())
    if data is not None:
        target = PDF_DIR / (paper["id"] + ".pdf")
        if not target.exists():
            target.write_bytes(data)
        paper["path"] = str(target)
    with db() as conn:
        old = conn.execute("SELECT payload FROM papers WHERE id=?", (paper["id"],)).fetchone()
        if old:
            existing = json.loads(old["payload"])
            # No sobrescribir una revisión bibliográfica manual al cargar de nuevo un PDF idéntico.
            if data is not None and existing.get('title_origin') == 'Revisión manual':
                paper = {**paper, **existing}
            else:
                paper = {**existing, **paper}
        conn.execute("INSERT OR REPLACE INTO papers VALUES (?, ?)", (paper["id"], json.dumps(paper, ensure_ascii=False)))
    return paper


def list_papers(owner: str | None = None) -> list[dict]:
    with db() as conn:
        items = [json.loads(x["payload"]) for x in conn.execute("SELECT payload FROM papers ORDER BY rowid DESC")]
    return [p for p in items if _visible(p, owner)]


def delete_paper(pid: str) -> None:
    """Elimina el registro y el PDF local (retención temporal)."""
    paper = get_paper(pid)
    if paper and paper.get("path"):
        try:
            Path(paper["path"]).unlink(missing_ok=True)
        except OSError:
            pass
    with db() as conn:
        conn.execute("DELETE FROM papers WHERE id=?", (pid,))


def get_paper(pid: str) -> dict | None:
    with db() as conn:
        row = conn.execute("SELECT payload FROM papers WHERE id=?", (pid,)).fetchone()
    return json.loads(row["payload"]) if row else None


def create_case(ctx: dict, paper_ids: list[str], owner: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    # Nombre identificable por tema, manteniendo sello de fecha/hora y sufijo único.
    title = (ctx.get('titulo') or ctx.get('area') or 'estudio').strip()
    normalized = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore').decode('ascii')
    slug = re.sub(r'[^A-Za-z0-9]+', '-', normalized).strip('-').upper()[:22].strip('-') or 'ESTUDIO'
    case_id = f"EA-{now.strftime('%Y%m%d-%H%M%S')}-{slug}-{uuid4().hex[:4].upper()}"
    case = {
        "id": case_id, "owner": (owner or "").strip().lower() or None,
        "ctx": ctx, "paper_ids": list(paper_ids), "store": None,
        "indexed_ids": [], "status": "pendiente", "stage": "creación",
        "estado_arte": "", "brechas": "", "sections": {}, "matriz": "", "log": [],
        "sources": [], "documents": [],
        "translation_en": None, "error": "", "model": "", "created_at": _now(),
    }
    with db() as conn:
        conn.execute("INSERT INTO cases VALUES (?, ?, ?)", (case["id"], json.dumps(case, ensure_ascii=False), _now()))
    return case


def get_case(case_id: str) -> dict | None:
    with db() as conn:
        row = conn.execute("SELECT payload FROM cases WHERE id=?", (case_id,)).fetchone()
    return json.loads(row["payload"]) if row else None


def list_cases(owner: str | None = None) -> list[dict]:
    with db() as conn:
        items = [json.loads(x["payload"]) for x in conn.execute("SELECT payload FROM cases ORDER BY updated_at DESC")]
    return [c for c in items if _visible(c, owner)]


def patch_case(case_id: str, **fields) -> dict:
    """Actualización transaccional del checkpoint sin destruir etapas ya finalizadas."""
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")  # bloquea escritores: evita actualizaciones perdidas
        row = conn.execute("SELECT payload FROM cases WHERE id=?", (case_id,)).fetchone()
        if not row:
            raise KeyError(f"Caso desconocido: {case_id}")
        case = json.loads(row["payload"])
        case.update(fields)
        conn.execute("UPDATE cases SET payload=?, updated_at=? WHERE id=?",
                     (json.dumps(case, ensure_ascii=False), _now(), case_id))
    return case


def append_log(case_id: str, message: str, keep: int = 60) -> None:
    """Bitácora de progreso visible en la interfaz aunque el trabajo corra en segundo plano."""
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT payload FROM cases WHERE id=?", (case_id,)).fetchone()
        if not row:
            return
        case = json.loads(row["payload"])
        log = list(case.get("log") or [])
        log.append(f"{datetime.now().strftime('%H:%M:%S')} · {message}")
        case["log"] = log[-keep:]
        conn.execute("UPDATE cases SET payload=?, updated_at=? WHERE id=?",
                     (json.dumps(case, ensure_ascii=False), _now(), case_id))


def save_review(case_id: str, reviewer: str, phase: str, counts: dict, kind: str,
                details: dict | None = None) -> str:
    rid = uuid4().hex
    payload = {"kind": kind, "counts": counts}
    if details is not None:
        payload["details"] = details
    with db() as conn:
        conn.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?)",
                     (rid, case_id, reviewer, phase, json.dumps(payload, ensure_ascii=False), _now()))
    return rid


def list_reviews(case_id: str, kind: str | None = None) -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM reviews WHERE case_id=? ORDER BY created_at DESC, rowid DESC", (case_id,)).fetchall()
    result = [{**dict(r), **json.loads(r["payload"])} for r in rows]
    return [r for r in result if r["kind"] == kind] if kind else result


def migrate_legacy_cases():
    """Importación no destructiva de casos antiguos almacenados en data/cases.json."""
    path = DATA_DIR / "cases.json"
    if not path.exists():
        return
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    with db() as conn:
        for x in items:
            old = x.get("row", {})
            res = x.get("result", {})
            case_id = old.get("ID Caso")
            if not case_id or not isinstance(res, dict):
                continue
            case = {
                "id": case_id, "ctx": {"titulo": res.get("titulo", old.get("Título", ""))},
                "paper_ids": [], "store": res.get("store"), "indexed_ids": [],
                "status": "completo" if res.get("estado_arte") and res.get("brechas") else "parcial",
                "stage": "migrado", "estado_arte": res.get("estado_arte", ""),
                "brechas": res.get("brechas", ""), "sources": res.get("fuentes", []),
                "documents": [], "translation_en": None, "error": "",
                "model": res.get("modelo", ""), "created_at": _now(), "legacy": True,
            }
            conn.execute("INSERT OR IGNORE INTO cases VALUES (?,?,?)",
                         (case_id, json.dumps(case, ensure_ascii=False), _now()))


def migrate_legacy_pdfs():
    """Importa archivos históricos por hash una sola vez, sin inventar cuartil/ISSN."""
    if not PDF_DIR.exists():
        return
    with db() as conn:
        existing = {r["id"] for r in conn.execute("SELECT id FROM papers")}
    from investigap.pdf_metadata import extract_pdf_metadata
    for path in PDF_DIR.glob("*.pdf"):
        try:
            data = path.read_bytes()
            metadata = extract_pdf_metadata(data, path.name)
            if metadata["id"] not in existing:
                save_paper(metadata, data)
                existing.add(metadata["id"])
        except (ValueError, OSError):
            # Un archivo viejo dañado no debe impedir iniciar sesión.
            continue
