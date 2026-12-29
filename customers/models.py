from django.db import models
from accounting.models import Account
from accounts.models import Company


class Customer(models.Model):

    # ✅ عزل العملاء بالشركة
    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        related_name="customers",
        null=True,
        blank=True
    )

    # =====================
    # الحقول القديمة
    # =====================
    customer_type = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    commercial_name = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    first_name = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    last_name = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    # =====================
    # الحقول الأساسية
    # =====================
    name = models.CharField(
        max_length=255
    )

    # الاسم الإنجليزي
    name_en = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    phone = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    address = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    # العنوان الإنجليزي
    address_en = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    # =====================
    # بيانات إضافية
    # =====================
    mobile = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    email = models.EmailField(
        blank=True,
        null=True
    )

    street1 = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    street2 = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )
    # =====================
    # العنوان الوطني
    # =====================

    building_no = models.CharField(
        max_length=4,
        blank=True,
        null=True,
        verbose_name="رقم المبنى"
    )

    district = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name="الحي"
    )

    additional_no = models.CharField(
        max_length=4,
        blank=True,
        null=True,
        verbose_name="الرقم الإضافي"
    )
    city = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    region = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    postal_code = models.CharField(
        max_length=20,
        blank=True,
        null=True
    )

    country = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    tax_number = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    cr_number = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    category = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    notes = models.TextField(
        blank=True,
        null=True
    )

    attachment = models.FileField(
        upload_to="attachments/",
        blank=True,
        null=True
    )

    # =====================
    # ⭐ الربط المحاسبي
    # =====================
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="customers",
        verbose_name="حساب العميل"
    )
    @property
    def generated_address_en(self):
        """
        توليد العنوان الإنجليزي تلقائياً من العنوان العربي.
        لا يتم حفظ أي بيانات جديدة في قاعدة البيانات.
        """

        address = (self.address or "").strip()

        if not address:
            return ""

        # كلمات وعناوين شائعة
        replacements = {
            "المملكة العربية السعودية": "Kingdom of Saudi Arabia",
            "السعودية": "Saudi Arabia",

            "الرياض": "Riyadh",
            "جدة": "Jeddah",
            "مكة": "Makkah",
            "مكة المكرمة": "Makkah",
            "المدينة المنورة": "Madinah",
            "المدينة": "Madinah",
            "الدمام": "Dammam",
            "الخبر": "Al Khobar",
            "الظهران": "Dhahran",
            "الطائف": "Taif",
            "تبوك": "Tabuk",
            "أبها": "Abha",
            "خميس مشيط": "Khamis Mushait",
            "بريدة": "Buraidah",
            "حائل": "Hail",
            "نجران": "Najran",
            "جازان": "Jazan",
            "ينبع": "Yanbu",

            "حي": "District",
            "الحي": "District",

            "شارع": "Street",
            "الشارع": "Street",

            "طريق": "Road",
            "الطريق": "Road",

            "مبنى": "Building",
            "المبنى": "Building",

            "رقم المبنى": "Building No.",

            "الرمز البريدي": "Postal Code",
            "صندوق بريد": "P.O. Box",

            "المنطقة": "Region",
            "المنطقة الشرقية": "Eastern Region",
            "منطقة مكة المكرمة": "Makkah Region",
            "منطقة الرياض": "Riyadh Region",
        }

        result = address

        # استبدال الكلمات العربية المعروفة
        for arabic, english in sorted(
            replacements.items(),
            key=lambda x: len(x[0]),
            reverse=True
        ):
            result = result.replace(arabic, english)

        return result
    class Meta:
        verbose_name = "عميل"
        verbose_name_plural = "العملاء"

    def __str__(self):
        return self.name