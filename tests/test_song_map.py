import array
import math
import unittest

from neyrobot_prod import song_map as sm


def _words(*phrases):
    """phrases: (start, [words]) with 0.3 s per word."""
    words, segments = [], []
    for start, items in phrases:
        t = start
        for w in items:
            words.append({"word": w, "start": t, "end": t + 0.25})
            t += 0.3
        segments.append({"start": start, "end": t, "text": " ".join(items)})
    return {"words": words, "segments": segments, "text": ""}


CHORUS = ["ты", "моя", "звезда", "над", "городом"]
PAYLOAD = _words(
    (0.5, ["я", "иду", "по", "пустой", "улице"]),
    (3.0, ["снова", "вспоминаю", "твои", "глаза"]),
    (8.0, CHORUS),
    (10.5, ["светишь", "мне", "одна", "всю", "ночь"]),
    (13.0, CHORUS),
    (19.5, ["утро", "придёт", "и", "ты", "уйдёшь"]),
)



class SongMapTest(unittest.TestCase):
    def test_lines_split_on_breaths_and_keep_timing(self):
        lines = sm.lines_from_payload(PAYLOAD, 30)
        assert [ln.id for ln in lines] == ["L1", "L2", "L3", "L4", "L5", "L6"]
        assert lines[0].start == 0.5 and lines[2].start == 8.0
        assert lines[2].text == "ты моя звезда над городом"


    def test_repeated_line_is_chorus_and_pause_is_instrumental(self):
        song = sm.build(PAYLOAD, 30)
        kinds = [ln.section for ln in song.lines]
        assert kinds[2] == "chorus" and kinds[4] == "chorus"
        assert kinds[0] == "verse"
        assert song.sections[-1].kind == "instrumental"  # 21 s .. 30 s without words
        assert any(s.kind == "chorus" for s in song.sections)


    def test_segments_only_payload_still_gives_lines(self):
        payload = {"segments": [{"start": 1, "end": 4, "text": "одна строка"}, {"start": 5, "end": 8, "text": "другая"}]}
        lines = sm.lines_from_payload(payload, 10)
        assert [ln.text for ln in lines] == ["одна строка", "другая"]


    def test_block_bounds_cut_on_line_starts_and_section_starts(self):
        song = sm.build(PAYLOAD, 30)
        bounds = sm.block_bounds(song)
        assert bounds[0] == 0 and abs(bounds[-1] - 30) < 1e-6
        lengths = [b - a for a, b in zip(bounds, bounds[1:])]
        assert all(4 - 1e-6 <= x <= 10 + 1e-6 for x in lengths)
        starts = ({round(ln.start - 0.12, 2) for ln in song.lines} | {round(ln.end + 0.2, 2) for ln in song.lines}
                  | {s.start for s in song.sections})
        for cut in bounds[1:-1]:
            inside_line = any(ln.start + 0.1 < cut < ln.end - 0.1 for ln in song.lines)
            assert any(abs(cut - s) <= 1 / 24 + 1e-6 for s in starts) or not inside_line, cut
        assert song.line("L4").section == "chorus"  # sung between two chorus lines
        # the chorus at 8.0 s starts a scene
        assert any(abs(cut - (8.0 - 0.12)) <= 1 / 24 for cut in bounds)


    def test_block_bounds_short_clip_none(self):
        assert sm.block_bounds(sm.build(PAYLOAD, 3)) is None


    def test_corrected_text_keeps_timings(self):
        song = sm.build(PAYLOAD, 30)
        fixed = "\n".join(["а"] * 5 + ["утро настанет и ты уйдёшь"])
        new = sm.apply_corrected_text(song, fixed)
        assert new.lines[5].text == "утро настанет и ты уйдёшь"
        assert new.lines[5].start == song.lines[5].start
        assert new.lyrics_corrected
        spread = sm.apply_corrected_text(song, "раз два три четыре пять шесть семь")
        assert [ln.start for ln in spread.lines] == [ln.start for ln in song.lines]
        assert " ".join(ln.text for ln in spread.lines).split() == "раз два три четыре пять шесть семь".split()


    def test_relabel_and_roundtrip(self):
        song = sm.relabel(sm.build(PAYLOAD, 30), {"L6": "bridge", "L1": "nonsense"})
        assert song.line("L6").section == "bridge" and song.line("L1").section == "verse"
        assert sm.SongMap.from_dict(song.to_dict()) == song


    @staticmethod
    def _tone(seconds, sr=16000, loud_from=None):
        pcm = array.array("h")
        for i in range(int(seconds * sr)):
            t = i / sr
            amp = 20000 if loud_from is not None and t >= loud_from else 2000
            # clicks every 0.5 s = 120 BPM
            click = 1.0 if (i % (sr // 2)) < 200 else 0.3
            pcm.append(int(amp * click * math.sin(2 * math.pi * 220 * t)))
        return pcm


    def test_energy_peak_and_level(self):
        pcm = self._tone(20, loud_from=12)
        energy = sm.energy_curve(pcm, 16000)
        song = sm.SongMap(duration=20, energy=tuple(energy), peak_s=sm.peak_time(energy))
        assert song.peak_s >= 12
        assert sm.energy_level(song, 13, 18) == "high"
        assert sm.energy_level(song, 1, 8) == "low"


    def test_bpm_rough(self):
        bpm = sm.estimate_bpm(self._tone(12), 16000)
        assert bpm is not None and abs(bpm - 120) <= 6


if __name__ == '__main__':
    unittest.main()
