"""
ZATCA XML Invoice Generator
===========================

Generates ZATCA-compatible UBL 2.1 XML for:

- SalesInvoice
- POS Invoice
- B2B Tax Invoice
- B2C Simplified Tax Invoice

Important:
This module generates the invoice XML structure and business data.

Cryptographic operations are intentionally kept outside this file:
- Previous Invoice Hash calculation
- Cryptographic Stamp / XAdES signature
- QR generation
- API submission

Those operations belong to the dedicated ZATCA services.
"""

from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime
from uuid import uuid4
import re
import xml.etree.ElementTree as ET

from django.utils import timezone


# =========================================================
# NAMESPACES
# =========================================================

UBL_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
CAC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
CBC_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
EXT_NS = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

ET.register_namespace("", UBL_NS)
ET.register_namespace("cac", CAC_NS)
ET.register_namespace("cbc", CBC_NS)
ET.register_namespace("ext", EXT_NS)
ET.register_namespace("xsi", XSI_NS)


# =========================================================
# CONSTANTS
# =========================================================

CURRENCY = "SAR"
COUNTRY = "SA"

INVOICE_TYPE_CODE = "388"

TAX_INVOICE_SUBTYPE = "0100000"
SIMPLIFIED_INVOICE_SUBTYPE = "0200000"

PROFILE_ID = "reporting:1.0"

VAT_SCHEME = "VAT"

STANDARD_TAX_CATEGORY = "S"
STANDARD_VAT_RATE = Decimal("15.00")

# ZATCA first invoice previous hash:
# Base64 encoded SHA256("0")
FIRST_INVOICE_PREVIOUS_HASH = (
    "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzlj"
    "MmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="
)


# =========================================================
# XML HELPERS
# =========================================================

def _tag(namespace, name):
    return f"{{{namespace}}}{name}"


def _ubl(name):
    return _tag(UBL_NS, name)


def _cac(name):
    return _tag(CAC_NS, name)


def _cbc(name):
    return _tag(CBC_NS, name)


def _ext(name):
    return _tag(EXT_NS, name)


def _add(parent, namespace, name, value=None, attrib=None):
    element = ET.SubElement(
        parent,
        _tag(namespace, name),
        attrib or {},
    )

    if value is not None:
        element.text = str(value)

    return element


def _add_cbc(parent, name, value=None, attrib=None):
    return _add(parent, CBC_NS, name, value, attrib)


def _add_cac(parent, name):
    return _add(parent, CAC_NS, name)


def _decimal(value):
    if value is None:
        return Decimal("0")

    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")


def _money(value):
    value = _decimal(value).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    return f"{value:.2f}"


def _qty(value):
    value = _decimal(value).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    return f"{value:.2f}"


def _rate(value):
    value = _decimal(value).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )
    return f"{value:.2f}"


def _clean(value):
    if value is None:
        return ""

    return str(value).strip()


def _digits_only(value):
    return re.sub(r"\D", "", _clean(value))


def _alphanumeric(value):
    return re.sub(r"[^A-Za-z0-9]", "", _clean(value))


def _valid_vat(value):
    value = _digits_only(value)

    return (
        len(value) == 15
        and value.startswith("3")
        and value.endswith("3")
    )


# =========================================================
# MODEL DETECTION
# =========================================================

def _is_pos_invoice(invoice):
    return invoice.__class__.__name__ == "Invoice"


def _is_sales_invoice(invoice):
    return invoice.__class__.__name__ == "SalesInvoice"


def _validate_invoice_model(invoice):
    if not (_is_pos_invoice(invoice) or _is_sales_invoice(invoice)):
        raise ValueError(
            "Unsupported invoice model. "
            "Expected SalesInvoice or POS Invoice."
        )


# =========================================================
# COMPANY
# =========================================================

def _get_company(invoice):
    company = getattr(invoice, "company", None)

    if company is None:
        raise ValueError(
            "Invoice company is missing. "
            "ZATCA XML cannot be generated without a company."
        )

    return company


def _get_company_vat(company):
    vat = _clean(getattr(company, "vat_no", ""))

    if not vat:
        raise ValueError(
            "Company VAT number is missing. "
            "ZATCA XML cannot be generated without Company.vat_no."
        )

    vat = _digits_only(vat)

    if not _valid_vat(vat):
        raise ValueError(
            "Company VAT number must contain exactly 15 digits "
            "and start/end with 3."
        )

    return vat


def _get_company_name(company):
    name = _clean(getattr(company, "name", ""))

    if not name:
        raise ValueError(
            "Company name is missing."
        )

    return name


def _get_company_commercial_record(company):
    value = _clean(
        getattr(company, "commercial_record", "")
    )

    value = _alphanumeric(value)

    return value


def _get_company_address(company):
    return {
        "street": _clean(
            getattr(company, "street", "")
        ),
        "building": _clean(
            getattr(company, "building_no", "")
        ),
        "postal": _clean(
            getattr(company, "postal_code", "")
        ),
        "city": _clean(
            getattr(company, "city", "")
        ),
        "district": _clean(
            getattr(company, "district", "")
        ),
        "additional": _clean(
            getattr(company, "additional_no", "")
        ),
        "country": COUNTRY,
    }


# =========================================================
# CUSTOMER
# =========================================================

def _get_customer(invoice):
    customer = getattr(invoice, "customer", None)

    if customer is None and _is_pos_invoice(invoice):
        return None

    if customer is None:
        raise ValueError(
            "Customer is missing. "
            "ZATCA XML requires a customer."
        )

    return customer


def _get_customer_type(customer):
    if customer is None:
        return "B2C"
    customer_type = _clean(
        getattr(customer, "customer_type", "")
    ).lower()

    if customer_type == "business":
        return "B2B"

    if customer_type == "individual":
        return "B2C"

    raise ValueError(
        "Customer type must be 'business' or 'individual'. "
        "business = B2B, individual = B2C."
    )


def _get_customer_name(customer):
    name = _clean(
        getattr(customer, "name", "")
    )

    if not name:
        first = _clean(
            getattr(customer, "first_name", "")
        )
        last = _clean(
            getattr(customer, "last_name", "")
        )

        name = " ".join(
            part
            for part in [first, last]
            if part
        ).strip()

    if not name:
        name = _clean(
            getattr(customer, "commercial_name", "")
        )

    if not name:
        raise ValueError(
            "Customer name is missing."
        )

    return name


def _get_customer_vat(customer):
    """
    Customer tax_number is treated as VAT number only when
    it is a valid Saudi 15-digit VAT number.
    """
    value = _clean(
        getattr(customer, "tax_number", "")
    )

    value = _digits_only(value)

    if _valid_vat(value):
        return value

    return ""


def _get_customer_other_id(customer):
    """
    Used when buyer is not VAT registered.

    Priority:
    1. CR number
    2. Tax number as TIN/other ID
    """

    cr_number = _clean(
        getattr(customer, "cr_number", "")
    )

    cr_number = _alphanumeric(cr_number)

    if cr_number:
        return cr_number, "CRN"

    tax_number = _clean(
        getattr(customer, "tax_number", "")
    )

    tax_number = _alphanumeric(tax_number)

    if tax_number:
        return tax_number, "TIN"

    return "", ""


def _get_customer_address(customer):
    return {
        "street": _clean(
            getattr(customer, "street1", "")
        )
        or _clean(
            getattr(customer, "address", "")
        ),
        "building": _clean(
            getattr(customer, "building_no", "")
        ),
        "postal": _clean(
            getattr(customer, "postal_code", "")
        ),
        "city": _clean(
            getattr(customer, "city", "")
        ),
        "district": _clean(
            getattr(customer, "district", "")
        ),
        "additional": _clean(
            getattr(customer, "additional_no", "")
        ),
        "country": (
            _clean(
                getattr(customer, "country", "")
            )
            or COUNTRY
        ),
    }

# =========================================================
# DATE / TIME
# =========================================================

def _get_issue_datetime(invoice):
    value = getattr(
        invoice,
        "created_at",
        None,
    )

    if value is None:
        value = getattr(
            invoice,
            "date_invoice",
            None,
        )

    if value is None:
        value = timezone.now()

    if isinstance(value, datetime):
        if timezone.is_naive(value):
            value = timezone.make_aware(
                value,
                timezone.get_current_timezone(),
            )

        return value

    return datetime.combine(
        value,
        datetime.min.time(),
    )


# =========================================================
# INVOICE NUMBER
# =========================================================

def _get_invoice_number(invoice):
    invoice_number = getattr(
        invoice,
        "invoice_no",
        None,
    )

    if invoice_number is None:
        raise ValueError(
            "Invoice number is missing."
        )

    return str(invoice_number)


# =========================================================
# UUID
# =========================================================

def _get_invoice_uuid(invoice):
    """
    Returns a UUID for the invoice.

    If the invoice model later receives a dedicated UUID field,
    this function can be changed to use that stored UUID.

    For now, the UUID is generated from the database invoice ID
    and invoice number so the same invoice gets the same UUID.
    """

    invoice_id = getattr(
        invoice,
        "pk",
        None,
    )

    if invoice_id is None:
        return str(uuid4())

    company = getattr(
        invoice,
        "company",
        None,
    )

    company_id = getattr(
        company,
        "pk",
        "0",
    )

    raw = (
        f"company:{company_id}|"
        f"model:{invoice.__class__.__name__}|"
        f"id:{invoice_id}|"
        f"invoice:{_get_invoice_number(invoice)}"
    )

    import uuid

    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            raw,
        )
    )


# =========================================================
# INVOICE TYPE
# =========================================================

def _get_invoice_type(customer):
    customer_type = _get_customer_type(customer)

    if customer_type == "B2B":
        return {
            "code": INVOICE_TYPE_CODE,
            "subtype": TAX_INVOICE_SUBTYPE,
            "simplified": False,
        }

    return {
        "code": INVOICE_TYPE_CODE,
        "subtype": SIMPLIFIED_INVOICE_SUBTYPE,
        "simplified": True,
    }


# =========================================================
# INVOICE LINES
# =========================================================

def _get_sales_lines(invoice):
    lines = []

    items = invoice.items.select_related(
        "product"
    ).all()

    for item in items:

        quantity = _decimal(
            getattr(item, "qty", 0)
        )

        price = _decimal(
            getattr(item, "price", 0)
        )

        discount = _decimal(
            getattr(item, "discount", 0)
        )

        tax_rate = _decimal(
            getattr(item, "tax", 0)
        )

        if quantity < 0:
            raise ValueError(
                "Invoice quantity cannot be negative."
            )

        if price < 0:
            raise ValueError(
                "Invoice price cannot be negative."
            )

        if discount < 0:
            discount = Decimal("0")

        subtotal = (
            quantity * price
        )

        if discount > subtotal:
            discount = subtotal

        after_discount = (
            subtotal - discount
        )

        tax_amount = (
            after_discount
            * tax_rate
            / Decimal("100")
        )

        total = (
            after_discount
            + tax_amount
        )

        product = getattr(
            item,
            "product",
            None,
        )

        description = _clean(
            getattr(item, "description", "")
        )

        if not description and product:
            description = (
                _clean(
                    getattr(product, "name", "")
                )
                or _clean(
                    getattr(product, "name_ar", "")
                )
                or _clean(
                    getattr(product, "name_en", "")
                )
            )

        if not description:
            description = "Item"

        lines.append(
            {
                "quantity": quantity,
                "price": price,
                "discount": discount,
                "tax_rate": tax_rate,
                "tax_category": _clean(
                    getattr(item, "tax_category", "")
                ),
                "tax_exemption_reason_code": _clean(
                    getattr(item, "tax_exemption_reason_code", "")
                ),
                "subtotal": subtotal,
                "net": after_discount,
                "tax": tax_amount,
                "total": total,
                "description": description,
                "unit": "PCE",
            }
        )

    return lines


def _get_pos_lines(invoice):
    lines = []

    items = invoice.items.select_related(
        "product"
    ).all()

    for item in items:

        quantity = _decimal(
            getattr(item, "quantity", 0)
        )

        price = _decimal(
            getattr(item, "price", 0)
        )

        discount = _decimal(
            getattr(item, "discount", 0)
        )

        discount_type = _clean(
            getattr(item, "discount_type", "")
        ).lower()

        tax_rate = _decimal(
            getattr(item, "tax", 0)
        )

        if quantity < 0:
            raise ValueError(
                "Invoice quantity cannot be negative."
            )

        if price < 0:
            raise ValueError(
                "Invoice price cannot be negative."
            )

        if discount < 0:
            discount = Decimal("0")

        subtotal = (
            quantity * price
        )

        if discount_type == "percent":
            discount_amount = (
                subtotal
                * discount
                / Decimal("100")
            )
        else:
            discount_amount = (
                discount
            )

        if discount_amount > subtotal:
            discount_amount = subtotal

        after_discount = (
            subtotal - discount_amount
        )

        tax_amount = (
            after_discount
            * tax_rate
            / Decimal("100")
        )

        total = (
            after_discount
            + tax_amount
        )

        product = getattr(
            item,
            "product",
            None,
        )

        description = ""

        if product:
            description = (
                _clean(
                    getattr(product, "name", "")
                )
                or _clean(
                    getattr(product, "name_ar", "")
                )
                or _clean(
                    getattr(product, "name_en", "")
                )
            )

        if not description:
            description = "Item"

        lines.append(
            {
                "quantity": quantity,
                "price": price,
                "discount": discount_amount,
                "tax_rate": tax_rate,
                "tax_category": _clean(
                    getattr(item, "tax_category", "")
                ),
                "tax_exemption_reason_code": _clean(
                    getattr(item, "tax_exemption_reason_code", "")
                ),
                "subtotal": subtotal,
                "net": after_discount,
                "tax": tax_amount,
                "total": total,
                "description": description,
                "unit": "PCE",
            }
        )

    return lines


def _get_invoice_lines(invoice):
    if _is_sales_invoice(invoice):
        return _get_sales_lines(invoice)

    return _get_pos_lines(invoice)


# =========================================================
# TOTALS
# =========================================================

def _round_amount(value):
    return _decimal(value).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def _calculate_totals(lines):
    taxable_total = Decimal("0")
    discount_total = Decimal("0")
    tax_total = Decimal("0")

    tax_groups = {}

    for line in lines:

        net = _round_amount(line["net"])

        taxable_total += net
        discount_total += _round_amount(line["discount"])

        category = _get_tax_category(
            line["tax_rate"],
            line.get("tax_category", ""),
            line.get("tax_exemption_reason_code", ""),
        )

        rate = _decimal(category["rate"])

        key = (
            category["id"],
            rate,
        )

        if key not in tax_groups:
            tax_groups[key] = Decimal("0")

        tax_groups[key] += net

    for key, taxable in tax_groups.items():

        rate = key[1]

        tax_total += _round_amount(
            taxable * rate / Decimal("100")
        )

    invoice_total = taxable_total + tax_total

    return {
        "taxable_total": _round_amount(taxable_total),
        "discount_total": _round_amount(discount_total),
        "tax_total": _round_amount(tax_total),
        "invoice_total": _round_amount(invoice_total),
    }
def _validate_sales_invoice_totals(invoice, lines):

    if not _is_sales_invoice(invoice):
        return

    totals = _calculate_totals(lines)

    checks = {
        "total_before_tax": (
            totals["taxable_total"]
            + totals["discount_total"]
        ),
        "total_discount": totals["discount_total"],
        "total_after_discount": totals["taxable_total"],
        "tax_value": totals["tax_total"],
        "total_after_tax": totals["invoice_total"],
    }
    errors = []

    for field, xml_amount in checks.items():

        saved_amount = _round_amount(
            getattr(invoice, field)
        )

        if saved_amount != xml_amount:

            errors.append(
                f"{field}: "
                f"ERP={saved_amount}, "
                f"XML={xml_amount}"
            )

    if errors:
        raise ValueError(
            "ZATCA invoice totals mismatch: "
            + "; ".join(errors)
        )
def _validate_pos_invoice_totals(invoice, lines):

    if invoice._meta.label_lower != "pos.invoice":
        return

    if invoice.is_draft:
        raise ValueError(
            "ZATCA XML cannot be generated "
            "for a draft POS invoice."
        )

    totals = _calculate_totals(lines)

    saved_total = _round_amount(
        invoice.total
    )

    xml_total = totals["invoice_total"]

    if saved_total != xml_total:

        raise ValueError(
            "ZATCA POS invoice totals mismatch: "
            f"ERP={saved_total}, "
            f"XML={xml_total}"
        )
def _normalize_country_code(value):

    country = _clean(value).strip().upper()

    if not country:
        return COUNTRY

    country_aliases = {
        "SAUDI ARABIA": "SA",
        "KINGDOM OF SAUDI ARABIA": "SA",
        "KSA": "SA",
        "السعودية": "SA",
        "المملكة العربية السعودية": "SA",
        "UNITED ARAB EMIRATES": "AE",
        "الإمارات": "AE",
        "الإمارات العربية المتحدة": "AE",
        "KUWAIT": "KW",
        "الكويت": "KW",
        "BAHRAIN": "BH",
        "البحرين": "BH",
        "QATAR": "QA",
        "قطر": "QA",
        "OMAN": "OM",
        "عمان": "OM",
        "سلطنة عمان": "OM",
        "EGYPT": "EG",
        "مصر": "EG",
        "SUDAN": "SD",
        "السودان": "SD",
        "UNITED KINGDOM": "GB",
        "UNITED STATES": "US",
    }

    if country in country_aliases:
        return country_aliases[country]

    import re

    match = re.fullmatch(
        r".+\(([A-Z]{2})\)",
        country,
    )

    if match:
        return match.group(1)

    if re.fullmatch(r"[A-Z]{2}", country):
        return country

    raise ValueError(
        "Invalid country code: " + country
    )
# =========================================================
# ADDRESS
# =========================================================

def _add_address(
    parent,
    address,
    require_saudi_fields=False,
):
    postal_address = _add_cac(
        parent,
        "PostalAddress",
    )

    street = _clean(
        address.get("street")
    )

    building = _clean(
        address.get("building")
    )

    postal = _clean(
        address.get("postal")
    )

    city = _clean(
        address.get("city")
    )

    district = _clean(
        address.get("district")
    )

    additional = _clean(
        address.get("additional")
    )

    country = _normalize_country_code(
        address.get("country")
    )
    if street:
        _add_cbc(
            postal_address,
            "StreetName",
            street,
        )

    if building:
        _add_cbc(
            postal_address,
            "BuildingNumber",
            building,
        )

    if additional:
        _add_cbc(
            postal_address,
            "PlotIdentification",
            additional,
        )

    if district:
        _add_cbc(
            postal_address,
            "CitySubdivisionName",
            district,
        )

    if city:
        _add_cbc(
            postal_address,
            "CityName",
            city,
        )
    if postal:
        _add_cbc(
            postal_address,
            "PostalZone",
            postal,
        )

    country_node = _add_cac(
        postal_address,
        "Country",
    )

    _add_cbc(
        country_node,
        "IdentificationCode",
        country,
    )
    if require_saudi_fields:
        missing = []

        if not street:
            missing.append("street")

        if not building:
            missing.append("building_no")

        if not postal:
            missing.append("postal_code")

        if not city:
            missing.append("city")

        if not district:
            missing.append("district")

        if missing:
            raise ValueError(
                "Saudi address is incomplete. "
                "Missing: "
                + ", ".join(missing)
            )

        if (
            not building.isdigit()
            or len(building) != 4
        ):
            raise ValueError(
                "Saudi address building number "
                "must contain exactly 4 digits."
            )

        if additional:
            if (
                not additional.isdigit()
                or len(additional) != 4
            ):
                raise ValueError(
                    "Saudi address additional number "
                    "must contain exactly 4 digits."
                )


# =========================================================
# SUPPLIER
# =========================================================

def _add_supplier_party(
    root,
    company,
):
    supplier = _add_cac(
        root,
        "AccountingSupplierParty",
    )

    party = _add_cac(
        supplier,
        "Party",
    )

    vat = _get_company_vat(
        company
    )

    commercial_record = (
        _get_company_commercial_record(
            company
        )
    )

    if not commercial_record:
        raise ValueError(
            "Company commercial record is required "
            "for ZATCA seller identification."
        )

    # Seller identification.
    # CRN must contain the commercial registration number,
    # not the VAT number.
    identification = _add_cac(
        party,
        "PartyIdentification",
    )

    _add_cbc(
        identification,
        "ID",
        commercial_record,
        {
            "schemeID": "CRN",
        },
    )

    party_name = _add_cac(
        party,
        "PartyName",
    )

    _add_cbc(
        party_name,
        "Name",
        _get_company_name(company),
    )

    _add_address(
        party,
        _get_company_address(company),
        require_saudi_fields=True,
    )

    tax_scheme = _add_cac(
        party,
        "PartyTaxScheme",
    )

    _add_cbc(
        tax_scheme,
        "CompanyID",
        vat,
    )

    tax_scheme_node = _add_cac(
        tax_scheme,
        "TaxScheme",
    )

    _add_cbc(
        tax_scheme_node,
        "ID",
        VAT_SCHEME,
    )

    legal_entity = _add_cac(
        party,
        "PartyLegalEntity",
    )

    _add_cbc(
        legal_entity,
        "RegistrationName",
        _get_company_name(company),
    )


# =========================================================
# CUSTOMER
# =========================================================

def _add_customer_party(
    root,
    customer,
):
    if customer is None:
        customer_party = _add_cac(
            root, "AccountingCustomerParty"
        )
        _add_cac(customer_party, "Party")
        return
    customer_type = _get_customer_type(
        customer
    )

    customer_party = _add_cac(
        root,
        "AccountingCustomerParty",
    )

    party = _add_cac(
        customer_party,
        "Party",
    )

    customer_vat = _get_customer_vat(
        customer
    )

    other_id, other_scheme = (
        _get_customer_other_id(
            customer
        )
    )

    # Buyer identification:
    #
    # If buyer is VAT registered, use VAT.
    # Otherwise, ZATCA requires another buyer identification
    # such as CRN/TIN/etc. where applicable.
    if customer_vat:
        identification = _add_cac(
            party,
            "PartyIdentification",
        )

        _add_cbc(
            identification,
            "ID",
            customer_vat,
            {
                "schemeID": "VAT",
            },
        )

    elif other_id:
        identification = _add_cac(
            party,
            "PartyIdentification",
        )

        _add_cbc(
            identification,
            "ID",
            other_id,
            {
                "schemeID": other_scheme,
            },
        )

    customer_address = _get_customer_address(
        customer
    )

    country_code = _normalize_country_code(
        customer_address.get("country")
    )

    customer_address["country"] = country_code

    require_saudi_address = (
        customer_type == "B2B"
        and country_code == "SA"
    )

    complete_address = all(
        _clean(customer_address.get(field))
        for field in (
            "street",
            "building",
            "postal",
            "city",
            "district",
        )
    )
    if customer_type == "B2B" or complete_address:
        _add_address(
            party,
            customer_address,
            require_saudi_fields=require_saudi_address,
        )
    if customer_vat:
        tax_scheme = _add_cac(
            party,
            "PartyTaxScheme",
        )

        _add_cbc(
            tax_scheme,
            "CompanyID",
            customer_vat,
        )

        tax_scheme_node = _add_cac(
            tax_scheme,
            "TaxScheme",
        )

        _add_cbc(
            tax_scheme_node,
            "ID",
            VAT_SCHEME,
        )

    legal_entity = _add_cac(
        party,
        "PartyLegalEntity",
    )

    _add_cbc(
        legal_entity,
        "RegistrationName",
        _get_customer_name(customer),
    )


# =========================================================
# PAYMENT
# =========================================================

def _add_payment_means(root):
    payment_means = _add_cac(
        root,
        "PaymentMeans",
    )

    # 30 = Credit transfer
    # This is kept as a neutral default at XML level.
    _add_cbc(
        payment_means,
        "PaymentMeansCode",
        "30",
    )


# =========================================================
# TAX CATEGORY
# =========================================================

def _get_tax_category(
    tax_rate,
    tax_category="",
    reason_code="",
):
    from zatca.tax_rules import validate_tax_classification
    tax_rate = _decimal(tax_rate)
    tax_category = _clean(tax_category).upper()
    reason_code = _clean(reason_code).upper()
    if not tax_category:
        if tax_rate == STANDARD_VAT_RATE:
            tax_category = "S"
        else:
            raise ValueError(
                "Explicit tax category is required."
            )
    data = validate_tax_classification(
        tax_category,
        reason_code,
        allow_empty=False,
    )
    expected_rate = _decimal(data["rate"])
    if tax_rate != expected_rate:
        raise ValueError(
            f"Tax category {tax_category}: "
            f"saved rate={tax_rate}, "
            f"expected rate={expected_rate}"
        )
    return {
        "id": data["category"],
        "rate": expected_rate,
        "reason_code": data.get("reason_code", ""),
        "reason_label": data.get("reason_label", ""),
    }
# =========================================================
# TAX TOTAL
# =========================================================

def _add_tax_total(
    root,
    lines,
):
    totals = _calculate_totals(lines)

    # VAT total in accounting currency
    accounting_tax_total = _add_cac(
        root,
        "TaxTotal",
    )

    _add_cbc(
        accounting_tax_total,
        "TaxAmount",
        _money(totals["tax_total"]),
        {"currencyID": CURRENCY},
    )

    # VAT total with tax category breakdown
    tax_total = _add_cac(
        root,
        "TaxTotal",
    )
    _add_cbc(
        tax_total,
        "TaxAmount",
        _money(
            totals["tax_total"]
        ),
        {
            "currencyID": CURRENCY,
        },
    )

    groups = {}

    for line in lines:

        category = _get_tax_category(
            line["tax_rate"],
            line.get("tax_category", ""),
            line.get("tax_exemption_reason_code", ""),
        )

        key = (
            category["id"],
            _decimal(category["rate"]),
        )
        if key not in groups:
            groups[key] = {
                "category": category,
                "taxable": Decimal("0"),
                "tax": Decimal("0"),
            }

        if (
            groups[key]["category"]["reason_code"]
            != category["reason_code"]
        ):
            raise ValueError(
                "Multiple exemption reasons in the same "
                "tax category require review."
            )
        groups[key]["taxable"] += _round_amount(line["net"])
        groups[key]["tax"] += line["tax"]

    for group in groups.values():

        group["tax"] = _round_amount(
            group["taxable"]
            * _decimal(group["category"]["rate"])
            / Decimal("100")
        )

        subtotal = _add_cac(
            tax_total,
            "TaxSubtotal",
        )

        _add_cbc(
            subtotal,
            "TaxableAmount",
            _money(
                group["taxable"]
            ),
            {
                "currencyID": CURRENCY,
            },
        )

        _add_cbc(
            subtotal,
            "TaxAmount",
            _money(
                group["tax"]
            ),
            {
                "currencyID": CURRENCY,
            },
        )

        category = _add_cac(
            subtotal,
            "TaxCategory",
        )

        _add_cbc(
            category,
            "ID",
            group["category"]["id"],
        )

        rate = _decimal(
            group["category"]["rate"]
        )

        if group["category"]["id"] != "O":
            _add_cbc(
                category,
                "Percent",
                _rate(rate),
            )

        reason_code = group["category"]["reason_code"]
        reason_label = group["category"]["reason_label"]
        if reason_code:
            _add_cbc(
                category,
                "TaxExemptionReasonCode",
                reason_code,
            )
        if reason_label:
            _add_cbc(
                category,
                "TaxExemptionReason",
                reason_label,
            )
        tax_scheme = _add_cac(
            category,
            "TaxScheme",
        )

        _add_cbc(
            tax_scheme,
            "ID",
            VAT_SCHEME,
        )


# =========================================================
# MONETARY TOTAL
# =========================================================

def _add_monetary_total(
    root,
    lines,
):
    totals = _calculate_totals(lines)

    monetary = _add_cac(
        root,
        "LegalMonetaryTotal",
    )

    _add_cbc(
        monetary,
        "LineExtensionAmount",
        _money(totals["taxable_total"]),
        {"currencyID": CURRENCY},
    )

    _add_cbc(
        monetary,
        "TaxExclusiveAmount",
        _money(totals["taxable_total"]),
        {"currencyID": CURRENCY},
    )

    _add_cbc(
        monetary,
        "TaxInclusiveAmount",
        _money(totals["invoice_total"]),
        {"currencyID": CURRENCY},
    )

    _add_cbc(
        monetary,
        "PayableAmount",
        _money(totals["invoice_total"]),
        {"currencyID": CURRENCY},
    )

# =========================================================
# INVOICE LINE
# =========================================================

def _add_invoice_line(
    root,
    index,
    line,
):
    invoice_line = _add_cac(
        root,
        "InvoiceLine",
    )

    _add_cbc(
        invoice_line,
        "ID",
        str(index),
    )

    _add_cbc(
        invoice_line,
        "InvoicedQuantity",
        _qty(
            line["quantity"]
        ),
        {
            "unitCode": line.get(
                "unit",
                "PCE",
            )
        },
    )

    _add_cbc(
        invoice_line,
        "LineExtensionAmount",
        _money(
            line["net"]
        ),
        {
            "currencyID": CURRENCY,
        },
    )

    # -----------------------------------------------------
    # LINE DISCOUNT
    # -----------------------------------------------------

    if line["discount"] > 0:

        allowance = _add_cac(
            invoice_line,
            "AllowanceCharge",
        )

        _add_cbc(
            allowance,
            "ChargeIndicator",
            "false",
        )

        _add_cbc(
            allowance,
            "AllowanceChargeReason",
            "Discount",
        )
        _add_cbc(
            allowance,
            "Amount",
            _money(
                line["discount"]
            ),
            {
                "currencyID": CURRENCY,
            },
        )

        _add_cbc(
            allowance,
            "BaseAmount",
            _money(
                line["subtotal"]
            ),
            {
                "currencyID": CURRENCY,
            },
        )
    # -----------------------------------------------------
    # LINE TAX TOTAL
    # -----------------------------------------------------

    line_net = _round_amount(line["net"])

    line_tax = _round_amount(
        line_net
        * _decimal(line["tax_rate"])
        / Decimal("100")
    )

    line_total = line_net + line_tax

    line_tax_total = _add_cac(
        invoice_line,
        "TaxTotal",
    )

    _add_cbc(
        line_tax_total,
        "TaxAmount",
        _money(line_tax),
        {"currencyID": CURRENCY},
    )

    _add_cbc(
        line_tax_total,
        "RoundingAmount",
        _money(line_total),
        {"currencyID": CURRENCY},
    )
    # -----------------------------------------------------
    # ITEM
    # -----------------------------------------------------

    item = _add_cac(
        invoice_line,
        "Item",
    )

    _add_cbc(
        item,
        "Description",
        line["description"],
    )

    _add_cbc(
        item,
        "Name",
        line["description"],
    )

    tax_category = _get_tax_category(
        line["tax_rate"],
        line.get("tax_category", ""),
        line.get("tax_exemption_reason_code", ""),
    )
    classified_tax = _add_cac(
        item,
        "ClassifiedTaxCategory",
    )

    _add_cbc(
        classified_tax,
        "ID",
        tax_category["id"],
    )

    if tax_category["id"] != "O":
        _add_cbc(
            classified_tax,
            "Percent",
            _rate(
                tax_category["rate"]
            ),
        )

    tax_scheme = _add_cac(
        classified_tax,
        "TaxScheme",
    )

    _add_cbc(
        tax_scheme,
        "ID",
        VAT_SCHEME,
    )

    # -----------------------------------------------------
    # PRICE
    # -----------------------------------------------------

    price = _add_cac(
        invoice_line,
        "Price",
    )

    _add_cbc(
        price,
        "PriceAmount",
        _money(
            line["price"]
        ),
        {
            "currencyID": CURRENCY,
        },
    )


# =========================================================
# DOCUMENT LEVEL DISCOUNT
# =========================================================

def _add_document_discount(
    root,
    discount_total,
    lines,
):
    """
    Document-level discount is NOT emitted here.

    Discounts in the ERP are represented at invoice-line level.
    Emitting the same discount again at document level would
    double-count the allowance and break the ZATCA totals.

    The line-level AllowanceCharge elements are generated by
    _add_invoice_line().
    """

    return None


# =========================================================
# ADDITIONAL DOCUMENT REFERENCES
# =========================================================

def _add_icv(
    root,
    invoice_counter,
):
    """
    KSA-16 invoice counter value.

    ZATCA requires this value to contain digits only.
    """

    value = _digits_only(
        invoice_counter
    )

    if not value:
        raise ValueError(
            "Invoice counter value is required."
        )

    reference = _add_cac(
        root,
        "AdditionalDocumentReference",
    )

    _add_cbc(
        reference,
        "ID",
        "ICV",
    )

    _add_cbc(
        reference,
        "UUID",
        value,
    )


def _add_previous_invoice_hash(
    root,
    previous_invoice_hash,
):
    """
    KSA-13 Previous Invoice Hash.

    The value must be Base64 encoded SHA-256.
    """

    value = _clean(
        previous_invoice_hash
    )

    if not value:
        value = FIRST_INVOICE_PREVIOUS_HASH

    attachment_reference = _add_cac(
        root,
        "AdditionalDocumentReference",
    )

    _add_cbc(
        attachment_reference,
        "ID",
        "PIH",
    )

    attachment = _add_cac(
        attachment_reference,
        "Attachment",
    )

    embedded = _add_cbc(
        attachment,
        "EmbeddedDocumentBinaryObject",
        value,
        {
            "mimeCode": "text/plain",
        },
    )

    return embedded


def _add_qr_placeholder(root):
    """
    QR is generated by qr_service.py after hashing/signing.

    The QR element is intentionally created empty here so the
    hash/signature service can replace it later.

    QR data itself must not be included when calculating the
    invoice hash according to ZATCA rules.
    """

    reference = _add_cac(
        root,
        "AdditionalDocumentReference",
    )

    _add_cbc(
        reference,
        "ID",
        "QR",
    )

    attachment = _add_cac(
        reference,
        "Attachment",
    )

    _add_cbc(
        attachment,
        "EmbeddedDocumentBinaryObject",
        "",
        {
            "mimeCode": "text/plain",
        },
    )


# =========================================================
# MAIN XML BUILDER
# =========================================================

def build_invoice_xml(
    invoice,
    invoice_counter=None,
    previous_invoice_hash=None,
):
    """
    Build the base ZATCA UBL 2.1 XML.

    Parameters
    ----------
    invoice:
        SalesInvoice or POS Invoice.

    invoice_counter:
        KSA-16 invoice counter.
        If not supplied, the current invoice number is used
        as a temporary fallback for local XML testing.

        IMPORTANT:
        Before real ZATCA production submission, this value
        must come from the system's tamper-resistant invoice
        counter.

    previous_invoice_hash:
        KSA-13 previous invoice hash.
        If omitted, the official ZATCA first-invoice hash
        value is used.

    Returns
    -------
    xml.etree.ElementTree.Element
    """

    _validate_invoice_model(
        invoice
    )

    company = _get_company(
        invoice
    )

    customer = _get_customer(
        invoice
    )

    customer_type = _get_customer_type(
        customer
    )

    invoice_type = _get_invoice_type(
        customer
    )

    lines = _get_invoice_lines(
        invoice
    )

    if not lines:
        raise ValueError(
            "Invoice must contain at least one line."
        )

    _validate_sales_invoice_totals(
        invoice,
        lines,
    )

    _validate_pos_invoice_totals(
        invoice,
        lines,
    )
    invoice_number = _get_invoice_number(
        invoice
    )
    if invoice_counter is None:
        invoice_counter = invoice_number

    issue_datetime = _get_issue_datetime(
        invoice
    )

    # =====================================================
    # ROOT
    # =====================================================

    root = ET.Element(
        _ubl("Invoice"),
        {
            _tag(
                XSI_NS,
                "schemaLocation",
            ):
                (
                    f"{UBL_NS} "
                    "urn:oasis:names:specification:ubl:"
                    "schema:xsd:Invoice-2"
                )
        },
    )

    # =====================================================
    # BASIC INFORMATION
    # =====================================================

    _add_cbc(
        root,
        "UBLVersionID",
        "2.1",
    )

    _add_cbc(
        root,
        "ProfileID",
        PROFILE_ID,
    )

    _add_cbc(
        root,
        "ID",
        invoice_number,
    )

    _add_cbc(
        root,
        "UUID",
        _get_invoice_uuid(invoice),
    )

    _add_cbc(
        root,
        "IssueDate",
        issue_datetime.strftime(
            "%Y-%m-%d"
        ),
    )

    _add_cbc(
        root,
        "IssueTime",
        issue_datetime.strftime(
            "%H:%M:%S"
        ),
    )

    _add_cbc(
        root,
        "InvoiceTypeCode",
        invoice_type["code"],
        {
            "name": invoice_type["subtype"],
        },
    )

    _add_cbc(
        root,
        "DocumentCurrencyCode",
        CURRENCY,
    )

    _add_cbc(
        root,
        "TaxCurrencyCode",
        CURRENCY,
    )


    # =====================================================
    # ICV / PIH / QR
    # =====================================================

    _add_icv(
        root,
        invoice_counter,
    )

    _add_previous_invoice_hash(
        root,
        previous_invoice_hash,
    )

    if invoice_type["simplified"]:
        _add_qr_placeholder(root)

    # =====================================================
    # SIGNATURE REFERENCE
    # =====================================================

    if invoice_type["simplified"]:

        signature = _add_cac(
            root,
            "Signature",
        )

        _add_cbc(
            signature,
            "ID",
            "urn:oasis:names:specification:ubl:signature:Invoice",
        )

        _add_cbc(
            signature,
            "SignatureMethod",
            "urn:oasis:names:specification:ubl:dsig:enveloped:xades",
        )
    # =====================================================
    # PARTIES
    # =====================================================

    _add_supplier_party(
        root,
        company,
    )

    _add_customer_party(
        root,
        customer,
    )
    # =====================================================
    # SUPPLY DATE
    # =====================================================

    # ZATCA requires supply date for tax invoices.
    if not invoice_type["simplified"]:

        delivery = _add_cac(
            root,
            "Delivery",
        )

        _add_cbc(
            delivery,
            "ActualDeliveryDate",
            issue_datetime.strftime(
                "%Y-%m-%d"
            ),
        )

    # =====================================================
    # PAYMENT
    # =====================================================

    _add_payment_means(
        root
    )

    # =====================================================
    # TAX
    # =====================================================

    _add_tax_total(
        root,
        lines,
    )

    # =====================================================
    # TOTALS
    # =====================================================

    _add_monetary_total(
        root,
        lines,
    )

    # =====================================================
    # LINES
    # =====================================================

    for index, line in enumerate(
        lines,
        start=1,
    ):
        _add_invoice_line(
            root,
            index,
            line,
        )

    return root


# =========================================================
# SERIALIZATION
# =========================================================

def serialize_xml(root):
    """
    Serialize XML without changing the business structure.
    """

    ET.indent(
        root,
        space="  ",
    )

    return ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
    )


# =========================================================
# PUBLIC API
# =========================================================

def generate_invoice_xml(
    invoice,
    invoice_counter=None,
    previous_invoice_hash=None,
):
    """
    Generate XML string for a SalesInvoice or POS Invoice.
    """

    root = build_invoice_xml(
        invoice,
        invoice_counter=invoice_counter,
        previous_invoice_hash=previous_invoice_hash,
    )

    return serialize_xml(
        root
    )


# =========================================================
# SAVE XML
# =========================================================

def save_invoice_xml(
    invoice,
    file_path,
    invoice_counter=None,
    previous_invoice_hash=None,
):
    """
    Generate and save invoice XML.
    """

    xml = generate_invoice_xml(
        invoice,
        invoice_counter=invoice_counter,
        previous_invoice_hash=previous_invoice_hash,
    )

    with open(
        file_path,
        "wb",
    ) as file:
        file.write(xml)

    return file_path
# ZATCA CREDIT NOTE SUPPORT
def _get_return_original_invoice(invoice):
    sales_invoice = getattr(invoice, "original_invoice", None)
    pos_invoice = getattr(invoice, "pos_invoice", None)
    if (sales_invoice is None) == (pos_invoice is None):
        raise ValueError(
            "Credit note must reference exactly one original invoice."
        )
    original = sales_invoice or pos_invoice
    _validate_invoice_model(original)
    if original.company_id != invoice.company_id:
        raise ValueError("Original invoice company mismatch.")
    if getattr(original, "is_draft", False):
        raise ValueError("Original invoice cannot be a draft.")
    return original
def _get_return_lines(invoice):
    from django.apps import apps
    original = _get_return_original_invoice(invoice)
    ReturnItem = apps.get_model(
        invoice._meta.app_label,
        "ReturnItem",
    )
    items = ReturnItem.objects.filter(
        return_invoice=invoice
    ).select_related("product")
    lines = []
    seen_products = set()
    for item in items:
        quantity = _decimal(item.qty_return)
        price = _decimal(item.price)
        discount = _decimal(item.discount)
        tax_rate = _decimal(item.tax)
        if quantity <= 0 or price < 0 or discount < 0:
            raise ValueError("Invalid credit note line amounts.")
        if item.product_id in seen_products:
            raise ValueError("Duplicate return product requires review.")
        seen_products.add(item.product_id)
        matches = list(
            original.items.filter(product_id=item.product_id)
        )
        if len(matches) != 1:
            raise ValueError(
                "Original invoice line could not be uniquely identified."
            )
        source = matches[0]
        source_qty = _decimal(
            source.quantity if _is_pos_invoice(original)
            else source.qty
        )
        if source_qty <= 0 or quantity > source_qty:
            raise ValueError("Returned quantity exceeds original quantity.")
        if price != _decimal(source.price):
            raise ValueError("Returned price differs from original price.")
        category = _get_tax_category(
            tax_rate,
            item.tax_category or "",
            item.tax_exemption_reason_code or "",
        )
        source_category = _get_tax_category(
            source.tax,
            source.tax_category or "",
            source.tax_exemption_reason_code or "",
        )
        if category != source_category:
            raise ValueError("Original tax classification mismatch.")
        original_discount = _decimal(source.discount)
        if _is_pos_invoice(original):
            if _clean(source.discount_type).lower() == "percent":
                original_discount = (
                    source_qty * price
                    * original_discount / Decimal("100")
                )
        expected_discount = _round_amount(
            original_discount * quantity / source_qty
        )
        if _round_amount(discount) != expected_discount:
            raise ValueError("Return discount allocation mismatch.")
        subtotal = quantity * price
        if discount > subtotal:
            raise ValueError("Return discount exceeds subtotal.")
        net = subtotal - discount
        tax = net * tax_rate / Decimal("100")
        lines.append({
            "quantity": quantity,
            "price": price,
            "discount": discount,
            "tax_rate": tax_rate,
            "tax_category": category["id"],
            "tax_exemption_reason_code": category["reason_code"],
            "subtotal": subtotal,
            "net": net,
            "tax": tax,
            "total": net + tax,
            "description": _clean(item.product.name),
            "unit": "PCE",
        })
    if not lines:
        raise ValueError("Credit note must contain at least one line.")
    return lines
def _validate_return_totals(invoice, lines):
    totals = _calculate_totals(lines)
    checks = {
        "total_before_tax": totals["taxable_total"],
        "tax_value": totals["tax_total"],
        "total_after_tax": totals["invoice_total"],
    }
    for field, calculated in checks.items():
        saved = _round_amount(getattr(invoice, field))
        if saved != calculated:
            raise ValueError(
                f"Credit note totals mismatch: {field}: "
                f"ERP={saved}, XML={calculated}"
            )
def build_credit_note_xml(
    invoice,
    *,
    original_invoice_xml,
    invoice_counter,
    previous_invoice_hash,
    payment_means_code,
    reason=None,
):
    from copy import deepcopy
    from uuid import uuid5, NAMESPACE_URL
    from zoneinfo import ZoneInfo
    original = _get_return_original_invoice(invoice)
    company = _get_company(invoice)
    if invoice.pk is None or not invoice.return_no:
        raise ValueError("Credit note must be saved first.")
    if not str(invoice_counter).isdigit() or int(invoice_counter) <= 0:
        raise ValueError("Valid invoice counter is required.")
    if not _clean(previous_invoice_hash):
        raise ValueError("Previous invoice hash is required.")
    reason = _clean(reason or invoice.description)
    if not reason:
        raise ValueError("Credit note reason is required.")
    payment_means_code = str(payment_means_code)
    if payment_means_code not in {"1", "10", "30", "42", "48"}:
        raise ValueError("Invalid payment means code.")
    if isinstance(original_invoice_xml, ET.Element):
        source = original_invoice_xml
    else:
        source = ET.fromstring(original_invoice_xml)
    if source.tag != _ubl("Invoice"):
        raise ValueError("Invalid original invoice XML.")
    original_number = source.findtext("{*}ID")
    original_uuid = source.findtext("{*}UUID")
    if original_number != _get_invoice_number(original):
        raise ValueError("Original invoice number mismatch.")
    if original_uuid != _get_invoice_uuid(original):
        raise ValueError("Original invoice UUID mismatch.")
    type_node = source.find("{*}InvoiceTypeCode")
    if type_node is None or type_node.text != "388":
        raise ValueError("Original tax invoice is required.")
    subtype = type_node.get("name")
    if subtype not in ("0100000", "0200000"):
        raise ValueError("Unsupported original invoice subtype.")
    if source.find("{*}AllowanceCharge") is not None:
        raise ValueError(
            "Document-level allowances require separate review."
        )
    supplier = source.find("{*}AccountingSupplierParty")
    if supplier is None:
        raise ValueError("Original supplier data is missing.")
    original_vat = supplier.findtext(
        "{*}Party/{*}PartyTaxScheme/{*}CompanyID"
    )
    if original_vat != _get_company_vat(company):
        raise ValueError("Original supplier VAT mismatch.")
    lines = _get_return_lines(invoice)
    _validate_return_totals(invoice, lines)
    number = f"CN-{invoice.return_no}"
    document_uuid = str(uuid5(
        NAMESPACE_URL,
        f"company:{company.pk}|credit-note:{invoice.pk}|{number}"
    ))
    issue_datetime = invoice.created_at
    if not issue_datetime or timezone.is_naive(issue_datetime):
        raise ValueError("Valid credit note issue datetime is required.")
    issue_datetime = issue_datetime.astimezone(
        ZoneInfo("Asia/Riyadh")
    )
    root = ET.Element(_ubl("Invoice"))
    _add_cbc(root, "UBLVersionID", "2.1")
    _add_cbc(root, "ProfileID", PROFILE_ID)
    _add_cbc(root, "ID", number)
    _add_cbc(root, "UUID", document_uuid)
    _add_cbc(
        root, "IssueDate",
        issue_datetime.strftime("%Y-%m-%d")
    )
    _add_cbc(
        root, "IssueTime",
        issue_datetime.strftime("%H:%M:%S")
    )
    _add_cbc(
        root,
        "InvoiceTypeCode",
        "381",
        {"name": subtype},
    )
    _add_cbc(root, "DocumentCurrencyCode", CURRENCY)
    _add_cbc(root, "TaxCurrencyCode", CURRENCY)
    billing = _add_cac(root, "BillingReference")
    reference = _add_cac(
        billing,
        "InvoiceDocumentReference"
    )
    _add_cbc(reference, "ID", original_number)
    _add_icv(root, invoice_counter)
    _add_previous_invoice_hash(root, previous_invoice_hash)
    if subtype == "0200000":
        _add_qr_placeholder(root)
        signature = _add_cac(root, "Signature")
        _add_cbc(
            signature,
            "ID",
            "urn:oasis:names:specification:ubl:signature:Invoice",
        )
        _add_cbc(
            signature,
            "SignatureMethod",
            "urn:oasis:names:specification:ubl:dsig:enveloped:xades",
        )
    _add_supplier_party(root, company)
    customer = source.find("{*}AccountingCustomerParty")
    if customer is not None:
        root.append(deepcopy(customer))
    elif subtype == "0200000":
        party = _add_cac(root, "AccountingCustomerParty")
        _add_cac(party, "Party")
    else:
        raise ValueError("Original customer data is missing.")
    payment = _add_cac(root, "PaymentMeans")
    _add_cbc(payment, "PaymentMeansCode", payment_means_code)
    _add_cbc(payment, "InstructionNote", reason)
    _add_tax_total(root, lines)
    _add_monetary_total(root, lines)
    for index, line in enumerate(lines, start=1):
        _add_invoice_line(root, index, line)
    return root
def generate_credit_note_xml(invoice, **kwargs):
    root = build_credit_note_xml(invoice, **kwargs)
    return serialize_xml(root)

