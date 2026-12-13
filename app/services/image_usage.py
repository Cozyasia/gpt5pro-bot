"""Aggregate image usage diagnostics. Never log prompts, images or credentials."""
import json
import logging
from decimal import Decimal

log=logging.getLogger(__name__)

_RATES={
    ("openai","gpt-image-2.6-flare"):("5","8","30"),
    ("openai","gpt-image-2.6-sunburst"):("5","8","30"),
    ("comet","gpt-image-2.6-flare"):("4","6.4","24"),
    ("comet","gpt-image-2.6-sunburst"):("4","6.4","24"),
    ("comet","gemini-nano-banana-2.1"):("1.2","1.2","6"),
}

def _integer(value):
    return value if type(value) is int and 0<=value<=10000000 else None

def _dict(value):
    if hasattr(value,"model_dump"):
        value=value.model_dump()
    return value if isinstance(value,dict) else {}

def usage_summary(provider,model,operation,response):
    if (provider,model) not in _RATES or operation not in {"create","edit","selfie-edit"}:
        return None
    obj=_dict(response)
    usage=_dict(obj.get("usage"))
    gemini=_dict(obj.get("usageMetadata"))
    text=image=output=None
    if gemini:
        incoming=_integer(gemini.get("promptTokenCount"))
        candidates=_integer(gemini.get("candidatesTokenCount"))
        thoughts=_integer(gemini.get("thoughtsTokenCount",0))
        text=incoming
        image=0
        output=candidates+thoughts if candidates is not None and thoughts is not None else None
    elif usage:
        incoming=_integer(usage.get("input_tokens"))
        output=_integer(usage.get("output_tokens"))
        details=_dict(usage.get("input_tokens_details"))
        text=_integer(details.get("text_tokens"))
        image=_integer(details.get("image_tokens"))
        if incoming is not None and (text is None or image is None or text+image!=incoming):
            # Apply the higher input rate to unclassified tokens.
            text,image=0,incoming
    row={"provider":provider,"model":model,"operation":operation,
         "text_input_tokens":text,"image_input_tokens":image,"output_tokens":output,
         "estimated_cost_usd":None}
    if all(v is not None for v in (text,image,output)):
        rates=tuple(Decimal(v) for v in _RATES[(provider,model)])
        row["estimated_cost_usd"]=str(sum(Decimal(v)*r for v,r in zip((text,image,output),rates))/Decimal(1000000))
    return row

def record(provider,model,operation,response):
    try:
        row=usage_summary(provider,model,operation,response)
        if row is not None:
            log.warning("WEB_IMAGE_USAGE %s",json.dumps(row,separators=(",",":")))
    except Exception:
        # Diagnostics must not interrupt a successfully generated image.
        pass
