"""
auth.py — JWT Authentication endpoints
Add to FastAPI by including this router in main.py

Endpoints:
  POST /auth/register  — create new HR account
  POST /auth/login     — returns JWT access token
  GET  /auth/me        — get current user profile (requires token)
"""

from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr
from passlib.context import CryptContext
from datetime import datetime, timedelta
from typing import Optional
import jwt
import json
import os

router  = APIRouter(prefix="/auth", tags=["Authentication"])
bearer  = HTTPBearer()
pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")

# ---------------------------------------------------------------------------
# Config — in production move SECRET_KEY to environment variable
# ---------------------------------------------------------------------------
SECRET_KEY  = os.getenv("JWT_SECRET", "resume-screener-secret-key-change-in-production")
ALGORITHM   = "HS256"
EXPIRE_MINS = 60 * 24  # 24 hours

# ---------------------------------------------------------------------------
# Simple file-based user store (replace with PostgreSQL in production)
# ---------------------------------------------------------------------------
USERS_FILE = "users.json"

def load_users() -> dict:
    if not os.path.exists(USERS_FILE):
        return {}
    with open(USERS_FILE, "r") as f:
        return json.load(f)

def save_users(users: dict):
    with open(USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    name:     str
    email:    str
    company:  str
    password: str

class LoginRequest(BaseModel):
    email:    str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    user: dict

class UserProfile(BaseModel):
    id:      str
    name:    str
    email:   str
    company: str
    created_at: str

# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def create_token(user_id: str, email: str) -> str:
    payload = {
        "sub":  user_id,
        "email": email,
        "exp":  datetime.utcnow() + timedelta(minutes=EXPIRE_MINS),
        "iat":  datetime.utcnow(),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired. Please login again.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token.")

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(req: RegisterRequest):
    users = load_users()

    if req.email in users:
        raise HTTPException(status_code=409, detail="Email already registered.")

    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    import uuid
    user_id = str(uuid.uuid4())[:8]
    users[req.email] = {
        "id":           user_id,
        "name":         req.name,
        "email":        req.email,
        "company":      req.company,
        "password_hash": pwd_ctx.hash(req.password),
        "created_at":   datetime.utcnow().isoformat(),
    }
    save_users(users)

    token = create_token(user_id, req.email)
    return TokenResponse(
        access_token = token,
        user = {
            "id":      user_id,
            "name":    req.name,
            "email":   req.email,
            "company": req.company,
        }
    )


@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest):
    users = load_users()
    user  = users.get(req.email)

    if not user or not pwd_ctx.verify(req.password, user["password_hash"]):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password."
        )

    token = create_token(user["id"], req.email)
    return TokenResponse(
        access_token = token,
        user = {
            "id":      user["id"],
            "name":    user["name"],
            "email":   user["email"],
            "company": user["company"],
        }
    )


@router.get("/me", response_model=UserProfile)
async def get_profile(token_data: dict = Depends(verify_token)):
    users = load_users()
    user  = users.get(token_data["email"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return UserProfile(
        id         = user["id"],
        name       = user["name"],
        email      = user["email"],
        company    = user["company"],
        created_at = user["created_at"],
    )