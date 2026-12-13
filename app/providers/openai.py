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


    def generate_dialogue(self,prompt,system_prompt,context):
        response=self.client.chat.completions.create(
            model=self.model,
            messages=[{"role":"system","content":system_prompt},*context,{"role":"user","content":prompt}],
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


# Fixed image parameters make the operation auditable and eliminate auto-quality
# ambiguity. The replacement model is opt-in via the existing configuration.
IMAGE_SIZE = "1024x1024"
IMAGE_QUALITY = "medium"
IMAGE_COMPLEXITY = "low"
IMAGE_REPLACEMENT_MODEL = "gpt-image-2.6-flare"
MAX_IMAGE_BYTES = 12 * 1024 * 1024


def normalize_generated_image(image):
    import base64
    import io
    from urllib.parse import urlsplit
    from PIL import Image

    encoded = getattr(image, "b64_json", None)
    if isinstance(encoded, str) and encoded:
        if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
            raise ValueError("Image exceeds delivery limit")
        try:
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                fmt = im.format
                if fmt not in {"PNG", "JPEG", "WEBP"} or not 1 <= im.width * im.height <= 4096 * 4096:
                    raise ValueError("Invalid generated image")
                im.verify()
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Invalid generated image") from exc
        return "data:image/" + {"PNG":"png","JPEG":"jpeg","WEBP":"webp"}[fmt] + ";base64," + encoded
    url = getattr(image, "url", None)
    if isinstance(url, str):
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password:
            return url
    raise ValueError("Image provider returned no deliverable image")


class OpenAIImageClient:
    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def request_image(self, prompt, reference_path=None, mime_type=None):
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 4000:
            raise ValueError("Describe the image in up to 4000 characters")
        options = {}
        if self.model.startswith("gpt-image-"):
            options["extra_body"] = {"quality":IMAGE_QUALITY,"output_format":"png"}
            if self.model.startswith("gpt-image-2.6-"):
                options["extra_body"]["complexity"] = IMAGE_COMPLEXITY
        # The installed SDK predates current image models. extra_body passes
        # newer documented fields without silently dropping them.
        api = self.client.with_options(max_retries=0) if hasattr(self.client,"with_options") else self.client
        if reference_path:
            from pathlib import Path
            from app.providers.selfie import verified_image
            p = Path(reference_path)
            if not p.is_file() or p.stat().st_size > MAX_IMAGE_BYTES:
                raise ValueError("Invalid reference image")
            data, actual_mime = verified_image(p.read_bytes())
            if mime_type and actual_mime != mime_type:
                raise ValueError("Reference MIME mismatch")
            if not self.model.startswith("gpt-image-"):
                raise ValueError("This model does not support reference editing")
            ext = {"image/png":"png","image/jpeg":"jpg","image/webp":"webp"}[actual_mime]
            return api.images.edit(model=self.model, image=("reference."+ext,data,actual_mime),
                prompt=prompt.strip(),size=IMAGE_SIZE,n=1,**options)
        return api.images.generate(model=self.model, prompt=prompt.strip(), size=IMAGE_SIZE, n=1, **options)

    @staticmethod
    def _result(response):
        if not response.data or len(response.data) != 1:
            raise ValueError("Image provider returned no single image")
        image = response.data[0]
        return {"url":normalize_generated_image(image), "revised_prompt":getattr(image,"revised_prompt",None)}

    def generate(self, prompt: str) -> dict:
        response = self.request_image(prompt)
        from app.services.image_usage import record
        record("openai",self.model,"create",response)
        return self._result(response)

    def edit(self, prompt: str, reference_path: str, mime_type: str) -> dict:
        response = self.request_image(prompt, reference_path, mime_type)
        from app.services.image_usage import record
        record("openai",self.model,"edit",response)
        return self._result(response)
