"""Delete expired refresh sessions."""

from app.db.session import SessionLocal
from app.services.auth_service import purge_expired_sessions


def main() -> None:
    with SessionLocal() as db:
        deleted = purge_expired_sessions(db)
    print(f"Purged {deleted} expired session(s)")


if __name__ == "__main__":
    main()
