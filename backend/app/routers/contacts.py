
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models import Contact, User
from app.routers.auth import get_current_user


router = APIRouter(prefix="/api/contacts", tags=["contacts"])


@router.get("")
def get_contacts(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contacts = db.execute(
        select(Contact, User)
        .join(User, User.id == Contact.contact_id)
        .where(
            Contact.user_id == current_user.id,
            User.is_active.is_(True),
        )
        .order_by(User.nickname)
    ).all()

    return [
        {
            "id": contact.id,
            "user_id": user.id,
            "nickname": user.nickname,
            "display_name": user.display_name,
            "avatar_path": user.avatar_path,
        }
        for contact, user in contacts
    ]


@router.post("/{contact_id}", status_code=status.HTTP_201_CREATED)
def add_contact(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if contact_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nie możesz dodać siebie do kontaktów.",
        )

    contact_user = db.get(User, contact_id)

    if contact_user is None or not contact_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono użytkownika.",
        )

    existing_contact = db.scalar(
        select(Contact).where(
            Contact.user_id == current_user.id,
            Contact.contact_id == contact_id,
        )
    )

    if existing_contact:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ten użytkownik jest już w kontaktach.",
        )

    contact = Contact(
        user_id=current_user.id,
        contact_id=contact_id,
    )

    db.add(contact)
    db.commit()
    db.refresh(contact)

    return {
        "id": contact.id,
        "user_id": contact_user.id,
        "nickname": contact_user.nickname,
        "display_name": contact_user.display_name,
        "avatar_path": contact_user.avatar_path,
    }


@router.delete("/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_contact(
    contact_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    contact = db.scalar(
        select(Contact).where(
            Contact.user_id == current_user.id,
            Contact.contact_id == contact_id,
        )
    )

    if contact is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono kontaktu.",
        )

    db.delete(contact)
    db.commit()


@router.get("/search/{nickname}")
def search_users(
    nickname: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    nickname = nickname.strip()

    if len(nickname) < 3 or len(nickname) > 32:
        raise HTTPException(
            status_code=422,
            detail="Wpisz od 3 do 32 znaków.",
        )

    # Znaki specjalne LIKE (%, _) traktujemy dosłownie.
    escaped = (
        nickname.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )

    users = db.scalars(
        select(User)
        .where(
            User.nickname.ilike(f"%{escaped}%", escape="\\"),
            User.id != current_user.id,
            User.is_active.is_(True),
        )
        .order_by(User.nickname)
        .limit(20)
    ).all()

    return [
        {
            "id": user.id,
            "nickname": user.nickname,
            "display_name": user.display_name,
            "avatar_path": user.avatar_path,
        }
        for user in users
    ]
