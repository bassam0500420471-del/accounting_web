
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from zatca.models import (
    ZatcaSettings,
    ZatcaEnvironmentSettings,
)

from zatca.services.onboarding import start_onboarding


@login_required
def settings_view(request):

    company = request.company

    # الإعدادات العامة التي تحدد البيئة المختارة
    legacy_settings, created = (
        ZatcaSettings.objects.get_or_create(
            company=company
        )
    )

    # سجل بيانات البيئة المختارة بشكل مستقل
    zatca_settings, created = (
        ZatcaEnvironmentSettings.objects.get_or_create(
            company=company,
            environment=legacy_settings.environment,
        )
    )

    if request.method == "POST":

        action = request.POST.get("action")

        # منع الاتصال بالهيئة مؤقتاً
        # المسموح حالياً هو إنشاء ملفات CSR محلياً فقط
        if action in {
            "complete_compliance",
            "complete_production",
        }:
            messages.error(
                request,
                "الاتصال بالهيئة وإصدار الشهادات متوقف مؤقتاً. "
                "المتاح حالياً هو إنشاء ملفات CSR محلياً فقط."
            )

            return redirect("zatca:settings")

        # =========================================================
        # حفظ إعدادات ZATCA
        # =========================================================

        if action == "save":

            environment = request.POST.get("environment")

            if environment not in {
                "sandbox",
                "simulation",
                "production",
            }:

                messages.error(
                    request,
                    "بيئة العمل غير صحيحة."
                )

            else:

                # حفظ البيئة المختارة في الإعدادات العامة
                legacy_settings.environment = environment
                legacy_settings.save(
                    update_fields=["environment", "updated_at"]
                )

                # الحصول على سجل البيئة المختارة
                zatca_settings, created = (
                    ZatcaEnvironmentSettings.objects.get_or_create(
                        company=company,
                        environment=environment,
                    )
                )

                # منع تفعيل الربط مؤقتاً في جميع البيئات
                requested_active = (
                    request.POST.get("is_active") == "on"
                )

                zatca_settings.is_enabled = False

                zatca_settings.save(
                    update_fields=["is_enabled", "updated_at"]
                )

                if requested_active:
                    messages.warning(
                        request,
                        "تم حفظ البيئة، لكن تفعيل الربط متوقف مؤقتاً. "
                        "يمكن إنشاء ملفات CSR محلياً فقط."
                    )
                else:
                    messages.success(
                        request,
                        "تم حفظ إعدادات البيئة بنجاح."
                    )

        # =========================================================
        # بدء التسجيل وإنشاء ملفات CSR محلياً
        # =========================================================

        elif action == "start_onboarding":

            try:

                zatca_settings = start_onboarding(
                    company
                )

                messages.success(
                    request,
                    "تم إنشاء المفاتيح وملف CSR محلياً بنجاح."
                )

            except Exception as e:

                messages.error(
                    request,
                    f"تعذر إنشاء ملفات CSR: {str(e)}"
                )

        return redirect("zatca:settings")

    context = {
        "company": company,
        "zatca_settings": zatca_settings,
    }

    return render(
        request,
        "zatca/settings.html",
        context,
    )
