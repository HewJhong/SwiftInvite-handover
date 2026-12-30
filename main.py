"""
SwiftInvite - Main FastAPI Application
Automates Google Calendar invitations for university student organizing committee
"""
import csv
import io
from datetime import datetime, timedelta
from typing import List, Optional, Dict
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Request, Depends
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, EmailStr, Field
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import database
import google_calendar_service
import auth
from config import APP_TITLE, APP_VERSION, BASE_DIR, SESSION_SECRET_KEY, LOCAL_DEV_MODE


# Initialize database on startup
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown events"""
    # Startup
    database.init_database()
    
    deleted_count = database.cleanup_old_meetings(days=90)
    if deleted_count > 0:
        print(f"🗑️  Cleaned up {deleted_count} old meeting record(s) (>90 days)")
    
    print(f"🚀 {APP_TITLE} v{APP_VERSION} started successfully!")
    yield
    # Shutdown (if needed in future)
    print("👋 Shutting down...")

# Initialize FastAPI app with lifespan
app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    description="Automate department-based Google Calendar invitations",
    lifespan=lifespan
)

# Add session middleware for authentication
# Use same_site="lax" for OAuth compatibility (allows cookies on top-level GET redirects)
# NOTE: Must be added BEFORE ProxyHeadersMiddleware (runs AFTER in request chain)
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET_KEY,
    session_cookie="swiftinvite_session",
    max_age=86400,  # 24 hours (session expires after 24 hours of inactivity)
    same_site="lax",  # Works with OAuth GET redirects, prevents CSRF
    https_only=not LOCAL_DEV_MODE,  # Secure cookies in production (HTTPS only)
    path="/",  # Cookie applies to all routes
    domain=None  # Auto-set domain (prevents subdomain leakage)
)

# Trust proxy headers (X-Forwarded-Proto, X-Forwarded-For) from Cloud Run
# This ensures the app sees HTTPS even though Cloud Run forwards HTTP internally
# CRITICAL: Must be added AFTER SessionMiddleware so it runs BEFORE in the request chain
# This allows SessionMiddleware to correctly detect HTTPS and set secure cookies
if not LOCAL_DEV_MODE:
    app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

# Add middleware to prevent caching of authenticated content and add security headers
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """
    Add security headers to prevent caching and session leakage.
    
    CRITICAL: This prevents one user from seeing another user's cached session data.
    """
    response = await call_next(request)
    
    # CRITICAL: Prevent caching for ALL dynamic responses (including redirects and JSON).
    # We previously applied this only to HTML, but redirects like GET / -> 303 /login
    # can also be cached by shared intermediaries, causing cross-user leakage.
    path = request.url.path or "/"
    is_static_asset = path.startswith("/static/") or path.startswith("/assets/") or path in ("/favicon.ico",)
    if not is_static_asset:
        # Prevent ALL caching (browser, proxy, CDN)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        response.headers["Surrogate-Control"] = "no-store"

        # Ensure response varies by cookie (so any cache that ignores no-store still won't mix users)
        existing_vary = response.headers.get("Vary")
        if existing_vary:
            if "Cookie" not in existing_vary:
                response.headers["Vary"] = f"{existing_vary}, Cookie"
        else:
            response.headers["Vary"] = "Cookie"
        
    # Add additional security headers for all responses
    response.headers["X-Frame-Options"] = "DENY"  # Prevent clickjacking
    response.headers["X-Content-Type-Options"] = "nosniff"  # Prevent MIME sniffing
    response.headers["X-XSS-Protection"] = "1; mode=block"  # XSS protection
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    
    return response

# Set up templates
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# ==================== Pydantic Models ====================

class MemberUpload(BaseModel):
    """Model for a single member"""
    name: str
    email: EmailStr
    department: str


class CreateInviteRequest(BaseModel):
    """Model for creating a calendar invite"""
    title: str = Field(..., min_length=1, max_length=200)
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    time: str = Field(..., description="Time in HH:MM format (24-hour)")
    duration_minutes: int = Field(60, ge=15, le=480, description="Duration in minutes")
    description: str = Field("", max_length=2000)
    platform: str = Field("Google Meet", description="Meeting platform")
    selected_departments: List[str] = Field(..., min_items=1)


class InviteResponse(BaseModel):
    """Response model for invite creation"""
    success: bool
    message: str
    event_link: Optional[str] = None
    attendees_count: int = 0
    meeting_id: Optional[int] = None


class SingleUserInviteRequest(BaseModel):
    """Model for creating a single user invite"""
    email: EmailStr
    title: str = Field(..., min_length=1, max_length=200)
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    time: str = Field(..., description="Time in HH:MM format (24-hour)")
    duration_minutes: int = Field(60, ge=15, le=480, description="Duration in minutes")
    description: str = Field("", max_length=2000)
    platform: str = Field("Google Meet", description="Meeting platform")


class BulkInviteRequest(BaseModel):
    """Model for creating bulk invites to multiple selected members"""
    selected_emails: List[EmailStr] = Field(..., min_items=1, description="List of member emails to invite")
    title: str = Field(..., min_length=1, max_length=200)
    date: str = Field(..., description="Date in YYYY-MM-DD format")
    time: str = Field(..., description="Time in HH:MM format (24-hour)")
    duration_minutes: int = Field(60, ge=15, le=480, description="Duration in minutes")
    description: str = Field("", max_length=2000)
    platform: str = Field("Google Meet", description="Meeting platform")


class UpdateMeetingRequest(BaseModel):
    """Model for updating a meeting"""
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    date: Optional[str] = Field(None, description="Date in YYYY-MM-DD format")
    time: Optional[str] = Field(None, description="Time in HH:MM format (24-hour)")
    duration_minutes: Optional[int] = Field(None, ge=15, le=480)
    description: Optional[str] = Field(None, max_length=2000)
    platform: Optional[str] = None
    selected_departments: Optional[List[str]] = None


class CreateMemberRequest(BaseModel):
    """Model for creating a new member"""
    name: str = Field(..., min_length=1, max_length=255, description="Member's full name")
    email: EmailStr = Field(..., description="Member's email address")
    department: str = Field(..., min_length=1, max_length=255, description="Department name")


class UpdateMemberRequest(BaseModel):
    """Model for updating an existing member"""
    name: Optional[str] = Field(None, min_length=1, max_length=255, description="Member's full name")
    email: Optional[EmailStr] = Field(None, description="Member's email address")
    department: Optional[str] = Field(None, min_length=1, max_length=255, description="Department name")


class MemberResponse(BaseModel):
    """Response model for member operations"""
    success: bool
    message: str
    member: Optional[Dict] = None


# ==================== Authentication Routes ====================

@app.get("/login")
async def login_page(request: Request):
    """Display login page"""
    return templates.TemplateResponse("login.html", {"request": request})


@app.get("/auth/google")
async def google_login(request: Request):
    """Initiate Google OAuth flow"""
    from config import REDIRECT_URI
    
    # Authlib automatically generates and validates state parameter
    # Use configured REDIRECT_URI as keyword argument to ensure HTTPS in production
    return await auth.oauth.google.authorize_redirect(
        request, 
        redirect_uri=REDIRECT_URI
    )


@app.get("/auth/callback")
async def google_callback(request: Request):
    """Handle OAuth callback from Google"""
    try:
        # Authlib automatically validates the state parameter
        # This will raise an error if state doesn't match or is missing
        token = await auth.oauth.google.authorize_access_token(request)
        
        user_info = token.get('userinfo')
        if not user_info:
            raise HTTPException(status_code=400, detail="Failed to get user info from Google")
        
        user = database.upsert_user(
            email=user_info['email'],
            name=user_info.get('name', user_info['email']),
            google_id=user_info['sub'],
            profile_picture=user_info.get('picture')
        )
        
        from datetime import datetime, timedelta
        expires_at = datetime.now() + timedelta(seconds=token.get('expires_in', 3600))
        
        database.upsert_oauth_token(
            user_id=user.id,
            access_token=token['access_token'],
            refresh_token=token.get('refresh_token', ''),
            expires_at=expires_at,
            scope=token.get('scope', ' '.join(auth.SCOPES))
        )
        
        # CRITICAL: Clear existing session and create new one to prevent session fixation
        old_session_data = dict(request.session)  # Save OAuth state data
        request.session.clear()
        
        # Restore only OAuth state if needed (in case of refresh)
        for key in old_session_data:
            if key.startswith('_state_'):
                request.session[key] = old_session_data[key]
        
        # Set new user session data
        request.session['user_id'] = user.id
        request.session['user_email'] = user.email
        request.session['user_name'] = user.name
        
        print(f"✅ User logged in (user_id: {user.id})")
        
        return RedirectResponse(url='/', status_code=303)
    
    except Exception as e:
        print(f"❌ OAuth callback error: {e}")
        return templates.TemplateResponse(
            "error.html",
            {
                "request": request,
                "error_title": "Authentication Failed",
                "error_message": f"Failed to authenticate with Google: {str(e)}"
            },
            status_code=400
        )


@app.get("/logout")
async def logout(request: Request):
    """Log out the current user"""
    request.session.clear()
    return RedirectResponse(url='/', status_code=303)


# ==================== Web Routes (HTML Pages) ====================

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, current_user=Depends(auth.get_current_user_optional)):
    """
    Main dashboard page
    """
    if not current_user and not LOCAL_DEV_MODE:
        return RedirectResponse(url='/login', status_code=303)
    
    departments = database.get_all_departments()
    members = database.get_all_members()
    # Dashboard lists meetings that involve the logged-in user: ones they created
    # (their Calendar) or ones where they are an attendee. Without a user (dev mode),
    # the full recent list is shown.
    meetings = database.get_recent_meetings(
        days=30,
        user_id=current_user.id if current_user else None,
        user_email=current_user.email if current_user else None,
    )
    department_hierarchy = database.get_department_hierarchy()
    
    return templates.TemplateResponse("index.html", {
        "request": request,
        "current_user": current_user,
        "departments": departments,
        "members": members,
        "meetings": meetings,
        "department_hierarchy": department_hierarchy,
        "total_members": len(members),
        "total_departments": len(departments),
        "dev_mode": LOCAL_DEV_MODE
    })


@app.get("/create-invite", response_class=HTMLResponse)
async def create_invite_page(
    request: Request,
    department: Optional[str] = None,
    current_user=Depends(auth.get_current_user)
):
    """
    Create invite page with optional pre-selected department
    """
    departments = database.get_all_departments()
    department_hierarchy = database.get_department_hierarchy()
    
    return templates.TemplateResponse("create_invite.html", {
        "request": request,
        "current_user": current_user,
        "departments": departments,
        "department_hierarchy": department_hierarchy,
        "preselected_department": department,
        "dev_mode": LOCAL_DEV_MODE
    })


# ==================== API Endpoints ====================

@app.post("/api/upload-csv")
async def upload_csv(file: UploadFile = File(...), current_user=Depends(auth.get_current_user)):
    """
    Upload a CSV file containing member data.
    
    Expected CSV format:
    name,email,department
    John Doe,john@example.com,Industrial Liaison
    Jane Smith,jane@example.com,Logistics
    
    Returns:
        JSON with upload statistics
    """
    if not file.filename.endswith('.csv'):
        raise HTTPException(status_code=400, detail="File must be a CSV")
    
    try:
        # Read the CSV file
        contents = await file.read()
        decoded = contents.decode('utf-8')
        csv_reader = csv.DictReader(io.StringIO(decoded))
        
        # Validate CSV headers
        required_fields = {'name', 'email', 'department'}
        if not required_fields.issubset(set(csv_reader.fieldnames or [])):
            raise HTTPException(
                status_code=400,
                detail=f"CSV must contain columns: {', '.join(required_fields)}"
            )
        
        # Prepare members list
        members = []
        for row_num, row in enumerate(csv_reader, start=2):
            # Skip empty rows
            if not any(row.values()):
                continue
            
            # Validate required fields
            if not all([row.get('name'), row.get('email'), row.get('department')]):
                raise HTTPException(
                    status_code=400,
                    detail=f"Row {row_num}: Missing required field(s)"
                )
            
            member_data = {
                'name': row['name'].strip(),
                'email': row['email'].strip().lower(),
                'department': database.normalize_department_name(row['department'])
            }
            
            members.append(member_data)
        
        if not members:
            raise HTTPException(status_code=400, detail="CSV file is empty")
        
        # Replace all members in database with new CSV data
        count = database.replace_all_members(members)
        
        return {
            "success": True,
            "message": f"Database replaced: {count} member(s) uploaded",
            "total_processed": count
        }
    
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File encoding error. Please ensure CSV is UTF-8 encoded")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing CSV: {str(e)}")


@app.get("/api/departments")
async def get_departments(current_user=Depends(auth.get_current_user)):
    """
    Get all unique departments with hierarchical structure.
    
    Returns:
        JSON with flat list and hierarchical structure
    """
    departments = database.get_all_departments()
    hierarchy = database.get_department_hierarchy()
    return {
        "success": True,
        "departments": departments,
        "hierarchy": hierarchy,
        "count": len(departments)
    }


@app.get("/api/members")
async def get_members(current_user=Depends(auth.get_current_user)):
    """
    Get all members from the database.
    
    Returns:
        JSON list of members with their details
    """
    members = database.get_all_members()
    return {
        "success": True,
        "members": members,
        "count": len(members)
    }


@app.post("/api/members", response_model=MemberResponse, status_code=201)
async def create_member(
    member_request: CreateMemberRequest,
    current_user=Depends(auth.get_current_user)
):
    """
    Create a new member in the database.
    
    Args:
        member_request: Member data (name, email, department)
        current_user: Authenticated user (from session)
    
    Returns:
        JSON with created member data and success message
    
    Raises:
        400: Email already exists
        500: Database error
    """
    created_member = database.create_member(
        name=member_request.name,
        email=member_request.email,
        department=member_request.department
    )
    
    if created_member is None:
        raise HTTPException(
            status_code=400,
            detail=f"Member with email {member_request.email} already exists"
        )
    
    print(f"✅ Member created: member_id={created_member['id']} by user_id={current_user.id}")
    
    return MemberResponse(
        success=True,
        message=f"Member {created_member['name']} created successfully",
        member=created_member
    )


@app.get("/api/members/{member_id}")
async def get_member(
    member_id: int,
    current_user=Depends(auth.get_current_user)
):
    """
    Get a single member by ID.
    
    Returns:
        JSON with member details
    
    Raises:
        404: Member not found
    """
    member = database.get_member_by_id(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    return {
        "success": True,
        "member": member
    }


@app.put("/api/members/{member_id}", response_model=MemberResponse)
async def update_member(
    member_id: int,
    member_request: UpdateMemberRequest,
    current_user=Depends(auth.get_current_user)
):
    """
    Update an existing member's information.
    
    Args:
        member_id: ID of member to update
        member_request: Updated member data (all fields optional)
        current_user: Authenticated user (from session)
    
    Returns:
        JSON with updated member data and success message
    
    Raises:
        404: Member not found
        400: Email conflicts with another member
        500: Database error
    """
    try:
        updated_member = database.update_member(
            member_id=member_id,
            name=member_request.name,
            email=member_request.email,
            department=member_request.department
        )
        
        if updated_member is None:
            raise HTTPException(status_code=404, detail="Member not found")
        
        print(f"✅ Member updated: member_id={member_id} by user_id={current_user.id}")
        
        return MemberResponse(
            success=True,
            message=f"Member {updated_member['name']} updated successfully",
            member=updated_member
        )
    
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating member: {str(e)}")


@app.delete("/api/members/{member_id}", response_model=MemberResponse)
async def delete_member(
    member_id: int,
    current_user=Depends(auth.get_current_user)
):
    """
    Delete a member from the database.
    
    Args:
        member_id: ID of member to delete
        current_user: Authenticated user (from session)
    
    Returns:
        JSON with success message
    
    Raises:
        404: Member not found
        500: Database error
    """
    member = database.get_member_by_id(member_id)
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    success = database.delete_member(member_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to delete member")
    
    print(f"✅ Member deleted: member_id={member_id} by user_id={current_user.id}")
    
    return MemberResponse(
        success=True,
        message=f"Member {member['name']} deleted successfully",
        member=None
    )


@app.post("/api/create-invite", response_model=InviteResponse)
async def create_invite(
    invite_request: CreateInviteRequest,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Create a Google Calendar invite for selected departments.
    
    Process:
    1. Expand parent departments to include sub-departments
    2. Query database for all unique emails in selected departments
    3. Create a Google Calendar event with those attendees
    4. Save meeting to database
    5. Send invitations automatically
    
    Returns:
        JSON with event details and link
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        expanded_departments = []
        for dept in invite_request.selected_departments:
            if ' - ' not in dept:
                parent_emails = database.get_emails_by_parent_department(dept)
                if parent_emails:
                    expanded_departments.append(dept)
                    all_depts = database.get_all_departments()
                    sub_depts = [d for d in all_depts if d.startswith(f"{dept} - ")]
                    expanded_departments.extend(sub_depts)
                else:
                    expanded_departments.append(dept)
            else:
                expanded_departments.append(dept)
        
        expanded_departments = list(set(expanded_departments))
        
        attendee_emails = database.get_emails_by_departments(expanded_departments)
        
        if not attendee_emails:
            raise HTTPException(
                status_code=404,
                detail="No members found in the selected department(s)"
            )
        
        # CRITICAL: Add the organizer (logged-in user) as an attendee so they see the meeting on their calendar
        if current_user.email not in attendee_emails:
            attendee_emails.append(current_user.email)
        
        try:
            event_date = datetime.strptime(invite_request.date, "%Y-%m-%d")
            event_time = datetime.strptime(invite_request.time, "%H:%M").time()
            start_datetime = datetime.combine(event_date.date(), event_time)
            end_datetime = start_datetime + timedelta(minutes=invite_request.duration_minutes)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"Invalid date/time format: {str(e)}")
        
        if start_datetime < datetime.now():
            raise HTTPException(status_code=400, detail="Event cannot be scheduled in the past")
        
        full_description = invite_request.description
        if invite_request.platform.lower() != "google meet":
            full_description = f"Platform: {invite_request.platform}\n\n{invite_request.description}"
        
        event_result = google_calendar_service.create_calendar_event(
            access_token=user_tokens['access_token'],
            title=invite_request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            attendee_emails=attendee_emails,
            description=full_description,
            platform=invite_request.platform
        )
        
        if not event_result:
            raise HTTPException(
                status_code=500,
                detail="Failed to create calendar event. Please check Google Calendar authentication."
            )
        
        meeting_id = database.insert_meeting(
            event_id=event_result.get('id'),
            title=invite_request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            duration_minutes=invite_request.duration_minutes,
            platform=invite_request.platform,
            description=invite_request.description,
            departments=expanded_departments,
            attendees=attendee_emails,
            created_by_user_id=current_user.id
        )
        
        return InviteResponse(
            success=True,
            message=f"Calendar invite sent to {len(attendee_emails)} member(s)",
            event_link=event_result.get('link'),
            attendees_count=len(attendee_emails),
            meeting_id=meeting_id
        )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating invite: {str(e)}")


@app.get("/api/test-calendar")
async def test_calendar(
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Test Google Calendar API connection.
    
    Returns:
        JSON with connection status
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        success = google_calendar_service.test_calendar_connection(
            access_token=user_tokens['access_token']
        )
        if success:
            return {"success": True, "message": "Google Calendar API connected successfully"}
        else:
            return {"success": False, "message": "Failed to connect to Google Calendar API"}
    except FileNotFoundError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error testing calendar: {str(e)}")


@app.delete("/api/members")
async def clear_members(current_user=Depends(auth.get_current_user)):
    """
    Clear all members from the database (for testing/reset purposes).
    
    Returns:
        JSON with success status
    """
    success = database.clear_all_members()
    if success:
        return {"success": True, "message": "All members cleared from database"}
    else:
        raise HTTPException(status_code=500, detail="Failed to clear members")


@app.get("/api/meetings")
async def get_meetings(
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Get recent meetings (30-day window by created_at) that involve the user:
    organized by them or listed as an attendee.

    Returns:
        JSON list of meetings
    """
    meetings = database.get_recent_meetings(
        days=30, user_id=current_user.id, user_email=current_user.email
    )
    return {
        "success": True,
        "meetings": meetings,
        "count": len(meetings)
    }


@app.get("/api/meetings/{meeting_id}")
async def get_meeting(
    meeting_id: int,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Get a single meeting by ID.
    
    Returns:
        JSON with meeting details
    """
    meeting = database.get_meeting_by_id(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found")
    if not database.user_can_view_meeting(meeting, current_user.id, current_user.email):
        raise HTTPException(status_code=403, detail="Not authorized to access this meeting")
    return {
        "success": True,
        "meeting": meeting
    }


@app.put("/api/meetings/{meeting_id}")
async def update_meeting(
    meeting_id: int,
    request: UpdateMeetingRequest,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Update a meeting and sync with Google Calendar.
    
    Returns:
        JSON with success status
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        meeting = database.get_meeting_by_id(meeting_id)
        if not meeting:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if meeting.get("created_by_user_id") != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized to edit this meeting")
        
        start_datetime = None
        end_datetime = None
        
        if request.date or request.time:
            date_str = request.date if request.date else meeting['start_datetime'].split('T')[0]
            time_str = request.time if request.time else meeting['start_datetime'].split('T')[1][:5]
            
            event_date = datetime.strptime(date_str, "%Y-%m-%d")
            event_time = datetime.strptime(time_str, "%H:%M").time()
            start_datetime = datetime.combine(event_date.date(), event_time)
            
            duration = request.duration_minutes if request.duration_minutes else meeting['duration_minutes']
            end_datetime = start_datetime + timedelta(minutes=duration)
        
        attendee_emails = None
        if request.selected_departments:
            expanded_departments = []
            for dept in request.selected_departments:
                if ' - ' not in dept:
                    parent_emails = database.get_emails_by_parent_department(dept)
                    if parent_emails:
                        expanded_departments.append(dept)
                        all_depts = database.get_all_departments()
                        sub_depts = [d for d in all_depts if d.startswith(f"{dept} - ")]
                        expanded_departments.extend(sub_depts)
                    else:
                        expanded_departments.append(dept)
                else:
                    expanded_departments.append(dept)
            
            expanded_departments = list(set(expanded_departments))
            attendee_emails = database.get_emails_by_departments(expanded_departments)
        
        calendar_result = google_calendar_service.update_calendar_event(
            access_token=user_tokens['access_token'],
            event_id=meeting['event_id'],
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            attendee_emails=attendee_emails,
            description=request.description,
            platform=request.platform
        )
        
        if not calendar_result:
            raise HTTPException(
                status_code=500,
                detail="Failed to update Google Calendar event"
            )
        
        database.update_meeting(
            meeting_id=meeting_id,
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            duration_minutes=request.duration_minutes,
            platform=request.platform,
            description=request.description,
            departments=expanded_departments if request.selected_departments else None,
            attendees=attendee_emails
        )
        
        return {
            "success": True,
            "message": "Meeting updated successfully",
            "event_link": calendar_result.get('link')
        }
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating meeting: {str(e)}")


@app.delete("/api/meetings/{meeting_id}")
async def cancel_meeting(
    meeting_id: int,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Cancel a meeting and remove from Google Calendar.
    
    Returns:
        JSON with success status
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        meeting = database.get_meeting_by_id(meeting_id)
        if not meeting:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if meeting.get("created_by_user_id") != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized to cancel this meeting")
        
        success = google_calendar_service.delete_calendar_event(
            access_token=user_tokens['access_token'],
            event_id=meeting['event_id']
        )
        
        if success:
            database.delete_meeting(meeting_id)
            return {
                "success": True,
                "message": "Meeting cancelled successfully"
            }
        else:
            raise HTTPException(
                status_code=500,
                detail="Failed to cancel Google Calendar event"
            )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error cancelling meeting: {str(e)}")


@app.delete("/api/meetings/cleanup")
async def cleanup_old_meetings_endpoint(
    days: int = 90,
    current_user=Depends(auth.get_current_user)
):
    """
    Manually trigger cleanup of old meeting records.
    
    Args:
        days: Delete meetings older than this many days (default: 90)
        current_user: Authenticated user (from session)
    
    Returns:
        JSON with number of records deleted
    
    Note:
        This endpoint allows manual cleanup control. Automatic cleanup
        happens on application startup with 90-day retention.
    """
    if days < 7:
        raise HTTPException(
            status_code=400,
            detail="Minimum retention period is 7 days"
        )
    
    deleted_count = database.cleanup_old_meetings(days=days)
    
    print(f"🗑️  Manual cleanup: {deleted_count} meeting(s) deleted (>{days} days old) by user_id={current_user.id}")
    
    return {
        "success": True,
        "message": f"Cleaned up {deleted_count} meeting record(s) older than {days} days",
        "deleted_count": deleted_count
    }


@app.post("/api/create-single-invite", response_model=InviteResponse)
async def create_single_invite(
    request: SingleUserInviteRequest,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Create a Google Calendar invite for a single user.
    
    Returns:
        JSON with event details and link
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        members = database.get_all_members()
        member = next((m for m in members if m['email'].lower() == request.email.lower()), None)
        
        if not member:
            raise HTTPException(
                status_code=404,
                detail=f"Member with email {request.email} not found in database"
            )
        
        try:
            event_date = datetime.strptime(request.date, "%Y-%m-%d")
            event_time = datetime.strptime(request.time, "%H:%M").time()
            start_datetime = datetime.combine(event_date.date(), event_time)
            end_datetime = start_datetime + timedelta(minutes=request.duration_minutes)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"Invalid date/time format: {str(e)}")
        
        if start_datetime < datetime.now():
            raise HTTPException(status_code=400, detail="Event cannot be scheduled in the past")
        
        full_description = request.description
        if request.platform.lower() != "google meet":
            full_description = f"Platform: {request.platform}\n\n{request.description}"
        
        # CRITICAL: Include organizer (logged-in user) as an attendee
        attendee_emails_list = [request.email]
        if current_user.email != request.email:
            attendee_emails_list.append(current_user.email)
        
        event_result = google_calendar_service.create_calendar_event(
            access_token=user_tokens['access_token'],
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            attendee_emails=attendee_emails_list,
            description=full_description,
            platform=request.platform
        )
        
        if not event_result:
            raise HTTPException(
                status_code=500,
                detail="Failed to create calendar event. Please check Google Calendar authentication."
            )
        
        meeting_id = database.insert_meeting(
            event_id=event_result.get('id'),
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            duration_minutes=request.duration_minutes,
            platform=request.platform,
            description=request.description,
            departments=[member['department']],
            attendees=[request.email],
            created_by_user_id=current_user.id
        )
        
        return InviteResponse(
            success=True,
            message=f"Calendar invite sent to {member['name']}",
            event_link=event_result.get('link'),
            attendees_count=1,
            meeting_id=meeting_id
        )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating invite: {str(e)}")


@app.post("/api/create-bulk-invite", response_model=InviteResponse)
async def create_bulk_invite(
    request: BulkInviteRequest,
    http_request: Request,
    current_user=Depends(auth.get_current_user)
):
    """
    Create a Google Calendar invite for multiple selected members.
    
    Process:
    1. Validate all selected emails exist in database
    2. Create a Google Calendar event with all attendees
    3. Save meeting to database with unique departments from selected members
    4. Return event details and link
    
    Returns:
        JSON with event details and link
    """
    try:
        user_tokens = await auth.get_user_tokens(http_request)
        
        if not user_tokens:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Please log in again."
            )
        
        found_members = database.get_members_by_emails(request.selected_emails)
        
        if not found_members:
            raise HTTPException(
                status_code=404,
                detail="No members found with the selected email addresses"
            )
        
        found_emails = {m['email'].lower() for m in found_members}
        requested_emails = {email.lower() for email in request.selected_emails}
        missing_emails = requested_emails - found_emails
        
        if missing_emails:
            raise HTTPException(
                status_code=404,
                detail=f"Members not found: {', '.join(missing_emails)}"
            )
        
        try:
            event_date = datetime.strptime(request.date, "%Y-%m-%d")
            event_time = datetime.strptime(request.time, "%H:%M").time()
            start_datetime = datetime.combine(event_date.date(), event_time)
            end_datetime = start_datetime + timedelta(minutes=request.duration_minutes)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"Invalid date/time format: {str(e)}")
        
        if start_datetime < datetime.now():
            raise HTTPException(status_code=400, detail="Event cannot be scheduled in the past")
        
        full_description = request.description
        if request.platform.lower() != "google meet":
            full_description = f"Platform: {request.platform}\n\n{request.description}"
        
        attendee_emails = [m['email'] for m in found_members]
        if current_user.email not in attendee_emails:
            attendee_emails.append(current_user.email)
        
        event_result = google_calendar_service.create_calendar_event(
            access_token=user_tokens['access_token'],
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            attendee_emails=attendee_emails,
            description=full_description,
            platform=request.platform
        )
        
        if not event_result:
            raise HTTPException(
                status_code=500,
                detail="Failed to create calendar event. Please check Google Calendar authentication."
            )
        
        unique_departments = list(set(m['department'] for m in found_members))
        
        meeting_id = database.insert_meeting(
            event_id=event_result.get('id'),
            title=request.title,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            duration_minutes=request.duration_minutes,
            platform=request.platform,
            description=request.description,
            departments=unique_departments,
            attendees=attendee_emails,
            created_by_user_id=current_user.id
        )
        
        return InviteResponse(
            success=True,
            message=f"Calendar invite sent to {len(attendee_emails)} member(s)",
            event_link=event_result.get('link'),
            attendees_count=len(attendee_emails),
            meeting_id=meeting_id
        )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error creating bulk invite: {str(e)}")


# ==================== Health Check ====================

@app.post("/api/keep-alive")
async def keep_alive():
    """
    Keep the database alive by performing a read/write operation.
    """
    print("🔔 Keep-alive endpoint called")
    timestamp = database.ping_db()
    
    if not timestamp:
         raise HTTPException(status_code=500, detail="Database ping failed")
    
    print(f"✅ Database pinged successfully at {timestamp}")
    return {
        "success": True, 
        "message": f"Database pinged successfully at {timestamp}",
        "timestamp": timestamp
    }


@app.get("/health")
async def health_check():
    """
    Health check endpoint
    """
    return {
        "status": "healthy",
        "app": APP_TITLE,
        "version": APP_VERSION
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
