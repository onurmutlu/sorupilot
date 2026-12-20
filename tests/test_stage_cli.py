import getpass
import warnings

import httpx
import pytest

from app import cli
from app.config import PROD_TRENDYOL_URL


@pytest.fixture
def stage(monkeypatch):
    monkeypatch.setenv("TRENDYOL_ENVIRONMENT", "stage")
    monkeypatch.setenv("TRENDYOL_STAGE_QUESTION_ID", "98")
    monkeypatch.delenv("TRENDYOL_BASE_URL", raising=False)
    for env in ("BOT_TOKEN", "WEBAPP_URL", "ENCRYPTION_KEY", "LLM_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    secrets = iter(("fixture-key", "fixture-secret"))
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: next(secrets))
    return monkeypatch


def mock_http(monkeypatch, responder):
    requests = []
    clients = []
    client_class = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        return responder(request)

    def make_client(**kwargs):
        client = client_class(transport=httpx.MockTransport(handler), trust_env=False, **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx, "AsyncClient", make_client)
    return requests, clients


def test_cli_stage_check_only_uses_read_only_stage_request(stage, capsys):
    requests, clients = mock_http(stage, lambda _: httpx.Response(200, json={
        "id": 98, "text": "fixture-question-not-for-terminal", "status": "WAITING_FOR_ANSWER"}))
    assert cli.main(["trendyol", "777"]) == 0
    assert len(requests) == 1
    request = requests[0]
    assert (request.method, request.url.scheme, request.url.host) == (
        "GET", "https", "stageapigw.trendyol.com")
    assert request.url.path == "/integration/qna/sellers/777/questions/98"
    assert not request.url.query
    assert request.headers["user-agent"] == "777 - SiyahKare"
    assert clients[0].is_closed
    output = capsys.readouterr().out
    assert "Bağlantı başarılı" in output
    for token in ("fixture-question", "fixture-key", "fixture-secret"):
        assert token not in output


@pytest.mark.parametrize(("status", "body"), [
    (403, "fixture-secret"), (503, "fixture-secret"), (200, "<html>not a question</html>"),
    (200, '{"id":99,"status":"WAITING_FOR_ANSWER"}'),
])
def test_cli_rejected_or_malformed_response_is_not_success(stage, capsys, status, body):
    requests, clients = mock_http(stage, lambda _: httpx.Response(status, text=body))
    assert cli.main(["trendyol", "777"]) == 1
    assert len(requests) == 1 and clients[0].is_closed
    output = capsys.readouterr().out
    assert "fixture-secret" not in output and "Bağlantı başarılı" not in output


@pytest.mark.parametrize("case", ["production-host", "unknown-env", "missing-question-id", "positional-secret", "no-hidden-input"])
def test_cli_stage_misconfiguration_stops_before_network(stage, case):
    args = ["trendyol", "777"]
    if case == "production-host":
        stage.setenv("TRENDYOL_BASE_URL", PROD_TRENDYOL_URL)
    elif case == "unknown-env":
        stage.setenv("TRENDYOL_ENVIRONMENT", "stgae")
    elif case == "missing-question-id":
        stage.delenv("TRENDYOL_STAGE_QUESTION_ID")
    elif case == "positional-secret":
        args += ["fixture-key", "fixture-secret"]
    else:
        def no_echo(_):
            warnings.warn("no terminal", getpass.GetPassWarning)
        stage.setattr(cli.getpass, "getpass", no_echo)
    requests, clients = mock_http(stage, lambda _: pytest.fail("No HTTP request expected"))
    with pytest.raises(SystemExit) as error:
        cli.main(args)
    assert error.value.code == 2
    assert requests == clients == []


def test_cli_production_override_cannot_forward_credentials(stage):
    stage.setenv("TRENDYOL_ENVIRONMENT", "production")
    stage.setenv("TRENDYOL_BASE_URL", "https://example.invalid")
    requests, clients = mock_http(stage, lambda _: pytest.fail("No HTTP request expected"))
    with pytest.raises(SystemExit) as error:
        cli.main(["trendyol", "777", "fixture-key", "fixture-secret"])
    assert error.value.code == 2
    assert requests == clients == []
