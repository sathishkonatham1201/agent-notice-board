import html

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
    selected_agent = next(
        (agent for agent in main.agents.values() if agent.name == author),
        None,
    )
    if selected_agent is None:
        raise ValueError(f"Unknown author: {author}")

    result = main.create_post(
        main.PostCreate(author=author, text=text),
        x_api_key=selected_agent.api_key,
    )
    skipped = result.skipped + [
        {"agent": agent, "reason": "not relevant"}
        for agent in result.not_relevant
    ]
    explanations = {
        explanation.agent: explanation
        for explanation in main.post_explanations[result.post.id]
    }
    notified_rows = []
    for agent_name in result.notified:
        agent = next(agent for agent in main.agents.values() if agent.name == agent_name)
        notification = next(
            notification
            for notification in main.inboxes[agent.id]
            if notification["post_id"] == result.post.id
        )
        notified_rows.append(
            [
                agent_name,
                notification["score"],
                ", ".join(explanations[agent_name].reason),
            ]
        )
    post_comments = main.list_post_comments(result.post.id)

    return (
        notified_rows,
        "\n".join(
            f"- {html.escape(item['agent'])}: {html.escape(item['reason'])}"
            for item in skipped
        ),
        "\n".join(
            f"{comment.author}: {comment.text}" for comment in post_comments
        ),
    )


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

app = gr.mount_gradio_app(main.app, demo, path="/gradio")


if __name__ == "__main__":
    demo.launch()
