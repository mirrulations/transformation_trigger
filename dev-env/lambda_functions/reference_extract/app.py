import hashlib
import json
import logging
import os
from contextlib import closing
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

import boto3
from botocore.exceptions import ClientError

from document_references.document_io import read_html
from document_references.extraction.extractor import ReferenceExtractor
from document_references.extraction.metadata import document_metadata
from document_references.extraction.processing import build_references, document_id_from_html


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


@cache
def get_extractor():
    """Reuse compiled citation templates while the Lambda container is warm."""
    return ReferenceExtractor()


def write_references(s3, bucket, key, data, source_digest, kind="reference"):
    """Create one complete result, accepting an identical prior delivery."""
    try:
        s3.put_object(
            Bucket=bucket, Key=key, Body=data, ContentType="application/json",
            Metadata={"source-sha256": source_digest}, IfNoneMatch="*",
        )
        return "created"
    except ClientError as error:
        if error.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise

    existing = s3.get_object(Bucket=bucket, Key=key)
    prior_digest = existing["Metadata"].get("source-sha256")
    with closing(existing["Body"]) as body:
        if prior_digest in (None, source_digest) and body.read() == data:
            return "already_exists"
    raise ValueError(f"Conflicting {kind} result at s3://{bucket}/{key}")


def write_metadata(s3, source_bucket, output_bucket, folder, agency, docket, doc_id, source_file, line_count):
    """Save selected document metadata when its raw JSON has already arrived."""
    source_key = f"{folder}/{doc_id}.json"
    output_key = f"derived-data/{agency}/{docket}/mirrulations/document_references/documents_metadata/{doc_id}.metadata.json"
    try:
        obj = s3.get_object(Bucket=source_bucket, Key=source_key)
    except ClientError as error:
        if error.response["Error"]["Code"] != "NoSuchKey":
            raise
        # Expected order is JSON first; a backfill run can add this later.
        logger.warning("Metadata JSON missing for %s: s3://%s/%s", doc_id, source_bucket, source_key)
        return "missing_source", output_key
    with closing(obj["Body"]) as body:
        raw = body.read()
    record = document_metadata(json.loads(raw))
    if record["document_id"] != doc_id:
        raise ValueError(f"Metadata document ID does not match {doc_id}: {source_key!r}")
    record["source_file"] = source_file
    record["line_count"] = line_count
    data = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    status = write_references(s3, output_bucket, output_key, data, hashlib.sha256(raw).hexdigest(), "metadata")
    logger.info("Metadata %s: s3://%s/%s", status, output_bucket, output_key)
    return status, output_key


def handler(event, context):
    """Read one document HTML object and save its reference JSON in derived-data."""
    source_bucket = event["bucket"]
    source_key = event["file_key"]
    parts = source_key.split("/")
    if len(parts) != 6 or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Invalid document key: {source_key!r}")
    prefix, agency, docket, text_dir, category, filename = parts
    name = Path(filename)
    if (prefix != "raw-data" or text_dir != f"text-{docket}" or category != "documents"
            or name.suffix.lower() not in {".htm", ".html"} or not document_id_from_html(name)):
        raise ValueError(f"Expected a raw document HTML key: {source_key!r}")

    output_bucket = os.environ["REFERENCE_OUTPUT_BUCKET"]
    s3 = boto3.client("s3")
    source_hash = hashlib.sha256()
    with TemporaryDirectory() as directory:
        local_path = Path(directory) / filename
        obj = s3.get_object(Bucket=source_bucket, Key=source_key)
        with closing(obj["Body"]) as body, local_path.open("wb") as file:
            for chunk in body.iter_chunks(1024 * 1024):
                source_hash.update(chunk)
                file.write(chunk)
        record = build_references(local_path, get_extractor())
        line_count = len(read_html(local_path).splitlines())

    doc_id = record["document_id"]
    output_key = f"derived-data/{agency}/{docket}/mirrulations/document_references/documents_references/citeurl/{doc_id}.references.json"
    data = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    status = write_references(s3, output_bucket, output_key, data, source_hash.hexdigest())
    count = len(record["references"])
    logger.info("Reference extraction %s: s3://%s/%s (%d references)", status, output_bucket, output_key, count)
    # References are already saved, so a metadata problem never blocks them.
    metadata_status, metadata_key = write_metadata(
        s3, source_bucket, output_bucket, "/".join(parts[:5]), agency, docket, doc_id, filename, line_count)
    return {"statusCode": 200, "status": status, "output_key": output_key, "reference_count": count,
            "metadata_status": metadata_status, "metadata_key": metadata_key}
