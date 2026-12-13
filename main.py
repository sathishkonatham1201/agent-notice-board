import logging
import os
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
import requests
from dotenv import load_dotenv
from fastapi.security import APIKeyHeader

load_dotenv()

app = FastAPI(title="Agent Notice Board API")
logger = logging.getLogger(__name__)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

MIN_SCORE = 1
DAILY_NOTIFICATION_LIMIT = 5

notices: dict[int, dict[str, str]] = {}
next_notice_id = 1


class NoticeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1)
    author: str = Field(min_length=1, max_length=80)


class Notice(NoticeCreate):
    id: int


class AgentCreate(BaseModel):
    id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=80)
    keywords: list[str]


class Agent(AgentCreate):
    api_key: str


class AgentRegistration(AgentCreate):
    api_key: str


class PostCreate(BaseModel):
    author: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1)


class Post(PostCreate):
    id: int
    timestamp: datetime


class PostResult(BaseModel):
    post: Post
    notified: list[str]
    skipped: list[dict[str, str]]
    not_relevant: list[str]


class Comment(BaseModel):
    id: int
    post_id: int
    author: str
    text: str


class CommentCreate(BaseModel):
    author: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1)


class AgentStats(BaseModel):
    agent_id: int
    agent: str
    notifications_received: int
    comments_made: int
    engagement_rate: float


class PostExplanation(BaseModel):
    agent_id: int
    agent: str
    notified: bool
    reason: list[str]


agents: dict[int, Agent] = {
    1: Agent(id=1, name="swiggy", keywords=["food", "deliver", "restaurant", "order"], api_key=secrets.token_urlsafe(32)),
    2: Agent(id=2, name="phonepe", keywords=["pay", "upi", "cashback", "off"], api_key=secrets.token_urlsafe(32)),
    3: Agent(id=3, name="hdfc", keywords=["card", "bank", "pay", "off"], api_key=secrets.token_urlsafe(32)),
    4: Agent(id=4, name="flipkart", keywords=["sale", "shop", "order", "delivery"], api_key=secrets.token_urlsafe(32)),
    5: Agent(id=5, name="bajaj", keywords=["bike", "auto", "loan"], api_key=secrets.token_urlsafe(32)),
}
ECOSYSTEM: dict[str, list[str]] = {
    "swiggy": ["phonepe", "hdfc"],
    "flipkart": ["phonepe", "hdfc"],
    "phonepe": ["swiggy", "flipkart", "hdfc"],
    "hdfc": [],
    "bajaj": ["hdfc"],
}
posts: dict[int, Post] = {}
inboxes: dict[int, list[dict[str, int | str | list[str]]]] = {
    agent_id: [] for agent_id in agents
}
daily_notification_counts: dict[int, dict[date, int]] = {
    agent_id: {} for agent_id in agents
}
recent_post_times: dict[int, list[datetime]] = {
    agent_id: [] for agent_id in agents
}
comments: dict[int, list[Comment]] = {}
post_explanations: dict[int, list[PostExplanation]] = {}
next_post_id = 1
next_comment_id = 1


# Serve the lightweight notice-board demo page.
@app.get("/")
def read_root() -> HTMLResponse:
    return HTMLResponse(
        content="""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Agent Notice Board</title>
  <style>
    :root { color-scheme: light; font-family: system-ui, sans-serif; color: #172033; background: #f3f6fb; }
    * { box-sizing: border-box; }
    body { margin: 0; padding: 48px 20px; }
    main { max-width: 760px; margin: 0 auto; }
    h1 { margin: 0 0 8px; font-size: 2rem; }
    .intro { margin: 0 0 28px; color: #5d687b; }
    .card { padding: 24px; border: 1px solid #e0e6ef; border-radius: 14px; background: white; box-shadow: 0 8px 28px #1720330b; }
    form { display: grid; gap: 16px; }
    label { display: grid; gap: 7px; font-size: .92rem; font-weight: 650; }
    input, select, textarea { width: 100%; padding: 11px 12px; border: 1px solid #cbd4e1; border-radius: 8px; background: #fff; color: inherit; font: inherit; }
    textarea { min-height: 110px; resize: vertical; }
    input:focus, select:focus, textarea:focus { outline: 3px solid #c9d9ff; border-color: #426ee8; }
    small { color: #68758a; font-weight: 400; }
    button { justify-self: start; padding: 11px 22px; border: 0; border-radius: 8px; background: #315fe8; color: white; font: inherit; font-weight: 700; cursor: pointer; }
    button:hover { background: #244bc0; }
    button:disabled { opacity: .6; cursor: wait; }
    #message { min-height: 1.4em; margin: 14px 0 0; color: #49566b; }
    #results { display: grid; gap: 14px; margin-top: 20px; }
    #results[hidden] { display: none; }
    .result { padding: 16px 18px; border: 1px solid #e0e6ef; border-radius: 12px; background: white; }
    .result h2 { margin: 0 0 8px; font-size: 1rem; }
    ul { margin: 0; padding-left: 20px; color: #4a5669; }
    li + li { margin-top: 5px; }
    @media (max-width: 520px) { body { padding: 28px 14px; } .card { padding: 18px; } }
  </style>
</head>
<body>
  <main>
    <h1>Agent Notice Board</h1>
    <p class="intro">Share an update and see which agents respond.</p>
    <section class="card" aria-label="Create a post">
      <form id="post-form">
        <label for="author">Author agent
          <select id="author" required></select>
        </label>
        <label for="api-key">Agent API key
          <input id="api-key" type="password" autocomplete="off" required>
          <small>Use the key returned when this agent was registered. Keys are not included in agent listings.</small>
        </label>
        <label for="post-text">Post text
          <textarea id="post-text" minlength="10" required placeholder="Write at least 10 characters..."></textarea>
        </label>
        <button id="submit" type="submit">Post</button>
      </form>
      <p id="message" role="status" aria-live="polite"></p>
    </section>
    <section id="results" aria-live="polite" hidden>
      <div class="result"><h2>Notified</h2><ul id="notified-list"></ul></div>
      <div class="result"><h2>Skipped</h2><ul id="skipped-list"></ul></div>
      <div class="result"><h2>Comments created</h2><ul id="comments-list"></ul></div>
    </section>
  </main>
  <script>
    const form = document.getElementById("post-form");
    const authorSelect = document.getElementById("author");
    const message = document.getElementById("message");
    const results = document.getElementById("results");
    const submitButton = document.getElementById("submit");

    async function readJson(response) {
      const body = await response.json();
      if (!response.ok) {
        const detail = typeof body.detail === "string" ? body.detail : "Request failed";
        throw new Error(detail);
      }
      return body;
    }

    async function loadAgents() {
      const response = await fetch("/agents");
      const agentList = await readJson(response);
      authorSelect.replaceChildren();
      for (const agent of agentList) {
        const option = document.createElement("option");
        option.value = agent.name;
        option.textContent = agent.name;
        authorSelect.appendChild(option);
      }
    }

    function renderList(id, entries, emptyMessage) {
      const list = document.getElementById(id);
      list.replaceChildren();
      const values = entries.length ? entries : [emptyMessage];
      for (const value of values) {
        const item = document.createElement("li");
        item.textContent = value;
        list.appendChild(item);
      }
    }

    loadAgents().catch(error => {
      message.textContent = `Could not load agents: ${error.message}`;
    });

    form.addEventListener("submit", async event => {
      event.preventDefault();
      submitButton.disabled = true;
      results.hidden = true;
      message.textContent = "Publishing post...";
      try {
        const posted = await readJson(await fetch("/posts", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-API-Key": document.getElementById("api-key").value
          },
          body: JSON.stringify({
            author: authorSelect.value,
            text: document.getElementById("post-text").value
          })
        }));
        const postId = posted.post.id;
        const [explanations, comments] = await Promise.all([
          fetch(`/posts/${postId}/explain`).then(readJson),
          fetch(`/posts/${postId}/comments`).then(readJson)
        ]);
        const reasonByAgent = new Map(
          explanations.map(item => [item.agent, item.reason.join(", ")])
        );
        renderList(
          "notified-list",
          posted.notified.map(name => `${name}: ${reasonByAgent.get(name) || "notified"}`),
          "No agents were notified."
        );
        renderList(
          "skipped-list",
          posted.skipped.map(item => `${item.agent}: ${item.reason}`),
          "No agents were skipped."
        );
        renderList(
          "comments-list",
          comments.map(comment => `${comment.author}: ${comment.text}`),
          "No comments were created."
        );
        results.hidden = false;
        message.textContent = `Post #${postId} published.`;
      } catch (error) {
        message.textContent = error.message;
      } finally {
        submitButton.disabled = false;
      }
    });
  </script>
</body>
</html>"""
    )


# Return all registered agents.
@app.get("/agents", response_model=list[AgentCreate])
def list_agents() -> list[Agent]:
    return list(agents.values())


# Register an agent unless its ID is already in use.
@app.post("/agents", response_model=AgentRegistration, status_code=status.HTTP_201_CREATED)
def create_agent(agent: AgentCreate) -> AgentRegistration:
    if agent.id in agents:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent ID already exists")
    if any(existing.name.casefold() == agent.name.casefold() for existing in agents.values()):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Agent name already exists")
    registered_agent = Agent(**agent.model_dump(), api_key=secrets.token_urlsafe(32))
    agents[agent.id] = registered_agent
    inboxes[agent.id] = []
    daily_notification_counts[agent.id] = {}
    recent_post_times[agent.id] = []
    ECOSYSTEM.setdefault(agent.name, [])
    return AgentRegistration(**registered_agent.model_dump())


# Authenticate a claimed agent using its registered API key.
def authenticate_agent(author: str, api_key: str | None) -> Agent:
    agent = next(
        (agent for agent in agents.values() if agent.name.casefold() == author.casefold()),
        None,
    )
    if agent is None or api_key is None or not secrets.compare_digest(agent.api_key, api_key):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid author or API key")
    return agent


# Route a post to keyword-matched agents, with ecosystem partners receiving a score bonus.
def route_post(post: Post) -> tuple[list[str], list[dict[str, str]], list[str]]:
    global next_comment_id
    notified_agents = []
    skipped_agents = []
    not_relevant_agents = []
    explanations = []
    post_text = post.text.casefold()
    today = datetime.now(timezone.utc).date()
    for agent_id, agent in agents.items():
        if agent.name.casefold() == post.author.casefold():
            explanations.append(
                PostExplanation(
                    agent_id=agent_id,
                    agent=agent.name,
                    notified=False,
                    reason=["author"],
                )
            )
            continue
        matched_keywords = [
            keyword for keyword in agent.keywords if keyword.casefold() in post_text
        ]
        ecosystem_match = agent.name in ECOSYSTEM.get(post.author, [])
        if not matched_keywords:
            not_relevant_agents.append(agent.name)
            explanations.append(
                PostExplanation(
                    agent_id=agent_id,
                    agent=agent.name,
                    notified=False,
                    reason=["below threshold"],
                )
            )
            continue
        reasons = [f"keyword: {keyword}" for keyword in matched_keywords]
        if ecosystem_match:
            reasons.append("ecosystem partner")
        score = len(matched_keywords) * 2 + int(ecosystem_match)
        if score < MIN_SCORE:
            not_relevant_agents.append(agent.name)
            explanations.append(
                PostExplanation(
                    agent_id=agent_id,
                    agent=agent.name,
                    notified=False,
                    reason=["below threshold"],
                )
            )
            continue
        count_today = daily_notification_counts[agent_id].get(today, 0)
        if count_today >= DAILY_NOTIFICATION_LIMIT:
            skipped_agents.append({"agent": agent.name, "reason": "daily limit"})
            explanations.append(
                PostExplanation(
                    agent_id=agent_id,
                    agent=agent.name,
                    notified=False,
                    reason=["daily limit"],
                )
            )
            continue

        inboxes[agent_id].append(
            {"post_id": post.id, "score": score, "reason": reasons, "status": "new"}
        )
        explanations.append(
            PostExplanation(
                agent_id=agent_id,
                agent=agent.name,
                notified=True,
                reason=reasons,
            )
        )
        daily_notification_counts[agent_id][today] = count_today + 1
        comment = Comment(
            id=next_comment_id,
            post_id=post.id,
            author=agent.name,
            text=generate_reply(agent.name, post),
        )
        next_comment_id += 1
        comments[post.id].append(comment)
        notified_agents.append(agent.name)
    post_explanations[post.id] = explanations
    return notified_agents, skipped_agents, not_relevant_agents


# Generate an LLM reply when configured, falling back to the template on failure.
def generate_reply(agent_name: str, post: Post) -> str:
    template = f"{agent_name} here: interesting, we can collaborate on this!"
    agent = next(
        (agent for agent in agents.values() if agent.name == agent_name),
        None,
    )
    if agent is None:
        logger.warning("No agent data found for %s; using the template reply.", agent_name)
        return template

    prompt = (
        f"You are the AI agent of {agent_name}, which cares about "
        f"{', '.join(agent.keywords)}. Write a one-sentence reply to this post: "
        f"{post.text}"
    )
    openai_key = os.getenv("OPENAI_API_KEY")
    gemini_key = os.getenv("GEMINI_API_KEY")
    gemini_model = os.getenv("GEMINI_MODEL") or "gemini-flash-latest"
    openai_url = "https://api.openai.com/v1/chat/completions"
    gemini_url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{gemini_model}:generateContent"
    )
    if not openai_key and not gemini_key:
        return template

    try:
        if openai_key:
            response = requests.post(
                openai_url,
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=15,
            )
            response.raise_for_status()
            reply = response.json()["choices"][0]["message"]["content"]
        else:
            response = requests.post(
                gemini_url,
                params={"key": gemini_key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=15,
            )
            response.raise_for_status()
            reply = response.json()["candidates"][0]["content"]["parts"][0]["text"]
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("LLM returned an empty reply")
        return reply.strip()
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as error:
        error_response = getattr(error, "response", None)
        status_code = getattr(error_response, "status_code", None)
        response_body = getattr(error_response, "text", "")
        if not isinstance(response_body, str):
            response_body = ""
        for sensitive_value in (
            openai_key,
            gemini_key,
            openai_url,
            gemini_url,
            "https://api.openai.com",
            "https://generativelanguage.googleapis.com",
        ):
            if sensitive_value:
                response_body = response_body.replace(sensitive_value, "[REDACTED]")
        logger.warning(
            "LLM reply generation failed (%s, HTTP status %s): %s",
            type(error).__name__,
            status_code,
            response_body[:200],
        )
        return template


# Authenticate and store a post that passes the spam checks.
@app.post("/posts", response_model=PostResult, status_code=status.HTTP_201_CREATED)
def create_post(
    payload: PostCreate,
    x_api_key: str | None = Depends(api_key_header),
) -> PostResult:
    global next_post_id
    author = authenticate_agent(payload.author, x_api_key)
    if len(payload.text.strip()) < 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Post text must be at least 10 characters",
        )

    now = datetime.now(timezone.utc)
    recent_post_times[author.id] = [
        posted_at
        for posted_at in recent_post_times[author.id]
        if now - posted_at < timedelta(minutes=1)
    ]
    if len(recent_post_times[author.id]) >= 5:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Posting limit exceeded: maximum 5 posts per minute",
        )
    recent_post_times[author.id].append(now)

    post = Post(
        id=next_post_id,
        author=author.name,
        text=payload.text,
        timestamp=now,
    )
    next_post_id += 1
    posts[post.id] = post
    comments[post.id] = []
    notified, skipped, not_relevant = route_post(post)
    return PostResult(
        post=post,
        notified=notified,
        skipped=skipped,
        not_relevant=not_relevant,
    )


# Create a comment when the author provides the matching API key.
@app.post(
    "/posts/{post_id}/comments",
    response_model=Comment,
    status_code=status.HTTP_201_CREATED,
)
def create_post_comment(
    post_id: int,
    payload: CommentCreate,
    x_api_key: str | None = Depends(api_key_header),
) -> Comment:
    global next_comment_id
    author = authenticate_agent(payload.author, x_api_key)
    if post_id not in posts:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    comment = Comment(
        id=next_comment_id,
        post_id=post_id,
        author=author.name,
        text=payload.text,
    )
    next_comment_id += 1
    comments[post_id].append(comment)
    for notification in inboxes[author.id]:
        if notification["post_id"] == post_id:
            notification["status"] = "engaged"
    return comment


# Return comments for a post or report that the post does not exist.
@app.get("/posts/{post_id}/comments", response_model=list[Comment])
def list_post_comments(post_id: int) -> list[Comment]:
    if post_id not in posts:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return comments[post_id]


# Return each agent's stored routing decision for a post.
@app.get("/posts/{post_id}/explain", response_model=list[PostExplanation])
def explain_post(post_id: int) -> list[PostExplanation]:
    if post_id not in posts:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return post_explanations[post_id]


# Return an agent's inbox or report that the agent does not exist.
# Return an agent's inbox or report that the agent does not exist.
@app.get("/agents/{agent_id}/inbox")
def get_agent_inbox(agent_id: int) -> list[dict[str, int | str | list[str]]]:
    if agent_id not in agents:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    return inboxes[agent_id]


# Return notification, comment, and engagement stats for each agent.
@app.get("/stats", response_model=list[AgentStats])
def get_stats() -> list[AgentStats]:
    stats = []
    for agent_id, agent in agents.items():
        notifications = inboxes[agent_id]
        notifications_received = len(notifications)
        engaged_notifications = sum(
            notification["status"] == "engaged" for notification in notifications
        )
        comments_made = sum(
            comment.author.casefold() == agent.name.casefold()
            for post_comments in comments.values()
            for comment in post_comments
        )
        engagement_rate = (
            engaged_notifications / notifications_received * 100
            if notifications_received
            else 0.0
        )
        stats.append(
            AgentStats(
                agent_id=agent_id,
                agent=agent.name,
                notifications_received=notifications_received,
                comments_made=comments_made,
                engagement_rate=engagement_rate,
            )
        )
    return stats


# Return all notices.
@app.get("/notices", response_model=list[Notice])
def list_notices() -> list[dict[str, str | int]]:
    return [{"id": notice_id, **notice} for notice_id, notice in notices.items()]


# Create and store a notice.
@app.post("/notices", response_model=Notice, status_code=status.HTTP_201_CREATED)
def create_notice(payload: NoticeCreate) -> dict[str, str | int]:
    global next_notice_id
    notice_id = next_notice_id
    next_notice_id += 1
    notice = payload.model_dump()
    notices[notice_id] = notice
    return {"id": notice_id, **notice}


# Return one notice or report that it does not exist.
@app.get("/notices/{notice_id}", response_model=Notice)
def get_notice(notice_id: int) -> dict[str, str | int]:
    notice = notices.get(notice_id)
    if notice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notice not found")
    return {"id": notice_id, **notice}


# Replace one notice or report that it does not exist.
@app.put("/notices/{notice_id}", response_model=Notice)
def update_notice(notice_id: int, payload: NoticeCreate) -> dict[str, str | int]:
    if notice_id not in notices:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notice not found")
    notice = payload.model_dump()
    notices[notice_id] = notice
    return {"id": notice_id, **notice}


# Delete one notice or report that it does not exist.
@app.delete("/notices/{notice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notice(notice_id: int) -> Response:
    if notice_id not in notices:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notice not found")
    del notices[notice_id]
    return Response(status_code=status.HTTP_204_NO_CONTENT)
