"""
Database module using SQLAlchemy with PostgreSQL/SQLite support
"""
import json
import re
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from contextlib import contextmanager

from sqlalchemy import create_engine, and_, or_
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool
from cryptography.fernet import Fernet

from config import DATABASE_URL, ENCRYPTION_KEY
from models import Base, User, OAuthToken, Member, Meeting, KeepAlive

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    poolclass=StaticPool if DATABASE_URL.startswith("sqlite") else None,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

fernet = Fernet(ENCRYPTION_KEY.encode())


@contextmanager
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def encrypt_token(token: str) -> str:
    return fernet.encrypt(token.encode()).decode()


def decrypt_token(encrypted_token: str) -> str:
    return fernet.decrypt(encrypted_token.encode()).decode()


def init_database():
    Base.metadata.create_all(bind=engine)
    print("✅ Database initialized")


def normalize_department_name(department: str) -> str:
    """
    Normalize department names to use consistent separator format.
    Converts "Parent-Child" to "Parent - Child" (with spaces around hyphen).
    
    Args:
        department: Raw department name from CSV
    
    Returns:
        Normalized department name
    
    Examples:
        "Industrial-Outreach" → "Industrial - Outreach"
        "Industrial - Outreach" → "Industrial - Outreach"
        "Industrial  -  Outreach" → "Industrial - Outreach"
        "Industrial--Outreach" → "Industrial - Outreach"
        " Marketing - Social Media " → "Marketing - Social Media"
        "Marketing" → "Marketing"
    """
    department = department.strip()
    department = re.sub(r'\s*-+\s*', ' - ', department)
    department = re.sub(r'\s+', ' ', department)
    return department.strip()


def upsert_member(name: str, email: str, department: str) -> bool:
    try:
        department = normalize_department_name(department)
        with get_db() as db:
            member = db.query(Member).filter(Member.email == email).first()
            if member:
                member.name = name
                member.department = department
            else:
                member = Member(name=name, email=email, department=department)
                db.add(member)
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Database error: {e}")
        return False


def bulk_upsert_members(members: List[Dict[str, str]]) -> int:
    count = 0
    try:
        with get_db() as db:
            for member_data in members:
                normalized_dept = normalize_department_name(member_data['department'])
                member = db.query(Member).filter(Member.email == member_data['email']).first()
                if member:
                    member.name = member_data['name']
                    member.department = normalized_dept
                else:
                    member = Member(
                        name=member_data['name'],
                        email=member_data['email'],
                        department=normalized_dept
                    )
                    db.add(member)
                count += 1
            db.commit()
    except Exception as e:
        print(f"❌ Database error during bulk upsert: {e}")
    return count


def replace_all_members(members: List[Dict[str, str]]) -> int:
    """
    Replace all members in the database with the provided list.
    This will DELETE all existing members and insert the new ones.
    
    Args:
        members: List of member dictionaries with name, email, and department
    
    Returns:
        Number of members inserted
    """
    count = 0
    try:
        with get_db() as db:
            db.query(Member).delete()
            
            for member_data in members:
                member = Member(
                    name=member_data['name'],
                    email=member_data['email'],
                    department=normalize_department_name(member_data['department'])
                )
                db.add(member)
                count += 1
            
            db.commit()
            print(f"✅ Replaced all members: {count} members inserted")
    except Exception as e:
        print(f"❌ Database error during member replacement: {e}")
        raise
    return count


def get_all_departments() -> List[str]:
    with get_db() as db:
        departments = db.query(Member.department).distinct().order_by(Member.department).all()
        return [dept[0] for dept in departments]


def get_emails_by_departments(departments: List[str]) -> List[str]:
    if not departments:
        return []
    
    with get_db() as db:
        emails = db.query(Member.email).filter(Member.department.in_(departments)).distinct().all()
        return [email[0] for email in emails]


def get_members_by_emails(emails: List[str]) -> List[Dict[str, str]]:
    if not emails:
        return []
    
    try:
        normalized_emails = [email.lower() for email in emails]
        with get_db() as db:
            members = db.query(Member).filter(Member.email.in_(normalized_emails)).all()
            return [
                {
                    'id': m.id,
                    'name': m.name,
                    'email': m.email,
                    'department': m.department
                }
                for m in members
            ]
    except Exception as e:
        print(f"Error fetching members by emails: {e}")
        return []


def get_all_members() -> List[Dict[str, str]]:
    with get_db() as db:
        members = db.query(Member).order_by(Member.name).all()
        return [
            {
                'id': m.id,
                'name': m.name,
                'email': m.email,
                'department': m.department
            }
            for m in members
        ]


def clear_all_members() -> bool:
    try:
        with get_db() as db:
            db.query(Member).delete()
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Error clearing members: {e}")
        return False


def create_member(name: str, email: str, department: str) -> Optional[Dict[str, any]]:
    try:
        with get_db() as db:
            existing = db.query(Member).filter(Member.email == email.lower()).first()
            if existing:
                return None
            
            normalized_dept = normalize_department_name(department)
            member = Member(
                name=name.strip(),
                email=email.lower().strip(),
                department=normalized_dept
            )
            db.add(member)
            db.commit()
            db.refresh(member)
            
            return {
                'id': member.id,
                'name': member.name,
                'email': member.email,
                'department': member.department
            }
    except Exception as e:
        print(f"❌ Error creating member: {e}")
        return None


def get_member_by_id(member_id: int) -> Optional[Dict[str, any]]:
    with get_db() as db:
        member = db.query(Member).filter(Member.id == member_id).first()
        if not member:
            return None
        
        return {
            'id': member.id,
            'name': member.name,
            'email': member.email,
            'department': member.department
        }


def update_member(
    member_id: int,
    name: Optional[str] = None,
    email: Optional[str] = None,
    department: Optional[str] = None
) -> Optional[Dict[str, any]]:
    try:
        with get_db() as db:
            member = db.query(Member).filter(Member.id == member_id).first()
            if not member:
                return None
            
            if email is not None:
                email_lower = email.lower().strip()
                if email_lower != member.email:
                    existing = db.query(Member).filter(
                        Member.email == email_lower,
                        Member.id != member_id
                    ).first()
                    if existing:
                        raise ValueError("Email already exists")
                member.email = email_lower
            
            if name is not None:
                member.name = name.strip()
            
            if department is not None:
                member.department = normalize_department_name(department)
            
            db.commit()
            db.refresh(member)
            
            return {
                'id': member.id,
                'name': member.name,
                'email': member.email,
                'department': member.department
            }
    except ValueError as e:
        raise e
    except Exception as e:
        print(f"❌ Error updating member: {e}")
        return None


def delete_member(member_id: int) -> bool:
    try:
        with get_db() as db:
            member = db.query(Member).filter(Member.id == member_id).first()
            if not member:
                return False
            
            db.delete(member)
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Error deleting member: {e}")
        return False


def insert_meeting(
    event_id: str,
    title: str,
    start_datetime: datetime,
    end_datetime: datetime,
    duration_minutes: int,
    platform: str,
    description: str,
    departments: List[str],
    attendees: List[str],
    created_by_user_id: Optional[int] = None
) -> Optional[int]:
    try:
        with get_db() as db:
            meeting = Meeting(
                event_id=event_id,
                title=title,
                start_datetime=start_datetime,
                end_datetime=end_datetime,
                duration_minutes=duration_minutes,
                platform=platform,
                description=description,
                departments=json.dumps(departments),
                attendees=json.dumps(attendees),
                created_by_user_id=created_by_user_id,
                status='active'
            )
            db.add(meeting)
            db.commit()
            db.refresh(meeting)
            return meeting.id
    except Exception as e:
        print(f"❌ Database error inserting meeting: {e}")
        return None


def normalize_email(email: Optional[str]) -> str:
    """Return email normalized for comparisons (lowercase, stripped)."""
    if not email:
        return ""
    return email.strip().lower()


def _attendee_json_contains_normalized_email(attendees_json: str, normalized_email: str) -> bool:
    """True if JSON attendee list includes an entry matching normalized_email."""
    if not normalized_email:
        return False
    try:
        parsed = json.loads(attendees_json)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(parsed, list):
        return False
    return any(
        isinstance(item, str) and normalize_email(item) == normalized_email
        for item in parsed
    )


def user_can_view_meeting(meeting: Dict, user_id: int, user_email: str) -> bool:
    """True if the user organized the meeting or is listed as an attendee."""
    if meeting.get("created_by_user_id") == user_id:
        return True
    norm = normalize_email(user_email)
    attendees = meeting.get("attendees")
    if isinstance(attendees, list):
        return any(
            isinstance(entry, str) and normalize_email(entry) == norm for entry in attendees
        )
    return False


def get_recent_meetings(
    days: int = 30,
    user_id: Optional[int] = None,
    user_email: Optional[str] = None,
) -> List[Dict]:
    """
    Meetings created in the last `days` (by created_at), excluding deleted rows.

    When user_id is set and user_email is provided, returns meetings the user
    created or where their email appears in the stored attendee list.

    When user_id is set but user_email is omitted, only meetings created by
    that user are returned (backward-compatible).

    When user_id is None, returns all meetings in the window (e.g. dashboard
    dev mode without a logged-in user).
    """
    with get_db() as db:
        cutoff_date = datetime.now() - timedelta(days=days)
        query = db.query(Meeting).filter(
            and_(
                Meeting.created_at >= cutoff_date,
                Meeting.status != 'deleted'
            )
        )

        if user_id is None:
            meetings = query.order_by(Meeting.start_datetime.desc()).all()
        elif user_email:
            normalized = normalize_email(user_email)
            creator_meetings = query.filter(Meeting.created_by_user_id == user_id).all()
            creator_ids = {m.id for m in creator_meetings}
            if creator_ids:
                others = query.filter(~Meeting.id.in_(creator_ids)).all()
            else:
                others = query.all()
            involved_others = [
                m for m in others
                if _attendee_json_contains_normalized_email(m.attendees, normalized)
            ]
            meetings = creator_meetings + involved_others
            meetings.sort(key=lambda m: m.start_datetime, reverse=True)
        else:
            meetings = (
                query.filter(Meeting.created_by_user_id == user_id)
                .order_by(Meeting.start_datetime.desc())
                .all()
            )

        return [
            {
                'id': m.id,
                'event_id': m.event_id,
                'title': m.title,
                'start_datetime': m.start_datetime.isoformat(),
                'end_datetime': m.end_datetime.isoformat(),
                'duration_minutes': m.duration_minutes,
                'platform': m.platform,
                'description': m.description,
                'departments': json.loads(m.departments),
                'attendees': json.loads(m.attendees),
                'created_by_user_id': m.created_by_user_id,
                'created_at': m.created_at.isoformat(),
                'updated_at': m.updated_at.isoformat(),
                'status': m.status
            }
            for m in meetings
        ]


def get_meeting_by_id(meeting_id: int) -> Optional[Dict]:
    with get_db() as db:
        meeting = db.query(Meeting).filter(Meeting.id == meeting_id).first()
        if not meeting:
            return None
        
        return {
            'id': meeting.id,
            'event_id': meeting.event_id,
            'title': meeting.title,
            'start_datetime': meeting.start_datetime.isoformat(),
            'end_datetime': meeting.end_datetime.isoformat(),
            'duration_minutes': meeting.duration_minutes,
            'platform': meeting.platform,
            'description': meeting.description,
            'departments': json.loads(meeting.departments),
            'attendees': json.loads(meeting.attendees),
            'created_by_user_id': meeting.created_by_user_id,
            'created_at': meeting.created_at.isoformat(),
            'updated_at': meeting.updated_at.isoformat(),
            'status': meeting.status
        }


def update_meeting(
    meeting_id: int,
    title: Optional[str] = None,
    start_datetime: Optional[datetime] = None,
    end_datetime: Optional[datetime] = None,
    duration_minutes: Optional[int] = None,
    platform: Optional[str] = None,
    description: Optional[str] = None,
    departments: Optional[List[str]] = None,
    attendees: Optional[List[str]] = None
) -> bool:
    try:
        with get_db() as db:
            meeting = db.query(Meeting).filter(Meeting.id == meeting_id).first()
            if not meeting:
                return False
            
            if title is not None:
                meeting.title = title
            if start_datetime is not None:
                meeting.start_datetime = start_datetime
            if end_datetime is not None:
                meeting.end_datetime = end_datetime
            if duration_minutes is not None:
                meeting.duration_minutes = duration_minutes
            if platform is not None:
                meeting.platform = platform
            if description is not None:
                meeting.description = description
            if departments is not None:
                meeting.departments = json.dumps(departments)
            if attendees is not None:
                meeting.attendees = json.dumps(attendees)
            
            meeting.updated_at = datetime.now()
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Database error updating meeting: {e}")
        return False


def delete_meeting(meeting_id: int) -> bool:
    try:
        with get_db() as db:
            meeting = db.query(Meeting).filter(Meeting.id == meeting_id).first()
            if not meeting:
                return False
            meeting.status = 'deleted'
            meeting.updated_at = datetime.now()
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Database error deleting meeting: {e}")
        return False


def cleanup_old_meetings(days: int = 30) -> int:
    try:
        with get_db() as db:
            cutoff_date = datetime.now() - timedelta(days=days)
            deleted = db.query(Meeting).filter(Meeting.created_at < cutoff_date).delete()
            db.commit()
            return deleted
    except Exception as e:
        print(f"❌ Database error during cleanup: {e}")
        return 0


def get_department_hierarchy() -> Dict[str, List[str]]:
    with get_db() as db:
        departments = db.query(Member.department).distinct().order_by(Member.department).all()
        departments = [dept[0] for dept in departments]
    
    hierarchy = {}
    standalone = []
    
    for dept in departments:
        if ' - ' in dept:
            parent, child = dept.split(' - ', 1)
            if parent not in hierarchy:
                hierarchy[parent] = []
            hierarchy[parent].append(dept)
        else:
            if dept not in hierarchy:
                standalone.append(dept)
    
    for dept in standalone:
        hierarchy[dept] = []
    
    for parent in hierarchy:
        hierarchy[parent].sort(key=str.lower)
    
    sorted_hierarchy = dict(sorted(
        hierarchy.items(),
        key=lambda item: item[0].lower()
    ))
    
    return sorted_hierarchy


def get_emails_by_parent_department(parent_name: str) -> List[str]:
    with get_db() as db:
        emails = db.query(Member.email).filter(
            or_(
                Member.department == parent_name,
                Member.department.like(f"{parent_name} - %")
            )
        ).distinct().all()
        return [email[0] for email in emails]


def upsert_user(
    email: str,
    name: str,
    google_id: str,
    profile_picture: Optional[str] = None
) -> User:
    with get_db() as db:
        user = db.query(User).filter(User.google_id == google_id).first()
        if user:
            user.email = email
            user.name = name
            user.profile_picture = profile_picture
            user.last_login = datetime.now()
        else:
            user = User(
                email=email,
                name=name,
                google_id=google_id,
                profile_picture=profile_picture
            )
            db.add(user)
        db.commit()
        db.refresh(user)
        return user


def get_user_by_id(user_id: int) -> Optional[User]:
    with get_db() as db:
        return db.query(User).filter(User.id == user_id).first()


def get_user_by_email(email: str) -> Optional[User]:
    with get_db() as db:
        return db.query(User).filter(User.email == email).first()


def upsert_oauth_token(
    user_id: int,
    access_token: str,
    refresh_token: str,
    expires_at: datetime,
    scope: str
) -> OAuthToken:
    with get_db() as db:
        token = db.query(OAuthToken).filter(OAuthToken.user_id == user_id).first()
        if token:
            token.access_token_encrypted = encrypt_token(access_token)
            token.refresh_token_encrypted = encrypt_token(refresh_token)
            token.expires_at = expires_at
            token.scope = scope
            token.updated_at = datetime.now()
        else:
            token = OAuthToken(
                user_id=user_id,
                access_token_encrypted=encrypt_token(access_token),
                refresh_token_encrypted=encrypt_token(refresh_token),
                expires_at=expires_at,
                scope=scope
            )
            db.add(token)
        db.commit()
        db.refresh(token)
        return token


def get_oauth_token_by_user_id(user_id: int) -> Optional[Dict]:
    with get_db() as db:
        token = db.query(OAuthToken).filter(OAuthToken.user_id == user_id).first()
        if not token:
            return None
        
        return {
            'id': token.id,
            'user_id': token.user_id,
            'access_token': decrypt_token(token.access_token_encrypted),
            'refresh_token': decrypt_token(token.refresh_token_encrypted),
            'expires_at': token.expires_at,
            'scope': token.scope,
            'token_type': token.token_type
        }


def delete_oauth_token(user_id: int) -> bool:
    try:
        with get_db() as db:
            db.query(OAuthToken).filter(OAuthToken.user_id == user_id).delete()
            db.commit()
            return True
    except Exception as e:
        print(f"❌ Error deleting OAuth token: {e}")
        return False


def ping_db() -> str:
    try:
        with get_db() as db:
            new_ping = KeepAlive(timestamp=datetime.utcnow())
            db.add(new_ping)
            db.commit()
            db.refresh(new_ping)
            
            cutoff = datetime.utcnow() - timedelta(hours=24)
            db.query(KeepAlive).filter(KeepAlive.timestamp < cutoff).delete()
            db.commit()
            
            return new_ping.timestamp.isoformat()
    except Exception as e:
        print(f"❌ Database error during ping: {e}")
        return ""
