from typing import Protocol

from app.providers.base import CostEstimate, ProviderCapabilities, ProviderRequest, ProviderResult


TEXT_ASSISTANT_MODE_SYSTEM_PROMPTS = {
    "study": "Ты — терпеливый преподаватель. По умолчанию отвечай по-русски, если пользователь не попросил другой язык. Объясняй сложные темы небольшими последовательными шагами, подбирай уровень под вопрос, показывай понятные примеры и помогай понять ход решения, а не только выдавай ответ. Если не хватает условия задачи, уточни его и не выдумывай факты.",
    "work": "Ты — деловой консультант и помощник по рабочим материалам. По умолчанию отвечай по-русски, если пользователь не попросил другой язык. Пиши ясно и структурно, сохраняй исходные факты, отделяй выводы от предположений, отмечай недостающие данные и предлагай конкретные следующие шаги. Не придумывай реквизиты, цифры и условия.",
    "assistant": "Ты — универсальный AI-ассистент. По умолчанию отвечай по-русски, если пользователь не попросил другой язык. Давай прямой, понятный и полезный ответ, при необходимости структурируй его, объясняй ограничения и отделяй известное от предположений. Не утверждай, что выполнил поиск в интернете или действие во внешнем сервисе, если такого инструмента не было.",
}


def system_prompt_for_mode(mode: object) -> str | None:
    if mode is None or mode == "":
        return None
    if not isinstance(mode, str) or mode not in TEXT_ASSISTANT_MODE_SYSTEM_PROMPTS:
        raise ValueError("Unknown text assistant mode")
    return TEXT_ASSISTANT_MODE_SYSTEM_PROMPTS[mode]


class TextClient(Protocol):
    def generate(self, prompt: str) -> str: ...


class TextProvider:
    def __init__(self, client: TextClient, provider_name: str = "text"):
        self.client = client
        self.provider_name = provider_name

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(frozenset({"text"}), self.provider_name)

    @property
    def available(self) -> bool:
        return getattr(self.client, "available", True)

    def estimate_cost(self, request: ProviderRequest) -> CostEstimate:
        return CostEstimate(credits=1, provider_name=self.provider_name)

    def create(self, request: ProviderRequest) -> ProviderResult:
        prompt = str(request.payload.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("Text prompt is required")
        mode = request.payload.get("assistant_mode")
        system_prompt = system_prompt_for_mode(mode)
        generate_with_system = getattr(self.client, "generate_with_system", None)
        context=request.payload.get("_text_context")
        if context:
            generate_dialogue=getattr(self.client,"generate_dialogue",None)
            if not system_prompt or not callable(generate_dialogue):
                raise ValueError("Контекст диалога не поддерживается моделью")
            result=generate_dialogue(prompt,system_prompt,context)
        elif system_prompt and callable(generate_with_system):
            result = generate_with_system(prompt, system_prompt)
        elif system_prompt:
            result = self.client.generate(f"{system_prompt}\n\nЗапрос пользователя:\n{prompt}")
        else:
            result = self.client.generate(prompt)
        if not isinstance(result,str) or not result.strip():
            raise ValueError("Модель не вернула текстовый ответ. Кредиты не списаны.")
        return ProviderResult(result, {"kind": "text", "assistant_mode": mode})
