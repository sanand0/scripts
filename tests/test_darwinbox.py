import json
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
loader = SourceFileLoader("darwinbox", str(ROOT / "darwinbox"))
spec = spec_from_loader(loader.name, loader)
assert spec is not None
db = module_from_spec(spec)
sys.modules[loader.name] = db
loader.exec_module(db)


def test_strip_html_drops_hidden_spans_scripts_and_styles():
    raw = '<span class="hidden">1795372200</span><style>.a{color:red}</style><div>23-11-2026 &amp; Overdue</div><script>alert(1)</script>'
    assert db.strip_html(raw) == "23-11-2026 & Overdue"


def test_api_message_skips_html_fragment_in_update():
    data = {"status": "success", "update": "<style>.x{}</style><div>big modal</div><script>x()</script>"}
    assert db.api_message(data) == "Approved"
    assert db.api_message({"status": "success", "update": "The request has been approved."}) == "The request has been approved."
    assert db.api_message({"status": 1, "message": "Successfully Approved All"}) == "Successfully Approved All"


def test_parse_vertical_tabs_filters_assigned():
    html = """
    <script>
    let vertical_tabs = [
      {"label":"Attendance","id":"attendance_request","badgeLabel":"01","category":"assigned"},
      {"label":"History","id":"history","badgeLabel":"02","category":"history"}
    ];
    </script>
    """
    tabs = db.parse_vertical_tabs(html)
    assert [t["id"] for t in tabs] == ["attendance_request"]


def test_parse_goal_plan_target():
    assert db.parse_goal_plan_target("/ms/pms/okr/goals/list/1746884?gpID=a69b32dcdbc188") == (
        "1746884",
        "a69b32dcdbc188",
    )
    assert db.parse_goal_plan_target("/ms/pms/appraisal/review/details/871393") is None


def test_normalize_task_maps_actions():
    leave = db.normalize_task(
        "leave_task",
        "Leave Requests",
        {
            "id": "req1",
            "meta": {"employee_name": "Eswar", "request_type": "Sick Leave", "applied_for": "24-12-2026", "attachment_id": "att1"},
            "action_buttons": [{"label": "Approve", "name": "leave_app_rej_approve"}],
        },
    )
    assert leave["action"] == "leave_app_rej_approve"
    assert leave["employee"] == "Eswar"

    revoke = db.normalize_task(
        "leave_task",
        "Leave Requests",
        {
            "id": "req2",
            "meta": {"employee_name": "Pranav", "request_type": "Casual Leave", "applied_for": "30-12-2026"},
            "action_buttons": [{"label": "Revoke Request", "name": "leave_response_revoke"}],
        },
    )
    assert revoke["action"] == "leave_response_revoke"

    gp = db.normalize_task(
        "new_goal_plan",
        "New Goal Plan Tasks",
        {
            "task_id": "gp1",
            "Employee": "<a>Atharva Sharma</a> <div>416851</div>",
            "Task Name": "<label>New Goal Plan Approval</label>",
            "{alias_pms_new_goal_plan} Name": "<label>BSC 2026</label>",
            "meta": {"action_url": "/ms/pms/okr/goals/list/1746884?gpID=a69b32dcdbc188"},
            "action_buttons": [{"label": "Act", "name": "open_url"}],
        },
    )
    assert gp["action"] == "goal_plan_approve"
    assert gp["employee"] == "Atharva Sharma 416851"
    assert gp["details"] == "BSC 2026"

    self_eval = db.normalize_task(
        "pms_review",
        "Appraisal Tasks",
        {
            "task_id": "pms1",
            "Employee": "Anand S",
            "Task Name": "Self Pending",
            "meta": {"action_url": "/ms/pms/appraisal/review/details/871393"},
            "action_buttons": [{"label": "Act", "name": "open_url"}],
        },
    )
    assert self_eval["action"] == "manual"


def test_cdp_cookies_filters_domain():
    ver_resp = MagicMock()
    ver_resp.json.return_value = {"webSocketDebuggerUrl": "ws://localhost:9222/devtools/browser/1"}
    ws = MagicMock()
    ws.recv.return_value = json.dumps({
        "id": 1,
        "result": {
            "cookies": [
                {"name": "session", "value": "abc", "domain": ".darwinbox.com", "path": "/"},
                {"name": "other", "value": "xyz", "domain": "example.com", "path": "/"},
            ]
        },
    })
    with patch.object(db.httpx, "get", return_value=ver_resp), patch.object(db.websocket, "create_connection", return_value=ws):
        jar = db.cdp_cookies("http://localhost:9222", "straive.darwinbox.com")
    assert jar.get("session", domain="darwinbox.com") == "abc"
    assert jar.get("other", domain="example.com") is None


def test_approve_task_dispatches_leave_attendance_goal_plan_and_quick_action():
    client = object.__new__(db.DarwinboxClient)
    client._csrf = "tok123"
    client.client = MagicMock()

    # 1. Attendance approve
    resp = MagicMock()
    resp.json.return_value = {"status": "success", "update": "The request has been approved."}
    client.client.request.return_value = resp
    ok, msg = client.approve_task({
        "id": "att1",
        "action": "attendance_app_rej_accept",
        "action_url": "",
        "buttons": ["Approve"],
        "meta": {},
        "raw": {},
    })
    assert ok and msg == "The request has been approved."
    args, kwargs = client.client.request.call_args
    assert args == ("POST", "/request/process")
    assert kwargs["data"] == {"action": "accept", "id": "att1", "managerresponse": "", "pbqBeYWPUn": "tok123"}

    # 2. Goal plan approve (standard, not checkin)
    gp_get = MagicMock()
    gp_get.json.return_value = {"status": 1, "current_checkin_status": ""}
    gp_app = MagicMock()
    gp_app.json.return_value = {"status": 1, "message": "Successfully Approved All"}
    client.client.request.side_effect = [gp_get, gp_app]
    ok, msg = client.approve_task({
        "id": "gp1",
        "action": "goal_plan_approve",
        "action_url": "/ms/pms/okr/goals/list/1746884?gpID=a69b32dcdbc188",
        "buttons": ["Act"],
        "meta": {},
        "raw": {},
    })
    assert ok and msg == "Successfully Approved All"
    assert client.client.request.call_args_list[-1].args == ("POST", "/Pmsapi/approveAllChanges")
    assert client.client.request.call_args_list[-1].kwargs["json"] == {
        "user_id": "1746884",
        "goal_plan_id": "a69b32dcdbc188",
        "pbqBeYWPUn": "tok123",
    }

    # 3. Manual task without quick action returns False
    ok, msg = client.approve_task({
        "id": "pms1",
        "action": "manual",
        "action_url": "/ms/pms/appraisal/review/details/871393",
        "buttons": ["Act"],
        "meta": {},
        "raw": {},
    })
    assert not ok and "Manual action required" in msg


def test_cdp_cookies_errors_when_missing():
    ver_resp = MagicMock()
    ver_resp.json.return_value = {"webSocketDebuggerUrl": "ws://localhost:9222/devtools/browser/1"}
    ws = MagicMock()
    ws.recv.return_value = json.dumps({"id": 1, "result": {"cookies": []}})
    with (
        patch.object(db.httpx, "get", return_value=ver_resp),
        patch.object(db.websocket, "create_connection", return_value=ws),
        pytest.raises(RuntimeError, match="No cookies found"),
    ):
        db.cdp_cookies("http://localhost:9222", "straive.darwinbox.com")
