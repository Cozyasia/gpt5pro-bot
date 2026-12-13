"""Read-only scenario tariff preflight; never invokes provider generation."""
from app.services.unified_tariffs import (stage_plan, load_rates, quote, mode,
    strict_scope, TariffUnavailable)


def report(providers):
    rates = load_rates()
    specs = [
        ("continue_landscape", "video_continue", "video_continue", {}, "1280x720"),
        ("continue_portrait", "video_continue", "video_continue", {}, "720x1280"),
        ("continue_square", "video_continue", "video_continue", {}, "960x960"),
        ("marketplace_video", "marketplace", "marketplace", {"output":"video"}, None),
        ("music_clip_landscape", "music_clip", "music_clip", {"aspect":"16:9"}, None),
        ("music_clip_square", "music_clip", "music_clip", {"aspect":"1:1"}, None),
        ("dubbing", "video_dub", "video_dub", {}, None),
        ("translation_lipsync", "video_translate_lipsync", "video_translate_lipsync", {}, None),
        ("direct_lipsync", "video_lipsync", "video_lipsync", {}, None),
    ]
    rows = []
    current = mode()
    for name, key, kind, payload, size in specs:
        provider = providers.get(key)
        row = {"scenario":name, "configured":False, "candidate_credits":None,
               "missing_stage_count":None, "strict":current=="strict" and strict_scope(kind,payload)}
        try:
            if provider is not None:
                row["configured"] = bool(getattr(provider,"available",False))
                if not row["configured"]:
                    rows.append(row)
                    continue
                stages, composite = stage_plan(provider, kind, payload, media_size=size)
                row["missing_stage_count"] = sum(s.key not in rates for s in stages)
                if not row["missing_stage_count"]:
                    row["candidate_credits"] = quote(stages, rates, composite=composite)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError):
            pass
        rows.append(row)
    return {"read_only":True,"tariff_mode":current,"scenarios":rows,"paid_cutover_ready":False}
