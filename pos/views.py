from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.db.models import Max, Sum

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import json
import qrcode
import base64

from io import BytesIO

from products.models import Product, Category
from products.services_stock import apply_stock_movement
from pos.models import Invoice, InvoiceItem, Payment, PaymentMethod
from sales.models import ReturnInvoice, ReturnItem
from customers.models import Customer
from accounting.models import Account, JournalEntry, JournalLine

from accounting.services.journal_service import create_sales_journal
from accounting.views.account_views import generate_next_child_code

print("===== POS VIEWS LOADED =====")


# =========================================================
# تحديد الشركة الحالية
# =========================================================
def _get_company(request):

    user = getattr(request, "user", None)

    if not user or not user.is_authenticated:
        raise PermissionDenied("Not authenticated")

    profile = getattr(user, "profile", None)
    company = getattr(profile, "company", None)

    if not company:
        raise PermissionDenied("No company assigned")

    return company


# =========================================================
# هل الشركة لديها رقم ضريبي؟
# =========================================================
def _has_tax_number(company):

    return bool(
        str(
            getattr(company, "vat_no", "") or ""
        ).strip()
    )


# =========================================================
# تجهيز حسابات شجرة الحسابات
# =========================================================

def _get_payment_parent_accounts(company):
    """
    عرض الحسابات النشطة بترتيب الشجرة المحاسبية:
    الحساب الرئيسي ثم أبناؤه، مع إظهار مستوى كل حساب.
    """
    accounts = list(
        Account.objects.filter(
            company=company,
            is_active=True,
        ).order_by("code", "id")
    )

    accounts_by_id = {account.id: account for account in accounts}
    children_by_parent = {}

    for account in accounts:
        children_by_parent.setdefault(account.parent_id, []).append(account)

    ordered_accounts = []
    visited = set()

    def add_branch(account, level):
        if account.id in visited:
            return

        visited.add(account.id)
        account.display_name = (
            ("　　" * level)
            + f"{account.code or 'بلا رقم'} - {account.name}"
        )
        ordered_accounts.append(account)

        for child in children_by_parent.get(account.id, []):
            add_branch(child, level + 1)

    # عرض الحسابات الرئيسية أولًا، ثم كل فرع تحت أبيه.
    roots = [
        account
        for account in accounts
        if account.parent_id not in accounts_by_id
    ]

    for account in roots:
        add_branch(account, 0)

    # إظهار أي حساب متبقٍ بدل إخفائه إذا كانت علاقته بالأب غير سليمة.
    for account in accounts:
        if account.id not in visited:
            add_branch(account, 0)

    return ordered_accounts

# =========================================================
# إنشاء QR Code للفاتورة
# =========================================================
def _generate_invoice_qr(invoice, tax_amount=None):

    if tax_amount is None:

        tax_amount = Decimal("0.00")

        for item in invoice.items.all():

            price = Decimal(
                str(item.price or 0)
            )

            quantity = Decimal(
                str(item.quantity or 0)
            )

            discount = Decimal(
                str(item.discount or 0)
            )

            tax = Decimal(
                str(item.tax or 0)
            )

            line_total = price * quantity

            discount_value = (
                discount * quantity
            )

            after_discount = (
                line_total - discount_value
            )

            tax_amount += (
                after_discount
                * tax
                / Decimal("100")
            )

    qr_text = f"""
اسم الشركة: {invoice.company.name}
الرقم الضريبي: {getattr(invoice.company, "vat_no", "") or ""}
رقم الفاتورة: POS-{invoice.invoice_no}
التاريخ: {invoice.created_at.strftime("%Y-%m-%d %H:%M")}
إجمالي الفاتورة: {invoice.total}
قيمة الضريبة: {tax_amount:.2f}
"""

    qr = qrcode.make(qr_text)

    buffer = BytesIO()

    qr.save(
        buffer,
        format="PNG"
    )

    qr_data = base64.b64encode(
        buffer.getvalue()
    ).decode()

    return f"data:image/png;base64,{qr_data}"


# =========================================================
# إنشاء قيد محاسبي لفاتورة POS
# =========================================================

# =========================================================
# إنشاء قيد محاسبي لفاتورة POS
# =========================================================
def create_pos_journal(invoice, payment):

    company = invoice.company
    ZERO = Decimal("0.00")
    HUNDRED = Decimal("100.00")

    if not payment.method:
        raise Exception("عملية الدفع غير مرتبطة بطريقة دفع")

    if not payment.method.account:
        raise Exception("طريقة الدفع غير مرتبطة بحساب محاسبي")

    # منع تكرار قيد الفاتورة
    if JournalEntry.objects.filter(
        company=company,
        source_type="pos_invoice",
        source_id=invoice.id
    ).exists():
        return None

    # حساب المبيعات والضريبة
    subtotal = ZERO
    vat_amount = ZERO

    for item in invoice.items.all():
        price = Decimal(str(item.price or 0))
        quantity = Decimal(str(item.quantity or 0))
        discount = Decimal(str(item.discount or 0))
        tax = (
            Decimal(str(item.tax or 0))
            if _has_tax_number(company)
            else ZERO
        )

        line_total = price * quantity

        if item.discount_type == "percent":
            discount_amount = line_total * discount / HUNDRED
        else:
            discount_amount = discount

        after_discount = max(ZERO, line_total - discount_amount)

        subtotal += after_discount
        vat_amount += after_discount * tax / HUNDRED

    subtotal = subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    vat_amount = vat_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    grand_total = (subtotal + vat_amount).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    paid_amount = Decimal(str(payment.amount or 0)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    if paid_amount <= ZERO:
        raise Exception("مبلغ الدفعة يجب أن يكون أكبر من صفر")

    if paid_amount > grand_total:
        raise Exception("مبلغ الدفعة أكبر من إجمالي الفاتورة")

    remaining_amount = (grand_total - paid_amount).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # حساب المبيعات
    sales_account = Account.objects.filter(
        company=company,
        code="4000"
    ).first()

    if not sales_account:
        raise Exception("حساب المبيعات 4000 غير موجود")

    # حساب الضريبة
    vat_account = Account.objects.filter(
        company=company,
        name__icontains="ضريبة القيمة المضافة"
    ).first()

    if vat_amount > ZERO and not vat_account:
        raise Exception("حساب ضريبة القيمة المضافة غير موجود")

    # حساب العميل للمبلغ الآجل
    customer_account = None

    if invoice.customer:
        customer_account = getattr(invoice.customer, "account", None)

    if remaining_amount > ZERO and not customer_account:
        raise Exception(
            "الفاتورة غير مسددة بالكامل، والعميل غير مرتبط بحساب محاسبي. "
            "يجب استخدام حساب العميل النقدي المرتبط بالشركة."
        )

    # رقم القيد التالي
    last_no = (
        JournalEntry.objects
        .filter(company=company)
        .aggregate(Max("entry_no"))
        .get("entry_no__max")
        or 0
    )

    # إنشاء رأس القيد
    entry = JournalEntry.objects.create(
        company=company,
        entry_no=last_no + 1,
        date=invoice.created_at.date(),
        description=f"قيد فاتورة POS رقم {invoice.invoice_no}",
        source_type="pos_invoice",
        source_id=invoice.id,
        posted=False
    )

    # مدين: المبلغ المدفوع
    JournalLine.objects.create(
        entry=entry,
        account=payment.method.account,
        debit=paid_amount,
        credit=ZERO
    )

    # مدين: المبلغ المتبقي على العميل
    if remaining_amount > ZERO:
        JournalLine.objects.create(
            entry=entry,
            account=customer_account,
            debit=remaining_amount,
            credit=ZERO
        )

    # دائن: المبيعات
    if subtotal > ZERO:
        JournalLine.objects.create(
            entry=entry,
            account=sales_account,
            debit=ZERO,
            credit=subtotal
        )

    # دائن: ضريبة القيمة المضافة
    if vat_amount > ZERO:
        JournalLine.objects.create(
            entry=entry,
            account=vat_account,
            debit=ZERO,
            credit=vat_amount
        )

    # التحقق من توازن القيد
    totals = JournalLine.objects.filter(entry=entry).aggregate(
        total_debit=Sum("debit"),
        total_credit=Sum("credit")
    )

    total_debit = totals["total_debit"] or ZERO
    total_credit = totals["total_credit"] or ZERO

    if total_debit != total_credit:
        raise Exception(
            f"القيد غير متوازن: المدين {total_debit}، "
            f"الدائن {total_credit}"
        )

    entry.posted = True
    entry.save(update_fields=["posted"])

    return entry

# =========================================================
# الصفحة الرئيسية POS
# =========================================================
def pos_view(request):

    company = _get_company(request)

    has_tax_number = _has_tax_number(company)

    # -----------------------------------------------------
    # المنتجات
    # -----------------------------------------------------
    from zatca.tax_rules import TAX_CATEGORIES

    products = Product.objects.filter(
        company=company
    )

    for product in products:

        tax_info = TAX_CATEGORIES.get(
            product.tax_category or ""
        )

        product.pos_tax_rate = (
            float(tax_info["rate"])
            if tax_info is not None
            else None
        )
    # -----------------------------------------------------
    # التصنيفات
    # -----------------------------------------------------
    categories = Category.objects.filter(
        products__company=company
    ).distinct()

    # -----------------------------------------------------
    # العملاء
    # -----------------------------------------------------
    customers = Customer.objects.filter(
        company=company
    )

    # -----------------------------------------------------
    # طرق الدفع
    # -----------------------------------------------------
    payment_methods = (
        PaymentMethod.objects
        .filter(company=company)
        .select_related("account")
        .order_by("name")
    )

    # -----------------------------------------------------
    # فواتير POS
    # -----------------------------------------------------
    invoices = (
        Invoice.objects
        .filter(company=company)
        .select_related(
            "customer",
            "created_by"
        )
        .order_by(
            "-created_at",
            "-id"
        )
    )

    # -----------------------------------------------------
    # حسابات شجرة الحسابات
    # -----------------------------------------------------
    payment_parent_accounts = (
        _get_payment_parent_accounts(company)
    )

    return render(
        request,
        "pos/pos.html",
        {
            "products": products,

            "categories": categories,

            "customers": customers,

            "payment_methods": payment_methods,

            "invoices": invoices,

            "payment_parent_accounts":
                payment_parent_accounts,

            "has_tax_number":
                has_tax_number,
        }
    )


# =========================================================
# حفظ فاتورة POS
# =========================================================
@csrf_exempt
def pos_save_invoice(request):

    company = _get_company(request)

    has_tax_number = _has_tax_number(company)

    if request.method != "POST":

        return JsonResponse(
            {
                "success": False,
                "error": "طريقة الطلب غير صحيحة"
            },
            status=400
        )

    try:

        data = json.loads(
            request.body
        )

        items = data.get(
            "items",
            []
        )

        invoice_id = data.get(
            "invoice_id"
        )

        is_final = bool(
            data.get(
                "final",
                False
            )
        )

        if not items:

            return JsonResponse(
                {
                    "success": False,
                    "error":
                        "لا يوجد عناصر في الفاتورة"
                }
            )

        total = Decimal("0.00")

        # =================================================
        # حساب إجمالي الفاتورة
        # =================================================
        from zatca.tax_rules import validate_tax_classification

        resolved_tax_data = []

        for item_data in items:

            product = get_object_or_404(
                Product,
                pk=int(item_data["product_id"]),
                company=company
            )

            tax_category = ""
            tax_exemption_reason_code = ""

            if has_tax_number:

                tax_data = validate_tax_classification(
                    category=product.tax_category,
                    reason_code=product.tax_exemption_reason_code,
                    allow_empty=True
                )

                tax_category = tax_data["category"]

                tax_exemption_reason_code = (
                    tax_data["reason_code"]
                )

                if tax_category:

                    tax = tax_data["rate"]

                else:

                    tax = Decimal(
                        str(item_data.get("tax", 0))
                    )

            else:

                tax = Decimal("0.00")

            resolved_tax_data.append({
                "product": product,
                "tax": tax,
                "tax_category": tax_category,
                "tax_exemption_reason_code": tax_exemption_reason_code,
            })

            price = Decimal(
                str(
                    item_data.get(
                        "price",
                        0
                    )
                )
            )

            quantity = Decimal(
                str(
                    item_data.get(
                        "quantity",
                        0
                    )
                )
            )

            discount = Decimal(
                str(
                    item_data.get(
                        "discount",
                        0
                    )
                )
            )


            line_total = (
                price * quantity
            )

            if (
                item_data.get(
                    "discount_type"
                )
                == "percent"
            ):

                discount_amount = (
                    line_total
                    * discount
                    / Decimal("100")
                )

            else:

                discount_amount = (
                    discount
                )

            after_discount = (
                line_total
                - discount_amount
            )

            # منع أن يصبح صافي السطر سالبًا
            if after_discount < Decimal("0.00"):

                after_discount = Decimal("0.00")

            tax_amount = (
                after_discount
                * tax
                / Decimal("100")
            )
            total += (
                after_discount
                + tax_amount
            )

        total = total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )


        # العميل
        customer = None

        customer_id = data.get("customer_id")

        if customer_id:
            customer = Customer.objects.filter(
                company=company,
                id=customer_id
            ).first()

            if not customer:
                return JsonResponse({
                    "success": False,
                    "error": "العميل المحدد غير موجود في الشركة الحالية."
                }, status=400)

        else:
            customer = Customer.objects.filter(
                company=company,
                name="عميل نقدي",
                account__isnull=False
            ).first()

            if not customer:
                return JsonResponse({
                    "success": False,
                    "error": "لا يوجد عميل نقدي مرتبط بحساب محاسبي للشركة الحالية."
                }, status=400)

        # =================================================
        # الحفظ داخل Transaction
        # =================================================
        with transaction.atomic():

            # -------------------------------------------------
            # تعديل فاتورة موجودة
            # -------------------------------------------------
            if invoice_id:

                invoice = get_object_or_404(

                    Invoice.objects.select_related(
                        "customer",
                        "created_by"
                    ),

                    pk=invoice_id,

                    company=company
                )

                invoice.total = total

                invoice.customer = customer

                invoice.is_draft = not is_final

                if not invoice.created_by:

                    invoice.created_by = request.user

                invoice.save()

                invoice.items.all().delete()

            # -------------------------------------------------
            # إنشاء فاتورة جديدة
            # -------------------------------------------------
            else:

                invoice = Invoice.objects.create(

                    company=company,

                    total=total,

                    customer=customer,

                    created_by=request.user,

                    is_draft=not is_final
                )

            invoice_items = []

            # =================================================
            # إنشاء عناصر الفاتورة
            # =================================================
            for item_data, resolved in zip(
                items, resolved_tax_data
            ):

                product = resolved["product"]

                tax = resolved["tax"]

                tax_category = resolved["tax_category"]

                tax_exemption_reason_code = (
                    resolved["tax_exemption_reason_code"]
                )
                quantity = Decimal(
                    str(
                        item_data.get(
                            "quantity",
                            0
                        )
                    )
                )

                price = Decimal(
                    str(
                        item_data.get(
                            "price",
                            0
                        )
                    )
                )

                discount = Decimal(
                    str(
                        item_data.get(
                            "discount",
                            0
                        )
                    )
                )

                discount_type = (
                    item_data.get(
                        "discount_type"
                    )
                    or "amount"
                )


                # -------------------------------------------------
                # خصم المخزون عند الحفظ النهائي فقط
                # -------------------------------------------------
                if is_final:

                    apply_stock_movement(
                        product=product,
                        qty_delta=-quantity,
                        move_type="SALE",
                        ref_app="pos",
                        ref_model="Invoice",
                        ref_id=invoice.id,
                        ref_no=f"POS-{invoice.invoice_no}",
                        note=f"خصم مخزون فاتورة نقاط البيع رقم POS-{invoice.invoice_no}",
                        user=request.user,
                    )

                invoice_items.append(

                    InvoiceItem(

                        invoice=invoice,

                        product=product,

                        quantity=quantity,

                        price=price,

                        discount=discount,

                        discount_type=discount_type,

                        tax=tax,

                        tax_category=tax_category,

                        tax_exemption_reason_code=(
                            tax_exemption_reason_code
                        )
                    )
                )

            InvoiceItem.objects.bulk_create(
                invoice_items
            )

        return JsonResponse(
            {
                "success": True,
                "invoice_id": invoice.id
            }
        )

    except Exception as e:

        print(
            "POS SAVE ERROR:",
            e
        )

        return JsonResponse(
            {
                "success": False,
                "error": str(e)
            },
            status=500
        )


def pos_user_invoices(request):
    if not request.user.is_authenticated:
        return JsonResponse(
            {"success": False, "invoices": []},
            status=401
        )

    company = _get_company(request)

    invoices = (
        Invoice.objects
        .filter(
            company=company,
            created_by=request.user
        )
        .select_related("customer")
        .order_by("-created_at", "-id")[:100]
    )

    results = []

    for invoice in invoices:
        results.append({
            "id": invoice.id,
            "total": str(invoice.total),
            "date": timezone.localtime(invoice.created_at).strftime("%Y-%m-%d %H:%M"),
            "customer": (
                str(invoice.customer)
                if invoice.customer else ""
            ),
        })

    return JsonResponse({
        "success": True,
        "invoices": results
    })

# =========================================================
# تعديل طريقة الدفع
# =========================================================
def edit_payment_method(
    request,
    invoice_id
):

    company = _get_company(request)

    invoice = get_object_or_404(

        Invoice.objects.select_related(
            "customer",
            "created_by"
        ),

        pk=invoice_id,

        company=company
    )

    payment_methods = (
        PaymentMethod.objects
        .filter(company=company)
        .select_related("account")
        .order_by("name")
    )

    current_payment = (
        invoice.payments
        .select_related("method")
        .order_by("-date")
        .first()
    )

    # =====================================================
    # POST
    # =====================================================
    if request.method == "POST":

        payment_method_id = request.POST.get(
            "payment_method"
        )

        if not payment_method_id:

            messages.error(
                request,
                "الرجاء اختيار طريقة الدفع"
            )

            return redirect(
                "pos:edit_payment_method",
                invoice_id=invoice.id
            )

        payment_method = (
            PaymentMethod.objects
            .filter(
                id=payment_method_id,
                company=company
            )
            .select_related("account")
            .first()
        )

        if not payment_method:

            messages.error(
                request,
                "طريقة الدفع غير صحيحة"
            )

            return redirect(
                "pos:edit_payment_method",
                invoice_id=invoice.id
            )

        if not payment_method.account:

            messages.error(
                request,
                "طريقة الدفع غير مرتبطة بحساب محاسبي"
            )

            return redirect(
                "pos:edit_payment_method",
                invoice_id=invoice.id
            )

        # -------------------------------------------------
        # إذا لم توجد دفعة
        # -------------------------------------------------
        if not current_payment:

            Payment.objects.create(

                invoice=invoice,

                amount=invoice.total,

                method=payment_method,

                date=timezone.now()
            )

        # -------------------------------------------------
        # تعديل الدفعة الحالية
        # -------------------------------------------------
        else:

            current_payment.method = (
                payment_method
            )

            current_payment.save(
                update_fields=["method"]
            )

        messages.success(
            request,
            "تم تعديل طريقة الدفع بنجاح"
        )

        return redirect(
            "pos:pos_invoice_view",
            pk=invoice.id
        )

    # =====================================================
    # GET
    # =====================================================
    return render(
        request,
        "pos/edit_payment_method.html",
        {
            "invoice": invoice,

            "payment_methods":
                payment_methods,

            "current_payment":
                current_payment,
        }
    )


# =========================================================
# صفحة السداد
# =========================================================
def payment_detail(
    request,
    invoice_id
):

    company = _get_company(request)

    # -----------------------------------------------------
    # جلب الفاتورة الخاصة بالشركة فقط
    # -----------------------------------------------------
    invoice = get_object_or_404(

        Invoice.objects.select_related(
            "customer",
            "created_by"
        ),

        pk=invoice_id,

        company=company
    )

    # -----------------------------------------------------
    # طرق الدفع
    # -----------------------------------------------------
    payment_methods = (
        PaymentMethod.objects
        .filter(company=company)
        .select_related("account")
        .order_by("name")
    )

    # -----------------------------------------------------
    # إجمالي الفاتورة
    # -----------------------------------------------------
    invoice_total = Decimal(
        str(
            invoice.total or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # -----------------------------------------------------
    # المدفوع سابقاً
    # -----------------------------------------------------
    total_paid_previous = sum(

        (
            Decimal(
                str(
                    payment.amount or 0
                )
            )
            for payment
            in invoice.payments.all()
        ),

        Decimal("0.00")
    )

    total_paid_previous = (
        total_paid_previous.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    # -----------------------------------------------------
    # المتبقي
    # -----------------------------------------------------
    remaining_before = (
        invoice_total
        - total_paid_previous
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    if remaining_before < Decimal("0.00"):

        remaining_before = Decimal(
            "0.00"
        )

    # =====================================================
    # POST
    # =====================================================
    if request.method == "POST":

        # -------------------------------------------------
        # المبلغ المدفوع
        # -------------------------------------------------
        paid_amount_str = str(
            request.POST.get(
                "paid_amount",
                str(remaining_before)
            ) or ""
        ).strip()

        # -------------------------------------------------
        # قبول الفاصلة أو النقطة
        # مثال:
        # 500,50
        # 500.50
        # -------------------------------------------------
        paid_amount_str = (
            paid_amount_str
            .replace(",", ".")
        )

        try:

            paid_amount = Decimal(
                paid_amount_str
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

        except (
            InvalidOperation,
            ValueError,
            TypeError
        ):

            paid_amount = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # منع السالب
        # -------------------------------------------------
        if paid_amount < Decimal("0.00"):

            paid_amount = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # الخصم
        # -------------------------------------------------
        discount_value_str = str(
            request.POST.get(
                "discount_value",
                "0"
            ) or ""
        ).strip()

        discount_value_str = (
            discount_value_str
            .replace(",", ".")
        )

        try:

            discount_value = Decimal(
                discount_value_str
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

        except (
            InvalidOperation,
            ValueError,
            TypeError
        ):

            discount_value = Decimal(
                "0.00"
            )

        if discount_value < Decimal("0.00"):

            discount_value = Decimal(
                "0.00"
            )

        discount_type = request.POST.get(
            "discount_type",
            "percentage"
        )

        # -------------------------------------------------
        # حساب الخصم
        # -------------------------------------------------
        if discount_type == "percentage":

            discount_amount = (
                invoice_total
                * discount_value
                / Decimal("100")
            )

        else:

            discount_amount = (
                discount_value
            )

        # -------------------------------------------------
        # منع الخصم أكبر من قيمة الفاتورة
        # -------------------------------------------------
        if discount_amount > invoice_total:

            discount_amount = invoice_total

        discount_amount = (
            discount_amount.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        total_after_discount = (
            invoice_total
            - discount_amount
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        # -------------------------------------------------
        # المتبقي الحقيقي بعد الخصم
        # -------------------------------------------------
        remaining_before = (
            total_after_discount
            - total_paid_previous
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if remaining_before < Decimal("0.00"):

            remaining_before = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # منع دفع صفر
        # -------------------------------------------------
        if paid_amount <= Decimal("0.00"):

            return render(
                request,
                "pos/payment_detail.html",
                {
                    "invoice": invoice,

                    "invoice_total":
                        invoice_total,

                    "total_paid":
                        total_paid_previous,

                    "paid_amount":
                        paid_amount,

                    "paid":
                        paid_amount,

                    "remaining":
                        remaining_before,

                    "remaining_amount":
                        remaining_before,

                    "payment_methods":
                        payment_methods,

                    "payment_parent_accounts":
                        _get_payment_parent_accounts(
                            company
                        ),

                    "today":
                        timezone.now().date(),

                    "discount_value":
                        discount_value,

                    "discount_type":
                        discount_type,

                    "discount_amount":
                        discount_amount,

                    "total_after_discount":
                        total_after_discount,

                    "error":
                        "يرجى إدخال مبلغ دفع أكبر من صفر",
                }
            )

        # -------------------------------------------------
        # منع الدفع أكبر من المتبقي
        # -------------------------------------------------
        if paid_amount > remaining_before:

            return render(
                request,
                "pos/payment_detail.html",
                {
                    "invoice": invoice,

                    "invoice_total":
                        invoice_total,

                    "total_paid":
                        total_paid_previous,

                    "paid_amount":
                        paid_amount,

                    "paid":
                        paid_amount,

                    "remaining":
                        remaining_before,

                    "remaining_amount":
                        remaining_before,

                    "payment_methods":
                        payment_methods,

                    "payment_parent_accounts":
                        _get_payment_parent_accounts(
                            company
                        ),

                    "today":
                        timezone.now().date(),

                    "discount_value":
                        discount_value,

                    "discount_type":
                        discount_type,

                    "discount_amount":
                        discount_amount,

                    "total_after_discount":
                        total_after_discount,

                    "error":
                        (
                            "المبلغ المدفوع لا يمكن أن يتجاوز "
                            f"المتبقي {remaining_before:.2f}"
                        ),
                }
            )

        # -------------------------------------------------
        # طريقة الدفع
        # -------------------------------------------------
        payment_method_id = request.POST.get(
            "payment_method"
        )

        if not payment_method_id:

            return render(
                request,
                "pos/payment_detail.html",
                {
                    "invoice": invoice,

                    "invoice_total":
                        invoice_total,

                    "total_paid":
                        total_paid_previous,

                    "paid_amount":
                        paid_amount,

                    "paid":
                        paid_amount,

                    "remaining":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "remaining_amount":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "payment_methods":
                        payment_methods,

                    "payment_parent_accounts":
                        _get_payment_parent_accounts(
                            company
                        ),

                    "today":
                        timezone.now().date(),

                    "discount_value":
                        discount_value,

                    "discount_type":
                        discount_type,

                    "discount_amount":
                        discount_amount,

                    "total_after_discount":
                        total_after_discount,

                    "error":
                        "يرجى اختيار طريقة الدفع",
                }
            )

        # -------------------------------------------------
        # جلب طريقة الدفع
        # -------------------------------------------------
        payment_method = (
            PaymentMethod.objects
            .filter(
                pk=payment_method_id,
                company=company
            )
            .select_related("account")
            .first()
        )

        if not payment_method:

            return render(
                request,
                "pos/payment_detail.html",
                {
                    "invoice": invoice,

                    "invoice_total":
                        invoice_total,

                    "total_paid":
                        total_paid_previous,

                    "paid_amount":
                        paid_amount,

                    "paid":
                        paid_amount,

                    "remaining":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "remaining_amount":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "payment_methods":
                        payment_methods,

                    "payment_parent_accounts":
                        _get_payment_parent_accounts(
                            company
                        ),

                    "today":
                        timezone.now().date(),

                    "discount_value":
                        discount_value,

                    "discount_type":
                        discount_type,

                    "discount_amount":
                        discount_amount,

                    "total_after_discount":
                        total_after_discount,

                    "error":
                        "طريقة الدفع غير صحيحة",
                }
            )

        # -------------------------------------------------
        # الحساب المحاسبي
        # -------------------------------------------------
        if not payment_method.account:

            return render(
                request,
                "pos/payment_detail.html",
                {
                    "invoice": invoice,

                    "invoice_total":
                        invoice_total,

                    "total_paid":
                        total_paid_previous,

                    "paid_amount":
                        paid_amount,

                    "paid":
                        paid_amount,

                    "remaining":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "remaining_amount":
                        (
                            remaining_before
                            - paid_amount
                        ),

                    "payment_methods":
                        payment_methods,

                    "payment_parent_accounts":
                        _get_payment_parent_accounts(
                            company
                        ),

                    "today":
                        timezone.now().date(),

                    "discount_value":
                        discount_value,

                    "discount_type":
                        discount_type,

                    "discount_amount":
                        discount_amount,

                    "total_after_discount":
                        total_after_discount,

                    "error":
                        "طريقة الدفع غير مرتبطة بحساب محاسبي",
                }
            )

        # =================================================
        # إنشاء الدفعة
        # =================================================
        with transaction.atomic():

            payment = Payment.objects.create(

                invoice=invoice,

                amount=paid_amount,

                method=payment_method,

                date=timezone.now()
            )

            # -------------------------------------------------
            # تحويل الفاتورة إلى نهائية
            # -------------------------------------------------
            invoice.is_draft = False

            invoice.save(
                update_fields=[
                    "is_draft"
                ]
            )

            # -------------------------------------------------
            # القيد المحاسبي
            # -------------------------------------------------
            create_pos_journal(
                invoice,
                payment
            )

        # =================================================
        # إعادة تحميل الفاتورة
        # =================================================
        invoice.refresh_from_db()

        # =================================================
        # المدفوع بعد العملية
        # =================================================
        total_paid_after = sum(

            (
                Decimal(
                    str(
                        p.amount or 0
                    )
                )
                for p
                in invoice.payments.all()
            ),

            Decimal("0.00")
        )

        total_paid_after = (
            total_paid_after.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        # =================================================
        # المتبقي بعد الدفع
        # =================================================
        remaining_after = (
            total_after_discount
            - total_paid_after
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if remaining_after < Decimal("0.00"):

            remaining_after = Decimal(
                "0.00"
            )

        # =================================================
        # صفحة نجاح السداد
        # =================================================
        return render(
            request,
            "pos/payment_success.html",
            {
                "invoice":
                    invoice,

                "payment":
                    payment,

                "invoice_total":
                    invoice_total,

                "total_paid":
                    total_paid_after,

                "paid_amount":
                    paid_amount,

                "paid":
                    paid_amount,

                "remaining":
                    remaining_after,

                "remaining_amount":
                    remaining_after,

                "status":
                    invoice.payment_status,

                "payment_date":
                    payment.date,

                "discount_value":
                    discount_value,

                "discount_type":
                    discount_type,

                "discount_amount":
                    discount_amount,

                "total_after_discount":
                    total_after_discount,
            }
        )

    # =====================================================
    # GET
    # =====================================================
    payment_parent_accounts = (
        _get_payment_parent_accounts(
            company
        )
    )

    # -----------------------------------------------------
    # المبلغ الافتراضي = المتبقي
    # -----------------------------------------------------
    default_paid_amount = (
        remaining_before
    )

    return render(
        request,
        "pos/payment_detail.html",
        {
            "invoice":
                invoice,

            "invoice_total":
                invoice_total,

            "total_paid":
                total_paid_previous,

            "paid_amount":
                default_paid_amount,

            "paid":
                default_paid_amount,

            "remaining":
                remaining_before,

            "remaining_amount":
                remaining_before,

            "payment_methods":
                payment_methods,

            "payment_parent_accounts":
                payment_parent_accounts,

            "today":
                timezone.now().date(),

            "discount_value":
                Decimal("0.00"),

            "discount_type":
                "percentage",

            "discount_amount":
                Decimal("0.00"),

            "total_after_discount":
                invoice_total,
        }
    )


# =========================================================
# إضافة وسيلة دفع جديدة AJAX
# =========================================================
@csrf_exempt
def add_payment_method(request):

    company = _get_company(request)

    if request.method != "POST":
        return JsonResponse(
            {
                "success": False,
                "error": "طريقة الطلب غير صحيحة"
            },
            status=400
        )

    try:
        data = json.loads(request.body)

        name = str(data.get("name", "")).strip()
        parent_id = data.get("parent_id")

        if not name:
            return JsonResponse({
                "success": False,
                "error": "اسم طريقة الدفع مطلوب"
            })

        if not parent_id:
            return JsonResponse({
                "success": False,
                "error": "اختر الحساب الأب"
            })

        parent_account = get_object_or_404(
            Account,
            id=parent_id,
            company=company,
            is_active=True
        )

        if PaymentMethod.objects.filter(
            company=company,
            name=name
        ).exists():
            return JsonResponse({
                "success": False,
                "error": "طريقة الدفع موجودة بالفعل"
            })

        with transaction.atomic():

            # إنشاء رقم جديد وفق قاعدة ترقيم الحسابات الحالية
            new_code = generate_next_child_code(
                parent_account,
                company
            )

            # حماية إضافية من تكرار رقم الحساب
            if Account.objects.filter(
                company=company,
                code=new_code
            ).exists():
                return JsonResponse({
                    "success": False,
                    "error": (
                        f"رقم الحساب {new_code} مستخدم بالفعل. "
                        "لم يتم إنشاء طريقة الدفع."
                    )
                }, status=409)

            # إنشاء الحساب الجديد مع وراثة بياناته المحاسبية
            payment_account = Account.objects.create(
                company=company,
                code=new_code,
                name=name,
                parent=parent_account,
                account_type=parent_account.account_type,
                nature=parent_account.nature,
                is_group=False,
                is_active=True,
                is_payment_method=True
            )

            # ربط طريقة الدفع بالحساب المحاسبي
            method = PaymentMethod.objects.create(
                company=company,
                name=name,
                account=payment_account
            )

        return JsonResponse({
            "success": True,
            "id": method.id,
            "name": method.name,
            "account_id": payment_account.id,
            "account_code": payment_account.code,
        })

    except Exception as e:
        print("ADD PAYMENT METHOD ERROR:", e)

        return JsonResponse({
            "success": False,
            "error": str(e)
        }, status=500)
# =========================================================
# قائمة طرق الدفع
# =========================================================
def payment_methods_list(request):
    company = _get_company(request)

    payment_methods = (
        PaymentMethod.objects
        .filter(company=company)
        .select_related("account", "account__parent")
        .order_by("name", "id")
    )

    return render(
        request,
        "pos/payment_methods.html",
        {
            "page_mode": "list",
            "payment_methods": payment_methods,
        }
    )


# =========================================================
# عرض تفاصيل طريقة الدفع
# =========================================================
def payment_method_detail(request, pk):
    company = _get_company(request)

    payment_method = get_object_or_404(
        PaymentMethod.objects.select_related(
            "account",
            "account__parent",
        ),
        pk=pk,
        company=company,
    )

    return render(
        request,
        "pos/payment_methods.html",
        {
            "page_mode": "detail",
            "payment_method": payment_method,
        }
    )


# =========================================================
# تعديل طريقة الدفع
# =========================================================
def payment_method_edit(request, pk):
    company = _get_company(request)

    payment_method = get_object_or_404(
        PaymentMethod.objects.select_related("account"),
        pk=pk,
        company=company,
    )

    if request.method == "POST":
        name = request.POST.get("name", "").strip()

        if not name:
            messages.error(request, "يرجى إدخال اسم طريقة الدفع.")
        elif PaymentMethod.objects.filter(
            company=company,
            name=name,
        ).exclude(pk=payment_method.pk).exists():
            messages.error(request, "اسم طريقة الدفع مستخدم بالفعل.")
        else:
            with transaction.atomic():
                payment_method.name = name
                payment_method.save(update_fields=["name"])

                # مزامنة اسم الحساب المرتبط، دون تغيير الحساب نفسه.
                if payment_method.account:
                    payment_method.account.name = name
                    payment_method.account.save(
                        update_fields=["name"]
                    )

            messages.success(request, "تم تعديل طريقة الدفع بنجاح.")
            return redirect("pos:payment_methods_list")

    return render(
        request,
        "pos/payment_methods.html",
        {
            "page_mode": "edit",
            "payment_method": payment_method,
        }
    )


# =========================================================
# حذف طريقة الدفع بأمان
# =========================================================
def payment_method_delete(request, pk):
    company = _get_company(request)

    payment_method = get_object_or_404(
        PaymentMethod.objects.select_related("account"),
        pk=pk,
        company=company,
    )

    if request.method != "POST":
        return redirect("pos:payment_methods_list")

    account = payment_method.account

    # لا نحذف طريقة دفع مستخدمة في دفعات سابقة.
    if Payment.objects.filter(method=payment_method).exists():
        messages.error(
            request,
            "لا يمكن حذف طريقة الدفع لأنها مرتبطة بدفعات سابقة."
        )
        return redirect("pos:payment_methods_list")

    if account:
        # لا نحذف الحساب إذا استُخدم في قيود محاسبية.
        if JournalLine.objects.filter(account=account).exists():
            messages.error(
                request,
                "لا يمكن حذف طريقة الدفع لأن حسابها مرتبط بقيود محاسبية."
            )
            return redirect("pos:payment_methods_list")

        # لا نحذف حسابًا له حسابات فرعية.
        if Account.objects.filter(parent=account).exists():
            messages.error(
                request,
                "لا يمكن حذف طريقة الدفع لأن حسابها يحتوي على حسابات فرعية."
            )
            return redirect("pos:payment_methods_list")

    try:
        with transaction.atomic():
            payment_method.delete()

            # حذف الحساب المرتبط فقط بعد التحقق من عدم استخدامه.
            if account:
                account.delete()

        messages.success(request, "تم حذف طريقة الدفع بنجاح.")

    except Exception:
        messages.error(
            request,
            "تعذر الحذف لأن الحساب مرتبط ببيانات محاسبية أخرى."
        )

    return redirect("pos:payment_methods_list")
# =========================================================
# عرض فاتورة POS
# =========================================================
def pos_invoice_view(
    request,
    pk
):

    company = _get_company(request)

    # -----------------------------------------------------
    # هل الشركة لديها رقم ضريبي؟
    # -----------------------------------------------------
    has_tax_number = _has_tax_number(
        company
    )

    invoice = get_object_or_404(

        Invoice.objects.select_related(
            "customer",
            "created_by"
        ),

        pk=pk,

        company=company
    )

    items = (
        invoice.items
        .select_related("product")
        .all()
    )

    # =====================================================
    # تجهيز أصناف الفاتورة للعرض
    # =====================================================

    print_items = []

    subtotal_before_tax = Decimal(
        "0.00"
    )

    discount_total = Decimal(
        "0.00"
    )

    tax_amount = Decimal(
        "0.00"
    )

    for item in items:

        price = Decimal(
            str(item.price or 0)
        )

        quantity = Decimal(
            str(item.quantity or 0)
        )

        discount = Decimal(
            str(item.discount or 0)
        )

        tax = Decimal(
            str(item.tax or 0)
        )

        # -------------------------------------------------
        # إجمالي السطر قبل الخصم
        # -------------------------------------------------
        line_total = (
            price * quantity
        )

        # -------------------------------------------------
        # قيمة الخصم
        # -------------------------------------------------
        discount_value = (
            discount * quantity
        )

        # -------------------------------------------------
        # بعد الخصم وقبل الضريبة
        # -------------------------------------------------
        before_tax = (
            line_total
            - discount_value
        )

        if before_tax < Decimal("0.00"):

            before_tax = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # حساب الضريبة فقط إذا كان للشركة رقم ضريبي
        # -------------------------------------------------
        if has_tax_number:

            tax_value = (
                before_tax
                * tax
                / Decimal("100")
            )

        else:

            tax_value = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # إجمالي الصنف
        # -------------------------------------------------
        item_total = (
            before_tax
            + tax_value
        )

        # =================================================
        # تقريب القيم إلى منزلتين عشريتين
        # =================================================

        quantity = quantity.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        price = price.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        before_tax = before_tax.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        discount_value = discount_value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        tax_value = tax_value.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        item_total = item_total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        # =================================================
        # تجهيز الصنف للقالب
        # =================================================

        print_items.append(
            {
                "product_name":
                    (
                        item.product.name
                        if item.product
                        else "صنف"
                    ),

                "quantity":
                    quantity,

                "price":
                    price,

                "before_tax":
                    before_tax,

                "tax":
                    tax_value,

                "total":
                    item_total,
            }
        )

        # =================================================
        # تحديث المجاميع
        # =================================================

        subtotal_before_tax += (
            before_tax
        )

        discount_total += (
            discount_value
        )

        tax_amount += (
            tax_value
        )

    # =====================================================
    # تقريب المجاميع
    # =====================================================

    subtotal_before_tax = (
        subtotal_before_tax.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    discount_total = (
        discount_total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    tax_amount = (
        tax_amount.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    # =====================================================
    # إجمالي الفاتورة
    # =====================================================

    grand_total = Decimal(
        str(
            invoice.total or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # المدفوع
    # =====================================================

    total_paid = Decimal(
        str(
            invoice.paid_amount or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # المتبقي
    # =====================================================

    remaining = Decimal(
        str(
            invoice.remaining_amount or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # QR Code
    # =====================================================

    qr_code = _generate_invoice_qr(
        invoice,
        tax_amount
    )

    # =====================================================
    # إرسال البيانات إلى صفحة العرض
    # =====================================================

    return render(
        request,
        "pos/invoice_view.html",
        {
            "invoice":
                invoice,

            "items":
                items,

            "print_items":
                print_items,

            "has_tax_number":
                has_tax_number,

            "subtotal":
                subtotal_before_tax,

            "subtotal_before_tax":
                subtotal_before_tax,

            "discount_total":
                discount_total,

            "tax_amount":
                tax_amount,

            "grand_total":
                grand_total,

            "total_paid":
                total_paid,

            "remaining":
                remaining,

            "qr_code":
                qr_code,

            "auto_print":
                False,
        }
    )
# =========================================================
# عرض فاتورة POS داخل النافذة المنبثقة
# =========================================================
def pos_invoice_modal(
    request,
    pk
):

    company = _get_company(request)

    # -----------------------------------------------------
    # هل الشركة لديها رقم ضريبي؟
    # -----------------------------------------------------
    has_tax_number = _has_tax_number(
        company
    )

    invoice = get_object_or_404(

        Invoice.objects.select_related(
            "customer",
            "created_by"
        ),

        pk=pk,

        company=company
    )

    items = (
        invoice.items
        .select_related("product")
        .all()
    )

    # =====================================================
    # حساب المجاميع
    # =====================================================

    subtotal = Decimal(
        "0.00"
    )

    discount_total = Decimal(
        "0.00"
    )

    tax_amount = Decimal(
        "0.00"
    )

    for item in items:

        price = Decimal(
            str(item.price or 0)
        )

        quantity = Decimal(
            str(item.quantity or 0)
        )

        discount = Decimal(
            str(item.discount or 0)
        )

        tax = Decimal(
            str(item.tax or 0)
        )

        line_total = (
            price * quantity
        )

        discount_value = (
            discount * quantity
        )

        before_tax = (
            line_total
            - discount_value
        )

        if before_tax < Decimal("0.00"):

            before_tax = Decimal(
                "0.00"
            )

        # -------------------------------------------------
        # الضريبة فقط إذا كان للشركة رقم ضريبي
        # -------------------------------------------------
        if has_tax_number:

            tax_value = (
                before_tax
                * tax
                / Decimal("100")
            )

        else:

            tax_value = Decimal(
                "0.00"
            )

        subtotal += before_tax

        discount_total += (
            discount_value
        )

        tax_amount += (
            tax_value
        )

    # =====================================================
    # تقريب المجاميع
    # =====================================================

    subtotal = subtotal.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    discount_total = (
        discount_total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    tax_amount = tax_amount.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # QR
    # =====================================================

    qr_code = _generate_invoice_qr(
        invoice,
        tax_amount
    )

    # =====================================================
    # عرض النافذة المنبثقة
    # =====================================================

    return render(
        request,
        "pos/invoice_modal.html",
        {
            "invoice":
                invoice,

            "items":
                items,

            "subtotal":
                subtotal,

            "discount_total":
                discount_total,

            "tax_amount":
                tax_amount,

            "total_paid":
                invoice.paid_amount,

            "remaining":
                invoice.remaining_amount,

            "qr_code":
                qr_code,

            "has_tax_number":
                has_tax_number,
        }
    )
# =========================================================
# طباعة فاتورة POS
# =========================================================
def pos_invoice_print(
    request,
    pk
):

    company = _get_company(
        request
    )

    # =====================================================
    # حالة التسجيل الضريبي
    # المصدر الوحيد: Company.vat_no
    # =====================================================
    has_tax_number = _has_tax_number(
        company
    )

    # =====================================================
    # جلب الفاتورة
    # =====================================================
    invoice = get_object_or_404(

        Invoice.objects
        .select_related(
            "company",
            "customer",
            "created_by"
        ),

        pk=pk,

        company=company
    )

    # =====================================================
    # جلب الأصناف مباشرة من InvoiceItem
    # =====================================================
    items = list(

        InvoiceItem.objects
        .filter(
            invoice_id=invoice.id
        )
        .select_related(
            "product"
        )
        .order_by(
            "id"
        )
    )

    # =====================================================
    # الثوابت
    # =====================================================
    ZERO = Decimal(
        "0.00"
    )

    HUNDRED = Decimal(
        "100.00"
    )

    # =====================================================
    # المجاميع
    # =====================================================
    subtotal = ZERO

    discount_total = ZERO

    subtotal_before_tax = ZERO

    tax_amount = ZERO

    calculated_grand_total = ZERO

    # =====================================================
    # بيانات الأصناف للطباعة
    # =====================================================
    print_items = []

    # =====================================================
    # تجهيز الأصناف
    # =====================================================
    for item in items:

        # -------------------------------------------------
        # السعر
        # -------------------------------------------------
        price = Decimal(
            str(
                item.price or 0
            )
        )

        # -------------------------------------------------
        # الكمية
        # -------------------------------------------------
        quantity = Decimal(
            str(
                item.quantity or 0
            )
        )

        # -------------------------------------------------
        # الخصم
        # -------------------------------------------------
        discount = Decimal(
            str(
                item.discount or 0
            )
        )

        # -------------------------------------------------
        # الضريبة
        # -------------------------------------------------
        if has_tax_number:

            tax_rate = Decimal(
                str(
                    item.tax or 0
                )
            )

        else:

            tax_rate = ZERO

        # -------------------------------------------------
        # إجمالي الصنف قبل الخصم
        # -------------------------------------------------
        line_subtotal = (
            price
            * quantity
        )

        # -------------------------------------------------
        # قيمة الخصم
        # -------------------------------------------------
        discount_value = (
            discount
            * quantity
        )

        # -------------------------------------------------
        # القيمة قبل الضريبة
        # -------------------------------------------------
        line_before_tax = (
            line_subtotal
            - discount_value
        )

        if line_before_tax < ZERO:

            line_before_tax = ZERO

        # -------------------------------------------------
        # قيمة الضريبة
        # -------------------------------------------------
        if has_tax_number:

            line_tax = (
                line_before_tax
                * tax_rate
                / HUNDRED
            )

        else:

            line_tax = ZERO

        # -------------------------------------------------
        # إجمالي الصنف بعد الضريبة
        # -------------------------------------------------
        line_total = (
            line_before_tax
            + line_tax
        )

        # -------------------------------------------------
        # التقريب
        # -------------------------------------------------
        price = price.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        quantity = quantity.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        line_subtotal = (
            line_subtotal.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        discount_value = (
            discount_value.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        line_before_tax = (
            line_before_tax.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        tax_rate = tax_rate.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        line_tax = (
            line_tax.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        line_total = (
            line_total.quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
        )

        # -------------------------------------------------
        # اسم المنتج
        # -------------------------------------------------
        if item.product:

            product_name = str(
                getattr(
                    item.product,
                    "name",
                    ""
                )
                or "صنف"
            )

        else:

            product_name = "صنف"

        # -------------------------------------------------
        # إضافة الصنف للطباعة
        # -------------------------------------------------
        print_items.append(
            {
                "product_name":
                    product_name,

                "quantity":
                    quantity,

                "price":
                    price,

                "subtotal":
                    line_subtotal,

                "discount":
                    discount_value,

                "before_tax":
                    line_before_tax,

                "tax_rate":
                    tax_rate,

                "tax":
                    line_tax,

                "total":
                    line_total,
            }
        )

        # -------------------------------------------------
        # تحديث المجاميع
        # -------------------------------------------------
        subtotal += line_subtotal

        discount_total += (
            discount_value
        )

        subtotal_before_tax += (
            line_before_tax
        )

        tax_amount += (
            line_tax
        )

        calculated_grand_total += (
            line_total
        )

    # =====================================================
    # تقريب المجاميع المحسوبة
    # =====================================================
    subtotal = subtotal.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    discount_total = (
        discount_total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    subtotal_before_tax = (
        subtotal_before_tax.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    tax_amount = tax_amount.quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    calculated_grand_total = (
        calculated_grand_total.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )
    )

    # =====================================================
    # الإجمالي المحفوظ في الفاتورة
    # =====================================================
    saved_grand_total = Decimal(
        str(
            invoice.total or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # اختيار الإجمالي النهائي
    # =====================================================
    if (
        saved_grand_total > ZERO
        or calculated_grand_total == ZERO
    ):

        grand_total = (
            saved_grand_total
        )

    else:

        grand_total = (
            calculated_grand_total
        )

    # =====================================================
    # الضريبة
    # =====================================================
    if not has_tax_number:

        tax_amount = ZERO

        subtotal_before_tax = (
            grand_total
        )

    else:

        subtotal_before_tax = (
            grand_total
            - tax_amount
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if subtotal_before_tax < ZERO:

            subtotal_before_tax = ZERO

    # =====================================================
    # المدفوع
    # =====================================================
    total_paid = Decimal(
        str(
            invoice.paid_amount or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    # =====================================================
    # المتبقي
    # =====================================================
    remaining = Decimal(
        str(
            invoice.remaining_amount or 0
        )
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )

    if remaining < ZERO:

        remaining = ZERO

    # =====================================================
    # QR Code
    # =====================================================
    qr_code = _generate_invoice_qr(
        invoice,
        tax_amount
    )

    # =====================================================
    # Context
    # =====================================================
    context = {

        "invoice":
            invoice,

        "items":
            items,

        "print_items":
            print_items,

        "items_count":
            len(print_items),

        "has_items":
            bool(print_items),

        "subtotal":
            subtotal,

        "discount_total":
            discount_total,

        "subtotal_before_tax":
            subtotal_before_tax,

        "tax_amount":
            tax_amount,

        "grand_total":
            grand_total,

        "total_paid":
            total_paid,

        "remaining":
            remaining,

        "qr_code":
            qr_code,

        "auto_print":
            False,

        "has_tax_number":
            has_tax_number,
    }

    return render(
        request,
        "pos/invoice_print.html",
        context
    )


# =========================================================
# مرتجع فاتورة POS
# =========================================================
def create_return(
    request,
    invoice_id
):
    print(
        "===== CREATE_RETURN CALLED =====",
        "METHOD =", request.method,
        "INVOICE_ID =", invoice_id
    )
    company = _get_company(request)

    invoice = get_object_or_404(

        Invoice.objects.select_related(
            "customer",
            "created_by"
        ),

        pk=invoice_id,

        company=company
    )

    # -----------------------------------------------------
    # منع مرتجع مسودة
    # -----------------------------------------------------
    if invoice.is_draft:

        messages.error(
            request,
            "لا يمكن عمل مرتجع لفاتورة POS مسودة."
        )

        return redirect(
            "pos:pos_invoice_view",
            pk=invoice.id
        )

    # -----------------------------------------------------
    # عناصر الفاتورة
    # -----------------------------------------------------
    items = (
        invoice.items
        .select_related("product")
        .all()
    )

    # =====================================================
    # حساب الكميات المرتجعة
    # =====================================================
    for item in items:

        returned_qty = (
            ReturnItem.objects
            .filter(
                return_invoice__pos_invoice=invoice,
                product=item.product
            )
            .aggregate(
                total=Sum("qty_return")
            )
            .get("total")
            or Decimal("0.00")
        )

        returned_qty = Decimal(
            str(returned_qty)
        )

        original_qty = Decimal(
            str(item.quantity)
        )

        remaining_qty = (
            original_qty
            - returned_qty
        )

        if remaining_qty < Decimal("0.00"):

            remaining_qty = Decimal(
                "0.00"
            )

        item.returned_qty_calculated = (
            returned_qty
        )

        item.remaining_qty = (
            remaining_qty
        )

    # =====================================================
    # GET
    # =====================================================
    if request.method == "GET":

        return render(
            request,
            "pos/create_return.html",
            {
                "invoice":
                    invoice,

                "items":
                    items,
            }
        )

    # =====================================================
    # POST
    # =====================================================
    if request.method == "POST":

        return_items = []

        for item in items:

            qty_value = request.POST.get(
                f"qty_{item.id}",
                "0"
            )

            try:

                qty = Decimal(
                    str(
                        qty_value
                        or "0"
                    )
                )

            except (
                InvalidOperation,
                ValueError,
                TypeError
            ):

                qty = Decimal(
                    "0.00"
                )

            # -------------------------------------------------
            # منع السالب
            # -------------------------------------------------
            if qty < Decimal("0.00"):

                messages.error(
                    request,
                    (
                        "الكمية المرتجعة للصنف "
                        f"{item.product.name} غير صحيحة."
                    )
                )

                return render(
                    request,
                    "pos/create_return.html",
                    {
                        "invoice":
                            invoice,

                        "items":
                            items,
                    }
                )

            # -------------------------------------------------
            # منع تجاوز الكمية
            # -------------------------------------------------
            if qty > item.remaining_qty:

                messages.error(
                    request,
                    (
                        f"لا يمكن إرجاع {qty} من الصنف "
                        f"{item.product.name}. "
                        f"الكمية المتاحة للمرتجع هي "
                        f"{item.remaining_qty} فقط."
                    )
                )

                return render(
                    request,
                    "pos/create_return.html",
                    {
                        "invoice":
                            invoice,

                        "items":
                            items,
                    }
                )

            # -------------------------------------------------
            # حفظ الأصناف التي لها كمية فقط
            # -------------------------------------------------
            if qty > Decimal("0.00"):

                return_items.append(
                    {
                        "item":
                            item,

                        "qty":
                            qty,
                    }
                )

        # -----------------------------------------------------
        # يجب وجود صنف واحد على الأقل
        # -----------------------------------------------------
        if not return_items:

            messages.error(
                request,
                "يرجى إدخال كمية مرتجعة واحدة على الأقل."
            )

            return render(
                request,
                "pos/create_return.html",
                {
                    "invoice":
                        invoice,

                    "items":
                        items,
                }
            )

        # =====================================================
        # إنشاء المرتجع
        # =====================================================
        with transaction.atomic():

            last_return_no = (

                ReturnInvoice.objects
                .filter(company=company)
                .aggregate(
                    Max("return_no")
                )
                .get(
                    "return_no__max"
                )
                or 0
            )

            return_invoice = (
                ReturnInvoice.objects.create(

                    company=company,

                    pos_invoice=invoice,

                    customer=invoice.customer,

                    return_no=(
                        last_return_no + 1
                    ),

                    date_return=(
                        timezone.now().date()
                    )
                )
            )


            # -------------------------------------------------
            # عناصر المرتجع وإعادة الكمية إلى المخزون
            # -------------------------------------------------
            for data in return_items:

                item = data["item"]

                qty = data["qty"]

                ReturnItem.objects.create(

                    return_invoice=
                        return_invoice,

                    product=
                        item.product,
                    tax_category=item.tax_category or "",
                    tax_exemption_reason_code=(
                        item.tax_exemption_reason_code or ""
                    ),

                    qty_return=
                        qty,

                    price=
                        Decimal(
                            str(item.price)
                        ),

                    discount=
                        Decimal(
                            str(
                                item.discount
                                or 0
                            )
                        ),

                    tax=
                        Decimal(
                            str(
                                item.tax
                                or 0
                            )
                        )
                )

                # إعادة الكمية المرتجعة إلى المخزون
                apply_stock_movement(
                    product=item.product,
                    qty_delta=qty,
                    move_type="RETURN",
                    ref_app="pos",
                    ref_model="ReturnInvoice",
                    ref_id=return_invoice.id,
                    ref_no=f"POS-RET-{return_invoice.return_no}",
                    note=f"إرجاع أصناف من فاتورة POS-{invoice.invoice_no}",
                    user=request.user,
                )

            # -------------------------------------------------
            # تحديث الإجمالي
            # -------------------------------------------------
            return_invoice.update_totals()

        messages.success(
            request,
            (
                f"تم إنشاء المرتجع رقم "
                f"{return_invoice.return_no} بنجاح."
            )
        )

        return redirect(
            "pos:pos_invoice_view",
            pk=invoice.id
        )