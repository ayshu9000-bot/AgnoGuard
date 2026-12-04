# Troubleshooting builds and uploads

Nothing is tested until the app has built. If something looks stuck or failed, start here.

## Reading the Build panel

The Build panel on the product page shows:

- **Step "n of N" in words**, for example "Step 6 of 6: Setting file permissions". The names come from `backend/app/sandbox/build_labels.json`; a step with no name shows its raw command.
- **Time used against the limit** (`AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S`, 900 s by default). It turns amber at 80 %.
- **"No new output for …"** after 30 s of silence. A quiet build is usually still working: package installs and file steps print nothing for minutes.
- **Folded lines.** Download progress and package warnings are counted, not listed. Press **Show everything** to see them. Real output and errors are never folded.

## The plain-words answer

The product page starts with **What happened**: one sentence, the report's verdict, and for each check that did not run or did not finish, three lines (what happened, why, what to do) with one button. Below it, **Is your app ready to test?** lists the same steps for every app (files, app running, can we open it, sign-in, server calls, phone test). A run page that could not start or finish shows the same three lines, with the tool's own message under "Technical details".

- **The wording** is in `backend/app/guidance_messages.json`; rules there choose the sentence from the check's state and the text the tools produce. Change a sentence, or add a language and set `AGNOGUARD_LANGUAGE`, with no code change.
- **A new failure with no sentence yet** shows "This check hit a problem and could not finish" and says nothing is marked as passed. Add a rule and a message for it.
- **One verdict:** the report's. The agent workflow's own result is not shown as a verdict.

## "The app was stopped" and "AgnoGuard was updated"

- **The app stops by itself** after `AGNOGUARD_SANDBOX_TTL_MINUTES` minutes (30 by default) with no test using it, to save memory. It is **never stopped while a check is queued, running or waiting for you**, and every check start and finish restarts the timer. If it was stopped, the page says why and the **Start the app** button opens it again (about a minute).
- **A fix saved to disk does nothing until AgnoGuard restarts.** When the code on disk is newer than the running backend, an amber bar appears at the top: close the AgnoGuard windows, run `start-agnoguard`, refresh the page.

## What a UI check really covered

A UI run that finishes is **not** the same as an app that was tested. Every UI run records its coverage and ends as one of: **Passed**, **Failed**, **Inconclusive** (nothing could be decided) or **Partially tested** (some of it passed, but screens, guided tests or the sign-in were not covered). Passed needs every reachable screen opened and every planned guided test run.

- **What was opened** is listed on the run ("What was tested"): the screens, what was not opened and why, and what was left alone on purpose.
- **Single-page apps** show new screens through buttons, not links. The crawler clicks safe controls (rules in `backend/app/testing/explore_rules.json`) up to `maxClicks` per run (25 by default, option `explore` turns it off). It never clicks log out, delete, pay, send, submit, save or similar words, never submits a form, never leaves the site, and the network guard still stops every data-changing request.
- **Sign-in screens** are recognised even without a password field: an email or phone sign-in, or one that only offers Google or Apple. A password form hidden behind "Use password instead" is found. Google or Apple only sign-in cannot be tested from here: use a test version of the app, or skip.
- **Guided (AI) tests that ran 0 steps** are reported as such with the reason (for example the model refused the request), never as tested.
- **The model relay for guided tests** uses the same provider address and key format as the assistant (`ai_settings.chat_url` / `chat_headers`). An unsupported `AGNOGUARD_AI_PROVIDER` is refused with a clear message and the key is never sent to a guessed address.

## Warnings that are not errors

| You see | Meaning | Do anything? |
|---|---|---|
| `npm warn EBADENGINE` | A package prefers a newer Node than the build image. | No, unless the build then fails. |
| `npm warn deprecated …` | A library in the project is old. | No. It is the project's choice. |
| `npm notice New major version of npm available` | npm itself has an update. | No. |

## Failures AgnoGuard explains in plain words

When a build fails, the product page shows a plain explanation and what to do. The built-in rules are in `backend/app/explain.py` (`_RULES`); the AI model adds to them when a key is set.

| Explanation | Usual cause | Fix |
|---|---|---|
| The build ran out of time | Large install or slow file steps | Raise `AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S` in `backend/.env`, restart, build again. Downloaded layers are cached. |
| The disk is full | Docker ran out of space | Free space (Docker Desktop > Troubleshoot > Clean / Purge data), build again. |
| A base image couldn't be downloaded | No internet, or the image name/tag is wrong | Check the connection; check the `FROM` line of the project's Dockerfile. |
| npm can't resolve package versions | Conflicting peer dependencies | Align versions in `package.json`, or add `legacy-peer-deps=true` to `.npmrc`. |
| Out of memory | The build needs more than the limit | Raise `AGNOGUARD_SANDBOX_MEMORY` (for example `2g`). |

To add a case: add a pattern, a title, the cause and the fix to `_RULES`, and a test with a real log line in `backend/tests/test_hybrid_and_readiness.py`.

## Why a product waits instead of building

- **Needs confirmation:** the pre-flight report is waiting for you. Press **Confirm and start testing**. (`AGNOGUARD_CONFIRM_BEFORE_RUN=false` skips this.)
- **Build first:** every check shows "Build first" until the app is built. If the build failed, fix the cause and build again; the checks never start on a failed build.
- **Nothing to build:** an uploaded `.apk`, or a product tested through an authorised Live URL, is not built by AgnoGuard.

## A check that stops and waits for you

When the app asks for a sign-in, a one-time code or a CAPTCHA the check has no answer for, the check stops instead of failing. It shows **Waiting for you**, with what the app asked and where. Nothing is reported as passed or failed yet, and the other checks carry on.

- **State is saved:** pages already tested, what is left and the browser's cookies (encrypted) are kept in `backend/data/pauses/<run id>/`.
- **Answer it on the product page** (or the run's page): a "waiting for you" card shows what the app asked, where it stopped and a screenshot, with fields for what is needed, **Continue the check**, **Use the saved test login**, **Skip this step** and **Stop the check**. The same is available as `POST /api/v1/test-runs/<run id>/input` with `{"action": "provide", "values": {...}, "save": false}`, or `use-saved` (the product's saved test login), or `skip` (record the wall and test the rest as before). The run continues where it stopped.
- **What you type** is held encrypted for one resume, never in the database, the audit log or the evidence. `save: true` keeps a sign-in as the product's test login.
- **Wrong password or code:** it asks again, up to `AGNOGUARD_MAX_INPUT_ATTEMPTS` times, then records the wall as blocked.
- **No answer:** after `AGNOGUARD_PAUSE_KEEP_HOURS` the check ends as blocked and the saved state is deleted.
- **Not covered yet:** CAPTCHAs cannot be solved (use a test account that skips them); the AI journeys do not stop mid-journey; mobile (Maestro) checks.

## Settings that matter

| Setting (`backend/.env`) | What it does |
|---|---|
| `AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S` | Longest a build may take. |
| `AGNOGUARD_SANDBOX_MEMORY`, `AGNOGUARD_SANDBOX_CPUS` | Limits for the running app. |
| `AGNOGUARD_SANDBOX_TTL_MINUTES` | How long a running app is kept before it is stopped. |
| `AGNOGUARD_PAUSE_FOR_INPUT`, `AGNOGUARD_MAX_INPUT_ATTEMPTS`, `AGNOGUARD_PAUSE_KEEP_HOURS` | Whether a check waits for a sign-in or code, how often it may ask again, and how long it waits. |
| `AGNOGUARD_DATA_DIR` | Where data is stored. A relative path (`./data`) means the backend folder. |

## Hybrid apps (Capacitor / Ionic)

One project, two forms. The **web part** is built in Docker and its UI is tested in a browser. The **Android part** is tested on the emulator only when an APK exists; AgnoGuard does not build an APK from source yet. iOS apps can't be tested on this PC.
