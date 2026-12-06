
from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.utils.translation import gettext as _

# استيراد موديل Company الرئيسي وفورم التحديث الخاص به
from .models import Company
from .forms import CompanySettingsUpdateForm


# 1- شاشة التسجيل الأولي
def register_company(request):
    # التسجيل الأولي يتم عبر تطبيق accounts
    pass


# 2- مساعد جلب الشركة للمستخدم الحالي
def get_user_company(request):
    user = getattr(request, "user", None)

    if not user or not user.is_authenticated:
        return None

    profile = getattr(user, "profile", None)
    company = getattr(profile, "company", None) if profile else None

    return company


# 3- شاشة عرض وتعديل إعدادات معلومات الشركة
@login_required
def company_settings(request):
    company = get_user_company(request)

    if not company:
        messages.error(
            request,
            _("Your account is not associated with any company. Please register a company account or contact the system administrator.")
        )
        return redirect("dashboard:index")

    company_info = company

    if request.method == "POST":
        form = CompanySettingsUpdateForm(
            request.POST,
            request.FILES,
            instance=company_info
        )

        if form.is_valid():
            form.save()

            messages.success(
                request,
                _("Company information saved successfully")
            )

            return redirect("company_settings")

        else:
            messages.error(
                request,
                _("Saving failed, please review the errors shown.")
            )

    else:
        form = CompanySettingsUpdateForm(
            instance=company_info
        )

    return render(
        request,
        "company/settings.html",
        {
            "form": form,
            "company_info": company_info
        }
    )
