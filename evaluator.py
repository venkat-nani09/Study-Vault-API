import base64
import os
import re
import time
from typing import List

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, Field


class RubricCheck(BaseModel):
    item: str
    met: bool
    evidence: str


class EvaluationReport(BaseModel):
    score: int = Field(ge=0, le=100)
    passed: bool
    summary: str
    checks: List[RubricCheck]
    next_steps: List[str]


def parse_github_url(repo_url: str) -> tuple[str, str]:
    """Extract (owner, repo) from a public GitHub URL."""
    match = re.match(
        r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        repo_url.strip(),
    )
    if not match:
        raise ValueError("Please provide a valid public GitHub repo URL (https://github.com/owner/repo)")
    return match.group(1), match.group(2)


def fetch_repo_snapshot(owner: str, repo: str) -> str:
    """Fetch repo metadata, top-level files, and README text from GitHub."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Study-Vault-Evaluator"}
    with httpx.Client(timeout=15.0, headers=headers) as http:
        meta = http.get(f"https://api.github.com/repos/{owner}/{repo}")
        if meta.status_code == 404:
            raise ValueError("GitHub repository not found or is private.")
        meta.raise_for_status()
        meta_json = meta.json()

        tree_resp = http.get(f"https://api.github.com/repos/{owner}/{repo}/contents")
        files = [f["name"] for f in tree_resp.json()] if tree_resp.status_code == 200 else []

        readme_text = "(No README.md found)"
        rm_resp = http.get(f"https://api.github.com/repos/{owner}/{repo}/readme")
        if rm_resp.status_code == 200:
            raw_b64 = rm_resp.json().get("content", "")
            readme_text = base64.b64decode(raw_b64).decode("utf-8", errors="ignore")[:4000]

    return (
        f"Repo: {owner}/{repo}\n"
        f"Language: {meta_json.get('language')}\n"
        f"Description: {meta_json.get('description')}\n"
        f"Root files: {', '.join(files)}\n\n"
        f"README excerpt:\n{readme_text}"
    )


def evaluate_project_with_gemini(project_title: str, rubric: list[str], repo_url: str) -> EvaluationReport:
    """Grade a student's GitHub repo against the capstone rubric using Gemini."""
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is missing in .env")

    owner, repo = parse_github_url(repo_url)
    snapshot = fetch_repo_snapshot(owner, repo)

    prompt = (
        f"You are grading a student capstone project: '{project_title}'.\n"
        f"Rubric items to evaluate:\n" + "\n".join(f"- {r}" for r in rubric) + "\n\n"
        f"Repository snapshot:\n{snapshot}\n\n"
        "Score strictly from 0 to 100 based on evidence in the snapshot. "
        "Set passed=true only if score >= 70. Be honest, constructive, and specific."
    )

    client = genai.Client(api_key=api_key)
    models = ("gemini-3.5-flash-lite", "gemini-2.5-flash")
    last_err = None

    for model_name in models:
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=EvaluationReport,
                    temperature=0.2,
                ),
            )
            return EvaluationReport.model_validate_json(resp.text)
        except Exception as err:
            last_err = err
            time.sleep(2)

    raise RuntimeError(f"Gemini evaluation failed: {last_err}")