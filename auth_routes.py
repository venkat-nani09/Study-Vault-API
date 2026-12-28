import os
from typing import Optional

import httpx
import psycopg
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
MAX_USERS = 1000  # Counts regular users only (Admin doesn't use a slot)

router = APIRouter()


def get_conn():
    return psycopg.connect(DATABASE_URL)


class SignupRequest(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=6, max_length=100)
    username: str = Field(min_length=2, max_length=40)


class LoginRequest(BaseModel):
    email: str
    password: str


def _check_supabase_config() -> None:
    if not SUPABASE_URL or not SUPABASE_ANON_KEY or not SUPABASE_SERVICE_ROLE_KEY:
        raise HTTPException(
            status_code=500,
            detail="Missing SUPABASE_URL, SUPABASE_ANON_KEY, or SUPABASE_SERVICE_ROLE_KEY in .env",
        )


def _get_profile(user_id: str) -> dict:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id::text, username, role FROM profiles WHERE id = %s",
                (user_id,),
            )
            row = cur.fetchone()
    if not row:
        return {"id": user_id, "username": "Learner", "role": "user"}
    return {"id": row[0], "username": row[1], "role": row[2]}


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    _check_supabase_config()
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Please log in first")

    token = authorization.replace("Bearer ", "", 1).strip()
    try:
        res = httpx.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={
                "apikey": SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {token}",
            },
            timeout=10.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Auth server error: {exc}")

    if res.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")

    data = res.json()
    user_id = data["id"]
    profile = _get_profile(user_id)
    return {
        "id": user_id,
        "email": data.get("email", ""),
        "username": profile["username"],
        "role": profile["role"],
    }


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


@router.post("/auth/signup", status_code=201)
def signup(payload: SignupRequest):
    _check_supabase_config()
    email = payload.email.strip().lower()
    username = payload.username.strip()

    # Enforce free-tier user limit (regular users only)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM profiles WHERE role = 'user'")
            current_users = cur.fetchone()[0]

    if current_users >= MAX_USERS:
        raise HTTPException(
            status_code=403,
            detail="Sorry for the inconvenience, Study Vault is currently full (1,000 users). Please contact the admin on LinkedIn to request access.",
        )

    # Standard Supabase signup -> sends confirmation link email
    signup_res = httpx.post(
        f"{SUPABASE_URL}/auth/v1/signup",
        headers={
            "apikey": SUPABASE_ANON_KEY,
            "Content-Type": "application/json",
        },
        json={
            "email": email,
            "password": payload.password,
            "data": {"username": username},
        },
        timeout=10.0,
    )

    if signup_res.status_code not in (200, 201):
        err = signup_res.json()
        detail = (
            err.get("msg")
            or err.get("error_description")
            or "Could not send verification email"
        )
        raise HTTPException(status_code=400, detail=detail)

    body = signup_res.json()
    user_obj = body.get("user") or body
    user_id = user_obj.get("id")
    if not user_id:
        raise HTTPException(status_code=400, detail="Could not create account")

    # Always force role='user' on signup
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO profiles (id, username, role)
                VALUES (%s, %s, 'user')
                ON CONFLICT (id) DO UPDATE SET username = EXCLUDED.username
                """,
                (user_id, username),
            )
            conn.commit()

    return {
        "requires_verification": True,
        "email": email,
        "message": f"Verification link sent to {email}",
    }


@router.post("/auth/login")
def login(payload: LoginRequest):
    _check_supabase_config()
    email = payload.email.strip().lower()

    token_res = httpx.post(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={
            "apikey": SUPABASE_ANON_KEY,
            "Content-Type": "application/json",
        },
        json={"email": email, "password": payload.password},
        timeout=10.0,
    )

    if token_res.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    data = token_res.json()
    user_id = data["user"]["id"]
    profile = _get_profile(user_id)

    return {
        "access_token": data["access_token"],
        "user": {
            "id": user_id,
            "email": email,
            "username": profile["username"],
            "role": profile["role"],
        },
    }


@router.get("/auth/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": user}


@router.get("/admin/users")
def list_users(_admin: dict = Depends(require_admin)):
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id::text, u.email, COALESCE(p.username, 'Learner'), COALESCE(p.role, 'user'), u.created_at::text
                FROM auth.users u
                LEFT JOIN profiles p ON p.id = u.id
                ORDER BY u.created_at DESC
                """
            )
            rows = cur.fetchall()

    return {
        "users": [
            {
                "id": r[0],
                "email": r[1],
                "username": r[2],
                "role": r[3],
                "created_at": r[4],
            }
            for r in rows
        ]
    }


@router.delete("/admin/users/{user_id}")
def delete_user(user_id: str, admin: dict = Depends(require_admin)):
    _check_supabase_config()
    if user_id == admin["id"]:
        raise HTTPException(
            status_code=400, detail="You cannot delete your own admin account"
        )

    del_res = httpx.delete(
        f"{SUPABASE_URL}/auth/v1/admin/users/{user_id}",
        headers={
            "apikey": SUPABASE_SERVICE_ROLE_KEY,
            "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        },
        timeout=10.0,
    )
    if del_res.status_code not in (200, 204):
        raise HTTPException(
            status_code=400, detail="Could not delete user in Supabase Auth"
        )

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM profiles WHERE id = %s", (user_id,))
            conn.commit()

    return {"deleted": True, "user_id": user_id}