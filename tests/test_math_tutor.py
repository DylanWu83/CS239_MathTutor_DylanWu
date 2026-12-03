"""Automated checks. They replace the LLM with canned outputs, so Ollama is not needed.

Run from the repository root:  python -m unittest discover tests
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["CREWAI_TRACING_ENABLED"] = "false"

from streamlit.testing.v1 import AppTest  # noqa: E402

from math_tutor import agents, crews, learner  # noqa: E402
from math_tutor.config import TOPICS, difficulty_for_mastery  # noqa: E402
from math_tutor.jsonutil import parse_model  # noqa: E402
from math_tutor.learner import LearnerProfile  # noqa: E402
from math_tutor.mathcheck import answer_satisfies, choice_value, evaluate, false_equation  # noqa: E402
from math_tutor.schemas import Diagnosis, LessonPlan, MultipleChoiceQuestion  # noqa: E402

WHOLE, FRACTIONS, PERCENT = TOPICS[:3]


def plan_json(**changes):
    return {
        "topic": WHOLE, "difficulty": 3, "skill": "order of operations",
        "rationale": "Practice this next.", "target_misconception": None, **changes,
    }


def question_json(**changes):
    return {
        "topic": WHOLE, "difficulty": 3, "skill": "order of operations",
        "stem": "What is 6 + 4 * 5?", "explanation": "4 * 5 = 20, then 6 + 20 = 26.",
        "correct_answer": "26", "choices": ["50", "26", "34", "29"],
        "distractor_notes": {"50": "added first", "34": "swapped", "29": "slip"}, **changes,
    }


def diagnosis_json(**changes):
    return {
        "worked_solution": "6 + 20 = 26", "validated_correct_index": "B", "is_correct": True,
        "misconception": None, "explanation": "Multiply first, which 50 and 34 do not.", "recommended_topic": WHOLE,
        "recommended_difficulty": 3, "mastery_note": "Keep going.", **changes,
    }


def replies(*outputs):
    """Stand in for the LLM; each item is one agent output in order."""
    texts = [o if isinstance(o, str) else json.dumps(o) for o in outputs]
    return mock.patch.object(crews, "_kickoff", side_effect=texts)


class ParsingTests(unittest.TestCase):
    def test_fences_prose_and_raw_newlines(self):
        raw = 'Sure {ok}!\n``` json\n{"a": 1}\n```'
        self.assertRaises(ValueError, parse_model, raw, LessonPlan)
        text = json.dumps(plan_json(rationale="one@two")).replace("@", "\n")
        plan = parse_model(f"Here:\n``` json\n{text}\n```\nDone", LessonPlan)
        self.assertEqual(plan.rationale, "one\ntwo")

    def test_latex_is_repaired(self):
        text = json.dumps(plan_json(rationale="@")).replace(
            "@", r"\frac{1}{2} \times 3 \( x \)\nnext"
        )
        self.assertEqual(parse_model(text, LessonPlan).rationale, "1/2 × 3  x \nnext")

    def test_null_words_only_apply_to_fields(self):
        plan = parse_model(json.dumps(plan_json(target_misconception="None")), LessonPlan)
        self.assertIsNone(plan.target_misconception)
        question = parse_model(
            json.dumps(question_json(choices=["50", "26", "None", "29"])), MultipleChoiceQuestion
        )
        self.assertIn("None", question.choices)

    def test_topics(self):
        self.assertEqual(LessonPlan(**plan_json(topic="prealgebra")).topic, TOPICS[3])
        self.assertEqual(LessonPlan(**plan_json(topic="geometry")).topic, TOPICS[5])
        for topic in ("calculus", "Algebra II"):
            self.assertRaises(ValueError, LessonPlan, **plan_json(topic=topic))
        self.assertRaises(ValueError, parse_model, plan_json(topic=None), LessonPlan)

    def test_difficulty_bounds(self):
        self.assertEqual(LessonPlan(**plan_json(difficulty=0)).difficulty, 1)
        self.assertEqual(LessonPlan(**plan_json(difficulty="6")).difficulty, 5)
        for bad in ("hard", None, True, 2.5):
            self.assertRaises(ValueError, parse_model, plan_json(difficulty=bad), LessonPlan)

    def test_invalid_questions(self):
        for changes in (
            {"choices": ["26", "50", "34"]},
            {"choices": None},
            {"correct_answer": "27"},
            {"choices": ["26", "26", "34", "29"]},
            {"choices": ["26", "26.0", "34", "29"]},
        ):
            with self.subTest(changes):
                self.assertRaises(
                    ValueError, parse_model, question_json(**changes), MultipleChoiceQuestion
                )

    def test_choice_labels_are_stripped(self):
        question = MultipleChoiceQuestion(
            **question_json(choices=["A. 50", "B. 26", "C. 34", "D. 29"], correct_answer="B. 26")
        )
        self.assertEqual(question.choices, ["50", "26", "34", "29"])
        self.assertEqual(question.correct_index, 1)

    def test_distractor_notes_follow_their_choice(self):
        expected = {"50": "x", "34": "y", "29": "z"}
        for notes in (
            expected, {"0": "x", "2": "y", "3": "z"}, {"A": "x", "C": "y", "D": "z"},
            ["x", "y", "z"], ["x", "right", "y", "z"],
        ):
            with self.subTest(notes):
                question = MultipleChoiceQuestion(**question_json(distractor_notes=notes))
                self.assertEqual(question.distractor_notes, expected)

    def test_numeric_and_list_working_is_accepted(self):
        for working, expected in ((26, "26"), (["4 * 5 = 20"], "4 * 5 = 20")):
            diagnosis = Diagnosis(**diagnosis_json(worked_solution=working))
            self.assertEqual(diagnosis.worked_solution, expected)

    def test_choice_index_formats(self):
        for value in (1, "1", "B", "b.", "Choice B", "B. 26"):
            self.assertEqual(
                Diagnosis(**diagnosis_json(validated_correct_index=value)).validated_correct_index, 1
            )


class MathCheckTests(unittest.TestCase):
    def test_evaluate(self):
        for text, expected in {
            "-15 + 7 - 4 + 9": -3, "1/2 ÷ 1/4": 2, "2 1/2 + 1 1/2": 4, "2(3 + 4)": 14,
            "0.1 + 0.2": 0.3, "1,200 ÷ 4": 300, "3 x 4": 12, "-3^2": -9, "15% * 80": 12,
        }.items():
            with self.subTest(text):
                self.assertAlmostEqual(float(evaluate(text)), expected)
        for text in ("__import__('os')", "1/0", "9^9^9", "two", ""):
            self.assertIsNone(evaluate(text))

    def test_choice_value(self):
        self.assertEqual(choice_value("96 square meters"), (96, "square meters"))
        self.assertEqual(choice_value("x = -4"), (-4, ""))
        self.assertIsNone(choice_value("2:3"))
        self.assertIsNone(choice_value("It depends"))

    def test_answer_satisfies(self):
        for stem, choice, expected in (
            ("What is the result of the following expression: -15 + 7 - 4 + 9?", "7", False),
            ("What is the result of the following expression: -15 + 7 - 4 + 9?", "-3", True),
            ("What is 1/2 + 1/3?", "5/6", True),
            ("What is 25% of 80?", "20", True),
            ("Solve for x: 3x + 5 = 20", "x = 5", True),
            ("Solve for x: 3x + 5 = 20", "6", False),
            ("What is the value of y if 2(y - 3) = 10?", "8", True),
            ("If 3x + 5 = 20, what is the value of x?", "5", True),
            ("If 3x + 5 = 20, what is 2x?", "10", None),
            ("Simplify 6/8.", "3/4", None),
            ("Convert the fraction 3/8 to a decimal.", "0.375", True),
            ("What is the decimal equivalent of the fraction 7/16?", "0.44", False),
            ("What is 3/4 as a percentage?", "75%", True),
            ("What is the sum of 247 and 189?", "436", True),
            ("What is the difference between 9 and -4?", "13", True),
            ("What is the sum of 2 and 3 and 4?", "5", None),
            ("What is 2/3 as a decimal rounded to hundredths?", "0.67", None),
            ("What is the remainder of 17 ÷ 5?", "2", None),
            ("A garden is 12 meters by 8 meters. What is its area?", "96", None),
        ):
            with self.subTest(stem=stem, choice=choice):
                self.assertIs(answer_satisfies(stem, choice), expected)

    def test_false_equation(self):
        self.assertIsNotNone(false_equation("-12 + 9 = -3\n-12 + 9 = -3 + 9 = 6 + 1 = 7."))
        for text in (
            "4 * 5 = 20, then 6 + 20 = 26.", "x + 3 = 7, so x = 7 - 3 = 4.",
            "2x = 8, then x = 8 / 2 = 4", "10 / 3 = 3.33", "17 ÷ 5 = 3 remainder 2",
            "half of 10 + 2 = 7", "0.25 * 100 = 25%", "12 meters * 8 meters = 96",
            "3x + 4 - 4 = 10 - 4", "$5 * 3 = $15", "Area = 1/2 * 6 * 4 = 12 cm.",
            "20% of 50 = 10", "x/2 = 4", "5 + 3 = 2x",
        ):
            with self.subTest(text):
                self.assertIsNone(false_equation(text))


class LearnerTests(unittest.TestCase):
    def record(self, profile, correct, topic=WHOLE, target=None, **diagnosis):
        question = question_json(topic=topic, correct_index=1)
        return profile.record(
            question, 1 if correct else 0, diagnosis_json(**diagnosis), target_misconception=target
        )

    def test_new_learner_starts_on_level(self):
        profile = LearnerProfile()
        self.assertEqual(set(profile.topic_mastery.values()), {0.4})
        self.assertEqual((profile.current_topic, profile.current_difficulty), (WHOLE, 3))

    def test_difficulty_bands(self):
        scores = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
        self.assertEqual([difficulty_for_mastery(s) for s in scores], [1, 2, 3, 4, 5, 5])

    def test_recommendation_cannot_skip_ahead(self):
        for correct in (True, False):
            profile = LearnerProfile()
            self.record(profile, correct, recommended_topic=TOPICS[4])
            self.assertEqual(profile.current_topic, WHOLE)

    def test_recommendation_can_step_back_after_a_miss(self):
        profile = LearnerProfile(current_topic=PERCENT)
        self.record(profile, True, topic=PERCENT, recommended_topic=FRACTIONS)
        self.assertEqual(profile.current_topic, PERCENT)
        self.record(profile, False, topic=PERCENT, recommended_topic=FRACTIONS)
        self.assertEqual(profile.current_topic, FRACTIONS)

    def test_mastery_advances_to_next_unmastered_topic(self):
        profile = LearnerProfile()
        profile.topic_mastery.update({WHOLE: 0.95, FRACTIONS: 1.0})
        self.record(profile, True, recommended_topic=WHOLE)
        self.assertEqual((profile.current_topic, profile.current_difficulty), (PERCENT, 3))

    def test_everything_mastered_rotates_through_every_topic(self):
        profile = LearnerProfile(topic_mastery={t: 1.0 for t in TOPICS})
        visited = []
        for _ in TOPICS:
            topic = profile.eligible_topics()[0]
            visited.append(topic)
            self.record(profile, True, topic=topic)
        self.assertEqual(visited, TOPICS)

    def test_misconceptions(self):
        profile = LearnerProfile()
        self.record(profile, False, misconception="Adds before multiplying")
        self.record(profile, False, misconception="adds before multiplying")
        self.assertEqual(len(profile.known_misconceptions), 1)
        self.record(profile, True, misconception="ignored")  # unrelated success keeps it
        self.assertEqual(profile.known_misconceptions, ["adds before multiplying"])
        self.assertIsNone(profile.history[-1].misconception)
        self.record(profile, True, target="Adds before multiplying")
        self.assertEqual(profile.known_misconceptions, [])

    def test_old_profiles_are_repaired(self):
        profile = LearnerProfile(topic_mastery={"geometry": 1.4, WHOLE: 1.0}, current_topic=WHOLE)
        self.assertEqual(set(profile.topic_mastery), set(TOPICS))
        self.assertEqual(profile.topic_mastery[TOPICS[5]], 1.0)
        self.assertEqual((profile.current_topic, profile.current_difficulty), (FRACTIONS, 3))


class CrewTests(unittest.TestCase):
    def test_agents_have_no_tools_or_delegation(self):
        for make in (agents.curriculum_agent, agents.question_agent, agents.diagnostic_agent):
            agent = make()
            self.assertFalse(agent.tools)
            self.assertFalse(agent.allow_delegation)

    def test_plan_must_stay_on_eligible_topic(self):
        with replies(plan_json(topic=FRACTIONS), plan_json(difficulty=5)) as llm:
            plan = crews.plan_next_item(LearnerProfile())
        self.assertEqual((plan.topic, plan.difficulty), (WHOLE, 3))
        self.assertIn("not eligible", llm.call_args.args[1])

    def test_plan_fails_after_repeated_unsupported_topics(self):
        with replies(*[plan_json(topic="calculus")] * 3):
            self.assertRaises(crews.AgentOutputError, crews.plan_next_item, LearnerProfile())

    def test_wrong_key_from_trace3_is_rejected(self):
        bad = question_json(
            stem="What is the result of the following expression: -15 + 7 - 4 + 9?",
            choices=["-11", "11", "-7", "7"], correct_answer="7", explanation="It is 7.",
        )
        with replies(bad, question_json()) as llm:
            question = crews.generate_question(LessonPlan(**plan_json()))
        self.assertEqual(llm.call_count, 2)
        self.assertEqual(question.choices[question.correct_index], "26")
        self.assertTrue(question.key_computed)

    def test_question_must_match_plan_and_be_new(self):
        plan = LessonPlan(**plan_json())
        for bad, seen in (
            (question_json(topic=FRACTIONS), []),
            (question_json(difficulty=1), []),
            (question_json(), ["what is 6 + 4 * 5"]),
        ):
            good = question_json(stem="Calculate 6 + 4 * 5 now", key_computed=True)
            with self.subTest(bad), replies(bad, good, {"working": "26", "answer_index": "B"}):
                question = crews.generate_question(plan, seen)
                self.assertEqual(question.stem, good["stem"])
                self.assertFalse(question.key_computed)  # the model cannot claim this

    def test_second_solve_must_agree(self):
        story = question_json(stem="Sam has 6 pens and buys 4 packs of 5. How many pens now?")
        with replies(
            story, {"working": "none fit", "answer_index": None},
            story, {"working": "26", "answer_index": "B"},
        ) as llm:
            crews.generate_question(LessonPlan(**plan_json()))
        self.assertEqual(llm.call_count, 4)
        self.assertNotIn("4 * 5 = 20", llm.call_args.args[1])  # solver never sees the key

    def test_wrong_answer_is_never_praised(self):
        good = diagnosis_json(explanation="You chose 50. Multiply first: 4 * 5 = 20.")
        for text in (
            "You correctly calculated 6 + 4 * 5 as 26. Well done!",
            "You chose 50. Your answer is correct.",
        ):
            with self.subTest(text):
                _, result, calls = self.diagnose(0, diagnosis_json(explanation=text), good)
                self.assertEqual((result.explanation, calls), (good["explanation"], 2))

    def test_misconception_cannot_just_adjust_the_answer(self):
        self.assertFalse(crews._reproduces("26 + 24", "50", "26"))
        self.assertFalse(crews._reproduces("50", "50", "26"))
        self.assertTrue(crews._reproduces("0.437", "0.437", "0.4375"))
        self.assertTrue(crews._reproduces("(1 + 1)/(2 + 3)", "2/5", "5/6"))

    def diagnose(self, user_index, *outputs, computed=False):
        question = MultipleChoiceQuestion(**question_json(key_computed=computed))
        with replies(*outputs) as llm:
            result = crews.diagnose_answer(LearnerProfile(), question, user_index)
        return question, result, llm.call_count

    def test_one_slip_does_not_overturn_the_key(self):
        slip = diagnosis_json(validated_correct_index="A", is_correct=False)
        question, result, calls = self.diagnose(1, slip, diagnosis_json())
        self.assertEqual((question.correct_index, result.is_correct, calls), (1, True, 2))
        self.assertFalse(result.key_corrected)

    def test_repeated_independent_result_overrides_the_key(self):
        other = diagnosis_json(validated_correct_index="C", is_correct=True)
        question, result, _ = self.diagnose(2, other, other)
        self.assertEqual((question.correct_index, question.correct_answer), (2, "34"))
        self.assertTrue(result.is_correct and result.key_corrected)

    def test_computed_key_is_never_overridden(self):
        other = diagnosis_json(validated_correct_index="C")
        question, result, calls = self.diagnose(2, other, other, computed=True)
        self.assertEqual((question.correct_index, result.is_correct, calls), (1, False, 2))
        self.assertIn("You chose 34, but the correct answer is 26", result.explanation)

    def test_grade_comes_from_the_choices_not_the_model(self):
        _, result, calls = self.diagnose(0, diagnosis_json(is_correct=True))
        self.assertEqual((result.is_correct, calls), (False, 1))

    def test_misconception_on_a_correct_answer_is_retried(self):
        _, result, calls = self.diagnose(
            1, diagnosis_json(misconception="Adds first"), diagnosis_json()
        )
        self.assertEqual((result.is_correct, result.misconception, calls), (True, None, 2))

    def test_misconception_must_give_the_learners_choice(self):
        bad = diagnosis_json(misconception="Guess", misconception_calculation="6 + 4")
        good = diagnosis_json(misconception="Adds first", misconception_calculation="(6 + 4) * 5")
        _, result, calls = self.diagnose(0, bad, good)
        self.assertEqual((result.misconception, calls), ("Adds first", 2))
        _, result, calls = self.diagnose(0, bad, bad)
        self.assertEqual((result.misconception, calls), (None, 2))
        self.assertIn("You chose 50, but the correct answer is 26", result.explanation)


class AppTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "learner.json"
        patcher = mock.patch.object(learner, "LEARNER_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self):
        return AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()

    def click(self, app, label):
        next(b for b in app.button if b.label == label).click()
        app.run()
        self.assertFalse(app.exception)

    def test_full_round_and_reset(self):
        app = self.open()
        with replies(plan_json(rationale="Spend $5 and $3"), question_json()):
            self.click(app, "Next question")
        self.assertIn(r"\$5 and \$3", app.info[0].value)
        self.assertIsNone(app.radio[0].value)  # nothing is preselected
        self.assertTrue(next(b for b in app.button if b.label == "Submit").disabled)

        question = app.session_state["question"]
        wrong = question.choices.index("50")
        letter = "ABCD"[question.correct_index]
        app.radio[0].set_value(wrong).run()
        with replies("not json", "not json", "not json"):
            self.click(app, "Submit")
        self.assertEqual(json.loads(self.path.read_text("utf-8"))["history"], [])

        with replies(diagnosis_json(
            validated_correct_index=letter, misconception="Adds first",
            misconception_calculation="(6 + 4) * 5 = 50",
        )):
            self.click(app, "Submit")
        saved = json.loads(self.path.read_text("utf-8"))
        self.assertEqual(saved["known_misconceptions"], ["Adds first"])
        self.assertEqual(saved["topic_mastery"][WHOLE], 0.33)
        self.assertEqual(app.error[0].value, "Not quite")

        self.click(app, "Continue")
        self.click(app, "Reset learner data")
        self.assertEqual(LearnerProfile.load(), LearnerProfile())

    def test_unreadable_profile_is_reported_not_erased(self):
        self.path.write_text("{broken", encoding="utf-8")
        app = self.open()
        self.assertFalse(app.exception)
        self.assertEqual(self.path.read_text("utf-8"), "{broken")
        self.click(app, "Reset learner data")
        self.assertEqual(LearnerProfile.load(), LearnerProfile())


if __name__ == "__main__":
    unittest.main()
