# Task briefs

One brief per coding-agent task. Each brief is the complete instruction for an agent
session: start the agent in the task's worktree and tell it to read its brief.

| Task | Brief | Branch | Worktree |
| --- | --- | --- | --- |
| M1 T2 ingestion | [m1-t2-ingest.md](m1-t2-ingest.md) | `feat/m1-t2-ingest` | `../kiwi-ask-t2` |
| M1 T3 retrieval | [m1-t3-retrieval.md](m1-t3-retrieval.md) | `feat/m1-t3-retrieval` | `../kiwi-ask-t3` |
| M1 T4 answer + API | [m1-t4-answer-api.md](m1-t4-answer-api.md) | `feat/m1-t4-answer-api` | `../kiwi-ask-t4` |
| M1 T6 deploy | [m1-t6-deploy.md](m1-t6-deploy.md) | `feat/m1-t6-deploy` | main repo (single agent) |

Merge order: T2 and T3 in any order, T4 last (it switches from a placeholder to the real
`search` once T3 is on `main`).
