"""
Google Calendar API service module
Handles OAuth 2.0 authentication and calendar operations
"""
import os
from pathlib import Path
from datetime import datetime, timedelta
from typing import List, Optional, Dict

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import SCOPES


def get_calendar_service(access_token: str):
    """
    Get an authenticated Google Calendar service using a user's access token.
    
    Args:
        access_token: User's OAuth access token (decrypted)
    
    Returns:
        googleapiclient.discovery.Resource: Authenticated Calendar service
    
    Raises:
        Exception: If authentication fails
    """
    creds = Credentials(token=access_token)
    service = build('calendar', 'v3', credentials=creds)
    return service


def get_primary_calendar_timezone(service) -> str:
    """
    Fetch the authenticated user's primary calendar timezone.

    This avoids hardcoding a timezone (which can make events appear on a different
    day/time and look like they 'didn't show up' in the UI).
    """
    try:
        cal = service.calendars().get(calendarId='primary').execute()
        tz = cal.get("timeZone")
        return tz or "UTC"
    except Exception:
        # Fall back safely; Google will still accept event creation.
        return "UTC"


def create_calendar_event(
    access_token: str,
    title: str,
    start_datetime: datetime,
    end_datetime: datetime,
    attendee_emails: List[str],
    description: str = "",
    platform: str = "Google Meet",
    timezone: Optional[str] = None
) -> Optional[Dict]:
    """
    Create a Google Calendar event with attendees.
    
    Args:
        access_token: User's OAuth access token
        title: Event title
        start_datetime: Start date and time
        end_datetime: End date and time
        attendee_emails: List of attendee email addresses
        description: Event description
        platform: Meeting platform (Google Meet, Discord, Zoom, etc.)
        timezone: Timezone for the event
    
    Returns:
        Dict with event details if successful, None otherwise
    """
    try:
        service = get_calendar_service(access_token)
        # Prefer the user's primary calendar timezone unless explicitly provided
        event_timezone = timezone or get_primary_calendar_timezone(service)
        
        # Prepare attendees list
        attendees = [{'email': email} for email in attendee_emails]
        
        # Prepare event body
        event = {
            'summary': title,
            'description': description,
            'start': {
                'dateTime': start_datetime.isoformat(),
                'timeZone': event_timezone,
            },
            'end': {
                'dateTime': end_datetime.isoformat(),
                'timeZone': event_timezone,
            },
            'attendees': attendees,
            'reminders': {
                'useDefault': False,
                'overrides': [
                    {'method': 'email', 'minutes': 24 * 60},
                    {'method': 'popup', 'minutes': 30},
                ],
            },
        }
        
        # Add conference data for Google Meet
        if platform.lower() == "google meet":
            event['conferenceData'] = {
                'createRequest': {
                    'requestId': f"{datetime.now().timestamp()}",
                    'conferenceSolutionKey': {'type': 'hangoutsMeet'}
                }
            }
        
        # Create the event
        if platform.lower() == "google meet":
            created_event = service.events().insert(
                calendarId='primary',
                body=event,
                conferenceDataVersion=1,
                sendUpdates='all'
            ).execute()
        else:
            created_event = service.events().insert(
                calendarId='primary',
                body=event,
                sendUpdates='all'
            ).execute()
        
        return {
            'id': created_event.get('id'),
            'link': created_event.get('htmlLink'),
            'status': created_event.get('status'),
            'hangout_link': created_event.get('hangoutLink', ''),
        }
    
    except HttpError as error:
        print(f"❌ An error occurred: {error}")
        return None
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return None


def test_calendar_connection(access_token: str) -> bool:
    """
    Test the Google Calendar API connection.
    
    Args:
        access_token: User's OAuth access token
    
    Returns:
        bool: True if connection is successful
    """
    try:
        service = get_calendar_service(access_token)
        # Try to get calendar list
        calendar_list = service.calendarList().list(maxResults=1).execute()
        print("✅ Calendar connection test successful")
        return True
    except Exception as e:
        print(f"❌ Calendar connection test failed: {e}")
        return False


def update_calendar_event(
    access_token: str,
    event_id: str,
    title: Optional[str] = None,
    start_datetime: Optional[datetime] = None,
    end_datetime: Optional[datetime] = None,
    attendee_emails: Optional[List[str]] = None,
    description: Optional[str] = None,
    platform: Optional[str] = None,
    timezone: Optional[str] = None
) -> Optional[Dict]:
    """
    Update an existing Google Calendar event.
    
    Args:
        access_token: User's OAuth access token
        event_id: Google Calendar event ID
        title: New event title (optional)
        start_datetime: New start datetime (optional)
        end_datetime: New end datetime (optional)
        attendee_emails: New list of attendee emails (optional)
        description: New description (optional)
        platform: New meeting platform (optional)
        timezone: Timezone for the event
    
    Returns:
        Dict with updated event details if successful, None otherwise
    """
    try:
        service = get_calendar_service(access_token)
        event_timezone = timezone or get_primary_calendar_timezone(service)
        
        event = service.events().get(calendarId='primary', eventId=event_id).execute()
        
        if title is not None:
            event['summary'] = title
        if description is not None:
            event['description'] = description
        if start_datetime is not None:
            event['start'] = {
                'dateTime': start_datetime.isoformat(),
                'timeZone': event_timezone,
            }
        if end_datetime is not None:
            event['end'] = {
                'dateTime': end_datetime.isoformat(),
                'timeZone': event_timezone,
            }
        if attendee_emails is not None:
            event['attendees'] = [{'email': email} for email in attendee_emails]
        
        if platform is not None and platform.lower() == "google meet":
            if 'conferenceData' not in event:
                event['conferenceData'] = {
                    'createRequest': {
                        'requestId': f"{datetime.now().timestamp()}",
                        'conferenceSolutionKey': {'type': 'hangoutsMeet'}
                    }
                }
        
        updated_event = service.events().update(
            calendarId='primary',
            eventId=event_id,
            body=event,
            conferenceDataVersion=1 if platform and platform.lower() == "google meet" else 0,
            sendUpdates='all'
        ).execute()
        
        print(f"✅ Event updated: {updated_event.get('htmlLink')}")
        
        return {
            'id': updated_event.get('id'),
            'link': updated_event.get('htmlLink'),
            'status': updated_event.get('status'),
            'hangout_link': updated_event.get('hangoutLink', ''),
        }
    
    except HttpError as error:
        if error.resp.status == 404:
            print(f"❌ Event not found: {event_id}")
        else:
            print(f"❌ An error occurred: {error}")
        return None
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return None


def delete_calendar_event(access_token: str, event_id: str) -> bool:
    """
    Delete (cancel) a Google Calendar event.
    
    Args:
        access_token: User's OAuth access token
        event_id: Google Calendar event ID
    
    Returns:
        bool: True if successful
    """
    try:
        service = get_calendar_service(access_token)
        
        service.events().delete(
            calendarId='primary',
            eventId=event_id,
            sendUpdates='all'
        ).execute()
        
        print(f"✅ Event deleted: {event_id}")
        return True
    
    except HttpError as error:
        if error.resp.status == 404:
            print(f"⚠️  Event not found (already deleted?): {event_id}")
            return True
        else:
            print(f"❌ An error occurred: {error}")
            return False
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return False
