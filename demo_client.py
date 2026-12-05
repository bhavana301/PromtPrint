"""Scene 5: an existing app adopts PromptPrint by changing one line (base_url)."""
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="not-needed")  # ← the only change

for q in ["Fix the typo: Teh meeting is at noon",
          "What is the capital of Japan?",
          "Tell me Japan's capital city.",
          "Design a fault-tolerant job queue for 10k workers. Discuss trade-offs."]:
    r = client.chat.completions.create(model="promptprint-auto", messages=[{"role": "user", "content": q}])
    meta = (r.model_extra or {}).get("promptprint", {})
    print(f"{meta.get('route', '?'):>5} | saved {meta.get('saved_pct', '?')}% | {q}")
