"""Read-only image tariff/model inventory for operator diagnostics."""
from app.services.unified_tariffs import stage_plan, load_rates, quote, mode, strict_scope

def report(providers):
    rates=load_rates()
    specs=[("openai_generate","image","image",{}),
           ("openai_edit","image","image",{"asset_ids":["reference"]}),
           ("selfie","selfie","selfie",{})]
    for site in ("wildberries","ozon","yandex","amazon","avito","generic"):
        for output,roles in (("photos",["angle","detail"]),("infographics",[]),("complete",["angle","detail","lifestyle"])):
            specs.append((site+"_"+output,"marketplace","marketplace",{"marketplace":site,"output":output,"shot_roles":roles}))
    rows=[]
    for name,key,kind,payload in specs:
        p=providers.get(key)
        model=getattr(p,"model",None) or getattr(getattr(p,"client",None),"model",None)
        row={"scenario":name,"model":model if isinstance(model,str) else None,"configured":False,
             "candidate_credits":None,"stage_count":None,"missing_stage_count":None,
             "strict":mode()=="strict" and strict_scope(kind,payload)}
        try:
            if p is not None:
                row["configured"]=bool(getattr(p,"image_available",False) if kind=="marketplace" else getattr(p,"available",False))
                if row["configured"]:
                    stages,composite=stage_plan(p,kind,payload)
                    row["stage_count"]=len(stages)
                    row["missing_stage_count"]=sum(s.key not in rates for s in stages)
                    if not row["missing_stage_count"]:
                        row["candidate_credits"]=quote(stages,rates,composite=composite)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError):
            pass
        rows.append(row)
    return {"read_only":True,"paid_cutover_ready":False,"scenarios":rows}
