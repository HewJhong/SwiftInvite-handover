"""
Authentication module for Google OAuth 2.0 and session management
"""
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from authlib.integrations.starlette_client import OAuth
from starlette.config import Config

from config import (
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    REDIRECT_URI,
    SCOPES,
    LOCAL_DEV_MODE,
    DEV_USER_EMAIL,
    DEV_USER_NAME
)
import database

config = Config()

oauth = OAuth()
oauth.register(
    name='google',
    client_id=GOOGLE_CLIENT_ID,
    client_secret=GOOGLE_CLIENT_SECRET,
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={
        'scope': ' '.join(SCOPES)
    },
    # Explicitly set redirect_uri to ensure HTTPS is used in production
    redirect_uri=REDIRECT_URI
)


async def get_current_user(request: Request):
    """
    Dependency to get the current authenticated user.
    Raises 401 if not authenticated.
    
    In LOCAL_DEV_MODE, automatically creates and returns a mock user.
    """
    # Local dev mode bypass
    if LOCAL_DEV_MODE:
        return get_or_create_dev_user()
    
    user_id = request.session.get('user_id')
    
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated. Please log in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    user = database.get_user_by_id(user_id)
    if not user:
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User session invalid. Please log in again.",
        )
    
    return user


async def get_current_user_optional(request: Request):
    """
    Dependency to get current user if authenticated, None otherwise.
    Does not raise exceptions.
    
    In LOCAL_DEV_MODE, automatically returns mock user.
    """
    # Local dev mode bypass
    if LOCAL_DEV_MODE:
        return get_or_create_dev_user()
    
    user_id = request.session.get('user_id')
    
    if not user_id:
        return None
    
    return database.get_user_by_id(user_id)


async def get_user_tokens(request: Request) -> Optional[dict]:
    """
    Get the current user's OAuth tokens and refresh if expired.
    
    In LOCAL_DEV_MODE, returns mock tokens (Google Calendar API won't work).
    
    Returns:
        dict: Token data with decrypted access_token and refresh_token
        None: If user not authenticated or tokens not found
    """
    # Local dev mode bypass - return mock tokens
    if LOCAL_DEV_MODE:
        return await get_dev_tokens()
    
    user_id = request.session.get('user_id')
    
    if not user_id:
        return None
    
    token_data = database.get_oauth_token_by_user_id(user_id)
    
    if not token_data:
        return None
    
    if token_data['expires_at'] < datetime.now():
        token_data = await refresh_user_token(user_id, token_data['refresh_token'])
    
    return token_data


async def refresh_user_token(user_id: int, refresh_token: str) -> Optional[dict]:
    """
    Refresh an expired access token using the refresh token.
    
    Args:
        user_id: User's database ID
        refresh_token: Refresh token (decrypted)
    
    Returns:
        dict: Updated token data
        None: If refresh failed
    """
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request as GoogleRequest
        
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            token_uri='https://oauth2.googleapis.com/token'
        )
        
        creds.refresh(GoogleRequest())
        
        expires_at = datetime.now() + timedelta(seconds=creds.expiry.timestamp() - datetime.now().timestamp())
        
        token = database.upsert_oauth_token(
            user_id=user_id,
            access_token=creds.token,
            refresh_token=creds.refresh_token or refresh_token,
            expires_at=expires_at,
            scope=' '.join(SCOPES)
        )
        
        return database.get_oauth_token_by_user_id(user_id)
    
    except Exception as e:
        print(f"❌ Error refreshing token: {e}")
        return None


def create_oauth_state() -> str:
    """Generate a random state parameter for CSRF protection."""
    return secrets.token_urlsafe(32)


def validate_oauth_state(request: Request, state: str) -> bool:
    """
    Validate OAuth state parameter against session.
    
    Args:
        request: Starlette request object
        state: State parameter from OAuth callback
    
    Returns:
        bool: True if valid, False otherwise
    """
    session_state = request.session.get('oauth_state')
    
    if not session_state or session_state != state:
        return False
    
    request.session.pop('oauth_state', None)
    return True


def get_or_create_dev_user():
    """
    Get or create a mock user for local development mode.
    Only used when LOCAL_DEV_MODE=True.
    
    Returns a mock user object that looks like a database user.
    """
    if not LOCAL_DEV_MODE:
        raise RuntimeError("get_or_create_dev_user() can only be called in LOCAL_DEV_MODE")
    
    # Try to get existing dev user from database
    user = database.get_user_by_email(DEV_USER_EMAIL)
    
    if not user:
        # Create mock user in database
        user = database.upsert_user(
            email=DEV_USER_EMAIL,
            name=DEV_USER_NAME,
            google_id=f"dev_google_id_{DEV_USER_EMAIL}",
            profile_picture=None
        )
    
    return user


async def get_dev_tokens() -> dict:
    """
    Returns mock tokens for local development mode.
    These are fake tokens that won't work with real Google APIs.
    
    Returns:
        dict: Mock token dictionary with warning message
    """
    return {
        "access_token": "DEV_MODE_MOCK_TOKEN",
        "token_type": "Bearer",
        "expires_in": 3600,
        "scope": " ".join(SCOPES),
        "_warning": "This is a mock token for LOCAL_DEV_MODE. Google Calendar API calls will fail."
    }
