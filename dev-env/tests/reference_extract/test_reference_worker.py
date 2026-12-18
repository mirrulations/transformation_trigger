import json
import logging
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws


SOURCE = "reference-source"
DEST = "reference-output"
ROOT = "raw-data/CMS/CMS-2026-1024/text-CMS-2026-1024/documents"
KEY = f"{ROOT}/CMS-2026-1024-0002_content.html"
OUT = ("derived-data/CMS/CMS-2026-1024/mirrulations/document_references/documents_references/citeurl/"
       "CMS-2026-1024-0002.references.json")
META_KEY = f"{ROOT}/CMS-2026-1024-0002.json"
META_OUT = ("derived-data/CMS/CMS-2026-1024/mirrulations/document_references/documents_metadata/"
            "CMS-2026-1024-0002.metadata.json")
RAW_METADATA = {"data": {"id": "CMS-2026-1024-0002", "type": "documents", "attributes": {
    "agencyId": "CMS", "docketId": "CMS-2026-1024", "documentType": "Rule", "title": "Example rule",
    "postedDate": "2026-10-24T04:00:00Z", "modifyDate": "2026-10-25T04:00:00Z",
    "effectiveDate": None, "frDocNum": "2026-12345", "commentEndDate": "dropped"}}}


@pytest.fixture
def worker(monkeypatch):
    # SAM adds the individual function's CodeUri to the import path.
    function_dir = Path(__file__).resolve().parents[2] / "lambda_functions/reference_extract"
    monkeypatch.syspath_prepend(str(function_dir))
    from lambda_functions.reference_extract.app import handler

    monkeypatch.setenv("REFERENCE_OUTPUT_BUCKET", DEST)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    with mock_aws():
        s3 = boto3.client("s3")
        for bucket in (SOURCE, DEST):
            s3.create_bucket(Bucket=bucket)
        yield s3, handler


def test_extracts_original_text_and_positions(worker):
    s3, handler = worker
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"<p>\r\n66 FR\r\n41316\r\n</p>")
    result = handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert result == {"statusCode": 200, "status": "created", "output_key": OUT, "reference_count": 1,
                      "metadata_status": "missing_source", "metadata_key": META_OUT}
    obj = s3.get_object(Bucket=DEST, Key=OUT)
    assert obj["ContentType"] == "application/json"
    doc = json.loads(obj["Body"].read())
    assert doc["document_id"] == "CMS-2026-1024-0002"
    ref, = doc["references"]
    assert ref["matched"] == "66 FR 41316"
    assert ref["original"] == "66 FR\r\n41316"
    assert ref["location"] == {"start_line": 2, "start_column": 1, "end_line": 3, "end_column": 5}


def test_duplicate_delivery_and_equivalent_html_extensions(worker):
    s3, handler = worker
    s3.put_bucket_versioning(Bucket=DEST, VersioningConfiguration={"Status": "Enabled"})
    for key, status in [(KEY, "created"), (KEY, "already_exists"), (KEY[:-1], "already_exists")]:
        s3.put_object(Bucket=SOURCE, Key=key, Body=b"<p>No citations.</p>")
        result = handler({"bucket": SOURCE, "file_key": key}, None)
        assert result["status"] == status and result["reference_count"] == 0
    versions = s3.list_object_versions(Bucket=DEST)["Versions"]
    assert [v["Key"] for v in versions] == [OUT]


def test_conflicting_source_does_not_replace_output(worker):
    s3, handler = worker
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"<p>66 FR 41316</p>")
    handler({"bucket": SOURCE, "file_key": KEY}, None)
    original = s3.get_object(Bucket=DEST, Key=OUT)["Body"].read()
    s3.put_object(Bucket=SOURCE, Key=KEY[:-1], Body=b"<p>Different content.</p>")
    with pytest.raises(ValueError, match="Conflicting reference result"):
        handler({"bucket": SOURCE, "file_key": KEY[:-1]}, None)
    assert s3.get_object(Bucket=DEST, Key=OUT)["Body"].read() == original


@pytest.mark.parametrize("key", [KEY.replace("raw-data/", "derived-data/"),
                                 KEY.replace("/documents/", "/comments/"), KEY + ".json"])
def test_rejects_other_object_types(worker, key):
    s3, handler = worker
    with pytest.raises(ValueError):
        handler({"bucket": SOURCE, "file_key": key}, None)
    assert s3.list_objects_v2(Bucket=DEST)["KeyCount"] == 0


def test_missing_and_undecodable_source_never_publish_empty_success(worker):
    s3, handler = worker
    with pytest.raises(ClientError) as error:
        handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert error.value.response["Error"]["Code"] == "NoSuchKey"
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"\xffinvalid")
    with pytest.raises(UnicodeDecodeError):
        handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert s3.list_objects_v2(Bucket=DEST)["KeyCount"] == 0


def test_writes_metadata_when_raw_json_arrived_first(worker):
    s3, handler = worker
    s3.put_object(Bucket=SOURCE, Key=META_KEY, Body=json.dumps(RAW_METADATA).encode())
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"<p>\n66 FR 41316\n</p>")
    result = handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert (result["status"], result["metadata_status"], result["metadata_key"]) == ("created", "created", META_OUT)
    meta = json.loads(s3.get_object(Bucket=DEST, Key=META_OUT)["Body"].read())
    assert meta == {
        "document_id": "CMS-2026-1024-0002", "agency": "CMS", "docket_id": "CMS-2026-1024",
        "document_type": "Rule", "title": "Example rule", "posted_date": "2026-10-24T04:00:00Z",
        "modified_date": "2026-10-25T04:00:00Z", "effective_date": None,
        "fr_document_number": "2026-12345", "source_file": "CMS-2026-1024-0002_content.html", "line_count": 3}
    assert handler({"bucket": SOURCE, "file_key": KEY}, None)["metadata_status"] == "already_exists"


def test_missing_metadata_is_logged_and_references_still_written(worker, caplog):
    s3, handler = worker
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"<p>66 FR 41316</p>")
    with caplog.at_level(logging.WARNING):
        result = handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert (result["status"], result["metadata_status"]) == ("created", "missing_source")
    assert [o["Key"] for o in s3.list_objects_v2(Bucket=DEST)["Contents"]] == [OUT]
    assert "Metadata JSON missing for CMS-2026-1024-0002" in caplog.text


def test_mismatched_metadata_fails_after_references_are_saved(worker):
    s3, handler = worker
    wrong = json.loads(json.dumps(RAW_METADATA))
    wrong["data"]["id"] = "CMS-2026-1024-0003"
    s3.put_object(Bucket=SOURCE, Key=META_KEY, Body=json.dumps(wrong).encode())
    s3.put_object(Bucket=SOURCE, Key=KEY, Body=b"<p>66 FR 41316</p>")
    with pytest.raises(ValueError, match="Metadata document ID does not match"):
        handler({"bucket": SOURCE, "file_key": KEY}, None)
    assert [o["Key"] for o in s3.list_objects_v2(Bucket=DEST)["Contents"]] == [OUT]
