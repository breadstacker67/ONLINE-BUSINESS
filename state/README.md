# Shared state

Every agent in the AI Marketing Firm (Claude Code subagents in `.claude/agents/`, and the Python
fallback in `ecosystem/agents/content_team.py`) reads and writes these files. They are created on the
first cycle and are not committed to git.

## state/tasks.json

```json
{
  "cycle": "2026-12-15",
  "agents": {
    "writer": { "status": "working", "activity": "Writing scripts", "client": "my-own-ai-agency",
                "updated": "2026-12-15T09:12:00Z" }
  },
  "tasks": [
    { "id": "2026-12-15-writer-1", "agent": "writer", "client": "my-own-ai-agency",
      "title": "Write 3 Shorts scripts from Scout's top picks",
      "status": "done", "activity": "Writing scripts",
      "depends_on": ["2026-12-15-scout-1"], "created": "…", "updated": "…",
      "result": "outputs/writer/my-own-ai-agency-2026-12-15.md" }
  ]
}
```

* `agents.<name>.status`: `idle` | `working` | `waiting` (waiting for input) | `blocked` | `done`
* `agents.<name>.activity`: the short line the dashboard shows on the agent's desk, e.g. "Writing scripts",
  "Waiting for input".
* `tasks[].status`: `queued` | `in_progress` | `waiting` | `blocked` | `done`

## state/log.jsonl

Append-only, one JSON object per line, one line per action:

```json
{"ts": "2026-12-15T09:12:00Z", "agent": "writer", "client": "my-own-ai-agency", "action": "wrote 3 Shorts scripts", "file": "outputs/writer/my-own-ai-agency-2026-12-15.md"}
```

## state/approvals.json

Everything that would leave the building waits here for you. A list:

```json
[{ "id": "publisher-my-own-ai-agency-2026-12-15-1", "agent": "publisher", "client": "my-own-ai-agency",
   "what": "Post Short #1 on TikTok + YouTube Shorts", "why": "Top idea from Scout, edited by Editor",
   "action": "Upload outputs/editor/… with the caption below at Tue 17:00",
   "platform": ["TikTok", "YouTube Shorts"], "scheduled_for": "2026-12-16T17:00:00-08:00",
   "files": ["outputs/editor/…mp4"], "caption": "…", "hashtags": ["…"],
   "status": "pending", "created": "…" }]
```

`status`: `pending` → you set `approved` or `held` (dashboard buttons) → Publisher marks approved items
`ready_to_post` in its next cycle. Nothing is ever posted automatically.

## state/brief.md

Maya's end-of-cycle brief: what got done, what needs your OK, what's next.
