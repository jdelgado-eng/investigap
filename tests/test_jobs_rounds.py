import pytest
from investigap import storage, jobs
from investigap.file_search import GatewayError
from _helpers import isolate, make_case
from test_pipeline import DummyGateway, FRONT


class FlakyGateway(DummyGateway):
    """Agota el tiempo en las N primeras llamadas con File Search de las secciones del cuerpo."""
    def __init__(self, failures):
        super().__init__()
        self.failures, self.seen_compact = failures, []

    def generate(self, store, prompt, progress=None, model=None, timeout_s=None, thinking=True):
        if "SECCIÓN A REDACTAR" in prompt and "(cuerpo del trabajo)" in prompt:
            self.seen_compact.append("unas 357 palabras" in prompt or "unas 260 palabras" in prompt)
            if self.failures > 0:
                self.failures -= 1
                raise GatewayError("Gemini no respondió a tiempo (Request timed out)")
        return super().generate(store, prompt, progress, model, timeout_s, thinking)


@pytest.fixture
def case(tmp_path, monkeypatch):
    isolate(tmp_path, monkeypatch)
    return make_case()


def test_job_resumes_automatically_and_finishes_without_user_action(case):
    gateway = FlakyGateway(failures=5)               # la ronda 1 pierde las 5 secciones
    waits = []
    jobs.execute(case["id"], gateway, audit=False, sleep=waits.append)
    done = storage.get_case(case["id"])
    assert done["status"] == "completo" and done["front"]
    assert waits == [15]                              # una sola pausa entre rondas
    assert any("Ronda 2/3" in line for line in done["log"])
    assert any(gateway.seen_compact)                  # la ronda de reintento usó textos más cortos


def test_job_keeps_partial_progress_between_rounds(case):
    gateway = FlakyGateway(failures=2)                # solo 2 de 5 secciones fallan en la ronda 1
    jobs.execute(case["id"], gateway, audit=False, sleep=lambda s: None)
    # Las llamadas fallidas no llegan a registrarse: 1 matriz + 5 secciones exitosas, SIN duplicados.
    # Si la ronda 2 repitiera trabajo ya hecho, habría más de 6 y prompts repetidos.
    assert len(gateway.search_prompts) == 6 and len(set(gateway.search_prompts)) == 6
    assert len(gateway.docs) == 2                      # tampoco se reindexó el corpus
    assert storage.get_case(case["id"])["status"] == "completo"


def test_job_gives_up_after_the_last_round_with_recoverable_status(case):
    gateway = FlakyGateway(failures=10_000)
    with pytest.raises(GatewayError):
        jobs.execute(case["id"], gateway, audit=False, sleep=lambda s: None)
    assert storage.get_case(case["id"])["status"] == "error recuperable"


def test_non_recoverable_errors_are_not_retried(case):
    class Broken(DummyGateway):
        def create_store(self, name):
            raise ValueError("dato inválido")
    waits = []
    with pytest.raises(ValueError):
        jobs.execute(case["id"], Broken(), audit=False, sleep=waits.append)
    assert waits == []


def test_time_budget_stops_further_rounds(case):
    gateway = FlakyGateway(failures=10_000)
    with pytest.raises(GatewayError):
        jobs.execute(case["id"], gateway, audit=False, sleep=lambda s: None, budget_s=-1)
    assert not any("Ronda 2" in line for line in storage.get_case(case["id"])["log"])


def test_audit_failure_never_invalidates_the_report_and_is_retried_once(case, monkeypatch):
    calls = []
    def failing_audit(case_id, gateway):
        calls.append(1)
        raise GatewayError("timeout")
    monkeypatch.setattr(jobs, "audit_case", failing_audit)
    waits = []
    jobs.execute(case["id"], DummyGateway(), audit=True, sleep=waits.append)
    done = storage.get_case(case["id"])
    assert done["status"] == "completo" and done["audit_error"].startswith("GatewayError")
    assert len(calls) == 2 and waits == [20]


def test_each_round_is_more_patient_than_the_previous(case):
    seen = []
    class Timed(FlakyGateway):
        attempt_timeout_s = 90
        def generate(self, *a, **k):
            seen.append(self.attempt_timeout_s)
            return super().generate(*a, **k)
    jobs.execute(case["id"], Timed(failures=5), audit=False, sleep=lambda s: None)
    from investigap.config import ATTEMPT_TIMEOUT_S
    assert seen[0] == ATTEMPT_TIMEOUT_S                      # ronda 1
    assert seen[-1] == ATTEMPT_TIMEOUT_S * 1.7               # ronda 2, más paciente
    assert seen[0] < seen[-1]
