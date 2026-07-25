"""Notification service package."""
from app.notify.service import send_email, send_sms

__all__ = ["send_email", "send_sms"]
