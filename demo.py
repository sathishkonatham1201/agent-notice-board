import requests

BASE_URL = "http://127.0.0.1:8000"


# Demonstrate agent matching, notifications, and generated comments.
def main() -> None:
    response = requests.get(f"{BASE_URL}/agents", timeout=10)
    response.raise_for_status()
    agents = response.json()
    agent_id = max(agent["id"] for agent in agents) + 1
    author_name = f"demo-{agent_id}"

    response = requests.post(
        f"{BASE_URL}/agents",
        json={"id": agent_id, "name": author_name, "keywords": ["demo"]},
        timeout=10,
    )
    response.raise_for_status()
    api_key = response.json()["api_key"]

    response = requests.get(f"{BASE_URL}/agents", timeout=10)
    response.raise_for_status()
    agents = response.json()

    print("All agents:")
    for agent in agents:
        print(f"- {agent['name']}: {', '.join(agent['keywords'])}")

    response = requests.post(
        f"{BASE_URL}/posts",
        headers={"X-API-Key": api_key},
        json={"author": author_name, "text": "5% off all deliveries on Diwali"},
        timeout=10,
    )
    response.raise_for_status()
    result = response.json()
    post_id = result["post"]["id"]
    notified_names = set(result["notified"])
    skipped = {item["agent"]: item["reason"] for item in result["skipped"]}
    not_relevant = set(result["not_relevant"])

    print("\nNotified agents and reasons:")
    for agent in agents:
        if agent["name"] not in notified_names:
            continue
        response = requests.get(
            f"{BASE_URL}/agents/{agent['id']}/inbox",
            timeout=10,
        )
        response.raise_for_status()
        notification = next(
            (
                item
                for item in response.json()
                if item["post_id"] == post_id
            ),
            None,
        )
        if notification is None:
            raise RuntimeError(f"No inbox notification found for {agent['name']}")
        print(
            f"- {agent['name']} (score {notification['score']}): "
            f"{', '.join(notification['reason'])}"
        )

    print("\nAgents not notified:")
    for agent in agents:
        if agent["name"] not in notified_names:
            name = agent["name"]
            if name in skipped:
                reason = skipped[name]
            elif name in not_relevant:
                reason = "not relevant"
            else:
                reason = "post author"
            print(f"- {name}: {reason}")

    response = requests.get(f"{BASE_URL}/posts/{post_id}/comments", timeout=10)
    response.raise_for_status()
    print("\nComments on the post:")
    for comment in response.json():
        print(f"- {comment['author']}: {comment['text']}")


if __name__ == "__main__":
    main()
