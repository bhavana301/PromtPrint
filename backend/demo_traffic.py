"""Run against a local PromptPrint server while showing the Impact tab."""
import random
import time

from openai import OpenAI

PROMPTS = {
    "engineering": [
        "Design a distributed task queue. Discuss consistency trade-offs.",
        "Explain backpressure in a message queue.",
        "Design a fault-tolerant checkout service with distributed tracing.",
        "Write a Python function to sort invoices by date.",
        "Prove that a distributed counter can converge under replication.",
        "What is the capital of France?",
        "Tell me France's capital city.",
        "Debug a race condition in a distributed lock. Explain a test plan.",
        "Explain the difference between TCP and UDP.",
        "Design a migration plan for sharding a customer database.",
    ],
    "marketing": [
        "Write a warm email inviting customers to a launch.",
        "Correct the spelling: accomodation",
        "Rewrite the headline: Ship faster with fewer meetings.",
        "Summarize three reasons to attend a workshop.",
        "Write a thank-you note to a sponsor.",
        "List three short names for a newsletter.",
        "Explain the value of a referral program.",
        "Design a strategy for measuring customer retention.",
        "Translate Welcome aboard into French.",
        "Compare and contrast two launch strategies and design an experiment.",
    ],
    "support": [
        "What is the capital of Japan?",
        "Tell me Japan's capital city.",
        "Fix the typo: Your parcel has arived.",
        "Write an email explaining a refund delay.",
        "Outline the steps for updating a billing address.",
        "Explain how to recover an account.",
        "Summarize the issue: delivery failed twice after dispatch.",
        "Write a message acknowledging a service outage.",
        "Describe how to export an invoice.",
        "Design a strategy to triage support requests.",
    ],
    "hr": [
        "What is the capital of France?",
        "Tell me France's capital city.",
        "What is the capital of Germany?",
        "Write a welcome email to a new hire.",
        "List interview questions for an analyst.",
        "Correct the spelling: accomodation",
        "Rewrite this: Please submit expenses by Friday.",
        "Convert 8 hours to minutes.",
        "Outline a mentoring program.",
        "Write a thank-you note for a volunteer.",
    ],
}


def main():
    client = OpenAI(base_url="http://localhost:8000/v1", api_key="demo")
    for batch in zip(*PROMPTS.values(), strict=True):
        for org, prompt in zip(PROMPTS, batch):
            response = client.chat.completions.create(
                model="promptprint-auto", messages=[{"role": "user", "content": prompt}],
                extra_headers={"X-PromptPrint-Org": org},
            )
            meta = response.promptprint
            print(f"{org:12} {meta['route']:6} {meta['saved_pct']:5.1f}% cost saved  "
                  f"budget={meta['budget']:4}  {prompt}", flush=True)
            time.sleep(random.uniform(0.3, 0.8))


if __name__ == "__main__":
    main()
