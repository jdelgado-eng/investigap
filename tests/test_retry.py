import pytest
from investigap.file_search import GeminiGateway, GatewayError, is_retryable


class Boom(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class FakeInteractions:
    def __init__(self, behavior):
        self.behavior, self.calls = behavior, []

    def create(self, model, input, tools, **extra):
        self.calls.append(model)
        return self.behavior(model, len(self.calls))


class FakeClient:
    def __init__(self, behavior):
        self.interactions = FakeInteractions(behavior)


class Resp:
    output_text = "texto ok"
    steps = []


def make(behavior, **kw):
    sleeps = []
    kw.setdefault("thinking_level", None)
    gw = GeminiGateway("k", model="principal", client=FakeClient(behavior),
                       sleep=sleeps.append, **kw)
    return gw, sleeps


def test_is_retryable():
    assert is_retryable(Boom(503, "UNAVAILABLE: model is overloaded"))
    assert is_retryable(Exception("The model is experiencing high demand"))
    assert not is_retryable(Boom(400, "API key not valid"))


def test_reintenta_y_se_recupera():
    def behavior(model, n):
        if n < 3:
            raise Boom(503, "high demand")
        return Resp()
    gw, sleeps = make(behavior, fallbacks=[], max_retries=5)
    text, _ = gw.generate("store", "p")
    assert text == "texto ok" and len(sleeps) == 2


def test_cambia_a_modelo_de_respaldo():
    def behavior(model, n):
        if model == "principal":
            raise Boom(503, "overloaded")
        return Resp()
    gw, _ = make(behavior, fallbacks=["respaldo"], max_retries=1)
    gw.generate("store", "p")
    assert gw.client.interactions.calls == ["principal", "principal", "respaldo"]
    assert gw.model_used == "respaldo"


def test_error_no_transitorio_no_reintenta():
    def behavior(model, n):
        raise Boom(400, "API key not valid")
    gw, sleeps = make(behavior, fallbacks=["respaldo"])
    with pytest.raises(Boom):
        gw.generate("store", "p")
    assert sleeps == []


def test_agota_todo_y_da_mensaje_claro():
    def behavior(model, n):
        raise Boom(503, "overloaded")
    gw, _ = make(behavior, fallbacks=["respaldo"], max_retries=1)
    with pytest.raises(GatewayError, match="no respondió"):
        gw.generate("store", "p")


def test_deadline_stops_waiting_early():
    """Con un tope de tiempo agotado no se encadenan reintentos ni esperas largas."""
    def behavior(model, n):
        raise Boom(503, "overloaded")
    gw, sleeps = make(behavior, fallbacks=["respaldo"], max_retries=5, deadline_s=0, attempt_timeout_s=0)
    with pytest.raises(GatewayError):
        gw.generate("store", "p")
    assert sleeps == []
    assert len(gw.client.interactions.calls) <= 2


def test_fallback_list_is_not_empty_by_default():
    from investigap.config import MODEL_FALLBACKS
    assert MODEL_FALLBACKS, "sin respaldos, el mensaje de error sería engañoso"


RETIRED = ("This model models/gemini-2.5-flash is no longer available to new users. "
           "Please update your code to use models/gemini-3.8-flash for the latest features and improvements.")


def test_retired_model_is_skipped_without_retries_or_waiting():
    """El 404 de la v4 («no longer available to new users») no debe cortar la auditoría."""
    def behavior(model, n):
        if model == "retirado":
            raise Boom(404, RETIRED)
        return Resp()
    gw, sleeps = make(behavior, fallbacks=["vigente"], max_retries=3)
    text, _ = gw.generate("store", "p", model="retirado")
    assert text == "texto ok" and gw.model_used == "principal"       # el principal sirve de respaldo del juez
    assert gw.client.interactions.calls == ["retirado", "principal"]
    assert sleeps == []


def test_when_every_model_is_retired_the_message_tells_what_to_do():
    def behavior(model, n):
        raise Boom(404, RETIRED)
    gw, _ = make(behavior, fallbacks=["b"])
    with pytest.raises(GatewayError, match="Ninguno de los modelos configurados está disponible") as err:
        gw.generate("store", "p")
    assert "secrets.toml" in str(err.value) and "diagnostico_gemini" in str(err.value)


def test_404_that_is_not_about_the_model_is_not_masked():
    from investigap.file_search import is_model_unavailable
    assert is_model_unavailable(Boom(404, RETIRED))
    assert is_model_unavailable(Boom(400, "models/foo is not supported for generateContent"))
    assert not is_model_unavailable(Boom(404, "File fileSearchStores/x not found"))   # no menciona al modelo
    def behavior(model, n):
        raise Boom(404, "File fileSearchStores/x not found")
    gw, _ = make(behavior, fallbacks=["b"])
    with pytest.raises(Boom):
        gw.generate("store", "p")
    assert gw.client.interactions.calls == ["principal"]


def test_defaults_do_not_point_to_retired_models(monkeypatch):
    from investigap import config
    assert not any("2.5" in m for m in [config.MODEL_DEFAULT, config.JUDGE_MODEL, *config.MODEL_FALLBACKS])


def test_config_can_be_overridden_from_environment(monkeypatch):
    import importlib
    from investigap import config
    monkeypatch.setenv("INVESTIGAP_JUDGE_MODEL", "mi-modelo")
    monkeypatch.setenv("INVESTIGAP_MODEL_FALLBACKS", "x, y")
    try:
        importlib.reload(config)
        assert config.JUDGE_MODEL == "mi-modelo" and config.MODEL_FALLBACKS == ["x", "y"]
    finally:
        monkeypatch.delenv("INVESTIGAP_JUDGE_MODEL"); monkeypatch.delenv("INVESTIGAP_MODEL_FALLBACKS")
        importlib.reload(config)


class TimeoutBoom(Exception):
    pass


def test_timeout_moves_to_next_model_without_repeating_or_waiting():
    """Una generación que agotó el tiempo no se repite en el mismo modelo (ahorra 3+ min por intento)."""
    def behavior(model, n):
        if model == "principal":
            raise TimeoutBoom("Request timed out.")
        return Resp()
    gw, sleeps = make(behavior, fallbacks=["respaldo"], max_retries=3)
    text, _ = gw.generate("store", "p")
    assert text == "texto ok" and gw.model_used == "respaldo"
    assert gw.client.interactions.calls == ["principal", "respaldo"] and sleeps == []


def test_all_models_timing_out_gives_clear_recoverable_error():
    def behavior(model, n):
        raise TimeoutBoom("Request timed out.")
    gw, _ = make(behavior, fallbacks=["respaldo"])
    with pytest.raises(GatewayError, match="no respondió a tiempo"):
        gw.generate("store", "p")


def test_generate_text_streams_chunks(monkeypatch):
    import sys, types as pytypes
    fake_types = pytypes.ModuleType("google.genai.types")
    fake_types.GenerateContentConfig = lambda **kw: kw
    fake_genai = pytypes.ModuleType("google.genai"); fake_genai.types = fake_types
    fake_google = pytypes.ModuleType("google"); fake_google.genai = fake_genai
    for name, mod in (("google", fake_google), ("google.genai", fake_genai), ("google.genai.types", fake_types)):
        sys.modules[name] = mod

    class Chunk:
        def __init__(self, text): self.text = text

    class Models:
        def generate_content_stream(self, model, contents, config):
            return iter([Chunk("Hola "), Chunk(None), Chunk("mundo")])

    class Client:
        models = Models()
    try:
        gw = GeminiGateway("k", model="principal", client=Client(), fallbacks=[])
        assert gw.generate_text("p") == "Hola mundo"
    finally:
        for name in ("google", "google.genai", "google.genai.types"):
            sys.modules.pop(name, None)



# ── Límite propio de tiempo, segunda ruta de File Search y nivel de razonamiento ───────────────
import threading
import time as _time


def test_bounded_abandons_a_hanging_call_quickly():
    """El SDK real tardó 6 min 18 s con un timeout de 3 min: el límite lo impone la propia pasarela."""
    gw, _ = make(lambda m, n: Resp())
    release = threading.Event()
    started = _time.monotonic()
    with pytest.raises(TimeoutError, match="timed out"):
        gw._bounded(lambda: release.wait(5), 0.2)
    assert _time.monotonic() - started < 2
    release.set()


def test_bounded_returns_value_and_reraises_errors():
    gw, _ = make(lambda m, n: Resp())
    assert gw._bounded(lambda: 42, 1) == 42
    with pytest.raises(KeyError):
        gw._bounded(lambda: (_ for _ in ()).throw(KeyError("x")), 1)


class HangingInteractions:
    def __init__(self, release): self.release, self.calls = release, 0
    def create(self, model, input, tools, **extra):
        self.calls += 1
        self.release.wait(5)
        return Resp()


def _fake_genai(monkeypatch_modules, classic):
    import sys, types as pytypes
    t = pytypes.ModuleType("google.genai.types")
    t.Tool = lambda **kw: ("tool", kw)
    t.FileSearch = lambda **kw: ("fs", kw)
    t.ThinkingConfig = lambda **kw: ("thinking", kw)
    t.GenerateContentConfig = lambda **kw: kw
    g = pytypes.ModuleType("google.genai"); g.types = t
    root = pytypes.ModuleType("google"); root.genai = g
    for name, mod in (("google", root), ("google.genai", g), ("google.genai.types", t)):
        sys.modules[name] = mod


def _cleanup_genai():
    import sys
    for name in ("google", "google.genai", "google.genai.types"):
        sys.modules.pop(name, None)


class ClassicModels:
    def __init__(self): self.configs = []
    def generate_content(self, model, contents, config):
        self.configs.append(config)
        class Ctx:   # retrieved_context de grounding
            title, text = "a.pdf", "fragmento del PDF"
        class Chunk: retrieved_context = Ctx()
        class Meta: grounding_chunks = [Chunk()]
        class Cand: grounding_metadata = Meta()
        class R:
            text = "respuesta clásica"
            candidates = [Cand()]
        return R()


def test_interactions_timeout_falls_back_to_classic_file_search_route():
    release = threading.Event()
    models = ClassicModels()
    class Client:
        interactions = HangingInteractions(release)
    Client.models = models
    _fake_genai(None, models)
    try:
        gw = GeminiGateway("k", model="principal", client=Client(), fallbacks=[], attempt_timeout_s=0.2, thinking_level=None)
        text, cites = gw.generate("fileSearchStores/s", "prompt")
        assert text == "respuesta clásica" and cites == [{"fuente": "a.pdf", "fragmento": "fragmento del PDF"}]
        tool = models.configs[0]["tools"][0]
        assert tool == ("tool", {"file_search": ("fs", {"file_search_store_names": ["fileSearchStores/s"]})})
    finally:
        release.set(); _cleanup_genai()


def test_503_does_not_trigger_the_classic_route_only_timeouts_do():
    models = ClassicModels()
    def behavior(model, n):
        raise Boom(503, "UNAVAILABLE: overloaded")
    gw, _ = make(behavior, fallbacks=[], max_retries=1)
    gw.client.models = models
    with pytest.raises(GatewayError):
        gw.generate("store", "p")
    assert models.configs == []


class RecordingInteractions:
    def __init__(self, reject_thinking=False): self.kwargs, self.reject = [], reject_thinking
    def create(self, model, input, tools, **extra):
        self.kwargs.append(extra)
        if extra and self.reject:
            raise Boom(400, "Unknown field: generation_config.thinking_level is not supported")
        return Resp()


def test_thinking_level_is_sent_and_disabled_automatically_if_rejected():
    class Client:
        interactions = RecordingInteractions(reject_thinking=True)
    gw = GeminiGateway("k", model="principal", client=Client(), fallbacks=[], thinking_level="low")
    text, _ = gw.generate("store", "p")
    assert text == "texto ok"
    assert Client.interactions.kwargs == [{"generation_config": {"thinking_level": "low"}}, {}]
    gw.generate("store", "p")                                   # ya no vuelve a intentarlo
    assert Client.interactions.kwargs[-1] == {} and len(Client.interactions.kwargs) == 3


def test_thinking_is_not_sent_for_the_judge():
    class Client:
        interactions = RecordingInteractions()
    gw = GeminiGateway("k", model="principal", client=Client(), fallbacks=[], thinking_level="low")
    gw.generate("store", "p", thinking=False)
    gw.generate("store", "p")
    assert Client.interactions.kwargs == [{}, {"generation_config": {"thinking_level": "low"}}]
