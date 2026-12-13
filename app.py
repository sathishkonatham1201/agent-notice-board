import html
from datetime import datetime, timedelta, timezone

import gradio as gr

import main

import spaces
import spaces
import gradio as gr


@spaces.GPU
def _gpu_placeholder():
    # Only here to satisfy ZeroGPU's startup check on the free tier.
    return None

# This placeholder only exists to satisfy ZeroGPU on the free tier; it is not part of the UI.
@spaces.GPU
def _gpu_placeholder():
    return None


def post_to_board(
    author: str,
    text: str,
) -> tuple[list[list[str | int]], str, str]:
    try:
        selected_agent = next(
            (
                agent
                for agent in main.agents.values()
                if agent.name.casefold() == author.casefold()
            ),
            None,
        )
        if selected_agent is None:
            raise ValueError(f"Unknown author: {author}")

        payload = main.PostCreate(author=selected_agent.name, text=text)
        if len(payload.text.strip()) < 10:
            raise ValueError("Post text must be at least 10 characters")

        now = datetime.now(timezone.utc)
        main.recent_post_times[selected_agent.id] = [
            posted_at
            for posted_at in main.recent_post_times[selected_agent.id]
            if now - posted_at < timedelta(minutes=1)
        ]
        if len(main.recent_post_times[selected_agent.id]) >= 5:
            raise ValueError(
                "Posting limit exceeded: maximum 5 posts per minute"
            )
        main.recent_post_times[selected_agent.id].append(now)

        post = main.Post(
            id=main.next_post_id,
            author=payload.author,
            text=payload.text,
            timestamp=now,
        )
        main.next_post_id += 1
        main.posts[post.id] = post
        main.comments[post.id] = []
        notified, skipped, not_relevant = main.route_post(post)
        skipped += [
            {"agent": agent, "reason": "not relevant"}
            for agent in not_relevant
        ]

        explanations = {
            explanation.agent: explanation
            for explanation in main.post_explanations[post.id]
        }
        notified_rows = []
        for agent_name in notified:
            agent = next(
                agent for agent in main.agents.values() if agent.name == agent_name
            )
            notification = next(
                notification
                for notification in main.inboxes[agent.id]
                if notification["post_id"] == post.id
            )
            notified_rows.append(
                [
                    agent_name,
                    notification["score"],
                    ", ".join(explanations[agent_name].reason),
                ]
            )
        post_comments = main.list_post_comments(post.id)

        return (
            notified_rows,
            "\n".join(
                f"- {html.escape(item['agent'])}: {html.escape(item['reason'])}"
                for item in skipped
            ),
            "\n".join(
                f"{comment.author}: {comment.text}" for comment in post_comments
            )
            if notified_rows
            else "No relevant agents for this post",
        )
    except Exception as error:
        main.logger.error(
            "Gradio post handler failed (%s)",
            type(error).__name__,
        )
        return [], "", "Unable to post. Please try again."


with gr.Blocks(title="Agent Notice Board") as demo:
    gr.Markdown("# Agent Notice Board")
    gr.Markdown("Post a message, route it to relevant agents, and see their responses.")

    author = gr.Dropdown(
        choices=[agent.name for agent in main.agents.values()],
        label="Author",
        value=next(iter(main.agents.values())).name,
    )
    text = gr.Textbox(label="Post", placeholder="Write a post...", lines=3)
    gr.Examples(
        examples=[
            ["swiggy", "Diwali offer: 5% off food delivery orders."],
            ["hdfc", "HDFC credit card offer: get cashback on your next purchase."],
            ["bajaj", "Bajaj Auto loan offer: low-interest financing for your next bike."],
        ],
        inputs=[author, text],
    )
    post_button = gr.Button("Post")

    with gr.Row():
        notified = gr.Dataframe(
            headers=["Agent", "Score", "Reason"],
            datatype=["str", "number", "str"],
            label="Notified",
            interactive=False,
        )
        skipped = gr.Markdown(label="Skipped")
        post_comments = gr.Textbox(label="Comments", lines=5, interactive=False)

    post_button.click(
        fn=post_to_board,
        inputs=[author, text],
        outputs=[notified, skipped, post_comments],
    )


if __name__ == "__main__":
    demo.launch(theme=gr.themes.Soft())

