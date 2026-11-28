# CLAUDE.md

## Chat history log (mandatory, every session)

### At session start
Before responding to the first prompt of a session, read `.chat-history/log.md` (if it exists) to load context from previous sessions.

### After every response
Before you finish each response, append one entry to `.chat-history/log.md`. Do it silently: don't ask for confirmation and don't mention it in the reply unless asked.

- If `.chat-history/` or `log.md` is missing, create it.
- Append only. Never delete, rewrite or reorder existing entries.
- Log every prompt/response pair, including short questions, follow-ups and turns where no files changed.

Use exactly this format:

```
---
- timestamp: "<ISO 8601 timestamp, from `date -u +%Y-%m-%dT%H:%M:%SZ` if available, otherwise estimated from conversation order>"
- user_prompt: "<the user's original prompt>"
- assistant_response_summary: "<summary of what you generated or answered for this prompt>"
- files_affected: "<comma-separated list of files created or modified, or none>"
```

Field rules:
- **files_affected**: list only files you explicitly created or modified during this response. Don't list files you only read. Write `none` if nothing changed. Leave out `.chat-history/log.md` itself.
- **assistant_response_summary**: keep it concise but specific. Name the functions, endpoints, commands and key decisions involved.
- **user_prompt**: record the prompt as written. Escape inner double quotes as `\"`. If the prompt is very long, keep the full request and condense only bulky pasted material such as logs or file dumps, and say that you condensed it.
- **Secrets**: never write them to the log. In every field, including `user_prompt`, replace API keys, tokens, passwords, connection strings and `.env` values with `***`.
