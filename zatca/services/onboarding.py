import os
import uuid

from django.conf import settings

from zatca.models import ZatcaSettings
from company.models import Company, CompanyInfo

from .api_client import ZatcaAPI
from .csr_generator import generate_and_save_zatca_files
from .key_manager import generate_public_key

def start_onboarding(company, force_regenerate=False):


    try:
        company_info = CompanyInfo.objects.get(
            company=company
        )
    except CompanyInfo.DoesNotExist:
        raise Exception(
            "ط¨ظٹط§ظ†ط§طھ ط§ظ„ط´ط±ظƒط© ط؛ظٹط± ظ…ظˆط¬ظˆط¯ط©."
        )

    zatca_settings, created = (
        ZatcaSettings.objects.get_or_create(
            company=company
        )
    )

    if zatca_settings.csr and not force_regenerate:

        if not zatca_settings.device_uuid:
            zatca_settings.device_uuid = str(
                uuid.uuid4()
            )

            zatca_settings.save(
                update_fields=[
                    "device_uuid",
                    "updated_at",
                ]
            )

        return zatca_settings

    tax_number = (
        company.vat_no or ""
    ).strip()

    if not tax_number:
        raise Exception(
            "الرقم الضريبي غير موجود في بيانات الشركة."
        )

    company_name = (
        company.name or ""
    ).strip()

    if not company_name:
        raise Exception(
            "اسم الشركة غير موجود في بيانات الشركة."
        )

    organization_unit = "المقر الرئيسي"

    location = (
        company.city
        or company.national_address
        or ""
    ).strip()

    if not location:
        raise Exception(
            "مدينة الشركة أو عنوانها الوطني غير موجود."
        )

    commercial_number = (
        company.commercial_record or ""
    ).strip()

    if not commercial_number:
        raise Exception(
            "رقم السجل التجاري غير موجود في بيانات الشركة."
        )

    industry = "Contracting" if company.id == 3 else "Trading"
    if zatca_settings.device_uuid:
        device_uuid = (
            zatca_settings.device_uuid
        )
    else:
        device_uuid = str(
            uuid.uuid4()
        )

        zatca_settings.device_uuid = (
            device_uuid
        )

        zatca_settings.save(
            update_fields=[
                "device_uuid",
                "updated_at",
            ]
        )

    egs_serial_number = (
        f"1-ERP|2-Django|3-{device_uuid}"
    )
    certificate_template = {
        "sandbox": "TSTZATCA-Code-Signing",
        "simulation": "PREZATCA-Code-Signing",
        "production": "ZATCA-Code-Signing",
    }.get(zatca_settings.environment)

    if not certificate_template:
        raise Exception("بيئة ZATCA غير صحيحة.")
    files = generate_and_save_zatca_files(
        company_id=company.id,
        company_name=company_name,
        common_name=f"ERP-Django-{device_uuid}",
        vat_number=tax_number,
        commercial_number=commercial_number,
        media_root=settings.MEDIA_ROOT,
        organization_unit=organization_unit,
        country="SA",
        invoice_type="1100",
        location=location,
        industry=industry,
        egs_serial_number=egs_serial_number,
        certificate_template=certificate_template,
    )

    private_key_path = files[
        "private_key_path"
    ]

    csr_path = files[
        "csr_path"
    ]

    public_key_path = os.path.join(
        os.path.dirname(
            private_key_path
        ),
        "public_key.pem",
    )

    generate_public_key(
        private_key_path,
        public_key_path,
    )

    with open(
        private_key_path,
        "r",
        encoding="utf-8",
    ) as f:
        private_key_content = f.read()

    with open(
        csr_path,
        "r",
        encoding="utf-8",
    ) as f:
        csr_content = f.read()

    with open(
        public_key_path,
        "r",
        encoding="utf-8",
    ) as f:
        public_key_content = f.read()

    zatca_settings.device_uuid = (
        device_uuid
    )

    zatca_settings.status = (
        "csr_created"
    )

    zatca_settings.private_key = (
        private_key_content
    )

    zatca_settings.csr = (
        csr_content
    )

    zatca_settings.public_key = (
        public_key_content
    )

    zatca_settings.private_key_path = (
        private_key_path
    )

    zatca_settings.csr_path = (
        csr_path
    )

    zatca_settings.public_key_path = (
        public_key_path
    )

    zatca_settings.is_enabled = False

    zatca_settings.save()

    return zatca_settings

def complete_compliance(
    zatca_settings,
    otp,
    ):

    """
    ط¥ط±ط³ط§ظ„ CSR ط¥ظ„ظ‰ ZATCA ظ„ظ„ط­طµظˆظ„ ط¹ظ„ظ‰ Compliance CSID.
    """

    if not zatca_settings:
        raise Exception(
            "ط¥ط¹ط¯ط§ط¯ط§طھ ZATCA ط؛ظٹط± ظ…ظˆط¬ظˆط¯ط©."
        )

    if not zatca_settings.csr:
        raise Exception(
            "CSR غير موجود."
        )

    if not otp:
        raise Exception(
            "OTP غير موجود."
        )

    api = ZatcaAPI(
        zatca_settings.environment
    )

    result = api.request_compliance_csid(
        csr=zatca_settings.csr,
        otp=otp,
    )

    status_code = result.get(
        "status_code"
    )

    response_data = result.get(
        "response"
    )

    raw_response = result.get(
        "raw_response"
    )
    if status_code != 200:
        response_headers = result.get(
            "response_headers",
            {}
        )

        raise Exception(
            f"فشل طلب Compliance من ZATCA "
            f"(HTTP {status_code}): "
            f"{response_data} "
            f"| Raw Response: {raw_response} "
            f"| Headers: {response_headers}"
        )
    if not isinstance(
        response_data,
        dict,
    ):
        raise Exception(
            "ط§ط³طھط¬ط§ط¨ط© ZATCA ط؛ظٹط± طµط­ظٹط­ط©."
        )

    request_id = response_data.get(
        "requestID"
    )

    binary_security_token = (
        response_data.get(
            "binarySecurityToken"
        )
    )

    secret = response_data.get(
        "secret"
    )

    disposition_message = (
        response_data.get(
            "dispositionMessage"
        )
    )

    if not request_id:
        raise Exception(
            "ط§ط³طھط¬ط§ط¨ط© ZATCA ظ„ط§ طھط­طھظˆظٹ ط¹ظ„ظ‰ requestID."
        )

    if not binary_security_token:
        raise Exception(
            "ط§ط³طھط¬ط§ط¨ط© ZATCA ظ„ط§ طھط­طھظˆظٹ ط¹ظ„ظ‰ binarySecurityToken."
        )

    if not secret:
        raise Exception(
            "ط§ط³طھط¬ط§ط¨ط© ZATCA ظ„ط§ طھط­طھظˆظٹ ط¹ظ„ظ‰ secret."
        )

    zatca_settings.compliance_request_id = (
        request_id
    )

    zatca_settings.compliance_binary_security_token = (
        binary_security_token
    )

    zatca_settings.compliance_secret = (
        secret
    )

    zatca_settings.binary_security_token = (
        binary_security_token
    )

    zatca_settings.secret = (
        secret
    )

    zatca_settings.status = (
        "compliance"
    )

    zatca_settings.is_enabled = False

    zatca_settings.save()

    return {
        "request_id": request_id,
        "binary_security_token": (
            binary_security_token
        ),
        "secret": secret,
        "disposition_message": (
            disposition_message
        ),
        "status": zatca_settings.status,
    }


def complete_production_csid(
    zatca_settings,
):

    """
    طلب Production CSID بعد نجاح Compliance.
    """

    if not zatca_settings:
        raise Exception(
            "إعدادات ZATCA غير موجودة."
        )

    if zatca_settings.environment != "production":
        raise Exception(
            "لا يمكن إصدار Production CSID إلا بعد اختيار بيئة الإنتاج."
        )

    if zatca_settings.status != "compliance":
        raise Exception(
            "يجب إكمال مرحلة Compliance بنجاح أولاً."
        )

    if not zatca_settings.compliance_binary_security_token:
        raise Exception(
            "Compliance CSID غير موجود."
        )

    if not zatca_settings.csr:
        raise Exception(
            "CSR غير موجود."
        )

    api = ZatcaAPI(
        zatca_settings.environment
    )

    result = api.request_production_csid(
        current_csid=(
            zatca_settings.compliance_binary_security_token
        ),
        csr=zatca_settings.csr,
    )

    status_code = result.get(
        "status_code"
    )

    response_data = result.get(
        "response"
    )

    if status_code != 200:
        raise Exception(
            f"فشل طلب Production CSID من ZATCA "
            f"(HTTP {status_code}): "
            f"{response_data}"
        )

    if not isinstance(response_data, dict):
        raise Exception(
            "استجابة Production CSID غير صحيحة."
        )

    production_request_id = response_data.get(
        "requestID"
    )

    production_security_token = response_data.get(
        "binarySecurityToken"
    )

    production_secret = response_data.get(
        "secret"
    )

    disposition_message = response_data.get(
        "dispositionMessage"
    )

    if not production_request_id:
        raise Exception(
            "استجابة ZATCA لا تحتوي على Production requestID."
        )

    if not production_security_token:
        raise Exception(
            "استجابة ZATCA لا تحتوي على Production CSID."
        )

    if not production_secret:
        raise Exception(
            "استجابة ZATCA لا تحتوي على Production Secret."
        )

    zatca_settings.production_request_id = (
        production_request_id
    )

    zatca_settings.production_binary_security_token = (
        production_security_token
    )

    zatca_settings.production_secret = (
        production_secret
    )

    zatca_settings.status = "active"
    zatca_settings.is_enabled = True

    zatca_settings.save()

    return {
        "request_id": production_request_id,
        "disposition_message": disposition_message,
        "status": zatca_settings.status,
    }
