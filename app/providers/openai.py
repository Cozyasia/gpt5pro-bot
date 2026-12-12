class OpenAITextClient:
    def __init__(self, client, model: str, timeout_s: float = 90.0):
        self.client = client
        self.model = model
        self.timeout_s = timeout_s

    def generate(self, prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            timeout=self.timeout_s,
        )
        return response.choices[0].message.content or ""

    def generate_with_system(self, prompt: str, system_prompt: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            timeout=self.timeout_s,
        )
        return response.choices[0].message.content or ""


class OpenAIVisionClient:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def generate(self, prompt: str, image_b64: str, mime_type: str) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{image_b64}"},
                        },
                    ],
                }
            ],
        )
        return response.choices[0].message.content or ""


class OpenAIImageClient:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def generate(self, prompt: str) -> dict:
        response = self.client.images.generate(model=self.model, prompt=prompt, size="1024x1024", n=1)
        image = response.data[0]
        return {"url": getattr(image, "url", None), "revised_prompt": getattr(image, "revised_prompt", None)}
