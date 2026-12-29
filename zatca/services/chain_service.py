import base64
from uuid import UUID
from django.db import transaction
from django.utils import timezone
from zatca.services.signature_service import verify_invoice_signature
from zatca.services.qr_service import generate_phase2_qr_from_signed_xml
from zatca.services.xml_generator import _is_sales_invoice, _is_pos_invoice
from lxml import etree
from zatca.models import (
    ZatcaEnvironmentSettings,
    ZatcaDeviceChain,
    ZatcaDocument,
)
from zatca.services.hash_service import (
    calculate_invoice_hash,
    get_first_invoice_hash,
)
class ZatcaChainError(Exception):
    pass
@transaction.atomic
def initialize_chain(environment_settings_id, *, confirm_new_egs=False):
    env = (
        ZatcaEnvironmentSettings.objects
        .select_for_update()
        .get(pk=environment_settings_id)
    )
    device_uuid = (env.device_uuid or "").strip()
    if not device_uuid:
        raise ZatcaChainError("Device UUID is required.")
    if not env.is_enabled or env.status != "active":
        raise ZatcaChainError("ZATCA environment is not active.")
    existing = ZatcaDeviceChain.objects.filter(
        environment_settings=env
    ).first()
    if existing is not None:
        if existing.device_uuid != device_uuid:
            raise ZatcaChainError(
                "Device identity changed. Chain reset is prohibited."
            )
        return existing
    if not confirm_new_egs:
        raise ZatcaChainError(
            "Explicit confirmation of a new EGS is required."
        )
    return ZatcaDeviceChain.objects.create(
        environment_settings=env,
        device_uuid=device_uuid,
        last_icv=0,
        last_invoice_hash="",
    )
def _reference(root, name):
    nodes = root.xpath(
        "./*[local-name()='AdditionalDocumentReference']"
        "[*[local-name()='ID']=$name]",
        name=name,
    )
    if len(nodes) != 1:
        raise ZatcaChainError(
            f"Expected one reference: {name}"
        )
    return nodes[0]
def _inspect_xml(xml, icv, previous_hash, original_document):
    root = etree.fromstring(
        xml,
        parser=etree.XMLParser(
            resolve_entities=False,
            no_network=True,
        ),
    )
    if etree.QName(root).localname != "Invoice":
        raise ZatcaChainError("Invalid document root.")
    number = (root.findtext("{*}ID") or "").strip()
    if not number:
        raise ZatcaChainError("Document number is missing.")
    document_uuid = UUID(root.findtext("{*}UUID"))
    type_node = root.find("{*}InvoiceTypeCode")
    if type_node is None:
        raise ZatcaChainError("Document type is missing.")
    document_type = type_node.text.strip()
    subtype = type_node.get("name", "")
    if document_type not in {"388", "381", "383"}:
        raise ZatcaChainError("Unsupported document type.")
    if subtype not in {"0100000", "0200000"}:
        raise ZatcaChainError("Unsupported document subtype.")
    actual_icv = _reference(root, "ICV").findtext("{*}UUID")
    if actual_icv != str(icv):
        raise ZatcaChainError("ICV mismatch.")
    actual_pih = _reference(root, "PIH").findtext(
        "{*}Attachment/{*}EmbeddedDocumentBinaryObject"
    )
    if actual_pih != previous_hash:
        raise ZatcaChainError("PIH mismatch.")
    if document_type in {"381", "383"}:
        if original_document is None:
            raise ZatcaChainError(
                "Archived original invoice is required."
            )
        if original_document.document_type != "388":
            raise ZatcaChainError("Invalid original document type.")
        billing_id = root.findtext(
            "{*}BillingReference/"
            "{*}InvoiceDocumentReference/{*}ID"
        )
        if billing_id != original_document.document_number:
            raise ZatcaChainError("Original invoice reference mismatch.")
        if subtype != original_document.subtype:
            raise ZatcaChainError("Original invoice subtype mismatch.")
    if document_type == "388" and original_document is not None:
        raise ZatcaChainError("Invoice cannot reference an original document.")
    qr_nodes = root.xpath(
        "./*[local-name()='AdditionalDocumentReference']"
        "[*[local-name()='ID']='QR']"
    )
    if subtype == "0200000":
        if not verify_invoice_signature(xml):
            raise ZatcaChainError("Invalid simplified document signature.")
        qr = _reference(root, "QR").findtext(
            "{*}Attachment/{*}EmbeddedDocumentBinaryObject"
        )
        if not qr or qr != generate_phase2_qr_from_signed_xml(xml):
            raise ZatcaChainError("Invalid simplified document QR.")
    else:
        if qr_nodes:
            raise ZatcaChainError("Pre-clearance standard document contains QR.")
        if root.xpath(
            ".//*[local-name()='Signature' and "
            "namespace-uri()='http://www.w3.org/2000/09/xmldsig#']"
        ):
            raise ZatcaChainError("Unexpected standard document signature.")
    return {
        "document_number": number,
        "document_uuid": document_uuid,
        "document_type": document_type,
        "subtype": subtype,
    }
@transaction.atomic
def prepare_document(
    *,
    environment_settings_id,
    source,
    build_xml,
    original_document_id=None,
):
    env = (
        ZatcaEnvironmentSettings.objects
        .select_for_update()
        .get(pk=environment_settings_id)
    )
    if not env.is_enabled or env.status != "active":
        raise ZatcaChainError("ZATCA environment is not active.")
    chain = (
        ZatcaDeviceChain.objects
        .select_for_update()
        .get(environment_settings=env)
    )
    if chain.device_uuid != (env.device_uuid or "").strip():
        raise ZatcaChainError("Device identity mismatch.")
    if source.pk is None:
        raise ZatcaChainError("Source document must be saved.")
    locked_source = (
        source.__class__._default_manager
        .select_for_update()
        .get(pk=source.pk)
    )
    if getattr(locked_source, "company_id", None) != env.company_id:
        raise ZatcaChainError("Source company mismatch.")
    source_model = locked_source._meta.label_lower
    original_document = None
    if original_document_id is not None:
        original_document = ZatcaDocument.objects.filter(
            pk=original_document_id,
            chain=chain,
        ).first()
        if original_document is None:
            raise ZatcaChainError("Original document not found in this chain.")
    is_return = source_model == "sales.returninvoice"
    if is_return:
        if original_document is None:
            raise ZatcaChainError("Archived original invoice is required.")
        sales_original = locked_source.original_invoice
        pos_original = locked_source.pos_invoice
        if bool(sales_original) == bool(pos_original):
            raise ZatcaChainError("Invalid return source invoice.")
        actual_original = sales_original or pos_original
        if actual_original.company_id != env.company_id:
            raise ZatcaChainError("Original invoice company mismatch.")
        if (
            original_document.source_model != actual_original._meta.label_lower
            or original_document.source_pk != actual_original.pk
            or original_document.document_type != "388"
        ):
            raise ZatcaChainError("Return source invoice mismatch.")
    else:
        if not (
            _is_sales_invoice(locked_source)
            or _is_pos_invoice(locked_source)
        ):
            raise ZatcaChainError("Unsupported source model.")
        if original_document is not None:
            raise ZatcaChainError("Invoice cannot have original document.")
    existing = ZatcaDocument.objects.filter(
        chain=chain,
        source_model=source_model,
        source_pk=locked_source.pk,
        source_revision=1,
    ).first()
    if existing is not None:
        expected_original_id = (
            original_document.pk if original_document else None
        )
        if existing.original_document_id != expected_original_id:
            raise ZatcaChainError("Archived original document mismatch.")
        archived_xml = bytes(existing.xml_payload)
        if calculate_invoice_hash(archived_xml) != existing.invoice_hash:
            raise ZatcaChainError("Archived XML integrity mismatch.")
        _inspect_xml(
            archived_xml,
            existing.icv,
            existing.previous_invoice_hash,
            original_document,
        )
        return existing
    head = chain.documents.order_by("-icv").first()
    if chain.last_icv == 0:
        if head is not None or chain.last_invoice_hash:
            raise ZatcaChainError("Invalid initial chain state.")
        previous_hash = get_first_invoice_hash()
    else:
        if (
            head is None
            or head.icv != chain.last_icv
            or head.invoice_hash != chain.last_invoice_hash
        ):
            raise ZatcaChainError("Chain integrity mismatch.")
        if calculate_invoice_hash(bytes(head.xml_payload)) != head.invoice_hash:
            raise ZatcaChainError("Chain head XML integrity mismatch.")
        previous_hash = chain.last_invoice_hash
    icv = chain.last_icv + 1
    xml = build_xml(
        locked_source,
        icv,
        previous_hash,
        original_document,
    )
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    if not isinstance(xml, bytes):
        raise ZatcaChainError("XML builder must return bytes.")
    metadata = _inspect_xml(
        xml,
        icv,
        previous_hash,
        original_document,
    )
    expected_type = "381" if is_return else "388"
    if metadata["document_type"] != expected_type:
        raise ZatcaChainError("Source and XML document type mismatch.")
    invoice_hash = calculate_invoice_hash(xml)
    if len(base64.b64decode(invoice_hash, validate=True)) != 32:
        raise ZatcaChainError("Invalid document hash.")
    document = ZatcaDocument.objects.create(
        chain=chain,
        source_model=source_model,
        source_pk=locked_source.pk,
        source_revision=1,
        original_document=original_document,
        icv=icv,
        previous_invoice_hash=previous_hash,
        invoice_hash=invoice_hash,
        xml_payload=xml,
        **metadata,
    )
    updated = ZatcaDeviceChain.objects.filter(
        pk=chain.pk,
        last_icv=chain.last_icv,
        last_invoice_hash=chain.last_invoice_hash,
    ).update(
        last_icv=icv,
        last_invoice_hash=invoice_hash,
        updated_at=timezone.now(),
    )
    if updated != 1:
        raise ZatcaChainError("Concurrent chain update detected.")
    return document
