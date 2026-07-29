"""Compiled regex patterns for log parsing and field validation.

All patterns use named groups (?P<name>...) so parsed matches map cleanly to
dictionaries. Patterns are compiled once at import time for efficiency.
"""

import re

# --- Access-log line pattern (Apache/Nginx "combined" format) ---------------
# Example line:
# 127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET /index.html HTTP/1.0" 200 2326 "-" "Mozilla/5.0"
COMBINED_LOG_PATTERN: re.Pattern = re.compile(
    r"(?P<ip>\S+)\s+"
    r"\S+\s+"                                  # identity (usually "-")
    r"(?P<user>\S+)\s+"                        # userid (usually "-")
    r"\[(?P<timestamp>[^\]]+)\]\s+"            # [10/Oct/2000:13:55:36 -0700]
    r'"(?P<method>[A-Z]+)\s+(?P<url>\S+)\s+(?P<protocol>[^"]+)"\s+'
    r"(?P<status>\d{3})\s+"
    r"(?P<size>\d+|-)"
    r'(?:\s+"(?P<referer>[^"]*)"\s+"(?P<agent>[^"]*)")?'
)

# --- Validation patterns ----------------------------------------------------
IP_PATTERN: re.Pattern = re.compile(
    r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$"
)

EMAIL_PATTERN: re.Pattern = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
)

URL_PATTERN: re.Pattern = re.compile(
    r"^https?://[^\s/$.?#].[^\s]*$"
)

# Timestamp format used inside the [...] block of combined logs.
TIMESTAMP_FORMAT = "%d/%b/%Y:%H:%M:%S %z"