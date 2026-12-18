DOCUMENT_FIELDS = {
    "agency": "agencyId",
    "docket_id": "docketId",
    "document_type": "documentType",
    "title": "title",
    "posted_date": "postedDate",
    "modified_date": "modifyDate",
    "effective_date": "effectiveDate",
    "fr_document_number": "frDocNum",
}


def document_metadata(payload: dict) -> dict:
    """Select useful fields from Regulations.gov document metadata."""
    data = payload.get("data")

    if not isinstance(data, dict) or data.get("type") != "documents":
        raise ValueError("Expected Regulations.gov document metadata.")

    attributes = data.get("attributes")
    document_id = data.get("id")

    if not isinstance(attributes, dict) or not isinstance(document_id, str):
        raise ValueError("Document metadata is missing attributes or an ID.")

    return {
        "document_id": document_id,
        **{
            output_name: attributes.get(source_name)
            for output_name, source_name in DOCUMENT_FIELDS.items()
        },
    }
