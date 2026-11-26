from types import SimpleNamespace as S
from investigap.file_search import GeminiGateway, _state


def test_gateway_lists_state_and_custom_metadata():
    document = S(name="fileSearchStores/st/documents/doc", display_name="Paper", state="STATE_ACTIVE",
                 size_bytes=1000, custom_metadata=[S(key="paper_id", string_value="abc", numeric_value=None)])
    documents = S(list=lambda parent: [document])
    client = S(file_search_stores=S(documents=documents))
    gateway = GeminiGateway("", client=client)
    result = gateway.list_documents("fileSearchStores/st")
    assert result[0]["state"] == "STATE_ACTIVE"
    assert result[0]["metadata"]["paper_id"] == "abc"


def test_gateway_extracts_real_file_citation_annotations():
    annotation = S(type="file_citation", file_name="Paper", source="[chunk retrieved]")
    block = S(type="text", text="Evidence text", annotations=[annotation])
    response = S(steps=[S(type="model_output", content=[block])])
    gateway = GeminiGateway("", model="gemini-test", client=S(interactions=S(create=lambda **kwargs: response)))
    answer, sources = gateway.generate("fileSearchStores/st", "test prompt")
    assert answer == "Evidence text"
    assert sources == [{"fuente": "Paper", "fragmento": "[chunk retrieved]"}]


def test_upload_sends_metadata_in_one_operation():
    captured = []
    store = S(upload_to_file_search_store=lambda **kwargs: captured.append(kwargs) or S(done=True, error=None))
    gateway = GeminiGateway("", client=S(file_search_stores=store))
    gateway.import_pdf("fileSearchStores/st", {
        "path": "/fake/doc.pdf", "id": "abc", "sha256": "def", "filename": "Paper.pdf", "doi": "10.1234/example",
    })
    assert len(captured) == 1
    assert captured[0]["file"] == "/fake/doc.pdf"
    metadata = captured[0]["config"]["custom_metadata"]
    assert any(item == {"key": "doi", "string_value": "10.1234/example"} for item in metadata)


def test_model_name_is_code_configured_not_environment_selected(monkeypatch):
    from investigap.config import MODEL_DEFAULT
    from investigap.file_search import read_config
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    monkeypatch.delenv('GOOGLE_API_KEY', raising=False)
    monkeypatch.setenv('GEMINI_MODEL', 'user-selected-model')
    _, model = read_config()
    assert model == MODEL_DEFAULT
