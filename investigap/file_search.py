"""Adaptador aislado para Gemini File Search.

Usa el SDK oficial google-genai. La indexación y la recuperación son
operaciones distintas: un PDF 'guardado localmente' NO implica 'indexado'.

Resiliencia (revisión 4):
- Reintentos con espera exponencial SOLO ante errores transitorios (429/5xx/timeout).
- Cambio real a modelos de respaldo (config.MODEL_FALLBACKS ya no está vacío).
- Tope de tiempo total por operación (GEMINI_CALL_DEADLINE_S): la app falla rápido y
  con un mensaje claro en lugar de quedarse esperando varios minutos.
"""
from __future__ import annotations
import os
import random
import threading
import time
from investigap.config import (MODEL_DEFAULT, MODEL_FALLBACKS, GEMINI_MAX_RETRIES, GEMINI_BACKOFF_BASE,
                               GEMINI_TIMEOUT_MS, GEMINI_CALL_DEADLINE_S, ATTEMPT_TIMEOUT_S, THINKING_LEVEL)


class GatewayError(RuntimeError):
    """Fallo recuperable o diagnóstico del proveedor de IA."""


_RETRYABLE_CODES = {429, 500, 502, 503, 504}
_RETRYABLE_WORDS = ("unavailable", "overloaded", "high demand", "resource_exhausted",
                    "deadline", "timed out", "timeout", "connection", "experiencing")


def is_retryable(exc: Exception) -> bool:
    """Errores transitorios del proveedor (saturación, cuota por minuto, red)."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int) and code in _RETRYABLE_CODES:
        return True
    text = str(exc).lower()
    return any(w in text for w in _RETRYABLE_WORDS)


def is_model_unavailable(exc: Exception) -> bool:
    """El modelo fue retirado, no existe o no admite la herramienta pedida (404 / «no longer available»).

    No tiene sentido reintentar el MISMO modelo: se pasa al siguiente de la lista.
    """
    text = str(exc).lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if "model" not in text:
        return False
    return (code == 404 or "no longer available" in text or "not found" in text
            or "is not supported" in text or "not supported for" in text)


def is_timeout(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "timed out" in text or "timeout" in text


def is_thinking_rejection(exc: Exception) -> bool:
    """El modelo/SDK no admite el parámetro de nivel de razonamiento: se reintenta sin él."""
    if is_timeout(exc) or is_retryable(exc) or is_model_unavailable(exc):
        return False
    text = str(exc).lower()
    return isinstance(exc, (TypeError, ValueError)) or "thinking" in text or "generation_config" in text


def read_config() -> tuple[str | None, str]:
    key = None
    try:
        import streamlit as st
        key = st.secrets.get("GEMINI_API_KEY")
    except Exception:
        pass
    key = key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    # El modelo se define únicamente en config.py; no se expone ni se selecciona en la interfaz.
    return (key.strip() if key else None), MODEL_DEFAULT


def _state(value) -> str:
    """Los enums del SDK pueden representarse como cadenas o atributos .name."""
    if value is None:
        return "DESCONOCIDO"
    return str(getattr(value, "name", value)).split(".")[-1].upper()


class GeminiGateway:
    def __init__(self, api_key: str, model: str = MODEL_DEFAULT, client=None,
                 fallbacks: list[str] | None = None, max_retries: int = GEMINI_MAX_RETRIES,
                 backoff_base: float = GEMINI_BACKOFF_BASE, sleep=time.sleep,
                 deadline_s: float = GEMINI_CALL_DEADLINE_S, attempt_timeout_s: float = ATTEMPT_TIMEOUT_S,
                 thinking_level: str | None = THINKING_LEVEL):
        if not api_key and client is None:
            raise GatewayError("El servicio Gemini no está configurado en el servidor. Define GEMINI_API_KEY en .streamlit/secrets.toml o como variable de entorno.")
        self.model = model
        self.model_used = model
        self.fallbacks = list(MODEL_FALLBACKS if fallbacks is None else fallbacks)
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.deadline_s = deadline_s
        self.attempt_timeout_s = attempt_timeout_s   # lo ajusta cada ronda del trabajo (jobs.py)
        self.thinking_level = thinking_level
        self._thinking_ok = True
        self._sleep = sleep
        if client is None:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
        self.client = client

    # ── Reintentos y respaldos ───────────────────────────────────────────────
    def _with_retry(self, fn, progress=None, model: str | None = None, fallbacks: list[str] | None = None):
        """Ejecuta fn(model) con reintentos exponenciales y cambio a modelos de respaldo.

        fn recibe el nombre del modelo a usar. Solo se reintentan errores transitorios.
        `model` permite usar otro modelo principal (p. ej. el juez) sin tocar self.model.
        """
        primary = model or self.model
        backups = self.fallbacks if fallbacks is None else fallbacks
        # El modelo principal de la pasarela también sirve de respaldo para una llamada con otro modelo (p. ej. el juez).
        order = list(dict.fromkeys([primary, self.model, *backups]))
        started = time.monotonic()
        limit = max(self.deadline_s, self.attempt_timeout_s * 3)
        last_exc, unavailable = None, []
        for current in order:
            skipped = False
            for attempt in range(self.max_retries + 1):
                try:
                    result = fn(current)
                    self.model_used = current
                    return result
                except Exception as exc:
                    if is_model_unavailable(exc):
                        unavailable.append(current)
                        last_exc, skipped = exc, True
                        if progress:
                            progress(f"El modelo {current} no está disponible; probando el siguiente...")
                        break
                    if not is_retryable(exc):
                        raise
                    last_exc = exc
                    if is_timeout(exc):
                        # Repetir una generación que ya agotó 3 min en el mismo modelo rara vez ayuda:
                        # se pasa al siguiente modelo y, si todos fallan, la ronda siguiente del trabajo reintenta.
                        if progress:
                            progress(f"{current} agotó el tiempo de espera; probando otro modelo...")
                        skipped = True
                        break
                    if attempt == self.max_retries:
                        break
                    wait = self.backoff_base * (2 ** attempt) + random.uniform(0, 1)
                    if time.monotonic() - started + wait > limit:
                        break
                    if progress:
                        progress(f"Gemini saturado ({current}); reintento {attempt + 1}/{self.max_retries} en {wait:.0f}s...")
                    self._sleep(wait)
            if time.monotonic() - started > limit:
                break
            if progress and not skipped:
                progress(f"{current} sigue sin responder; probando modelo de respaldo si existe...")
        tried = ", ".join(order)
        if len(unavailable) == len(order):
            raise GatewayError(
                f"Ninguno de los modelos configurados está disponible ({tried}). Google los retiró o tu clave no tiene acceso. "
                "Ejecuta `python diagnostico_gemini.py` y actualiza INVESTIGAP_MODEL, INVESTIGAP_MODEL_FALLBACKS e "
                f"INVESTIGAP_JUDGE_MODEL en .streamlit/secrets.toml. Detalle: {str(last_exc)[:200]}"
            ) from last_exc
        raise GatewayError(
            f"Gemini no respondió a tiempo (modelos probados: {tried}). "
            "El avance está guardado: puedes reanudar el caso en unos minutos y continuará "
            f"desde la sección pendiente. Detalle: {type(last_exc).__name__}: {str(last_exc)[:150]}"
        ) from last_exc

    def _bounded(self, fn, seconds: float | None):
        """Ejecuta fn con un límite de tiempo PROPIO. Si no termina, se abandona (el hilo queda huérfano,
        pero el trabajo sigue): el timeout interno del SDK puede tardar varias veces lo configurado."""
        if not seconds or seconds <= 0:
            return fn()
        box: dict = {}

        def runner():
            try:
                box["value"] = fn()
            except BaseException as exc:  # se relanza en el hilo que espera
                box["error"] = exc

        thread = threading.Thread(target=runner, daemon=True, name="investigap-gemini-call")
        thread.start()
        thread.join(seconds)
        if thread.is_alive():
            raise TimeoutError(f"Request timed out: sin respuesta de Gemini tras {seconds:.0f}s")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    # ── File Search ──────────────────────────────────────────────────────────
    def create_store(self, name: str) -> str:
        store = self._bounded(lambda: self.client.file_search_stores.create(config={"display_name": name}), 90)
        if not getattr(store, "name", None):
            raise GatewayError("Gemini no devolvió el identificador del File Search Store")
        return store.name

    def delete_store(self, store: str) -> None:
        """Borra el store y sus documentos indexados (retención temporal)."""
        self.client.file_search_stores.delete(name=store, config={"force": True})

    def wait_operation(self, op, timeout: float = 240):
        start = time.monotonic()
        while not getattr(op, "done", False):
            if time.monotonic() - start >= timeout:
                raise TimeoutError("La indexación continúa más allá del tiempo de espera; reintenta desde este caso")
            time.sleep(3)
            op = self.client.operations.get(op)
        if getattr(op, "error", None):
            raise GatewayError("El proveedor reportó un error al indexar el PDF")
        return op

    def import_pdf(self, store: str, paper: dict) -> None:
        """Importación oficial con metadatos personalizados, posteriormente consultables."""
        metadata = [
            {"key": "paper_id", "string_value": paper["id"]},
            {"key": "sha256", "string_value": paper["sha256"]},
            {"key": "filename", "string_value": paper["filename"]},
        ]
        if paper.get("doi"):
            metadata.append({"key": "doi", "string_value": paper["doi"]})

        def _upload(_model):
            return self.client.file_search_stores.upload_to_file_search_store(
                file=paper["path"], file_search_store_name=store,
                config={
                    "display_name": paper["filename"],
                    "mime_type": "application/pdf",
                    "custom_metadata": metadata,
                },
            )
        op = self._with_retry(lambda m: self._bounded(lambda: _upload(m), 300))
        self.wait_operation(op)

    def list_documents(self, store: str) -> list[dict]:
        out = []
        for doc in self.client.file_search_stores.documents.list(parent=store):
            metadata = {}
            for item in (getattr(doc, "custom_metadata", None) or []):
                key = getattr(item, "key", None)
                if key:
                    metadata[str(key)] = (getattr(item, "string_value", None)
                                          or getattr(item, "numeric_value", None) or "")
            out.append({
                "name": getattr(doc, "name", ""),
                "filename": getattr(doc, "display_name", None) or metadata.get("filename", ""),
                "state": _state(getattr(doc, "state", None)),
                "size_bytes": getattr(doc, "size_bytes", None),
                "metadata": metadata,
            })
        return out

    def wait_documents(self, store: str, paper_ids: list[str], timeout: float = 180, progress=None):
        deadline = time.monotonic() + timeout
        last_count = -1
        while True:
            docs = self.list_documents(store)
            by_id = {d["metadata"].get("paper_id"): d for d in docs}
            failed = [pid for pid in paper_ids if by_id.get(pid, {}).get("state", "") in {"STATE_FAILED", "FAILED"}]
            if failed:
                raise GatewayError(f"File Search no pudo indexar {len(failed)} PDF(s). Revisa los documentos del caso")
            ready = sum(by_id.get(pid, {}).get("state", "") in {"STATE_ACTIVE", "ACTIVE"} for pid in paper_ids)
            if ready != last_count and progress:
                progress(f"File Search confirma {ready}/{len(paper_ids)} documentos ACTIVE")
                last_count = ready
            if ready == len(paper_ids):
                return docs
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Indexación pendiente: {ready}/{len(paper_ids)} documentos ACTIVE. Puedes reanudar el caso")
            time.sleep(3)

    # ── Generación ───────────────────────────────────────────────────────────
    def _with_thinking(self, call, use_thinking: bool):
        """call(level) -> resultado. Si el modelo rechaza el nivel de razonamiento, se desactiva y se repite."""
        level = self.thinking_level if (use_thinking and self._thinking_ok) else None
        try:
            return call(level)
        except Exception as exc:
            if level and is_thinking_rejection(exc):
                self._thinking_ok = False
                return call(None)
            raise

    def _interactions(self, store: str, prompt: str, model: str, use_thinking: bool):
        """Ruta 1: Interactions API con File Search (anotaciones genuinas de file_citation)."""
        def call(level):
            kwargs = {"generation_config": {"thinking_level": level}} if level else {}
            return self.client.interactions.create(
                model=model, input=prompt,
                tools=[{"type": "file_search", "file_search_store_names": [store]}], **kwargs)
        return self._parse_interaction(self._with_thinking(call, use_thinking))

    def _classic(self, store: str, prompt: str, model: str, use_thinking: bool):
        """Ruta 2 (respaldo): API clásica generateContent con la herramienta File Search."""
        from google.genai import types

        def call(level):
            config_kwargs = {"tools": [types.Tool(file_search=types.FileSearch(file_search_store_names=[store]))]}
            if level:
                config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=level)
            return self.client.models.generate_content(
                model=model, contents=prompt, config=types.GenerateContentConfig(**config_kwargs))
        response = self._with_thinking(call, use_thinking)
        text = (getattr(response, "text", None) or "").strip()
        citations, seen = [], set()
        for candidate in getattr(response, "candidates", None) or []:
            metadata = getattr(candidate, "grounding_metadata", None)
            for chunk in getattr(metadata, "grounding_chunks", None) or []:
                context = getattr(chunk, "retrieved_context", None)
                if not context:
                    continue
                item = (str(getattr(context, "title", "") or ""), str(getattr(context, "text", "") or "")[:800])
                if item not in seen:
                    seen.add(item)
                    citations.append({"fuente": item[0], "fragmento": item[1]})
        if not text:
            raise GatewayError("Gemini devolvió una respuesta vacía. Se ha conservado el avance previo")
        return text, citations

    @staticmethod
    def _parse_interaction(response) -> tuple[str, list[dict]]:
        text_parts, citations, seen = [], [], set()
        steps = getattr(response, "steps", None) or getattr(getattr(response, "interaction", None), "steps", None) or []
        for step in steps:
            if _state(getattr(step, "type", "")) != "MODEL_OUTPUT":
                continue
            for block in getattr(step, "content", None) or []:
                if getattr(block, "type", "") != "text":
                    continue
                text_parts.append(getattr(block, "text", "") or "")
                for ann in getattr(block, "annotations", None) or []:
                    if getattr(ann, "type", "") != "file_citation":
                        continue
                    source = str(getattr(ann, "source", "") or "")
                    filename = str(getattr(ann, "file_name", "") or "")
                    key = (filename, source)
                    if key not in seen:
                        seen.add(key)
                        citations.append({"fuente": filename, "fragmento": source})
        output = "\n\n".join(p.strip() for p in text_parts if p.strip())
        if not output:
            output = str(getattr(response, "output_text", "") or "").strip()
        if not output:
            raise GatewayError("Gemini devolvió una respuesta vacía. Se ha conservado el avance previo")
        return output, citations

    def generate(self, store: str, prompt: str, progress=None, model: str | None = None,
                 timeout_s: float | None = None, thinking: bool = True) -> tuple[str, list[dict]]:
        """File Search con dos rutas: Interactions API y, si esa no responde a tiempo, generateContent clásico.

        Cada ruta tiene un límite de tiempo propio. `thinking=False` (juez) deja el razonamiento del modelo por defecto.
        """
        limit = timeout_s or self.attempt_timeout_s

        def attempt(m):
            if progress:
                progress(f"Consultando {m} (límite {limit:.0f}s)...")
            try:
                return self._bounded(lambda: self._interactions(store, prompt, m, thinking), limit)
            except Exception as exc:
                if not is_timeout(exc) or is_model_unavailable(exc):
                    raise
                if progress:
                    progress(f"{m}: la ruta Interactions no respondió; probando la API clásica con File Search...")
                try:
                    return self._bounded(lambda: self._classic(store, prompt, m, thinking), limit)
                except Exception as alt:
                    if is_model_unavailable(alt):
                        raise alt
                    raise exc   # se conserva el motivo original (tiempo agotado)
        return self._with_retry(attempt, progress=progress, model=model)

    def _stream_text(self, model: str, prompt: str, temperature: float, use_thinking: bool = True) -> str:
        """Genera en streaming: la conexión recibe datos de forma continua mientras el modelo redacta."""
        from google.genai import types

        def call(level):
            kwargs = {"temperature": temperature}
            if level:
                kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=level)
            config = types.GenerateContentConfig(**kwargs)
            stream = getattr(self.client.models, "generate_content_stream", None)
            if stream is None:
                return (getattr(self.client.models.generate_content(model=model, contents=prompt, config=config), "text", "") or "").strip()
            parts = []
            for chunk in stream(model=model, contents=prompt, config=config):
                piece = getattr(chunk, "text", None)
                if piece:
                    parts.append(piece)
            return "".join(parts).strip()
        return self._with_thinking(call, use_thinking)

    def generate_text(self, prompt: str, progress=None, model: str | None = None, temperature: float = 0.2,
                      timeout_s: float | None = None, thinking: bool = True) -> str:
        """Generación sin File Search: para redactar a partir de texto ya recuperado (más rápida)."""
        limit = timeout_s or self.attempt_timeout_s
        result = self._with_retry(lambda m: self._bounded(lambda: self._stream_text(m, prompt, temperature, thinking), limit),
                                  progress=progress, model=model)
        if not result:
            raise GatewayError("Gemini devolvió una respuesta vacía. Se ha conservado el avance previo")
        return result

    def translate(self, text: str, progress=None) -> str:
        """Traducción explícita; nunca modifica el resultado original en español."""
        return self.generate_text(
            "Traduce al inglés académico el siguiente texto. Mantén todos los títulos, "
            "números, citas, DOIs, nombres propios y orden de secciones. "
            "No agregues información ni referencias. Devuelve únicamente la traducción.\n\n" + text,
            progress=progress, temperature=0,
        )
