from copy import deepcopy

import pytest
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


def test_demo_page_and_api_docs_are_served(client: TestClient):
    page_response = client.get("/")
    docs_response = client.get("/docs")
    gradio_response = client.get("/gradio/")

    assert page_response.status_code == 200
    assert page_response.headers["content-type"].startswith("text/html")
    assert 'id="author"' in page_response.text
    assert 'id="post-text"' in page_response.text
    assert 'id="submit"' in page_response.text
    assert 'X-API-Key' in page_response.text
    assert "/posts/${postId}/comments" in page_response.text
    assert docs_response.status_code == 200
    assert "swagger-ui" in docs_response.text
    assert gradio_response.status_code == 200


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
    assert comments == "Unable to post: routing failed"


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
