"""User registration and session tokens."""

from __future__ import annotations

import re
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import Conflict, Unauthorized
from app.models import AuthToken, User
from app.security import hash_password, verify_password

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_user(db: Session, email: str, name: str, password: str, iterations: int) -> User:
    normalized = email.strip().lower()
    if not _EMAIL.match(normalized):
        raise ValueError("Enter a valid email address")
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 120:
        raise ValueError("Name must be 1 to 120 characters")
    if len(password) < 8 or len(password) > 200:
        raise ValueError("Password must be 8 to 200 characters")
    existing = db.scalar(select(User).where(User.email == normalized))
    if existing:
        raise Conflict("Email already registered")
    user = User(email=normalized, name=cleaned, password_hash=hash_password(password, iterations))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> tuple[str, User]:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not verify_password(password, user.password_hash):
        raise Unauthorized("Invalid email or password")
    token = secrets.token_urlsafe(32)
    db.add(AuthToken(token=token, user_id=user.id))
    db.commit()
    return token, user


def revoke_token(db: Session, token: str) -> None:
    row = db.get(AuthToken, token)
    if row is not None:
        db.delete(row)
        db.commit()
