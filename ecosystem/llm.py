"""Thin wrapper around Claude. Falls back to an offline stub so the ecosystem
still runs (with canned text) before you set up credentials."""
from __future__ import annotations

MODEL = "claude-opus-5-5"


class LLM:
    def __init__(self) -> None:
        self.client = None
        self.offline_reason = ""
        try:
            import anthropic

            self._anthropic = anthropic
            self.client = anthropic.Anthropic()
        except Exception as exc:  # SDK missing or no credentials
            self.offline_reason = str(exc) or exc.__class__.__name__

    @property
    def online(self) -> bool:
        return self.client is not None

    def ask(self, system: str, prompt: str, effort: str = "medium", max_tokens: int = 16000) -> str:
        if not self.online:
            return f"[offline] {prompt[:160]}..."
        anthropic = self._anthropic
        try:
            response = self.client.beta.messages.create(
                model=MODEL,
                max_tokens=max_tokens,
                system=system,
                output_config={"effort": effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.AuthenticationError as exc:
            self.client = None
            self.offline_reason = f"auth failed: {exc}"
            return f"[offline] {prompt[:160]}..."
        except anthropic.RateLimitError:
            return "[rate limited, try again later]"
        except anthropic.APIStatusError as exc:
            return f"[Claude API error {exc.status_code}]"
        except anthropic.APIConnectionError:
            return "[could not reach Claude]"

        if response.stop_reason == "refusal":
            return "[Claude declined this request]"
        return "".join(b.text for b in response.content if b.type == "text").strip()
