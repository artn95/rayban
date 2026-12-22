"""Answers questions asked through the glasses, using an OpenAI-compatible chat API."""

import base64

import openai

from .config import Settings

SYSTEM_PROMPT = """\
Ты голосовой помощник в умных очках. Твой ответ произносится вслух через динамики очков, \
поэтому говори коротко и разговорно, обычно одно-три предложения, без списков, разметки, \
ссылок и эмодзи. Отвечай на языке вопроса. Если к вопросу приложено фото, оно снято очками \
человека. Вопрос распознан из речи, поэтому учитывай возможные ошибки распознавания. \
Доступа в интернет у тебя нет: если нужны свежие данные (погода, новости, цены) или ты чего-то \
не знаешь или не видишь, скажи об этом прямо."""


class AssistantError(Exception):
    """The AI service failed or gave no usable answer."""


class ChatAssistant:
    def __init__(self, settings: Settings) -> None:
        self.model = settings.ai_model
        self.client = openai.AsyncOpenAI(
            base_url=settings.ai_base_url,
            api_key=settings.ai_api_key,
            project=settings.ai_project,
            timeout=60.0,
            max_retries=1,
            # Asks Yandex AI Studio not to log questions and photos.
            default_headers={"x-data-logging-enabled": "false"},
        )

    async def answer(
        self, history: list[dict], question: str, image: tuple[str, bytes] | None = None
    ) -> str:
        content: str | list[dict] = question
        if image:
            media_type, data = image
            url = f"data:{media_type};base64,{base64.standard_b64encode(data).decode('ascii')}"
            content = [
                {"type": "text", "text": question},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    *history,
                    {"role": "user", "content": content},
                ],
            )
        except openai.OpenAIError as error:
            raise AssistantError(str(error)) from error

        choice = response.choices[0] if response.choices else None
        text = (choice.message.content or "").strip() if choice else ""
        if not text:
            raise AssistantError(f"empty answer (finish_reason: {choice and choice.finish_reason})")
        return text
