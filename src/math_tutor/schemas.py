from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from math_tutor.config import canonical_topic
from math_tutor.mathcheck import choice_value


def _as_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"expected an integer, got {value!r}")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"expected an integer, got {value!r}")
    return int(value)


def _as_choice_index(value: Any) -> int:
    """Accept 1, "1", "B", "b.", "B) 12" or "Choice B"."""
    if isinstance(value, str):
        text = re.sub(r"^choice\s+", "", value.strip(), flags=re.IGNORECASE)
        letter = re.match(r"([A-Da-d])(?![A-Za-z])", text)
        if letter:
            return "ABCD".index(letter.group(1).upper())
        value = text.rstrip(".")
    return _as_int(value)


def _as_text(value: Any) -> Any:
    """Models sometimes return working as a list of steps or a bare number."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        return "\n".join(str(item) for item in value)
    return value


def _key(text: str) -> str:
    return " ".join(text.split()).casefold()


_LABEL = re.compile(r"^\(?([A-Da-d])[.):]\s*")


class LessonPlan(BaseModel):
    topic: str = Field(description="Math topic to practice next")
    difficulty: int = Field(ge=1, le=5, description="Difficulty from 1 (intro) to 5 (stretch)")
    skill: str = Field(description="Specific skill within the topic")
    rationale: str = Field(description="Why this topic and difficulty were chosen")
    target_misconception: str | None = Field(
        default=None,
        description="Misconception to probe, if any",
    )

    @field_validator("topic")
    @classmethod
    def normalize_topic(cls, value: str) -> str:
        return canonical_topic(value)

    @field_validator("difficulty", mode="before")
    @classmethod
    def parse_difficulty(cls, value: Any) -> int:
        return max(1, min(5, _as_int(value)))


class MultipleChoiceQuestion(BaseModel):
    topic: str
    difficulty: int = Field(ge=1, le=5)
    skill: str
    stem: str = Field(description="Question text only; do not include choices")
    choices: list[str] = Field(min_length=4, max_length=4, description="Exactly four answer choices")
    correct_answer: str = Field(description="Exact text of the mathematically correct choice")
    correct_index: int = Field(default=0, ge=0, le=3, description="Set from correct_answer")
    explanation: str = Field(description="Why the correct choice is right")
    distractor_notes: dict[str, str] = Field(
        default_factory=dict,
        description="Wrong choice text -> the misconception it represents",
    )
    key_computed: bool = Field(
        default=False,
        description="Set by the application when it recomputed the answer exactly",
    )

    @field_validator("topic")
    @classmethod
    def normalize_topic(cls, value: str) -> str:
        return canonical_topic(value)

    @field_validator("difficulty", mode="before")
    @classmethod
    def parse_difficulty(cls, value: Any) -> int:
        return _as_int(value)

    @field_validator("correct_index", mode="before")
    @classmethod
    def ignore_claimed_index(cls, value: Any) -> int:
        return 0  # correct_answer is authoritative; see match_answer_to_choices

    @field_validator("explanation", mode="before")
    @classmethod
    def parse_text(cls, value: Any) -> Any:
        return _as_text(value)

    @field_validator("choices", mode="before")
    @classmethod
    def parse_choices(cls, value: Any) -> list[str]:
        if isinstance(value, dict):
            value = list(value.values())
        if not isinstance(value, list) or len(value) != 4:
            raise ValueError("Need exactly four choices")
        items = [str(item).strip() for item in value]
        labels = [_LABEL.match(item) for item in items]
        if [m and m.group(1).upper() for m in labels] == list("ABCD"):
            items = [_LABEL.sub("", item) for item in items]
        return items

    @field_validator("correct_answer", mode="before")
    @classmethod
    def parse_answer(cls, value: Any) -> Any:
        return str(value).strip() if isinstance(value, (int, float, str)) else value

    @field_validator("distractor_notes", mode="before")
    @classmethod
    def parse_notes(cls, value: Any) -> dict[str, str]:
        if not value:
            return {}
        if isinstance(value, dict):
            return {str(key): str(note) for key, note in value.items()}
        if isinstance(value, list) and len(value) in (3, 4):
            return {f"#{len(value)}:{i}": str(note) for i, note in enumerate(value)}
        return {}  # Cannot tell which choice these belong to.

    @model_validator(mode="after")
    def match_answer_to_choices(self) -> MultipleChoiceQuestion:
        keys = [_key(choice) for choice in self.choices]
        if not all(keys) or len(set(keys)) != 4:
            raise ValueError("choices must be four different, non-empty answers")
        answers = {_key(self.correct_answer), _key(_LABEL.sub("", self.correct_answer))}
        matching = [index for index, key in enumerate(keys) if key in answers]
        if len(matching) != 1:
            raise ValueError("correct_answer must match exactly one choice")
        self.correct_index = matching[0]
        self.correct_answer = self.choices[self.correct_index]

        if not re.search(r"simpl|lowest|reduce|form\b|equivalent", self.stem, re.IGNORECASE):
            values = [value for choice in self.choices if (value := choice_value(choice))]
            if len(set(values)) != len(values):
                raise ValueError("two choices have the same value, so the answer is ambiguous")

        self.distractor_notes = self._notes_by_choice(keys)
        return self

    def _notes_by_choice(self, keys: list[str]) -> dict[str, str]:
        """Key notes by choice text, because positions change when the app shuffles."""
        wrong = [i for i in range(4) if i != self.correct_index]
        names = list(self.distractor_notes)
        positional = set(names) <= {"0", "1", "2", "3"} and not all(n in keys for n in names)
        result: dict[str, str] = {}
        for name, note in self.distractor_notes.items():
            if name.startswith("#3:"):  # a list covering only the wrong choices
                index = wrong[int(name[3:])]
            elif name.startswith("#4:"):  # a list covering every choice
                index = int(name[3:])
            elif not positional and _key(name) in keys:
                index = keys.index(_key(name))
            else:
                try:
                    index = _as_choice_index(name)
                except ValueError:
                    continue
            if index in wrong:
                result[self.choices[index]] = note
        return result


class IndependentSolution(BaseModel):
    """A second solve of an item by the question generator, without seeing the key."""

    working: str
    answer_index: int | None = Field(default=None, ge=0, le=3)

    @field_validator("working", mode="before")
    @classmethod
    def parse_text(cls, value: Any) -> Any:
        return _as_text(value)

    @field_validator("answer_index", mode="before")
    @classmethod
    def parse_index(cls, value: Any) -> int | None:
        return None if value is None else _as_choice_index(value)


class Diagnosis(BaseModel):
    worked_solution: str = Field(description="The analyst's own solution, done before grading")
    validated_correct_index: int = Field(
        ge=0,
        le=3,
        description="Index of the mathematically correct choice after independently checking it",
    )
    is_correct: bool = Field(
        default=False,
        description="Set by the application from the validated choice and the learner's choice",
    )
    misconception_calculation: str | None = Field(
        default=None,
        description="The mistaken calculation, which must give the learner's choice",
    )
    misconception: str | None = None
    explanation: str
    recommended_topic: str
    recommended_difficulty: int = Field(ge=1, le=5)
    mastery_note: str = Field(description="One sentence on what the learner should do next")
    key_corrected: bool = Field(
        default=False,
        description="Set by the application when the original answer key was overruled",
    )

    @field_validator("is_correct", "key_corrected", mode="before")
    @classmethod
    def ignore_claim(cls, value: Any) -> bool:
        return False

    @field_validator(
        "worked_solution", "explanation", "misconception_calculation", mode="before"
    )
    @classmethod
    def parse_text(cls, value: Any) -> Any:
        return _as_text(value)

    @field_validator("recommended_topic")
    @classmethod
    def normalize_recommended_topic(cls, value: str) -> str:
        return canonical_topic(value)

    @field_validator("recommended_difficulty", mode="before")
    @classmethod
    def parse_difficulty(cls, value: Any) -> int:
        return max(1, min(5, _as_int(value)))

    @field_validator("validated_correct_index", mode="before")
    @classmethod
    def parse_correct_index(cls, value: Any) -> int:
        return _as_choice_index(value)
