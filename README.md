# ai-helpers

`ask.py` - free-model draft/check helper (Groq draft, OpenRouter :free check). Stdlib only.

    python ask.py --role draft --task task.txt --out draft.txt
    python ask.py --role check --task draft.txt --out check.json

Needs env GROQ_API_KEY (draft) and OPENROUTER_API_KEY (check). Never commit keys.
Exit codes: 0 ok, 2 blocked prompt, 3 hard fail or keys missing ("helper keys missing - do it yourself"), 4 bad args.
Local Ollama fallback only with ASK_ALLOW_LOCAL=1.
