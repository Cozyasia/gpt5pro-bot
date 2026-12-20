import asyncio
import unittest

from neyrobot_prod import vocal_separation as vs

UPLOADED = {"code": "success", "data": {"status": "complete", "data": [
    {"id": "clip-up", "title": "my song", "status": "complete", "audio_url": "https://cdn/x.mp3"}]}}
STEMS = {"code": "success", "data": {"status": "complete", "data": [
    {"id": "s1", "title": "vocal stem (Drums)", "status": "complete", "audio_url": "https://cdn/d.mp3",
     "metadata": {"stem_type_group_name": "Drums"}},
    {"id": "s2", "title": "vocal stem (Backing Vocals)", "status": "complete", "audio_url": "https://cdn/b.mp3",
     "metadata": {"stem_type_group_name": "Backing Vocals"}},
    {"id": "s3", "title": "vocal stem (Vocals)", "status": "complete", "audio_url": "https://cdn/v.mp3",
     "metadata": {"stem_type_group_name": "Vocals"}},
]}}


class Clock:
    def __init__(self): self.t = 0.0
    def now(self): return self.t
    async def sleep(self, s): self.t += s


def run(coro): return asyncio.run(coro)


class ParseTest(unittest.TestCase):
    def test_task_id_shapes(self):
        self.assertEqual(vs.task_id_from({"code": "success", "data": "abc"}), "abc")
        self.assertEqual(vs.task_id_from({"data": {"task_id": "t1"}}), "t1")
        self.assertEqual(vs.task_id_from({"id": "t2", "clips": []}), "t2")
        self.assertEqual(vs.task_id_from({}), "")

    def test_picks_lead_vocals_not_backing(self):
        self.assertEqual(vs.vocal_stem_url(STEMS), "https://cdn/v.mp3")
        self.assertEqual(vs.uploaded_clip_id(UPLOADED), "clip-up")

    def test_title_suffix_used_when_metadata_missing(self):
        reply = {"data": [{"id": "a", "title": "song (Drums)", "audio_url": "https://cdn/d.mp3"},
                          {"id": "b", "title": "vocal song (Vocals)", "audio_url": "https://cdn/v.mp3"}]}
        self.assertEqual(vs.vocal_stem_url(reply), "https://cdn/v.mp3")

    def test_stem_payload_follows_documented_fields(self):
        p = vs.stem_payload("task-up", "clip-up")
        self.assertEqual((p["task"], p["mv"], p["continue_clip_id"], p["task_id"]), ("gen_stem", "chirp-auk", "clip-up", "task-up"))

    def test_duration_guard(self):
        self.assertTrue(vs.duration_matches(30.0, 30.4))
        self.assertFalse(vs.duration_matches(30.0, 31.0))
        self.assertFalse(vs.duration_matches(30.0, 0.0))

    def test_describe_has_no_urls(self):
        self.assertNotIn("https://", vs.describe(STEMS))


class FlowTest(unittest.TestCase):
    def _fakes(self, stem_reply=STEMS):
        posts, saved = [], {}

        async def post(path, payload):
            posts.append(path)
            return {"code": "success", "data": "up-1" if path == vs.UPLOAD_PATH else "stem-1"}

        async def fetch(task_id):
            return UPLOADED if task_id == "up-1" else stem_reply
        return posts, saved, post, fetch

    def test_full_flow_sends_each_create_once(self):
        posts, saved, post, fetch = self._fakes()
        c = Clock()
        url = run(vs.separate_vocals(post=post, fetch=fetch, audio_url="https://x/a.mp3", tasks={},
                                     on_task=saved.__setitem__, sleep=c.sleep, now=c.now))
        self.assertEqual(url, "https://cdn/v.mp3")
        self.assertEqual(posts, [vs.UPLOAD_PATH, vs.SUBMIT_PATH])
        self.assertEqual(saved, {"upload": "up-1", "stem": "stem-1"})

    def test_restart_with_saved_stem_task_never_posts(self):
        posts, saved, post, fetch = self._fakes()
        c = Clock()
        url = run(vs.separate_vocals(post=post, fetch=fetch, audio_url="u", tasks={"upload": "up-1", "stem": "stem-1"},
                                     on_task=saved.__setitem__, sleep=c.sleep, now=c.now))
        self.assertEqual(url, "https://cdn/v.mp3")
        self.assertEqual(posts, [])

    def test_restart_with_saved_upload_only_submits_stem_once(self):
        posts, saved, post, fetch = self._fakes()
        c = Clock()
        run(vs.separate_vocals(post=post, fetch=fetch, audio_url="u", tasks={"upload": "up-1"},
                               on_task=saved.__setitem__, sleep=c.sleep, now=c.now))
        self.assertEqual(posts, [vs.SUBMIT_PATH])

    def test_stem_never_ready_times_out_without_resubmitting(self):
        posts, saved, post, fetch = self._fakes(stem_reply={"data": {"status": "running", "data": []}})
        c = Clock()
        url = run(vs.separate_vocals(post=post, fetch=fetch, audio_url="u", tasks={},
                                     on_task=saved.__setitem__, sleep=c.sleep, now=c.now))
        self.assertEqual(url, "")
        self.assertEqual(posts, [vs.UPLOAD_PATH, vs.SUBMIT_PATH])

    def test_failed_upload_returns_empty(self):
        async def post(path, payload): return {}
        async def fetch(task_id): return {}
        c = Clock()
        self.assertEqual(run(vs.separate_vocals(post=post, fetch=fetch, audio_url="u", tasks={},
                                                on_task=lambda *a: None, sleep=c.sleep, now=c.now)), "")


if __name__ == "__main__":
    unittest.main()
