"""Optional written analysis by Claude. It explains the model's numbers; it never produces them.

Any figure in the reply that is not in the supplied evidence causes the whole text to be rejected.
"""
import json
import re

import anthropic

from ..config import settings

SYSTEM = """You are a sports data analyst writing for a statistics app. You receive the frozen evidence behind one statistical \
projection, already computed by a regression model. Explain it to an informed fan in 5 to 8 paragraphs of plain prose, without headings, \
lists or markdown.

Rules:
- Use only facts and numbers in the evidence. Do not add news, history, reputation or anything you remember about the player or teams.
- Copy numbers as given. Do not calculate new ones.
- Give the case against the projection as much care as the case for it.
- Do not give betting advice or call anything certain."""


class NarrativeError(Exception):
    pass


def _numbers(text: str) -> set[float]:
    return {round(float(x.replace(",", "")), 4) for x in re.findall(r"\d[\d,]*\.?\d*", text)}


def unsupported(text: str, evidence: str) -> list[float]:
    """Numbers in the text that the evidence does not contain (small counts such as 'two reasons' are let through)."""
    have = _numbers(evidence)
    have |= {round(h, k) for h in have for k in (1, 2)} | {round(h) for h in have} | {round(h * 100, k) for h in have if h <= 1 for k in (0, 1)}
    return sorted(n for n in _numbers(text) if n not in have and n > 10)


def write(explanation: dict, evidence: dict) -> tuple[str, str]:
    s = settings()
    if not s.anthropic_api_key:
        raise NarrativeError("ANTHROPIC_API_KEY is not set on the server")
    if not s.anthropic_model:
        raise NarrativeError("ANTHROPIC_MODEL is not set on the server")
    facts = json.dumps({"analysis": explanation, "projection_range": evidence["range"], "milestones": evidence["ladder"]}, ensure_ascii=False, sort_keys=True)
    client = anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=120)
    try:
        r = client.beta.messages.create(
            model=s.anthropic_model, max_tokens=16000, system=SYSTEM, output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            messages=[{"role": "user", "content": f"<evidence>\n{facts}\n</evidence>\n\nWrite the analysis."}])
    except anthropic.AuthenticationError as e:
        raise NarrativeError("The Anthropic API key was rejected") from e
    except anthropic.RateLimitError as e:
        raise NarrativeError("The Anthropic API is rate limited right now. Try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise NarrativeError(f"The Anthropic API returned an error ({e.status_code})") from e
    except anthropic.APIConnectionError as e:
        raise NarrativeError("Could not reach the Anthropic API") from e
    if r.stop_reason != "end_turn":
        raise NarrativeError("The written analysis was not completed")
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    bad = unsupported(text, facts)
    if not text or bad:
        raise NarrativeError("The written analysis used figures that are not in the evidence, so it was discarded")
    return text, r.model
