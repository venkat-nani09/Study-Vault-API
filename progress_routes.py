import os

import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth_routes import get_current_user

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "")
router = APIRouter()


def get_conn():
    return psycopg.connect(DATABASE_URL)


class QuizResultSave(BaseModel):
    score: int = Field(ge=0)
    passed: bool


@router.get("/progress")
def get_my_progress(user: dict = Depends(get_current_user)):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT topic_id, best_score, passed, completed
                FROM user_progress
                WHERE user_id = %s
                """,
                (user["id"],),
            )
            rows = cur.fetchall()

    passed_ids = [r[0] for r in rows if r[2]]
    completed_ids = [r[0] for r in rows if r[3]]
    scores = {str(r[0]): r[1] for r in rows}

    return {
        "passed_ids": passed_ids,
        "completed_ids": completed_ids,
        "scores": scores,
    }


@router.post("/progress/{topic_id}/quiz-result")
def save_quiz_result(
    topic_id: int,
    payload: QuizResultSave,
    user: dict = Depends(get_current_user),
):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, best_score, passed
                FROM user_progress
                WHERE user_id = %s AND topic_id = %s
                """,
                (user["id"], topic_id),
            )
            existing = cur.fetchone()

            if existing:
                new_best = max(existing[1], payload.score)
                new_passed = bool(existing[2] or payload.passed)
                cur.execute(
                    """
                    UPDATE user_progress
                    SET best_score = %s, passed = %s
                    WHERE id = %s
                    """,
                    (new_best, new_passed, existing[0]),
                )
            else:
                new_best = payload.score
                new_passed = payload.passed
                cur.execute(
                    """
                    INSERT INTO user_progress (user_id, topic_id, best_score, passed, completed)
                    VALUES (%s, %s, %s, %s, false)
                    """,
                    (user["id"], topic_id, new_best, new_passed),
                )
            conn.commit()

    return {"topic_id": topic_id, "best_score": new_best, "passed": new_passed}


@router.post("/progress/{topic_id}/complete")
def mark_topic_complete(
    topic_id: int,
    user: dict = Depends(get_current_user),
):
    is_admin = user.get("role") == "admin"

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, passed
                FROM user_progress
                WHERE user_id = %s AND topic_id = %s
                """,
                (user["id"], topic_id),
            )
            existing = cur.fetchone()

            if not is_admin and (not existing or not existing[1]):
                raise HTTPException(
                    status_code=403,
                    detail="Pass the quiz (7/10+) before marking this topic completed.",
                )

            if existing:
                cur.execute(
                    "UPDATE user_progress SET completed = true WHERE id = %s",
                    (existing[0],),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO user_progress (user_id, topic_id, best_score, passed, completed)
                    VALUES (%s, %s, 0, %s, true)
                    """,
                    (user["id"], topic_id, is_admin),
                )
            conn.commit()

    return {"topic_id": topic_id, "completed": True}