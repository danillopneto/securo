"""The questions an agent offers in an empty chat (ADR F0041).

They live in `Agent.extra["starter_questions"]`; an agent without any gets
the app's general list. The limits mirror `lib/starter-questions.ts`.
"""
from __future__ import annotations

from typing import Any, Optional

STARTER_QUESTIONS_KEY = "starter_questions"
MAX_QUESTIONS = 5
MAX_QUESTION_LENGTH = 200


def check_starter_questions(extra: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Refuse a list the chat could not show. Other keys pass untouched."""
    if not extra or STARTER_QUESTIONS_KEY not in extra:
        return extra
    questions = extra[STARTER_QUESTIONS_KEY]
    if not isinstance(questions, list) or len(questions) > MAX_QUESTIONS:
        raise ValueError(f"{STARTER_QUESTIONS_KEY} must be a list of at most {MAX_QUESTIONS} questions")
    for question in questions:
        if not isinstance(question, str) or not question.strip() or len(question) > MAX_QUESTION_LENGTH:
            raise ValueError(f"each starter question must be text of 1 to {MAX_QUESTION_LENGTH} characters")
    return extra
