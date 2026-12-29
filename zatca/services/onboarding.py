
from .storage import get_zatca_storage_root
import os
import uuid

from django.conf import settings
from django.db import transaction
from .api_client import ZatcaAPI
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from zatca.models import (
    ZatcaSettings,
    ZatcaEnvironmentSettings,
)

from .csr_generator import (
    generate_and_save_zatca_files,
)

from .key_manager import (
    generate_public_key,
    verify_existing_zatca_files,
)


def start_onboarding(company, force_regenerate=False):

    # =====================================================
    # منع إعادة إنشاء المفاتيح
    # =====================================================

    if force_regenerate:
        raise ValueError(
            "إعادة إنشاء مفاتيح ZATCA معطلة لحماية "
            "المفاتيح والشهادات الموجودة."
        )

    # =====================================================
    # قراءة البيئة المختارة
    # =====================================================

    legacy_settings, created = (
        ZatcaSettings.objects.get_or_create(
            company=company
        )
    )

    environment = legacy_settings.environment

    environment_paths = {
        "sandbox": "",
        "simulation": "simulation",
        "production": "production",
    }

    if environment not in environment_paths:
        raise ValueError("بيئة ZATCA غير صحيحة.")

    zatca_settings, created = (
        ZatcaEnvironmentSettings.objects.get_or_create(
            company=company,
            environment=environment,
        )
    )

    # =====================================================
    # تحديد مسارات الملفات
    # =====================================================

    environment_folder = environment_paths[environment]

    zatca_folder = os.path.join(
        get_zatca_storage_root(),
        "zatca",
        f"company_{company.id}",
        environment_folder,
    )

    private_key_path = os.path.join(
        zatca_folder,
        "private_key.pem",
    )

    csr_path = os.path.join(
        zatca_folder,
        "csr.pem",
    )

    public_key_path = os.path.join(
        zatca_folder,
        "public_key.pem",
    )

    existing_files = [
        private_key_path,
        csr_path,
        public_key_path,
    ]

    files_exist = [
        os.path.isfile(path)
        for path in existing_files
    ]

    # =====================================================
    # حماية الملفات الموجودة وإعادة استخدامها
    # =====================================================

    if any(files_exist):

        if not all(files_exist):
            raise FileExistsError(
                "ملفات ZATCA غير مكتملة. "
                "تم إيقاف العملية لحماية الملفات الموجودة."
            )

        if not zatca_settings.csr:
            raise ValueError(
                "ملفات CSR موجودة لكن سجل قاعدة البيانات "
                "لا يحتوي على CSR."
            )

        if not zatca_settings.private_key:
            raise ValueError(
                "ملف المفتاح الخاص موجود لكن قاعدة البيانات "
                "لا تحتوي على المفتاح."
            )

        if not zatca_settings.public_key:
            raise ValueError(
                "ملف المفتاح العام موجود لكن قاعدة البيانات "
                "لا تحتوي على المفتاح."
            )

        if not zatca_settings.device_uuid:
            raise ValueError(
                "معرف الجهاز غير موجود في سجل البيئة."
            )

        verify_existing_zatca_files(
            zatca_settings=zatca_settings,
            private_key_path=private_key_path,
            csr_path=csr_path,
            public_key_path=public_key_path,
        )

        return zatca_settings

    # =====================================================
    # منع إنشاء ملفات جديدة إذا كانت بيانات قديمة موجودة
    # =====================================================

    if (
        zatca_settings.csr
        or zatca_settings.private_key
        or zatca_settings.public_key
        or zatca_settings.device_uuid
    ):
        raise FileNotFoundError(
            "سجل ZATCA يحتوي على بيانات أو مفاتيح "
            "لكن الملفات غير موجودة على القرص. "
            "تم إيقاف العملية لحماية البيانات."
        )

    # =====================================================
    # التحقق من بيانات الشركة
    # =====================================================

    tax_number = (
        company.vat_no or ""
    ).strip()

    if not tax_number:
        raise ValueError(
            "الرقم الضريبي غير موجود في بيانات الشركة."
        )

    company_name = (
        company.name or ""
    ).strip()

    if not company_name:
        raise ValueError(
            "اسم الشركة غير موجود في بيانات الشركة."
        )

    organization_unit = "المقر الرئيسي"

    location = (
        company.city
        or company.national_address
        or ""
    ).strip()

    if not location:
        raise ValueError(
            "مدينة الشركة أو عنوانها الوطني غير موجود."
        )

    commercial_number = (
        company.commercial_record or ""
    ).strip()

    if not commercial_number:
        raise ValueError(
            "رقم السجل التجاري غير موجود في بيانات الشركة."
        )

    company_name_lower = company_name.lower()

    if (
        "مقاولات" in company_name_lower
        or "contracting" in company_name_lower
    ):
        industry = "Contracting"
    else:
        industry = "Trading"

    # =====================================================
    # إنشاء معرف الجهاز دون حفظه مبكراً
    # =====================================================

    device_uuid = str(uuid.uuid4())

    egs_serial_number = (
        f"1-ERP|2-Django|3-{device_uuid}"
    )

    certificate_template = {
        "sandbox": "TSTZATCA-Code-Signing",
        "simulation": "PREZATCA-Code-Signing",
        "production": "ZATCA-Code-Signing",
    }.get(environment)

    if not certificate_template:
        raise ValueError("بيئة ZATCA غير صحيحة.")

    # =====================================================
    # تتبع الملفات الجديدة لهذه المحاولة فقط
    # =====================================================

    created_paths = []

    try:

        # =================================================
        # إنشاء المفتاح الخاص وCSR
        # =================================================

        files = generate_and_save_zatca_files(
            company_id=company.id,
            company_name=company_name,
            common_name=f"ERP-Django-{device_uuid}",
            vat_number=tax_number,
            commercial_number=commercial_number,
            media_root=get_zatca_storage_root(),
            organization_unit=organization_unit,
            country="SA",
            invoice_type="1100",
            location=location,
            industry=industry,
            egs_serial_number=egs_serial_number,
            certificate_template=certificate_template,
            environment=environment,
        )

        private_key_path = files["private_key_path"]
        csr_path = files["csr_path"]

        created_paths.extend([
            private_key_path,
            csr_path,
        ])

        # =================================================
        # إنشاء المفتاح العام
        # =================================================

        public_key_path = os.path.join(
            os.path.dirname(private_key_path),
            "public_key.pem",
        )

        generate_public_key(
            private_key_path,
            public_key_path,
        )

        created_paths.append(public_key_path)

        # =================================================
        # قراءة الملفات الجديدة
        # =================================================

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

        # =================================================
        # التحقق من المفتاح الخاص
        # =================================================

        private_key = serialization.load_pem_private_key(
            private_key_content.encode("utf-8"),
            password=None,
        )

        if not isinstance(
            private_key,
            ec.EllipticCurvePrivateKey,
        ):
            raise ValueError(
                "المفتاح الخاص ليس من نوع ECC."
            )

        if not isinstance(
            private_key.curve,
            ec.SECP256K1,
        ):
            raise ValueError(
                "المفتاح الخاص لا يستخدم منحنى secp256k1."
            )

        # =================================================
        # التحقق من توقيع CSR وتطابق المفتاح
        # =================================================

        csr = x509.load_pem_x509_csr(
            csr_content.encode("utf-8")
        )

        derived_public_bytes = (
            private_key.public_key().public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

        csr_public_bytes = (
            csr.public_key().public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

        if derived_public_bytes != csr_public_bytes:
            raise ValueError(
                "المفتاح الموجود داخل CSR لا يطابق المفتاح الخاص."
            )

        try:
            csr.public_key().verify(
                csr.signature,
                csr.tbs_certrequest_bytes,
                ec.ECDSA(csr.signature_hash_algorithm),
            )
        except Exception as exc:
            raise ValueError(
                "توقيع CSR غير صالح."
            ) from exc

        # =================================================
        # التحقق من المفتاح العام المحفوظ
        # =================================================

        stored_public_key = serialization.load_pem_public_key(
            public_key_content.encode("utf-8")
        )

        stored_public_bytes = (
            stored_public_key.public_bytes(
                encoding=serialization.Encoding.DER,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

        if derived_public_bytes != stored_public_bytes:
            raise ValueError(
                "المفتاح العام لا يطابق المفتاح الخاص."
            )

        # =================================================
        # حفظ قاعدة البيانات داخل معاملة
        # =================================================

        with transaction.atomic():

            zatca_settings.device_uuid = device_uuid

            zatca_settings.status = "csr_created"

            zatca_settings.private_key = private_key_content
            zatca_settings.csr = csr_content
            zatca_settings.public_key = public_key_content

            zatca_settings.private_key_path = private_key_path
            zatca_settings.csr_path = csr_path
            zatca_settings.public_key_path = public_key_path

            zatca_settings.is_enabled = False

            zatca_settings.save()

        return zatca_settings

    except Exception:

        # =================================================
        # حذف الملفات التي أنشأتها هذه المحاولة فقط
        # =================================================

        for path in reversed(created_paths):

            try:
                if os.path.isfile(path):
                    os.remove(path)

            except OSError:
                pass

        raise


# =========================================================
# إيقاف الاتصال بالهيئة مؤقتاً
# =========================================================


def complete_compliance(zatca_settings, otp):

    if zatca_settings.environment != "simulation":
        raise ValueError(
            "هذه العملية مسموحة لبيئة المحاكاة فقط."
        )

    if not zatca_settings.csr:
        raise ValueError(
            "ملف CSR غير موجود. ابدأ التسجيل المحلي أولاً."
        )

    if not otp or not str(otp).strip():
        raise ValueError("يرجى إدخال رمز OTP.")

    api = ZatcaAPI(environment="simulation")

    result = api.request_compliance_csid(
        csr=zatca_settings.csr,
        otp=str(otp).strip(),
    )

    status_code = result.get("status_code")
    response_data = result.get("response")

    if status_code not in (200, 201):
        raise RuntimeError(
            f"رفضت الهيئة طلب الامتثال. "
            f"HTTP {status_code}: {response_data}"
        )

    if not isinstance(response_data, dict):
        raise RuntimeError(
            "استجابة الهيئة غير مفهومة."
        )

    request_id = response_data.get("requestID")
    binary_token = response_data.get("binarySecurityToken")
    secret = response_data.get("secret")

    if not request_id or not binary_token or not secret:
        raise RuntimeError(
            "استجابة الهيئة لا تحتوي على بيانات شهادة الامتثال المطلوبة."
        )

    from django.db import transaction

    with transaction.atomic():

        zatca_settings.compliance_request_id = request_id
        zatca_settings.compliance_binary_security_token = binary_token
        zatca_settings.compliance_secret = secret
        zatca_settings.status = "compliance"
        zatca_settings.is_enabled = False

        zatca_settings.save(
            update_fields=[
                "compliance_request_id",
                "compliance_binary_security_token",
                "compliance_secret",
                "status",
                "is_enabled",
                "updated_at",
            ]
        )

    return zatca_settings
