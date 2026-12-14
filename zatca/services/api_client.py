
import base64

import requests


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
        current_csid,
        csr,
    ):

        if not current_csid:
            raise ValueError(
                "Compliance CSID غير موجود."
            )

        if not csr:
            raise ValueError(
                "ملف CSR غير موجود."
            )

        csr = str(csr).strip()

        csr_base64 = base64.b64encode(
            csr.encode("utf-8")
        ).decode("utf-8")

        headers = {
            "Accept": "application/json",
            "Accept-Version": "V2",
            "currentCSID": str(
                current_csid
            ).strip(),
            "Content-Type": "application/json",
        }

        data = {
            "csr": csr_base64,
        }

        return self.request(
            method="POST",
            endpoint="/production/csids",
            headers=headers,
            data=data,
        )
