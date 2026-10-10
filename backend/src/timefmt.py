"""Turn stored ISO timestamps into the labels the UI shows."""
from datetime import datetime


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def _parse(iso):
    return datetime.fromisoformat(iso)


def _clock(dt):
    return dt.strftime("%I:%M %p").lstrip("0")


def day_label(iso):
    """'Today, 9:42 AM' / 'Yesterday, 4:32 PM' / 'Oct 8, 4:32 PM'."""
    dt = _parse(iso)
    days = (datetime.now().date() - dt.date()).days
    if days == 0:
        return f"Today, {_clock(dt)}"
    if days == 1:
        return f"Yesterday, {_clock(dt)}"
    return f"{dt.strftime('%b')} {dt.day}, {_clock(dt)}"


def clock_seconds(iso):
    return _parse(iso).strftime("%I:%M:%S %p").lstrip("0")


def log_stamp(iso):
    dt = _parse(iso)
    return f"{dt.strftime('%b')} {dt.day}, {dt.strftime('%H:%M:%S')}"


def ago(iso):
    secs = int((datetime.now() - _parse(iso)).total_seconds())
    if secs < 60:
        return "Just now"
    if secs < 3600:
        return f"{secs // 60} min ago"
    dt = _parse(iso)
    days = (datetime.now().date() - dt.date()).days
    if days == 0:
        return f"{secs // 3600} hr ago"
    if days == 1:
        return "Yesterday"
    return f"{days} days ago"


def clock_label(iso):
    return _clock(_parse(iso))
