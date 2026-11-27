# AI failure explanations

When AgnoGuard can't build or start an app, the owner sees a plain-language explanation written by the AI model: what went wrong, the log line that shows it, how to fix it, and whether the fix belongs in their repository or is an AgnoGuard limitation.

Code: `backend/app/explain.py`. UI: the "AI explanation" box on the Sandbox card (`SandboxCard.tsx`); its title also appears in the Assessment card's message line.

## Example

A Django project failed with "Build failed · see logs". The AI explanation (real output, model `anthropic/claude-sonnet-4.5`, 7 s):

| Field | Value |
|---|---|
| Title | Ancient Python package incompatible with Python 3.12 |
| Cause | The package anyjson==0.3.3 (from 2012) uses obsolete setuptools features like 'use_2to3'… cannot build on modern Python. |
| Evidence | `error in anyjson setup command: use_2to3 is invalid.` |
| Fix | Remove anyjson from requirements.txt · use the built-in json module · update amqp to a modern version · update dependencies for Python 3.12 |
| Who fixes it | Fix in your repository |

Explanations can be slightly wrong in detail (here: `use_2to3` was removed by setuptools, not by Python 3.12 itself). The box always says "may be wrong, check the logs".

## How it works

1. The sandbox fails (build error, crash at start, no answer).
2. Nothing is sent by itself (`AGNOGUARD_AI_EXPLAIN_FAILURES=false`, the default). The owner clicks **Explain**, shown with the logs: in the sandbox logs dialog and in the assessment's Sandbox Logs tab, only when the sandbox has failed. With `AGNOGUARD_AI_EXPLAIN_FAILURES=true`, and a key set, a background job is queued automatically instead.
3. Input sent to the model: facts from discovery (app type, languages, frameworks, start commands, whether the repo has a Dockerfile, the build recipe, the failure status), the Dockerfile AgnoGuard generated, and the last ~8,000 characters of the build and app logs.
4. The model replies with JSON: `title`, `cause`, `evidence`, `fix` (max 4 steps), `owner` (`repo` / `agnoguard` / `both`). It is validated; anything else becomes a failed explanation.
5. The result is stored in the `explanations` table and shown on the Sandbox card.

**Explain again** asks the model again. The same failure (same input) reuses the stored explanation instead of calling the model again.

## Rules

| Rule | Why |
|---|---|
| Advisory only: never changes a status, a check or a verdict | The AI must not decide results |
| Secrets redacted before sending; input capped | Logs can contain tokens |
| Only for the current failure; hidden once the sandbox runs again | No stale advice |
| Shown as plain text, labelled "AI explanation" with the model name | Never rendered as HTML; users know where it came from |
| No key → no explanation, no error; the button says to set `AGNOGUARD_AI_API_KEY` | Works without AI |
| A bad AI reply → "Couldn't get an AI explanation" with the reason | Never crashes the page or the job |

**Data leaves the machine:** the redacted log end and the facts above go to the AI provider (OpenRouter or Anthropic). Turn this off with `AGNOGUARD_AI_EXPLAIN_FAILURES=false` (the **Explain** button still works on demand).

## Errors you may see

| Message | Fix |
|---|---|
| Model 'x' isn't available. Change AGNOGUARD_AI_MODEL in backend/.env | The model was retired or misspelled. **Test key** in Settings now checks the model too. |
| The AI key was refused | Wrong or revoked key |
| No credit left on the AI account | Top up the provider account |

## API

| Call | Purpose |
|---|---|
| `GET /products/{id}` → `sandbox.explanation` | `{ status: pending/done/failed, content: {title, cause, evidence, fix[], owner}, error, model }`, only while the sandbox is failed |
| `POST /products/{id}/sandbox/explain` | Ask again (409 if the sandbox hasn't failed or there's no key) |
