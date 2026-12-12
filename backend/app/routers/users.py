from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models import User
from app.routers.auth import get_current_user


router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("/{user_id}")
def get_user_profile(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono użytkownika.",
        )

    return {
        "id": user.id,
        "nickname": user.nickname,
        "display_name": user.display_name,
        "avatar_path": user.avatar_path,
        "bio": user.bio,
    }
