# D1 Follow-ups (user actions)

These need you specifically — Claude can't click through OS prompts or join Discords.

## 1. Run the smoke test (triggers camera permission)
```bash
cd ~/Documents/GitHub/oculus-alienus
.venv/bin/python src/smoke_test.py
```
macOS will prompt for camera access. Allow it. Expect a JSON observation back from Qwen2.5-VL (~3-5s on M1 Max).

If it errors:
- Camera not opening → System Settings → Privacy & Security → Camera → enable Terminal/iTerm
- JSON parse fails → not a blocker, just means Qwen2.5-VL wrapped the response in markdown. We'll handle that in the real skill.

## 2. Confirm hackathon rules
- Join `discord.gg/NousResearch` if not already
- Find the **Creative Hackathon** announcement post (pinned in #announcements likely)
- Paste the rules here so we can lock the plan to confirmed terms

Specifically need to confirm:
- [ ] Exact deadline date/time
- [ ] $25k prize tier breakdown
- [ ] Whether code must be open-source / public repo
- [ ] Kimi-specific bonus prizes (extra $$ for using Kimi K2?)
- [ ] Whether the skill must be committed to the official Hermes Skills Hub
- [ ] Free sponsor API credits available?

## 3. Get a Moonshot API key (for Kimi K2.6 narrator)
- Skip this step **if** Discord confirms free sponsor credits
- Otherwise: sign up at platform.moonshot.ai → create API key → save to `.env` as `MOONSHOT_API_KEY=sk-...`
- Budget cap suggestion: $30 across 16 days

## 4. (Optional) Pull Qwen2-Audio for ambient soundscape
Not in Ollama yet — runs via HuggingFace Transformers. We'll wire this up on D6, no action needed today.
