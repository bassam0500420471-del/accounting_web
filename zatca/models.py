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