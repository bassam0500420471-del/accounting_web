import base64

import requests


class ZatcaAPI:

    def __init__(self, environment="sandbox"):

        self.environment = environment

        if environment == "sandbox":
            self.base_url = (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/developer-portal"
            )

        elif environment == "simulation":
            self.base_url = (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/simulation"
            )

        elif environment == "production":
            self.base_url = (
                "https://gw-fatoora.zatca.gov.sa/"
                "e-invoicing/core"
            )

        else:
            raise ValueError(
                "Unknown ZATCA environment"
            )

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

        if headers is None:
            headers = {}


        url = self.base_url + endpoint

        # ===== ZATCA REQUEST DEBUG =====
        print("\n========== ZATCA REQUEST DEBUG ==========")
        print("METHOD:", method)
        print("FULL URL:", url)

        safe_headers = {
            key: (
                "***REDACTED***"
                if key.lower() in [
                    "otp",
                    "authorization",
                    "password",
                    "secret",
                    "token",
                ]
                else value
            )
            for key, value in headers.items()
        }

        print("REQUEST HEADERS:", safe_headers)

        if isinstance(data, dict) and "csr" in data:
            csr_value = str(data["csr"])

            print("CSR LENGTH:", len(csr_value))
            print("CSR FIRST 50:", repr(csr_value[:50]))
            print("CSR LAST 20:", repr(csr_value[-20:]))
            print("CSR HAS NEWLINE:", "\n" in csr_value)
            print("CSR HAS LEADING SPACE:", csr_value.startswith(" "))
            print("CSR HAS TRAILING SPACE:", csr_value.endswith(" "))
            print("CSR HAS INTERNAL SPACES:", " " in csr_value.strip())

        print("========== END REQUEST DEBUG ==========\n")

        response = requests.request(
            method,
            url,
            headers=headers,
            json=data,
            timeout=30,
        )
        print("ZATCA HTTP STATUS:", response.status_code)
        print("ZATCA FINAL URL:", response.url)
        print("ZATCA REDIRECT COUNT:", len(response.history))
        print(
            "ZATCA REDIRECTS:",
            [
                (r.status_code, r.url)
                for r in response.history
            ]
        )
        raw_response = response.text

        try:
            response_data = response.json()
        except ValueError:
            response_data = raw_response

        return {
            "status_code": response.status_code,
            "response": response_data,
            "raw_response": raw_response,
            "response_headers": {
                key: value
                for key, value in response.headers.items()
                if key.lower() in [
                    "content-type",
                    "request-id",
                    "correlation-id",
                    "x-correlation-id",
                    "x-request-id",
                    "www-authenticate",
                ]
            },
        }

    # =====================================================
    # Compliance CSID
    #
    # POST /compliance
    # =====================================================

    def request_compliance_csid(
        self,
        csr,
        otp,
    ):

        if not csr:
            raise ValueError(
                "CSR غير موجود."
            )

        if not otp:
            raise ValueError(
                "OTP غير موجود."
            )

        endpoint = "/compliance"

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
            endpoint=endpoint,
            headers=headers,
            data=data,
        )

    # =====================================================
    # Production CSID
    #
    # POST /production/csid
    #
    # يحتاج Compliance CSID صالح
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
                "CSR غير موجود."
            )

        endpoint = "/production/csids"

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
            endpoint=endpoint,
            headers=headers,
            data=data,
        )