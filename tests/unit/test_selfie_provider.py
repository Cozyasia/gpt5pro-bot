from pathlib import Path

from app.providers.base import ProviderRequest
from app.providers.selfie import SelfieProvider, build_selfie_prompt
from app.services.tasks import TaskService
from app.db import Database
from app.models import TaskState
from app.workers.tasks import run_generation_task


class FakeSelfieClient:
    available = True

    def generate(self, image_bytes: bytes, prompt: str, mime_type: str = "image/jpeg"):
        assert image_bytes == b"reference"
        assert "Preserve the user's face identity" in prompt
        return b"generated-image", "image/png"


def test_selfie_prompt_keeps_scene_and_safety_context():
    prompt = build_selfie_prompt("селфи с актёром на красной дорожке", "movie")

    assert "red-carpet" in prompt
    assert "селфи с актёром" in prompt
    assert "not documentary" in prompt


def test_selfie_provider_writes_private_result_file(tmp_path: Path):
    reference = tmp_path / "reference.jpg"
    output = tmp_path / "generated" / "task.png"
    reference.write_bytes(b"reference")
    provider = SelfieProvider(FakeSelfieClient(), provider_name="fake-selfie")

    result = provider.create(ProviderRequest("selfie", {
        "reference_path": str(reference),
        "output_path": str(output),
        "mime_type": "image/jpeg",
        "prompt": "селфи с актёром",
        "preset": "movie",
    }))

    assert output.read_bytes() == b"generated-image"
    assert result.output["mime_type"] == "image/png"


def test_selfie_task_can_be_completed_by_worker(tmp_path: Path):
    db = Database("sqlite+pysqlite:///:memory:")
    db.create_all()
    try:
        reference = tmp_path / "reference.jpg"
        output = tmp_path / "generated" / "worker.png"
        reference.write_bytes(b"reference")
        service = TaskService(db)
        task = service.create_task(101, "selfie", {
            "reference_path": str(reference),
            "output_path": str(output),
            "mime_type": "image/jpeg",
            "prompt": "селфи с актёром",
            "preset": "movie",
        }, "selfie-worker-1")
        service.transition(task.id, TaskState.QUEUED)

        run_generation_task(task.id, db, {"selfie": SelfieProvider(FakeSelfieClient(), "fake-selfie")})

        stored = service.get_task(task.id, user_id=101)
        assert stored.state is TaskState.COMPLETED
        assert stored.result["image_path"] == str(output)
    finally:
        db.dispose()
