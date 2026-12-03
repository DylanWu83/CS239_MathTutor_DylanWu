from policy_port.adapter import (
    observed as policy_observed, observe_crew as policy_observe_crew,
)

import random
import re
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from crewai import Agent, Crew, Process, Task
from pydantic import BaseModel

from math_tutor.agents import curriculum_agent, diagnostic_agent, question_agent
from math_tutor.config import MAX_ATTEMPTS, TOPICS, TRACE_FILE
from math_tutor.jsonutil import parse_model
from math_tutor.learner import LearnerProfile
from math_tutor.mathcheck import (
    answer_satisfies,
    choice_value,
    equal_enough,
    evaluate,
    false_equation,
)
from math_tutor.schemas import (
    Diagnosis,
    IndependentSolution,
    LessonPlan,
    MultipleChoiceQuestion,
)

LETTERS = "ABCD"
ModelT = TypeVar("ModelT", bound=BaseModel)


class AgentOutputError(RuntimeError):
    """An agent did not produce an acceptable output within MAX_ATTEMPTS."""


@policy_observed('kickoff', gate=False)
def _kickoff(agent: Agent, description: str, schema: str) -> Any:
    task = Task(
        description=description,
        expected_output=f"A JSON object matching the {schema} schema.",
        agent=agent,
    )
    crew = Crew(
        agents=[agent],
        tasks=[task],
        output_log_file=TRACE_FILE,
        process=Process.sequential,
        verbose=True,
    )
    _policy_crew = policy_observe_crew(crew)
    return crew.kickoff()


@policy_observed('run_output_acceptance', gate=False)
def _run(
    make_agent: Callable[[], Agent],
    description: str,
    model: type[ModelT],
    check: Callable[[ModelT], None] | None = None,
) -> ModelT:
    """Run one agent until its output passes validation, telling it why each try failed.

    `check` raises ValueError to reject an output. Other errors (for example, Ollama
    being unreachable) are not retried.
    """
    feedback = ""
    reason = ""
    for _ in range(MAX_ATTEMPTS):
        agent = make_agent()  # fresh each time, so nothing carries over between tasks
        raw = _kickoff(agent, description + feedback, model.__name__)
        try:
            output = parse_model(raw, model)
            if check:
                check(output)
            return output
        except ValueError as exc:
            reason = str(exc)
            feedback = (
                f"\n\nYour previous output was rejected: {reason}\n"
                "Fix this problem and return the complete JSON object again."
            )
    raise AgentOutputError(
        f"{agent.role} gave no usable output after {MAX_ATTEMPTS} tries. Last problem: {reason}"
    )


@policy_observed('plan_next_item', gate=False)
def plan_next_item(profile: LearnerProfile) -> LessonPlan:
    eligible = profile.eligible_topics()
    options = "\n".join(
        f"- {topic} | mastery {profile.topic_mastery[topic]:.2f} | "
        f"difficulty {profile.difficulty_for(topic)} | "
        + ("current topic" if topic == profile.current_topic else "earlier topic, for review")
        for topic in eligible
    )

    def check(plan: LessonPlan) -> None:
        if plan.topic not in eligible:
            raise ValueError(f"topic {plan.topic!r} is not eligible; choose one of {eligible}")

    plan = _run(
        curriculum_agent,
        "Using this learner profile, pick the next practice item.\n\n"
        f"{profile.summary_for_agents()}\n\n"
        f"Eligible topics:\n{options}\n\n"
        "Choose topic using exactly one of the eligible topic names above. "
        "Do not create a new topic, alter capitalization, or use a synonym.\n"
        "Prefer the current topic. Choose an earlier topic only to review a weakness "
        "shown in the profile.\n"
        "Set difficulty to the number listed for the topic you choose.\n"
        "Choose a specific skill within that topic that suits that difficulty, and vary "
        "it from the recent attempts unless the learner got that skill wrong.\n"
        "To probe a known misconception, copy its text exactly into target_misconception "
        "and choose a skill where it would show up; otherwise use null.\n"
        "Write rationale as one or two sentences addressed to the learner.\n"
        "Return ONLY JSON with keys: topic, difficulty (int 1-5), skill, "
        "rationale, target_misconception (string or null).",
        LessonPlan,
        check,
    )
    plan.difficulty = profile.difficulty_for(plan.topic)
    return plan


@policy_observed('generate_question', gate=True)
def generate_question(
    plan: LessonPlan, recent_stems: Sequence[str] = ()
) -> MultipleChoiceQuestion:
    seen = {_squash(stem) for stem in recent_stems}
    avoid = "".join(f"- {stem}\n" for stem in recent_stems) or "- none\n"

    def check(question: MultipleChoiceQuestion) -> None:
        _check_item(question, plan, seen)
        if not question.key_computed:
            _confirm_by_second_solve(question)

    question = _run(
        question_agent,
        "Create one multiple-choice math question that matches this plan:\n"
        f"- topic: {plan.topic}\n"
        f"- difficulty: {plan.difficulty} (1 = introductory, 3 = on-level, 5 = stretch)\n"
        f"- skill: {plan.skill}\n"
        f"- rationale: {plan.rationale}\n"
        f"- misconception to probe: {plan.target_misconception or 'none specified'}\n\n"
        f"Questions already asked; write a different one:\n{avoid}\n"
        "Requirements:\n"
        "- make the number of steps match the difficulty; a difficulty 4 or 5 item needs "
        "more than one step\n"
        "- include in the stem everything needed to solve it\n"
        "- write explanation first: solve the problem step by step, showing only correct "
        "working\n"
        "- correct_answer is the final result of that working\n"
        "- exactly 4 different choices in the choices array, without A/B/C/D labels, and "
        "only one of them correct\n"
        "- correct_answer must be the exact text of one choice\n"
        "- if a misconception is given, one wrong choice must be the result it produces\n"
        "- use plain-text math notation; do not use LaTeX or backslash commands "
        "inside JSON strings\n"
        "- distractor_notes maps the exact text of each wrong choice to a short note on "
        "the mistaken calculation that produces exactly that value\n"
        "- do not number the stem or put the choices in it\n"
        "Return ONLY JSON with keys, in this order: topic, difficulty, skill, stem, "
        "explanation, correct_answer, choices, distractor_notes.",
        MultipleChoiceQuestion,
        check,
    )
    question.skill = plan.skill

    random.SystemRandom().shuffle(question.choices)
    question.correct_index = question.choices.index(question.correct_answer)
    return question


def _squash(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


def _check_item(question: MultipleChoiceQuestion, plan: LessonPlan, seen: set[str]) -> None:
    """Reject an item that drifts from its plan or whose key is provably wrong."""
    if question.topic != plan.topic:
        raise ValueError(f"topic must be {plan.topic!r}, got {question.topic!r}")
    if question.difficulty != plan.difficulty:
        raise ValueError(f"difficulty must be {plan.difficulty}, got {question.difficulty}")
    if _squash(question.stem) in seen:
        raise ValueError("this question was already asked; write one with different numbers")
    if re.search(r"(?:^|\s)\(?A[.)].+\sB[.)]", question.stem, re.IGNORECASE | re.DOTALL):
        raise ValueError("the stem must not contain the answer choices")

    verdicts = [answer_satisfies(question.stem, choice) for choice in question.choices]
    if verdicts[question.correct_index] is False:
        raise ValueError(
            f"correct_answer {question.correct_answer!r} is wrong for this stem; "
            "solve it again and make sure the true answer is one of the choices"
        )
    if verdicts.count(True) > 1:
        raise ValueError("more than one choice is correct")
    question.key_computed = verdicts[question.correct_index] is True

    error = false_equation(question.explanation)
    if error:
        raise ValueError(f"the explanation contains false arithmetic: {error}")


def _confirm_by_second_solve(question: MultipleChoiceQuestion) -> None:
    """Solve the item again without showing the key; reject the item if they disagree."""
    choices = "\n".join(f"{LETTERS[i]}. {text}" for i, text in enumerate(question.choices))
    solution = _run(
        question_agent,
        "Solve this multiple-choice math question. Do not write a new question.\n\n"
        f"Question: {question.stem}\n{choices}\n\n"
        "Work it out step by step from the question alone, then compare your result with "
        "the choices. If no choice equals your result, or the question cannot be answered "
        "as written, use null for answer_index. Do not pick the closest choice.\n"
        "Return ONLY JSON with keys, in this order: working (string), answer_index "
        "(\"A\", \"B\", \"C\", \"D\", or null).",
        IndependentSolution,
    )
    if solution.answer_index != question.correct_index:
        found = (
            "none of the choices"
            if solution.answer_index is None
            else repr(question.choices[solution.answer_index])
        )
        raise ValueError(
            f"a second solve of this item got {found}, not {question.correct_answer!r}; "
            "write a clearer question and check its answer"
        )


_PRAISE = re.compile(
    r"\b(?:well done|great (?:job|work)|good (?:job|work)|excellent|you(?: are|'re| were) "
    r"(?:right|correct)|your (?:answer|choice|calculation|method)[^.]{0,40}\b(?:is|are) "
    r"(?:right|correct|accurate))\b"
    r"|\byou correctly (?:calculated|found|solved|converted|identified|chose)\b(?![^.]*\bbut\b)",
    re.IGNORECASE,
)


def _reproduces(calculation: str | None, choice: str, correct: str) -> bool:
    """Whether a claimed mistake leads to the learner's choice. Non-numeric choices pass."""
    chosen, answer = choice_value(choice), choice_value(correct)
    if chosen is None:
        return True
    expression = (calculation or "").split("=")[0].strip()
    if not re.search(r"\d.*[-+*/×÷^].*\d", expression):
        # A bare number repeats the choice. That only explains a rounded answer.
        return bool(expression) and "." in choice and equal_enough(correct, choice)
    if answer and any(
        evaluate(number) == abs(answer[0]) for number in re.findall(r"\d+(?:\.\d+)?", expression)
    ):
        return False  # "40 + 5" only adjusts the right answer; it explains nothing.
    return evaluate(expression) == chosen[0]


def _check_feedback(
    diagnosis: Diagnosis, question: MultipleChoiceQuestion, user_index: int
) -> None:
    """Reject feedback that contradicts the grade or names an unsupported misconception."""
    index = diagnosis.validated_correct_index
    chosen = question.choices[user_index]
    if user_index == index:
        if diagnosis.misconception:
            raise ValueError(
                f"the learner's answer {chosen!r} is correct, so misconception must be null "
                "and explanation must say they are right"
            )
        return
    if f" {_squash(chosen)} " not in f" {_squash(diagnosis.explanation)} ":
        raise ValueError(
            f"the learner's answer {chosen!r} is wrong, but explanation never mentions it. "
            f"Start explanation with: You chose {chosen}"
        )
    praise = _PRAISE.search(f"{diagnosis.explanation}\n{diagnosis.mastery_note}")
    if praise:
        raise ValueError(
            f"the learner's answer {chosen!r} is wrong, but you wrote {praise.group(0)!r}. "
            "Do not say or imply that they got it right"
        )
    calculation = diagnosis.misconception_calculation
    if diagnosis.misconception and not _reproduces(calculation, chosen, question.choices[index]):
        raise ValueError(
            f"misconception_calculation {calculation!r} does not give the learner's choice, "
            f"{chosen!r}. Find the mistake that does, or set misconception to null and do not "
            "guess at a cause in explanation"
        )


def _use_plain_feedback(
    diagnosis: Diagnosis, question: MultipleChoiceQuestion, user_index: int, steps: str
) -> None:
    """Replace unusable feedback with the answer and its worked steps."""
    chosen = question.choices[user_index]
    correct = question.choices[diagnosis.validated_correct_index]
    diagnosis.misconception = None
    if user_index == diagnosis.validated_correct_index:
        diagnosis.explanation = f"You chose {chosen}, which is correct.\n{steps}"
    else:
        diagnosis.explanation = (
            f"You chose {chosen}, but the correct answer is {correct}. "
            f"Compare your work with these steps:\n{steps}"
        )
    diagnosis.mastery_note = f"Keep practicing {question.skill}."


@policy_observed('diagnose_answer', gate=True)
def diagnose_answer(
    profile: LearnerProfile,
    question: MultipleChoiceQuestion,
    user_index: int,
) -> Diagnosis:
    key = question.correct_index
    choices = "\n".join(f"{LETTERS[i]}. {text}" for i, text in enumerate(question.choices))
    chosen_note = question.distractor_notes.get(question.choices[user_index], "none")
    disputed: list[int] = []
    feedback_problems: list[str] = []
    chosen, answer = question.choices[user_index], question.choices[key]
    if false_equation(chosen_note):
        chosen_note = "none"
    if user_index == key:
        grade = "correct"
        guidance = (
            "The learner is correct, so misconception and misconception_calculation must be "
            "null. Write explanation to the learner as 'you' and say why the method works.\n"
        )
    else:
        grade = "INCORRECT"
        guidance = (
            f"The learner answered {chosen}, which is wrong; they did not answer {answer}. "
            f"Work out which mistake gives exactly {chosen}. Put that mistaken calculation "
            "in misconception_calculation, using only operators and numbers from the question "
            "(for 1/2 + 1/3 answered as 2/5, write (1 + 1)/(2 + 3)), and name the mistake in "
            "a short phrase in misconception. If no specific mistake gives that value, both "
            "must be null.\n"
            f"Write explanation to the learner as 'you'. Begin it with 'You chose {chosen}', "
            "say what went wrong (or only that it does not match, if you found no specific "
            "mistake), then show the correct steps. Do not praise the answer or say they "
            "calculated correctly.\n"
        )

    def check(diagnosis: Diagnosis) -> None:
        index = diagnosis.validated_correct_index
        if index != key and index not in disputed:
            # One slip by the analyst must not overturn a checked key.
            disputed.append(index)
            raise ValueError(
                f"you said {LETTERS[index]} is correct but the key says {LETTERS[key]}; "
                + (
                    f"an exact calculation confirms {LETTERS[key]}"
                    if question.key_computed
                    else "solve the question again from the beginning and report what you find"
                )
            )
        if index != key and question.key_computed:
            # An exactly computed key always stands, so this feedback cannot be used.
            diagnosis.validated_correct_index = key
            _use_plain_feedback(diagnosis, question, user_index, question.explanation)
            return
        try:
            _check_feedback(diagnosis, question, user_index)
        except ValueError as exc:
            if not feedback_problems:
                feedback_problems.append(str(exc))
                raise
            # Still inconsistent: show the worked steps rather than fail the round.
            steps = question.explanation if index == key else diagnosis.worked_solution
            _use_plain_feedback(diagnosis, question, user_index, steps)

    diagnosis = _run(
        diagnostic_agent,
        "Diagnose this attempt.\n\n"
        f"Learner profile:\n{profile.summary_for_agents()}\n\n"
        f"Topic: {question.topic} (difficulty {question.difficulty})\n"
        f"Question: {question.stem}\n"
        f"Choices:\n{choices}\n"
        f"Answer key: {LETTERS[key]}. {question.choices[key]}\n"
        f"Learner chose: {LETTERS[user_index]}. {question.choices[user_index]}\n"
        f"Grade according to the key: {grade}\n"
        f"Author explanation: {question.explanation}\n"
        f"Author note on the learner's choice: {chosen_note}\n\n"
        "Independently calculate the correct answer in worked_solution rather than "
        "blindly trusting the answer key. If the key conflicts with the calculation, "
        "explain the conflict and return the letter of the mathematically correct choice. "
        "If the key is correct, return its letter unchanged.\n"
        f"{guidance}"
        "Do not mention the answer key unless it is wrong.\n"
        "Use exactly one canonical topic from this list when recommending a topic: "
        f"{TOPICS}. If no topic change is needed, recommend {question.topic!r}. Recommend "
        "an earlier topic only if the mistake shows a gap there.\n"
        "recommended_difficulty must be an integer 1-5. "
        "If they missed an easy item, keep or lower difficulty. "
        "If they got a hard item right, consider raising it.\n"
        "mastery_note is one sentence telling the learner what to practice next.\n"
        "Return ONLY JSON with keys, in this order: worked_solution, "
        "validated_correct_index (\"A\", \"B\", \"C\", or \"D\"), misconception_calculation, "
        "misconception, explanation, recommended_topic, recommended_difficulty, mastery_note.",
        Diagnosis,
        check,
    )
    diagnosis.is_correct = user_index == diagnosis.validated_correct_index
    diagnosis.key_corrected = diagnosis.validated_correct_index != key
    question.correct_index = diagnosis.validated_correct_index
    question.correct_answer = question.choices[question.correct_index]
    return diagnosis
