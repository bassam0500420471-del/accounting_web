from datetime import date
from decimal import Decimal

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from django.db.models import Sum, Max
from django.db.models.functions import Coalesce

from weasyprint import HTML

from .models import (
    PurchaseInvoice,
    PurchaseItem,
    PurchaseReturn,
    PurchaseReturnItem,
)

from suppliers.models import Supplier
from products.models import Product
from products.services_stock import apply_stock_movement
from products.models import StockMovement, BundleComponent
from cost_centers.models import CostCenter

from accounting.services.journal_service import (
    create_purchase_journal,
    create_purchase_return_journal
)


# =====================================================
# Company helper
# =====================================================
def _get_company(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        raise PermissionDenied("Not authenticated")
    profile = getattr(user, "profile", None)
    company = getattr(profile, "company", None)
    if not company:
        raise PermissionDenied("No company assigned")
    return company


# =====================================================
# Helpers
# =====================================================
def _to_decimal(value, default="0"):
    try:
        return Decimal(str(value).strip() or default)
    except Exception:
        return Decimal(default)

def _clean_percent_or_number(value):
    return _to_decimal(str(value).replace("%", "")) if value else Decimal("0")

def _parse_discount(value, base_amount):
    if not value:
        return Decimal("0")
    if "%" in str(value):
        return (base_amount * _clean_percent_or_number(value)) / Decimal("100")
    return _to_decimal(value)


# =====================================================
# 🔢 رقم الفاتورة التالي (داخل الشركة) - للفواتير فقط (is_po=False)
# =====================================================
def get_next_invoice_number(company):
    last_no = (
        PurchaseInvoice.objects
        .filter(company=company, is_po=False)
        .aggregate(m=Max("invoice_no"))
        .get("m") or 0
    )
    return last_no + 1


# =====================================================
# 🔢 رقم أمر الشراء التالي (داخل الشركة) - للأوامر فقط (is_po=True)
# =====================================================
def get_next_po_number(company):
    last_no = (
        PurchaseInvoice.objects
        .filter(company=company, is_po=True)
        .aggregate(m=Max("invoice_no"))
        .get("m") or 0
    )
    return last_no + 1


# =====================================================
# 📄 قائمة فواتير المشتريات
# =====================================================
@login_required
def invoices_list(request):
    company = _get_company(request)
    invoices = (
        PurchaseInvoice.objects
        .filter(company=company, is_po=False)
        .select_related("supplier")
        .order_by("-id")
    )
    return render(request, "purchase/invoices_list.html", {"invoices": invoices})


# =====================================================
# 👁️ عرض فاتورة مشتريات
# =====================================================
@login_required
def invoice_view(request, pk):
    company = _get_company(request)

    invoice = get_object_or_404(
        PurchaseInvoice,
        pk=pk,
        company=company,
        is_po=False
    )

    items = invoice.items.select_related("product").all()

    return render(
        request,
        "purchase/invoice_view.html",
        {
            "invoice": invoice,
            "items": items,
        }
    )

@login_required
def invoice_print(request, pk):
    company = _get_company(request)

    invoice = get_object_or_404(
        PurchaseInvoice,
        pk=pk,
        company=company,
        is_po=False
    )

    items = invoice.items.select_related("product").all()

    return render(
        request,
        "purchase/invoice_print.html",
        {
            "invoice": invoice,
            "items": items,
        }
    )

# =====================================================
# 📄 PDF فاتورة مشتريات
# =====================================================
@login_required
def invoice_pdf(request, pk):

    company = _get_company(request)

    invoice = get_object_or_404(
        PurchaseInvoice,
        pk=pk,
        company=company,
        is_po=False
    )

    items = invoice.items.select_related("product").all()

    html_string = render_to_string(
        "purchase/invoice_print.html",
        {
            "invoice": invoice,
            "items": items,
        }
    )

    pdf_file = HTML(
        string=html_string,
        base_url=request.build_absolute_uri("/")
    ).write_pdf()

    response = HttpResponse(
        pdf_file,
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        f'attachment; filename="purchase_invoice_{invoice.invoice_no}.pdf"'
    )

    return response
# =====================================================
# 📄 تحميل PDF لمرتجع المشتريات
# =====================================================
@login_required
def purchase_return_pdf(request, pk):

    company = _get_company(request)

    purchase_return = get_object_or_404(
        PurchaseReturn.objects.select_related(
            "invoice",
            "supplier"
        ),
        pk=pk,
        company=company
    )

    items = purchase_return.items.select_related(
        "product"
    ).all()

    html_string = render_to_string(
        "purchase/purchase_return_print.html",
        {
            "purchase_return": purchase_return,
            "items": items,
        }
    )

    pdf_file = HTML(
        string=html_string,
        base_url=request.build_absolute_uri("/")
    ).write_pdf()

    response = HttpResponse(
        pdf_file,
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        f'attachment; filename="purchase_return_{purchase_return.return_no}.pdf"'
    )

    return response
# =====================================================
# ➕ إضافة فاتورة مشتريات
# =====================================================
@login_required
def invoice_add(request):
    company = _get_company(request)

    suppliers = Supplier.objects.filter(company=company)
    products = Product.objects.filter(company=company)
    cost_centers = CostCenter.objects.filter(company=company)

    if request.method == "POST":
        supplier_id = request.POST.get("supplier")
        if not supplier_id:
            messages.error(request, "❌ يجب اختيار المورد")
            return redirect("purchase:purchase_invoice_add")

        supplier = get_object_or_404(Supplier, id=int(supplier_id), company=company)

        header_cc_id = request.POST.get("header_cost_center")
        header_cc = None
        if header_cc_id and str(header_cc_id).isdigit():
            header_cc = CostCenter.objects.filter(company=company, id=int(header_cc_id)).first()

        invoice = PurchaseInvoice.objects.create(
            company=company,
            is_po=False,
            invoice_no=get_next_invoice_number(company),
            supplier=supplier,
            date_invoice=request.POST.get("date_invoice"),
            date_issue=request.POST.get("date_issue") or date.today(),
            description=request.POST.get("description", ""),
            header_cost_center=header_cc
        )

        total_rows = int(request.POST.get("total_rows", 0))
        for i in range(1, total_rows + 1):
            product_id = request.POST.get(f"row_{i}_product_id")
            if not product_id:
                continue

            product = get_object_or_404(Product, id=int(product_id), company=company)

            qty = _to_decimal(request.POST.get(f"row_{i}_qty"))
            price = _to_decimal(request.POST.get(f"row_{i}_price"))
            discount = _parse_discount(request.POST.get(f"row_{i}_discount"), qty * price)
            tax_pct = _clean_percent_or_number(request.POST.get(f"row_{i}_tax"))

            before_tax = (qty * price) - discount
            tax_value = (before_tax * tax_pct) / Decimal("100")
            total = before_tax + tax_value

            cc_id = request.POST.get(f"row_{i}_cost_center")
            cc_obj = None
            if cc_id and str(cc_id).isdigit():
                cc_obj = CostCenter.objects.filter(company=company, id=int(cc_id)).first()

            PurchaseItem.objects.create(
                invoice=invoice,
                product=product,
                quantity=qty,
                price=price,
                discount=discount,
                tax_rate=tax_pct,
                total_before_tax=before_tax,
                tax_value=tax_value,
                total_after_tax=total,
                cost_center=cc_obj
            )

        totals = invoice.items.aggregate(
            before_tax=Coalesce(Sum("total_before_tax"), Decimal("0.00")),
            tax=Coalesce(Sum("tax_value"), Decimal("0.00")),
            after_tax=Coalesce(Sum("total_after_tax"), Decimal("0.00")),
        )

        invoice.total_before_tax = totals["before_tax"]
        invoice.total_tax = totals["tax"]
        invoice.total_after_tax = totals["after_tax"]
        invoice.save()

        # =====================================================
        # تحديث المخزون من فاتورة المشتريات
        # =====================================================

        stock_items = {}

        # تجميع كميات المنتجات الفعلية
        for item in invoice.items.select_related("product").all():

            product = item.product

            # تجاهل الخدمات
            if product.type == "service":
                continue

            # المنتج المركب: تجميع مكونات المنتج
            if product.type == "bundle":

                for bundle_component in product.components.select_related(
                    "component"
                ).all():

                    component_product = bundle_component.component

                    if component_product.type == "service":
                        continue

                    movement_qty = (
                        item.quantity * bundle_component.quantity
                    )

                    if component_product.id not in stock_items:
                        stock_items[component_product.id] = [
                            component_product, movement_qty
                        ]
                    else:
                        stock_items[component_product.id][1] += movement_qty

            # المنتج العادي
            else:

                if product.id not in stock_items:
                    stock_items[product.id] = [
                        product, item.quantity
                    ]
                else:
                    stock_items[product.id][1] += item.quantity

        # تسجيل حركة واحدة لكل منتج فعلي
        for stock_product, movement_qty in stock_items.values():

            movement_exists = StockMovement.objects.filter(
                company=stock_product.company,
                ref_app="purchase",
                ref_model="PurchaseInvoice",
                ref_id=invoice.id,
                product=stock_product,
                move_type="PURCHASE",
            ).exists()

            if movement_exists:
                continue

            apply_stock_movement(
                product=stock_product,
                qty_delta=movement_qty,
                move_type="PURCHASE",
                ref_app="purchase",
                ref_model="PurchaseInvoice",
                ref_id=invoice.id,
                ref_no=str(invoice.invoice_no),
                note=f"شراء من فاتورة رقم {invoice.invoice_no}",
                user=request.user,
            )
        # إنشاء القيد المحاسبي مرة واحدة فقط
        create_purchase_journal(invoice)

        return redirect("purchase:purchase_invoices_list")
    return render(request, "purchase/invoice_add.html", {
        "suppliers": suppliers,
        "products": products,
        "cost_centers": cost_centers,
        "next_number": get_next_invoice_number(company)
    })


# =====================================================
# ➕ إضافة أمر شراء (PO Add) - تم معالجة مسميات الحقول والتعارض
# =====================================================
@login_required
def po_add(request):
    company = _get_company(request)

    suppliers = Supplier.objects.filter(company=company)
    products = Product.objects.filter(company=company)
    cost_centers = CostCenter.objects.filter(company=company)

    if request.method == "POST":
        supplier_id = request.POST.get("supplier")
        if not supplier_id:
            messages.error(request, "❌ يجب اختيار المورد")
            return redirect(request.path)

        supplier = get_object_or_404(Supplier, id=int(supplier_id), company=company)

        header_cc_id = request.POST.get("header_cost_center")
        header_cc = None
        if header_cc_id and str(header_cc_id).isdigit():
            header_cc = CostCenter.objects.filter(company=company, id=int(header_cc_id)).first()

        # حساب التواريخ المستلمة من الـ Form
        date_issue_val = request.POST.get("date_issue") or date.today()
        date_delivery_val = request.POST.get("date_delivery") or None

        # إنشاء رأس أمر الشراء مع الالتزام التام بمسميات الحقول في الموديل
        invoice = PurchaseInvoice.objects.create(
            company=company,
            is_po=True,  # علامة أنه أمر شراء
            invoice_no=get_next_po_number(company),
            supplier=supplier,
            date_invoice=date_issue_val,  # تعبئة الحقل الإجباري بقيمة تاريخ الإصدار
            date_issue=date_issue_val,
            date_delivery=date_delivery_val,
            description=request.POST.get("description", ""),
            header_cost_center=header_cc
        )

        total_rows = int(request.POST.get("total_rows", 0))
        for i in range(1, total_rows + 1):
            product_id = request.POST.get(f"row_{i}_product_id")
            if not product_id:
                continue

            product = get_object_or_404(Product, id=int(product_id), company=company)

            qty = _to_decimal(request.POST.get(f"row_{i}_qty"))
            price = _to_decimal(request.POST.get(f"row_{i}_price"))
            discount = _parse_discount(request.POST.get(f"row_{i}_discount"), qty * price)
            tax_pct = _clean_percent_or_number(request.POST.get(f"row_{i}_tax"))

            before_tax = (qty * price) - discount
            tax_value = (before_tax * tax_pct) / Decimal("100")
            total = before_tax + tax_value

            cc_id = request.POST.get(f"row_{i}_cost_center")
            cc_obj = None
            if cc_id and str(cc_id).isdigit():
                cc_obj = CostCenter.objects.filter(company=company, id=int(cc_id)).first()

            # إنشاء عناصر أمر الشراء
            PurchaseItem.objects.create(
                invoice=invoice,
                product=product,
                quantity=qty,
                price=price,
                discount=discount,
                tax_rate=tax_pct,
                total_before_tax=before_tax,
                tax_value=tax_value,
                total_after_tax=total,
                cost_center=cc_obj
            )

        # حساب المجاميع من العناصر وحفظها في الحقول الصحيحة للموديل (total_tax و total_after_tax)
        totals = invoice.items.aggregate(
            before_tax=Coalesce(Sum("total_before_tax"), Decimal("0.00")),
            tax=Coalesce(Sum("tax_value"), Decimal("0.00")),
            after_tax=Coalesce(Sum("total_after_tax"), Decimal("0.00")),
        )

        invoice.total_before_tax = totals["before_tax"]
        invoice.total_tax = totals["tax"]  # الحقل الصحيح بالموديل بدلاً من tax_value
        invoice.total_after_tax = totals["after_tax"]  # المجموع النهائي الشامل للضريبة
        invoice.save()

        # ملاحظة: أوامر الشراء عادةً لا تنشئ قيوداً يومية إلا عند تحويلها لفاتورة، 
        # إذا كنت تريد إنشاء قيد لأمر الشراء أيضاً، يمكنك تفعيل السطر أدناه:
        # create_purchase_journal(invoice)

        messages.success(request, "✅ تم حفظ أمر الشراء بنجاح")
        return redirect("purchase:purchase_orders_list")  # أو المسار المعرّف لديك للأوامر

    return render(request, "purchase/purchase_order_add.html", {
        "suppliers": suppliers,
        "products": products,
        "cost_centers": cost_centers,
        "next_number": get_next_po_number(company)
    })

# =====================================================
# 🗑️ حذف أمر شراء
# =====================================================
@login_required
def po_delete(request, pk):

    company = _get_company(request)

    # الحذف يجب أن يكون عن طريق POST فقط
    if request.method != "POST":
        messages.error(
            request,
            "❌ طريقة حذف غير صحيحة"
        )

        return redirect(
            "purchase:purchase_orders_list"
        )

    purchase_order = get_object_or_404(
        PurchaseInvoice,
        pk=pk,
        company=company,
        is_po=True
    )

    purchase_order.delete()

    messages.success(
        request,
        "✅ تم حذف أمر الشراء بنجاح"
    )

    return redirect(
        "purchase:purchase_orders_list"
    )


# =====================================================
# ↩️ مرتجع مشتريات من فاتورة
# =====================================================
@login_required
def purchase_return_from_invoice(request, pk):

    print("ENTER PURCHASE RETURN FUNCTION", flush=True)

    company = _get_company(request)

    invoice = get_object_or_404(
        PurchaseInvoice,
        pk=pk,
        company=company,
        is_po=False
    )

    if request.method == "POST":

        reason = request.POST.get("reason", "").strip()

        if not reason:
            messages.error(request, "❌ يجب إدخال سبب الإرجاع")
            return redirect(request.path)

        has_items = False

        purchase_return = PurchaseReturn.objects.create(
            company=company,
            invoice=invoice,
            supplier=invoice.supplier,
            reason=reason
        )

        total_before = Decimal("0.00")
        total_tax = Decimal("0.00")
        total_after = Decimal("0.00")


        for item in invoice.items.all():

            qty = _to_decimal(
                request.POST.get(f"qty_{item.id}", "0")
            ).quantize(Decimal("0.01"))


            if qty <= 0:
                continue

            has_items = True

            returned_qty = (
                PurchaseReturnItem.objects
                .filter(
                    purchase_return__invoice_id=invoice.id,
                    product_id=item.product_id
                )
                .aggregate(
                    total=Sum("quantity")
                )["total"] or Decimal("0.00")
            )

            returned_qty = Decimal(str(returned_qty)).quantize(
                Decimal("0.01")
            )


            available_qty = (
                Decimal(str(item.quantity)) - returned_qty
            ).quantize(
                Decimal("0.01")
            )


            print(
                "PRODUCT:",
                item.product.name,
                "INVOICE:",
                item.quantity,
                "RETURNED:",
                returned_qty,
                "REQUEST:",
                qty,
                "AVAILABLE:",
                available_qty
            )

            print("COMPARE:", repr(qty), repr(available_qty))


            if qty.compare(available_qty) == 1:
                messages.error(
                    request,
                    f"⚠ الكمية المتاحة للمنتج {item.product.name} هي {available_qty}"
                )

                purchase_return.delete()

                return redirect(request.path)
            before_tax = qty * item.price

            tax_value = (
                before_tax * item.tax_rate
            ) / Decimal("100")


            after_tax = before_tax + tax_value



            PurchaseReturnItem.objects.create(
                purchase_return=purchase_return,
                product=item.product,
                quantity=qty,
                price=item.price
            )


            total_before += before_tax
            total_tax += tax_value
            total_after += after_tax


        if not has_items:
            purchase_return.delete()

            messages.error(
                request,
                "❌ لم يتم اختيار أي كمية للإرجاع"
            )

            return redirect(request.path)



        purchase_return.total_before_tax = total_before
        purchase_return.tax_value = total_tax
        purchase_return.total_after_tax = total_after

        purchase_return.save()

        # =====================================================
        # تحديث المخزون من مرتجع المشتريات
        # =====================================================

        stock_items = {}

        # تجميع كميات المنتجات الفعلية المراد إرجاعها
        for return_item in purchase_return.items.select_related("product").all():

            product = return_item.product

            # تجاهل الخدمات
            if product.type == "service":
                continue

            # المنتج المركب: إرجاع مكوناته
            if product.type == "bundle":

                for bundle_component in product.components.select_related(
                    "component"
                ).all():

                    component_product = bundle_component.component

                    if component_product.type == "service":
                        continue

                    movement_qty = (
                        return_item.quantity * bundle_component.quantity
                    )

                    if component_product.id not in stock_items:
                        stock_items[component_product.id] = [
                            component_product, movement_qty
                        ]
                    else:
                        stock_items[component_product.id][1] += movement_qty

            # المنتج العادي
            else:

                if product.id not in stock_items:
                    stock_items[product.id] = [
                        product, return_item.quantity
                    ]
                else:
                    stock_items[product.id][1] += return_item.quantity

        # تسجيل حركة سالبة واحدة لكل منتج فعلي
        for stock_product, movement_qty in stock_items.values():

            movement_exists = StockMovement.objects.filter(
                company=stock_product.company,
                ref_app="purchase",
                ref_model="PurchaseReturn",
                ref_id=purchase_return.id,
                product=stock_product,
                move_type="RETURN",
            ).exists()

            if movement_exists:
                continue

            apply_stock_movement(
                product=stock_product,
                qty_delta=-movement_qty,
                move_type="RETURN",
                ref_app="purchase",
                ref_model="PurchaseReturn",
                ref_id=purchase_return.id,
                ref_no=str(purchase_return.return_no),
                note=f"مرتجع مشتريات رقم {purchase_return.return_no}",
                user=request.user,
            )

        # إنشاء القيد المحاسبي
        create_purchase_return_journal(
            purchase_return
        )


        messages.success(
            request,
            "✅ تم حفظ مرتجع المشتريات بنجاح"
        )


        return redirect(
            "purchase:purchase_returns_list"
        )



    items = []

    for item in invoice.items.all():

        returned_qty = PurchaseReturnItem.objects.filter(
            purchase_return__invoice=invoice,
            purchase_return__company=company,
            product_id=item.product_id
        ).aggregate(
            total=Coalesce(
                Sum("quantity"),
                Decimal("0.00")
            )
        )["total"]


        remaining_qty = (
            item.quantity - returned_qty
        ).quantize(
            Decimal("0.01")
        )


        print("GET DEBUG RETURN")
        print("PRODUCT:", item.product.name)
        print("ORIGINAL:", item.quantity)
        print("RETURNED:", returned_qty)
        print("REMAINING:", remaining_qty)


        if remaining_qty > 0:

            items.append({
                "item": item,
                "remaining_qty": remaining_qty
            })

    return render(
        request,
        "purchase/return_from_invoice.html",
        {
            "invoice": invoice,
            "items": items,
        }
    )

# =====================================================
# 📄 قائمة مرتجعات المشتريات
# =====================================================
@login_required
def purchase_returns_list(request):
    company = _get_company(request)
    returns = (
        PurchaseReturn.objects
        .filter(company=company)
        .select_related("invoice", "supplier")
        .order_by("-id")
    )
    return render(request, "purchase/returns_list.html", {"returns": returns})

# =====================================================
# 👁️ عرض مرتجع المشتريات
# =====================================================
@login_required
def purchase_return_view(request, pk):

    company = _get_company(request)

    purchase_return = get_object_or_404(
        PurchaseReturn.objects.select_related(
            "invoice",
            "supplier"
        ),
        id=pk,
        company=company
    )

    items = purchase_return.items.select_related(
        "product"
    ).all()

    return render(
        request,
        "purchase/purchase_return_view.html",
        {
            "purchase_return": purchase_return,
            "items": items,
        }
    )
# =====================================================
# 🖨️ طباعة مرتجع المشتريات
# =====================================================
@login_required
def purchase_return_print(request, pk):

    company = _get_company(request)

    purchase_return = get_object_or_404(
        PurchaseReturn.objects.select_related(
            "invoice",
            "supplier"
        ),
        id=pk,
        company=company
    )

    items = purchase_return.items.select_related(
        "product"
    ).all()

    return render(
        request,
        "purchase/purchase_return_print.html",
        {
            "purchase_return": purchase_return,
            "items": items,
        }
    )
# =====================================================
# ➕ إضافة مرتجع مستقل
# =====================================================
@login_required
def purchase_return_add(request):
    company = _get_company(request)

    suppliers = Supplier.objects.filter(company=company)
    products = Product.objects.filter(company=company)

    if request.method == "POST":
        supplier_id = request.POST.get("supplier")
        if not supplier_id:
            messages.error(request, "❌ يجب اختيار المورد")
            return redirect("purchase:purchase_return_add")

        supplier = get_object_or_404(Supplier, id=int(supplier_id), company=company)

        purchase_return = PurchaseReturn.objects.create(
            company=company,
            invoice=None,
            supplier=supplier,
            reason=request.POST.get("reason", "")
        )

        total_before = Decimal("0.00")
        total_tax = Decimal("0.00")
        total_after = Decimal("0.00")

        total_rows = int(request.POST.get("total_rows", 0))
        for i in range(1, total_rows + 1):
            product_id = request.POST.get(f"row_{i}_product_id")
            if not product_id:
                continue

            product = get_object_or_404(Product, id=int(product_id), company=company)

            qty = _to_decimal(request.POST.get(f"row_{i}_qty", "0"))
            price = _to_decimal(request.POST.get(f"row_{i}_price", "0"))
            tax_pct = _to_decimal(request.POST.get(f"row_{i}_tax", "0"))

            before_tax = qty * price
            tax_value = (before_tax * tax_pct) / Decimal("100")
            after_tax = before_tax + tax_value

            PurchaseReturnItem.objects.create(
                purchase_return=purchase_return,
                product=product,
                quantity=qty,
                price=price
            )

            total_before += before_tax
            total_tax += tax_value
            total_after += after_tax

        purchase_return.total_before_tax = total_before
        purchase_return.tax_value = total_tax
        purchase_return.total_after_tax = total_after
        purchase_return.save()

        create_purchase_return_journal(purchase_return)
        messages.success(request, "✅ تم حفظ مرتجع المشتريات بنجاح")
        return redirect("purchase:purchase_returns_list")

    return render(request, "purchase/return_add.html", {
        "suppliers": suppliers,
        "products": products
    })


# =====================================================
# 🟢 API: سعر المنتج
# =====================================================
@require_GET
@login_required
def get_product_price(request):
    company = _get_company(request)
    product_id = request.GET.get("product_id")
    if not product_id:
        return JsonResponse({"price": "0.00"})
    try:
        product = Product.objects.get(pk=int(product_id), company=company)
        return JsonResponse({"price": str(product.purchase_price)})
    except Exception:
        return JsonResponse({"price": "0.00"})


# =====================================================
# 🟢 API: فواتير المورد (مع العزل)
# =====================================================
@require_GET
@login_required
def api_invoices_by_supplier(request):
    company = _get_company(request)

    supplier_id = request.GET.get("supplier_id")
    if not supplier_id or not str(supplier_id).isdigit():
        return JsonResponse({"invoices": []})

    invoices = PurchaseInvoice.objects.filter(
        company=company,
        is_po=False,
        supplier_id=int(supplier_id)
    ).values("id", "invoice_no", "total_after_tax", "date_invoice")

    return JsonResponse({"invoices": list(invoices)})

# =====================================================
# 💰 دفع فاتورة مشتريات
# =====================================================
@login_required
def purchase_invoice_payment(request, pk):

    company = _get_company(request)

    invoice = get_object_or_404(
        PurchaseInvoice,
        id=pk,
        company=company,
        is_po=False
    )


    remaining = (
        invoice.total_after_tax - invoice.paid_amount
    ).quantize(
        Decimal("0.01")
    )


    if request.method == "POST":

        amount = _to_decimal(
            request.POST.get("amount")
        )


        if amount <= 0:
            messages.error(
                request,
                "❌ أدخل مبلغ صحيح"
            )
            return redirect(request.path)


        if amount > remaining:
            messages.error(
                request,
                f"❌ المبلغ المتبقي فقط {remaining}"
            )
            return redirect(request.path)


        # تحديث المبلغ المدفوع
        invoice.paid_amount += amount


        # تحديث حالة السداد
        if invoice.paid_amount >= invoice.total_after_tax:

            invoice.paid_amount = invoice.total_after_tax
            invoice.payment_status = "paid"

        elif invoice.paid_amount > 0:

            invoice.payment_status = "partial"

        else:

            invoice.payment_status = "unpaid"


        invoice.save()


        messages.success(
            request,
            "✅ تم تسجيل دفع فاتورة المشتريات بنجاح"
        )


        return redirect(
            "purchase:purchase_invoices_list"
        )


    return render(
        request,
        "purchase/invoice_payment.html",
        {
            "invoice": invoice,
            "remaining": remaining,
        }
    )