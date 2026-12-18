"""Authentication endpoints."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr
from app.services.supabase_client import supabase

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: EmailStr
    password: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    access_token: str
    user_id: str
    email: str


@router.post("/signup")
async def signup(req: SignupRequest) -> AuthResponse:
    """Sign up with email and password."""
    try:
        response = supabase.auth.sign_up(
            email=req.email,
            password=req.password,
        )

        if response.user is None:
            raise HTTPException(status_code=400, detail="Signup failed")

        return AuthResponse(
            access_token=response.session.access_token if response.session else "",
            user_id=response.user.id,
            email=response.user.email,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/login")
async def login(req: LoginRequest) -> AuthResponse:
    """Log in with email and password."""
    try:
        response = supabase.auth.sign_in_with_password(
            email=req.email,
            password=req.password,
        )

        if response.user is None:
            raise HTTPException(status_code=401, detail="Invalid credentials")

        return AuthResponse(
            access_token=response.session.access_token if response.session else "",
            user_id=response.user.id,
            email=response.user.email,
        )
    except Exception as e:
        raise HTTPException(status_code=401, detail="Invalid credentials")


@router.post("/logout")
async def logout():
    """Logout (token is cleared on client)."""
    return {"status": "logged out"}


@router.get("/me")
async def get_current_user(authorization: str = None):
    """Get current user info (requires Bearer token)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")

    token = authorization.split(" ")[1]

    try:
        user = supabase.auth.get_user(token)
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid token")

        return {
            "user_id": user.id,
            "email": user.email,
        }
    except Exception as e:
        raise HTTPException(status_code=401, detail="Invalid token")
