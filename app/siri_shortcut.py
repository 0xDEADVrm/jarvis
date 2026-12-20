"""Builds the "Jarvis" Siri Shortcut as a .shortcut (binary plist) file.

The shortcut is a hands-free conversation loop:

    Repeat 25 times
        Dictate Text (stops listening after a pause)
        Get Contents of URL  POST <server>/api/siri  {"q": Dictated Text}
        Speak  reply
        If done is "yes" -> Stop This Shortcut
    End Repeat

Saying nothing, "stop", "thanks" or "goodbye" ends it. iOS/macOS only import signed
shortcuts, so the file must be signed on a Mac:  shortcuts sign -m anyone -i in -o out
"""

from __future__ import annotations

import plistlib
import uuid

OBJ = "\ufffc"  # Shortcuts' placeholder character for an inserted variable


def _uid() -> str:
    return str(uuid.uuid4()).upper()


def _text(s: str) -> dict:
    return {"Value": {"string": s}, "WFSerializationType": "WFTextTokenString"}


def _var_text(output_uuid: str, output_name: str) -> dict:
    """A text field containing just the output of an earlier action."""
    return {
        "Value": {
            "string": OBJ,
            "attachmentsByRange": {
                "{0, 1}": {"OutputUUID": output_uuid, "Type": "ActionOutput", "OutputName": output_name}
            },
        },
        "WFSerializationType": "WFTextTokenString",
    }


def _var(output_uuid: str, output_name: str) -> dict:
    return {
        "Value": {"OutputUUID": output_uuid, "Type": "ActionOutput", "OutputName": output_name},
        "WFSerializationType": "WFTextTokenAttachment",
    }


def _dict_field(items: list[tuple[str, dict]]) -> dict:
    return {
        "Value": {
            "WFDictionaryFieldValueItems": [
                {"WFItemType": 0, "WFKey": _text(k), "WFValue": v} for k, v in items
            ]
        },
        "WFSerializationType": "WFDictionaryFieldValue",
    }


def _action(identifier: str, **params) -> dict:
    return {"WFWorkflowActionIdentifier": identifier, "WFWorkflowActionParameters": params}


def _conversation_loop(endpoint: str, token: str) -> list[dict]:
    repeat_group, if_group = _uid(), _uid()
    dictated, fetched, reply, done = _uid(), _uid(), _uid(), _uid()
    return [
        _action("is.workflow.actions.repeat.count", GroupingIdentifier=repeat_group,
                WFControlFlowMode=0, WFRepeatCount=25),
        _action("is.workflow.actions.dictatetext", UUID=dictated,
                WFDictateTextStopListening="After Pause"),
        _post(endpoint, token, fetched, [("q", _var_text(dictated, "Dictated Text"))]),
        *_speak_reply(fetched, reply),
        _action("is.workflow.actions.getvalueforkey", UUID=done, WFGetDictionaryValueType="Value",
                WFDictionaryKey="done", WFInput=_var(fetched, "Contents of URL")),
        _action(
            "is.workflow.actions.conditional",
            GroupingIdentifier=if_group,
            WFControlFlowMode=0,
            WFCondition=4,  # "is"
            WFConditionalActionString="yes",
            WFInput={"Type": "Variable", "Variable": _var(done, "Dictionary Value")},
        ),
        _action("is.workflow.actions.exit"),
        _action("is.workflow.actions.conditional", GroupingIdentifier=if_group, WFControlFlowMode=2),
        _action("is.workflow.actions.repeat.count", GroupingIdentifier=repeat_group, WFControlFlowMode=2),
    ]


def _post(endpoint: str, token: str, uuid_: str, fields: list[tuple[str, dict]]) -> dict:
    return _action(
        "is.workflow.actions.downloadurl",
        UUID=uuid_,
        WFURL=endpoint,
        WFHTTPMethod="POST",
        ShowHeaders=True,
        WFHTTPHeaders=_dict_field([("Authorization", _text(f"Bearer {token}"))]),
        WFHTTPBodyType="JSON",
        WFJSONValues=_dict_field(fields),
    )


def _speak_reply(fetched: str, reply: str) -> list[dict]:
    return [
        _action("is.workflow.actions.getvalueforkey", UUID=reply, WFGetDictionaryValueType="Value",
                WFDictionaryKey="reply", WFInput=_var(fetched, "Contents of URL")),
        _action("is.workflow.actions.speaktext", WFText=_var_text(reply, "Dictionary Value"),
                WFSpeakTextWait=True),
    ]


def _workflow(actions: list[dict], glyph: int, color: int) -> bytes:
    workflow = {
        "WFWorkflowClientVersion": "2302.0.4",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": color, "WFWorkflowIconGlyphNumber": glyph},
        "WFWorkflowTypes": ["Watch"],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowImportQuestions": [],
        "WFQuickActionSurfaces": [],
        "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowActions": actions,
    }
    return plistlib.dumps(workflow, fmt=plistlib.FMT_BINARY)


def build_shortcut(endpoint: str, token: str) -> bytes:
    """"Jarvis": a hands-free conversation."""
    return _workflow(_conversation_loop(endpoint, token), glyph=59511, color=463140863)


def build_briefing_shortcut(briefing_endpoint: str, siri_endpoint: str, token: str) -> bytes:
    """"Good Morning": reads today's calendar and reminders on the phone, asks the server for a
    spoken briefing, speaks it, then stays in conversation for follow-up questions.
    Run it from a Personal Automation ("When my alarm is stopped")."""
    events, reminders, location, fetched, reply = _uid(), _uid(), _uid(), _uid(), _uid()
    actions = [
        _action("is.workflow.actions.getupcomingevents", UUID=events, WFGetUpcomingItemCount=10),
        _action("is.workflow.actions.getupcomingreminders", UUID=reminders, WFGetUpcomingItemCount=10),
        _action("is.workflow.actions.getcurrentlocation", UUID=location),
        _post(briefing_endpoint, token, fetched, [
            ("calendar", _var_text(events, "Upcoming Events")),
            ("reminders", _var_text(reminders, "Upcoming Reminders")),
            ("location", _var_text(location, "Current Location")),
        ]),
        *_speak_reply(fetched, reply),
        *_conversation_loop(siri_endpoint, token),
    ]
    return _workflow(actions, glyph=59446, color=4251333119)
