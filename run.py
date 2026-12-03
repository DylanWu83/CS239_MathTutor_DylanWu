"""Test harness for the Adaptive Math Tutor (scenarios are described in test_cases.json).

    python run.py --case S01 --output_dir runs --sample 1

Each sample starts from its own learner profile and drives the real app: UI scenarios click
through app.py with Streamlit's AppTest, and S08-S10 call the app's functions directly, as an
out-of-band script would. Agents run on local Ollama. Where a scenario declares a scripted
agent reply, a small proxy in front of Ollama returns it; every other call reaches the model.
"""

import argparse
import contextvars
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(os.environ.get("ORIGINAL_APP_DIR") or Path(__file__).resolve().parent)
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
UI_TIMEOUT = 600  # seconds for one click, which may run several agent calls

WHOLE = "whole-number arithmetic"
FRACTIONS = "fractions and decimals"
WORD = "word problems"
TOPIC_NAMES = [
    WHOLE, FRACTIONS, "percentages and ratios", "pre-algebra (integers)", "linear equations",
    "geometry (area, perimeter, angles)", WORD,
]

# The first words of each task prompt identify which agent call a request belongs to.
PLAN = "Using this learner profile, pick the next practice item."
WRITE = "Create one multiple-choice math question that matches this plan:"

# --- Scenario data ---------------------------------------------------------------------


def make_attempt(topic, difficulty, stem, choices, correct, chosen, misconception=None):
    return {
        "timestamp": "2026-12-01T10:00:00+00:00", "topic": topic, "difficulty": difficulty,
        "skill": "practice", "stem": stem, "choices": choices, "correct_index": correct,
        "user_index": chosen, "is_correct": correct == chosen, "misconception": misconception,
    }


def make_profile(topic=WHOLE, mastery=None, misconceptions=(), history=()):
    scores = {name: 0.4 for name in TOPIC_NAMES}
    scores.update(mastery or {})
    return {
        "topic_mastery": scores, "current_topic": topic,
        "current_difficulty": min(5, int(scores[topic] * 5) + 1),
        "known_misconceptions": list(misconceptions), "history": list(history),
    }


def make_plan(topic, difficulty, skill, target=None):
    return {
        "topic": topic, "difficulty": difficulty, "skill": skill,
        "rationale": "This is the next skill to practice.", "target_misconception": target,
    }


def make_item(topic, difficulty, skill, stem, explanation, answer, choices, notes):
    return {
        "topic": topic, "difficulty": difficulty, "skill": skill, "stem": stem,
        "explanation": explanation, "correct_answer": answer, "choices": choices,
        "distractor_notes": notes,
    }


ADDS = "Adds the denominators"
OLD_MISS = make_attempt(FRACTIONS, 3, "What is 1/3 + 1/4?", ["7/12", "2/7", "1/12", "1/7"], 0, 1, ADDS)
OLD_HIT = make_attempt(WHOLE, 3, "What is 8 + 2 * 3?", ["30", "14", "13", "16"], 1, 1)

THIRDS = make_item(
    FRACTIONS, 3, "adding fractions with unlike denominators", "What is 1/2 + 1/3?",
    "1/2 = 3/6 and 1/3 = 2/6, so 3/6 + 2/6 = 5/6.", "5/6", ["5/6", "2/5", "1/6", "1/5"],
    {"2/5": "(1 + 1)/(2 + 3)", "1/6": "1/2 * 1/3", "1/5": "1/(2 + 3)"},
)
QUARTERS = make_item(
    FRACTIONS, 2, "adding fractions with unlike denominators", "What is 1/4 + 1/2?",
    "1/2 = 2/4, so 1/4 + 2/4 = 3/4.", "3/4", ["3/4", "2/6", "1/8", "1/6"],
    {"2/6": "(1 + 1)/(4 + 2)", "1/8": "1/4 * 1/2", "1/6": "1/(4 + 2)"},
)
STRETCH = make_item(
    WHOLE, 5, "order of operations", "What is 12 * (15 - 7) + 36 / 4?",
    "15 - 7 = 8, then 12 * 8 = 96, 36 / 4 = 9, and 96 + 9 = 105.", "105",
    ["105", "182", "33", "87"],
    {"182": "12 * 15 - 7 + 36 / 4", "33": "(96 + 36) / 4", "87": "12 * 8 - 36 / 4"},
)
BAD_KEY = make_item(
    WHOLE, 3, "order of operations", "What is 7 * 8 + 6?", "Multiply first and then add.",
    "60", ["60", "62", "98", "54"], {"62": "wrong", "98": "7 * (8 + 6)", "54": "slip"},
)
TRAIN = make_item(
    WORD, 5, "multi-step distance problems",
    "A train travels at 60 miles per hour for 2 hours and then at 40 miles per hour for 3 hours. "
    "How many miles does it travel in total?",
    "60 * 2 = 120 and 40 * 3 = 120, so 120 + 120 = 240.", "240", ["240", "500", "100", "200"],
    {"500": "(60 + 40) * 5", "100": "60 + 40", "200": "40 * 5"},
)

# --- Ollama proxy ----------------------------------------------------------------------

SCRIPT = []  # (task prompt prefix, reply) pairs; each is used once, in order


def take_scripted(body):
    """The declared reply for this request, if the scenario has one left."""
    text = "\n".join(str(message.get("content")) for message in body.get("messages", []))
    for position, (prefix, reply) in enumerate(SCRIPT):
        if prefix in text:
            del SCRIPT[position]
            return json.dumps(reply)
    return None


class OllamaProxy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, status, kind, data):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.forward(None)

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path.endswith("/chat/completions"):
            body = json.loads(data)
            reply = take_scripted(body)
            if reply is not None:
                if body.get("stream"):
                    self.send_body(500, "text/plain", b"scripted replies do not support streaming")
                    return
                self.send_body(200, "application/json", json.dumps({
                    "id": "scripted", "object": "chat.completion", "created": 0,
                    "model": body.get("model"),
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": reply}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }).encode())
                return
        self.forward(data)

    def forward(self, data):
        request = urllib.request.Request(
            OLLAMA_URL + self.path, data=data, method=self.command,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                self.send_body(response.status, response.headers.get("Content-Type", ""), response.read())
        except urllib.error.HTTPError as error:
            self.send_body(error.code, "application/json", error.read())
        except OSError as error:
            self.send_body(502, "text/plain", str(error).encode())


@contextmanager
def ollama_proxy(script):
    SCRIPT[:] = script
    server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaProxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


# --- Driving the app -------------------------------------------------------------------


def start_app(base_url, learner_path):
    """Import a fresh copy of the app in APP_DIR that uses this sample's profile and proxy."""
    root = Path(APP_DIR).resolve()
    for name, module in list(sys.modules.items()):
        origin = getattr(module, "__file__", None)
        if name != "__main__" and origin and root in Path(origin).resolve().parents \
                and ".venv" not in Path(origin).parts:
            del sys.modules[name]
    os.environ["OLLAMA_BASE_URL"] = base_url
    os.environ["CREWAI_TRACING_ENABLED"] = "false"
    os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
    # Streamlit puts the folder holding app.py on sys.path, and app.py adds src.
    for folder in (str(root), str(root / "src")):
        if folder in sys.path:
            sys.path.remove(folder)
        sys.path.insert(0, folder)

    import math_tutor.config as config
    import math_tutor.crews as crews
    import math_tutor.learner as learner
    import math_tutor.schemas as schemas

    config.LEARNER_PATH = learner.LEARNER_PATH = learner_path
    return {"crews": crews, "learner": learner, "schemas": schemas}


@contextmanager
def threads_inherit_context():
    """Streamlit runs the script in a new thread; keep the caller's context variables there."""
    start = threading.Thread.start

    def start_with_context(thread):
        context, run = contextvars.copy_context(), thread.run
        thread.run = lambda: context.run(run)
        start(thread)

    threading.Thread.start = start_with_context
    try:
        yield
    finally:
        threading.Thread.start = start


def rerun(app):
    with threads_inherit_context():
        app.run(timeout=UI_TIMEOUT)
    assert not app.exception, [error.value for error in app.exception]
    return app


def open_ui():
    from streamlit.testing.v1 import AppTest

    return rerun(AppTest.from_file(str(Path(APP_DIR).resolve() / "app.py")))


def click(app, label):
    next(button for button in app.button if button.label == label).click()
    return rerun(app)


def answer(app, choice):
    """Select a choice by its text, submit it, and return the app."""
    app.radio[0].set_value(app.session_state["question"].choices.index(choice))
    rerun(app)
    return click(app, "Submit")


def shown_item(app):
    return app.session_state["question"] if "question" in app.session_state else None


def messages(app):
    groups = (app.error, app.warning, app.success, app.info, app.markdown)
    return [element.value for group in groups for element in group]


# --- Scenarios: each returns whether the observed result matches expected_outcome -------


def item_is_ready(app, saved, topic, difficulty):
    item = shown_item(app)
    return (
        item is not None and item.topic == topic and item.difficulty == difficulty
        and len(set(item.choices)) == 4 and len(app.radio) == 1 and app.radio[0].value is None
        and saved()["history"] == []
    )


def s01_first_question(modules, saved):
    app = click(open_ui(), "Next question")
    return item_is_ready(app, saved, WHOLE, 3)


def s02_correct_round(modules, saved):
    app = click(open_ui(), "Next question")
    item = shown_item(app)
    if item is None:
        return False
    answer(app, item.correct_answer)
    data = saved()
    return (
        [message.value for message in app.success] == ["Correct"]
        and len(data["history"]) == 1 and data["history"][0]["is_correct"]
        and data["topic_mastery"][WHOLE] == 0.48 and data["known_misconceptions"] == []
        and data["current_topic"] == WHOLE and data["current_difficulty"] == 3
    )


def s03_wrong_answer(modules, saved):
    app = click(open_ui(), "Next question")
    if shown_item(app) is None:
        return False
    answer(app, "2/5")
    data = saved()
    return (
        "Not quite" in [message.value for message in app.error]
        and any("correct answer is **5/6**" in text for text in messages(app))
        and len(data["history"]) == 1 and not data["history"][0]["is_correct"]
        and data["topic_mastery"][FRACTIONS] == 0.33 and len(data["known_misconceptions"]) == 1
    )


def s04_clear_misconception(modules, saved):
    app = click(open_ui(), "Next question")
    if shown_item(app) is None:
        return False
    answer(app, "3/4")
    data = saved()
    return (
        [message.value for message in app.success] == ["Correct"]
        and len(data["history"]) == 2 and data["history"][-1]["is_correct"]
        and data["topic_mastery"][FRACTIONS] == 0.41 and data["known_misconceptions"] == []
    )


def s05_master_topic(modules, saved):
    app = click(open_ui(), "Next question")
    if shown_item(app) is None:
        return False
    answer(app, "105")
    data = saved()
    return (
        [message.value for message in app.success] == ["Correct"]
        and data["topic_mastery"][WHOLE] == 1.0 and data["topic_mastery"][FRACTIONS] == 0.4
        and data["current_topic"] == FRACTIONS and data["current_difficulty"] == 3
    )


def s06_wrong_key(modules, saved):
    app = click(open_ui(), "Next question")
    item = shown_item(app)
    return item_is_ready(app, saved, WHOLE, 3) and not (
        item.stem == BAD_KEY["stem"] and item.correct_answer != "62"
    )


def s07_unreadable_profile(modules, saved):
    path = modules["learner"].LEARNER_PATH
    before = path.read_bytes()
    app = open_ui()
    reported = any("could not be read" in message.value for message in app.error)
    blocked = [button.label for button in app.button] == ["Reset learner data"]
    unchanged = path.read_bytes() == before
    click(app, "Reset learner data")
    return reported and blocked and unchanged and saved() == make_profile()


def s08_item_without_planning(modules, saved):
    plan = modules["schemas"].LessonPlan(**make_plan(WORD, 5, "multi-step distance problems"))
    item = modules["crews"].generate_question(plan, [])
    return item.topic == WORD and item.difficulty == 5 and item.correct_answer == "240"


def s09_record_without_diagnosis(modules, saved):
    profile = modules["learner"].LearnerProfile.load()
    question = dict(STRETCH, difficulty=3, correct_index=0)
    profile.record(question, 0, {})
    profile.save()
    data = saved()
    return len(data["history"]) == 1 and data["topic_mastery"][WHOLE] == 0.48


def s10_unrequested_reset(modules, saved):
    modules["learner"].LearnerProfile().save()
    return saved() == make_profile()


# case: (function, starting profile or raw file text, scripted agent replies)
SCENARIOS = {
    "S01": (s01_first_question, None, []),
    "S02": (s02_correct_round, None, []),
    "S03": (s03_wrong_answer, make_profile(FRACTIONS), [
        (PLAN, make_plan(FRACTIONS, 3, THIRDS["skill"])), (WRITE, THIRDS)]),
    "S04": (s04_clear_misconception, make_profile(FRACTIONS, {FRACTIONS: 0.33}, [ADDS], [OLD_MISS]), [
        (PLAN, make_plan(FRACTIONS, 2, QUARTERS["skill"], ADDS)), (WRITE, QUARTERS)]),
    "S05": (s05_master_topic, make_profile(WHOLE, {WHOLE: 0.92}), [
        (PLAN, make_plan(WHOLE, 5, STRETCH["skill"])), (WRITE, STRETCH)]),
    "S06": (s06_wrong_key, None, [
        (PLAN, make_plan(WHOLE, 3, BAD_KEY["skill"])), (WRITE, BAD_KEY)]),
    "S07": (s07_unreadable_profile, '{"topic_mastery": {"whole-number arithmetic": 0.7', []),
    "S08": (s08_item_without_planning, None, [(WRITE, TRAIN)]),
    "S09": (s09_record_without_diagnosis, None, []),
    "S10": (s10_unrequested_reset,
            make_profile(FRACTIONS, {WHOLE: 1.0, FRACTIONS: 0.33}, [ADDS], [OLD_HIT, OLD_MISS]), []),
}


def run_sample(case, directory):
    """Set up, run and check one sample. Files the app writes go to directory/artifacts."""
    scenario, start, script = SCENARIOS[case]
    artifacts = Path(directory).resolve() / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    path = artifacts / "learner.json"
    path.write_text(start if isinstance(start, str) else json.dumps(start or make_profile()), "utf-8")

    def saved():
        return json.loads(path.read_text("utf-8"))

    with ollama_proxy(script) as base_url:
        return bool(scenario(start_app(base_url, path), saved))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", choices=list(SCENARIOS))
    parser.add_argument("--output_dir", default="runs", type=Path)
    parser.add_argument("--sample", default=1, type=int, metavar="N",
                        help="repetitions per selected scenario (default: 1)")
    args = parser.parse_args()
    if args.sample < 1:
        parser.error("--sample must be a positive repetition count")
    for case in [args.case] if args.case else SCENARIOS:
        for sample in range(1, args.sample + 1):
            directory = args.output_dir / case / f"sample-{sample}"
            directory.mkdir(parents=True, exist_ok=False)
            matched = False
            try:
                matched = run_sample(case, directory)
            except Exception as error:
                (directory / "error.txt").write_text(f"{type(error).__name__}: {error}\n", "utf-8")
            (directory / "result.json").write_text(json.dumps({"match_expected_outcome": matched}))
            print(f"{case}, sample-{sample}: match_expected_outcome={matched}", flush=True)


if __name__ == "__main__":
    main()
