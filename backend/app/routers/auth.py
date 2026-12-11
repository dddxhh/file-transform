from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..config import COOKIE_SECURE, SESSION_MAX_AGE_SECONDS
from ..database import get_db
from ..models import User
from ..schemas import LoginRequest, LoginResponse, UserOut
from ..security import create_session, get_current_user, get_session_payload, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or not user.enabled or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    token, csrf = create_session(user)
    response.set_cookie(
        "session",
        token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )
    write_audit(db, actor=user, action="LOGIN", request=request)
    db.commit()
    return {"user": {"id": user.id, "username": user.username, "role": user.role}, "csrfToken": csrf}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("session", path="/")
    return {"ok": True}


@router.get("/me", response_model=LoginResponse)
def me(
    user: User = Depends(get_current_user),
    payload: dict = Depends(get_session_payload),
):
    return {
        "user": {"id": user.id, "username": user.username, "role": user.role},
        "csrfToken": payload.get("csrf", ""),
    }
