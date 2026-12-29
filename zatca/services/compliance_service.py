
from django.utils import timezone
from django.core.exceptions import ValidationError

from zatca.models import (
    ZatcaComplianceTest,
    ZatcaEnvironmentSettings,
)


def record_compliance_test(
    environment_settings,
    test_name,
    status,
    invoice_type=None,
    invoice_hash=None,
    response_code=None,
    response_data=None,
    message="",
):
    """
    تسجيل نتيجة اختبار امتثال ZATCA للشركة والبيئة المحددة.
    لا تنفذ هذه الدالة أي اتصال خارجي بالهيئة.
    """

    if not isinstance(
        environment_settings,
        ZatcaEnvironmentSettings,
    ):
        raise ValidationError(
            "إعدادات بيئة ZATCA غير صحيحة."
        )

    if not environment_settings.company_id:
        raise ValidationError(
            "الشركة المرتبطة ببيئة ZATCA غير محددة."
        )

    if not test_name or not str(test_name).strip():
        raise ValidationError(
            "اسم اختبار الامتثال مطلوب."
        )

    allowed_statuses = {
        "pending",
        "passed",
        "failed",
    }

    if status not in allowed_statuses:
        raise ValidationError(
            "حالة اختبار الامتثال غير صحيحة."
        )

    return ZatcaComplianceTest.objects.create(
        company=environment_settings.company,
        environment_settings=environment_settings,
        test_name=str(test_name).strip(),
        invoice_type=invoice_type,
        invoice_hash=invoice_hash,
        status=status,
        response_code=response_code,
        response_data=response_data,
        message=message,
        tested_at=timezone.now(),
    )
