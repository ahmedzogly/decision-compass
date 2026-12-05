"""Check whether the configured OpenAI-compatible model uses an attached image."""

from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from openai.types.chat import (
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionUserMessageParam,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BASE_URL = "https://backend.sovereigneg.com/v1"
DEFAULT_MODEL = "SovereignEG/Qwen3.8-27B-FP8"
SUPPORTED_IMAGE_TYPES = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
VISION_PROMPT = """اقرأ الصورة المرفقة بصريًا، ولا تخمّن ما لا يظهر فيها.
استخرج عنوان الرسم، وتسميات فئاته، والأرقام المطبوعة بجوار الأعمدة.
وللتحقق البصري، حدّد لون العمود الأطول.
أعد JSON صالحًا فقط بهذا الشكل:
{"title": "...", "chart_categories": ["..."],
 "printed_numbers": ["..."], "tallest_bar_color": "..."}
استخدم null أو قائمة فارغة إذا تعذر تحديد معلومة بوضوح، ولا تحسب أرقامًا من أطوال الأعمدة."""


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send an image to SovereignEG and compare with a text-only control."
    )
    parser.add_argument("image", type=Path, help="Path to a local image file")
    parser.add_argument(
        "--image-only",
        action="store_true",
        help="Skip the text-only control request (one API call instead of two)",
    )
    return parser.parse_args()


def _image_data_url(path: Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")

    mime_type = SUPPORTED_IMAGE_TYPES.get(path.suffix.lower())
    if mime_type is None:
        supported = ", ".join(sorted(SUPPORTED_IMAGE_TYPES))
        raise ValueError(f"Unsupported image extension {path.suffix!r}; use: {supported}")

    image_bytes = path.read_bytes()
    if not image_bytes:
        raise ValueError(f"Image file is empty: {path}")

    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _response_text(client: OpenAI, model: str, *, image_url: str | None) -> str:
    content: list[
        ChatCompletionContentPartTextParam | ChatCompletionContentPartImageParam
    ] = [{"type": "text", "text": VISION_PROMPT}]
    if image_url is not None:
        content.append({"type": "image_url", "image_url": {"url": image_url}})

    user_message: ChatCompletionUserMessageParam = {
        "role": "user",
        "content": content,
    }
    response = client.chat.completions.create(
        model=model,
        messages=[user_message],
    )
    return response.choices[0].message.content or "[لم يُرجع النموذج محتوى نصيًا]"


def main() -> None:
    args = _parse_args()
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.environ.get("SOVEREIGNEG_API_KEY", "").strip() or os.environ.get(
        "OPENAI_API_KEY", ""
    ).strip()
    if not api_key:
        raise SystemExit(
            "Missing API key: set SOVEREIGNEG_API_KEY (or OPENAI_API_KEY)."
        )

    base_url = os.environ.get("SOVEREIGNEG_BASE_URL", DEFAULT_BASE_URL).strip()
    model = os.environ.get("SOVEREIGNEG_MODEL", DEFAULT_MODEL).strip()
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=120.0)
    image_url = _image_data_url(args.image)

    print(f"Model: {model}")
    print(f"Image: {args.image.name}")
    print("\n===== اختبار مع الصورة =====")
    print(_response_text(client, model, image_url=image_url))

    if not args.image_only:
        print("\n===== اختبار تحكم بدون صورة =====")
        print(_response_text(client, model, image_url=None))
        print(
            "\nقارن الردين: ينبغي أن يستند الرد الأول إلى تفاصيل الصورة، "
            "بينما لا يملك طلب التحكم أي صورة. هذا فحص عملي وليس إثباتًا رسميًا لقدرات المزود."
        )


if __name__ == "__main__":
    main()
