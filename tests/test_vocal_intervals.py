import array
import math
import shutil
import subprocess
import unittest

from neyrobot_prod import vocal_intervals as vi


class MergeTest(unittest.TestCase):
    def test_short_gaps_inside_a_phrase_are_merged_and_padded(self):
        words = [(1.0, 1.4), (1.9, 2.3), (2.8, 3.5), (6.0, 6.6)]
        self.assertEqual(vi.merge_intervals(words, 10), [(0.85, 3.65), (5.85, 6.75)])

    def test_pad_is_clipped_to_fragment(self):
        self.assertEqual(vi.merge_intervals([(0.05, 0.6), (9.7, 10.0)], 10), [(0.0, 0.75), (9.55, 10.0)])


class TranscriptTest(unittest.TestCase):
    def test_words_and_segments_are_both_used(self):
        payload = {
            "words": [{"word": "ла", "start": 1.0, "end": 1.3}],
            "segments": [{"text": "долгая нота", "start": 5.0, "end": 9.0}, {"text": "", "start": 9, "end": 10}],
        }
        self.assertEqual(vi.transcript_spans(payload, 10), [(1.0, 1.3), (5.0, 9.0)])


class CombineTest(unittest.TestCase):
    def test_low_transcript_coverage_is_completed_by_energy(self):
        transcript = [(1.0, 2.0)]
        energy = [(0.8, 6.0), (6.5, 9.8)]
        final, source = vi.combine(transcript, energy, 10)
        self.assertEqual(source, "transcript+energy")
        self.assertGreater(vi.coverage(final, 10), 0.85)

    def test_good_transcript_is_kept(self):
        final, source = vi.combine([(1.0, 4.0), (5.0, 9.0)], [(1.2, 3.8), (5.1, 8.9)], 10)
        self.assertEqual(source, "transcript")
        self.assertEqual(final, [(0.85, 9.15)])

    def test_short_uncovered_blip_is_ignored(self):
        final, source = vi.combine([(1.0, 4.0)], [(1.0, 4.0), (7.0, 7.3)], 10)
        self.assertEqual(source, "transcript")

    def test_no_transcript_uses_energy_and_no_energy_uses_transcript(self):
        self.assertEqual(vi.combine([], [(2.0, 5.0)], 10)[1], "energy")
        self.assertEqual(vi.combine([(2.0, 5.0)], [], 10)[1], "transcript")


class EnergyTest(unittest.TestCase):
    def _signal(self, loud_spans, seconds=10, sr=16000):
        out = array.array("h")
        for i in range(seconds * sr):
            t = i / sr
            amp = 12000 if any(a <= t < b for a, b in loud_spans) else 300
            out.append(int(amp * math.sin(2 * math.pi * 440 * t)))
        return out

    def test_loud_spans_are_found(self):
        spans = vi.energy_spans(self._signal([(1, 4), (6, 9)]), 16000, 10)
        self.assertEqual(len(spans), 2)
        self.assertAlmostEqual(spans[0][0], 1.0, delta=0.1)
        self.assertAlmostEqual(spans[1][1], 9.0, delta=0.1)

    def test_flat_audio_adds_nothing(self):
        self.assertEqual(vi.energy_spans(self._signal([(0, 10)]), 16000, 10), [])

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_voice_band_pcm_decodes_mp3(self):
        mp3 = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=800:d=2", "-f", "mp3", "pipe:1"],
                             capture_output=True, check=True).stdout
        pcm = vi.voice_band_pcm(mp3)
        self.assertAlmostEqual(len(pcm) / 16000, 2.0, delta=0.1)


if __name__ == "__main__":
    unittest.main()
