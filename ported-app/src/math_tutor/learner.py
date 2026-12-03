from __future__ import annotations

from policy_port.adapter import observed as policy_observed

import os
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from math_tutor.config import (
    LEARNER_PATH,
    STARTING_MASTERY,
    TOPICS,
    canonical_topic,
    difficulty_for_mastery,
    next_topic,
)


class Attempt(BaseModel):
    timestamp: str
    topic: str
    difficulty: int
    skill: str
    stem: str
    choices: list[str]
    correct_index: int
    user_index: int
    is_correct: bool
    misconception: str | None = None


class LearnerProfile(BaseModel):
    topic_mastery: dict[str, float] = Field(
        default_factory=lambda: {topic: STARTING_MASTERY for topic in TOPICS}
    )
    current_topic: str = TOPICS[0]
    current_difficulty: int = Field(
        default=difficulty_for_mastery(STARTING_MASTERY), ge=1, le=5
    )
    known_misconceptions: list[str] = Field(default_factory=list)
    history: list[Attempt] = Field(default_factory=list)

    @field_validator("current_topic")
    @classmethod
    def normalize_current_topic(cls, value: str) -> str:
        return canonical_topic(value)

    @field_validator("topic_mastery", mode="before")
    @classmethod
    def normalize_mastery_topics(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        scores: dict[str, list[float]] = {}
        for raw_topic, raw_score in value.items():
            score = max(0.0, min(1.0, float(raw_score)))
            scores.setdefault(canonical_topic(str(raw_topic)), []).append(score)
        return {
            topic: sum(scores[topic]) / len(scores[topic]) if topic in scores else STARTING_MASTERY
            for topic in TOPICS
        }

    @model_validator(mode="after")
    def normalize_position(self) -> LearnerProfile:
        """Bring saved profiles in line with the progression rules."""
        if self.topic_mastery[self.current_topic] >= 1.0 and min(self.topic_mastery.values()) < 1.0:
            self.current_topic = next_topic(self.current_topic, self.topic_mastery)
        self.current_difficulty = self.difficulty_for(self.current_topic)
        return self

    def difficulty_for(self, topic: str) -> int:
        return difficulty_for_mastery(self.topic_mastery[topic])

    def misconception_topic(self, misconception: str) -> str | None:
        """The topic in which a misconception was most recently seen."""
        wanted = misconception.casefold()
        for attempt in reversed(self.history):
            if attempt.misconception and attempt.misconception.casefold() == wanted:
                return attempt.topic
        return None

    def eligible_topics(self) -> list[str]:
        """Topics the curriculum agent may plan: the current one, or an earlier one to review.

        Later topics are never eligible; only mastering the current topic unlocks the next.
        """
        with_misconceptions = {self.misconception_topic(m) for m in self.known_misconceptions}
        earlier = TOPICS[: TOPICS.index(self.current_topic)]
        return [self.current_topic] + [
            topic
            for topic in earlier
            if self.topic_mastery[topic] < 1.0 or topic in with_misconceptions
        ]

    @policy_observed('recent_stems', gate=False)
    def recent_stems(self, topic: str, last_n: int = 5) -> list[str]:
        return [attempt.stem for attempt in self.history if attempt.topic == topic][-last_n:]

    @policy_observed('summary_for_agents', gate=False)
    def summary_for_agents(self, last_n: int = 8) -> str:
        lines = [
            f"Current topic: {self.current_topic}",
            f"Current difficulty: {self.current_difficulty}",
            "Topic mastery (0–1): "
            + ", ".join(f"{k}={v:.2f}" for k, v in self.topic_mastery.items()),
        ]
        if self.known_misconceptions:
            lines.append("Known misconceptions:")
            for item in self.known_misconceptions[-6:]:
                topic = self.misconception_topic(item)
                lines.append(f"- {item}" + (f" (seen in {topic})" if topic else ""))
        if not self.history:
            return "\n".join(["New learner. No attempts yet.", *lines])
        lines.append("Recent attempts (oldest first):")
        for attempt in self.history[-last_n:]:
            mark = "correct" if attempt.is_correct else "WRONG"
            line = f"- [{mark}] d{attempt.difficulty} {attempt.topic} / {attempt.skill}"
            if not attempt.is_correct:
                line += (
                    f": chose {attempt.choices[attempt.user_index]!r}, "
                    f"correct was {attempt.choices[attempt.correct_index]!r}"
                )
            if attempt.misconception:
                line += f" | misconception: {attempt.misconception}"
            lines.append(line)
        return "\n".join(lines)

    @policy_observed('record', gate=True)
    def record(
        self,
        question: dict[str, Any],
        user_index: int,
        diagnosis: dict[str, Any],
        target_misconception: str | None = None,
    ) -> Attempt:
        is_correct = user_index == question["correct_index"]
        topic = canonical_topic(question["topic"])
        difficulty = int(question["difficulty"])
        delta = 0.08 if is_correct else -0.07
        if difficulty >= 4 and is_correct:
            delta += 0.03
        if difficulty <= 2 and not is_correct:
            delta -= 0.03
        # Rounding keeps float drift from leaving a score just under a difficulty band.
        self.topic_mastery[topic] = round(
            max(0.0, min(1.0, self.topic_mastery[topic] + delta)), 4
        )

        misconception = diagnosis.get("misconception") if not is_correct else None
        if misconception:
            self._forget(misconception)  # re-added below, so the most recent one is last
            self.known_misconceptions.append(misconception)
        elif is_correct and target_misconception:
            # The item was written to probe this misconception and the learner avoided it.
            self._forget(target_misconception)

        self._advance(topic, is_correct, diagnosis.get("recommended_topic"))

        attempt = Attempt(
            timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            topic=topic,
            difficulty=difficulty,
            skill=question.get("skill", ""),
            stem=question["stem"],
            choices=question["choices"],
            correct_index=question["correct_index"],
            user_index=user_index,
            is_correct=is_correct,
            misconception=misconception,
        )
        self.history.append(attempt)
        return attempt

    def _forget(self, misconception: str) -> None:
        self.known_misconceptions = [
            item
            for item in self.known_misconceptions
            if item.casefold() != misconception.casefold()
        ]

    def _advance(self, topic: str, is_correct: bool, recommended: str | None) -> None:
        """Apply the progression rules. A recommendation can step back, never skip ahead."""
        if self.topic_mastery[self.current_topic] >= 1.0:
            self.current_topic = next_topic(self.current_topic, self.topic_mastery)
        elif not is_correct and recommended:
            candidate = canonical_topic(recommended)
            is_earlier = TOPICS.index(candidate) < TOPICS.index(self.current_topic)
            if is_earlier and self.topic_mastery[candidate] < 1.0:
                self.current_topic = candidate
        self.current_difficulty = self.difficulty_for(self.current_topic)

    @policy_observed('save', gate=True)
    def save(self) -> None:
        LEARNER_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Write then swap, so an interrupted save cannot leave a half-written profile.
        temporary = LEARNER_PATH.with_suffix(".tmp")
        temporary.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, LEARNER_PATH)

    @classmethod
    @policy_observed('load', gate=False)
    def load(cls) -> LearnerProfile:
        if LEARNER_PATH.exists():
            return cls.model_validate_json(LEARNER_PATH.read_text(encoding="utf-8"))
        profile = cls()
        profile.save()
        return profile
