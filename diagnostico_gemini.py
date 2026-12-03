"""Ejecuta:  python diagnostico_gemini.py
Descubre qué modelos Gemini responden AHORA con TU api key y te dice qué poner en
.streamlit/secrets.toml (INVESTIGAP_MODEL, INVESTIGAP_MODEL_FALLBACKS, INVESTIGAP_JUDGE_MODEL).

Útil ante un 404 («no longer available to new users») o un 503 de saturación.
La clave se lee de GEMINI_API_KEY (entorno) o de .streamlit/secrets.toml.
"""
import os, re, sys, time
from pathlib import Path


def read_key() -> str | None:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    secrets = Path(__file__).parent / ".streamlit" / "secrets.toml"
    if not key and secrets.is_file():
        match = re.search(r'^\s*GEMINI_API_KEY\s*=\s*"([^"]+)"', secrets.read_text(encoding="utf-8"), re.M)
        key = match.group(1) if match else None
    return key


from google import genai
from google.genai import types
from investigap.config import MODEL_DEFAULT, MODEL_FALLBACKS, JUDGE_MODEL

key = read_key()
if not key:
    sys.exit("No encontré la clave: define GEMINI_API_KEY en el entorno o en .streamlit/secrets.toml.")
client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=30_000))

discovered = []
print("Modelos que tu clave puede listar (con generateContent):")
for m in client.models.list():
    actions = getattr(m, "supported_actions", None) or []
    name = str(m.name).replace("models/", "")
    if (not actions or "generateContent" in actions) and re.search(r"gemini", name):
        discovered.append(name)
        print("  ", name)

configured = list(dict.fromkeys([MODEL_DEFAULT, *MODEL_FALLBACKS, JUDGE_MODEL]))
extra = [n for n in discovered if "flash" in n and "image" not in n and "tts" not in n and n not in configured][:6]
print("\nPrueba de respuesta (3 intentos por modelo; «configurado» = viene de tu config):")
good = []
for model in configured + extra:
    times, errors = [], []
    for _ in range(3):
        t = time.time()
        try:
            client.models.generate_content(model=model, contents="Responde solo: ok")
            times.append(time.time() - t)
        except Exception as e:
            errors.append(f"{type(e).__name__}: {str(e)[:110]}")
    status = "OK" if len(times) == 3 else ("INESTABLE" if times else "NO DISPONIBLE")
    avg = f"{sum(times) / len(times):4.1f}s" if times else "  -  "
    tag = "configurado" if model in configured else "descubierto"
    print(f"[{status:13s}] {model:28s} {avg}  {len(times)}/3  ({tag}) {errors[0] if errors else ''}")
    if len(times) == 3:
        good.append(model)

if not good:
    sys.exit("\nNingún modelo respondió. Revisa la clave y tu conexión.")

# Prueba de latencia de una generación LARGA (como las secciones del reporte), con streaming.
# Si esto tarda más de ~90 s en tu red, el problema es la conexión o la carga del modelo, no el código.
print(f"\nGeneración larga (~350 palabras, streaming) con {good[0]}:")
long_client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=180_000))
t = time.time()
try:
    first = None
    words = 0
    for chunk in long_client.models.generate_content_stream(
            model=good[0], contents="Redacta un texto académico de unas 350 palabras sobre revisión de literatura asistida por IA."):
        if first is None:
            first = time.time() - t
        words += len((chunk.text or "").split())
    print(f"  primer fragmento a los {first:.1f}s; total {time.time() - t:.1f}s; {words} palabras")
    print("  ->", "RED/MODELO LENTOS: revisa proxy/VPN de la red y la cuota de tu clave" if time.time() - t > 90 else "tiempos normales")
except Exception as e:
    print(f"  FALLÓ: {type(e).__name__}: {str(e)[:150]}")
print("\nSugerencia para .streamlit/secrets.toml:")
print(f'INVESTIGAP_MODEL = "{good[0]}"')
print(f'INVESTIGAP_MODEL_FALLBACKS = "{",".join(good[1:3])}"')
print(f'INVESTIGAP_JUDGE_MODEL = "{good[1] if len(good) > 1 else good[0]}"   # idealmente distinto del redactor')
print("\nNota: esta prueba no verifica File Search; la pasarela salta sola a otro modelo si uno no lo admite.")


# ───────────────────────────────────────────────────────────────────────────────────────────────
# Prueba de File Search de extremo a extremo:  python diagnostico_gemini.py --filesearch
# Crea un store con un PDF diminuto y mide cada ruta con y sin «thinking». Usa el MISMO código que la app,
# así que los tiempos son los que verá tu reporte. Borra el store al terminar.
# ───────────────────────────────────────────────────────────────────────────────────────────────
if "--filesearch" in sys.argv:
    import hashlib, tempfile
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from investigap.file_search import GeminiGateway

    pdf = BytesIO()
    page = canvas.Canvas(pdf)
    page.setFont("Helvetica", 11)
    for i, line in enumerate(["Large language models for systematic reviews: a pilot study.",
                              "Authors: Ana Torres and Daniel Paz. Published 2025.",
                              "Method: retrieval-augmented generation over 40 full-text articles.",
                              "Result: 87.9% of answers were scientifically correct.",
                              "Limitation: only English-language open-access papers were included."]):
        page.drawString(60, 780 - 18 * i, line)
    page.save()
    path = Path(tempfile.gettempdir()) / "investigap_diag.pdf"
    path.write_bytes(pdf.getvalue())
    paper = {"id": "diag1", "sha256": hashlib.sha256(pdf.getvalue()).hexdigest(), "filename": "diag.pdf", "path": str(path)}

    gw = GeminiGateway(key, model=good[0], fallbacks=[], thinking_level=None)
    t = time.time()
    store = gw.create_store("InvestiGAP-diagnostico")
    gw.import_pdf(store, paper)
    gw.wait_documents(store, ["diag1"], timeout=120)
    print(f"\nFile Search: store creado e indexado en {time.time() - t:.1f}s")
    question = "Resume en 120 palabras el método y los resultados del documento, citando (Torres & Paz, 2025)."
    print(f"{'ruta':14s} {'modelo':24s} {'thinking':9s} tiempo")
    for model in dict.fromkeys(good[:2]):
        for route in ("_interactions", "_classic"):
            for level in (None, "low"):
                gw.thinking_level, gw._thinking_ok = level, True
                t = time.time()
                try:
                    gw._bounded(lambda: getattr(gw, route)(store, question, model, True), 150)
                    outcome = f"{time.time() - t:5.1f}s"
                except Exception as e:
                    outcome = f"FALLÓ a los {time.time() - t:.0f}s: {type(e).__name__}: {str(e)[:70]}"
                print(f"{route[1:]:14s} {model:24s} {str(level):9s} {outcome}")
    try:
        gw.delete_store(store)
        print("Store de prueba eliminado.")
    except Exception as e:
        print("No se pudo borrar el store de prueba:", e)
    print("\nLectura: si «interactions» tarda mucho y «classic» no, usa el respaldo clásico (ya incluido). "
          "Si «low» es bastante más rápido, déjalo (valor por defecto). Si ambas rutas tardan > 60 s, es el modelo/cuota/red.")
