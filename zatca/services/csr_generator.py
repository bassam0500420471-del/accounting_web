
from .storage import validate_zatca_storage_root
import os

from cryptography import x509
from cryptography.x509.oid import NameOID, ObjectIdentifier
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


# =========================================================
# OIDs المستخدمة في CSR الخاص بـ ZATCA
# =========================================================

ORGANIZATION_IDENTIFIER_OID = ObjectIdentifier("2.5.4.97")
# هيئة الزكاة تقرأ رقم EGS من الحقل 2.5.4.4، وليس 2.5.4.5.
EGS_SERIAL_OID = ObjectIdentifier("2.5.4.4")
USER_ID_OID = ObjectIdentifier("0.9.2342.19200300.100.1.1")
TITLE_OID = ObjectIdentifier("2.5.4.12")
REGISTERED_ADDRESS_OID = ObjectIdentifier("2.5.4.26")
BUSINESS_CATEGORY_OID = ObjectIdentifier("2.5.4.15")
CERTIFICATE_TEMPLATE_OID = ObjectIdentifier(
    "1.3.6.1.4.1.311.20.2"
)


# =========================================================
# إنشاء ECC Private Key
# =========================================================

def generate_private_key(curve="secp256k1"):
    """
    إنشاء مفتاح خاص ECC مع اختيار المنحنى.
    """

    if curve == "secp256r1":
        selected_curve = ec.SECP256R1()
    elif curve == "secp256k1":
        selected_curve = ec.SECP256K1()
    else:
        raise ValueError("منحنى التشفير غير مدعوم.")

    return ec.generate_private_key(selected_curve)

# =========================================================
# إنشاء DER PrintableString
# =========================================================

def _der_printable_string(value):
    """
    تحويل النص إلى ASN.1 PrintableString بصيغة DER.
    """

    data = value.encode("ascii")
    length = len(data)

    if length < 128:
        length_bytes = bytes([length])
    else:
        length_size = (length.bit_length() + 7) // 8
        length_bytes = bytes(
            [0x80 | length_size]
        ) + length.to_bytes(length_size, "big")

    return b"\x13" + length_bytes + data


# =========================================================
# إنشاء CSR
# =========================================================

def generate_csr(
    private_key,
    company_name,
    common_name,
    vat_number,
    organization_unit,
    country="SA",
    invoice_type="1100",
    location="",
    industry="",
    egs_serial_number="",
    certificate_template="PREZATCA-Code-Signing",
):
    """
    إنشاء CSR باستخدام بيانات الشركة ومفتاح secp256k1.
    """

    # التحقق من الرقم الضريبي
    if not vat_number:
        raise ValueError("الرقم الضريبي مطلوب لإنشاء CSR.")

    vat_number = str(vat_number).strip()

    if len(vat_number) != 15 or not vat_number.isdigit():
        raise ValueError(
            "الرقم الضريبي يجب أن يكون 15 رقمًا."
        )

    if not vat_number.startswith("3") or not vat_number.endswith("3"):
        raise ValueError(
            "الرقم الضريبي يجب أن يبدأ بالرقم 3 وينتهي بالرقم 3."
        )

    # التحقق من EGS Serial Number
    if not egs_serial_number:
        raise ValueError(
            "EGS Serial Number مطلوب لإنشاء CSR."
        )

    egs_serial_number = str(egs_serial_number).strip()
    serial_parts = egs_serial_number.split("|")

    if len(serial_parts) != 3:
        raise ValueError(
            "EGS Serial Number يجب أن يكون بالشكل: "
            "1-Manufacturer|2-Model|3-SerialNumber"
        )

    for part, prefix in zip(
        serial_parts,
        ("1-", "2-", "3-"),
    ):
        if not part.startswith(prefix):
            raise ValueError(
                "EGS Serial Number يجب أن يكون بالشكل: "
                "1-Manufacturer|2-Model|3-SerialNumber"
            )

        if not part[len(prefix):].strip():
            raise ValueError(
                "بيانات EGS Serial Number غير مكتملة."
            )

    # التحقق من Organization Unit
    if not organization_unit:
        raise ValueError(
            "Organization Unit مطلوب لإنشاء CSR."
        )

    organization_unit = str(organization_unit).strip()

    # التحقق من الدولة
    if country != "SA":
        raise ValueError("رمز الدولة يجب أن يكون SA.")

    # التحقق من Invoice Type
    if (
        len(invoice_type) != 4
        or not invoice_type.isdigit()
        or any(digit not in "01" for digit in invoice_type)
    ):
        raise ValueError(
            "Invoice Type يجب أن يكون 4 أرقام من 0 و1 مثل 1100."
        )

    # التحقق من Location
    if not location:
        raise ValueError("Location مطلوب لإنشاء CSR.")

    location = str(location).strip()

    # التحقق من Industry
    if not industry:
        raise ValueError("Industry مطلوب لإنشاء CSR.")

    industry = str(industry).strip()

    # التحقق من اسم الشركة
    if not company_name:
        raise ValueError("اسم الشركة مطلوب لإنشاء CSR.")

    # التحقق من Common Name
    if not common_name:
        raise ValueError("Common Name مطلوب لإنشاء CSR.")

    # التحقق من Certificate Template
    allowed_templates = {
        "PREZATCA-Code-Signing",
        "ZATCA-Code-Signing",
        "TSTZATCA-Code-Signing",
    }

    if certificate_template not in allowed_templates:
        raise ValueError("Certificate Template غير صحيح.")

    # =====================================================
    # Subject
    # =====================================================

    subject = x509.Name(
        [
            x509.NameAttribute(
                NameOID.COMMON_NAME,
                str(common_name).strip(),
            ),
            x509.NameAttribute(
                BUSINESS_CATEGORY_OID,
                invoice_type,
            ),
            x509.NameAttribute(
                ORGANIZATION_IDENTIFIER_OID,
                vat_number,
            ),
            x509.NameAttribute(
                NameOID.ORGANIZATIONAL_UNIT_NAME,
                organization_unit,
            ),
            x509.NameAttribute(
                NameOID.ORGANIZATION_NAME,
                str(company_name).strip(),
            ),
            x509.NameAttribute(
                NameOID.COUNTRY_NAME,
                country,
            ),
        ]
    )

    # =====================================================
    # Subject Alternative Name
    # =====================================================

    san_name = x509.Name(
        [
            x509.NameAttribute(
                EGS_SERIAL_OID,
                egs_serial_number,
                _type=x509.name._ASN1Type.UTF8String,
            ),
            x509.NameAttribute(
                USER_ID_OID,
                vat_number,
            ),
            x509.NameAttribute(
                TITLE_OID,
                invoice_type,
            ),
            x509.NameAttribute(
                REGISTERED_ADDRESS_OID,
                location,
            ),
            x509.NameAttribute(
                BUSINESS_CATEGORY_OID,
                industry,
            ),
        ]
    )

    # =====================================================
    # بناء CSR
    # =====================================================

    csr_builder = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
    )

    # =====================================================
    # Certificate Template Name
    # =====================================================
    # يجب أن يُضاف قبل الـSAN: الهيئة ترفض أي ترتيب آخر.

    csr_builder = csr_builder.add_extension(
        x509.UnrecognizedExtension(
            CERTIFICATE_TEMPLATE_OID,
            _der_printable_string(certificate_template),
        ),
        critical=False,
    )

    # =====================================================
    # Subject Alternative Name
    # =====================================================

    csr_builder = csr_builder.add_extension(
        x509.SubjectAlternativeName(
            [
                x509.DirectoryName(san_name)
            ]
        ),
        critical=False,
    )

    # =====================================================
    # توقيع CSR
    # =====================================================

    csr = csr_builder.sign(
        private_key,
        hashes.SHA256(),
    )

    return csr


# =========================================================
# حفظ Private Key دون استبدال ملف موجود
# =========================================================

def save_private_key(private_key, path):
    """
    حفظ المفتاح الخاص بصيغة PEM.
    لا يستبدل أي ملف موجود.
    """

    content = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    created = False

    try:
        with open(path, "xb") as f:
            created = True
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

    except Exception:
        if created:
            try:
                os.remove(path)
            except OSError:
                pass

        raise

    return path


# =========================================================
# حفظ CSR دون استبدال ملف موجود
# =========================================================

def save_csr(csr, path):
    """
    حفظ CSR بصيغة PEM دون استبدال ملف موجود.
    """

    content = csr.public_bytes(
        serialization.Encoding.PEM
    )

    created = False

    try:
        with open(path, "xb") as f:
            created = True
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

    except Exception:
        if created:
            try:
                os.remove(path)
            except OSError:
                pass

        raise

    return path


# =========================================================
# إنشاء وحفظ ملفات ZATCA
# =========================================================

def generate_and_save_zatca_files(
    company_id,
    company_name,
    common_name,
    vat_number,
    commercial_number=None,
    media_root=None,
    organization_unit=None,
    country="SA",
    invoice_type="1100",
    location=None,
    industry=None,
    egs_serial_number=None,
    certificate_template="PREZATCA-Code-Signing",
    environment="sandbox",
    output_folder_name=None,
    key_curve="secp256k1",
):
    """
    إنشاء وحفظ Private Key و CSR الخاصين بـ ZATCA
    مع حماية الملفات الموجودة.
    """

    media_root = validate_zatca_storage_root(media_root)

    if not media_root:
        raise ValueError("MEDIA_ROOT غير محدد.")

    if not organization_unit:
        organization_unit = company_name

    if not location:
        raise ValueError("Location مطلوب.")

    if not industry:
        raise ValueError("Industry مطلوب.")

    if not egs_serial_number:
        raise ValueError("EGS Serial Number مطلوب.")

    # =====================================================
    # التحقق من البيئة
    # =====================================================

    expected_templates = {
        "sandbox": "TSTZATCA-Code-Signing",
        "simulation": "PREZATCA-Code-Signing",
        "production": "ZATCA-Code-Signing",
    }

    if environment not in expected_templates:
        raise ValueError("بيئة ZATCA غير صحيحة.")

    if certificate_template != expected_templates[environment]:
        raise ValueError(
            "قالب CSR لا يتطابق مع بيئة ZATCA المختارة."
        )

    # =====================================================
    # مجلد الشركة حسب بيئة ZATCA
    # =====================================================

    if output_folder_name is not None:

        if (
            environment != "simulation"
            or output_folder_name != "simulation_v2"
        ):
            raise ValueError(
                "اسم المجلد المستقل غير مسموح."
            )

        zatca_path = os.path.join(
            media_root,
            "zatca",
            f"company_{company_id}",
            output_folder_name,
        )

    elif environment == "sandbox":
        zatca_path = os.path.join(
            media_root,
            "zatca",
            f"company_{company_id}",
        )
    else:
        zatca_path = os.path.join(
            media_root,
            "zatca",
            f"company_{company_id}",
            environment,
        )
    # =====================================================
    # تحديد المسارات
    # =====================================================

    private_key_path = os.path.join(
        zatca_path,
        "private_key.pem",
    )

    csr_path = os.path.join(
        zatca_path,
        "csr.pem",
    )

    public_key_path = os.path.join(
        zatca_path,
        "public_key.pem",
    )

    existing_files = [
        private_key_path,
        csr_path,
        public_key_path,
    ]

    if any(os.path.exists(path) for path in existing_files):
        raise FileExistsError(
            "توجد ملفات ZATCA سابقة في هذا المجلد. "
            "تم إيقاف الإنشاء لحمايتها من التغيير."
        )

    # إنشاء مجلد الشركة إذا لم يكن موجودًا
    os.makedirs(zatca_path, mode=0o700, exist_ok=True)

    # =====================================================
    # إنشاء المفتاح وCSR في الذاكرة أولاً
    # =====================================================

    private_key = generate_private_key(curve=key_curve)

    csr = generate_csr(
        private_key=private_key,
        company_name=company_name,
        common_name=common_name,
        vat_number=vat_number,
        organization_unit=organization_unit,
        country=country,
        invoice_type=invoice_type,
        location=location,
        industry=industry,
        egs_serial_number=egs_serial_number,
        certificate_template=certificate_template,
    )

    # =====================================================
    # حفظ الملفات
    # =====================================================

    created_paths = []

    try:
        save_private_key(
            private_key,
            private_key_path,
        )

        created_paths.append(private_key_path)

        os.chmod(
            private_key_path,
            0o600,
        )

        save_csr(
            csr,
            csr_path,
        )

        created_paths.append(csr_path)

    except Exception:
        # حذف الملفات التي أنشأتها هذه العملية فقط.
        for path in reversed(created_paths):
            try:
                os.remove(path)
            except OSError:
                pass

        raise

    return {
        "private_key_path": private_key_path,
        "csr_path": csr_path,
    }

# =========================================================
# إنشاء CSR مستقل للمحاكاة V2
# =========================================================

def generate_simulation_v2_csr(
    private_key,
    company_name,
    vat_number,
    organization_unit,
    invoice_type="1100",
    location="",
    industry="",
    egs_serial_number="",
):
    """
    إنشاء CSR مستقل لبيئة ZATCA Simulation V2.
    لا يغيّر دالة generate_csr القديمة.
    """

    # التحقق من المفتاح والمنحنى
    if not isinstance(private_key, ec.EllipticCurvePrivateKey):
        raise ValueError("المفتاح يجب أن يكون ECC.")

    if private_key.curve.name != "secp256k1":
        raise ValueError("المنحنى المطلوب حاليًا هو secp256k1.")

    # التحقق من الرقم الضريبي
    vat_number = str(vat_number or "").strip()

    if (
        len(vat_number) != 15
        or not vat_number.isdigit()
        or not vat_number.startswith("3")
        or not vat_number.endswith("3")
    ):
        raise ValueError("الرقم الضريبي غير صحيح.")

    # التحقق من بيانات الشركة
    company_name = str(company_name or "").strip()
    organization_unit = str(organization_unit or "").strip()
    location = str(location or "").strip()
    industry = str(industry or "").strip()
    egs_serial_number = str(egs_serial_number or "").strip()

    if not company_name:
        raise ValueError("اسم الشركة مطلوب.")

    if not organization_unit:
        raise ValueError("Organization Unit مطلوب.")

    if not location:
        raise ValueError("Location مطلوب.")

    if not industry:
        raise ValueError("Industry مطلوب.")

    # التحقق من Invoice Type
    invoice_type = str(invoice_type).strip()

    if (
        len(invoice_type) != 4
        or any(char not in "01" for char in invoice_type)
    ):
        raise ValueError("Invoice Type يجب أن يكون مثل 1100.")

    # التحقق من EGS Serial Number
    serial_parts = egs_serial_number.split("|")

    if len(serial_parts) != 3:
        raise ValueError("EGS Serial Number غير صحيح.")

    for part, prefix in zip(
        serial_parts,
        ("1-", "2-", "3-"),
    ):
        if not part.startswith(prefix) or not part[len(prefix):].strip():
            raise ValueError("EGS Serial Number غير مكتمل.")

    # =====================================================
    # Subject
    # =====================================================

    subject = x509.Name(
        [
            x509.NameAttribute(
                NameOID.COMMON_NAME,
                "PREZATCA-Code-Signing",
            ),
            x509.NameAttribute(
                BUSINESS_CATEGORY_OID,
                invoice_type,
            ),
            x509.NameAttribute(
                ORGANIZATION_IDENTIFIER_OID,
                vat_number,
            ),
            x509.NameAttribute(
                NameOID.ORGANIZATIONAL_UNIT_NAME,
                organization_unit,
            ),
            x509.NameAttribute(
                NameOID.ORGANIZATION_NAME,
                company_name,
            ),
            x509.NameAttribute(
                NameOID.COUNTRY_NAME,
                "SA",
            ),
        ]
    )

    # =====================================================
    # Subject Alternative Name
    # =====================================================

    san_name = x509.Name(
        [
            x509.NameAttribute(
                EGS_SERIAL_OID,
                egs_serial_number,
                _type=x509.name._ASN1Type.UTF8String,
            ),
            x509.NameAttribute(
                USER_ID_OID,
                vat_number,
            ),
            x509.NameAttribute(
                TITLE_OID,
                invoice_type,
            ),
            x509.NameAttribute(
                REGISTERED_ADDRESS_OID,
                location,
            ),
            x509.NameAttribute(
                BUSINESS_CATEGORY_OID,
                industry,
            ),
        ]
    )

    # =====================================================
    # بناء CSR
    # =====================================================

    csr_builder = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
    )

    # =====================================================
    # Certificate Template Name
    # =====================================================
    # يجب أن يُضاف قبل الـSAN: الهيئة ترفض أي ترتيب آخر.

    csr_builder = csr_builder.add_extension(
        x509.UnrecognizedExtension(
            CERTIFICATE_TEMPLATE_OID,
            _der_printable_string(
                "PREZATCA-Code-Signing"
            ),
        ),
        critical=False,
    )

    # =====================================================
    # Subject Alternative Name
    # =====================================================

    csr_builder = csr_builder.add_extension(
        x509.SubjectAlternativeName(
            [
                x509.DirectoryName(san_name)
            ]
        ),
        critical=False,
    )

    # =====================================================
    # توقيع CSR
    # =====================================================

    return csr_builder.sign(
        private_key,
        hashes.SHA256(),
    )

# =========================================================
# إنشاء وحفظ ملفات ZATCA Simulation V2 بشكل مستقل
# =========================================================

def generate_and_save_simulation_v2_files(
    company_id,
    company_name,
    vat_number,
    organization_unit,
    media_root,
    invoice_type="1100",
    location="",
    industry="",
    egs_serial_number="",
):
    """
    إنشاء وحفظ ملفات المحاكاة V2 في مجلد مستقل.
    لا يعدّل ملفات المحاكاة القديمة ولا قاعدة البيانات.
    """

    media_root = validate_zatca_storage_root(media_root)

    if not media_root:
        raise ValueError("MEDIA_ROOT غير محدد.")

    # المسار المستقل للمحاكاة V2
    zatca_path = os.path.join(
        media_root,
        "zatca",
        f"company_{company_id}",
        "simulation_v2",
    )

    # يجب أن يكون المجلد موجودًا مسبقًا
    if not os.path.isdir(zatca_path):
        raise FileNotFoundError(
            "مجلد simulation_v2 غير موجود."
        )

    # رفض العمل إذا كان المجلد يحتوي على أي ملفات
    if any(os.scandir(zatca_path)):
        raise FileExistsError(
            "مجلد simulation_v2 ليس فارغًا. "
            "تم إيقاف الإنشاء لحماية الملفات الموجودة."
        )

    # تحديد مسارات الملفات
    private_key_path = os.path.join(
        zatca_path,
        "private_key.pem",
    )

    csr_path = os.path.join(
        zatca_path,
        "csr.pem",
    )

    public_key_path = os.path.join(
        zatca_path,
        "public_key.pem",
    )

    # إنشاء المفتاح الخاص في الذاكرة
    private_key = generate_private_key(
        curve="secp256k1"
    )

    # إنشاء CSR باستخدام الدالة المستقلة
    csr = generate_simulation_v2_csr(
        private_key=private_key,
        company_name=company_name,
        vat_number=vat_number,
        organization_unit=organization_unit,
        invoice_type=invoice_type,
        location=location,
        industry=industry,
        egs_serial_number=egs_serial_number,
    )

    # اشتقاق المفتاح العام من المفتاح الخاص
    public_key = private_key.public_key()

    public_key_content = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    created_paths = []

    try:
        # حفظ المفتاح الخاص دون استبدال ملف موجود
        save_private_key(
            private_key,
            private_key_path,
        )
        created_paths.append(private_key_path)

        os.chmod(private_key_path, 0o600)

        # حفظ CSR دون استبدال ملف موجود
        save_csr(
            csr,
            csr_path,
        )
        created_paths.append(csr_path)

        # حفظ المفتاح العام دون استبدال ملف موجود
        with open(public_key_path, "xb") as f:
            created_paths.append(public_key_path)
            f.write(public_key_content)
            f.flush()
            os.fsync(f.fileno())

    except Exception:
        # حذف الملفات التي أنشأتها هذه العملية فقط
        for path in reversed(created_paths):
            try:
                os.remove(path)
            except OSError:
                pass

        raise

    return {
        "private_key_path": private_key_path,
        "csr_path": csr_path,
        "public_key_path": public_key_path,
    }
