"""Sign in / sign out for the web app (browser: /api/auth/* → /web/auth/*). No sign-up: accounts come from
scripts/manage_users.py."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.core import auth
from app.core.config import get_settings
from app.core.security import LIMITS, limiter, rate_limit

router = APIRouter(prefix="/web/auth", tags=["web app"])


class Login(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login", dependencies=[Depends(rate_limit("login"))])
def login(body: Login, response: Response) -> dict:
    # per account too, so changing IP (or faking one) does not give more tries
    limiter.check(auth.normalize(body.email), "login_account", LIMITS["login_account"])
    user = auth.authenticate(body.email, body.password)
    if user is None:
        raise HTTPException(401, "Email or password is incorrect.")
    response.set_cookie(auth.COOKIE, auth.start_session(user["email"]), max_age=auth.SESSION_HOURS * 3600,
                        httponly=True, samesite="strict", secure=get_settings().cookie_secure, path="/")
    return user


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    auth.end_session(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, path="/")
    return {"signed_out": True}


@router.get("/me")
def me(user: dict = Depends(auth.current_user)) -> dict:
    return user
