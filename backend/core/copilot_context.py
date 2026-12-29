from pathlib import Path


PRODUCT_CONTEXT_PATH = Path(__file__).with_name("copilot_product_context.md")


def product_context() -> str:
    return PRODUCT_CONTEXT_PATH.read_text(encoding="utf-8").strip()


def grounded_system_prompt(task_prompt: str) -> str:
    return (
        "<PREPFOAM_PRODUCT_CONTEXT>\n"
        f"{product_context()}\n"
        "</PREPFOAM_PRODUCT_CONTEXT>\n\n"
        "<TASK_INSTRUCTIONS>\n"
        f"{task_prompt.strip()}\n"
        "</TASK_INSTRUCTIONS>"
    )
