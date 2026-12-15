---
description: Run one full cycle of the AI Marketing Firm (all agents, in handoff order) and write state/brief.md
argument-hint: "[client-slug]  (optional; default = every active client in clients/)"
---

Run one cycle of the AI Marketing Firm for: $ARGUMENTS (if empty: every client folder in `clients/` whose `brief.md` says `Status: active`, except `example`).

Hard rule for this whole cycle: **nothing is posted, published, uploaded, sent or emailed, and no one is contacted.** Anything external goes into `state/approvals.json` as `pending`.

## 0. Set up
- Create `state/`, `outputs/` if missing. If `state/tasks.json` is missing create `{"cycle": "<today>", "agents": {}, "tasks": []}`; if `state/approvals.json` is missing create `[]`; touch `state/log.jsonl`. Schemas: `state/README.md`.
- Set `cycle` to today's date. Set every agent in `agents` to `{"status": "idle", "activity": "Waiting for a task"}`.
- Append `{"ts": <now>, "agent": "run-cycle", "action": "cycle started"}` to `state/log.jsonl`.

## 1. Handoff order
Run these subagents **one at a time, in this order**, for each client. Pass each one the client slug and today's date, and tell it to read its tasks from `state/tasks.json`. Wait for each to finish before starting the next. If an agent ends `waiting` or `blocked`, keep going: agents that depend on it will also report "Waiting for input".

1. **analyst**: last week's numbers → report for Maya and Scout
2. **maya**: plan the week and assign every task in `state/tasks.json`
3. **scout**: ranked ideas, top 3 for Writer
4. **writer**: scripts, captions, posts, hook variations
5. **clipper**: best moments, cut with ffmpeg (or "Waiting for input" without footage)
6. **editor** and **designer** (these two can run in parallel): finished videos / thumbnails, covers, carousels
7. **publisher**: package finished pieces into `state/approvals.json`, fill the weekly calendar, move approved items to `ready_to_post`
8. **community**: sort comments/DMs, draft replies into approvals, flag leads
9. **maya** again: review quality, fix or hold weak items, write `state/brief.md`

## 2. Finish
- Append `{"ts": <now>, "agent": "run-cycle", "action": "cycle finished"}` to `state/log.jsonl`.
- Print the contents of `state/brief.md` as your final answer.
