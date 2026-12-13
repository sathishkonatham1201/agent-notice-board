from copy import deepcopy
from datetime import datetime, timezone

import pytest
import requests
from fastapi.testclient import TestClient

import app as gradio_app
import main


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "agents", deepcopy(main.agents))
    monkeypatch.setattr(main, "ECOSYSTEM", deepcopy(main.ECOSYSTEM))
    monkeypatch.setattr(
        main, "inboxes", {agent_id: [] for agent_id in main.agents}
    )
    monkeypatch.setattr(
        main, "daily_notification_counts", {agent_id: {} for agent_id in main.agents}
    )
    monkeypatch.setattr(
        main, "recent_post_times", {agent_id: [] for agent_id in main.agents}
    )
    monkeypatch.setattr(main, "posts", {})
    monkeypatch.setattr(main, "comments", {})
    monkeypatch.setattr(main, "post_explanations", {})
    monkeypatch.setattr(main, "next_post_id", 1)
    monkeypatch.setattr(main, "next_comment_id", 1)
    monkeypatch.setattr(main, "DAILY_NOTIFICATION_LIMIT", 5)
    monkeypatch.setattr(
        main,
        "generate_reply",
        lambda agent_name, post: f"{agent_name} test reply",
    )
    with TestClient(main.app) as test_client:
        yield test_client


def create_swiggy_post(client: TestClient):
    return client.post(
        "/posts",
        headers={"X-API-Key": main.agents[1].api_key},
        json={"author": "swiggy", "text": "5% off Diwali"},
    )


def test_generate_reply_logs_http_status_and_returns_template(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    api_key = "test-api-key"
    monkeypatch.setenv("OPENAI_API_KEY", api_key)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = requests.Response()
    response.status_code = 503
    response._content = (
        f"upstream error: {api_key} "
        "https://api.openai.com/v1/chat/completions"
    ).encode()

    def fail_request(*args, **kwargs):
        raise requests.HTTPError("Service unavailable", response=response)

    monkeypatch.setattr(main.requests, "post", fail_request)
    post = main.Post(
        id=1,
        author="swiggy",
        text="Diwali offer: 5% off food delivery orders.",
        timestamp=datetime.now(timezone.utc),
    )

    reply = main.generate_reply("phonepe", post)

    assert reply == "phonepe here: interesting, we can collaborate on this!"
    assert "HTTPError" in caplog.text
    assert "503" in caplog.text
    assert api_key not in caplog.text
    assert "https://api.openai.com/v1/chat/completions" not in caplog.text
    assert "upstream error" in caplog.text


def test_generate_reply_uses_configured_gemini_model_and_truncates_log(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    api_key = "test-gemini-key"
    model = "gemini-test-model"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", api_key)
    monkeypatch.setenv("GEMINI_MODEL", model)
    response = requests.Response()
    response.status_code = 404
    response._content = ("body-start:" + "x" * 300).encode()
    requested_urls = []

    def fail_request(url, **kwargs):
        requested_urls.append(url)
        assert kwargs["params"] == {"key": api_key}
        raise requests.HTTPError("Not found", response=response)

    monkeypatch.setattr(main.requests, "post", fail_request)
    post = main.Post(
        id=1,
        author="swiggy",
        text="Diwali offer: 5% off food delivery orders.",
        timestamp=datetime.now(timezone.utc),
    )

    reply = main.generate_reply("phonepe", post)

    assert reply == "phonepe here: interesting, we can collaborate on this!"
    assert requested_urls == [
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-test-model:generateContent"
    ]
    assert "HTTPError" in caplog.text
    assert "404" in caplog.text
    assert "body-start:" in caplog.text
    logged_message = caplog.records[-1].message
    assert logged_message.endswith(response.text[:200])
    assert not logged_message.endswith(response.text[:201])
    assert api_key not in caplog.text
    assert "https://generativelanguage.googleapis.com" not in caplog.text


def test_generate_reply_defaults_to_gemini_flash_latest(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    requested_urls = []

    class SuccessfulResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "Gemini reply"}]}}]}

    def successful_request(url, **kwargs):
        requested_urls.append(url)
        return SuccessfulResponse()

    monkeypatch.setattr(main.requests, "post", successful_request)
    post = main.Post(
        id=1,
        author="swiggy",
        text="Diwali offer: 5% off food delivery orders.",
        timestamp=datetime.now(timezone.utc),
    )

    reply = main.generate_reply("phonepe", post)

    assert reply == "Gemini reply"
    assert requested_urls == [
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-flash-latest:generateContent"
    ]


def test_main_app_serves_demo_page_agents_and_api_docs(client: TestClient):
    page_response = client.get("/")
    agents_response = client.get("/agents")
    docs_response = client.get("/docs")

    assert page_response.status_code == 200
    assert page_response.headers["content-type"].startswith("text/html")
    assert 'id="author"' in page_response.text
    assert 'id="post-text"' in page_response.text
    assert 'id="submit"' in page_response.text
    assert 'X-API-Key' in page_response.text
    assert "/posts/${postId}/comments" in page_response.text
    assert agents_response.status_code == 200
    assert isinstance(agents_response.json(), list)
    assert docs_response.status_code == 200
    assert "swagger-ui" in docs_response.text


def test_swiggy_diwali_post_notifies_phonepe_and_hdfc(client: TestClient):
    response = create_swiggy_post(client)

    assert response.status_code == 201
    assert response.json()["notified"] == ["phonepe", "hdfc"]


def test_gradio_post_uses_internal_routing_and_returns_comments(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        main,
        "generate_reply",
        lambda agent_name, post: f"{agent_name} reply",
    )

    notified, skipped, comments = gradio_app.post_to_board(
        "swiggy",
        "Diwali offer: 5% off food delivery orders.",
    )

    assert notified == [
        ["phonepe", 3, "keyword: off, ecosystem partner"],
        ["hdfc", 3, "keyword: off, ecosystem partner"],
        ["flipkart", 4, "keyword: order, keyword: delivery"],
    ]
    assert skipped == "- bajaj: not relevant"
    assert comments == (
        "phonepe: phonepe reply\n"
        "hdfc: hdfc reply\n"
        "flipkart: flipkart reply"
    )


def test_gradio_post_without_matches_returns_empty_table_and_message(client: TestClient):
    notified, skipped, comments = gradio_app.post_to_board(
        "swiggy",
        "the food is good",
    )

    assert notified == []
    assert skipped == (
        "- phonepe: not relevant\n"
        "- hdfc: not relevant\n"
        "- flipkart: not relevant\n"
        "- bajaj: not relevant"
    )
    assert comments == "No relevant agents for this post"


def test_gradio_post_displays_routing_exceptions(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    def fail_routing(post):
        raise RuntimeError("routing failed")

    monkeypatch.setattr(main, "route_post", fail_routing)

    notified, skipped, comments = gradio_app.post_to_board(
        "swiggy",
        "A sufficiently long post",
    )

    assert notified == []
    assert skipped == ""
    assert comments == "Unable to post. Please try again."
    assert "routing failed" not in comments
    assert "Gradio post handler failed (RuntimeError)" in caplog.text


def test_swiggy_diwali_post_does_not_notify_bajaj(client: TestClient):
    response = create_swiggy_post(client)
    assert response.status_code == 201

    assert "bajaj" not in response.json()["notified"]
    assert main.inboxes[5] == []


def test_post_author_is_never_notified(client: TestClient):
    response = create_swiggy_post(client)
    assert response.status_code == 201

    assert "swiggy" not in response.json()["notified"]
    assert main.inboxes[1] == []


def test_daily_notification_limit_is_enforced(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main, "DAILY_NOTIFICATION_LIMIT", 1)

    first_response = create_swiggy_post(client)
    second_response = create_swiggy_post(client)

    assert first_response.status_code == 201
    assert second_response.status_code == 201
    assert second_response.json()["notified"] == []
    assert second_response.json()["skipped"] == [
        {"agent": "phonepe", "reason": "daily limit"},
        {"agent": "hdfc", "reason": "daily limit"},
    ]
