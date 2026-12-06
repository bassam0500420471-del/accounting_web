
from functools import lru_cache

from django import template
from django.utils.translation import get_language

register = template.Library()


@lru_cache(maxsize=2000)
def translate_product_text(name):
    """Translate Arabic product/category names locally and cache results."""

    if not name:
        return name

    try:
        import argostranslate.translate

        translated = argostranslate.translate.translate(
            str(name),
            "ar",
            "en",
        )

        return translated or name

    except Exception:
        return name


@register.filter
def product_display_name(product):
    """Display product name in the current language."""

    language = (get_language() or "ar").lower()

    if not product:
        return ""

    # إذا وصل نص عادي بدل كائن المنتج
    if isinstance(product, str):
        if language.startswith("ar"):
            return product

        return translate_product_text(product)

    # اللغة العربية
    if language.startswith("ar"):
        return (
            getattr(product, "name_ar", "")
            or getattr(product, "name", "")
            or ""
        )

    # استخدام الاسم الإنجليزي المحفوظ أولاً
    english_name = getattr(product, "name_en", "")

    if english_name:
        return english_name

    # إذا لم يوجد اسم إنجليزي، ترجمة الاسم العربي
    original_name = (
        getattr(product, "name_ar", "")
        or getattr(product, "name", "")
        or ""
    )

    return translate_product_text(str(original_name))


@register.filter
def category_display_name(name):
    """Display category, customer, or other text in current language."""

    language = (get_language() or "ar").lower()

    if not name:
        return ""

    if language.startswith("en"):
        return translate_product_text(str(name))

    return name
@register.filter
def customer_display_name(customer):
    """Display customer name in the current language."""

    language = (get_language() or "ar").lower()

    if not customer:
        return ""

    if language.startswith("ar"):
        return getattr(customer, "name", "") or ""

    # استخدام الاسم الإنجليزي المحفوظ أولاً
    english_name = getattr(customer, "name_en", "")

    if english_name:
        return english_name

    # الترجمة التلقائية إذا لم يوجد اسم إنجليزي
    original_name = getattr(customer, "name", "") or ""

    return translate_product_text(str(original_name))

@register.filter
def employee_display_name(employee):
    """Display employee name in the current language."""

    language = (get_language() or "ar").lower()

    if not employee:
        return ""

    first_ar = getattr(employee, "first_name_ar", "") or ""
    last_ar = getattr(employee, "last_name_ar", "") or ""

    first_en = getattr(employee, "first_name_en", "") or ""
    last_en = getattr(employee, "last_name_en", "") or ""

    if language.startswith("ar"):
        return f"{first_ar} {last_ar}".strip() or f"{first_en} {last_en}".strip()

    def contains_arabic(value):
        return any(
            "\u0600" <= char <= "\u06ff"
            for char in str(value)
        )

    # استخدام الاسم الإنجليزي إذا كان إنجليزياً فعلاً
    english_name = f"{first_en} {last_en}".strip()

    if english_name and not contains_arabic(english_name):
        return english_name

    # ترجمة الاسم العربي الموجود في الحقول الإنجليزية أو العربية
    original_name = english_name if contains_arabic(english_name) else f"{first_ar} {last_ar}".strip()

    if original_name:
        return translate_product_text(original_name)

    return ""
