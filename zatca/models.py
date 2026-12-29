from django.db import models
from company.models import Company


class ZatcaSettings(models.Model):

    SANDBOX = "sandbox"
    SIMULATION = "simulation"
    PRODUCTION = "production"

    ENVIRONMENT_CHOICES = [
        (SANDBOX, "Sandbox"),
        (SIMULATION, "Simulation"),
        (PRODUCTION, "Production"),
    ]

    STATUS_CHOICES = [
        ("draft", "غير جاهز"),
        ("csr_created", "تم إنشاء CSR"),
        ("compliance", "اختبار الامتثال"),
        ("active", "مفعل"),
        ("failed", "فشل الربط"),
    ]

    company = models.OneToOneField(
        Company,
        on_delete=models.CASCADE,
        related_name="zatca",
        verbose_name="الشركة",
    )

    environment = models.CharField(
        max_length=20,
        choices=ENVIRONMENT_CHOICES,
        default=SANDBOX,
        verbose_name="بيئة العمل",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
        verbose_name="حالة الربط",
    )

    is_enabled = models.BooleanField(
        default=False,
        verbose_name="تفعيل الربط",
    )

    # =====================================================
    # بيانات الجهاز
    # =====================================================

    device_uuid = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Device UUID",
    )

    # =====================================================
    # بيانات Compliance القديمة
    #
    # يتم الإبقاء عليها للتوافق مع البيانات الحالية.
    # =====================================================

    compliance_request_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Compliance Request ID",
    )

    binary_security_token = models.TextField(
        blank=True,
        null=True,
        verbose_name="Binary Security Token",
    )

    secret = models.TextField(
        blank=True,
        null=True,
        verbose_name="Secret",
    )

    # =====================================================
    # بيانات Compliance المنفصلة
    # =====================================================

    compliance_binary_security_token = models.TextField(
        blank=True,
        null=True,
        verbose_name="Compliance Binary Security Token",
    )

    compliance_secret = models.TextField(
        blank=True,
        null=True,
        verbose_name="Compliance Secret",
    )

    # =====================================================
    # بيانات Production
    # =====================================================

    production_request_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Production Request ID",
    )

    production_binary_security_token = models.TextField(
        blank=True,
        null=True,
        verbose_name="Production Binary Security Token",
    )

    production_secret = models.TextField(
        blank=True,
        null=True,
        verbose_name="Production Secret",
    )

    # =====================================================
    # الشهادة
    # =====================================================

    certificate = models.TextField(
        blank=True,
        null=True,
        verbose_name="Certificate",
    )

    # =====================================================
    # المفاتيح
    # =====================================================

    private_key = models.TextField(
        blank=True,
        null=True,
        verbose_name="Private Key",
    )

    public_key = models.TextField(
        blank=True,
        null=True,
        verbose_name="Public Key",
    )

    # =====================================================
    # CSR
    # =====================================================

    csr = models.TextField(
        blank=True,
        null=True,
        verbose_name="CSR",
    )

    # =====================================================
    # مسارات الملفات
    # =====================================================

    private_key_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name="Private Key Path",
    )

    public_key_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name="Public Key Path",
    )

    csr_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name="CSR Path",
    )

    # =====================================================
    # التواريخ
    # =====================================================

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاريخ الإنشاء",
    )

    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="آخر تحديث",
    )

class ZatcaEnvironmentSettings(models.Model):

    ENVIRONMENT_CHOICES = [
        ("sandbox", "Sandbox"),
        ("simulation", "Simulation"),
        ("production", "Production"),
    ]

    STATUS_CHOICES = [
        ("draft", "Draft"),
        ("csr_created", "CSR Created"),
        ("compliance", "Compliance"),
        ("active", "Active"),
        ("failed", "Failed"),
    ]

    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        related_name="zatca_environments",
    )

    environment = models.CharField(
        max_length=20,
        choices=ENVIRONMENT_CHOICES,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft",
    )

    is_enabled = models.BooleanField(default=False)

    device_uuid = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    compliance_request_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    binary_security_token = models.TextField(
        blank=True,
        null=True,
    )

    secret = models.TextField(
        blank=True,
        null=True,
    )

    compliance_binary_security_token = models.TextField(
        blank=True,
        null=True,
    )

    compliance_secret = models.TextField(
        blank=True,
        null=True,
    )

    production_request_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    production_binary_security_token = models.TextField(
        blank=True,
        null=True,
    )

    production_secret = models.TextField(
        blank=True,
        null=True,
    )

    certificate = models.TextField(
        blank=True,
        null=True,
    )

    private_key = models.TextField(
        blank=True,
        null=True,
    )

    public_key = models.TextField(
        blank=True,
        null=True,
    )

    csr = models.TextField(
        blank=True,
        null=True,
    )

    private_key_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
    )

    public_key_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
    )

    csr_path = models.CharField(
        max_length=500,
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "environment"],
                name="unique_zatca_company_environment",
            ),
        ]

    def __str__(self):
        return f"{self.company.name} - {self.environment}"

    def __str__(self):
        return f"{self.company.name} - {self.environment}"

class ZatcaComplianceTest(models.Model):

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("passed", "Passed"),
        ("failed", "Failed"),
    ]

    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        related_name="zatca_compliance_tests",
    )

    environment_settings = models.ForeignKey(
        ZatcaEnvironmentSettings,
        on_delete=models.CASCADE,
        related_name="compliance_tests",
    )

    test_name = models.CharField(max_length=150)

    invoice_type = models.CharField(
        max_length=20,
        blank=True,
        null=True,
    )

    invoice_hash = models.CharField(
        max_length=255,
        blank=True,
        null=True,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )

    response_code = models.PositiveSmallIntegerField(
        blank=True,
        null=True,
    )

    response_data = models.JSONField(
        blank=True,
        null=True,
    )

    message = models.TextField(
        blank=True,
        null=True,
    )

    tested_at = models.DateTimeField(
        blank=True,
        null=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "ZATCA Compliance Test"
        verbose_name_plural = "ZATCA Compliance Tests"

    def __str__(self):
        return f"{self.company.name} - {self.test_name} - {self.status}"

class ZatcaDeviceChain(models.Model):
    environment_settings = models.OneToOneField(
        ZatcaEnvironmentSettings,
        on_delete=models.PROTECT,
        related_name="document_chain",
    )
    device_uuid = models.CharField(max_length=255)
    last_icv = models.PositiveBigIntegerField(default=0)
    last_invoice_hash = models.CharField(
        max_length=44,
        blank=True,
        default="",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(last_icv=0, last_invoice_hash="")
                    |
                    (
                        models.Q(last_icv__gt=0)
                        & ~models.Q(last_invoice_hash="")
                    )
                ),
                name="zatca_chain_valid_state",
            ),
            models.CheckConstraint(
                condition=~models.Q(device_uuid=""),
                name="zatca_chain_device_required",
            ),
        ]
    def __str__(self):
        return f"{self.environment_settings} - {self.device_uuid}"
class ZatcaDocument(models.Model):
    class Status(models.TextChoices):
        PREPARED = "prepared", "Prepared"
        SENDING = "sending", "Sending"
        CLEARED = "cleared", "Cleared"
        REPORTED = "reported", "Reported"
        REJECTED = "rejected", "Rejected"
        UNKNOWN = "unknown", "Unknown"
    chain = models.ForeignKey(
        ZatcaDeviceChain,
        on_delete=models.PROTECT,
        related_name="documents",
    )
    source_model = models.CharField(max_length=100)
    source_pk = models.PositiveBigIntegerField()
    source_revision = models.PositiveIntegerField(default=1)
    document_uuid = models.UUIDField()
    document_number = models.CharField(max_length=255)
    document_type = models.CharField(
        max_length=3,
        choices=[
            ("388", "Invoice"),
            ("381", "Credit Note"),
            ("383", "Debit Note"),
        ],
    )
    subtype = models.CharField(max_length=7)
    original_document = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="adjustments",
    )
    icv = models.PositiveBigIntegerField()
    previous_invoice_hash = models.CharField(max_length=88)
    invoice_hash = models.CharField(max_length=44)
    xml_payload = models.BinaryField(editable=False)
    cleared_xml = models.BinaryField(
        null=True,
        blank=True,
        editable=False,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PREPARED,
    )
    response_code = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    response_data = models.JSONField(
        null=True,
        blank=True,
    )
    submitted_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ["chain_id", "icv"]
        constraints = [
            models.UniqueConstraint(
                fields=["chain", "icv"],
                name="zatca_unique_chain_icv",
            ),
            models.UniqueConstraint(
                fields=["chain", "document_uuid"],
                name="zatca_unique_chain_uuid",
            ),
            models.UniqueConstraint(
                fields=[
                    "chain",
                    "source_model",
                    "source_pk",
                    "source_revision",
                ],
                name="zatca_unique_source_revision",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    icv__gt=0,
                    source_pk__gt=0,
                    source_revision__gt=0,
                ),
                name="zatca_positive_doc_sequence",
            ),
        ]
    def __str__(self):
        return f"{self.document_number} - ICV {self.icv}"
