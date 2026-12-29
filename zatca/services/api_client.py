
import base64

import requests
from uuid import UUID
from lxml import etree
from zatca.services.hash_service import calculate_invoice_hash


class ZatcaAPI:

    def __init__(self, environment="sandbox"):

        self.environment = environment

        environments = {
            "sandbox": (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/developer-portal"
            ),
            "simulation": (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/simulation"
            ),
            "production": (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/core"
            ),
        }

        if environment not in environments:
            raise ValueError(
                "بيئة ZATCA غير صحيحة."
            )

        self.base_url = environments[environment]

    # =====================================================
    # الطلب العام
    # =====================================================

    def request(
        self,
        method,
        endpoint,
        headers=None,
        data=None,
        auth=None,
    ):

        headers = dict(headers or {})

        url = (
            self.base_url.rstrip("/")
            + "/"
            + endpoint.lstrip("/")
        )

        response = requests.request(
            method=method,
            url=url,
            headers=headers,
            json=data,
            auth=auth,
            timeout=30,
            allow_redirects=False,
        )

        try:
            response_data = response.json()
        except ValueError:
            response_data = None

        safe_response_headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() in [
                "content-type",
                "request-id",
                "correlation-id",
                "x-correlation-id",
                "x-request-id",
            ]
        }

        return {
            "status_code": response.status_code,
            "response": response_data,
            "response_headers": safe_response_headers,
        }

    # =====================================================
    # Compliance CSID
    # POST /compliance
    # =====================================================

    def request_compliance_csid(
        self,
        csr,
        otp,
    ):

        if not csr:
            raise ValueError(
                "ملف CSR غير موجود."
            )

        if not otp:
            raise ValueError(
                "رمز OTP غير موجود."
            )

        csr = str(csr).strip()

        csr_base64 = base64.b64encode(
            csr.encode("utf-8")
        ).decode("utf-8")

        headers = {
            "Accept": "application/json",
            "Accept-Version": "V2",
            "OTP": str(otp).strip(),
            "Content-Type": "application/json",
        }

        data = {
            "csr": csr_base64,
        }

        return self.request(
            method="POST",
            endpoint="/compliance",
            headers=headers,
            data=data,
        )

    # =====================================================
    # Production CSID
    # POST /production/csids
    # =====================================================

    def request_production_csid(
        self,
        *,
        compliance_csid,
        compliance_secret,
        compliance_request_id,
    ):
        if not compliance_request_id:
            raise ValueError("Compliance request ID is required.")
        return self.request(
            method="POST",
            endpoint="/production/csids",
            headers=self._json_headers(),
            auth=self._basic_auth(
                compliance_csid,
                compliance_secret,
            ),
            data={
                "compliance_request_id": str(
                    compliance_request_id
                ).strip()
            },
        )
    @staticmethod
    def _json_headers():
        return {
            "Accept": "application/json",
            "Accept-Version": "V2",
            "Accept-Language": "ar",
            "Content-Type": "application/json",
        }
    @staticmethod
    def _basic_auth(token, secret):
        token = str(token or "").strip()
        secret = str(secret or "").strip()
        if not token or not secret:
            raise ValueError("ZATCA credentials are required.")
        if ":" in token or any(
            c in token + secret for c in ("\\r", "\\n")
        ):
            raise ValueError("Invalid ZATCA credentials.")
        return token, secret
    @staticmethod
    def _invoice_data(
        invoice_hash,
        invoice_uuid,
        invoice_xml,
    ):
        if isinstance(invoice_xml, str):
            invoice_xml = invoice_xml.encode("utf-8")
        if not isinstance(invoice_xml, bytes) or not invoice_xml:
            raise ValueError("Invoice XML bytes are required.")
        identifier = str(UUID(str(invoice_uuid)))
        root = etree.fromstring(
            invoice_xml,
            parser=etree.XMLParser(
                resolve_entities=False,
                no_network=True,
            ),
        )
        xml_uuid = root.findtext(
            "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}UUID"
        )
        if xml_uuid != identifier:
            raise ValueError("Invoice UUID mismatch.")
        if calculate_invoice_hash(invoice_xml) != invoice_hash:
            raise ValueError("Invoice hash mismatch.")
        return {
            "invoiceHash": invoice_hash,
            "uuid": identifier,
            "invoice": base64.b64encode(
                invoice_xml
            ).decode("ascii"),
        }
    def check_compliance_invoice(
        self,
        *,
        compliance_csid,
        compliance_secret,
        invoice_hash,
        invoice_uuid,
        invoice_xml,
    ):
        return self.request(
            method="POST",
            endpoint="/compliance/invoices",
            headers=self._json_headers(),
            auth=self._basic_auth(
                compliance_csid,
                compliance_secret,
            ),
            data=self._invoice_data(
                invoice_hash,
                invoice_uuid,
                invoice_xml,
            ),
        )
    def clear_invoice(
        self,
        *,
        production_csid,
        production_secret,
        invoice_hash,
        invoice_uuid,
        invoice_xml,
    ):
        headers = self._json_headers()
        headers["Clearance-Status"] = "1"
        return self.request(
            method="POST",
            endpoint="/invoices/clearance/single",
            headers=headers,
            auth=self._basic_auth(
                production_csid,
                production_secret,
            ),
            data=self._invoice_data(
                invoice_hash,
                invoice_uuid,
                invoice_xml,
            ),
        )
    def report_invoice(
        self,
        *,
        production_csid,
        production_secret,
        invoice_hash,
        invoice_uuid,
        invoice_xml,
    ):
        headers = self._json_headers()
        headers["Clearance-Status"] = "0"
        return self.request(
            method="POST",
            endpoint="/invoices/reporting/single",
            headers=headers,
            auth=self._basic_auth(
                production_csid,
                production_secret,
            ),
            data=self._invoice_data(
                invoice_hash,
                invoice_uuid,
                invoice_xml,
            ),
        )
