import tempfile
import sqlite3
import unittest
from decimal import Decimal
from pathlib import Path
from neyrobot_prod import translation_credit_ledger as ledger
from neyrobot_prod.translation_segments import plan_segments, estimate_provider_cost


def check_warmup_is_included_in_provider_limit_and_price():
    spans = plan_segments(10)
    assert len(spans) == 2
    assert spans[0][0] == 0 and spans[-1][1] == 10
    assert all(end - start + 0.5 <= 10 for start, end in spans)
    cost = estimate_provider_cost(10, identify_per_segment='0.01', lipsync_per_segment='0.10',
                                  transcription='0.01', translation='0.01', speech='0.01')
    assert cost == Decimal('0.25')


def check_multiple_provider_tasks_are_recorded_without_changing_prior_task():
    with tempfile.TemporaryDirectory() as td:
        db = str(Path(td) / 'wallet.db')
        with sqlite3.connect(db) as con:
            con.executescript('CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL); INSERT INTO wallet VALUES(1,10); CREATE TABLE credit_ledger(tx_id TEXT PRIMARY KEY,user_id INTEGER,feature TEXT,engine TEXT,provider_cost_usd REAL,retail_usd REAL,credits REAL,status TEXT,metadata_json TEXT,created_ts INTEGER,updated_ts INTEGER);')
        ledger.reserve(db, 'request', 1, provider_cost=1, retail_cost=2, credits=20)
        ledger.begin_provider(db, 'request', 1)
        ledger.record_provider_task(db, 'request', 1, 'task-1')
        ledger.record_provider_task(db, 'request', 1, 'task-2')
        with sqlite3.connect(db) as con:
            tasks = con.execute('SELECT task_id FROM translation_provider_tasks ORDER BY task_id').fetchall()
        assert tasks == [('task-1',), ('task-2',)]

class WarmupTests(unittest.TestCase):
    def test_price_and_limit(self):
        check_warmup_is_included_in_provider_limit_and_price()

    def test_task_recording(self):
        check_multiple_provider_tasks_are_recorded_without_changing_prior_task()

class WarmupMediaTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_tasks_delivery_charges_one_confirmed_quote(self):
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / 'wallet.db')
            with sqlite3.connect(db) as con:
                con.executescript('CREATE TABLE wallet(user_id INTEGER PRIMARY KEY,usd REAL); INSERT INTO wallet VALUES(1,10); CREATE TABLE credit_ledger(tx_id TEXT PRIMARY KEY,user_id INTEGER,feature TEXT,engine TEXT,provider_cost_usd REAL,retail_usd REAL,credits REAL,status TEXT,metadata_json TEXT,created_ts INTEGER,updated_ts INTEGER);')
            async def render(on_task):
                on_task('first')
                on_task('second')
                return b'video'
            async def deliver(video):
                return video == b'video'
            args = dict(provider_cost=1,retail_cost=2,credits=20,render=render,deliver=deliver)
            self.assertEqual(await ledger.execute(db,'request',1,**args),'delivered')
            self.assertEqual(await ledger.execute(db,'request',1,**args),'already_started')
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute('SELECT usd FROM wallet').fetchone()[0],8)
                self.assertEqual(con.execute('SELECT count(*) FROM translation_provider_tasks').fetchone()[0],2)

    async def test_two_segments_preserve_timeline_with_short_provider_results(self):
        import subprocess
        from neyrobot_prod.translation_segments import sync_translated_video
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            source = d / 'source.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=30',
                            '-f','lavfi','-i','sine=frequency=600','-t','10',
                            '-c:v','libx264','-preset','ultrafast','-c:a','aac',str(source)],check=True)
            calls = []
            async def provider(video, audio, duration_ms):
                index = len(calls)
                calls.append(duration_ms)
                assert 2000 <= duration_ms <= 10000
                mp3 = d / f'in{index}.mp3'
                mp3.write_bytes(audio)
                probe = subprocess.run(['ffmpeg','-hide_banner','-i',str(mp3),'-af',
                    'silencedetect=noise=-35dB:d=0.2','-f','null','-'],capture_output=True,text=True,check=True)
                assert 'silence_start: 0' in probe.stderr
                v = d / f'v{index}.mp4'
                short = d / f'short{index}.mp4'
                v.write_bytes(video)
                subprocess.run(['ffmpeg','-v','error','-i',str(v),'-t',str(duration_ms/1000-0.08),
                    '-c:v','libx264','-preset','ultrafast',str(short)],check=True)
                return short.read_bytes()
            output = d / 'result.mp4'
            output.write_bytes(await sync_translated_video(source.read_bytes(), 10, provider))
            assert len(calls) == 2
            duration = float(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                '-show_entries','stream=duration','-of','csv=p=0',str(output)],text=True).strip())
            self.assertAlmostEqual(duration, 10, delta=0.08)
