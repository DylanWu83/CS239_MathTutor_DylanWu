# Adaptive Math Tutor

Local multi-agent math tutor: **CrewAI** agents talk to **Ollama** on your machine. The Streamlit UI runs an adaptive four-choice practice loop and saves a learner profile on disk.

Application description files for this project live under MathTutor/ (`app.md`, `policy.md`, `tools.md`, `agents/`, `episodes/`). This README covers setup, dependencies, and how to run the implementation.

## External requirements

| Requirement | Notes |
| --- | --- |
| Python 3.12 | Project was developed with 3.12. |
| [Ollama](https://ollama.com) | Local LLM server at `http://localhost:11434`. |
| A pulled chat model | Default: `qwen2.5:7b`. Set `OLLAMA_MODEL` to use another one. |

No OpenAI, Anthropic, or other hosted LLM API key is required. Agents call `ollama/{OLLAMA_MODEL}` through CrewAI’s `LLM` wrapper.

## Dependencies

From the **repository root**:

```text
crewai>=1.15.0
streamlit>=1.40.0
python-dotenv>=1.0.0
pydantic>=2.0.0
```

See `requirements.txt`.

## Setup

### 1. Install and start Ollama

Install Ollama, confirm the service answers at `http://localhost:11434`, and pull a model:

```powershell
winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements
ollama pull qwen2.5:7b
```

Smaller models such as `llama3.2` also run, but make more arithmetic and JSON mistakes, so more items are rejected and retried.

### 2. Python environment

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

On Unix-like shells:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 3. Environment variables

Copy `.env.example` to `.env` (gitignored). Supported variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama HTTP API |
| `OLLAMA_MODEL` | `qwen2.5:7b` | Model name **without** the `ollama/` prefix |
| `CREWAI_DISABLE_TELEMETRY` | `true` | Disable CrewAI telemetry |
| `CREWAI_TRACING_ENABLED` | `false` | `true` lets CrewAI upload prompts and learner data to app.crewai.com; the app shows a warning while it is on |
| `MATH_TUTOR_TRACE_FILE` | unset | Append every agent task and output to this local file |

## Run

Ollama must be running. From the **repository root** (not from `src/`):

```powershell
streamlit run app.py
```

Open the URL Streamlit prints (typically `http://localhost:8501`).

The first question is slow: the curriculum agent and the question generator both run before the item appears. Items whose answer cannot be computed exactly are solved a second time, and rejected outputs are retried up to three times. After you submit, the diagnostic agent runs.

## Example invocation

1. Start Ollama and Streamlit as above.
2. Click **Next question**. Wait until a stem and four choices appear.
3. Select A–D and click **Submit**.
4. Read the diagnosis, then click **Continue** for another item.
5. Optional: **Reset learner data** in the sidebar to wipe `data/learner.json`.

Expected behavior: the sidebar shows topic, difficulty, mastery bars, and any known misconceptions. Difficulty follows the selected topic's mastery band (0.0–<0.2: 1, 0.2–<0.4: 2, 0.4–<0.6: 3, 0.6–<0.8: 4, 0.8–1.0: 5). A new learner starts at 0.4 mastery (difficulty 3). When a topic reaches 1.0 mastery, the learner moves to the next unmastered topic in the curriculum list. After a wrong answer the app may step back to an earlier unmastered topic, but it never skips ahead.

## How a round works

1. Curriculum agent receives a summary of the learner profile and the eligible topics, and returns a `LessonPlan`.
2. Question generator returns a `MultipleChoiceQuestion`. The app confirms the answer (`mathcheck.py`, or a second solve without the key) and shuffles the choices.
3. The learner picks A–D.
4. Diagnostic agent returns a `Diagnosis`, including `validated_correct_index`.
5. The app updates mastery and saves the profile.

Agents do not use function-calling tools (`tools.md` is `None`). JSON from each agent is parsed with Pydantic schemas in `src/math_tutor/schemas.py`.

## Tests

The tests use canned agent outputs, so Ollama does not need to be running:

```powershell
python -m unittest discover tests
```

## Layout

```
app.py                 Streamlit UI (run from repository root)
src/math_tutor/        Agents, crews, learner state, answer checks, LLM wrapper
src/README.md          This file
tests/                 Automated tests and test-case descriptions
requirements.txt
.env.example
```
