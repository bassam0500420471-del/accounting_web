import base64
from datetime import datetime, timezone as utc_timezone
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from django.db import transaction
from django.utils import timezone
from lxml import etree
from zatca.models import (
    ZatcaEnvironmentSettings,
    ZatcaDeviceChain,
    ZatcaDocument,
)
from zatca.services.api_client import ZatcaAPI
from zatca.services.hash_service import calculate_invoice_hash
from zatca.services.chain_service import _inspect_xml
Status = ZatcaDocument.Status
class ZatcaSubmissionError(Exception):
    pass
def _load_certificate(token):
    data = token.encode("ascii")
    for _ in range(3):
        for loader in (
            x509.load_pem_x509_certificate,
            x509.load_der_x509_certificate,
        ):
            try:
                return loader(data)
            except ValueError:
                pass
        try:
            data = base64.b64decode(
                b"".join(data.split()),
                validate=True,
            )
        except ValueError:
            break
    raise ZatcaSubmissionError("Invalid production certificate.")
def _check_credentials(env, doc, xml):
    token = (env.production_binary_security_token or "").strip()
    secret = (env.production_secret or "").strip()
    if not token or not secret or not env.production_request_id:
        raise ZatcaSubmissionError("Production credentials missing.")
    certificate = _load_certificate(token)
    now = datetime.now(utc_timezone.utc)
    if hasattr(certificate, "not_valid_before_utc"):
        valid_from = certificate.not_valid_before_utc
        valid_until = certificate.not_valid_after_utc
    else:
        valid_from = certificate.not_valid_before.replace(
            tzinfo=utc_timezone.utc
        )
        valid_until = certificate.not_valid_after.replace(
            tzinfo=utc_timezone.utc
        )
    if not valid_from <= now <= valid_until:
        raise ZatcaSubmissionError(
            "Production certificate is expired or not yet valid."
        )
    try:
        private_key = serialization.load_pem_private_key(
            (env.private_key or "").encode("utf-8"),
            password=None,
        )
    except ValueError:
        raise ZatcaSubmissionError("Invalid device private key.")
    if (
        not isinstance(private_key, ec.EllipticCurvePrivateKey)
        or private_key.curve.name != "secp256k1"
    ):
        raise ZatcaSubmissionError("Invalid EGS signing key curve.")
    if (
        certificate.public_key().public_numbers()
        != private_key.public_key().public_numbers()
    ):
        raise ZatcaSubmissionError("Certificate and key mismatch.")
    if doc.subtype == "0200000":
        root = etree.fromstring(xml)
        certificates = root.xpath(
            ".//*[local-name()='X509Certificate']/text()"
        )
        if len(certificates) != 1:
            raise ZatcaSubmissionError("Document certificate missing.")
        embedded = base64.b64decode(
            "".join(certificates[0].split()),
            validate=True,
        )
        if embedded != certificate.public_bytes(
            serialization.Encoding.DER
        ):
            raise ZatcaSubmissionError(
                "Document was signed by a different certificate."
            )
    return token, secret
def _validate_cleared_xml(doc, value):
    if not isinstance(value, str) or not value:
        raise ValueError("Cleared invoice is missing.")
    xml = base64.b64decode(value, validate=True)
    root = etree.fromstring(
        xml,
        parser=etree.XMLParser(
            resolve_entities=False,
            no_network=True,
        ),
    )
    if root.findtext("{*}UUID") != str(doc.document_uuid):
        raise ValueError("Cleared UUID mismatch.")
    if root.findtext("{*}ID") != doc.document_number:
        raise ValueError("Cleared document number mismatch.")
    if calculate_invoice_hash(xml) != doc.invoice_hash:
        raise ValueError("Cleared invoice hash mismatch.")
    qr = root.xpath(
        "./*[local-name()='AdditionalDocumentReference']"
        "[*[local-name()='ID']='QR']"
        "//*[local-name()='EmbeddedDocumentBinaryObject']/text()"
    )
    if len(qr) != 1 or not qr[0].strip():
        raise ValueError("Cleared QR is missing.")
    signatures = root.xpath(
        ".//*[local-name()='Signature' and "
        "namespace-uri()='http://www.w3.org/2000/09/xmldsig#']"
    )
    if not signatures:
        raise ValueError("Clearance signature missing.")
    return xml
def interpret_response(doc, result):
    code = result.get("status_code")
    body = result.get("response")
    if not isinstance(body, dict):
        return Status.UNKNOWN, None, "Invalid response body."
    standard = doc.subtype == "0100000"
    field = "clearanceStatus" if standard else "reportingStatus"
    expected = "CLEARED" if standard else "REPORTED"
    validation = body.get("validationResults")
    if not isinstance(validation, dict):
        validation = {}
    errors = validation.get("errorMessages")
    if code in (200, 202):
        if (
            body.get(field) != expected
            or validation.get("status") not in ("PASS", "WARNING")
            or errors != []
        ):
            return Status.UNKNOWN, None, "Acceptance not confirmed."
        if standard:
            try:
                xml = _validate_cleared_xml(
                    doc,
                    body.get("clearedInvoice"),
                )
            except Exception:
                return Status.UNKNOWN, None, "Invalid cleared XML."
            return Status.CLEARED, xml, "Clearance confirmed."
        return Status.REPORTED, None, "Reporting confirmed."
    if code == 400:
        if (
            body.get(field) != expected
            and isinstance(errors, list)
            and errors
        ):
            return Status.REJECTED, None, "Validation rejected."
    return Status.UNKNOWN, None, "Manual review required."
@transaction.atomic(durable=True)
def _claim_document(environment_settings_id, document_id):
    env = ZatcaEnvironmentSettings.objects.select_for_update().get(
        pk=environment_settings_id
    )
    chain = ZatcaDeviceChain.objects.select_for_update().get(
        environment_settings=env
    )
    doc = ZatcaDocument.objects.select_for_update().get(
        pk=document_id,
        chain=chain,
    )
    if doc.status in (Status.CLEARED, Status.REPORTED):
        return doc, None
    if doc.status != Status.PREPARED:
        raise ZatcaSubmissionError(
            "Document cannot be submitted again automatically."
        )
    if env.environment not in ("sandbox", "simulation"):
        raise ZatcaSubmissionError(
            "Live production submission is not enabled."
        )
    if not env.is_enabled or env.status != "active":
        raise ZatcaSubmissionError("Environment is not active.")
    if chain.device_uuid != (env.device_uuid or "").strip():
        raise ZatcaSubmissionError("Device UUID mismatch.")
    pending = chain.documents.filter(
        icv__lt=doc.icv
    ).exclude(
        status__in=[
            Status.CLEARED,
            Status.REPORTED,
            Status.REJECTED,
        ]
    )
    if pending.exists():
        raise ZatcaSubmissionError(
            "Earlier documents require resolution."
        )
    if doc.original_document_id:
        required = (
            Status.CLEARED
            if doc.subtype == "0100000"
            else Status.REPORTED
        )
        if doc.original_document.status != required:
            raise ZatcaSubmissionError(
                "Original invoice has not been accepted."
            )
    xml = bytes(doc.xml_payload)
    if calculate_invoice_hash(xml) != doc.invoice_hash:
        raise ZatcaSubmissionError("Archived hash mismatch.")
    metadata = _inspect_xml(
        xml,
        doc.icv,
        doc.previous_invoice_hash,
        doc.original_document,
    )
    for field, value in metadata.items():
        if getattr(doc, field) != value:
            raise ZatcaSubmissionError(
                "Archived metadata mismatch."
            )
    token, secret = _check_credentials(env, doc, xml)
    updated = ZatcaDocument.objects.filter(
        pk=doc.pk,
        status=Status.PREPARED,
    ).update(
        status=Status.SENDING,
        submitted_at=timezone.now(),
        updated_at=timezone.now(),
    )
    if updated != 1:
        raise ZatcaSubmissionError("Concurrent submission detected.")
    return doc, (
        env.environment,
        token,
        secret,
        xml,
    )
@transaction.atomic(durable=True)
def _save_result(
    document_id,
    status,
    cleared_xml,
    result,
    decision,
):
    doc = ZatcaDocument.objects.select_for_update().get(
        pk=document_id
    )
    if doc.status != Status.SENDING:
        raise ZatcaSubmissionError("Submission state changed.")
    doc.status = status
    doc.cleared_xml = cleared_xml
    doc.response_code = result.get("status_code")
    doc.response_data = {
        "response": result.get("response"),
        "response_headers": result.get("response_headers", {}),
        "decision": decision,
    }
    doc.save(update_fields=[
        "status",
        "cleared_xml",
        "response_code",
        "response_data",
        "updated_at",
    ])
    return doc
def submit_document(
    *,
    environment_settings_id,
    document_id,
    allow_network=False,
):
    if not allow_network:
        raise ZatcaSubmissionError(
            "Explicit network permission is required."
        )
    if transaction.get_connection().in_atomic_block:
        raise ZatcaSubmissionError(
            "Submission requires a separate transaction."
        )
    doc, payload = _claim_document(
        environment_settings_id,
        document_id,
    )
    if payload is None:
        return doc
    environment, token, secret, xml = payload
    result = {}
    try:
        api = ZatcaAPI(environment=environment)
        method = (
            api.clear_invoice
            if doc.subtype == "0100000"
            else api.report_invoice
        )
        result = method(
            production_csid=token,
            production_secret=secret,
            invoice_hash=doc.invoice_hash,
            invoice_uuid=doc.document_uuid,
            invoice_xml=xml,
        )
        status, cleared_xml, decision = interpret_response(
            doc,
            result,
        )
    except Exception as exc:
        status = Status.UNKNOWN
        cleared_xml = None
        decision = (
            "Submission result uncertain: "
            + type(exc).__name__
        )
    return _save_result(
        doc.pk,
        status,
        cleared_xml,
        result,
        decision,
    )
