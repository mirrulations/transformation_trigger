import json
from unittest.mock import Mock
from urllib.parse import quote_plus

import pytest

from lambda_functions.orchestrator import app


KEY = "raw-data/ACF/ACF-2025-0004/text-ACF-2025-0004/documents/ACF-2025-0004-0001_content.htm"
REFERENCE = "ReferenceExtractFunction"
SUMMARY = "HTMSummaryIngestFunction"


@pytest.fixture
def client(monkeypatch):
    for name in (
        "SQL_DOCKET_INGEST_FUNCTION", "SQL_DOCUMENT_INGEST_FUNCTION", "SQL_COMMENT_INGEST_FUNCTION",
        "OPENSEARCH_COMMENT_INGEST_FUNCTION", "OPENSEARCH_TEXT_EXTRACT_FUNCTION",
        "SQL_FEDERAL_DOCUMENT_INGEST_FUNCTION",
    ):
        monkeypatch.setenv(name, name)
    monkeypatch.setenv("REFERENCE_EXTRACT_FUNCTION", REFERENCE)
    monkeypatch.setenv("HTM_SUMMARY_INGEST_FUNCTION", SUMMARY)
    client = Mock()
    client.invoke.return_value = {"StatusCode": 200}
    monkeypatch.setattr(app, "get_lambda_client", lambda: client)
    return client


def event_for(key):
    return {"Records": [{"s3": {"bucket": {"name": "test-bucket"}, "object": {"key": key}}}]}


def test_sns_document_html_reaches_both_functions(client):
    event = {"Records": [{"Sns": {"Message": json.dumps(event_for(KEY))}}]}
    assert app.orch_lambda(event, None)["statusCode"] == 200
    calls = {c.kwargs["FunctionName"]: c.kwargs for c in client.invoke.call_args_list}
    assert client.invoke.call_count == 2
    assert calls[REFERENCE]["InvocationType"] == "Event"
    assert calls[SUMMARY]["InvocationType"] == "RequestResponse"
    for call in calls.values():
        assert json.loads(call["Payload"]) == {"bucket": "test-bucket", "file_key": KEY}


@pytest.mark.parametrize("failing_function", [REFERENCE, SUMMARY])
def test_one_invoke_failure_still_attempts_the_other(client, failing_function):
    def invoke(**kwargs):
        if kwargs["FunctionName"] == failing_function:
            raise RuntimeError(f"Failed to invoke {failing_function}")
        return {"StatusCode": 200}

    client.invoke.side_effect = invoke
    result = app.orch_lambda(event_for(KEY), None)
    assert result["statusCode"] == 500
    assert failing_function in result["body"]
    assert sorted(c.kwargs["FunctionName"] for c in client.invoke.call_args_list) == sorted([REFERENCE, SUMMARY])


@pytest.mark.parametrize(
    "key, expected",
    [
        (KEY.removesuffix(".htm") + ".HTML", [REFERENCE, SUMMARY]),
        (KEY.replace("/documents/", "/comments_attachments/"), [SUMMARY]),
        (KEY.replace("/documents/", "/documents/attachments/"), [SUMMARY]),
        (KEY.replace("/text-ACF-2025-0004/", "/text-other/"), [SUMMARY]),
        (KEY.replace("raw-data/", "derived-data/"), []),
        (quote_plus(KEY.replace("raw-data/", "derived-data/")), []),
        (KEY.replace(".htm", ".json"), ["SQL_DOCUMENT_INGEST_FUNCTION"]),
    ],
)
def test_only_document_html_is_sent_to_reference_function(client, key, expected):
    assert app.orch_lambda(event_for(key), None)["statusCode"] == 200
    assert sorted(c.kwargs["FunctionName"] for c in client.invoke.call_args_list) == sorted(expected)


@pytest.mark.parametrize("via_sns", [False, True], ids=["direct-s3", "via-sns"])
@pytest.mark.parametrize("safe", ["/", ""], ids=["plain-slashes", "encoded-slashes"])
def test_html_workers_receive_the_original_s3_key(client, via_sns, safe):
    # The plus, space and literal "%2F" in the filename must survive one decode.
    key = KEY.replace("_content.htm", "+copy (1)%2F.htm")
    event = event_for(quote_plus(key, safe=safe))
    if via_sns:
        event = {"Records": [{"Sns": {"Message": json.dumps(event)}}]}

    assert app.orch_lambda(event, None)["statusCode"] == 200
    calls = client.invoke.call_args_list
    assert [call.kwargs["FunctionName"] for call in calls] == [REFERENCE, SUMMARY]
    for call in calls:
        assert json.loads(call.kwargs["Payload"]) == {"bucket": "test-bucket", "file_key": key}
