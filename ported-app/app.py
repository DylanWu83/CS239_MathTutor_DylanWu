from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import streamlit as st
from policy_port.adapter import (
    ui_context as policy_ui_context, main_context as policy_main_context,
    reset_item as policy_reset_item, observed as policy_observed,
    monitor_callback as policy_monitor_callback,
)

from math_tutor.config import DIFFICULTY_LABELS, OLLAMA_MODEL, TRACING_ENABLED
from math_tutor.crews import AgentOutputError, diagnose_answer, generate_question, plan_next_item
from math_tutor.learner import LearnerProfile
from math_tutor.schemas import Diagnosis, MultipleChoiceQuestion

with policy_ui_context(globals()):
    st.set_page_config(page_title="Adaptive Math Tutor", page_icon="∫", layout="centered")


def _md(text: str) -> str:
    """Show agent text literally: "$5 and $3" is not LaTeX and "2 * 3 * 4" is not italics."""
    return re.sub(r"([\\`*_{}\[\]#$~<>|])", r"\\\1", text).replace("\n", "  \n")


def _profile() -> LearnerProfile:
    if "profile" not in st.session_state:
        st.session_state.profile = LearnerProfile.load()
    return st.session_state.profile


@policy_reset_item
def _reset_item() -> None:
    st.session_state.pop("plan", None)
    st.session_state.pop("question", None)
    st.session_state.pop("diagnosis", None)
    st.session_state.pop("picked", None)


@policy_monitor_callback("reset_learner_helper")
def _reset_learner() -> None:
    profile = LearnerProfile()
    profile.save()
    st.session_state.profile = profile
    _reset_item()
    st.rerun()


@policy_main_context
def main() -> None:
    st.title("Adaptive Math Tutor")
    st.caption(f"CrewAI agents on local Ollama · model `{OLLAMA_MODEL}`")
    if TRACING_ENABLED:
        st.warning(
            "CrewAI tracing is on, so prompts and learner data may be uploaded to "
            "app.crewai.com. Set `CREWAI_TRACING_ENABLED=false` in `.env` to stay local."
        )
    try:
        profile = _profile()
    except (OSError, ValueError) as exc:
        st.error("The saved learner profile could not be read. It has not been changed.")
        st.code(str(exc))
        if st.button("Reset learner data"):
            _reset_learner()
        return

    with st.sidebar:
        st.subheader("Learner")
        st.write(f"**Focus:** {profile.current_topic}")
        st.write(
            f"**Difficulty:** {profile.current_difficulty} "
            f"({DIFFICULTY_LABELS[profile.current_difficulty]})"
        )
        st.write(f"**Questions answered:** {len(profile.history)}")
        if profile.history:
            correct = sum(1 for a in profile.history if a.is_correct)
            st.write(f"**Accuracy:** {correct / len(profile.history):.0%}")
        st.markdown("**Mastery**")
        for topic, score in profile.topic_mastery.items():
            st.progress(score, text=f"{topic}: {score:.0%}")
        if profile.known_misconceptions:
            st.markdown("**Misconceptions**")
            for item in profile.known_misconceptions[-5:]:
                st.write(f"- {_md(item)}")
        if st.button("Reset learner data"):
            _reset_learner()

    question: MultipleChoiceQuestion | None = st.session_state.get("question")
    diagnosis: Diagnosis | None = st.session_state.get("diagnosis")

    if diagnosis and question:
        _render_feedback(profile, question, diagnosis)
        return

    if question is None:
        st.write(
            "Click 'Next question' to get your next question. "
            "The curriculum agent will choose a skill based on your mastery, "
            "and the question generator will write a new multiple-choice question."
        )
        if st.button("Next question", type="primary"):
            try:
                with st.spinner("Curriculum agent is choosing the next skill…"):
                    plan = plan_next_item(profile)
                with st.spinner("Question generator is writing and checking an item…"):
                    question = generate_question(plan, profile.recent_stems(plan.topic))
            except AgentOutputError as exc:
                st.error(f"No question this time: {_md(str(exc))}")
                st.info("Nothing was recorded. Click Next question to try again.")
                return
            except Exception as exc:
                st.error(f"The local agents could not finish this round: {_md(str(exc))}")
                st.info("Check that Ollama is running, then click Next question to try again.")
                return
            st.session_state.plan = plan
            st.session_state.question = question
            st.rerun()
        return

    plan = st.session_state.get("plan")
    if plan:
        st.info(f"**Why this question:** {_md(plan.rationale)}")

    st.markdown(f"**Topic:** {question.topic} · **Skill:** {_md(question.skill)}")
    st.markdown(f"### {_md(' '.join(question.stem.split()))}")

    labels = [f"{letter}. {_md(choice)}" for letter, choice in zip("ABCD", question.choices)]
    picked = st.radio("Your answer", options=list(range(4)), format_func=lambda i: labels[i], index=None)

    if st.button("Submit", type="primary", disabled=picked is None):
        try:
            with st.spinner("Diagnostic agent is reviewing your answer…"):
                result = diagnose_answer(profile, question, int(picked))
        except AgentOutputError:
            # The reason can name the correct choice, so keep it out of the UI.
            st.error("The diagnostic agent could not produce a reliable review of this answer.")
            st.info("Nothing was recorded. Click Submit to try again.")
            return
        except Exception as exc:
            st.error(f"The diagnostic agent could not finish: {_md(str(exc))}")
            st.info("Nothing was recorded. Click Submit to try again.")
            return
        profile.record(
            question.model_dump(),
            int(picked),
            result.model_dump(),
            target_misconception=plan.target_misconception if plan else None,
        )
        profile.save()
        st.session_state.diagnosis = result
        st.session_state.picked = int(picked)
        st.rerun()


@policy_observed("render_feedback", gate=True)
def _render_feedback(
    profile: LearnerProfile,
    question: MultipleChoiceQuestion,
    diagnosis: Diagnosis,
) -> None:
    picked = st.session_state.get("picked", 0)
    if diagnosis.is_correct:
        st.success("Correct")
    else:
        st.error("Not quite")
        st.write(
            f"You chose **{_md(question.choices[picked])}**. "
            f"The correct answer is **{_md(question.choices[question.correct_index])}**."
        )
    if diagnosis.key_corrected:
        st.info(
            "The question's original answer key was wrong. Your answer was graded against "
            "the corrected answer."
        )
    st.markdown("**Explanation**")
    st.write(_md(diagnosis.explanation))
    if diagnosis.misconception:
        st.warning(f"Likely misconception: {_md(diagnosis.misconception)}")
    st.markdown("**Next step**")
    st.write(_md(diagnosis.mastery_note))
    st.caption(
        f"Curriculum update → {profile.current_topic} at difficulty {profile.current_difficulty}"
    )
    if st.button("Continue", type="primary"):
        _reset_item()
        st.rerun()


if __name__ == "__main__":
    main()
