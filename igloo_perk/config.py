"""Static configuration for the Perk integration probe.

Nothing company-specific lives here: only the public Perk MCP endpoint, the
OAuth scopes Perk documents, and local directory locations.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "IglooExpenseManager"
CLIENT_NAME = "Igloo Expense Manager"
CLIENT_VERSION = "0.3.0"

# https://developers.perk.com/docs/connect-a-client-to-the-perk-mcp-server
DEFAULT_SERVER_URL = "https://mcp.perk.com/api/mcp/mcp"

# https://developers.perk.com/docs/authenticate-with-the-perk-mcp-server
# Perk grants only the subset that matches the user's existing permissions.
DEFAULT_SCOPES = [
    "user:read",
    "trip:read",
    "expenses:read",
    "spend:expenses:write",
]

# The MCP protocol revision we ask for. The server replies with the one it uses.
MCP_PROTOCOL_VERSION = "2025-06-18"

# Perk keeps in-progress sign-in state for 15 minutes.
LOGIN_TIMEOUT_SECONDS = 15 * 60

# Tool names the brief says were seen earlier. Used only to report differences,
# never to decide what to call.
PREVIOUSLY_SEEN_TOOLS = [
    "expenses_create_expense",
    "expenses_receipt_upload",
    "expenses_update_expense",
    "expenses_query_expenses",
    "expenses_get_expense_form_options",
    "expenses_submit_expense",
    "transactions_list_pending",
]


def app_data_dir() -> Path:
    """Per-OS-user data folder, created on demand."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = app_data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path
