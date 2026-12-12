import gradio as gr

import main

import spaces

@spaces.GPU
def _gpu_placeholder():
    return None
def post_to_board(
    author: str,
    text: str,
) -> tuple[list[str], list[dict[str, str]], list[dict[str, str]]]:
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
    post_comments = main.list_post_comments(result.post.id)

    return (
        result.notified,
        skipped,
        [{"author": comment.author, "text": comment.text} for comment in post_comments],
    )


with gr.Blocks(title="Agent Notice Board") as demo:
    author = gr.Dropdown(
        choices=[agent.name for agent in main.agents.values()],
        label="Author",
        value=next(iter(main.agents.values())).name,
    )
    text = gr.Textbox(label="Post", placeholder="Write a post...", lines=3)
    post_button = gr.Button("Post")

    with gr.Row():
        notified = gr.JSON(label="Notified")
        skipped = gr.JSON(label="Skipped")
        post_comments = gr.JSON(label="Comments")

    post_button.click(
        fn=post_to_board,
        inputs=[author, text],
        outputs=[notified, skipped, post_comments],
    )

app = gr.mount_gradio_app(main.app, demo, path="/gradio")


if __name__ == "__main__":
    demo.launch()
