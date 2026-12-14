"""Keep invitation secrets out of logs.

Invitation links look like /game/<token>/...; anyone who can read the logs could
otherwise join a waiting room. This filter rewrites the token to [redacted] in every
log record that passes through our handlers (Django request logs and the dev server's
access log).
"""
import logging
import re

TOKEN_IN_PATH = re.compile(r"(/game/)(?!new/)[A-Za-z0-9_\-]{8,}")


def redact(text):
    return TOKEN_IN_PATH.sub(r"\1[redacted]", text)


class RedactInviteTokens(logging.Filter):
    def filter(self, record):
        try:
            message = record.getMessage()
        except Exception:  # never break logging
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        return True
