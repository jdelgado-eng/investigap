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
print("\nSugerencia para .streamlit/secrets.toml:")
print(f'INVESTIGAP_MODEL = "{good[0]}"')
print(f'INVESTIGAP_MODEL_FALLBACKS = "{",".join(good[1:3])}"')
print(f'INVESTIGAP_JUDGE_MODEL = "{good[1] if len(good) > 1 else good[0]}"   # idealmente distinto del redactor')
print("\nNota: esta prueba no verifica File Search; la pasarela salta sola a otro modelo si uno no lo admite.")
