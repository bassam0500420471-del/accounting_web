
import os

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


# =========================================================
# استخراج المفتاح العام من المفتاح الخاص
# =========================================================

def generate_public_key(private_key_path, public_key_path):
    """
    استخراج المفتاح العام من المفتاح الخاص.

    - لا يستبدل ملفاً موجوداً.
    - يتحقق من المفتاح الخاص.
    - يحذف الملف الجديد الجزئي فقط إذا فشلت الكتابة.
    """

    # =====================================================
    # قراءة المفتاح الخاص
    # =====================================================

    with open(private_key_path, "rb") as f:
        private_key_content = f.read()

    private_key = serialization.load_pem_private_key(
        private_key_content,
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

    # =====================================================
    # استخراج المفتاح العام وتجهيز محتواه في الذاكرة
    # =====================================================

    public_key = private_key.public_key()

    public_key_content = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # =====================================================
    # إنشاء الملف دون استبدال ملف موجود
    # =====================================================

    created = False

    try:
        with open(public_key_path, "xb") as f:

            # أصبح الملف مملوكاً لهذه العملية
            created = True

            f.write(public_key_content)
            f.flush()
            os.fsync(f.fileno())

    except Exception:

        # حذف الملف الذي أنشأته هذه العملية فقط
        if created:
            try:
                os.remove(public_key_path)
            except OSError:
                pass

        raise

    return public_key_path


# =========================================================
# التحقق من تطابق ملفات ZATCA
# =========================================================

def verify_existing_zatca_files(
    zatca_settings,
    private_key_path,
    csr_path,
    public_key_path,
):
    """
    التحقق من تطابق ملفات ZATCA مع بعضها
    ومع البيانات المحفوظة في قاعدة البيانات.

    لا تنشئ الدالة ملفات ولا تعدّل أي بيانات.
    """

    # =====================================================
    # قراءة الملفات الموجودة
    # =====================================================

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

    # =====================================================
    # مقارنة الملفات مع قاعدة البيانات
    # =====================================================

    if private_key_content != zatca_settings.private_key:
        raise ValueError(
            "المفتاح الخاص على القرص لا يطابق قاعدة البيانات."
        )

    if csr_content != zatca_settings.csr:
        raise ValueError(
            "ملف CSR على القرص لا يطابق قاعدة البيانات."
        )

    if public_key_content != zatca_settings.public_key:
        raise ValueError(
            "المفتاح العام على القرص لا يطابق قاعدة البيانات."
        )

    # =====================================================
    # تحميل المفتاح الخاص
    # =====================================================

    private_key = serialization.load_pem_private_key(
        private_key_content.encode("utf-8"),
        password=None,
    )

    # =====================================================
    # التحقق من نوع المفتاح والمنحنى
    # =====================================================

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

    # =====================================================
    # استخراج المفتاح العام من المفتاح الخاص
    # =====================================================

    derived_public_key = private_key.public_key()

    # =====================================================
    # تحميل المفتاح العام المحفوظ
    # =====================================================

    stored_public_key = serialization.load_pem_public_key(
        public_key_content.encode("utf-8")
    )

    # =====================================================
    # تحويل المفتاحين إلى DER للمقارنة
    # =====================================================

    derived_public_bytes = derived_public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    stored_public_bytes = stored_public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    if derived_public_bytes != stored_public_bytes:
        raise ValueError(
            "المفتاح العام لا يطابق المفتاح الخاص."
        )

    # =====================================================
    # تحميل CSR
    # =====================================================

    csr = x509.load_pem_x509_csr(
        csr_content.encode("utf-8")
    )

    # =====================================================
    # مقارنة المفتاح العام داخل CSR
    # =====================================================

    csr_public_bytes = csr.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    if derived_public_bytes != csr_public_bytes:
        raise ValueError(
            "المفتاح الموجود داخل CSR لا يطابق المفتاح الخاص."
        )

    # =====================================================
    # التحقق من توقيع CSR
    # =====================================================

    try:
        csr.public_key().verify(
            csr.signature,
            csr.tbs_certrequest_bytes,
            ec.ECDSA(
                csr.signature_hash_algorithm
            ),
        )

    except Exception as exc:
        raise ValueError(
            "توقيع CSR غير صالح."
        ) from exc

    return True
