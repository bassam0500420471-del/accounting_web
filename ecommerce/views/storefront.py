from django.shortcuts import render, get_object_or_404, redirect
from django.core.paginator import Paginator
from decimal import Decimal
from types import SimpleNamespace
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.utils import timezone
from django.http import JsonResponse
from django.contrib import messages

import pusher
from django.conf import settings

from ecommerce.models import (
    Store,
    StoreProduct,
    StoreCategory,
    Wishlist,
    Cart,
    CartItem,
    Order,
    OrderItem,
    PaymentMethod,
    CustomerAddress,
    StorePolicy,
)

from products.models import Category, Product


# =====================================================
# إرسال إشعار عبر Pusher
# =====================================================

def send_pusher_notification(
    store,
    order,
    title="طلب جديد",
    message=None,
):

    print("\n")
    print("========================================")
    print("🔔 PUSHER FUNCTION CALLED")
    print("STORE:", store)
    print("STORE ID:", store.id)
    print("ORDER:", order)
    print("ORDER ID:", order.id)
    print("ORDER NO:", order.order_no)
    print("========================================")

    try:

        print("🔌 Creating Pusher client...")

        client = pusher.Pusher(
            app_id=settings.PUSHER_APP_ID,
            key=settings.PUSHER_KEY,
            secret=settings.PUSHER_SECRET,
            cluster=settings.PUSHER_CLUSTER,
            ssl=True,
        )

        print("✅ Pusher client created")

        channel = f"store-{store.id}"

        print("📡 CHANNEL:", channel)
        print("📨 EVENT: new-order")

        response = client.trigger(
            channel,
            "new-order",
            {
                "title": title,
                "message": (
                    message
                    or f"تم استلام طلب جديد رقم {order.order_no}"
                ),
                "order_id": order.id,
                "order_no": order.order_no,
                "store_id": store.id,
            },
        )

        print("✅ PUSHER TRIGGER SUCCESS")
        print("PUSHER RESPONSE:", response)
        print("========================================")
        print("\n")

        return True

    except Exception as e:

        print("\n")
        print("========================================")
        print("❌ PUSHER ERROR")
        print("ERROR:", repr(e))
        print("========================================")
        print("\n")

        return False
# =====================================================
# سلة الزائر المحفوظة في Session
# =====================================================

def get_guest_cart_key(store):
    return f"guest_cart_{store.id}"


def get_guest_cart_data(request, store):
    key = get_guest_cart_key(store)
    data = request.session.get(key, {})

    if not isinstance(data, dict):
        data = {}

    return data


def save_guest_cart_data(request, store, data):
    key = get_guest_cart_key(store)
    request.session[key] = data
    request.session.modified = True


def build_guest_cart_items(request, store):
    data = get_guest_cart_data(request, store)
    items = []
    valid_data = {}

    for product_id, entry in data.items():
        try:
            product = Product.objects.get(
                id=int(product_id),
                company=store.company,
                active=True,
            )

            quantity = Decimal(str(entry["quantity"]))
            price = Decimal(str(entry["price"]))

            if quantity <= 0 or price < 0:
                continue

        except (
            Product.DoesNotExist,
            TypeError,
            ValueError,
            KeyError,
            ArithmeticError,
        ):
            continue

        valid_data[str(product.id)] = {
            "quantity": str(quantity),
            "price": str(price),
        }

        item = SimpleNamespace(
            id=product.id,
            product=product,
            quantity=quantity,
            price=price,
            variant=None,
        )

        item.subtotal = lambda item=item: (
            item.quantity * item.price
        )

        items.append(item)

    if valid_data != data:
        save_guest_cart_data(request, store, valid_data)

    return items
# =====================================================
# نقل سلة الزائر إلى سلة العميل بعد تسجيل الدخول
# =====================================================

def merge_guest_cart(request, store, customer):

    data = get_guest_cart_data(request, store)

    if not data:
        return

    cart, created = Cart.objects.get_or_create(
        customer=customer,
        store=store,
    )

    for product_id, entry in data.items():

        try:
            product = Product.objects.get(
                id=int(product_id),
                company=store.company,
                active=True,
            )

            quantity = Decimal(str(entry["quantity"]))
            price = Decimal(str(entry["price"]))

            if quantity <= 0 or price < 0:
                continue

        except (
            Product.DoesNotExist,
            TypeError,
            ValueError,
            KeyError,
            ArithmeticError,
        ):
            continue

        item = CartItem.objects.filter(
            cart=cart,
            product=product,
            variant=None,
        ).first()

        if item:

            item.quantity += quantity
            item.price = price

            item.save(
                update_fields=["quantity", "price"]
            )

        else:

            CartItem.objects.create(
                cart=cart,
                product=product,
                variant=None,
                quantity=quantity,
                price=price,
            )

    request.session.pop(
        get_guest_cart_key(store),
        None,
    )
    request.session.modified = True
# =====================================================
# جلب المتجر
# =====================================================

def get_store(store_slug):

    return get_object_or_404(
        Store,
        slug=store_slug
    )


# =====================================================
# الصفحة الرئيسية
# =====================================================

def home(request, store_slug):

    store = get_store(store_slug)

    company = store.company

    # =================================================
    # منتجات المتجر الظاهرة
    # =================================================

    store_products = (
        StoreProduct.objects
        .filter(
            store=store,
            product__company=company,
            product__active=True,
            is_visible=True,
        )
        .select_related(
            "product",
            "product__category",
        )
        .prefetch_related(
            "product__images",
        )
        .order_by(
            "sort_order",
            "id",
        )
    )

    # =================================================
    # المنتجات الأساسية
    # =================================================

    product_ids = store_products.values_list(
        "product_id",
        flat=True,
    )

    products = Product.objects.filter(
        id__in=product_ids,
        company=company,
        active=True,
    )

    # =================================================
    # التصنيفات الظاهرة
    # =================================================

    visible_category_ids = (
        StoreCategory.objects
        .filter(
            store=store,
            category__company=company,
            is_visible=True,
        )
        .values_list(
            "category_id",
            flat=True,
        )
    )

    categories = (
        Category.objects
        .filter(
            id__in=visible_category_ids,
            company=company,
        )
        .order_by("name")
    )

    # =================================================
    # المنتجات المميزة
    # =================================================

    featured_ids = (
        StoreProduct.objects
        .filter(
            store=store,
            product__company=company,
            product__active=True,
            is_visible=True,
            is_featured=True,
        )
        .order_by(
            "featured_order",
            "id",
        )
        .values_list(
            "product_id",
            flat=True,
        )[:8]
    )

    featured_products = Product.objects.filter(
        id__in=featured_ids,
        company=company,
        active=True,
    )

    # =================================================
    # العروض
    # =================================================

    offer_store_products = (
        StoreProduct.objects
        .filter(
            store=store,
            product__company=company,
            product__active=True,
            is_visible=True,
            is_offer=True,
            offer_end_at__gt=timezone.now(),
        )
        .select_related("product")
        .order_by(
            "offer_order",
            "id",
        )[:8]
    )

    offer_products = []

    for store_product in offer_store_products:

        product = store_product.product

        product.offer_price = store_product.offer_price

        product.offer_end_at = store_product.offer_end_at

        offer_products.append(product)
    # =================================================
    # وصل حديثًا
    # =================================================

    new_products = (
        StoreProduct.objects
        .filter(
            store=store,
            product__company=company,
            product__active=True,
            is_visible=True,
            is_new=True,
        )
        .select_related(
            "product",
            "product__category",
        )
        .order_by(
            "new_order",
            "id",
        )[:8]
    )

    # =================================================
    # أحدث المنتجات
    # =================================================

    latest_products = products.order_by(
        "-id"
    )[:8]

    # =================================================
    # أفضل المنتجات
    # =================================================

    best_products = products.order_by(
        "-current_stock"
    )[:8]


    # =================================================
    # أقسام التصنيفات
    # =================================================

    category_sections = []

    for category in categories:

        category_products = (
            StoreProduct.objects
            .filter(
                store=store,
                product__company=company,
                product__active=True,
                is_visible=True,
                product__category=category,
            )
            .select_related(
                "product",
                "product__category",
            )
            .order_by(
                "sort_order",
                "id",
            )
        )

        if category_products.exists():

            category_sections.append({

                "id": category.id,

                "name": category.name,

                "slug": category.slug,

                "products": category_products,

            })

    # =================================================
    # عرض الصفحة
    # =================================================

    return render(

        request,

        "ecommerce/home.html",

        {

            "store": store,

            "store_categories": categories,

            "featured_products": featured_products,

            "offer_products": offer_products,

            "latest_products": latest_products,

            "new_products": new_products,

            "best_products": best_products,

            "category_sections": category_sections,

        }

    )

# =====================================================
# مقارنة أسعار منتجات التصنيف
# =====================================================


def product_compare(request, store_slug, product_id):

    import re

    store = get_store(store_slug)

    selected_product = get_object_or_404(
        Product,
        id=product_id,
        company=store.company,
        active=True,
    )

    if not selected_product.category:
        return redirect("ecommerce:home", store_slug=store.slug)

    # الكلمات الوصفية التي لا تحدد نوع المنتج
    ignored_words = {
        "فاخر", "ممتاز", "اصلي", "طازج",
        "كبير", "صغير", "طويل", "قصير",
        "حبه", "الحبه", "عبوه", "كرتون",
        "كيلو", "جرام", "جم", "مل", "لتر",
        "قطعه", "قطع", "عدد", "منتج", "تجريبي",
        "new", "premium", "original", "fresh",
        "large", "small", "product",
    }

    def get_product_words(product):
        name = product.name_ar or product.name or product.name_en or ""

        # توحيد بعض أشكال الحروف العربية
        name = name.translate(str.maketrans({
            "أ": "ا",
            "إ": "ا",
            "آ": "ا",
            "ى": "ي",
        }))

        words = set(re.findall(r"\w+", name.lower()))

        # تجاهل أل التعريف لتوحيد مثل: الأرز وأرز
        normalized_words = set()

        for word in words:
            if word.startswith("ال") and len(word) > 4:
                word = word[2:]

            if word not in ignored_words and len(word) > 1:
                normalized_words.add(word)

        return normalized_words

    selected_words = get_product_words(selected_product)

    store_products = (
        StoreProduct.objects
        .filter(
            store=store,
            is_visible=True,
            product__company=store.company,
            product__active=True,
            product__category=selected_product.category,
        )
        .select_related("product", "product__category")
        .prefetch_related(
            "product__images",
            "product__variants",
        )
        .order_by("sort_order", "id")
    )

    products_list = []

    for store_product in store_products:

        product = store_product.product

        # لا نقارن إلا المنتجات التي تشترك في كلمة دالة
        # على نوع المنتج، مع الاحتفاظ بالمنتج المختار دائماً.
        product_words = get_product_words(product)

        if product.id != selected_product.id:
            if not selected_words.intersection(product_words):
                continue

        if (
            store_product.is_offer
            and store_product.offer_price is not None
            and store_product.offer_end_at
            and store_product.offer_end_at > timezone.now()
        ):
            current_price = store_product.offer_price
            product.offer_price = store_product.offer_price
            product.offer_end_at = store_product.offer_end_at
        else:
            current_price = product.sale_price

        product.comparison_price = current_price
        products_list.append(product)

    cheapest_price = min(
        (p.comparison_price for p in products_list),
        default=None,
    )

    for product in products_list:
        product.is_cheapest = (
            cheapest_price is not None
            and product.comparison_price == cheapest_price
        )

    return render(
        request,
        "ecommerce/product_compare.html",
        {
            "store": store,
            "products": products_list,
            "selected_product": selected_product,
            "comparison_page": True,
        }
    )

# =====================================================
# المنتجات
# =====================================================

def products(request, store_slug):

    store = get_store(store_slug)

    products = Product.objects.filter(
        company=store.company,
        active=True
    )

    search = request.GET.get("q")

    if search:

        products = products.filter(
            name__icontains=search
        )

    paginator = Paginator(
        products,
        20
    )

    page = request.GET.get("page")

    products = paginator.get_page(page)

    return render(

        request,

        "ecommerce/products.html",

        {

            "store": store,

            "products": products,

        }

    )


# =====================================================
# تفاصيل المنتج
# =====================================================

def product_detail(
    request,
    store_slug,
    product_slug
):

    store = get_store(store_slug)

    product = get_object_or_404(

        Product.objects.prefetch_related(

            "components__component",

            "images",

            "variants",

        ),

        company=store.company,

        slug=product_slug,

        active=True,

    )

    # =================================================
    # مكونات المنتج المركب
    # =================================================

    bundle_components = []

    if product.type == "bundle":

        bundle_components = (
            product.components
            .select_related("component")
            .order_by("id")
        )

    return render(

        request,

        "ecommerce/product_detail.html",

        {

            "store": store,

            "product": product,

            "bundle_components": bundle_components,

        }

    )


# =====================================================
# التصنيف
# =====================================================

def category(
    request,
    store_slug,
    category_slug
):

    store = get_store(store_slug)

    store_category = get_object_or_404(

        StoreCategory,

        store=store,

        category__company=store.company,

        category__slug=category_slug,

        is_visible=True,

    )

    products = (

        StoreProduct.objects

        .filter(

            store=store,

            product__company=store.company,

            product__category=store_category.category,

            product__active=True,

            is_visible=True,

        )

        .select_related("product")

        .order_by(
            "sort_order",
            "id"
        )

    )

    return render(

        request,

        "ecommerce/category.html",

        {

            "store": store,

            "category": store_category.category,

            "products": products,

        }

    )


# =====================================================
# جميع العروض
# =====================================================

def offers(request, store_slug):

    store = get_store(store_slug)

    company = store.company

    # =================================================
    # منتجات العروض الظاهرة
    # =================================================

    offer_products = (

        StoreProduct.objects

        .filter(

            store=store,

            product__company=company,

            product__active=True,

            is_visible=True,

            is_offer=True,

        )

        .select_related(

            "product",

            "product__category",

        )

        .order_by(

            "offer_order",

            "id",

        )

    )

    # =================================================
    # البحث
    # =================================================

    search = request.GET.get("q")

    if search:

        offer_products = offer_products.filter(

            product__name__icontains=search

        )

    # =================================================
    # Pagination
    # =================================================

    paginator = Paginator(

        offer_products,

        20

    )

    page = request.GET.get("page")

    offer_products = paginator.get_page(page)

    # =================================================
    # عرض الصفحة
    # =================================================

    return render(

        request,

        "ecommerce/offers.html",

        {

            "store": store,

            "products": offer_products,

        }

    )


# =====================================================
# السلة
# =====================================================

def cart(request, store_slug):

    store = get_store(store_slug)

    cart = None
    items = []

    # =================================================
    # الرقم الضريبي
    # =================================================

    has_tax_number = bool(
        store.company
        and store.company.vat_no
        and str(store.company.vat_no).strip()
    )

    tax_rate = (
        Decimal("0.15")
        if has_tax_number
        else Decimal("0.00")
    )

    # =================================================
    # جلب السلة
    # =================================================

    if request.user.is_authenticated:

        cart = Cart.objects.filter(
            customer=request.user,
            store=store,
        ).first()

        if cart:
            items = list(
                cart.items.select_related("product").all()
            )

    else:
        items = build_guest_cart_items(request, store)

    # =================================================
    # الإجمالي والضريبة
    # =================================================

    total = Decimal("0.00")
    cart_tax = Decimal("0.00")

    for item in items:

        item.subtotal_value = Decimal(
            str(item.subtotal())
        )

        if has_tax_number:
            item.cart_tax = (
                item.subtotal_value * tax_rate
            ).quantize(Decimal("0.01"))
        else:
            item.cart_tax = Decimal("0.00")

        total += item.subtotal_value
        cart_tax += item.cart_tax

    # =================================================
    # الإجمالي شامل الضريبة
    # =================================================

    cart_total_with_tax = (
        total + cart_tax
    ).quantize(Decimal("0.01"))

    # =================================================
    # التوصيل
    # =================================================

    shipping_cost = (
        store.shipping_cost
        if store.shipping_cost is not None
        else Decimal("0.00")
    )

    # =================================================
    # الإجمالي النهائي
    # =================================================

    final_total = (
        cart_total_with_tax + shipping_cost
    ).quantize(Decimal("0.01"))

    # =================================================
    # عرض الصفحة
    # =================================================

    return render(
        request,
        "ecommerce/cart.html",
        {
            "store": store,
            "cart": cart,
            "items": items,
            "total": total,
            "cart_tax": cart_tax,
            "cart_total_with_tax": cart_total_with_tax,
            "has_tax_number": has_tax_number,
            "tax_rate": tax_rate,
            "shipping_cost": shipping_cost,
            "final_total": final_total,
        },
    )

# =====================================================
# عداد السلة
# =====================================================

# =====================================================
# عداد السلة
# =====================================================

def cart_count(request, store_slug):

    store = get_store(store_slug)

    count = 0

    if request.user.is_authenticated:

        cart = Cart.objects.filter(
            customer=request.user,
            store=store,
        ).first()

        if cart:
            count = cart.total_items()

    else:

        data = get_guest_cart_data(request, store)

        try:
            count = int(sum(
                (
                    Decimal(str(entry.get("quantity", "0")))
                    for entry in data.values()
                ),
                Decimal("0"),
            ))
        except (TypeError, ValueError, ArithmeticError):
            count = 0

    return JsonResponse({
        "count": count,
    })

# =====================================================
# عداد المفضلة
# =====================================================

def wishlist_count(request, store_slug):

    store = get_store(store_slug)

    count = 0

    if request.user.is_authenticated:

        count = Wishlist.objects.filter(

            customer=request.user,

            store=store

        ).count()

    return JsonResponse({

        "count": count

    })


# =====================================================
# تحديث كمية السلة
# =====================================================

# =====================================================
# تحديث كمية السلة
# =====================================================

def update_cart_item(request, store_slug, item_id):

    store = get_store(store_slug)
    action = request.GET.get("action")

    # =================================================
    # تحديد العنصر: سلة الزائر أو العميل
    # =================================================

    if request.user.is_authenticated:

        item = get_object_or_404(
            CartItem,
            id=item_id,
            cart__store=store,
            cart__customer=request.user,
        )

        current_quantity = item.quantity

    else:

        data = get_guest_cart_data(request, store)
        key = str(item_id)

        if key not in data:
            return JsonResponse({
                "success": False,
                "message": "المنتج غير موجود في السلة.",
            }, status=404)

        item_data = data[key]

        try:
            current_quantity = Decimal(
                str(item_data["quantity"])
            )
            price = Decimal(
                str(item_data["price"])
            )
        except (
            TypeError,
            ValueError,
            KeyError,
            ArithmeticError,
        ):
            return JsonResponse({
                "success": False,
                "message": "بيانات المنتج في السلة غير صحيحة.",
            }, status=400)

    # =================================================
    # تحديد الكمية الجديدة
    # =================================================

    if action == "increase":

        new_quantity = current_quantity + Decimal("1")

    elif action == "decrease":

        new_quantity = max(
            Decimal("1"),
            current_quantity - Decimal("1"),
        )

    else:

        quantity_value = request.POST.get("quantity", "")

        try:
            new_quantity = Decimal(
                quantity_value.replace(",", ".").strip()
            )
        except (AttributeError, ValueError, ArithmeticError):
            return JsonResponse({
                "success": False,
                "message": "الكمية المدخلة غير صحيحة.",
            }, status=400)

        if new_quantity <= 0:
            return JsonResponse({
                "success": False,
                "message": "يجب أن تكون الكمية أكبر من صفر.",
            }, status=400)

    # =================================================
    # حفظ الكمية
    # =================================================

    if request.user.is_authenticated:

        item.quantity = new_quantity
        item.save(update_fields=["quantity"])

        cart_items = list(
            item.cart.items.all()
        )

        cart_count_value = item.cart.total_items()

    else:

        data[key]["quantity"] = str(new_quantity)
        save_guest_cart_data(request, store, data)

        cart_items = build_guest_cart_items(request, store)

        cart_count_value = int(sum(
            (x.quantity for x in cart_items),
            Decimal("0"),
        ))

        item = next(
            x for x in cart_items if x.id == item_id
        )

    # =================================================
    # إعادة حساب الإجمالي والضريبة
    # =================================================

    has_tax_number = bool(
        store.company
        and store.company.vat_no
        and str(store.company.vat_no).strip()
    )

    tax_rate = (
        Decimal("0.15")
        if has_tax_number
        else Decimal("0.00")
    )

    total = Decimal("0.00")
    cart_tax = Decimal("0.00")

    for cart_item in cart_items:

        subtotal = Decimal(
            str(cart_item.subtotal())
        )

        total += subtotal

        if has_tax_number:
            cart_tax += subtotal * tax_rate

    cart_tax = cart_tax.quantize(Decimal("0.01"))

    cart_total_with_tax = (
        total + cart_tax
    ).quantize(Decimal("0.01"))

    item_subtotal = Decimal(
        str(item.subtotal())
    )

    item_tax = (
        item_subtotal * tax_rate
    ).quantize(Decimal("0.01"))

    item_total_with_tax = (
        item_subtotal + item_tax
    ).quantize(Decimal("0.01"))

    shipping_cost = (
        store.shipping_cost
        if store.shipping_cost is not None
        else Decimal("0.00")
    )

    final_total = (
        cart_total_with_tax + shipping_cost
    ).quantize(Decimal("0.01"))

    return JsonResponse({
        "success": True,
        "quantity": item.quantity,
        "subtotal": f"{item_subtotal:.2f}",
        "tax": f"{item_tax:.2f}",
        "total_with_tax": f"{item_total_with_tax:.2f}",
        "subtotal_total": f"{total:.2f}",
        "cart_tax": f"{cart_tax:.2f}",
        "total": f"{cart_total_with_tax:.2f}",
        "shipping_cost": f"{shipping_cost:.2f}",
        "final_total": f"{final_total:.2f}",
        "cart_count": cart_count_value,
        "has_tax_number": has_tax_number,
    })

# =====================================================
# حذف منتج من السلة
# =====================================================

# =====================================================
# حذف منتج من السلة
# =====================================================

def remove_cart_item(request, store_slug, item_id):

    store = get_store(store_slug)

    # =================================================
    # حذف من سلة العميل المسجل
    # =================================================

    if request.user.is_authenticated:

        item = get_object_or_404(
            CartItem,
            id=item_id,
            cart__store=store,
            cart__customer=request.user,
        )

        cart = item.cart
        item.delete()

        cart_items = list(cart.items.all())

        cart_count_value = cart.total_items()

    # =================================================
    # حذف من سلة الزائر
    # =================================================

    else:

        data = get_guest_cart_data(request, store)
        key = str(item_id)

        if key not in data:
            return JsonResponse({
                "success": False,
                "message": "المنتج غير موجود في السلة.",
            }, status=404)

        data.pop(key, None)
        save_guest_cart_data(request, store, data)

        cart_items = build_guest_cart_items(request, store)

        cart_count_value = int(sum(
            (x.quantity for x in cart_items),
            Decimal("0"),
        ))

    # =================================================
    # إعادة حساب الإجمالي
    # =================================================

    total = sum(
        (
            Decimal(str(item.subtotal()))
            for item in cart_items
        ),
        Decimal("0.00"),
    )

    has_tax_number = bool(
        store.company
        and store.company.vat_no
        and str(store.company.vat_no).strip()
    )

    tax_rate = (
        Decimal("0.15")
        if has_tax_number
        else Decimal("0.00")
    )

    cart_tax = (
        total * tax_rate
    ).quantize(Decimal("0.01"))

    total_with_tax = (
        total + cart_tax
    ).quantize(Decimal("0.01"))

    shipping_cost = (
        store.shipping_cost
        if Decimal("0") < total < Decimal("100")
        and store.shipping_cost is not None
        else Decimal("0.00")
    )

    final_total = (
        total_with_tax + shipping_cost
    ).quantize(Decimal("0.01"))

    return JsonResponse({
        "success": True,
        "total": f"{total_with_tax:.2f}",
        "subtotal_total": f"{total:.2f}",
        "cart_tax": f"{cart_tax:.2f}",
        "shipping_cost": f"{shipping_cost:.2f}",
        "final_total": f"{final_total:.2f}",
        "cart_count": cart_count_value,
    })

# =====================================================
# إتمام الطلب والدفع
# =====================================================

@login_required
def checkout(request, store_slug):

    store = get_store(store_slug)

    # =================================================
    # السلة
    # =================================================

    cart = Cart.objects.filter(

        customer=request.user,

        store=store

    ).first()

    items = []

    total = Decimal("0.00")

    if cart:

        items = cart.items.select_related(
            "product"
        ).all()

        for item in items:

            total += Decimal(
                str(
                    item.subtotal()
                )
            )

    # =================================================
    # عنوان الشحن
    # =================================================

    shipping_address = (

        CustomerAddress.objects

        .filter(
            customer=request.user
        )

        .order_by("-id")

        .first()

    )

    # =================================================
    # POST
    # =================================================

    if request.method == "POST":

        # =================================================
        # التأكد من السلة
        # =================================================

        if not items:

            return JsonResponse({

                "success": False,

                "message": "السلة فارغة"

            })

        # =================================================
        # طريقة الدفع
        # =================================================

        payment_id = request.POST.get(
            "payment_method"
        )

        payment_method = get_object_or_404(

            PaymentMethod,

            id=payment_id,

            company=store.company,

            is_active=True

        )

        # =================================================
        # التأكد من العنوان
        # =================================================

        if not shipping_address:

            return JsonResponse({

                "success": False,

                "message": (
                    "يرجى إضافة اسم المستلم "
                    "ورقم الجوال والعنوان "
                    "قبل إتمام الطلب."
                )

            }, status=400)

        # =================================================
        # إنشاء الطلب
        # =================================================

        order = Order.objects.create(

            store=store,

            customer=request.user,

            order_no=(
                f"ORD-{Order.objects.count() + 1}"
            ),

            payment_method=payment_method,

            subtotal=total,

            total=total,

            status="pending",

            shipping_address=shipping_address,

        )

        # =================================================
        # إضافة المنتجات
        # =================================================

        for item in items:

            OrderItem.objects.create(

                order=order,

                product=item.product,

                variant=item.variant,

                quantity=item.quantity,

                price=item.price,

                total=item.subtotal(),

            )

        # =================================================
        # الدفع الإلكتروني
        # =================================================

        if payment_method.payment_type in [

            "card",

            "online"

        ]:

            order.payment_status = "unpaid"

            order.save(

                update_fields=[

                    "payment_status"

                ]

            )

            return JsonResponse({

                "success": True,

                "payment_required": True,

                "order_id": order.id,

                "amount": int(
                    total * 100
                ),

                "description":
                    f"Order {order.order_no}",

                "callback_url":
                    (
                        f"/store/"
                        f"{store.slug}"
                        f"/payment/moyasar/"
                        f"callback/"
                    )

            })

        # =================================================
        # التحويل البنكي
        # =================================================

        elif payment_method.payment_type == "bank":

            order.payment_status = "unpaid"

            order.save(

                update_fields=[

                    "payment_status"

                ]

            )

            return JsonResponse({

                "success": True,

                "redirect":
                    (
                        f"/store/"
                        f"{store.slug}"
                        f"/bank-payment/"
                        f"?order={order.id}"
                    )

            })

        # =================================================
        # الدفع عند الاستلام
        # =================================================

        else:

            order.status = "confirmed"

            order.payment_status = (
                "cash_on_delivery"
            )

            order.save(

                update_fields=[

                    "status",

                    "payment_status"

                ]

            )

            # =================================================
            # إشعار التاجر عبر Pusher
            # =================================================

            send_pusher_notification(

                store=store,

                order=order,

                title="طلب جديد 🛒",

                message=(

                    f"تم استلام طلب جديد رقم "

                    f"{order.order_no}"

                ),

            )

            # =================================================
            # تفريغ السلة
            # =================================================

            cart.items.all().delete()

            return JsonResponse({

                "success": True,

                "redirect":
                    (
                        f"/store/"
                        f"{store.slug}"
                        f"/orders/"
                    )

            })

    # =================================================
    # صفحة Checkout
    # =================================================

    return render(

        request,

        "ecommerce/checkout.html",

        {

            "store": store,

            "cart": cart,

            "items": items,

            "total": total,

            "shipping_address":
                shipping_address,

            "payment_methods":
                PaymentMethod.objects.filter(

                    company=store.company,

                    is_active=True

                ),

        }

    )


# =====================================================
# التحويل البنكي
# =====================================================

@login_required
def bank_payment(request, store_slug):

    store = get_store(store_slug)

    order_id = request.GET.get("order")

    order = get_object_or_404(

        Order,

        id=order_id,

        store=store,

        customer=request.user

    )

    payment_method = get_object_or_404(

        PaymentMethod,

        company=store.company,

        payment_type="bank",

        is_active=True

    )

    if request.method == "POST":

        order.status = "awaiting_payment"

        order.save()

        # =================================================
        # إشعار التاجر عبر Pusher
        # =================================================

        send_pusher_notification(

            store=store,

            order=order,

            title="تحويل بنكي جديد 💳",

            message=(

                f"تم إرسال طلب تحويل بنكي "

                f"للطلب رقم {order.order_no}"

            ),

        )

        return JsonResponse({

            "success": True,

            "message": "تم إرسال إثبات التحويل"

        })

    return render(

        request,

        "ecommerce/bank_payment.html",

        {

            "store": store,

            "order": order,

            "payment_method":
                payment_method

        }

    )


# =====================================================
# الدفع بالبطاقة
# =====================================================

@login_required
def card_payment(
    request,
    store_slug,
    order_id
):

    store = get_store(store_slug)

    order = get_object_or_404(

        Order,

        id=order_id,

        store=store,

        customer=request.user

    )

    if request.method == "POST":

        card_number = request.POST.get(

            "card_number",

            ""

        ).replace(

            " ",

            ""

        )

        expiry = request.POST.get(

            "expiry",

            ""

        )

        cvv = request.POST.get(

            "cvv",

            ""

        )

        # =================================================
        # تحقق مبدئي
        # =================================================

        if len(card_number) < 16:

            return JsonResponse({

                "success": False,

                "message":
                    "رقم البطاقة غير صحيح"

            })

        if len(cvv) not in [3, 4]:

            return JsonResponse({

                "success": False,

                "message":
                    "رمز CVV غير صحيح"

            })

        if not expiry:

            return JsonResponse({

                "success": False,

                "message":
                    "تاريخ الانتهاء مطلوب"

            })

        # =================================================
        # محاكاة OTP
        # =================================================

        request.session[
            "payment_order_id"
        ] = order.id

        request.session[
            "payment_otp"
        ] = "123456"

        return JsonResponse({

            "success": True,

            "otp_required": True,

            "redirect":
                (
                    f"/store/"
                    f"{store.slug}"
                    f"/verify-otp/"
                    f"{order.id}/"
                )

        })

    return render(

        request,

        "ecommerce/card_payment.html",

        {

            "store": store,

            "order": order

        }

    )


# =====================================================
# التحقق من OTP
# =====================================================

@login_required
def verify_otp(
    request,
    store_slug,
    order_id
):

    store = get_store(store_slug)

    order = get_object_or_404(

        Order,

        id=order_id,

        store=store,

        customer=request.user

    )

    if request.method == "POST":

        otp = request.POST.get(

            "otp",

            ""

        )

        saved_otp = request.session.get(

            "payment_otp"

        )

        saved_order = request.session.get(

            "payment_order_id"

        )

        if (

            saved_order != order.id

            or

            otp != saved_otp

        ):

            return JsonResponse({

                "success": False,

                "message":
                    "رمز التحقق غير صحيح"

            })

        # =================================================
        # تأكيد الدفع
        # =================================================

        order.payment_status = "paid"

        order.status = "confirmed"

        order.save()

        # =================================================
        # إشعار التاجر عبر Pusher
        # =================================================

        send_pusher_notification(

            store=store,

            order=order,

            title="طلب مدفوع إلكترونيًا 💳",

            message=(

                f"تم الدفع بنجاح للطلب رقم "

                f"{order.order_no}"

            ),

        )

        # =================================================
        # تفريغ السلة
        # =================================================

        cart = Cart.objects.filter(

            customer=request.user,

            store=store

        ).first()

        if cart:

            cart.items.all().delete()

        # =================================================
        # تنظيف Session
        # =================================================

        request.session.pop(

            "payment_otp",

            None

        )

        request.session.pop(

            "payment_order_id",

            None

        )

        return JsonResponse({

            "success": True,

            "redirect":
                (
                    f"/store/"
                    f"{store.slug}"
                    f"/orders/"
                )

        })

    return render(

        request,

        "ecommerce/verify_otp.html",

        {

            "store": store,

            "order": order

        }

    )


# =====================================================
# الفواتير
# =====================================================

def invoices(request, store_slug):

    store = get_store(store_slug)

    return render(

        request,

        "ecommerce/account/invoices.html",

        {

            "store": store,

            "invoices": []

        }

    )


# =====================================================
# حفظ عنوان الشحن
# =====================================================

@login_required
def save_shipping_address(
    request,
    store_slug
):

    store = get_store(store_slug)

    if request.method != "POST":

        return JsonResponse({

            "success": False,

            "message":
                "طريقة الطلب غير صحيحة."

        }, status=405)

    # =================================================
    # بيانات العنوان
    # =================================================

    full_name = request.POST.get(

        "full_name",

        ""

    ).strip()

    phone = request.POST.get(

        "phone",

        ""

    ).strip()

    address = request.POST.get(

        "address",

        ""

    ).strip()

    postal_code = request.POST.get(

        "postal_code",

        ""

    ).strip()

    # =================================================
    # التحقق
    # =================================================

    if not full_name:

        return JsonResponse({

            "success": False,

            "message":
                "اسم المستلم مطلوب."

        }, status=400)

    if not phone:

        return JsonResponse({

            "success": False,

            "message":
                "رقم الهاتف مطلوب."

        }, status=400)

    if not address:

        return JsonResponse({

            "success": False,

            "message":
                "العنوان مطلوب."

        }, status=400)

    # =================================================
    # إلغاء العنوان السابق
    # =================================================

    CustomerAddress.objects.filter(

        customer=request.user

    ).update(

        is_default=False

    )

    # =================================================
    # إنشاء العنوان
    # =================================================

    shipping_address = CustomerAddress.objects.create(

        customer=request.user,

        title="عنوان الشحن",

        full_name=full_name,

        phone=phone,

        country="السعودية",

        city="",

        district="",

        address=address,

        postal_code=postal_code,

        is_default=True,

    )

    # =================================================
    # النتيجة
    # =================================================

    return JsonResponse({

        "success": True,

        "address_id":
            shipping_address.id,

        "message":
            "تم حفظ عنوان الشحن بنجاح."

    })


# =====================================================
# طلبات العميل
# =====================================================

@login_required
def orders(request, store_slug):

    store = get_store(store_slug)

    orders = (

        Order.objects

        .filter(

            customer=request.user,

            store=store

        )

        .prefetch_related(

            "items"

        )

        .order_by("-id")

    )

    return render(

        request,

        "ecommerce/orders.html",

        {

            "store": store,

            "orders": orders,

        }

    )


# =====================================================
# إضافة / إزالة من المفضلة
# =====================================================

@login_required
def toggle_wishlist(
    request,
    store_slug,
    product_id
):

    if request.method != "POST":

        return JsonResponse({

            "status": "error"

        }, status=405)

    store = get_store(store_slug)

    product = get_object_or_404(

        Product,

        id=product_id,

        company=store.company,

        active=True

    )

    wishlist, created = (
        Wishlist.objects.get_or_create(

            customer=request.user,

            store=store,

            product=product

        )
    )

    if created:

        wishlist_count = Wishlist.objects.filter(

            customer=request.user,

            store=store

        ).count()

        return JsonResponse({

            "status": "added",

            "count": wishlist_count,

            "message":
                "تمت إضافة المنتج للمفضلة"

        })

    wishlist.delete()

    wishlist_count = Wishlist.objects.filter(

        customer=request.user,

        store=store

    ).count()

    return JsonResponse({

        "status": "removed",

        "count": wishlist_count,

        "message":
            "تم حذف المنتج من المفضلة"

    })


# =====================================================
# حذف منتج من المفضلة
# =====================================================

@login_required
def remove_wishlist(
    request,
    store_slug,
    product_id
):

    if request.method != "POST":

        return JsonResponse({

            "success": False,

            "message":
                "طريقة الطلب غير صحيحة"

        }, status=405)

    store = get_store(store_slug)

    wishlist = Wishlist.objects.filter(

        customer=request.user,

        store=store,

        product_id=product_id

    ).first()

    if not wishlist:

        wishlist_count = Wishlist.objects.filter(

            customer=request.user,

            store=store

        ).count()

        return JsonResponse({

            "success": False,

            "count": wishlist_count,

            "message":
                "المنتج غير موجود في المفضلة"

        }, status=404)

    wishlist.delete()

    wishlist_count = Wishlist.objects.filter(

        customer=request.user,

        store=store

    ).count()

    return JsonResponse({

        "success": True,

        "count": wishlist_count,

        "message":
            "تم حذف المنتج من المفضلة"

    })


# =====================================================
# إضافة للسلة
# =====================================================

# =====================================================
# إضافة للسلة
# =====================================================

def add_to_cart(request, store_slug, product_id):

    store = get_store(store_slug)

    # =================================================
    # السماح بـ POST فقط
    # =================================================

    if request.method != "POST":
        return JsonResponse({
            "status": "error",
            "message": "طريقة الطلب غير صحيحة.",
        }, status=405)

    # =================================================
    # جلب المنتج
    # =================================================

    product = get_object_or_404(
        Product,
        id=product_id,
        company=store.company,
        active=True,
    )
    # =================================================
    # تحديد السعر الفعلي للمنتج حسب عروض المتجر
    # =================================================

    store_product = StoreProduct.objects.filter(
        store=store,
        product=product,
        is_visible=True,
        is_offer=True,
        offer_price__isnull=False,
        offer_price__gt=0,
    ).first()

    cart_price = (
        store_product.offer_price
        if store_product
        else product.sale_price
    )

    cart_price = Decimal(str(cart_price))
    # =================================================
    # سلة الزائر
    # =================================================

    if not request.user.is_authenticated:

        data = get_guest_cart_data(request, store)
        key = str(product.id)

        if key in data:

            try:
                quantity = Decimal(
                    str(data[key]["quantity"])
                )
                price = Decimal(
                    str(data[key]["price"])
                )
            except (
                TypeError,
                ValueError,
                KeyError,
                ArithmeticError,
            ):
                quantity = Decimal("0")
                price = Decimal(str(product.sale_price))

            if quantity <= 0:
                quantity = Decimal("0")

            data[key] = {
                "quantity": str(quantity + Decimal("1")),
                "price": str(cart_price),
            }

        else:

            data[key] = {
                "quantity": "1",
                "price": str(cart_price),
            }

        save_guest_cart_data(request, store, data)

        count = sum(
            (
                Decimal(str(entry.get("quantity", "0")))
                for entry in data.values()
            ),
            Decimal("0"),
        )

        return JsonResponse({
            "status": "success",
            "items": int(count),
            "message": "تمت إضافة المنتج إلى السلة.",
        })

    # =================================================
    # سلة العميل المسجل
    # =================================================

    cart, created = Cart.objects.get_or_create(
        customer=request.user,
        store=store,
    )

    item = CartItem.objects.filter(
        cart=cart,
        product=product,
        variant=None,
    ).first()

    if item:

        item.quantity += Decimal("1")
        item.price = cart_price

        item.save(
            update_fields=["quantity", "price"]
        )

    else:

        CartItem.objects.create(
            cart=cart,
            product=product,
            variant=None,
            price=cart_price,
            quantity=Decimal("1"),
        )

    return JsonResponse({
        "status": "success",
        "items": cart.total_items(),
        "message": "تم تحديث السلة",
    })
# =====================================================
# صفحة المفضلة
# =====================================================

def wishlist(request, store_slug):

    store = get_store(store_slug)

    # =================================================
    # العميل غير مسجل دخول
    # تحويله إلى تسجيل دخول عميل المتجر
    # مع حفظ صفحة المفضلة للرجوع إليها بعد الدخول
    # =================================================

    if not request.user.is_authenticated:

        from django.urls import reverse

        wishlist_url = reverse(
            "ecommerce:wishlist",
            kwargs={
                "store_slug": store.slug
            }
        )

        login_url = reverse(
            "ecommerce:customer_login",
            kwargs={
                "store_slug": store.slug
            }
        )

        return redirect(
            f"{login_url}?next={wishlist_url}"
        )

    # =================================================
    # المفضلة للعميل المسجل
    # =================================================

    products = (

        Wishlist.objects

        .filter(

            customer=request.user,

            store=store,

            product__company=store.company,

            product__active=True,

        )

        .select_related(

            "product",

            "product__category",

        )

        .order_by("-id")

    )

    return render(

        request,

        "ecommerce/wishlist.html",

        {

            "store": store,

            "products": products,

        }

    )

# =====================================================
# تسجيل دخول عميل المتجر
# =====================================================

def customer_login(
    request,
    store_slug
):

    from django.utils.http import (
        url_has_allowed_host_and_scheme
    )

    store = get_store(
        store_slug
    )

    # =================================================
    # إذا كان العميل مسجلًا بالفعل
    # =================================================

    if request.user.is_authenticated:

        return redirect(

            "ecommerce:account",

            store_slug=store.slug

        )

    # =================================================
    # مفتاح Session خاص بهذا المتجر
    # =================================================

    next_session_key = (
        f"customer_login_next_{store.slug}"
    )

    # =================================================
    # رابط الرجوع
    # =================================================

    next_url = (

        request.GET.get("next")

        or request.POST.get("next")

        or request.session.get(
            next_session_key
        )

    )

    # =================================================
    # التحقق من رابط الرجوع
    # =================================================

    if next_url:

        if url_has_allowed_host_and_scheme(

            next_url,

            allowed_hosts={
                request.get_host()
            },

            require_https=request.is_secure(),

        ):

            request.session[
                next_session_key
            ] = next_url

        else:

            next_url = None

            request.session.pop(
                next_session_key,
                None
            )

    # =================================================
    # تسجيل الدخول
    # =================================================

    if request.method == "POST":

        username = request.POST.get(

            "username",

            ""

        ).strip()

        password = request.POST.get(

            "password",

            ""

        )

        # =================================================
        # التحقق من البيانات
        # =================================================

        if not username or not password:

            return render(

                request,

                "ecommerce/customer_login.html",

                {

                    "store":
                        store,

                    "error":
                        "يرجى إدخال اسم المستخدم وكلمة المرور.",

                }

            )

        # =================================================
        # التحقق من المستخدم
        # =================================================

        user = authenticate(

            request,

            username=username,

            password=password,

        )

        # =================================================
        # بيانات الدخول غير صحيحة
        # =================================================

        if user is None:

            return render(

                request,

                "ecommerce/customer_login.html",

                {

                    "store":
                        store,

                    "error":
                        "اسم المستخدم أو كلمة المرور غير صحيحة.",

                }

            )

        # =================================================
        # تسجيل الدخول
        # =================================================

        login(request, user)

        # نقل سلة الزائر إلى حساب العميل
        merge_guest_cart(request, store, user)
        # =================================================
        # أخذ صفحة الرجوع من Session
        # =================================================

        redirect_url = (
            request.session.pop(
                next_session_key,
                None
            )
        )

        # =================================================
        # الرجوع إلى الصفحة التي كان فيها العميل
        # =================================================

        if redirect_url:

            return redirect(
                redirect_url
            )

        # =================================================
        # إذا لم توجد صفحة سابقة
        # نذهب إلى حساب العميل
        # =================================================

        return redirect(

            "ecommerce:account",

            store_slug=store.slug

        )

    # =================================================
    # عرض صفحة تسجيل الدخول
    # =================================================

    return render(

        request,

        "ecommerce/customer_login.html",

        {

            "store":
                store,

        }

    )

# =====================================================
# إنشاء حساب عميل المتجر
# =====================================================

def customer_register(
    request,
    store_slug
):

    store = get_store(store_slug)

    if request.user.is_authenticated:

        return redirect(

            "ecommerce:account",

            store_slug=store.slug

        )

    if request.method == "POST":

        full_name = request.POST.get(

            "full_name",

            ""

        ).strip()

        username = request.POST.get(

            "username",

            ""

        ).strip()

        email = request.POST.get(

            "email",

            ""

        ).strip()

        password = request.POST.get(

            "password",

            ""

        )

        password_confirm = request.POST.get(

            "password_confirm",

            ""

        )

        # =================================================
        # التحقق
        # =================================================

        if not full_name:

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "الاسم مطلوب.",

                }

            )

        if not username:

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "اسم المستخدم مطلوب.",

                }

            )

        if User.objects.filter(

            username__iexact=username

        ).exists():

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "اسم المستخدم مستخدم بالفعل.",

                }

            )

        if email and User.objects.filter(

            email__iexact=email

        ).exists():

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "البريد الإلكتروني مستخدم بالفعل.",

                }

            )

        if len(password) < 6:

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "كلمة المرور يجب أن تكون 6 أحرف على الأقل.",

                }

            )

        if password != password_confirm:

            return render(

                request,

                "ecommerce/customer_register.html",

                {

                    "store": store,

                    "error":
                        "كلمتا المرور غير متطابقتين.",

                }

            )

        # =================================================
        # إنشاء المستخدم
        # =================================================

        user = User.objects.create_user(

            username=username,

            email=email,

            password=password,

        )

        # =================================================
        # تقسيم الاسم
        # =================================================

        name_parts = full_name.split(
            maxsplit=1
        )

        user.first_name = name_parts[0]

        if len(name_parts) > 1:

            user.last_name = name_parts[1]

        user.save()

        # =================================================
        # تسجيل الدخول
        # =================================================

        login(request, user)

        # نقل سلة الزائر إلى حساب العميل الجديد
        merge_guest_cart(request, store, user)

        return redirect(
            "ecommerce:account",
            store_slug=store.slug,
        )
    return render(

        request,

        "ecommerce/customer_register.html",

        {

            "store": store,

        }

    )


# =====================================================
# تسجيل خروج عميل المتجر
# =====================================================

@login_required
def customer_logout(
    request,
    store_slug
):

    store = get_store(store_slug)

    logout(request)

    return redirect(

        "ecommerce:home",

        store_slug=store.slug

    )


# =====================================================
# حساب العميل
# =====================================================

@login_required
def account(request, store_slug):

    store = get_object_or_404(

        Store,

        slug=store_slug

    )

    # =================================================
    # عنوان الشحن
    # =================================================

    shipping_address = (

        CustomerAddress.objects

        .filter(
            customer=request.user
        )

        .order_by("-id")

        .first()

    )

    context = {

        "store": store,

        "store_slug": store_slug,

        "shipping_address":
            shipping_address,

    }

    return render(

        request,

        "ecommerce/account.html",

        context

    )


# =====================================================
# تعديل حساب العميل
# =====================================================

@login_required
def account_edit(
    request,
    store_slug
):

    store = get_object_or_404(

        Store,

        slug=store_slug

    )

    user = request.user

    # =================================================
    # عنوان الشحن
    # =================================================

    shipping_address = (

        CustomerAddress.objects

        .filter(
            customer=request.user
        )

        .order_by("-id")

        .first()

    )

    # =================================================
    # حفظ التعديلات
    # =================================================

    if request.method == "POST":

        first_name = request.POST.get(

            "first_name",

            ""

        ).strip()

        last_name = request.POST.get(

            "last_name",

            ""

        ).strip()

        email = request.POST.get(

            "email",

            ""

        ).strip()

        phone = request.POST.get(

            "phone",

            ""

        ).strip()

        address = request.POST.get(

            "address",

            ""

        ).strip()

        postal_code = request.POST.get(

            "postal_code",

            ""

        ).strip()

        # =================================================
        # بيانات المستخدم
        # =================================================

        user.first_name = first_name

        user.last_name = last_name

        user.email = email

        user.save()

        # =================================================
        # بيانات عنوان الشحن
        # =================================================

        if shipping_address:

            shipping_address.full_name = (

                f"{first_name} {last_name}"

            ).strip()

            shipping_address.phone = phone

            shipping_address.address = address

            shipping_address.postal_code = (
                postal_code
            )

            shipping_address.is_default = True

            shipping_address.save()

        else:

            CustomerAddress.objects.create(

                customer=user,

                title="عنوان الشحن",

                full_name=(

                    f"{first_name} {last_name}"

                ).strip(),

                phone=phone,

                country="السعودية",

                city="",

                district="",

                address=address,

                postal_code=postal_code,

                is_default=True,

            )

        # =================================================
        # رسالة نجاح
        # =================================================

        messages.success(

            request,

            "تم تحديث بيانات حسابك وعنوان الشحن بنجاح."

        )

        return redirect(

            "ecommerce:account",

            store_slug=store.slug

        )

    # =================================================
    # عرض الصفحة
    # =================================================

    context = {

        "store": store,

        "store_slug": store_slug,

        "user": user,

        "shipping_address":
            shipping_address,

    }

    return render(

        request,

        "ecommerce/account_edit.html",

        context

    )


# =====================================================
# سياسات المتجر
# =====================================================

def store_policy(
    request,
    store_slug,
    policy_type
):

    store = get_store(store_slug)

    # =================================================
    # أنواع السياسات
    # =================================================

    policy_info = {

        "shipping": {

            "title":
                "سياسة الشحن",

            "icon":
                "fa-solid fa-truck-fast",

        },

        "return": {

            "title":
                "سياسة الاسترجاع",

            "icon":
                "fa-solid fa-rotate-left",

        },

        "terms": {

            "title":
                "الشروط والأحكام",

            "icon":
                "fa-solid fa-file-contract",

        },

        "privacy": {

            "title":
                "سياسة الخصوصية",

            "icon":
                "fa-solid fa-shield-halved",

        },

    }

    # =================================================
    # التحقق
    # =================================================

    info = policy_info.get(
        policy_type
    )

    if not info:

        return redirect(

            "ecommerce:home",

            store_slug=store.slug

        )

    # =================================================
    # جلب السياسة
    # =================================================

    policy = StorePolicy.objects.filter(

        store=store,

        policy_type=policy_type,

    ).first()

    # =================================================
    # إذا لم تكن موجودة
    # =================================================

    if not policy:

        policy = {

            "title":
                info["title"],

            "icon":
                info["icon"],

            "content":
                "",

        }

    else:

        policy.icon = info["icon"]

    # =================================================
    # عرض الصفحة
    # =================================================

    return render(

        request,

        "ecommerce/policy.html",

        {

            "store": store,

            "policy": policy,

        }

    )