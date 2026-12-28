from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from fastapi.responses import HTMLResponse

from db import get_connection
from evaluator import evaluate_project_with_gemini

app = FastAPI(title="Study Vault API", version="0.1.0")
from auth_routes import router as auth_router
app.include_router(auth_router)
from progress_routes import router as progress_router
app.include_router(progress_router)

# Allow your frontend (browser) to call this API during local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class QuizSubmitRequest(BaseModel):
    answers: dict[int, int] = Field(
        ...,
        description="Map of question_id -> selected option index (0 to 3)",
    )

class ProjectEvaluateRequest(BaseModel):
    repo_url: str

@app.get("/")
def health_check():
    return {"status": "ok", "service": "Study Vault API"}


@app.get("/tracks")
def list_tracks():
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, slug, name, description, roadmap_video_url, est_weeks "
                "FROM tracks ORDER BY id;"
            )
            return cur.fetchall()


@app.get("/tracks/{slug}/roadmap")
def get_track_roadmap(slug: str):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tracks WHERE slug = %s;", (slug,))
            track = cur.fetchone()
            if not track:
                raise HTTPException(status_code=404, detail="Track not found")

            cur.execute(
                "SELECT id, phase_order, title, goal "
                "FROM roadmap_phases WHERE track_id = %s ORDER BY phase_order;",
                (track["id"],),
            )
            phases = cur.fetchall()

            for phase in phases:
                cur.execute(
                    "SELECT id, topic_order, title, duration_label, video_url "
                    "FROM topics WHERE phase_id = %s ORDER BY topic_order;",
                    (phase["id"],),
                )
                phase["topics"] = cur.fetchall()

            return {"track": track, "phases": phases}


@app.get("/topics/{topic_id}")
def get_topic_detail(topic_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, phase_id, topic_order, title, duration_label, notes_markdown, video_url, video_links "
                "FROM topics WHERE id = %s;",
                (topic_id,),
            )
            topic = cur.fetchone()
            if not topic:
                raise HTTPException(status_code=404, detail="Topic not found")
            return topic


@app.get("/topics/{topic_id}/quiz")
def get_topic_quiz(topic_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, question, options FROM quiz_questions "
                "WHERE topic_id = %s ORDER BY id;",
                (topic_id,),
            )
            questions = cur.fetchall()
            if not questions:
                raise HTTPException(status_code=404, detail="No quiz found for this topic")
            return {"topic_id": topic_id, "questions": questions}


@app.post("/topics/{topic_id}/quiz/submit")
def submit_topic_quiz(topic_id: int, payload: QuizSubmitRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, correct_option_index, explanation "
                "FROM quiz_questions WHERE topic_id = %s ORDER BY id;",
                (topic_id,),
            )
            questions = cur.fetchall()
            if not questions:
                raise HTTPException(status_code=404, detail="No quiz found for this topic")

            score = 0
            for q in questions:
                if payload.answers.get(q["id"]) == q["correct_option_index"]:
                    score += 1

            return {
                "topic_id": topic_id,
                "score": score,
                "total": len(questions),
                "passed": score >= 7,
            }
            
@app.get("/tracks/{slug}/capstone/random")
def get_random_capstone(slug: str):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM tracks WHERE slug = %s;", (slug,))
            track = cur.fetchone()
            if not track:
                raise HTTPException(status_code=404, detail="Track not found")

            cur.execute(
                "SELECT id, title, difficulty, overview, step_by_step_guide, rubric "
                "FROM track_projects WHERE track_id = %s "
                "ORDER BY RANDOM() LIMIT 1;",
                (track["id"],),
            )
            project = cur.fetchone()
            if not project:
                raise HTTPException(status_code=404, detail="No capstone projects seeded for this track yet")

            return {"track": track["name"], "project": project}
          
@app.post("/projects/{project_id}/evaluate")
def evaluate_capstone_submission(project_id: int, payload: ProjectEvaluateRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, title, rubric FROM track_projects WHERE id = %s;",
                (project_id,),
            )
            project = cur.fetchone()
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")

    try:
        report = evaluate_project_with_gemini(
            project_title=project["title"],
            rubric=project["rubric"],
            repo_url=payload.repo_url,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except Exception as err:
        raise HTTPException(status_code=500, detail=str(err))

    return {
        "project_id": project["id"],
        "project_title": project["title"],
        "repo_url": payload.repo_url,
        "evaluation": report.model_dump(),
    }
    
@app.get("/email-confirmed", response_class=HTMLResponse)
def email_confirmed():
    return """
    <!doctype html>
    <html lang="en">
      <head>
        <meta charset="UTF-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1.0" />
        <title>Email Confirmed — Study Vault</title>
        <style>
          body {
            margin: 0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            background: #f8fafc;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            padding: 16px;
          }
          .card {
            max-width: 420px;
            width: 100%;
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 20px;
            padding: 36px 28px;
            text-align: center;
            box-shadow: 0 10px 30px rgba(15, 23, 42, 0.08);
          }
          .icon { font-size: 44px; margin-bottom: 12px; }
          h1 { margin: 0 0 8px; font-size: 24px; color: #0f172a; }
          p { margin: 0; font-size: 14px; color: #475569; line-height: 1.6; }
          .badge {
            display: inline-block;
            margin-top: 20px;
            padding: 8px 16px;
            border-radius: 999px;
            background: #4f46e5;
            color: #ffffff;
            font-size: 13px;
            font-weight: 700;
          }
        </style>
      </head>
      <body>
        <div class="card">
          <div class="icon">✅</div>
          <h1>Your email is confirmed!</h1>
          <p>Please go back to <strong>Study Vault</strong> and log in with your email and password.</p>
          <span class="badge">You can close this tab</span>
        </div>
      </body>
    </html>
    """