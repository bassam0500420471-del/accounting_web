from decimal import Decimal


# =====================================================
# Tax categories
# =====================================================

TAX_CATEGORIES = {
    "S": {
        "name": "خاضع للضريبة بالنسبة الأساسية",
        "rate": Decimal("15.00"),
    },
    "Z": {
        "name": "خاضع للضريبة بنسبة صفر",
        "rate": Decimal("0.00"),
    },
    "E": {
        "name": "معفى من الضريبة",
        "rate": Decimal("0.00"),
    },
    "O": {
        "name": "خارج نطاق الضريبة",
        "rate": Decimal("0.00"),
    },
}


# =====================================================
# ZATCA exemption reason codes
# =====================================================

TAX_EXEMPTION_REASONS = {

    "S": {},

    "E": {
        "VATEX-SA-29": "الخدمات المالية",
        "VATEX-SA-29-7": "التأمين على الحياة",
        "VATEX-SA-30": "التوريدات العقارية المعفاة",
    },

    "Z": {
        "VATEX-SA-32": "تصدير السلع",
        "VATEX-SA-33": "تصدير الخدمات",
        "VATEX-SA-34-1": "النقل الدولي للسلع",
        "VATEX-SA-34-2": "النقل الدولي للركاب",
        "VATEX-SA-34-3": "الخدمات المرتبطة بالنقل الدولي للركاب",
        "VATEX-SA-34-4": "وسائل النقل المؤهلة",
        "VATEX-SA-34-5": "الخدمات المؤهلة المرتبطة بالنقل",
        "VATEX-SA-35": "الأدوية والمعدات الطبية المؤهلة",
        "VATEX-SA-36": "المعادن المؤهلة",
        "VATEX-SA-EDU": "التعليم الخاص للمواطنين",
        "VATEX-SA-HEA": "الرعاية الصحية الخاصة للمواطنين",
        "VATEX-SA-MLTRY": "السلع العسكرية المؤهلة",
    },

    "O": {
        "VATEX-SA-OOS": "خارج نطاق ضريبة القيمة المضافة",
    },
}


# =====================================================
# Validate tax classification
# =====================================================

def validate_tax_classification(
    category,
    reason_code="",
    allow_empty=False,
):

    category = str(category or "").strip().upper()

    reason_code = str(reason_code or "").strip().upper()

    if not category and allow_empty:
        return {
            "category": "",
            "rate": None,
            "reason_code": "",
            "reason_label": "",
        }

    if category not in TAX_CATEGORIES:
        raise ValueError(
            "التصنيف الضريبي غير صحيح."
        )

    if category == "S":

        reason_code = ""
        reason_label = ""

    else:

        reasons = TAX_EXEMPTION_REASONS[category]

        if not reason_code:
            raise ValueError(
                "يجب تحديد السبب الضريبي."
            )

        if reason_code not in reasons:
            raise ValueError(
                "السبب الضريبي لا يتوافق مع التصنيف المختار."
            )

        reason_label = reasons[reason_code]

    return {
        "category": category,
        "rate": TAX_CATEGORIES[category]["rate"],
        "reason_code": reason_code,
        "reason_label": reason_label,
    }