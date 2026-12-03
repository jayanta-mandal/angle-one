from .config import settings

INSTRUCTIONS = """
You are a cautious market-data analyst, not an execution agent.
Use only the supplied snapshot. Never invent prices, OI, expiry, lot size or signals.
Flag missing, stale or inconsistent data. If evidence is insufficient, say NO_TRADE.
Never promise profit. Mention option buyers can lose the entire premium.
Return concise market bias, evidence, invalidation and risk caveats.
"""

def analyze(snapshot: dict, symbol: str) -> dict:
    if not settings.openai_api_key:
        return {"status":"not_configured","decision":"NO_TRADE",
                "message":"Configure OPENAI_API_KEY in backend .env."}
    from openai import OpenAI
    client = OpenAI(api_key=settings.openai_api_key)
    response = client.responses.create(
        model=settings.openai_model,
        instructions=INSTRUCTIONS,
        input=f"Analyse {symbol} using this validated snapshot: {snapshot}"
    )
    return {"status":"ok","decision":"REVIEW_REQUIRED","analysis":response.output_text}
