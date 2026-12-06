"""
مولّد وفاحص بيانات الطلاب الواقعية لمشروع Masar (جامعة الحسين بن طلال).

المخرجات المفصولة بنظافة تامة داخل مجلد generated_students/ المستقل (دون لمس أي ملف بالمشروع):
1. students_optimizer_json/<id>.json : لتشغيل student_optimizer مباشرة (حقول request.py حصراً).
2. students_ai_timeline.json         : لطالب الذكاء الاصطناعي (التسلسل الزمني الكامل لكل مادة بالسنة والفصل).
3. students_backend.json             : لطالب الباكاند فقط (حقول schema.prisma و seed.js حصراً).
4. students_summary.csv              : ملف Excel بترميز utf-8-sig للمعاينة البصرية فقط.

ملاحظة التعديل السريع:
كل الأعداد والنسب موجودة في قاموس CONFIG بأعلى الملف فقط.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
MASSAR_DIR = ROOT_DIR / "Massar"
COLLEGE_DIR = MASSAR_DIR / "college_optimizer"
STUDENT_OPT_DIR = MASSAR_DIR / "student_optimizer"
OUTPUT_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(STUDENT_OPT_DIR))

from student_planner.eligibility import assess  # noqa: E402
from student_planner.loader import load_timetable  # noqa: E402
from student_planner.planner import plan  # noqa: E402
from student_planner.request import parse_request  # noqa: E402


# ==============================================================================
# توليد هاش bcrypt احتياطي إذا تغيرت كلمة المرور عن القيمة المؤكدة في CONFIG
# ==============================================================================
_BCRYPT_CACHE: dict[tuple[str, int, str], str] = {
    ("Masar@123", 10, "N9qo8uLOickgx2ZMRZoMye"): "$2b$10$hEL1n1IWNyXI9zxPnjJbSupl8PGl1SbjQVV7AbaBVfwqVHSmQEOse",
}


def compute_bcryptjs_hash(password: str, cost: int = 10, salt_b64_22: str = "N9qo8uLOickgx2ZMRZoMye") -> str:
    cache_key = (password, cost, salt_b64_22)
    if cache_key in _BCRYPT_CACHE:
        return _BCRYPT_CACHE[cache_key]

    total_bits = (18 + 1024) * 32 + 64
    scale = 1 << total_bits

    def _atan_inv_int(x: int) -> int:
        x2 = x * x
        num = scale // x
        total = num
        k = 3
        sign = -1
        while True:
            num //= x2
            term = num // k
            if term == 0:
                break
            total += sign * term
            sign = -sign
            k += 2
        return total

    pi_scaled = 4 * (4 * _atan_inv_int(5) - _atan_inv_int(239))
    frac = pi_scaled - 3 * scale
    words = [((frac >> (total_bits - 32 * (i + 1))) & 0xFFFFFFFF) for i in range(18 + 1024)]

    b64 = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    rev = {c: i for i, c in enumerate(b64)}

    def _decode(s: str) -> bytes:
        out, i = bytearray(), 0
        while i < len(s):
            c1, c2 = rev[s[i]], rev[s[i + 1]]
            out.append(((c1 << 2) | (c2 >> 4)) & 0xFF)
            if i + 2 >= len(s):
                break
            c3 = rev[s[i + 2]]
            out.append(((c2 << 4) | (c3 >> 2)) & 0xFF)
            if i + 3 >= len(s):
                break
            c4 = rev[s[i + 3]]
            out.append(((c3 << 6) | c4) & 0xFF)
            i += 4
        return bytes(out)

    def _encode(b: bytes) -> str:
        out: list[str] = []
        for i in range(0, len(b), 3):
            c1 = b[i]
            out.append(b64[c1 >> 2])
            c1 = (c1 & 0x03) << 4
            if i + 1 >= len(b):
                out.append(b64[c1])
                break
            c2 = b[i + 1]
            c1 |= c2 >> 4
            out.append(b64[c1])
            c1 = (c2 & 0x0F) << 2
            if i + 2 >= len(b):
                out.append(b64[c1])
                break
            c3 = b[i + 2]
            c1 |= c3 >> 6
            out.append(b64[c1])
            out.append(b64[c3 & 0x3F])
        return "".join(out)

    pw_bytes = password.encode("utf-8") + b"\x00"
    salt_bytes = _decode(salt_b64_22)[:16]
    p = list(words[:18])
    s0, s1, s2, s3 = list(words[18:274]), list(words[274:530]), list(words[530:786]), list(words[786:1042])

    def _key_words(data: bytes) -> list[int]:
        res, pos, n = [], 0, len(data)
        for _ in range(18):
            w = 0
            for _ in range(4):
                w = ((w << 8) | data[pos]) & 0xFFFFFFFF
                pos = (pos + 1) % n
            res.append(w)
        return res

    pw_w18 = _key_words(pw_bytes)
    salt_w18 = _key_words(salt_bytes)
    salt_pairs = [(salt_w18[(2 * k) % 4], salt_w18[(2 * k + 1) % 4]) for k in range(521)]

    def _enc(xl: int, xr: int) -> tuple[int, int]:
        p0, p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11, p12, p13, p14, p15, p16, p17 = p
        for pk in (p0, p1, p2, p3, p4, p5, p6, p7, p8, p9, p10, p11, p12, p13, p14, p15):
            xl ^= pk
            xr ^= ((((s0[xl >> 24] + s1[(xl >> 16) & 0xFF]) & 0xFFFFFFFF) ^ s2[(xl >> 8) & 0xFF]) + s3[xl & 0xFF]) & 0xFFFFFFFF
            xl, xr = xr, xl
        return xr ^ p17, xl ^ p16

    for i in range(18):
        p[i] ^= pw_w18[i]
    xl = xr = idx = 0
    for i in range(0, 18, 2):
        w1, w2 = salt_pairs[idx]; idx += 1
        xl, xr = _enc(xl ^ w1, xr ^ w2)
        p[i], p[i + 1] = xl, xr
    for sb in (s0, s1, s2, s3):
        for j in range(0, 256, 2):
            w1, w2 = salt_pairs[idx]; idx += 1
            xl, xr = _enc(xl ^ w1, xr ^ w2)
            sb[j], sb[j + 1] = xl, xr

    def _expand_zero(kw: list[int]):
        for i in range(18):
            p[i] ^= kw[i]
        xl2 = xr2 = 0
        for i in range(0, 18, 2):
            xl2, xr2 = _enc(xl2, xr2)
            p[i], p[i + 1] = xl2, xr2
        for sb in (s0, s1, s2, s3):
            for j in range(0, 256, 2):
                xl2, xr2 = _enc(xl2, xr2)
                sb[j], sb[j + 1] = xl2, xr2

    for _ in range(1 << cost):
        _expand_zero(pw_w18)
        _expand_zero(salt_w18)

    ctext = list(struct.unpack(">6I", b"OrpheanBeholderScryDoubt"))
    for i in range(0, 6, 2):
        xl, xr = ctext[i], ctext[i + 1]
        for _ in range(64):
            xl, xr = _enc(xl, xr)
        ctext[i], ctext[i + 1] = xl, xr

    digest = struct.pack(">6I", *ctext)[:23]
    out_hash = f"$2a${cost:02d}${_encode(salt_bytes)}{_encode(digest)}"
    _BCRYPT_CACHE[cache_key] = out_hash
    return out_hash


# ==============================================================================
# CONFIG — الإعدادات المركزية القابلة للتعديل الفوري
# ==============================================================================
CONFIG = {
    "SEED": 20262027,
    "DEFAULT_PASSWORD": "Masar@123",
    "DEFAULT_PASSWORD_HASH": "$2b$10$hEL1n1IWNyXI9zxPnjJbSupl8PGl1SbjQVV7AbaBVfwqVHSmQEOse",
    "BCRYPT_ROUNDS": 10,

    "CURRENT_ACADEMIC_YEAR": "2026/2027",
    "CURRENT_TERM": "FIRST",

    # 1) أعداد التخصصات الكلية
    "MAJOR_TOTALS": {
        "CIS": 192,
        "SE": 190,
        "CS": 188,
        "AI": 171,
        "CYBER": 150,
    },

    # أول جيل فُتح فيه كل تخصص (CYBER بدأ من 2007 فقط؛ البقية من 2004)
    "MAJOR_MIN_COHORT": {
        "CIS": 2004,
        "SE": 2004,
        "CS": 2004,
        "AI": 2004,
        "CYBER": 2007,
    },

    # الأجيال التي تُعامل بنظام معادلة الخطة القديمة (حزم نظري + مختبر مدمجة) — فارغة في v2 لتوحيد الجميع على خطة 2026 الجديدة
    "LEGACY_EQUATED_COHORTS": [],

    # ثنائيات (المادة النظرية، المختبر المرافق) التي كانت مدمجة بالخطة القديمة وتُعامل كحزمة واحدة لـ 2004–2006
    "LECTURE_LAB_BUNDLE_CANDIDATES": [
        ("0612117", "0612118"),  # لغة برمجة (2) + مختبرها
        ("0612214", "0612215"),  # البرمجة الشيئية (1) + مختبرها
        ("0612222", "0612223"),  # تراكيب البيانات + مختبرها
        ("0612321", "0612333"),  # خوارزميات الحاسوب + مختبرها
        ("0612316", "0612317"),  # البرمجة بلغة مرئية (1) + مختبرها
        ("0612318", "0612329"),  # البرمجة الشيئية (2) + مختبرها
        ("0612413", "0612414"),  # البرمجة بلغة مرئية (2) + مختبرها
        ("0615201", "0615204"),  # برمجة علوم البيانات + مختبرها
        ("0615205", "0615206"),  # أساسيات علم البيانات + مختبرها
        ("0615207", "0615208"),  # هندسة البيانات + مختبرها
        ("0613456", "0613457"),  # إدارة نظم قواعد البيانات + مختبرها
        ("0612341", "0612347"),  # برمجة الإنترنت + مختبرها
        ("0615433", "0615435"),  # إنترنت الأشياء + مختبرها
        ("0511231", "0511234"),  # تصميم الدارات المنطقية + مختبرها (CYBER)
        ("0612332", "0511336"),  # مقدمة في شبكات الحاسوب + مختبرها (CYBER)
        ("0612435", "0512443"),  # أمن الحاسوب والشبكات + مختبرها (CYBER)
    ],

    # اختياري: جدول أعداد مباشر لكل (جيل -> {تخصص: عدد}) عند جلب إحصائية رسمية من الجامعة
    "EXACT_COHORT_MAJOR_MATRIX": None,
    "COHORT_MAJOR_OVERRIDES": {
        2007: {
            "CYBER": 35,
            "CIS": 50,
            "SE": 49,
            "CS": 49,
            "AI": 49,
        },
        2008: {
            "CYBER": 48,
            "CIS": 53,
            "SE": 53,
            "CS": 52,
            "AI": 52,
        },
    },

    # خريطة رموز التخصصات للباكاند
    "BACKEND_MAJOR_MAP": {
        "CIS": {"code": "CIS", "num": "23", "name_ar": "نظم المعلومات الحاسوبية"},
        "SE": {"code": "SE", "num": "24", "name_ar": "هندسة البرمجيات"},
        "CS": {"code": "CS", "num": "22", "name_ar": "علم الحاسوب"},
        "AI": {"code": "DS", "num": "25", "name_ar": "علم البيانات والذكاء الاصطناعي"},
        "CYBER": {"code": "CYB", "num": "26", "name_ar": "الأمن السيبراني"},
    },
    "ADMISSION_TYPE": "1",
    "FACULTY_NUMBER": "06",

    # 2) توزيع الأجيال
    "COHORTS": {
        2004: {"entry_year": 2022, "weight": 0.05, "exact_count": 45},
        2005: {"entry_year": 2023, "weight": 0.17, "exact_count": 151},
        2006: {"entry_year": 2024, "weight": 0.23, "exact_count": 205},
        2007: {"entry_year": 2025, "weight": 0.26, "exact_count": 232},
        2008: {"entry_year": 2026, "weight": 0.29, "exact_count": 258},
    },

    # 3) توزيع المعدلات التراكمية على القدامى (2004–2007) — السقف الواقعي <= 93.90
    "GPA_TIERS_OVERALL": {
        "excellent": {"label_ar": "امتياز", "range": (84.00, 93.90), "weight": 0.07},
        "very_good": {"label_ar": "جيد جداً", "range": (76.00, 83.99), "weight": 0.23},
        "good": {"label_ar": "جيد", "range": (68.00, 75.99), "weight": 0.43},
        "pass": {"label_ar": "مقبول", "range": (60.00, 67.99), "weight": 0.23},
        "struggling": {"label_ar": "متعثر", "range": (50.50, 59.99), "weight": 0.04},
    },
    # أقصى عدد طلاب في شريحة التسعينات (90.00–93.90) داخل الجيل الواحد
    "MAX_90_PLUS_PER_COHORT": 4,
    "MAX_90_PLUS_BY_COHORT": {
        2005: 5,
        2006: 7,
        2007: 9,
    },
    "GPA_HARD_CEILING": 93.90,
    # عدد طلاب ظاهرة إعادة مادة ناجحة لرفع المعدل لكل جيل (من جيد/جيد جداً)
    "IMPROVEMENT_RETAKE_COUNT_BY_COHORT": {
        2004: 3,
        2005: 3,
        2006: 5,
        2007: 3,
    },
    # عدد الطلاب الذين مرّ عليهم "فصل أونلاين كامل" داخل كل جيل قديم (كظاهرة واقعية بجامعة الحسين)
    "ONLINE_FULL_SEMESTER_COUNT_BY_COHORT": {
        2005: 4,
        2006: 4,
        2007: 2,
    },
    "ONLINE_FULL_SUMMER_COUNT_BY_COHORT": {
        2007: 20,
    },
    "REMEDIAL_FAIL_SEM2_CONFIG_2007": {
        "pass_summer": 5,
        "unretaken": 2,
    },
    # معامل ضبط نسبة الرسوب لجيل 2006 (~200–215 محاولة رقمية) وجيل 2007
    "FAIL_RATE_MULTIPLIER_BY_COHORT": {
        2006: 0.62,
        2007: 0.90,
    },
    "ONLINE_ELIGIBLE_EXTRA_CODES": [
        "0202100", "0613434", "0613102", "0616151", "0511233",
        "0612491", "0613491", "0614491", "0615491", "0616491",
    ],
    # شروط لوحة الشرف المعتمدة للدمج النهائي لكل الأجيال (جامعة الحسين بن طلال)
    "HONOR_BOARD_RULES": {
        "MIN_ACTUAL_SEMESTER_HOURS": 15,
        "MIN_SEMESTER_GPA": 84.00,
        "ALLOWED_TERMS": ["FIRST", "SECOND"],
        "TOP_N": 10,
        "PUBLISHED_TOP_N": 5,
    },

    "GPA_COHORT_CUSTOM_WEIGHTS": {
        2004: {
            "excellent": 4 / 45,
            "very_good": 10 / 45,
            "good": 15 / 45,
            "pass": 12 / 45,
            "struggling": 4 / 45,
        },
        2005: {
            "excellent": 15 / 151,
            "very_good": 46 / 151,
            "good": 50 / 151,
            "pass": 35 / 151,
            "struggling": 5 / 151,
        },
        2006: {
            "excellent": 25 / 205,
            "very_good": 80 / 205,
            "good": 50 / 205,
            "pass": 35 / 205,
            "struggling": 15 / 205,
        },
        2007: {
            "excellent": 32 / 232,
            "very_good": 76 / 232,
            "good": 76 / 232,
            "pass": 30 / 232,
            "struggling": 18 / 232,
        },
    },

    # 4) منحنى محاولات الرسوب حسب التقدير + قواعد الفئات ومستوى السنة
    "FAILURE_CURVE_BY_TIER": {
        "excellent": [(0, 0.80), (1, 0.16), (2, 0.04)],
        "very_good": [(0, 0.32), (1, 0.43), (2, 0.20), (3, 0.05)],
        "good": [(0, 0.14), (1, 0.28), (2, 0.35), (3, 0.18), (4, 0.05)],
        "pass": [(2, 0.30), (3, 0.36), (4, 0.24), (5, 0.10)],
        "struggling": [(4, 0.26), (5, 0.36), (6, 0.24), (7, 0.14)],
    },
    "FAILURE_CURVE_BY_TIER_2007": {
        "excellent": [(0, 0.96), (1, 0.04)],
        "very_good": [(0, 0.88), (1, 0.11), (2, 0.01)],
        "good": [(0, 0.76), (1, 0.21), (2, 0.03)],
        "pass": [(0, 0.50), (1, 0.38), (2, 0.12)],
        "struggling": [(0, 0.28), (1, 0.44), (2, 0.22), (3, 0.06)],
    },
    "MAX_FAILS_SAME_COURSE": 2,

    "FAILURE_DISTRIBUTION_RULES": {
        "UNIV_ELECTIVE_MAX_TOTAL": 3,
        "UNIV_ELECTIVE_MAX_PER_COURSE": 1,
        "UNIV_COMPULSORY_MAX_TOTAL": 10,
        "UNIV_COMPULSORY_ALLOWED_CAPS": {
            "0201101": 5,  # عربي 101
            "0202101": 4,  # إنجليزي 101
            "0250100": 1,  # تربية وطنية (رسوب واحد فقط)
        },
        "ALLOWED_CORE_CATEGORIES": ["تخصص إجباري", "كلية إجباري"],
        "COURSE_LEVEL_WEIGHTS": {
            1: 0.28,
            2: 0.52,
            3: 2.15,
            4: 2.35,
        },
        "EARLY_SEM_FAIL_WEIGHT": 0.40,
        "LATE_SEM_FAIL_WEIGHT": 2.80,
    },

    # 5) توزيع امتحانات المستوى / الاستدراكي المحدّث (0 ساعة بكل الأحوال نهائياً)
    # 5% فقط اجتازوا الـ 3 امتحانات مستوى معاً، والباقي يتوزع على 1 و 2 و 3 مواد استدراكية
    "REMEDIAL_REQUIRED_WEIGHTS": {
        0: 0.05,  # نجح بالـ 3 امتحانات مستوى (معفي من الثلاثة)
        1: 0.52,  # رسب بامتحان مستوى واحد
        2: 0.35,  # رسب بامتحانين مستوى
        3: 0.08,  # رسب بالـ 3 امتحانات مستوى
    },
    "REMEDIAL_COURSES": ["0201099", "0202099", "0612099"],
    "PLACEMENT_EXAMS": {
        "0201099": "0201098",
        "0202099": "0202098",
        "0612099": "0612098",
    },

    # 6) إعدادات محرك "موجات الفصول" (FIRST vs SECOND vs BALANCED + تقييد التخصص بالصيفي)
    "WAVE_SETTINGS": {
        # الجذور التأسيسية التي تنزل في الفصل الأول (فصل 1) بكثافة عالية
        "SEM1_FIRST_ROOTS": ["0612112", "0613101"],
        # الجذور التي تنزل في الفصل الثاني (فصل 2) بكثافة عالية (لأن الفصل الأول 12 ساعة)
        "SEM2_SECOND_ROOTS": ["0612102", "0616151"],
        # المواد المتوزعة بالتوازي بين الفصل الأول والثاني
        "BALANCED_COURSES": ["0302106", "0303106"],
        # قوة تفضيل الموجة للطالب المتوازن مقابل الانتقائي (مخففة لمنع التكتل الساحق فوق ~80%)
        "MATCH_WAVE_BONUS_BALANCED": -2.1,
        "OFF_WAVE_PENALTY_BALANCED": 2.1,
        "MATCH_WAVE_BONUS_SELECTIVE": -1.0,
        "OFF_WAVE_PENALTY_SELECTIVE": 0.9,
        # حصص صيفي مضبوطة لبرمجة 1 وبرمجة 2 + مختبرها وتبديل مواد الفصل الأول دون تأجيل
        "PROG1_SUMMER_TARGET_BY_COHORT": {2004: 3, 2005: 7, 2006: 10, 2007: 14},
        "PROG2_SUMMER_TARGET_BY_COHORT": {2004: 5, 2005: 14, 2006: 20, 2007: 24},
        "INTRO_IT_SUMMER_TARGET_2007": 12,
        "DISCRETE_SUMMER_TARGET_2007": 14,
        "PROG1_SEM2_SHIFT_RATIO": 0.13,
        "INTRO_IT_SEM2_SHIFT_RATIO": 0.26,
        # نسبة الطلاب الذين يُسمح لهم بأخذ مواد سلسلة التخصص بالصيفي (تعادل شعبة أو شعبتين فقط)
        "SUMMER_IT_CHAIN_ALLOW_PROB": 0.18,
        # أهم المواد المشتركة لعرض ملخص الموجة في نهاية التشغيل
        "KEY_WAVE_REPORT_COURSES": [
            "0613101",  # أساسيات في تكنولوجيا المعلومات
            "0612112",  # لغة برمجة (1)
            "0612102",  # الرياضيات المتقطعة
            "0612117",  # لغة برمجة (2)
            "0612214",  # البرمجة الشيئية (1)
            "0612222",  # تراكيب البيانات
            "0612321",  # خوارزميات الحاسوب
            "0302106",  # تفاضل وتكامل لطلبة الحاسوب
        ],
    },

    # 7) توزيع السير الدراسي والتخرج داخل كل جيل ("شغل زمان" محفوظ بالكامل)
    "TRACKS_BY_COHORT": {
        2004: [
            {"id": "grad_now_training_only", "label_ar": "خريج هذا الفصل (تدريب ميداني فقط)", "weight": 14 / 45,
             "course_hours_range": (129, 129), "training_done": False, "deferred_choices": [(0, 0.65), (1, 0.35)]},
            {"id": "grad_now_final_courses", "label_ar": "خريج هذا الفصل (آخر مواد التخرج)", "weight": 17 / 45,
             "course_hours_range": (111, 120), "training_done": True, "deferred_choices": [(0, 0.55), (1, 0.45)]},
            {"id": "grad_next_term_leave_training", "label_ar": "خريج الفصل الثاني (ينهي المواد الآن والتدريب للثاني)", "weight": 8 / 45,
             "course_hours_range": (111, 117), "training_done": False, "deferred_choices": [(0, 0.45), (1, 0.45), (2, 0.10)]},
            {"id": "grad_next_term_two_light", "label_ar": "خريج الفصل الثاني (موزع على فصلين)", "weight": 4 / 45,
             "course_hours_range": (96, 105), "training_done": True, "deferred_choices": [(0, 0.35), (1, 0.50), (2, 0.15)]},
            {"id": "delayed_2004", "label_ar": "متأخر للصيفي أو بعده (تأجيل/تعثر)", "weight": 2 / 45,
             "course_hours_range": (81, 90), "training_done": False, "deferred_choices": [(1, 0.40), (2, 0.60)]},
        ],
        2005: [
            # 1) خريجو 3.5 سنة في هذا الفصل 2026/2027 FIRST (15 طالباً = 2 تدريب فقط + 13 آخر مواد)
            {"id": "fast_3_5y_training_now", "label_ar": "خريج 3.5 سنة بالأول (تدريب ميداني فقط الآن)", "weight": 2 / 151, "exact_count": 2,
             "course_hours_range": (129, 129), "training_done": False, "deferred_choices": [(0, 1.0)]},
            {"id": "fast_3_5y_courses_now", "label_ar": "خريج 3.5 سنة بالأول (آخر مواد التخرج الآن)", "weight": 13 / 151, "exact_count": 13,
             "course_hours_range": (111, 120), "training_done": True, "deferred_choices": [(0, 1.0)]},

            # 2) يختمون كل المواد الآن ويبقى التدريب فقط للفصل الثاني 2026/2027 SECOND (25 طالباً)
            {"id": "normal_leave_training_sem2", "label_ar": "خريج الفصل الثاني (ينهي المواد الآن ويبقى التدريب للثاني)", "weight": 25 / 151, "exact_count": 25,
             "course_hours_range": (111, 120), "training_done": False, "deferred_choices": [(0, 0.92), (1, 0.08)]},

            # 3) خريجو الفصل الثاني 2026/2027 SECOND مع تنوع كل الأحمال المتبقية للثاني (60 طالباً)
            {"id": "grad_sem2_rem_online_3_6", "label_ar": "خريج الفصل الثاني (يتبقى له 3–6 ساعات أونلاين للثاني)", "weight": 2 / 151, "exact_count": 2,
             "course_hours_range": (108, 111), "training_done": True, "deferred_choices": [(0, 1.0)]},
            {"id": "grad_sem2_rem_6_9", "label_ar": "خريج الفصل الثاني (يتبقى له 6–9 ساعات وجاهي للثاني)", "weight": 12 / 151, "exact_count": 12,
             "course_hours_range": (105, 108), "training_done": True, "deferred_choices": [(0, 0.92), (1, 0.08)]},
            {"id": "grad_sem2_rem_12", "label_ar": "خريج الفصل الثاني (يتبقى له 12 ساعة للثاني)", "weight": 14 / 151, "exact_count": 14,
             "course_hours_range": (102, 105), "training_done": True, "deferred_choices": [(0, 0.90), (1, 0.10)]},
            {"id": "grad_sem2_rem_15", "label_ar": "خريج الفصل الثاني (يتبقى له 15 ساعة للثاني)", "weight": 16 / 151, "exact_count": 16,
             "course_hours_range": (96, 99), "training_done": True, "deferred_choices": [(0, 0.88), (1, 0.12)]},
            {"id": "grad_sem2_rem_18", "label_ar": "خريج الفصل الثاني (يتبقى له 18 ساعة للثاني)", "weight": 11 / 151, "exact_count": 11,
             "course_hours_range": (93, 96), "training_done": True, "deferred_choices": [(0, 0.85), (1, 0.15)]},
            {"id": "grad_sem2_rem_21", "label_ar": "خريج الفصل الثاني (يتبقى له عبء تخرج 21 ساعة للثاني)", "weight": 5 / 151, "exact_count": 5,
             "course_hours_range": (90, 93), "training_done": True, "deferred_choices": [(0, 0.80), (1, 0.20)]},

            # 4) خريجو الصيفي 2026/2027 SUMMER موزعين على 3 تدريب / 6 مواد / 9 مواد (21 طالباً)
            {"id": "grad_summer_2005_training_3h", "label_ar": "خريج صيفي 2026/2027 (يتبقى التدريب 3 ساعات بالصيفي)", "weight": 7 / 151, "exact_count": 7,
             "course_hours_range": (93, 99), "training_done": False, "deferred_choices": [(0, 0.85), (1, 0.15)]},
            {"id": "grad_summer_2005_courses_6h", "label_ar": "خريج صيفي 2026/2027 (يتبقى 6 ساعات مواد بالصيفي)", "weight": 7 / 151, "exact_count": 7,
             "course_hours_range": (93, 96), "training_done": True, "deferred_choices": [(0, 0.85), (1, 0.15)]},
            {"id": "grad_summer_2005_courses_9h", "label_ar": "خريج صيفي 2026/2027 (يتبقى 9 ساعات مواد بالصيفي)", "weight": 7 / 151, "exact_count": 7,
             "course_hours_range": (90, 92), "training_done": True, "deferred_choices": [(0, 0.80), (1, 0.20)]},

            # 5) متأخرون مع دفعة 2006 عبر فصول 2027/2028 الثلاثة (25 طالباً = 12 + 9 + 4)
            {"id": "delayed_2006_first", "label_ar": "متأخر مع 2006 (خريج 2027/2028 فصل أول)", "weight": 12 / 151, "exact_count": 12,
             "course_hours_range": (78, 89), "training_done": False, "deferred_choices": [(0, 0.55), (1, 0.45)]},
            {"id": "delayed_2006_second", "label_ar": "متأخر مع 2006 (خريج 2027/2028 فصل ثاني)", "weight": 9 / 151, "exact_count": 9,
             "course_hours_range": (66, 77), "training_done": False, "deferred_choices": [(0, 0.35), (1, 0.55), (2, 0.10)]},
            {"id": "delayed_2006_summer", "label_ar": "متأخر مع 2006 (خريج 2027/2028 صيفي)", "weight": 4 / 151, "exact_count": 4,
             "course_hours_range": (57, 65), "training_done": False, "deferred_choices": [(1, 0.65), (2, 0.35)]},

            # 6) متأخرون كثيراً مع دفعة 2007 (5 طلاب فقط)
            {"id": "heavily_delayed_with_2007", "label_ar": "متأخر كثيراً مع دفعة 2007 (تأجيل/تعثر)", "weight": 5 / 151, "exact_count": 5,
             "course_hours_range": (39, 54), "training_done": False, "deferred_choices": [(1, 0.40), (2, 0.60)]},
        ],
        2006: [
            {"id": "normal_2006", "label_ar": "طبيعي سنة ثالثة", "weight": 150 / 205, "exact_count": 150,
             "course_hours_range": (57, 69), "training_done": False, "deferred_choices": [(0, 0.93), (1, 0.07)]},
            {"id": "ahead_2006", "label_ar": "متقدم بصيفيات وساحب بمواد تخصص", "weight": 41 / 205, "exact_count": 41,
             "course_hours_range": (72, 81), "training_done": False, "deferred_choices": [(0, 1.0)]},
            {"id": "delayed_2006", "label_ar": "متأخر (تأجيل فصل/فصلين أو أحمال خفيفة بدون صيفي)", "weight": 14 / 205, "exact_count": 14,
             "course_hours_range": (39, 54), "training_done": False, "deferred_choices": [(0, 0.43), (1, 0.39), (2, 0.18)]},
        ],
        2007: [
            {"id": "normal_2007", "label_ar": "طبيعي سنة ثانية", "weight": 150 / 232, "exact_count": 150,
             "course_hours_range": (24, 33), "training_done": False, "deferred_choices": [(0, 1.0)]},
            {"id": "ahead_2007", "label_ar": "متقدم مع صيفي", "weight": 64 / 232, "exact_count": 64,
             "course_hours_range": (34, 40), "training_done": False, "deferred_choices": [(0, 1.0)]},
            {"id": "delayed_2007", "label_ar": "متأخر/مؤجل", "weight": 18 / 232, "exact_count": 18,
             "course_hours_range": (12, 21), "training_done": False, "deferred_choices": [(0, 0.50), (1, 0.50)]},
        ],
        2008: [
            {"id": "freshman_2008", "label_ar": "مستجد سنة أولى", "weight": 1.00,
             "course_hours_range": (0, 0), "training_done": False, "deferred_choices": [(0, 1.0)]},
        ],
    },

    "TREE_STYLES": [
        ("balanced_tree", "متوازن على الخطة الشجرية", 0.48),
        ("selective_deep_it", "انتقائي يركز على سلاسل التخصص ويؤخر مواد جانبية", 0.32),
        ("math_theory_branch", "مائل لفرع الرياضيات المتقطعة والنظريات مبكراً", 0.12),
        ("univ_early_focus", "مكثف متطلبات جامعة وكلية مبكراً", 0.08),
    ],

    "PRIOR_STUDY_UNLOCK_PROB": 0.0,
    "UNIVERSITY_ELECTIVE_CREDITS": 9,
    "BASKET_MAX_CREDITS": 3,
    "MAJOR_ELECTIVE_CREDITS": 9,
    "SUMMER_MAX_CREDITS": 10,
    "REGULAR_MAX_CREDITS": 18,
    "GRAD_TERM_MAX_CREDITS": 21,

    "PUBLISHED_RESULT_JSON": str(
        COLLEGE_DIR / "extra information" / "masar_v2_output" / "result.json"
    ),
}

PAST_SEMESTERS = [
    ("2022/2023", "FIRST", 2022),
    ("2022/2023", "SECOND", 2022),
    ("2022/2023", "SUMMER", 2022),
    ("2023/2024", "FIRST", 2023),
    ("2023/2024", "SECOND", 2023),
    ("2023/2024", "SUMMER", 2023),
    ("2024/2025", "FIRST", 2024),
    ("2024/2025", "SECOND", 2024),
    ("2024/2025", "SUMMER", 2024),
    ("2025/2026", "FIRST", 2025),
    ("2025/2026", "SECOND", 2025),
    ("2025/2026", "SUMMER", 2025),
]
SEMESTER_ORDER = {(ay, tm): idx for idx, (ay, tm, _) in enumerate(PAST_SEMESTERS)}

FIRST_NAMES_M = [
    "محمد", "أحمد", "عمر", "خالد", "يوسف", "إبراهيم", "عبدالله", "سامر",
    "ليث", "زيد", "حمزة", "مؤمن", "طارق", "باسل", "أنس", "قصي", "ينال", "صهيب",
]
FIRST_NAMES_F = [
    "سارة", "لينا", "رند", "هبة", "دانا", "ريم", "آية", "تقوى",
    "نور", "ملك", "جنى", "سجى", "رهف", "تالا", "ديما", "بيان", "شهد", "لين",
]
LAST_NAMES = [
    "الحنيطي", "المعايطة", "الشرفات", "العدوان", "الخوالدة", "الطراونة",
    "السرحان", "الصرايرة", "الحجايا", "العمرو", "النعيمات", "الربيع",
    "البطوش", "الهويمل", "الكساسبة", "الضمور", "الجعافرة", "المغربي",
]


# ==============================================================================
# دوال التوزيع الصحيح وبناء المصفوفات
# ==============================================================================
def apportion(total: int, weights: dict[str | int, float]) -> dict[str | int, int]:
    if total == 0:
        return {k: 0 for k in weights}
    w_sum = sum(weights.values())
    if w_sum <= 0:
        raise ValueError("مجموع الأوزان يجب أن يكون موجباً.")
    raw = {k: (total * w / w_sum) for k, w in weights.items()}
    floored = {k: int(math.floor(v)) for k, v in raw.items()}
    rem = total - sum(floored.values())
    order = sorted(weights.keys(), key=lambda k: (raw[k] - floored[k], weights[k]), reverse=True)
    for k in order[:rem]:
        floored[k] += 1
    return floored


def build_cohort_major_matrix(cfg: dict) -> dict[int, dict[str, int]]:
    if cfg["EXACT_COHORT_MAJOR_MATRIX"] is not None:
        return {int(c): dict(m) for c, m in cfg["EXACT_COHORT_MAJOR_MATRIX"].items()}

    major_totals = dict(cfg["MAJOR_TOTALS"])
    min_cohort_map = cfg.get("MAJOR_MIN_COHORT", {})
    grand_total = sum(major_totals.values())
    majors = list(major_totals.keys())
    cohorts = sorted(cfg["COHORTS"].keys())

    if all(cfg["COHORTS"][c].get("exact_count") is not None for c in cohorts):
        cohort_targets = {c: int(cfg["COHORTS"][c]["exact_count"]) for c in cohorts}
        if sum(cohort_targets.values()) != grand_total:
            cohort_targets = apportion(grand_total, {c: cfg["COHORTS"][c]["weight"] for c in cohorts})
    else:
        cohort_targets = apportion(grand_total, {c: cfg["COHORTS"][c]["weight"] for c in cohorts})

    matrix: dict[int, dict[str, int]] = {c: {m: 0 for m in majors} for c in cohorts}
    rem_cohort_cap = dict(cohort_targets)
    rem_major_totals = dict(major_totals)

    restricted = [m for m in majors if min_cohort_map.get(m, cohorts[0]) > cohorts[0]]
    restricted.sort(key=lambda m: min_cohort_map[m], reverse=True)

    for m in restricted:
        allowed_c = [c for c in cohorts if c >= min_cohort_map[m]]
        alloc = apportion(rem_major_totals[m], {c: rem_cohort_cap[c] for c in allowed_c})
        for c, val in alloc.items():
            matrix[c][m] = val
            rem_cohort_cap[c] -= val
        rem_major_totals.pop(m)

    open_majors = [m for m in majors if m in rem_major_totals]
    for c in cohorts:
        allowed_open = {m: rem_major_totals[m] for m in open_majors if c >= min_cohort_map.get(m, cohorts[0])}
        alloc = apportion(rem_cohort_cap[c], allowed_open)
        for m, val in alloc.items():
            matrix[c][m] = val

    for _ in range(300):
        col_diff = {m: major_totals[m] - sum(matrix[c][m] for c in cohorts) for m in open_majors}
        if all(v == 0 for v in col_diff.values()):
            break
        over_m = [m for m, d in col_diff.items() if d < 0]
        under_m = [m for m, d in col_diff.items() if d > 0]
        if not over_m or not under_m:
            break
        m_from, m_to = over_m[0], under_m[0]
        valid_c = [
            c for c in cohorts
            if c >= min_cohort_map.get(m_from, cohorts[0])
            and c >= min_cohort_map.get(m_to, cohorts[0])
            and matrix[c][m_from] > 0
        ]
        if not valid_c:
            break
        best_c = max(valid_c, key=lambda c: matrix[c][m_from])
        matrix[best_c][m_from] -= 1
        matrix[best_c][m_to] += 1

    for c_ov, m_ov in cfg.get("COHORT_MAJOR_OVERRIDES", {}).items():
        matrix[int(c_ov)] = dict(m_ov)

    return matrix


def build_gpa_quotas_by_cohort(cfg: dict, cohort_totals: dict[int, int]) -> dict[int, dict[str, int]]:
    old_cohorts = [c for c in cohort_totals if cfg["COHORTS"][c]["entry_year"] < 2026]
    total_old = sum(cohort_totals[c] for c in old_cohorts)
    overall_targets = apportion(
        total_old, {t: info["weight"] for t, info in cfg["GPA_TIERS_OVERALL"].items()}
    )

    result: dict[int, dict[str, int]] = {}
    remaining_targets = dict(overall_targets)
    custom = cfg.get("GPA_COHORT_CUSTOM_WEIGHTS", {})

    for c in old_cohorts:
        if c in custom:
            result[c] = apportion(cohort_totals[c], custom[c])
            for t, cnt in result[c].items():
                remaining_targets[t] = max(0, remaining_targets[t] - cnt)

    other_cohorts = [c for c in old_cohorts if c not in custom]
    rem_weights = {t: max(1e-6, remaining_targets[t]) for t in overall_targets}
    for c in other_cohorts:
        result[c] = apportion(cohort_totals[c], rem_weights)

    tiers = list(overall_targets.keys())
    for _ in range(100):
        diff = {t: remaining_targets[t] - sum(result[c][t] for c in other_cohorts) for t in tiers}
        if all(v == 0 for v in diff.values()) or not other_cohorts:
            break
        over_t = [t for t, d in diff.items() if d < 0]
        under_t = [t for t, d in diff.items() if d > 0]
        if not over_t or not under_t:
            break
        t_from, t_to = over_t[0], under_t[0]
        best_c = max(other_cohorts, key=lambda c: result[c][t_from])
        if result[best_c][t_from] > 0:
            result[best_c][t_from] -= 1
            result[best_c][t_to] += 1

    return result


# ==============================================================================
# محلل شجرة التخصص + استنتاج "موجة الفصل الطبيعية" وحزم (نظري + مختبر) ديناميكياً
# ==============================================================================
class ProgramAnalyzer:
    def __init__(self, program_id: str, rows: dict[str, dict], table):
        self.program_id = program_id
        self.rows = rows
        self.table = table
        self.offered_now = set(table.sections.keys()) | set(table.activities.keys())

        self.children: dict[str, set[str]] = defaultdict(set)
        for code, r in rows.items():
            for req in r["requirements"]:
                self.children[req["course_code"]].add(code)

        self.descendants: dict[str, set[str]] = {}
        for code in rows:
            seen = set()
            stack = list(self.children[code])
            while stack:
                nxt = stack.pop()
                if nxt not in seen:
                    seen.add(nxt)
                    stack.extend(self.children[nxt])
            self.descendants[code] = seen

        self.ancestors: dict[str, set[str]] = {}
        for code in rows:
            seen = set()
            stack = [q["course_code"] for q in rows[code]["requirements"]]
            while stack:
                prv = stack.pop()
                if prv not in seen and prv in rows:
                    seen.add(prv)
                    stack.extend(q["course_code"] for q in rows[prv]["requirements"])
            self.ancestors[code] = seen

        self.training_code = next(
            (c for c in rows if c in table.activities and table.activities[c].kind == "field_training"),
            next(c for c in rows if c.endswith("390")),
        )
        self.unoffered_compulsory_it = {
            c for c, r in rows.items()
            if r["category"] in ("كلية إجباري", "تخصص إجباري")
            and c not in self.offered_now
        }

        # شركاء التزامن لجيل 2007+ (الخطة الجديدة)
        self.concurrent_labs: dict[str, list[str]] = defaultdict(list)
        for c, r in rows.items():
            for req in r["requirements"]:
                if req["concurrent_allowed"]:
                    self.concurrent_labs[req["course_code"]].append(c)

        # ربط كل مادة بمختبرها المرافق (للخطة القديمة 2004–2006 كحزمة إلزامية، ولـ 2007+ كمرافق مفضّل)
        self.bundle_lec_to_lab: dict[str, str] = {}
        self.bundle_lab_to_lec: dict[str, str] = {}
        for lec, lab in CONFIG["LECTURE_LAB_BUNDLE_CANDIDATES"]:
            if lec in rows and lab in rows:
                self.bundle_lec_to_lab[lec] = lab
                self.bundle_lab_to_lec[lab] = lec

        # استنتاج الفصل المثالي الطبيعي (1..8) وموجة الطرح (FIRST / SECOND / BALANCED) لكل مادة بالخطة ديناميكياً
        self.natural_sem: dict[str, int] = {}
        self.natural_wave: dict[str, str] = {}
        self._compute_natural_waves()

    def _compute_natural_waves(self):
        wave_cfg = CONFIG["WAVE_SETTINGS"]
        sem1_roots = set(wave_cfg["SEM1_FIRST_ROOTS"])
        sem2_roots = set(wave_cfg["SEM2_SECOND_ROOTS"])
        balanced_set = set(wave_cfg["BALANCED_COURSES"])

        memo: dict[str, int] = {}

        def get_nat_sem(code: str, visiting: set[str]) -> int:
            if code in memo:
                return memo[code]
            if code in visiting or code not in self.rows:
                return 1
            r = self.rows[code]
            if r["credit_hours"] == 0 or code in CONFIG["REMEDIAL_COURSES"]:
                memo[code] = 1
                return 1
            if r["category"] in ("جامعة إجباري", "جامعة اختياري") or code in balanced_set:
                memo[code] = 1
                return 1
            if code in sem1_roots:
                memo[code] = 1
                return 1
            if code in sem2_roots:
                memo[code] = 2
                return 2

            # إذا كانت مختبراً مرافقاً لمحاضرة، تتبع نفس فصل المحاضرة الطبيعي
            if code in self.bundle_lab_to_lec:
                lec_c = self.bundle_lab_to_lec[code]
                s_lec = get_nat_sem(lec_c, visiting | {code})
                memo[code] = s_lec
                return s_lec

            reqs = [
                q for q in r["requirements"]
                if q["course_code"] in self.rows
                and self.rows[q["course_code"]]["credit_hours"] > 0
            ]
            lvl = self.course_level(code)
            if not reqs:
                # جذور المستوى الأول غير برمجة 1 وأساسيات IT تميل للفصل الثاني (لأن الفصل الأول 12 ساعة)
                base_s = 2 if lvl == 1 else max(1, (lvl - 1) * 2 + 1)
                memo[code] = base_s
                return base_s

            vis2 = visiting | {code}
            parent_sems = []
            for q in reqs:
                ps = get_nat_sem(q["course_code"], vis2)
                parent_sems.append(ps if q["concurrent_allowed"] else ps + 1)
            nat = max(parent_sems)
            # مراعاة مستوى الكود الأدنى بشكل ناعم للمواد المتأخرة (مثل مشروع التخرج أو مواد رابعة)
            if lvl >= 4 and nat < 6:
                nat = 7 if nat % 2 == 1 else 6
            memo[code] = min(8, nat)
            return memo[code]

        for c, r in self.rows.items():
            ns = get_nat_sem(c, set())
            self.natural_sem[c] = ns
            if r["category"] in ("جامعة إجباري", "جامعة اختياري") or c in balanced_set or r["credit_hours"] == 0:
                self.natural_wave[c] = "BALANCED"
            elif ns % 2 == 1:
                self.natural_wave[c] = "FIRST"
            else:
                self.natural_wave[c] = "SECOND"

    @staticmethod
    def course_level(code: str) -> int:
        return int(code[4]) if len(code) >= 5 and code[4].isdigit() else 1

    def is_math_or_theory_branch(self, code: str) -> bool:
        if code.startswith("0302") or code.startswith("0303"):
            return True
        if any(a.startswith("0302") or a == "0612102" for a in self.ancestors.get(code, ())):
            return True
        return code == "0612102"

    def is_online_eligible(self, code: str) -> bool:
        if code not in self.rows:
            return False
        r = self.rows[code]
        if r["credit_hours"] == 0 or code == self.training_code:
            return False
        if r["category"] in ("جامعة إجباري", "جامعة اختياري"):
            return True
        return code in set(CONFIG["ONLINE_ELIGIBLE_EXTRA_CODES"])

    def priority_score(self, code: str, style: str, term: str, rng: random.Random) -> float:
        r = self.rows[code]
        cat = r["category"]
        lvl = self.course_level(code)
        desc = len(self.descendants[code])
        noise = rng.uniform(-1.05, 1.05)

        if code in CONFIG["REMEDIAL_COURSES"]:
            return -20.0 + noise

        # تأثير "موجة الفصل" (قوي للمتوازنين، ومعتدل للانتقائيين حتى لا ينهدم التنوع البشري!)
        wave_cfg = CONFIG["WAVE_SETTINGS"]
        c_wave = self.natural_wave.get(code, "BALANCED")
        wave_adj = 0.0
        if term in ("FIRST", "SECOND") and c_wave in ("FIRST", "SECOND"):
            is_strict_style = style in ("balanced_tree", "univ_early_focus")
            if c_wave == term:
                wave_adj = wave_cfg["MATCH_WAVE_BONUS_BALANCED"] if is_strict_style else wave_cfg["MATCH_WAVE_BONUS_SELECTIVE"]
            else:
                wave_adj = wave_cfg["OFF_WAVE_PENALTY_BALANCED"] if is_strict_style else wave_cfg["OFF_WAVE_PENALTY_SELECTIVE"]
        elif term == "SUMMER":
            # بالصيفي يفضل الأغلبية متطلبات الجامعة والكلية الموزعة على مواد التخصص الثقيلة
            if cat in ("جامعة إجباري", "جامعة اختياري") or c_wave == "BALANCED":
                wave_adj = -3.8

        if style == "balanced_tree":
            cat_bias = {
                "كلية إجباري": 0.0,
                "جامعة إجباري": 0.4,
                "تخصص إجباري": 0.8,
                "جامعة اختياري": 1.6,
                "تخصص اختياري": 2.4,
            }.get(cat, 1.0)
            return lvl * 3.0 + cat_bias - min(desc, 8) * 0.25 + wave_adj + noise

        if style == "selective_deep_it":
            is_side_early = (
                lvl <= 2 and desc <= 1
                and cat in ("جامعة إجباري", "جامعة اختياري", "كلية إجباري", "تخصص إجباري")
            )
            if is_side_early:
                return 14.0 + lvl + wave_adj + noise
            if self.is_math_or_theory_branch(code) and desc <= 2:
                return 13.0 + wave_adj + noise
            if cat in ("كلية إجباري", "تخصص إجباري"):
                return lvl * 1.6 - desc * 0.9 + wave_adj + noise
            return 10.0 + lvl + wave_adj + noise

        if style == "math_theory_branch":
            if self.is_math_or_theory_branch(code):
                return lvl * 1.5 - 4.0 + wave_adj + noise
            if cat == "كلية إجباري":
                return lvl * 2.0 - 1.5 + wave_adj + noise
            return lvl * 2.8 - desc * 0.2 + wave_adj + noise

        if cat in ("جامعة إجباري", "جامعة اختياري", "كلية إجباري"):
            return lvl * 1.8 - 3.0 + wave_adj + noise
        return lvl * 3.0 - desc * 0.3 + wave_adj + noise


def weighted_choice(rng: random.Random, items_with_weights: list[tuple]):
    vals = [x[0] for x in items_with_weights]
    wts = [x[1] for x in items_with_weights]
    return rng.choices(vals, weights=wts, k=1)[0]


# ==============================================================================
# محاكي السيرة الأكاديمية للطالب الفردي
# ==============================================================================
def simulate_single_student(
    *,
    serial_in_cohort_major: int,
    cohort: int,
    program_id: str,
    gpa_tier: str | None,
    gpa_range_override: tuple[float, float] | None = None,
    force_online_semester: bool = False,
    force_online_summer: bool = False,
    remedial_fail_mode: str = "none",
    force_improvement_retake: bool = False,
    early_flow_mode: str = "normal",
    track: dict,
    rem_req_count: int,
    password_hash: str,
    fail_state: dict,
    analyzer: ProgramAnalyzer,
    rng: random.Random,
) -> dict:
    entry_year = CONFIG["COHORTS"][cohort]["entry_year"]
    is_legacy_equated = cohort in CONFIG["LEGACY_EQUATED_COHORTS"]
    plan_mode = "legacy_equated_bundle" if is_legacy_equated else "new_2026_plan"
    major_meta = CONFIG["BACKEND_MAJOR_MAP"][program_id]
    university_id = (
        f"{CONFIG['ADMISSION_TYPE']}{entry_year}{CONFIG['FACULTY_NUMBER']}"
        f"{major_meta['num']}{serial_in_cohort_major:03d}"
    )

    gender = "M" if rng.random() < 0.52 else "F"
    first_name = rng.choice(FIRST_NAMES_M if gender == "M" else FIRST_NAMES_F)
    father_name = rng.choice([n for n in FIRST_NAMES_M if n != first_name])
    last_name = rng.choice(LAST_NAMES)
    full_name = f"{first_name} {father_name} {last_name}"

    all_remedials = list(CONFIG["REMEDIAL_COURSES"])
    rng.shuffle(all_remedials)
    required_remedials = sorted(all_remedials[:rem_req_count])
    exempt_remedials = sorted(all_remedials[rem_req_count:])

    # --- المستجدون (جيل 2008 / entry_year = 2026) ---
    # امتحانات المستوى تُقدَّم خلال الفصل الأول وليس قبله، لذلك لا تُدرج أي مادة 099 ولا credit_limits
    if entry_year >= 2026:
        opt_req: dict = {
            "program_id": program_id,
            "previously_enrolled": [],
        }

        return {
            "student_file_id": f"{cohort}_{program_id}_{serial_in_cohort_major:03d}",
            "first_name": first_name,
            "father_name": father_name,
            "cohort_birth_year": cohort,
            "program_id": program_id,
            "program_name_ar": major_meta["name_ar"],
            "plan_mode": plan_mode,
            "track_label_ar": track["label_ar"],
            "tree_style_ar": "مستجد فصل أول",
            "gpa_tier_ar": "مستجد",
            "completed_course_hours": 0,
            "training_completed": False,
            "has_full_online_semester": False,
            "has_full_online_summer": False,
            "has_improvement_retake": False,
            "passed_set": set(),
            "remedial_required_count": rem_req_count,
            "remedial_exempt_codes": [],
            "deferred_semesters_count": 0,
            "prior_study_unlock_used": False,
            "passed_courses_count": 0,
            "failed_attempts_count": 0,
            "semesters_history": [],
            "optimizer_request": opt_req,
            "ai_timeline_record": {
                "studentFileId": f"{cohort}_{program_id}_{serial_in_cohort_major:03d}",
                "universityId": university_id,
                "program_id": program_id,
                "courses": [],
            },
            "backend_student": {
                "universityId": university_id,
                "passwordHash": password_hash,
                "role": "STUDENT",
                "isActive": True,
                "name": full_name,
                "majorCode": major_meta["code"],
                "entryYear": entry_year,
                "gpa": 0.0,
                "completedHours": 0,
                "batchRank": None,
            },
            "backend_enrollments": [],
        }

    # --- الطلاب القدامى (2004–2007) ---
    style_id, style_ar = weighted_choice(
        rng, [((s[0], s[1]), s[2]) for s in CONFIG["TREE_STYLES"]]
    )
    deferred_count = weighted_choice(rng, track["deferred_choices"])
    if track["course_hours_range"][0] == track["course_hours_range"][1]:
        target_course_hours = track["course_hours_range"][0]
    else:
        target_course_hours = rng.randint(track["course_hours_range"][0], track["course_hours_range"][1])

    want_training_done = bool(track["training_done"])
    avail_sems = [s for s in PAST_SEMESTERS if s[2] >= entry_year]
    regular_indices = [i for i, s in enumerate(avail_sems) if s[1] != "SUMMER"]

    deferred_idx_set: set[int] = set()
    cand_def_regs = [
        ri for ri in regular_indices[1:]
        if not (early_flow_mode != "normal" and ri == 1)
    ]
    if deferred_count == 1 and len(cand_def_regs) >= 1:
        deferred_idx_set.add(rng.choice(cand_def_regs))
    elif deferred_count >= 2 and len(regular_indices) >= 4:
        min_start = 2 if (early_flow_mode != "normal" and len(regular_indices) >= 5) else 1
        start_pos = rng.randint(min_start, len(regular_indices) - 2)
        deferred_idx_set.add(regular_indices[start_pos])
        deferred_idx_set.add(regular_indices[start_pos + 1])

    curve_key = "FAILURE_CURVE_BY_TIER_2007" if cohort == 2007 else "FAILURE_CURVE_BY_TIER"
    base_Curve = CONFIG[curve_key][gpa_tier]
    fail_mult = CONFIG.get("FAIL_RATE_MULTIPLIER_BY_COHORT", {}).get(cohort, 1.0)
    if fail_mult < 1.0 and any(k == 0 for k, _ in base_Curve):
        adj_curve = []
        w0_extra = sum(w * (1.0 - fail_mult) for k, w in base_Curve if k > 0)
        for k, w in base_Curve:
            adj_curve.append((0, w + w0_extra) if k == 0 else (k, w * fail_mult))
        raw_fail_target = weighted_choice(rng, adj_curve)
    else:
        pulled_raw = weighted_choice(rng, base_Curve)
        raw_fail_target = sum(1 for _ in range(pulled_raw) if rng.random() < fail_mult) if fail_mult < 1.0 else pulled_raw

    if cohort == 2007 and track["id"] == "ahead_2007":
        fail_target = min(raw_fail_target, 1)
    elif cohort == 2007 and gpa_tier == "struggling":
        fail_target = min(raw_fail_target, 3)
    elif cohort == 2007:
        fail_target = min(raw_fail_target, max(1, target_course_hours // 9)) if raw_fail_target > 0 else 0
    else:
        fail_target = raw_fail_target

    if fail_target == 0:
        unretaken_fails_cap = 0
    elif gpa_tier == "struggling":
        unretaken_fails_cap = rng.randint(1, min(2 if cohort == 2007 else 3, fail_target))
    elif gpa_tier == "pass":
        unretaken_fails_cap = rng.choice([0, 0, 1, 1, 2]) if fail_target >= 2 else 0
    elif gpa_tier == "good":
        unretaken_fails_cap = 1 if (fail_target >= 2 and rng.random() < 0.25) else 0
    else:
        unretaken_fails_cap = 0

    if target_course_hours >= 129:
        unretaken_fails_cap = 0

    rows = analyzer.rows
    first_avail_sem_key = (avail_sems[0][0], avail_sems[0][1]) if avail_sems else (f"{entry_year}/{entry_year + 1}", "FIRST")
    first_avail_sem_ord = SEMESTER_ORDER.get(first_avail_sem_key, 0)
    passed: set[str] = set(exempt_remedials)
    # امتحانات المستوى تُقدَّم خلال الفصل الأول (avail_sems[0]) فتُفتح موادها بدءاً من الفصل الثاني فصاعداً (sem_idx >= 1) فقط
    passed_sem_ord: dict[str, int] = {c: first_avail_sem_ord for c in exempt_remedials}
    currently_failed_unpassed: set[str] = set()
    course_fail_counts: dict[str, int] = defaultdict(int)

    remedial_fail_target_code: str | None = None
    if remedial_fail_mode in ("fail_sem2_pass_summer", "fail_sem2_unretaken", "fail_early_pass_later") and required_remedials:
        remedial_fail_target_code = rng.choice(required_remedials)

    # قاعدة موحّدة لكل الأجيال: منع أي مادة استدراكية 099 في الفصل الأول (si == 0)، وتنوع مرن في si >= 1
    remedial_earliest_sem: dict[str, int] = {}
    for rc in required_remedials:
        if rc == remedial_fail_target_code:
            remedial_earliest_sem[rc] = 1
        elif len(avail_sems) <= 3:
            remedial_earliest_sem[rc] = rng.choices([1, 2], weights=[0.74, 0.26])[0]
        elif target_course_hours >= 115:
            remedial_earliest_sem[rc] = rng.choices([1, 2, 3], weights=[0.54, 0.28, 0.18])[0]
        else:
            remedial_earliest_sem[rc] = rng.choices([1, 2, 3, 4], weights=[0.46, 0.24, 0.18, 0.12])[0]

    # مرونة وتنوع طبيعي لتنزيل 0201101 / 0202101 / 0202100 من الفصل الثاني فصاعداً (si >= 1) للمعفيين والدارسين
    lang_earliest_sem: dict[str, int] = {}
    for lc in ("0201101", "0202101", "0202100"):
        if len(avail_sems) <= 3:
            lang_earliest_sem[lc] = rng.choices([1, 2, 3], weights=[0.44, 0.36, 0.20])[0]
        elif target_course_hours >= 125:
            lang_earliest_sem[lc] = rng.choices([1, 2, 3, 4], weights=[0.40, 0.26, 0.20, 0.14])[0]
        else:
            lang_earliest_sem[lc] = rng.choices([1, 2, 3, 4, 5], weights=[0.32, 0.22, 0.20, 0.14, 0.12])[0]

    shift_intro_it_sem1 = (
        early_flow_mode == "normal"
        and rng.random() < CONFIG["WAVE_SETTINGS"]["INTRO_IT_SEM2_SHIFT_RATIO"]
    )

    must_finish_unoffered = track["id"] in (
        "grad_now_training_only",
        "grad_now_final_courses",
        "fast_3_5y_training_now",
        "fast_3_5y_courses_now",
        "grad_next_term_leave_training",
        "normal_leave_training_sem2",
    )

    # هل هذا الطالب ضمن الشريحة الصغيرة التي تأخذ مواد سلسلة التخصص في الصيفي (شعبة أو شعبتين بالكلية)؟
    allows_summer_it_chain = (
        "fast" in track["id"]
        or "ahead" in track["id"]
        or rng.random() < CONFIG["WAVE_SETTINGS"]["SUMMER_IT_CHAIN_ALLOW_PROB"]
    )

    no_summer_light_2006 = (cohort == 2006 and track["id"] == "delayed_2006" and deferred_count == 0)
    no_summer_light_2007 = (cohort == 2007 and track["id"] == "delayed_2007" and deferred_count == 0)
    first_summer_idx = next((i for i, s in enumerate(avail_sems) if s[1] == "SUMMER"), None)
    active_sem_indices = []
    for si, (ay, term, _) in enumerate(avail_sems):
        if si in deferred_idx_set:
            continue
        if term == "SUMMER":
            if no_summer_light_2006 or no_summer_light_2007:
                continue
            if cohort == 2007:
                if (
                    track["id"] == "ahead_2007"
                    or force_online_summer
                    or force_online_semester
                    or remedial_fail_mode == "fail_sem2_pass_summer"
                    or early_flow_mode in ("prog1_summer", "prog1_sem2_prog2_summer", "intro_it_summer", "discrete_summer")
                ):
                    p_summer = 1.0
                else:
                    p_summer = 0.48
            else:
                p_summer = 1.0 if (cohort == 2006 and track["id"] == "ahead_2006") else (
                    0.90 if ("fast" in track["id"] or "ahead" in track["id"] or target_course_hours >= 114) else 0.38
                )
                if want_training_done and si == len(avail_sems) - 1:
                    p_summer = 1.0
                if early_flow_mode in ("prog1_summer", "prog1_sem2_prog2_summer") and si == first_summer_idx:
                    p_summer = 1.0
            if rng.random() <= p_summer:
                active_sem_indices.append(si)
        else:
            active_sem_indices.append(si)

    if not active_sem_indices:
        active_sem_indices = [0]

    training_sem_idx = None
    if want_training_done:
        late_summers = [si for si in active_sem_indices if avail_sems[si][1] == "SUMMER" and si >= len(avail_sems) - 4]
        if late_summers:
            training_sem_idx = late_summers[-1]
        elif len(active_sem_indices) >= 2:
            training_sem_idx = active_sem_indices[-2]

    course_sem_indices = [si for si in active_sem_indices if si != training_sem_idx]
    if not course_sem_indices and training_sem_idx is not None:
        course_sem_indices = [training_sem_idx]
        training_sem_idx = None

    total_cap = sum(10 if avail_sems[si][1] == "SUMMER" else 18 for si in course_sem_indices)
    needed_with_fails = target_course_hours + fail_target * 4
    if total_cap < needed_with_fails:
        for si, (_, term, _) in enumerate(avail_sems):
            if (no_summer_light_2006 or no_summer_light_2007) and term == "SUMMER":
                continue
            if si not in deferred_idx_set and si != training_sem_idx and si not in course_sem_indices:
                course_sem_indices.append(si)
                active_sem_indices.append(si)
                total_cap += 10 if term == "SUMMER" else 18
                if total_cap >= needed_with_fails:
                    break
        course_sem_indices.sort()
        active_sem_indices.sort()

    semesters_history: list[dict] = []
    done_course_hours = 0
    training_done = False
    univ_elective_hours = 0
    basket_hours: dict[str, int] = defaultdict(int)
    major_elective_hours = 0
    prior_study_used = False
    allow_prior_study = (fail_target >= 1 and rng.random() < CONFIG["PRIOR_STUDY_UNLOCK_PROB"])

    # ظاهرة "فصل أونلاين كامل" في سنة ثانية أو ثالثة (أو الفصل الثاني بـ 9 ساعات لجيل 2007)
    online_sem_idx: int | None = None
    online_sem_key: tuple[str, str] | None = None
    if force_online_semester:
        min_online_si = 1 if cohort == 2007 else 2
        online_cands = [
            si for si in regular_indices
            if si >= min_online_si and si not in deferred_idx_set and si != training_sem_idx and si in course_sem_indices
        ]
        if online_cands:
            online_sem_idx = rng.choice(online_cands[:3] if len(online_cands) >= 3 else online_cands)
            online_sem_key = (avail_sems[online_sem_idx][0], avail_sems[online_sem_idx][1])

    online_summer_idx: int | None = None
    online_summer_key: tuple[str, str] | None = None
    if cohort == 2007 and force_online_summer and first_summer_idx is not None and first_summer_idx in course_sem_indices:
        online_summer_idx = first_summer_idx
        online_summer_key = (avail_sems[online_summer_idx][0], avail_sems[online_summer_idx][1])

    # لطالب مسار "تتبقى له 3–6 ساعات أونلاين للفصل الثاني": نحجز له مادة أو مادتين أونلاين طرفية لآخر فصل
    reserved_online_for_sem2: set[str] = set()
    cap_univ_elec_past = CONFIG["UNIVERSITY_ELECTIVE_CREDITS"]
    if track["id"] == "grad_sem2_rem_online_3_6":
        cap_univ_elec_past = 6  # يترك سلة اختياري جامعة (3 ساعات أونلاين) غير مأخوذة سابقاً
        leaf_online = [
            c for c, r in rows.items()
            if analyzer.is_online_eligible(c)
            and r["category"] != "جامعة اختياري"
            and len(analyzer.children[c]) == 0
            and c not in analyzer.unoffered_compulsory_it
        ]
        if leaf_online:
            reserved_online_for_sem2.add(rng.choice(sorted(leaf_online)))

    # توزيع محاولات الرسوب مسبقاً على فصول الطالب مع تفضيل الفصول المتقدمة (السنة 3 و 4)
    fail_rules = CONFIG["FAILURE_DISTRIBUTION_RULES"]
    planned_fails_for_sem: dict[int, int] = defaultdict(int)
    if fail_target > 0 and course_sem_indices:
        last_cs = course_sem_indices[-1]
        retakeable_cs = course_sem_indices[:-1]
        last_sem_fails = min(fail_target, unretaken_fails_cap) if unretaken_fails_cap > 0 else 0
        if not retakeable_cs:
            planned_fails_for_sem[last_cs] = fail_target
        else:
            planned_fails_for_sem[last_cs] = last_sem_fails
            rem_f = fail_target - last_sem_fails
            n_ret = len(retakeable_cs)
            sem_weights = []
            for pos_i, cs_idx in enumerate(retakeable_cs):
                prog_ratio = (pos_i + 1) / n_ret
                w_s = fail_rules["LATE_SEM_FAIL_WEIGHT"] if prog_ratio >= 0.50 else fail_rules["EARLY_SEM_FAIL_WEIGHT"]
                if avail_sems[cs_idx][1] == "SUMMER":
                    w_s *= 0.55
                sem_weights.append((cs_idx, w_s))
            if cohort == 2006 and allow_prior_study and rem_f >= 1:
                early_y1_cs = [cs_idx for cs_idx in retakeable_cs if cs_idx in (0, 1)]
                if early_y1_cs:
                    planned_fails_for_sem[rng.choice(early_y1_cs)] += 1
                    rem_f -= 1
            for _ in range(rem_f):
                chosen_cs = weighted_choice(rng, sem_weights)
                planned_fails_for_sem[chosen_cs] += 1

    carry_fails = 0
    fails_injected_so_far = 0

    for si, (ay, term, _) in enumerate(avail_sems):
        sem_global_ord = SEMESTER_ORDER[(ay, term)]
        if si in deferred_idx_set:
            semesters_history.append({
                "academic_year": ay,
                "term": term,
                "status": "deferred",
                "enrolled_hours": 0,
                "credit_hours": 0,
                "courses": [],
            })
            continue

        if si not in active_sem_indices:
            continue

        # فصل التدريب الميداني المنفرد
        if si == training_sem_idx and done_course_hours >= 90 and not training_done:
            t_code = analyzer.training_code
            passed.add(t_code)
            passed_sem_ord[t_code] = sem_global_ord
            training_done = True
            semesters_history.append({
                "academic_year": ay,
                "term": term,
                "status": "completed",
                "enrolled_hours": 3,
                "credit_hours": 3,
                "courses": [{"course_code": t_code, "status": "passed", "credit_hours": 3, "grade": None}],
            })
            continue

        rem_sems_after = sum(1 for x in course_sem_indices if x > si)
        fails_remaining_to_inject = max(0, fail_target - fails_injected_so_far)
        needed_hours = max(0, target_course_hours - done_course_hours)
        if needed_hours == 0 and fails_remaining_to_inject == 0:
            continue

        is_summer = (term == "SUMMER")
        max_sem_load = CONFIG["SUMMER_MAX_CREDITS"] if is_summer else CONFIG["REGULAR_MAX_CREDITS"]
        min_sem_load = 3 if is_summer else (9 if (cohort == 2007 or no_summer_light_2006) else 12)

        is_this_online_sem = (online_sem_idx is not None and si == online_sem_idx)
        is_this_online_summer = (online_summer_idx is not None and si == online_summer_idx)

        if is_this_online_sem:
            sem_target = 9 if cohort == 2007 else rng.choice([12, 15])
        elif is_this_online_summer:
            sem_target = rng.choice([6, 9])
        elif cohort == 2007 and si == 0 and not is_summer:
            sem_target = 12
        elif rem_sems_after == 0:
            sem_target = min(max_sem_load, max(min_sem_load if (cohort == 2007 and not is_summer) or needed_hours >= min_sem_load else needed_hours, needed_hours))
        else:
            avg_needed = math.ceil((needed_hours + fails_remaining_to_inject * 3) / (rem_sems_after + 1))
            if cohort == 2007 and track["id"] == "ahead_2007" and si == 1 and not is_summer:
                avg_needed = max(avg_needed, rng.randint(15, 18))
            sem_target = min(max_sem_load, max(min_sem_load if not is_summer else 6, avg_needed))
            if si == 0 and not is_summer:
                sem_target = 12  # الفصل الأول للسنة الأولى 12 ساعة معتادة (فتحافظ برمجة 1 وأساسيات IT على موجتها وبقاء ديسكريت للثاني!)

        if cohort == 2007 and si == 0 and not is_summer:
            max_sem_load = 12

        sem_remedials = [] if (is_this_online_sem and cohort != 2007) else [
            rc for rc in required_remedials
            if rc not in passed
            and si >= remedial_earliest_sem[rc]
            and not (rc == remedial_fail_target_code and remedial_fail_mode == "fail_sem2_unretaken" and si > 1)
        ]

        def prereqs_met_for_single(code: str, chosen_this_sem: set[str], ignore_partner: str | None = None) -> bool:
            r = rows[code]
            min_h = r["minimum_completed_hours"] or 0
            if (done_course_hours + (3 if training_done else 0)) < min_h:
                return False
            for req in r["requirements"]:
                rc = req["course_code"]
                if ignore_partner and rc == ignore_partner:
                    continue
                if rc in passed:
                    continue
                if req["concurrent_allowed"] and rc in chosen_this_sem:
                    continue
                if (
                    allow_prior_study
                    and not prior_study_used
                    and rc in currently_failed_unpassed
                    and rc not in CONFIG["REMEDIAL_COURSES"]
                ):
                    continue
                return False
            return True

        def is_unit_eligible_now(code: str, chosen_this_sem: set[str]) -> tuple[bool, list[str], int]:
            """يفحص أهلية المادة (أو الحزمة المدمجة نظري+مختبر لـ 2004–2006) ويعيد (مؤهل؟، الأكواد، مجموع الساعات)."""
            if code in passed or code in chosen_this_sem or code in reserved_online_for_sem2:
                return False, [], 0
            if code == analyzer.training_code or code in CONFIG["PLACEMENT_EXAMS"].values() or code in CONFIG["REMEDIAL_COURSES"]:
                return False, [], 0

            # في الخطة القديمة المعادلة (2004–2006): المختبر المرافق لا يُختار منفرداً أبداً، بل يُسحب مع محاضرته كحزمة واحدة!
            if is_legacy_equated and code in analyzer.bundle_lab_to_lec:
                return False, [], 0

            r = rows[code]
            cat = r["category"]
            hrs = r["credit_hours"]
            if hrs == 0:
                return False, [], 0

            if is_this_online_sem:
                if cohort == 2007:
                    if cat not in ("جامعة إجباري", "جامعة اختياري"):
                        return False, [], 0
                elif not analyzer.is_online_eligible(code):
                    return False, [], 0
                if is_legacy_equated and code in analyzer.bundle_lec_to_lab:
                    return False, [], 0
            elif is_this_online_summer:
                if cat not in ("جامعة إجباري", "جامعة اختياري"):
                    return False, [], 0
            elif (online_sem_idx is not None and si < online_sem_idx) or (online_summer_idx is not None and si < online_summer_idx):
                # ادخار مواد أونلاين/متطلبات جامعة كافية للفصل الأونلاين المخطط
                if cohort == 2007:
                    if cat == "جامعة اختياري":
                        return False, [], 0
                elif cat == "جامعة اختياري" or (cat == "جامعة إجباري" and len(analyzer.children[code]) == 0):
                    return False, [], 0

            # في الخطة الجديدة المنفصلة (2007+): المختبر غير المتزامن (concurrent_allowed: False أو المرتبط بمختبر سابق فقط) لا ينزل مع محاضرته بنفس الفصل
            if not is_legacy_equated:
                if code in analyzer.bundle_lab_to_lec:
                    lec_p = analyzer.bundle_lab_to_lec[code]
                    if code not in analyzer.concurrent_labs.get(lec_p, ()):
                        if lec_p not in passed or lec_p in chosen_this_sem:
                            return False, [], 0
                if code in analyzer.bundle_lec_to_lab:
                    lab_p = analyzer.bundle_lec_to_lab[code]
                    if lab_p not in analyzer.concurrent_labs.get(code, ()) and lab_p in chosen_this_sem:
                        return False, [], 0

            # قاعدة عامة موحّدة لجميع الأجيال (بما يشمل 2008 لو وُلّدت له فصول مستقبلاً):
            # منع تسجيل أي مادة استدراكية أو 0201101 / 0202101 / 0202100 في الفصل الأول (si == 0)، مع مرونة وتنوع من si >= 1
            if si == 0 and code in ("0201099", "0202099", "0612099", "0201101", "0202101", "0202100"):
                return False, [], 0
            if code in lang_earliest_sem and si < lang_earliest_sem[code] and rem_sems_after >= 2 and not is_this_online_sem and not is_this_online_summer:
                return False, [], 0

            if cat == "جامعة اختياري":
                if univ_elective_hours + hrs > cap_univ_elec_past:
                    return False, [], 0
                bsk = r.get("elective_basket") or ""
                if bsk and basket_hours[bsk] + hrs > CONFIG["BASKET_MAX_CREDITS"]:
                    return False, [], 0
            elif cat == "تخصص اختياري":
                if major_elective_hours + hrs > CONFIG["MAJOR_ELECTIVE_CREDITS"]:
                    return False, [], 0

            # تخفيف التكتل الساحق في الفصل الأول بتنزيل مواد بديلة بدل التأجيل + ضبط صيفي برمجة 1 وبرمجة 2 والمواد التأسيسية
            if si == 0 and code == "0612112" and early_flow_mode in ("prog1_summer", "prog1_sem2_prog2_summer", "prog1_sem2_y2sem1"):
                return False, [], 0
            if si == 1 and code == "0612112" and early_flow_mode == "prog1_summer":
                return False, [], 0
            if si == 0 and code == "0613101" and (shift_intro_it_sem1 or early_flow_mode == "intro_it_summer"):
                return False, [], 0
            if si == 1 and code == "0613101" and early_flow_mode == "intro_it_summer":
                return False, [], 0
            if si in (0, 1) and code == "0612102" and early_flow_mode == "discrete_summer":
                return False, [], 0

            if is_summer and code == "0612112":
                if cohort in (2006, 2007):
                    if early_flow_mode != "prog1_summer":
                        return False, [], 0
                elif code not in currently_failed_unpassed and early_flow_mode != "prog1_summer":
                    return False, [], 0
            if is_summer and code == "0612117":
                if cohort in (2006, 2007):
                    if early_flow_mode != "prog1_sem2_prog2_summer":
                        return False, [], 0
                elif code not in currently_failed_unpassed and early_flow_mode != "prog1_sem2_prog2_summer":
                    return False, [], 0

            # تقييد أخذ سلاسل التخصص في الصيفي لغير الشريحة المسموحة (مع ترك تراكيب البيانات والخوارزميات كما هما)
            if is_summer and not allows_summer_it_chain and si < 6:
                if cat == "تخصص إجباري" and code not in currently_failed_unpassed and code not in ("0612112", "0612117"):
                    return False, [], 0

            if is_legacy_equated and code in analyzer.bundle_lec_to_lab:
                lab_c = analyzer.bundle_lec_to_lab[code]
                if lab_c in passed or lab_c in chosen_this_sem:
                    return False, [], 0
                if not prereqs_met_for_single(code, chosen_this_sem):
                    return False, [], 0
                if not prereqs_met_for_single(lab_c, chosen_this_sem | {code}, ignore_partner=code):
                    return False, [], 0
                bundle_h = hrs + rows[lab_c]["credit_hours"]
                return True, [code, lab_c], bundle_h

            if not prereqs_met_for_single(code, chosen_this_sem):
                return False, [], 0
            return True, [code], hrs

        chosen: list[str] = []
        chosen_set: set[str] = set()
        chosen_bundles_in_sem: dict[str, str] = {}  # lec -> lab للحزم المختارة معاً في هذا الفصل
        sem_hours = 0

        for _step in range(12):
            if sem_hours >= sem_target:
                break
            cand_units = []
            for c in rows:
                ok_u, u_codes, u_hrs = is_unit_eligible_now(c, chosen_set)
                if ok_u:
                    cand_units.append((c, u_codes, u_hrs))
            if not cand_units:
                break

            def unit_key(item: tuple[str, list[str], int]):
                c = item[0]
                unoff_boost = -8.0 if (must_finish_unoffered and c in analyzer.unoffered_compulsory_it) else 0.0
                # لأجيال 2004–2006: ضمان إنهاء معادلة الكالكولاس (0302106) والحزم التأسيسية (برمجة 2 و OOP 1) مبكراً
                legacy_foundational_boost = 0.0
                if is_legacy_equated and c in ("0302106", "0612117", "0612214") and si >= 1:
                    legacy_foundational_boost = -2.2

                flow_boost = 0.0
                if c == "0612112":
                    if early_flow_mode in ("prog1_sem2_prog2_summer", "prog1_sem2_y2sem1") and si >= 1 and not is_summer:
                        flow_boost = -14.0
                    elif early_flow_mode == "prog1_summer" and is_summer and si >= 2:
                        flow_boost = -14.0
                elif c == "0612117" and early_flow_mode == "prog1_sem2_prog2_summer" and is_summer and si >= 2:
                    flow_boost = -14.0
                elif c == "0613101" and early_flow_mode == "intro_it_summer" and is_summer and si >= 2:
                    flow_boost = -14.0
                elif c == "0612102" and early_flow_mode == "discrete_summer" and is_summer and si >= 2:
                    flow_boost = -14.0
                elif si == 0 and (shift_intro_it_sem1 or early_flow_mode != "normal") and c in ("0612102", "0616151"):
                    flow_boost = -5.5
                elif si == 1 and shift_intro_it_sem1 and c == "0613101":
                    flow_boost = -6.0

                retake_boost = 0.0
                if c in currently_failed_unpassed:
                    if len(currently_failed_unpassed) > unretaken_fails_cap and rem_sems_after <= 1:
                        retake_boost = -10.0
                    elif not allow_prior_study or prior_study_used:
                        retake_boost = -3.2
                    else:
                        retake_boost = 4.0
                return (
                    unoff_boost
                    + legacy_foundational_boost
                    + flow_boost
                    + retake_boost
                    + analyzer.priority_score(c, style_id, term, rng),
                    c,
                )

            cand_units.sort(key=unit_key)
            picked_unit = None
            must_reach_min_2007 = (
                cohort == 2007
                and (
                    (not is_summer and sem_hours < (12 if si == 0 else 9))
                    or ((is_this_online_sem or is_this_online_summer) and sem_hours < sem_target)
                )
            )
            for c, u_codes, u_hrs in cand_units:
                # احترام سقف 18 عادي / 10 صيفي بدقة عند إضافة المادة أو الحزمة (نظري + مختبر) معاً
                if sem_hours + u_hrs > (sem_target if (cohort == 2007 and (is_this_online_sem or is_this_online_summer)) else max_sem_load):
                    continue
                if not must_reach_min_2007 and done_course_hours + sem_hours + u_hrs > target_course_hours + (4 if fails_remaining_to_inject > 0 else 1):
                    continue
                picked_unit = (c, u_codes, u_hrs)
                break
            if picked_unit is None:
                break

            lead_c, u_codes, u_hrs = picked_unit
            for uc in u_codes:
                chosen.append(uc)
                chosen_set.add(uc)
            if len(u_codes) == 2:
                chosen_bundles_in_sem[u_codes[0]] = u_codes[1]
            sem_hours += u_hrs

            if rows[lead_c]["category"] == "جامعة اختياري":
                univ_elective_hours += rows[lead_c]["credit_hours"]
                bsk = rows[lead_c].get("elective_basket") or ""
                if bsk:
                    basket_hours[bsk] += rows[lead_c]["credit_hours"]
            elif rows[lead_c]["category"] == "تخصص اختياري":
                major_elective_hours += rows[lead_c]["credit_hours"]

            # لجيل 2007+ (الخطة الجديدة): التزامن مسموح فقط لما هو concurrent_allowed: True في الخطة، مع إمكانية تأجيله لفصل لاحق
            if not is_legacy_equated:
                companion_candidates = list(analyzer.concurrent_labs.get(lead_c, ()))
                conc_prob = 0.90 if track["id"] == "ahead_2007" else 0.70
                for lab_c in companion_candidates:
                    ok_l, _, l_hrs = is_unit_eligible_now(lab_c, chosen_set)
                    cap_here = sem_target if (is_this_online_sem or is_this_online_summer) else max_sem_load
                    if ok_l and sem_hours + l_hrs <= cap_here and done_course_hours + sem_hours + l_hrs <= target_course_hours + 1:
                        if rng.random() < conc_prob:
                            chosen.append(lab_c)
                            chosen_set.add(lab_c)
                            sem_hours += l_hrs

        sem_records = []
        for rc in sem_remedials:
            if rc == remedial_fail_target_code and si == 1:
                currently_failed_unpassed.add(rc)
                sem_records.append({"course_code": rc, "status": "failed", "credit_hours": 0, "grade": None})
            else:
                passed.add(rc)
                passed_sem_ord[rc] = sem_global_ord
                currently_failed_unpassed.discard(rc)
                sem_records.append({"course_code": rc, "status": "passed", "credit_hours": 0, "grade": None})

        # --- اختيار مواد الرسوب (عند رسوب حزمة نظري+مختبر لـ 2004–2006 تُحسب كمحاولة رسوب واحدة ضمن حصة الطالب!) ---
        fail_in_this_sem: set[str] = set()
        desired_now = planned_fails_for_sem.get(si, 0) + carry_fails
        if rem_sems_after == 0:
            desired_now = min(fails_remaining_to_inject, max(unretaken_fails_cap, desired_now))

        if desired_now > 0 and fails_remaining_to_inject > 0 and chosen:
            max_fails_now = min(fails_remaining_to_inject, desired_now)
            allowed_core_cats = set(fail_rules["ALLOWED_CORE_CATEGORIES"])
            univ_comp_caps = fail_rules["UNIV_COMPULSORY_ALLOWED_CAPS"]
            lvl_weights = fail_rules["COURSE_LEVEL_WEIGHTS"]

            def can_fail_course_category(c: str) -> bool:
                cat = rows[c]["category"]
                if cat in allowed_core_cats:
                    return True
                if cat == "جامعة اختياري":
                    return (
                        fail_state["cohort_univ_elec_rem"] > 0
                        and len(fail_state["univ_elec_courses"]) < fail_rules["UNIV_ELECTIVE_MAX_TOTAL"]
                        and c not in fail_state["univ_elec_courses"]
                    )
                if cat == "جامعة إجباري":
                    return (
                        fail_state["cohort_univ_comp_rem"] > 0
                        and sum(fail_state["univ_comp_counts"].values()) < fail_rules["UNIV_COMPULSORY_MAX_TOTAL"]
                        and c in univ_comp_caps
                        and fail_state["univ_comp_counts"][c] < univ_comp_caps[c]
                    )
                return False

            # لـ 2004–2006: المختبر المرافق لا يدخل fail_pool وحده، بل يتبع محاضرته كحزمة واحدة
            bundled_labs_this_sem = set(chosen_bundles_in_sem.values())
            fail_pool = []
            for c in chosen:
                if is_legacy_equated and c in bundled_labs_this_sem:
                    continue
                if rows[c]["source_symbol"] != "ع":
                    continue
                if course_fail_counts[c] >= CONFIG["MAX_FAILS_SAME_COURSE"]:
                    continue
                if is_legacy_equated and c in chosen_bundles_in_sem:
                    lab_p = chosen_bundles_in_sem[c]
                    if course_fail_counts[lab_p] >= CONFIG["MAX_FAILS_SAME_COURSE"]:
                        continue
                    if must_finish_unoffered and rem_sems_after == 0 and (c in analyzer.unoffered_compulsory_it or lab_p in analyzer.unoffered_compulsory_it):
                        continue
                if not can_fail_course_category(c):
                    continue
                if must_finish_unoffered and rem_sems_after == 0 and c in analyzer.unoffered_compulsory_it:
                    continue
                if allow_prior_study and not prior_study_used and any(q["course_code"] in currently_failed_unpassed for q in rows[c]["requirements"]):
                    continue
                # لـ 2007+ فقط: تجنب ترسيب محاضرة مع بقاء مختبرها المتزامن ناجحاً بنفس الفصل
                if not is_legacy_equated and any(lab in chosen_set for lab in analyzer.concurrent_labs.get(c, ())):
                    continue
                fail_pool.append(c)

            def fail_weight(c: str) -> float:
                cat = rows[c]["category"]
                lvl = analyzer.course_level(c)
                if cat == "جامعة اختياري":
                    return 0.35
                if cat == "جامعة إجباري":
                    return 0.25 if c == "0250100" else 0.55
                w = lvl_weights.get(lvl, 1.0)
                if cat == "تخصص إجباري":
                    w *= 1.15
                if cohort == 2006 and allow_prior_study and not prior_study_used and si in (0, 1) and len(analyzer.children[c]) > 0:
                    w *= 3.5
                if course_fail_counts[c] == 1:
                    w *= 0.40
                prior_global_cnt = fail_state["core_course_counts"][c]
                w /= (1.0 + 0.32 * prior_global_cnt)
                return w

            pool_copy = list(fail_pool)
            injected_units_this_sem = 0
            for _ in range(min(max_fails_now, len(pool_copy))):
                valid_now = [c for c in pool_copy if can_fail_course_category(c)]
                if not valid_now:
                    break
                wts = [max(0.02, fail_weight(c)) for c in valid_now]
                fc = rng.choices(valid_now, weights=wts, k=1)[0]
                pool_copy.remove(fc)
                fail_in_this_sem.add(fc)
                # إذا كانت حزمة (نظري + مختبر) لطالب 2004–2006: يرسب الاثنان معاً بنفس الفصل وتُحسب كمحاولة رسوب واحدة!
                if is_legacy_equated and fc in chosen_bundles_in_sem:
                    fail_in_this_sem.add(chosen_bundles_in_sem[fc])
                fails_injected_so_far += 1
                injected_units_this_sem += 1

                cat_fc = rows[fc]["category"]
                if cat_fc == "جامعة اختياري":
                    fail_state["univ_elec_courses"].add(fc)
                    fail_state["cohort_univ_elec_rem"] -= 1
                elif cat_fc == "جامعة إجباري":
                    fail_state["univ_comp_counts"][fc] += 1
                    fail_state["cohort_univ_comp_rem"] -= 1
                else:
                    fail_state["core_course_counts"][fc] += 1

            carry_fails = max(0, desired_now - injected_units_this_sem)
        elif desired_now > 0:
            carry_fails = desired_now

        for c in chosen:
            for req in rows[c]["requirements"]:
                if req["course_code"] in currently_failed_unpassed and req["course_code"] not in passed:
                    prior_study_used = True

            h = rows[c]["credit_hours"]
            if c in fail_in_this_sem:
                status = "failed"
                course_fail_counts[c] += 1
                currently_failed_unpassed.add(c)
                if rows[c]["category"] == "جامعة اختياري":
                    univ_elective_hours -= h
                    bsk = rows[c].get("elective_basket") or ""
                    if bsk:
                        basket_hours[bsk] -= h
                elif rows[c]["category"] == "تخصص اختياري":
                    major_elective_hours -= h
            else:
                status = "passed"
                passed.add(c)
                passed_sem_ord[c] = sem_global_ord
                currently_failed_unpassed.discard(c)
                done_course_hours += h

            sem_records.append({"course_code": c, "status": status, "credit_hours": h, "grade": None})

        if sem_records:
            semesters_history.append({
                "academic_year": ay,
                "term": term,
                "status": "completed",
                "enrolled_hours": sum(x["credit_hours"] for x in sem_records),
                "credit_hours": sum(x["credit_hours"] for x in sem_records if x["status"] == "passed"),
                "courses": sem_records,
            })

    # --- دوال الاستكمال الآمن (تحترم حزم 2004–2006 وسقف 18/10 وشرط الـ 90 ساعة وعدم المساس بـ deferred أو التدريب) ---
    def has_any_history(code: str) -> bool:
        return any(
            x["course_code"] == code
            for sh_x in semesters_history
            for x in sh_x["courses"]
        )

    def cum_passed_hours_before(target_ord: int) -> int:
        passed_before = {
            x["course_code"]
            for sh_x in semesters_history
            if sh_x["status"] == "completed"
            and SEMESTER_ORDER[(sh_x["academic_year"], sh_x["term"])] < target_ord
            for x in sh_x["courses"]
            if x["status"] == "passed" and x["course_code"] in rows
        }
        return sum(rows[c]["credit_hours"] for c in passed_before)

    def try_place_unit_safely(lead_code: str) -> bool:
        nonlocal done_course_hours, univ_elective_hours, major_elective_hours
        if is_legacy_equated and lead_code in analyzer.bundle_lab_to_lec:
            return False
        unit_codes = [lead_code]
        if is_legacy_equated and lead_code in analyzer.bundle_lec_to_lab:
            lab_c = analyzer.bundle_lec_to_lab[lead_code]
            unit_codes.append(lab_c)

        # منع وضع أي مادة (أو شريكها بالمختبر) لها أي سجل سابق أو لاحق عند الطالب (ناجحة أو راسبة)
        if any(uc in passed or uc in currently_failed_unpassed or has_any_history(uc) for uc in unit_codes):
            return False

        unit_h = sum(rows[uc]["credit_hours"] for uc in unit_codes)
        min_req_hours = max((rows[uc]["minimum_completed_hours"] or 0) for uc in unit_codes)

        min_ord = 0
        if not is_legacy_equated and lead_code in analyzer.bundle_lab_to_lec:
            lec_p = analyzer.bundle_lab_to_lec[lead_code]
            if lead_code not in analyzer.concurrent_labs.get(lec_p, ()):
                if lec_p not in passed:
                    return False
                min_ord = max(min_ord, passed_sem_ord.get(lec_p, -1) + 1)
        if lead_code in ("0201099", "0202099", "0612099", "0201101", "0202101", "0202100"):
            min_ord = max(min_ord, first_avail_sem_ord + 1)
        for uc in unit_codes:
            for req in rows[uc]["requirements"]:
                rc = req["course_code"]
                if rc in unit_codes:
                    continue
                if rc not in passed:
                    return False
                req_ord = passed_sem_ord.get(rc, -1)
                min_ord = max(min_ord, req_ord if req["concurrent_allowed"] else req_ord + 1)

        # تفضيل الفصول المطابقة لموجة المادة باعتدال حتى لا يحدث تكتل مفرط
        target_wave = analyzer.natural_wave.get(lead_code, "BALANCED")
        prefer_wave = rng.random() < 0.72
        candidate_shs = [
            sh for sh in semesters_history
            if sh["status"] == "completed"
            and not any(x["course_code"] == analyzer.training_code for x in sh["courses"])
            and not (sh["term"] == "SUMMER" and lead_code in ("0612112", "0612117"))
            and not ((sh["academic_year"], sh["term"]) == first_avail_sem_key and lead_code in ("0201099", "0202099", "0612099", "0201101", "0202101", "0202100"))
            and not (cohort == 2007 and sh["academic_year"] == "2025/2026" and sh["term"] == "FIRST")
            and not (cohort == 2007 and online_sem_key is not None and (sh["academic_year"], sh["term"]) == online_sem_key)
            and not (cohort == 2007 and online_summer_key is not None and (sh["academic_year"], sh["term"]) == online_summer_key)
            and (online_sem_key is None or (sh["academic_year"], sh["term"]) != online_sem_key or (len(unit_codes) == 1 and analyzer.is_online_eligible(lead_code)))
        ]
        candidate_shs.sort(
            key=lambda s: (
                0 if (prefer_wave and target_wave in ("FIRST", "SECOND") and s["term"] == target_wave) else 1,
                SEMESTER_ORDER[(s["academic_year"], s["term"])],
            )
        )

        for sh in candidate_shs:
            sh_ord = SEMESTER_ORDER[(sh["academic_year"], sh["term"])]
            if sh_ord < min_ord:
                continue
            if min_req_hours > 0 and cum_passed_hours_before(sh_ord) < min_req_hours:
                continue
            if any(x["course_code"] in unit_codes for x in sh["courses"]):
                continue
            cap = CONFIG["SUMMER_MAX_CREDITS"] if sh["term"] == "SUMMER" else CONFIG["REGULAR_MAX_CREDITS"]
            cur_enrolled = sum(x["credit_hours"] for x in sh["courses"])
            if cur_enrolled + unit_h <= cap:
                for uc in unit_codes:
                    uh = rows[uc]["credit_hours"]
                    sh["courses"].append({"course_code": uc, "status": "passed", "credit_hours": uh, "grade": None})
                    passed.add(uc)
                    passed_sem_ord[uc] = sh_ord
                    currently_failed_unpassed.discard(uc)
                sh["enrolled_hours"] = cur_enrolled + unit_h
                sh["credit_hours"] = sum(x["credit_hours"] for x in sh["courses"] if x["status"] == "passed")
                done_course_hours += unit_h
                r_lead = rows[lead_code]
                if r_lead["category"] == "جامعة اختياري":
                    univ_elective_hours += r_lead["credit_hours"]
                    bsk = r_lead.get("elective_basket") or ""
                    if bsk:
                        basket_hours[bsk] += r_lead["credit_hours"]
                elif r_lead["category"] == "تخصص اختياري":
                    major_elective_hours += r_lead["credit_hours"]
                return True

        existing_keys = {(sh["academic_year"], sh["term"]) for sh in semesters_history}
        free_avail = [
            (si, ay, term) for si, (ay, term, _) in enumerate(avail_sems)
            if si not in deferred_idx_set
            and (ay, term) not in existing_keys
            and not (term == "SUMMER" and lead_code in ("0612112", "0612117"))
            and not ((no_summer_light_2006 or no_summer_light_2007) and term == "SUMMER")
            and not (cohort == 2007 and term != "SUMMER" and unit_h < 9)
        ]
        free_avail.sort(
            key=lambda item: (
                0 if (prefer_wave and target_wave in ("FIRST", "SECOND") and item[2] == target_wave) else 1,
                SEMESTER_ORDER[(item[1], item[2])],
            )
        )
        for _, ay, term in free_avail:
            sh_ord = SEMESTER_ORDER[(ay, term)]
            if sh_ord < min_ord:
                continue
            if min_req_hours > 0 and cum_passed_hours_before(sh_ord) < min_req_hours:
                continue
            cap = CONFIG["SUMMER_MAX_CREDITS"] if term == "SUMMER" else CONFIG["REGULAR_MAX_CREDITS"]
            if unit_h <= cap:
                new_courses = []
                for uc in unit_codes:
                    uh = rows[uc]["credit_hours"]
                    new_courses.append({"course_code": uc, "status": "passed", "credit_hours": uh, "grade": None})
                    passed.add(uc)
                    passed_sem_ord[uc] = sh_ord
                    currently_failed_unpassed.discard(uc)
                semesters_history.append({
                    "academic_year": ay,
                    "term": term,
                    "status": "completed",
                    "enrolled_hours": unit_h,
                    "credit_hours": unit_h,
                    "courses": new_courses,
                })
                semesters_history.sort(key=lambda s: SEMESTER_ORDER[(s["academic_year"], s["term"])])
                done_course_hours += unit_h
                r_lead = rows[lead_code]
                if r_lead["category"] == "جامعة اختياري":
                    univ_elective_hours += r_lead["credit_hours"]
                    bsk = r_lead.get("elective_basket") or ""
                    if bsk:
                        basket_hours[bsk] += r_lead["credit_hours"]
                elif r_lead["category"] == "تخصص اختياري":
                    major_elective_hours += r_lead["credit_hours"]
                return True
        return False

    def ensure_remedials_passed_safely():
        for rc in required_remedials:
            if cohort == 2007 and rc == remedial_fail_target_code and remedial_fail_mode == "fail_sem2_unretaken":
                continue
            if rc not in passed:
                target_shs = [
                    sh for sh in semesters_history
                    if sh["status"] == "completed"
                    and (sh["academic_year"], sh["term"]) != first_avail_sem_key
                    and not any(x["course_code"] == analyzer.training_code for x in sh["courses"])
                    and (cohort == 2007 or online_sem_key is None or (sh["academic_year"], sh["term"]) != online_sem_key)
                ]
                for sh in target_shs:
                    if not any(x["course_code"] == rc for x in sh["courses"]):
                        sh["courses"].append({"course_code": rc, "status": "passed", "credit_hours": 0, "grade": None})
                        passed.add(rc)
                        currently_failed_unpassed.discard(rc)
                        passed_sem_ord[rc] = SEMESTER_ORDER[(sh["academic_year"], sh["term"])]
                        break

    # لأجيال 2004–2006: ضمان إنهاء معادلة الكالكولاس (0302106) والحزم التأسيسية (برمجة 2 و OOP 1) حتى لا يزاحموا 2007 الآن
    if is_legacy_equated:
        for foundational_c in ("0302106", "0612112", "0612117", "0612214"):
            if foundational_c in rows and foundational_c not in passed and foundational_c not in currently_failed_unpassed:
                uh_check = rows[foundational_c]["credit_hours"] + (
                    rows[analyzer.bundle_lec_to_lab[foundational_c]]["credit_hours"]
                    if foundational_c in analyzer.bundle_lec_to_lab else 0
                )
                if done_course_hours + uh_check <= target_course_hours:
                    try_place_unit_safely(foundational_c)

    # للخريجين الذين يجب أن يختموا كل المواد هذا الفصل: ضمان إنهاء أي مادة إجبارية غير مطروحة بالجريدة الحالية
    if must_finish_unoffered:
        ensure_remedials_passed_safely()
        for _ in range(15):
            missing_unoff = sorted(
                [c for c in analyzer.unoffered_compulsory_it if c not in passed and (not is_legacy_equated or c not in analyzer.bundle_lab_to_lec)],
                key=lambda c: (analyzer.course_level(c), c),
            )
            if not missing_unoff:
                break
            progressed = False
            for uc in missing_unoff:
                if done_course_hours <= 125 and try_place_unit_safely(uc):
                    progressed = True
            if not progressed:
                break

    min_required_for_track = 129 if track["course_hours_range"][0] == 129 else (
        111 if track["id"] in ("grad_now_final_courses", "fast_3_5y_courses_now", "normal_leave_training_sem2") else (
            track["course_hours_range"][0] if cohort in (2006, 2007) else 0
        )
    )
    if want_training_done:
        min_required_for_track = max(min_required_for_track, 90)

    if done_course_hours < min_required_for_track:
        ensure_remedials_passed_safely()
        for _ in range(70):
            if done_course_hours >= min_required_for_track:
                break
            cands = []
            for c, r in rows.items():
                if c in passed or c in reserved_online_for_sem2 or c == analyzer.training_code or r["credit_hours"] == 0:
                    continue
                if is_legacy_equated and c in analyzer.bundle_lab_to_lec:
                    continue
                if not is_legacy_equated and c in analyzer.bundle_lab_to_lec:
                    lec_p = analyzer.bundle_lab_to_lec[c]
                    if c not in analyzer.concurrent_labs.get(lec_p, ()) and lec_p not in passed:
                        continue
                unit_codes = [c, analyzer.bundle_lec_to_lab[c]] if (is_legacy_equated and c in analyzer.bundle_lec_to_lab) else [c]
                if any(uc in passed for uc in unit_codes):
                    continue
                if r["category"] == "جامعة اختياري":
                    bsk = r.get("elective_basket") or ""
                    if univ_elective_hours + r["credit_hours"] > cap_univ_elec_past or (bsk and basket_hours[bsk] + r["credit_hours"] > 3):
                        continue
                elif r["category"] == "تخصص اختياري":
                    if major_elective_hours + r["credit_hours"] > 9:
                        continue
                if all(
                    (q["course_code"] in passed or q["course_code"] in unit_codes)
                    for uc in unit_codes for q in rows[uc]["requirements"]
                ):
                    cands.append((c, sum(rows[uc]["credit_hours"] for uc in unit_codes)))

            cands.sort(key=lambda item: (0 if (must_finish_unoffered and item[0] in analyzer.unoffered_compulsory_it) else 1, analyzer.course_level(item[0]), item[0]))
            placed_any = False
            max_topup_cap = 129 if min_required_for_track == 129 else max(target_course_hours + 3, min_required_for_track + 3)
            for c, u_h in cands:
                if done_course_hours + u_h <= min(129, max_topup_cap):
                    if try_place_unit_safely(c):
                        placed_any = True
                        break
            if not placed_any:
                break

    if want_training_done and not training_done and done_course_hours >= 90:
        existing_keys = {(sh["academic_year"], sh["term"]) for sh in semesters_history}
        running_h = 0
        seen_passed_90: set[str] = set()
        ord_90 = 0
        for sh in semesters_history:
            if sh["status"] == "completed":
                for x in sh["courses"]:
                    if x["status"] == "passed" and x["course_code"] not in seen_passed_90:
                        seen_passed_90.add(x["course_code"])
                        running_h += x["credit_hours"]
                if running_h >= 90:
                    ord_90 = SEMESTER_ORDER[(sh["academic_year"], sh["term"])]
                    break
        free_slots = [
            (ay, term) for si, (ay, term, _) in enumerate(avail_sems)
            if si not in deferred_idx_set and (ay, term) not in existing_keys and SEMESTER_ORDER[(ay, term)] > ord_90
        ]
        free_slots.sort(key=lambda x: (0 if x[1] == "SUMMER" else 1, SEMESTER_ORDER[x]))
        if free_slots:
            t_ay, t_term = free_slots[-1]
            t_code = analyzer.training_code
            passed.add(t_code)
            passed_sem_ord[t_code] = SEMESTER_ORDER[(t_ay, t_term)]
            training_done = True
            semesters_history.append({
                "academic_year": t_ay,
                "term": t_term,
                "status": "completed",
                "enrolled_hours": 3,
                "credit_hours": 3,
                "courses": [{"course_code": t_code, "status": "passed", "credit_hours": 3, "grade": None}],
            })
            semesters_history.sort(key=lambda s: SEMESTER_ORDER[(s["academic_year"], s["term"])])

    # منع التخرج المسبق الكامل (132 ساعة) دون كسر أي حزمة (نظري+مختبر) أو شرط 90 ساعة
    if done_course_hours >= 129 and training_done:
        bundled_all = set(analyzer.bundle_lec_to_lab.keys()) | set(analyzer.bundle_lab_to_lec.keys())
        min_h_courses_ords = [
            passed_sem_ord[c] for c in passed
            if c in rows and (rows[c]["minimum_completed_hours"] or 0) > 0 and c in passed_sem_ord
        ]
        latest_min_h_ord = max(min_h_courses_ords, default=-1)
        removable = sorted(
            [
                c for c in passed
                if c in analyzer.offered_now
                and c != analyzer.training_code
                and (not is_legacy_equated or c not in bundled_all)
                and not (c in analyzer.bundle_lec_to_lab and analyzer.bundle_lec_to_lab[c] in passed)
                and rows[c]["credit_hours"] == 3
                and not (analyzer.children[c] & passed)
            ],
            key=lambda c: passed_sem_ord.get(c, -1),
            reverse=True,
        )
        for drop_c in removable:
            drop_ord = passed_sem_ord.get(drop_c, -1)
            if drop_ord < latest_min_h_ord:
                ok_90 = True
                for mh_c in passed:
                    mh_req = rows[mh_c]["minimum_completed_hours"] or 0
                    if mh_req > 0 and drop_ord < passed_sem_ord.get(mh_c, -1):
                        if cum_passed_hours_before(passed_sem_ord[mh_c]) - 3 < mh_req:
                            ok_90 = False
                            break
                if not ok_90:
                    continue
            passed.remove(drop_c)
            done_course_hours -= 3
            for sh in semesters_history:
                sh["courses"] = [x for x in sh["courses"] if not (x["course_code"] == drop_c and x["status"] == "passed")]
                sh["enrolled_hours"] = sum(x["credit_hours"] for x in sh["courses"])
                sh["credit_hours"] = sum(x["credit_hours"] for x in sh["courses"] if x["status"] == "passed")
            semesters_history = [sh for sh in semesters_history if sh["status"] == "deferred" or sh["courses"]]
            break

    # حقن ظاهرة "إعادة مادة ناجحة لرفع المعدل" لعدد محدود ومضبوط (مادة مفردة غير مرتبطة بمختبر ولا تدريب ولا استدراكي)
    improvement_retake_code: str | None = None
    if force_improvement_retake and gpa_tier in ("good", "very_good"):
        lab_related_codes = (
            set(analyzer.bundle_lec_to_lab.keys())
            | set(analyzer.bundle_lab_to_lec.keys())
            | set(analyzer.concurrent_labs.keys())
            | {lc for labs in analyzer.concurrent_labs.values() for lc in labs}
        )
        occ_map: dict[str, list[int]] = defaultdict(list)
        for sh_i, sh in enumerate(semesters_history):
            if sh["status"] == "completed":
                for rec in sh["courses"]:
                    occ_map[rec["course_code"]].append(sh_i)

        retake_candidates = []
        for c_cand, sh_idxs in occ_map.items():
            if len(sh_idxs) != 1:
                continue
            r_cand = rows.get(c_cand)
            if not r_cand or r_cand["credit_hours"] < 3 or r_cand["source_symbol"] != "ع":
                continue
            if c_cand == analyzer.training_code or c_cand in CONFIG["REMEDIAL_COURSES"] or c_cand in lab_related_codes:
                continue
            first_si = sh_idxs[0]
            first_rec = next(x for x in semesters_history[first_si]["courses"] if x["course_code"] == c_cand)
            if first_rec["status"] != "passed":
                continue
            for later_si in range(first_si + 1, len(semesters_history)):
                sh_later = semesters_history[later_si]
                if sh_later["status"] != "completed":
                    continue
                if any(x["course_code"] == analyzer.training_code for x in sh_later["courses"]):
                    continue
                if online_sem_key is not None and (sh_later["academic_year"], sh_later["term"]) == online_sem_key:
                    if cohort == 2007 or not analyzer.is_online_eligible(c_cand):
                        continue
                if cohort == 2007 and online_summer_key is not None and (sh_later["academic_year"], sh_later["term"]) == online_summer_key:
                    continue
                if cohort == 2007 and sh_later["academic_year"] == "2025/2026" and sh_later["term"] == "FIRST":
                    continue
                if sh_later["term"] == "SUMMER" and c_cand in ("0612112", "0612117"):
                    continue
                cap_later = CONFIG["SUMMER_MAX_CREDITS"] if sh_later["term"] == "SUMMER" else CONFIG["REGULAR_MAX_CREDITS"]
                cur_enr = sum(x["credit_hours"] for x in sh_later["courses"])
                if cur_enr + r_cand["credit_hours"] <= cap_later:
                    retake_candidates.append((c_cand, later_si))
                    break

        if retake_candidates:
            rng.shuffle(retake_candidates)
            c_ret, target_later_si = retake_candidates[0]
            hrs_ret = rows[c_ret]["credit_hours"]
            sh_t = semesters_history[target_later_si]
            sh_t["courses"].append({"course_code": c_ret, "status": "passed", "credit_hours": hrs_ret, "grade": None})
            sh_t["enrolled_hours"] = sum(x["credit_hours"] for x in sh_t["courses"])
            improvement_retake_code = c_ret

    previously_enrolled = [{"course_code": c, "status": "passed"} for c in exempt_remedials]
    for sh in semesters_history:
        if sh["status"] == "completed":
            for rec in sh["courses"]:
                previously_enrolled.append({"course_code": rec["course_code"], "status": rec["status"]})

    gpa = assign_grades_for_target_tier(
        semesters_history,
        rows,
        gpa_tier,
        rng,
        bundle_lec_to_lab=analyzer.bundle_lec_to_lab if is_legacy_equated else None,
        separate_lec_to_lab=analyzer.bundle_lec_to_lab if not is_legacy_equated else None,
        gpa_range_override=gpa_range_override,
        hard_ceiling=CONFIG["GPA_HARD_CEILING"] if cohort >= 2005 else None,
        improvement_retake_code=improvement_retake_code,
    )

    opt_req = build_optimizer_request(
        program_id=program_id,
        previously_enrolled=previously_enrolled,
        track_id=track["id"],
        training_done=training_done,
        done_course_hours=done_course_hours,
        analyzer=analyzer,
    )

    total_completed_hours = sum(rows[c]["credit_hours"] for c in passed if c in rows)
    passed_real_count = sum(1 for c in passed if c in rows and rows[c]["credit_hours"] > 0)

    if cohort == 2007:
        has_full_online_semester = any(
            sh["status"] == "completed"
            and sh["academic_year"] == "2025/2026"
            and sh["term"] == "SECOND"
            and sh["enrolled_hours"] == 9
            and any(x["credit_hours"] > 0 for x in sh["courses"])
            and all(
                (x["credit_hours"] == 0 and x["course_code"] in CONFIG["REMEDIAL_COURSES"])
                or (x["credit_hours"] > 0 and rows[x["course_code"]]["category"] in ("جامعة إجباري", "جامعة اختياري"))
                for x in sh["courses"]
            )
            for sh in semesters_history
        )
    else:
        has_full_online_semester = any(
            sh["status"] == "completed"
            and sh["term"] in ("FIRST", "SECOND")
            and sh["enrolled_hours"] >= 12
            and len(sh["courses"]) > 0
            and all(
                x["credit_hours"] > 0 and analyzer.is_online_eligible(x["course_code"])
                for x in sh["courses"]
            )
            for sh in semesters_history
        )

    has_full_online_summer = (
        cohort == 2007
        and any(
            sh["status"] == "completed"
            and sh["term"] == "SUMMER"
            and sh["enrolled_hours"] in (6, 9)
            and any(x["credit_hours"] > 0 for x in sh["courses"])
            and all(
                (x["credit_hours"] == 0 and x["course_code"] in CONFIG["REMEDIAL_COURSES"])
                or (x["credit_hours"] > 0 and rows[x["course_code"]]["category"] in ("جامعة إجباري", "جامعة اختياري"))
                for x in sh["courses"]
            )
            for sh in semesters_history
        )
    )

    remaining_online_hours = max(0, CONFIG["UNIVERSITY_ELECTIVE_CREDITS"] - univ_elective_hours) + sum(
        rows[c]["credit_hours"]
        for c, r in rows.items()
        if c not in passed
        and r["category"] in ("جامعة إجباري", "كلية إجباري", "تخصص إجباري")
        and analyzer.is_online_eligible(c)
    )

    # حساب عدد محاولات الرسوب الفعلية (لـ 2004–2006 حزمة نظري+مختبر بنفس الفصل تُحسب كمحاولة رسوب واحدة!)
    failed_attempts_actual = 0
    for sh in semesters_history:
        if sh["status"] != "completed":
            continue
        failed_codes_in_sh = {
            x["course_code"] for x in sh["courses"]
            if x["status"] == "failed" and rows[x["course_code"]]["credit_hours"] > 0
        }
        for fc in failed_codes_in_sh:
            if is_legacy_equated and fc in analyzer.bundle_lab_to_lec and analyzer.bundle_lab_to_lec[fc] in failed_codes_in_sh:
                continue  # لا نحسب المختبر مرتين لأنه حزمة واحدة مع محاضرته
            failed_attempts_actual += 1

    deferred_cnt = sum(1 for sh in semesters_history if sh["status"] == "deferred")

    # 1) بناء السجل المختصر لطالب الذكاء الاصطناعي (students_ai_timeline.json)
    # لا نضيف المعفى من 099 كسجل استدراكي في الفصل الأول لأن امتحانات المستوى تُقدَّم خلال الفصل الأول
    ai_courses_out: list[dict] = []
    seen_ai_sem_course: set[tuple[str, str, str]] = set()
    for sh in semesters_history:
        if sh["status"] != "completed":
            continue
        for rec in sh["courses"]:
            ai_key = (rec["course_code"], sh["academic_year"], sh["term"])
            if ai_key in seen_ai_sem_course:
                continue
            seen_ai_sem_course.add(ai_key)
            ai_courses_out.append({
                "course_code": rec["course_code"],
                "status": rec["status"],
                "academicYear": sh["academic_year"],
                "term": sh["term"],
            })
    ai_courses_out.sort(key=lambda item: SEMESTER_ORDER[(item["academicYear"], item["term"])])

    ai_timeline_record = {
        "studentFileId": f"{cohort}_{program_id}_{serial_in_cohort_major:03d}",
        "universityId": university_id,
        "program_id": program_id,
        "courses": ai_courses_out,
    }

    # 2) بناء سجلات الباكاند (schema.prisma)
    backend_enrollments: list[dict] = []
    seen_sem_course: set[tuple[str, str, str]] = set()
    for sh in semesters_history:
        if sh["status"] != "completed":
            continue
        for rec in sh["courses"]:
            key = (rec["course_code"], sh["academic_year"], sh["term"])
            if key in seen_sem_course:
                continue
            seen_sem_course.add(key)
            backend_enrollments.append({
                "studentUid": university_id,
                "courseCode": rec["course_code"],
                "academicYear": sh["academic_year"],
                "term": sh["term"],
                "status": "PASSED" if rec["status"] == "passed" else "FAILED",
                "grade": rec["grade"],
            })

    return {
        "student_file_id": f"{cohort}_{program_id}_{serial_in_cohort_major:03d}",
        "first_name": first_name,
        "father_name": father_name,
        "cohort_birth_year": cohort,
        "program_id": program_id,
        "program_name_ar": major_meta["name_ar"],
        "plan_mode": plan_mode,
        "track_id": track["id"],
        "track_label_ar": track["label_ar"],
        "tree_style_ar": style_ar,
        "gpa_tier_ar": CONFIG["GPA_TIERS_OVERALL"][gpa_tier]["label_ar"],
        "completed_course_hours": done_course_hours,
        "training_completed": training_done,
        "has_full_online_semester": has_full_online_semester,
        "has_full_online_summer": has_full_online_summer,
        "has_improvement_retake": improvement_retake_code is not None,
        "improvement_retake_code": improvement_retake_code,
        "remaining_online_hours": remaining_online_hours,
        "passed_set": set(passed),
        "remedial_required_count": rem_req_count,
        "remedial_exempt_codes": exempt_remedials,
        "deferred_semesters_count": deferred_cnt,
        "prior_study_unlock_used": prior_study_used,
        "passed_courses_count": passed_real_count,
        "failed_attempts_count": failed_attempts_actual,
        "semesters_history": semesters_history,
        "optimizer_request": opt_req,
        "ai_timeline_record": ai_timeline_record,
        "backend_student": {
            "universityId": university_id,
            "passwordHash": password_hash,
            "role": "STUDENT",
            "isActive": True,
            "name": full_name,
            "majorCode": major_meta["code"],
            "entryYear": entry_year,
            "gpa": gpa,
            "completedHours": total_completed_hours,
            "batchRank": None,
        },
        "backend_enrollments": backend_enrollments,
    }


def assign_grades_for_target_tier(
    semesters_history: list[dict],
    rows: dict[str, dict],
    gpa_tier: str,
    rng: random.Random,
    bundle_lec_to_lab: dict[str, str] | None = None,
    separate_lec_to_lab: dict[str, str] | None = None,
    gpa_range_override: tuple[float, float] | None = None,
    hard_ceiling: float | None = None,
    improvement_retake_code: str | None = None,
) -> float:
    low, high = gpa_range_override if gpa_range_override is not None else CONFIG["GPA_TIERS_OVERALL"][gpa_tier]["range"]
    if hard_ceiling is not None:
        high = min(high, hard_ceiling)
    target_gpa = rng.uniform(low + 0.25, high - 0.25)

    lab_to_lec = {v: k for k, v in (bundle_lec_to_lab or {}).items()}

    latest_pos: dict[str, tuple[int, int]] = {}
    all_positions: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for si, sh in enumerate(semesters_history):
        if sh["status"] != "completed":
            continue
        for ci, rec in enumerate(sh["courses"]):
            c = rec["course_code"]
            if rows[c]["source_symbol"] == "ع" and rows[c]["credit_hours"] > 0:
                latest_pos[c] = (si, ci)
                all_positions[c].append((si, ci))

    max_init_grade = 96.0 if hard_ceiling is not None else 98.0
    upper_grade_cap = 97 if hard_ceiling is not None else 99
    min_passed_floor_by_code: dict[str, int] = {}

    for si, sh in enumerate(semesters_history):
        if sh["status"] != "completed":
            continue
        by_code_in_sem = {rec["course_code"]: rec for rec in sh["courses"]}
        for ci, rec in enumerate(sh["courses"]):
            c = rec["course_code"]
            if rows[c]["source_symbol"] != "ع" or rows[c]["credit_hours"] == 0:
                rec["grade"] = None
                continue
            if c in lab_to_lec and lab_to_lec[c] in by_code_in_sem and by_code_in_sem[lab_to_lec[c]]["grade"] is not None:
                rec["grade"] = by_code_in_sem[lab_to_lec[c]]["grade"]
                continue
            if rec["status"] == "failed":
                rec["grade"] = rng.randint(36, 48)
            elif improvement_retake_code and c == improvement_retake_code and len(all_positions[c]) == 2:
                if (si, ci) == all_positions[c][0]:
                    g1 = rng.randint(52, 65)
                    rec["grade"] = g1
                    min_passed_floor_by_code[c] = g1 + 8
                else:
                    floor_g2 = min_passed_floor_by_code.get(c, 68)
                    base = max(float(floor_g2), min(max_init_grade, rng.gauss(max(target_gpa + 3.0, floor_g2 + 4.0), 4.0)))
                    rec["grade"] = int(round(base))
            else:
                base = max(52.0, min(max_init_grade, rng.gauss(target_gpa + 1.2, 5.5)))
                rec["grade"] = int(round(base))

    # تجميع وحدات التعديل بحيث تتحرك علامة (النظري + المختبر المدمج لـ 2004–2006) معاً بنفس القيمة دائماً
    latest_units: list[list[dict]] = []
    visited_codes: set[str] = set()
    for code, (si, ci) in latest_pos.items():
        if code in visited_codes:
            continue
        item = semesters_history[si]["courses"][ci]
        if bundle_lec_to_lab and code in bundle_lec_to_lab and bundle_lec_to_lab[code] in latest_pos:
            lab_c = bundle_lec_to_lab[code]
            lsi, lci = latest_pos[lab_c]
            lab_item = semesters_history[lsi]["courses"][lci]
            lab_item["grade"] = item["grade"]
            latest_units.append([item, lab_item])
            visited_codes.update({code, lab_c})
        elif code in lab_to_lec and lab_to_lec[code] in latest_pos:
            continue
        else:
            latest_units.append([item])
            visited_codes.add(code)

    all_latest_items = [it for grp in latest_units for it in grp]
    if not all_latest_items:
        return round(min(target_gpa, high), 2)

    def calc_gpa() -> float:
        pts = sum(it["grade"] * it["credit_hours"] for it in all_latest_items)
        hrs = sum(it["credit_hours"] for it in all_latest_items)
        return pts / hrs if hrs else 0.0

    for _ in range(900):
        cur = calc_gpa()
        if low <= round(cur, 2) <= high and abs(cur - target_gpa) <= 0.65:
            break
        want_up = (round(cur, 2) < low) or (cur < target_gpa and round(cur, 2) <= high)
        adjustable_grps = [
            grp for grp in latest_units
            if (
                grp[0]["status"] == "passed"
                and (
                    (want_up and grp[0]["grade"] < upper_grade_cap)
                    or (not want_up and grp[0]["grade"] > min_passed_floor_by_code.get(grp[0]["course_code"], 50))
                )
            )
            or (grp[0]["status"] == "failed" and ((want_up and grp[0]["grade"] < 49) or (not want_up and grp[0]["grade"] > 35)))
        ]
        if not adjustable_grps:
            break
        grp = rng.choice(adjustable_grps)
        delta = 1 if want_up else -1
        for it in grp:
            it["grade"] += delta

    # ضمان عدم تجاوز السقف الأعلى (93.90) أو سقف الشريحة حتى بفارق كسور التقريب
    cap_bound = min(high, hard_ceiling) if hard_ceiling is not None else high
    while round(calc_gpa(), 2) > cap_bound:
        down_grps = [
            grp for grp in latest_units
            if grp[0]["status"] == "passed" and grp[0]["grade"] > min_passed_floor_by_code.get(grp[0]["course_code"], 50)
        ]
        if not down_grps:
            break
        grp = max(down_grps, key=lambda g: g[0]["grade"])
        for it in grp:
            it["grade"] -= 1

    while round(calc_gpa(), 2) < low:
        up_grps = [
            grp for grp in latest_units
            if grp[0]["status"] == "passed" and grp[0]["grade"] < upper_grade_cap
        ]
        if not up_grps:
            break
        grp = min(up_grps, key=lambda g: g[0]["grade"])
        for it in grp:
            it["grade"] += 1

    # لجيل 2007+ (المختبرات المنفصلة): ضمان أن علامة كل مختبر مستقلة ومختلفة تماماً عن علامة محاضرته
    if separate_lec_to_lab:
        sep_lab_to_lec = {v: k for k, v in separate_lec_to_lab.items()}
        lec_grades_map: dict[str, set[int]] = defaultdict(set)
        for sh in semesters_history:
            if sh["status"] != "completed":
                continue
            for rec in sh["courses"]:
                if rec["course_code"] in separate_lec_to_lab and rec["grade"] is not None:
                    lec_grades_map[rec["course_code"]].add(rec["grade"])
        for sh in semesters_history:
            if sh["status"] != "completed":
                continue
            for rec in sh["courses"]:
                c = rec["course_code"]
                if c in sep_lab_to_lec and rec["grade"] is not None:
                    forbidden = lec_grades_map.get(sep_lab_to_lec[c], set())
                    if rec["grade"] in forbidden:
                        orig_g = rec["grade"]
                        lo_g = min_passed_floor_by_code.get(c, 50) if rec["status"] == "passed" else 35
                        hi_g = upper_grade_cap if rec["status"] == "passed" else 49
                        for d_try in (2, -2, 3, -3, 1, -1, 4, -4):
                            cand_g = orig_g + d_try
                            if lo_g <= cand_g <= hi_g and cand_g not in forbidden:
                                rec["grade"] = cand_g
                                if low <= round(calc_gpa(), 2) <= cap_bound:
                                    break
                                rec["grade"] = orig_g

    return round(calc_gpa(), 2)


def build_optimizer_request(
    *,
    program_id: str,
    previously_enrolled: list[dict],
    track_id: str,
    training_done: bool,
    done_course_hours: int,
    analyzer: ProgramAnalyzer,
) -> dict:
    base_req: dict = {
        "program_id": program_id,
        "previously_enrolled": previously_enrolled,
    }

    if track_id in ("grad_now_training_only", "fast_3_5y_training_now") or (done_course_hours >= 129 and not training_done):
        base_req["requested_courses"] = [analyzer.training_code]
        base_req["credit_limits"] = {"min": 3, "max": 3}
        return base_req

    parsed = parse_request(base_req)
    elig = assess(analyzer.table, parsed)
    offered_non_training = [c for c in elig.offered if c != analyzer.training_code]
    avail_credits = sum(analyzer.table.credits[c] for c in offered_non_training)
    rem_course_hours = max(0, 129 - done_course_hours)

    if track_id in ("grad_now_final_courses", "fast_3_5y_courses_now"):
        low_c = max(1, min(12, rem_course_hours, avail_credits))
        high_c = min(CONFIG["GRAD_TERM_MAX_CREDITS"], max(low_c, rem_course_hours, 18))
        base_req["credit_limits"] = {"min": low_c, "max": high_c}
        if low_c <= rem_course_hours <= high_c:
            base_req["target_credits"] = min(rem_course_hours, avail_credits)
        return base_req

    if track_id in ("grad_next_term_leave_training", "normal_leave_training_sem2"):
        low_c = max(1, min(9, rem_course_hours, avail_credits))
        high_c = min(CONFIG["REGULAR_MAX_CREDITS"], max(low_c, rem_course_hours, 18))
        base_req["credit_limits"] = {"min": low_c, "max": high_c}
        if low_c <= rem_course_hours <= high_c:
            base_req["target_credits"] = min(rem_course_hours, avail_credits, high_c)
        return base_req

    if 0 < avail_credits < 12:
        base_req["credit_limits"] = {"min": max(1, min(avail_credits, 3)), "max": 18}
    elif avail_credits == 0 and analyzer.training_code in elig.offered:
        base_req["requested_courses"] = [analyzer.training_code]
        base_req["credit_limits"] = {"min": 3, "max": 3}

    return base_req


# ==============================================================================
# التوليد الرئيسي + حفظ المخرجات الأربعة المعزولة + الدمج النهائي بلوحة الشرف
# ==============================================================================
def generate_cohorts(selected_cohorts: list[int], password_hash: str) -> tuple[list[dict], object, dict[str, ProgramAnalyzer]]:
    table = load_timetable(Path(CONFIG["PUBLISHED_RESULT_JSON"]), COLLEGE_DIR)
    analyzers = {prog: ProgramAnalyzer(prog, rows, table) for prog, rows in table.programs.items()}

    matrix = build_cohort_major_matrix(CONFIG)
    cohort_totals = {c: sum(matrix[c].values()) for c in matrix}
    gpa_quotas = build_gpa_quotas_by_cohort(CONFIG, cohort_totals)

    old_cohorts_all = [c for c in sorted(cohort_totals) if CONFIG["COHORTS"][c]["entry_year"] < 2026]
    old_weights = {c: cohort_totals[c] for c in old_cohorts_all}
    fail_rules = CONFIG["FAILURE_DISTRIBUTION_RULES"]
    univ_elec_cohort_quotas = apportion(fail_rules["UNIV_ELECTIVE_MAX_TOTAL"], old_weights)
    univ_comp_cohort_quotas = apportion(fail_rules["UNIV_COMPULSORY_MAX_TOTAL"], old_weights)

    global_univ_elec_courses: set[str] = set()
    global_univ_comp_counts: Counter = Counter()

    all_students: list[dict] = []

    for cohort in sorted(selected_cohorts):
        seed_int = int(hashlib.sha256(f"{CONFIG['SEED']}_cohort_{cohort}".encode()).hexdigest()[:8], 16)
        rng = random.Random(seed_int)

        cohort_univ_elec_rem = univ_elec_cohort_quotas.get(cohort, 0)
        cohort_univ_comp_rem = univ_comp_cohort_quotas.get(cohort, 0)
        cohort_core_counts: Counter = Counter()

        c_total = cohort_totals[cohort]
        tracks = CONFIG["TRACKS_BY_COHORT"][cohort]
        if all("exact_count" in t for t in tracks) and sum(t["exact_count"] for t in tracks) == c_total:
            track_pool = [t for t in tracks for _ in range(int(t["exact_count"]))]
        else:
            track_counts = apportion(c_total, {i: t["weight"] for i, t in enumerate(tracks)})
            track_pool = [tracks[i] for i, cnt in track_counts.items() for _ in range(cnt)]
        rng.shuffle(track_pool)

        rem_counts = apportion(c_total, CONFIG["REMEDIAL_REQUIRED_WEIGHTS"])
        rem_pool = [rc_n for rc_n, cnt in rem_counts.items() for _ in range(cnt)]
        rng.shuffle(rem_pool)

        gpa_override_pool: list[tuple[float, float] | None] = [None] * c_total
        if CONFIG["COHORTS"][cohort]["entry_year"] < 2026:
            tier_pool = [t for t, cnt in gpa_quotas[cohort].items() for _ in range(cnt)]
            rng.shuffle(tier_pool)
            delayed_idxs = [
                i for i, tr in enumerate(track_pool)
                if "delayed" in tr["id"] or "two_light" in tr["id"] or "summer" in tr["id"] or "grad_sem2" in tr["id"]
            ]
            grad_training_idxs = [
                i for i, tr in enumerate(track_pool)
                if tr["course_hours_range"][0] >= 129 or "training_only" in tr["id"] or "training_now" in tr["id"]
            ]
            for i in range(c_total):
                if tier_pool[i] == "struggling" and i in grad_training_idxs:
                    swap_candidates = [j for j in delayed_idxs if tier_pool[j] != "struggling"]
                    if not swap_candidates:
                        swap_candidates = [j for j in range(c_total) if j not in grad_training_idxs and tier_pool[j] != "struggling"]
                    if swap_candidates:
                        j = swap_candidates[0]
                        tier_pool[i], tier_pool[j] = tier_pool[j], tier_pool[i]

            if cohort == 2007:
                ahead_2007_idxs = {i for i, tr in enumerate(track_pool) if tr["id"] == "ahead_2007"}
                for i in list(ahead_2007_idxs):
                    if tier_pool[i] in ("struggling", "pass"):
                        swap_cands = [
                            j for j in range(c_total)
                            if j not in ahead_2007_idxs and tier_pool[j] not in ("struggling", "pass")
                        ]
                        if swap_cands:
                            j = swap_cands[0]
                            tier_pool[i], tier_pool[j] = tier_pool[j], tier_pool[i]

            if cohort >= 2005:
                exc_idxs = [i for i, t in enumerate(tier_pool) if t == "excellent"]
                rng.shuffle(exc_idxs)
                max_90_cap = CONFIG["MAX_90_PLUS_BY_COHORT"].get(cohort, CONFIG["MAX_90_PLUS_PER_COHORT"])
                top90_cnt = min(len(exc_idxs), max_90_cap)
                for idx_e in exc_idxs[:top90_cnt]:
                    gpa_override_pool[idx_e] = (90.00, CONFIG["GPA_HARD_CEILING"])
                for idx_e in exc_idxs[top90_cnt:]:
                    gpa_override_pool[idx_e] = (84.00, 89.99)
        else:
            tier_pool = [None] * c_total

        # اختيار الطلاب الذين يمر عليهم "فصل أونلاين كامل" في سنة 2 أو 3 (أو الفصل الثاني لـ 2007)
        online_sem_flags = [False] * c_total
        target_online_cnt = CONFIG.get("ONLINE_FULL_SEMESTER_COUNT_BY_COHORT", {}).get(cohort, 0)
        if target_online_cnt > 0:
            if cohort == 2007:
                eligible_online_idxs = [
                    i for i, tr in enumerate(track_pool)
                    if tr["id"] == "normal_2007"
                ]
            else:
                eligible_online_idxs = [
                    i for i, tr in enumerate(track_pool)
                    if tr["course_hours_range"][0] >= 75 and tr["id"] != "grad_sem2_rem_online_3_6"
                ]
                if len(eligible_online_idxs) < target_online_cnt:
                    eligible_online_idxs = [
                        i for i, tr in enumerate(track_pool)
                        if tr["course_hours_range"][0] >= 57 and tr["id"] != "grad_sem2_rem_online_3_6"
                    ]
            rng.shuffle(eligible_online_idxs)
            for oi in eligible_online_idxs[:target_online_cnt]:
                online_sem_flags[oi] = True

        # صيفي أونلاين كامل لجيل 2007 (20 طالباً بـ 6 أو 9 ساعات من متطلبات الجامعة فقط)
        online_summer_flags = [False] * c_total
        target_online_sum_cnt = CONFIG.get("ONLINE_FULL_SUMMER_COUNT_BY_COHORT", {}).get(cohort, 0)
        if target_online_sum_cnt > 0:
            eligible_online_sum_idxs = [
                i for i, tr in enumerate(track_pool)
                if tr["id"] == "normal_2007" and not online_sem_flags[i]
            ]
            rng.shuffle(eligible_online_sum_idxs)
            for osi in eligible_online_sum_idxs[:target_online_sum_cnt]:
                online_summer_flags[osi] = True

        # اختيار طلاب ظاهرة "إعادة مادة ناجحة لرفع المعدل" (من جيد/جيد جداً)
        retake_flags = [False] * c_total
        target_retake_cnt = CONFIG.get("IMPROVEMENT_RETAKE_COUNT_BY_COHORT", {}).get(cohort, 0)
        if target_retake_cnt > 0 and CONFIG["COHORTS"][cohort]["entry_year"] < 2026:
            eligible_retake_idxs = [
                i for i in range(c_total)
                if tier_pool[i] in ("good", "very_good")
                and not online_sem_flags[i]
                and not online_summer_flags[i]
                and track_pool[i]["course_hours_range"][1] <= 125
                and not (cohort == 2007 and track_pool[i]["id"] != "normal_2007")
            ]
            if len(eligible_retake_idxs) < target_retake_cnt:
                eligible_retake_idxs = [i for i in range(c_total) if tier_pool[i] in ("good", "very_good")]
            rng.shuffle(eligible_retake_idxs)
            for ri in eligible_retake_idxs[:target_retake_cnt]:
                retake_flags[ri] = True

        # حقن رسوب استدراكي واقعي في الفصل الثاني ثم الإعادة لاحقاً (6–10 لـ 2007، وعدد محدود 2–4 لـ 2004–2006)
        remedial_fail_pool = ["none"] * c_total
        if cohort == 2007:
            rf_cfg = CONFIG["REMEDIAL_FAIL_SEM2_CONFIG_2007"]
            rf_pass_cnt = rf_cfg["pass_summer"]
            rf_unret_cnt = rf_cfg["unretaken"]
            rf_cands = [
                i for i in range(c_total)
                if rem_pool[i] >= 1
                and track_pool[i]["id"] in ("normal_2007", "ahead_2007")
                and not online_sem_flags[i]
                and not retake_flags[i]
            ]
            rng.shuffle(rf_cands)
            for rfi in rf_cands[:rf_pass_cnt]:
                remedial_fail_pool[rfi] = "fail_sem2_pass_summer"
            for rfi in rf_cands[rf_pass_cnt:rf_pass_cnt + rf_unret_cnt]:
                remedial_fail_pool[rfi] = "fail_sem2_unretaken"
        elif CONFIG["COHORTS"][cohort]["entry_year"] < 2026:
            rf_old_cnt = 2 if cohort == 2004 else 4
            rf_old_cands = [
                i for i in range(c_total)
                if rem_pool[i] >= 1 and not online_sem_flags[i] and not retake_flags[i]
            ]
            rng.shuffle(rf_old_cands)
            for rfi in rf_old_cands[:rf_old_cnt]:
                remedial_fail_pool[rfi] = "fail_early_pass_later"

        # توزيع مسارات الصيفي المبكر وتخفيف التكتل الساحق في الفصل الأول (بدون تأجيل فصول)
        early_flow_pool = ["normal"] * c_total
        if CONFIG["COHORTS"][cohort]["entry_year"] < 2026:
            wave_cfg = CONFIG["WAVE_SETTINGS"]
            p1_sum_cnt = wave_cfg["PROG1_SUMMER_TARGET_BY_COHORT"].get(cohort, 0)
            p2_sum_cnt = wave_cfg["PROG2_SUMMER_TARGET_BY_COHORT"].get(cohort, 0)
            p1_sem2_cnt = round(c_total * wave_cfg["PROG1_SEM2_SHIFT_RATIO"])
            open_flow_idxs = [
                i for i in range(c_total)
                if not online_sem_flags[i]
                and not online_summer_flags[i]
                and not (cohort == 2006 and track_pool[i]["id"] == "delayed_2006")
                and not (cohort == 2007 and track_pool[i]["id"] == "delayed_2007")
            ]
            rng.shuffle(open_flow_idxs)
            pos_f = 0
            for fi in open_flow_idxs[pos_f:pos_f + p1_sum_cnt]:
                early_flow_pool[fi] = "prog1_summer"
            pos_f += p1_sum_cnt
            for fi in open_flow_idxs[pos_f:pos_f + p2_sum_cnt]:
                early_flow_pool[fi] = "prog1_sem2_prog2_summer"
            pos_f += p2_sum_cnt
            for fi in open_flow_idxs[pos_f:pos_f + p1_sem2_cnt]:
                early_flow_pool[fi] = "prog1_sem2_y2sem1"
            pos_f += p1_sem2_cnt
            if cohort == 2007:
                it_sum_cnt = wave_cfg.get("INTRO_IT_SUMMER_TARGET_2007", 0)
                ds_sum_cnt = wave_cfg.get("DISCRETE_SUMMER_TARGET_2007", 0)
                for fi in open_flow_idxs[pos_f:pos_f + it_sum_cnt]:
                    early_flow_pool[fi] = "intro_it_summer"
                pos_f += it_sum_cnt
                for fi in open_flow_idxs[pos_f:pos_f + ds_sum_cnt]:
                    early_flow_pool[fi] = "discrete_summer"

        idx_in_cohort = 0
        for prog in CONFIG["MAJOR_TOTALS"]:
            m_count = matrix[cohort][prog]
            for serial in range(1, m_count + 1):
                track = track_pool[idx_in_cohort]
                gpa_tier = tier_pool[idx_in_cohort]
                gpa_override = gpa_override_pool[idx_in_cohort]
                force_online_sem = online_sem_flags[idx_in_cohort]
                force_online_sum = online_summer_flags[idx_in_cohort]
                rem_fail_mode = remedial_fail_pool[idx_in_cohort]
                force_retake = retake_flags[idx_in_cohort]
                early_flow_mode = early_flow_pool[idx_in_cohort]
                rem_req_count = rem_pool[idx_in_cohort]
                idx_in_cohort += 1

                student = None
                accepted_state = None
                analyzer_p = analyzers[prog]
                must_unoff = track["id"] in (
                    "grad_now_training_only",
                    "grad_now_final_courses",
                    "fast_3_5y_training_now",
                    "fast_3_5y_courses_now",
                    "grad_next_term_leave_training",
                    "normal_leave_training_sem2",
                )

                max_attempts = 80 if cohort == 2007 else 60
                for attempt in range(max_attempts):
                    sub_rng = random.Random(rng.randint(1, 10**9) + attempt * 7919)
                    trial_state = {
                        "cohort_univ_elec_rem": cohort_univ_elec_rem,
                        "univ_elec_courses": set(global_univ_elec_courses),
                        "cohort_univ_comp_rem": cohort_univ_comp_rem,
                        "univ_comp_counts": Counter(global_univ_comp_counts),
                        "core_course_counts": Counter(cohort_core_counts),
                    }
                    strict_lim = 65 if cohort == 2007 else 35
                    cand = simulate_single_student(
                        serial_in_cohort_major=serial,
                        cohort=cohort,
                        program_id=prog,
                        gpa_tier=gpa_tier,
                        gpa_range_override=gpa_override,
                        force_online_semester=force_online_sem if attempt < strict_lim else False,
                        force_online_summer=force_online_sum if attempt < strict_lim else False,
                        remedial_fail_mode=rem_fail_mode if attempt < strict_lim else "none",
                        force_improvement_retake=force_retake if attempt < max(45, strict_lim) else False,
                        early_flow_mode=early_flow_mode if attempt < max(40, strict_lim) else "normal",
                        track=track,
                        rem_req_count=rem_req_count,
                        password_hash=password_hash,
                        fail_state=trial_state,
                        analyzer=analyzer_p,
                        rng=sub_rng,
                    )
                    if track["training_done"] and not cand["training_completed"]:
                        continue
                    if must_unoff and not analyzer_p.unoffered_compulsory_it.issubset(cand["passed_set"]):
                        continue
                    if force_online_sem and attempt < strict_lim and not cand["has_full_online_semester"]:
                        continue
                    if not force_online_sem and attempt < strict_lim and cand["has_full_online_semester"]:
                        continue
                    if cohort == 2007:
                        if force_online_sum and attempt < strict_lim and not cand["has_full_online_summer"]:
                            continue
                        if not force_online_sum and attempt < strict_lim and cand["has_full_online_summer"]:
                            continue
                        if track["id"] == "ahead_2007" and not any(
                            sh["status"] == "completed" and sh["term"] == "SUMMER" for sh in cand["semesters_history"]
                        ):
                            continue
                        if any(
                            sh["status"] == "completed"
                            and sh["term"] in ("FIRST", "SECOND")
                            and (sh["enrolled_hours"] < 9 or (sh["academic_year"] == "2025/2026" and sh["term"] == "FIRST" and sh["enrolled_hours"] != 12))
                            for sh in cand["semesters_history"]
                        ):
                            continue
                        if rem_fail_mode != "none" and attempt < strict_lim:
                            sem2_rem_fails = [
                                x["course_code"]
                                for sh in cand["semesters_history"]
                                if sh["status"] == "completed" and sh["academic_year"] == "2025/2026" and sh["term"] == "SECOND"
                                for x in sh["courses"]
                                if x["course_code"] in CONFIG["REMEDIAL_COURSES"] and x["status"] == "failed"
                            ]
                            if not sem2_rem_fails:
                                continue
                            fc_rem = sem2_rem_fails[0]
                            if rem_fail_mode == "fail_sem2_pass_summer" and fc_rem not in cand["passed_set"]:
                                continue
                            if rem_fail_mode == "fail_sem2_unretaken" and fc_rem in cand["passed_set"]:
                                continue
                    if force_retake and attempt < 45 and not cand["has_improvement_retake"]:
                        continue
                    if early_flow_mode == "prog1_summer" and attempt < 35:
                        if not any(
                            sh["term"] == "SUMMER" and any(x["course_code"] == "0612112" for x in sh["courses"])
                            for sh in cand["semesters_history"] if sh["status"] == "completed"
                        ):
                            continue
                    if early_flow_mode == "prog1_sem2_prog2_summer" and attempt < 35:
                        if not any(
                            sh["term"] == "SUMMER" and any(x["course_code"] == "0612117" for x in sh["courses"])
                            for sh in cand["semesters_history"] if sh["status"] == "completed"
                        ):
                            continue
                    if track["id"] == "grad_sem2_rem_online_3_6" and cand["remaining_online_hours"] < 6:
                        continue
                    if gpa_tier is not None and attempt < 50:
                        t_low, t_high = gpa_override if gpa_override is not None else CONFIG["GPA_TIERS_OVERALL"][gpa_tier]["range"]
                        if not (t_low <= cand["backend_student"]["gpa"] <= t_high):
                            continue
                    if cohort in (2006, 2007) and attempt < max(45, strict_lim):
                        tr_lo, tr_hi = track["course_hours_range"]
                        if not (tr_lo <= cand["completed_course_hours"] <= tr_hi):
                            continue
                    if cohort >= 2005 and cand["backend_student"]["gpa"] > CONFIG["GPA_HARD_CEILING"]:
                        continue

                    req_obj = parse_request(cand["optimizer_request"])
                    elig = assess(table, req_obj)
                    if not elig.offered:
                        continue
                    res = plan(table, req_obj)
                    if res["status"] == "ok":
                        cand["scheduled_credits_preview"] = res["total_credits"]
                        cand["offered_eligible_count"] = len(elig.offered)
                        student = cand
                        accepted_state = trial_state
                        break
                    if "credit_limits" in cand["optimizer_request"] and "requested_courses" not in cand["optimizer_request"]:
                        cand["optimizer_request"]["credit_limits"] = {"min": 3, "max": 18}
                        cand["optimizer_request"].pop("target_credits", None)
                        req_obj2 = parse_request(cand["optimizer_request"])
                        res2 = plan(table, req_obj2)
                        if res2["status"] == "ok":
                            cand["scheduled_credits_preview"] = res2["total_credits"]
                            cand["offered_eligible_count"] = len(elig.offered)
                            student = cand
                            accepted_state = trial_state
                            break

                if student is None or accepted_state is None:
                    raise RuntimeError(f"تعذّر توليد طالب قابل للجدولة: {cohort} {prog} #{serial}")
                cohort_univ_elec_rem = accepted_state["cohort_univ_elec_rem"]
                global_univ_elec_courses = accepted_state["univ_elec_courses"]
                cohort_univ_comp_rem = accepted_state["cohort_univ_comp_rem"]
                global_univ_comp_counts = accepted_state["univ_comp_counts"]
                cohort_core_counts = accepted_state["core_course_counts"]
                all_students.append(student)

    groups: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for st in all_students:
        bs = st["backend_student"]
        if bs["entryYear"] < 2026:
            groups[(bs["majorCode"], bs["entryYear"])].append(st)
    for grp in groups.values():
        grp.sort(key=lambda s: s["backend_student"]["gpa"], reverse=True)
        for rank_i, st in enumerate(grp, 1):
            st["backend_student"]["batchRank"] = rank_i

    return all_students, table, analyzers


def compute_honor_board_from_enrollments(
    backend_enrollments: list[dict],
    table,
) -> list[dict]:
    """
    حساب لوحة الشرف (أوائل الفصل) وفق تعليمات جامعة الحسين بن طلال عند الدمج النهائي لجميع الأجيال:
    - الفصول العادية فقط (FIRST أو SECOND) — الصيفي لا يدخل نهائياً.
    - إنجاز >= 15 ساعة معتمدة فعلية رقمية في ذلك الفصل (المواد الاستدراكية 0 ساعة مستثناة تماماً).
    - صفر مواد رسوب في ذلك الفصل.
    - معدل الفصل من 100 >= 84.00.
    """
    rules = CONFIG["HONOR_BOARD_RULES"]
    allowed_terms = set(rules["ALLOWED_TERMS"])
    min_hours = int(rules["MIN_ACTUAL_SEMESTER_HOURS"])
    min_gpa = float(rules["MIN_SEMESTER_GPA"])
    top_n = int(rules["TOP_N"])
    pub_n = int(rules["PUBLISHED_TOP_N"])

    # جمع خريطة ساعات ونوع كل مادة عبر البرامج
    course_meta: dict[str, tuple[int, str]] = {}
    for prog_rows in table.programs.values():
        for code, r in prog_rows.items():
            if code not in course_meta:
                course_meta[code] = (int(r["credit_hours"]), r["source_symbol"])

    # آخر فصل عادي مكتمل قبل الفصل الحالي (2025/2026 SECOND)
    regular_past = [(ay, tm) for ay, tm, _ in PAST_SEMESTERS if tm in allowed_terms]
    target_ay, target_tm = regular_past[-1]

    by_student: dict[str, list[dict]] = defaultdict(list)
    for enr in backend_enrollments:
        if enr["academicYear"] == target_ay and enr["term"] == target_tm:
            by_student[enr["studentUid"]].append(enr)

    qualifiers: list[dict] = []
    for uid, rows_s in by_student.items():
        if any(r["status"] == "FAILED" for r in rows_s):
            continue
        pts = 0.0
        actual_hours = 0
        for r in rows_s:
            hrs, sym = course_meta.get(r["courseCode"], (0, "ن"))
            if hrs == 0 or sym != "ع" or r["grade"] is None:
                continue
            if r["status"] == "PASSED":
                pts += float(r["grade"]) * hrs
                actual_hours += hrs
        if actual_hours >= min_hours:
            sem_gpa = round(pts / actual_hours, 2)
            if sem_gpa >= min_gpa:
                qualifiers.append({
                    "studentUid": uid,
                    "academicYear": target_ay,
                    "term": target_tm,
                    "semesterGpa": sem_gpa,
                    "semesterHours": actual_hours,
                })

    qualifiers.sort(key=lambda x: (x["semesterGpa"], x["semesterHours"], x["studentUid"]), reverse=True)
    honor_entries = []
    for idx, q in enumerate(qualifiers[:top_n]):
        honor_entries.append({
            **q,
            "isPublished": idx < pub_n,
        })
    return honor_entries


def save_outputs(
    students: list[dict],
    password_hash: str,
    target_dir: Path,
    *,
    include_honor_board: bool = False,
    table=None,
) -> dict[str, Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    # 1) مخرج تشغيل student_optimizer الفوري: students_optimizer_json/<id>.json
    opt_dir = target_dir / "students_optimizer_json"
    opt_dir.mkdir(parents=True, exist_ok=True)
    for old_f in opt_dir.glob("*.json"):
        old_f.unlink()
    for st in students:
        p = opt_dir / f"{st['student_file_id']}.json"
        p.write_text(json.dumps(st["optimizer_request"], ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) الملف المستقل لطالب الذكاء الاصطناعي (مع السنة والفصل بجانب كل مادة): students_ai_timeline.json
    ai_timeline_path = target_dir / "students_ai_timeline.json"
    ai_payload = {
        "currentSemester": f"{CONFIG['CURRENT_ACADEMIC_YEAR']} {CONFIG['CURRENT_TERM']}",
        "totalStudents": len(students),
        "students": [st["ai_timeline_record"] for st in students],
    }
    ai_timeline_path.write_text(json.dumps(ai_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3) مخرج الباكاند الصافي (schema.prisma): students_backend.json
    all_enrollments = [enr for st in students for enr in st["backend_enrollments"]]
    backend_payload: dict = {
        "defaultPassword": CONFIG["DEFAULT_PASSWORD"],
        "passwordHash": password_hash,
        "students": [st["backend_student"] for st in students],
        "enrollments": all_enrollments,
    }
    if include_honor_board and table is not None:
        backend_payload["honorBoardEntries"] = compute_honor_board_from_enrollments(all_enrollments, table)

    backend_json_path = target_dir / "students_backend.json"
    backend_json_path.write_text(json.dumps(backend_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4) ملف Excel للمعاينة البصرية لك أنت: students_summary.csv
    csv_path = target_dir / "students_summary.csv"
    fieldnames = [
        "معرف_الملف",
        "الرقم_الجامعي",
        "الاسم",
        "التخصص_AI",
        "التخصص_Backend",
        "الجيل",
        "سنة_القبول",
        "نظام_الخطة",
        "مسار_التخرج",
        "أسلوب_الخطة_الشجرية",
        "الساعات_المنجزة",
        "أنهى_التدريب_الميداني",
        "فصل_أونلاين_كامل",
        "المعدل_التراكمي",
        "التقدير",
        "الترتيب_على_الدفعة",
        "الاستدراكي_المطلوب",
        "الفصول_المؤجلة",
        "عدد_المواد_الناجحة",
        "عدد_محاولات_الرسوب",
        "ساعات_الجدول_المقترح",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for st in students:
            bs = st["backend_student"]
            writer.writerow({
                "معرف_الملف": st["student_file_id"],
                "الرقم_الجامعي": f"'{bs['universityId']}",
                "الاسم": bs["name"],
                "التخصص_AI": st["program_id"],
                "التخصص_Backend": bs["majorCode"],
                "الجيل": st["cohort_birth_year"],
                "سنة_القبول": bs["entryYear"],
                "نظام_الخطة": "معادلة قديمة مدمجة" if st["plan_mode"] == "legacy_equated_bundle" else "خطة 2026 جديدة",
                "مسار_التخرج": st["track_label_ar"],
                "أسلوب_الخطة_الشجرية": st["tree_style_ar"],
                "الساعات_المنجزة": bs["completedHours"],
                "أنهى_التدريب_الميداني": "نعم" if st["training_completed"] else "لا",
                "فصل_أونلاين_كامل": "نعم" if st.get("has_full_online_semester") else "لا",
                "المعدل_التراكمي": f"{bs['gpa']:.2f}",
                "التقدير": st["gpa_tier_ar"],
                "الترتيب_على_الدفعة": bs["batchRank"] if bs["batchRank"] is not None else "",
                "الاستدراكي_المطلوب": st["remedial_required_count"],
                "الفصول_المؤجلة": st["deferred_semesters_count"],
                "عدد_المواد_الناجحة": st["passed_courses_count"],
                "عدد_محاولات_الرسوب": st["failed_attempts_count"],
                "ساعات_الجدول_المقترح": st["scheduled_credits_preview"],
            })

    return {
        "opt_dir": opt_dir,
        "ai_timeline": ai_timeline_path,
        "backend_json": backend_json_path,
        "csv": csv_path,
    }


def run_automated_tests(
    students: list[dict],
    table,
    analyzers: dict[str, ProgramAnalyzer],
    password_hash: str,
    target_dir: Path,
    *,
    full_plan_test: bool = False,
    sample_per_cohort: int = 15,
):
    opt_dir = target_dir / "students_optimizer_json"
    backend_disk = json.loads((target_dir / "students_backend.json").read_text(encoding="utf-8"))
    ai_timeline_disk = json.loads((target_dir / "students_ai_timeline.json").read_text(encoding="utf-8"))

    training_codes = {c for c, s in table.activities.items() if s.kind == "field_training"}

    # Assertion 1: صفر طلاب CYBER في 2004–2006
    cyber_early = [s for s in students if s["program_id"] == "CYBER" and s["cohort_birth_year"] in (2004, 2005, 2006)]
    assert len(cyber_early) == 0, f"يوجد طلاب CYBER في 2004–2006: {len(cyber_early)}"

    # Assertion 2: الرقم الجامعي فريد 100% + ثبات الهاش المؤكد
    uids = [s["backend_student"]["universityId"] for s in students]
    assert len(uids) == len(set(uids)), "يوجد تكرار في الرقم الجامعي universityId!"
    assert password_hash == CONFIG["DEFAULT_PASSWORD_HASH"]

    # Assertion 3: عدم تكرار الاسم الأول مع اسم الأب
    same_names = [s["backend_student"]["name"] for s in students if s["first_name"] == s["father_name"]]
    assert len(same_names) == 0, f"تكرر الاسم الأول مع اسم الأب: {same_names}"

    # Assertion 4: سقف المعدل الواقعي (<= 93.90) وعدد التسعينات المسموح لكل جيل من 2005 فصاعداً
    by_cohort_gpa: dict[int, list[float]] = defaultdict(list)
    for s in students:
        if s["cohort_birth_year"] >= 2005 and s["backend_student"]["entryYear"] < 2026:
            g = s["backend_student"]["gpa"]
            assert g <= CONFIG["GPA_HARD_CEILING"], f"تجاوز سقف المعدل 93.90: {s['student_file_id']}={g}"
            by_cohort_gpa[s["cohort_birth_year"]].append(g)
    for c_yr, g_list in by_cohort_gpa.items():
        cnt_90 = sum(1 for g in g_list if g >= 90.0)
        max_90_cap = CONFIG["MAX_90_PLUS_BY_COHORT"].get(c_yr, CONFIG["MAX_90_PLUS_PER_COHORT"])
        assert cnt_90 <= max_90_cap, f"تجاوز عدد التسعينات في جيل {c_yr}: {cnt_90} > {max_90_cap}"

    max_fail_seen_same_course = 0
    failed_unit_counter: Counter = Counter()
    failed_by_cat: Counter = Counter()
    failed_by_level: Counter = Counter()
    univ_elec_fail_courses: Counter = Counter()
    univ_comp_fail_courses: Counter = Counter()
    term_wave_counts: dict[str, Counter] = defaultdict(Counter)
    retake_students_by_cohort: Counter = Counter()

    for idx_s, st in enumerate(students):
        per_course_fails: Counter = Counter()
        prog = st["program_id"]
        prog_rows = table.programs[prog]
        analyzer = analyzers[prog]
        is_legacy = st["cohort_birth_year"] in CONFIG["LEGACY_EQUATED_COHORTS"]
        cum_passed_before_sem = 0
        seen_passed_codes: set[str] = set()
        attempts_by_code: dict[str, list[dict]] = defaultdict(list)

        # التحقق من الهيكل المختصر لملف الـ AI + سلامة التسلسل الزمني ومنع الرسوب بعد النجاح
        ai_rec = ai_timeline_disk["students"][idx_s]
        assert set(ai_rec.keys()) == {"studentFileId", "universityId", "program_id", "courses"}, (
            f"مفاتيح غير مطابقة للهيكل المختصر في students_ai_timeline: {set(ai_rec.keys())}"
        )
        assert ai_rec["studentFileId"] == st["student_file_id"]
        assert ai_rec["universityId"] == st["backend_student"]["universityId"]
        assert ai_rec["program_id"] == prog
        prev_ai_ord = -1
        ai_attempts_by_code: dict[str, list[str]] = defaultdict(list)
        for ai_c in ai_rec["courses"]:
            assert set(ai_c.keys()) == {"course_code", "status", "academicYear", "term"}, (
                f"حقول زائدة أو ناقصة داخل courses في students_ai_timeline: {set(ai_c.keys())}"
            )
            assert ai_c["status"] in {"passed", "failed"}
            cur_ord = SEMESTER_ORDER[(ai_c["academicYear"], ai_c["term"])]
            assert cur_ord >= prev_ai_ord, f"ترتيب مواد غير متسلسل زمنياً في students_ai_timeline: {st['student_file_id']}"
            assert int(ai_c["academicYear"][:4]) >= st["backend_student"]["entryYear"]
            ai_attempts_by_code[ai_c["course_code"]].append(ai_c["status"])
            prev_ai_ord = cur_ord
        for ac_code, ac_statuses in ai_attempts_by_code.items():
            if "passed" in ac_statuses:
                first_p = ac_statuses.index("passed")
                after_p = ac_statuses[first_p + 1:]
                assert "failed" not in after_p, f"رسوب بعد النجاح في students_ai_timeline للطالب {st['student_file_id']} بمادة {ac_code}"
                assert len(after_p) <= 1, f"أكثر من إعادة بعد النجاح في students_ai_timeline للطالب {st['student_file_id']} بمادة {ac_code}"

        ey_s = st["backend_student"]["entryYear"]
        first_sem_pair = (f"{ey_s}/{ey_s + 1}", "FIRST")
        sem1_forbidden = {"0201099", "0202099", "0612099", "0201101", "0202101", "0202100"}
        for ai_c in ai_rec["courses"]:
            if (ai_c["academicYear"], ai_c["term"]) == first_sem_pair:
                assert ai_c["course_code"] not in sem1_forbidden, (
                    f"مادة ممنوعة في الفصل الأول داخل students_ai_timeline للطالب {st['student_file_id']}: {ai_c['course_code']}"
                )

        passed_prereqs_so_far: set[str] = set(st.get("remedial_exempt_codes", []))
        for sh in st["semesters_history"]:
            if sh["status"] == "deferred":
                assert len(sh["courses"]) == 0, f"فصل مؤجل يحتوي مواد للطالب {st['student_file_id']}"
                continue

            if (sh["academic_year"], sh["term"]) == first_sem_pair:
                for x_f in sh["courses"]:
                    assert x_f["course_code"] not in sem1_forbidden, (
                        f"مادة استدراكية/لغة ممنوعة في الفصل الأول للطالب {st['student_file_id']}: {x_f['course_code']}"
                    )

            has_training = any(x["course_code"] in training_codes for x in sh["courses"])
            if has_training:
                assert len(sh["courses"]) == 1, f"التدريب الميداني ليس وحده للطالب {st['student_file_id']}"

            sem_enrolled_hours = sum(x["credit_hours"] for x in sh["courses"])
            if sh["term"] == "SUMMER":
                assert sem_enrolled_hours <= CONFIG["SUMMER_MAX_CREDITS"], (
                    f"تجاوز سقف الصيفي (10 ساعات) للطالب {st['student_file_id']}: {sem_enrolled_hours}"
                )
            else:
                assert sem_enrolled_hours <= CONFIG["REGULAR_MAX_CREDITS"], (
                    f"تجاوز سقف الفصل العادي (18 ساعة) للطالب {st['student_file_id']}: {sem_enrolled_hours}"
                )
                if st["cohort_birth_year"] == 2007:
                    assert sem_enrolled_hours >= 9, (
                        f"فصل عادي أقل من 9 ساعات لطالب 2007 {st['student_file_id']}: {sem_enrolled_hours}"
                    )
                    if sh["academic_year"] == "2025/2026" and sh["term"] == "FIRST":
                        assert sem_enrolled_hours == 12, (
                            f"الفصل الأول 2025/2026 FIRST ليس 12 ساعة لطالب 2007 {st['student_file_id']}: {sem_enrolled_hours}"
                        )

            sem_codes = [x["course_code"] for x in sh["courses"]]
            assert len(sem_codes) == len(set(sem_codes)), f"تكرار مادة بنفس الفصل للطالب {st['student_file_id']}"
            sem_status_by_code = {x["course_code"]: x["status"] for x in sh["courses"]}

            # التحقق الصارم من 0 مخالفات للمتطلبات السابقة وفق five_majors_degree_plans.json
            for c_chk in sem_codes:
                for req in prog_rows[c_chk]["requirements"]:
                    rc_req = req["course_code"]
                    if req["concurrent_allowed"]:
                        assert rc_req in passed_prereqs_so_far or rc_req in sem_status_by_code, (
                            f"مخالفة متطلب متزامن ({rc_req} -> {c_chk}) للطالب {st['student_file_id']}"
                        )
                    else:
                        assert rc_req in passed_prereqs_so_far, (
                            f"مخالفة متطلب سابق ({rc_req} -> {c_chk}) للطالب {st['student_file_id']} في {sh['academic_year']} {sh['term']}"
                        )

            if is_legacy:
                for lec_c, lab_c in analyzer.bundle_lec_to_lab.items():
                    assert (lec_c in sem_status_by_code) == (lab_c in sem_status_by_code), (
                        f"انفصال حزمة ({lec_c}, {lab_c}) لطالب خطة قديمة {st['student_file_id']} في {sh['academic_year']} {sh['term']}"
                    )
                    if lec_c in sem_status_by_code:
                        assert sem_status_by_code[lec_c] == sem_status_by_code[lab_c], (
                            f"اختلاف حالة النظري عن المختبر ({lec_c}, {lab_c}) للطالب {st['student_file_id']}"
                        )
            else:
                for lec_c, lab_c in analyzer.bundle_lec_to_lab.items():
                    if lab_c not in analyzer.concurrent_labs.get(lec_c, ()):
                        if lab_c in sem_status_by_code:
                            assert lec_c in passed_prereqs_so_far and lec_c not in sem_status_by_code, (
                                f"نزول مختبر غير متزامن ({lab_c}) قبل النجاح بمحاضرته ({lec_c}) في فصل سابق للطالب {st['student_file_id']}"
                            )
                    elif lec_c in sem_status_by_code and lab_c in sem_status_by_code:
                        assert not (sem_status_by_code[lec_c] == "failed" and sem_status_by_code[lab_c] == "passed"), (
                            f"رسوب محاضرة ({lec_c}) مع نجاح مختبرها المتزامن ({lab_c}) بنفس الفصل للطالب {st['student_file_id']}"
                        )

            for x in sh["courses"]:
                if x["course_code"] in CONFIG["REMEDIAL_COURSES"]:
                    assert x["credit_hours"] == 0 and x["grade"] is None, (
                        f"المادة الاستدراكية يجب أن تكون 0 ساعة و grade=None في كل الحالات للطالب {st['student_file_id']}"
                    )
                c_code = x["course_code"]
                attempts_by_code[c_code].append(x)
                if x["credit_hours"] > 0:
                    term_wave_counts[c_code][sh["term"]] += 1

                min_req_h = prog_rows[c_code]["minimum_completed_hours"] or 0
                if min_req_h > 0:
                    assert cum_passed_before_sem >= min_req_h, (
                        f"خرق شرط الساعات المقطوعة ({min_req_h}) للمادة {c_code} للطالب {st['student_file_id']}"
                    )
                if x["status"] == "failed":
                    per_course_fails[c_code] += 1
                    if x["credit_hours"] > 0:
                        if is_legacy and c_code in analyzer.bundle_lab_to_lec and analyzer.bundle_lab_to_lec[c_code] in sem_status_by_code:
                            continue
                        failed_unit_counter[c_code] += 1
                        cat_x = prog_rows[c_code]["category"]
                        failed_by_cat[cat_x] += 1
                        failed_by_level[ProgramAnalyzer.course_level(c_code)] += 1
                        if cat_x == "جامعة اختياري":
                            univ_elec_fail_courses[c_code] += 1
                        elif cat_x == "جامعة إجباري":
                            univ_comp_fail_courses[c_code] += 1

            for x in sh["courses"]:
                if x["status"] == "passed":
                    passed_prereqs_so_far.add(x["course_code"])
                    if x["course_code"] not in seen_passed_codes:
                        seen_passed_codes.add(x["course_code"])
                        cum_passed_before_sem += x["credit_hours"]

        # Assertion صارم: منع أي محاولة بعد أول passed إلا استثناء الإعادة المقصودة لرفع المعدل (علامة أولى < 68 والثانية passed أعلى بـ >= 8)
        lab_related_all = (
            set(analyzer.bundle_lec_to_lab.keys())
            | set(analyzer.bundle_lab_to_lec.keys())
            | set(analyzer.concurrent_labs.keys())
            | {lc for labs in analyzer.concurrent_labs.values() for lc in labs}
        )
        student_retake_cnt = 0
        for c_code, att_list in attempts_by_code.items():
            passed_indices = [idx_a for idx_a, a in enumerate(att_list) if a["status"] == "passed"]
            if not passed_indices:
                continue
            first_p_idx = passed_indices[0]
            after_attempts = att_list[first_p_idx + 1:]
            if after_attempts:
                assert len(after_attempts) == 1, f"أكثر من محاولة بعد النجاح للطالب {st['student_file_id']} في {c_code}"
                second_att = after_attempts[0]
                first_att = att_list[first_p_idx]
                assert second_att["status"] == "passed", (
                    f"رسوب بعد النجاح ممنوع قطعا! الطالب {st['student_file_id']} في المادة {c_code}"
                )
                assert c_code not in training_codes and c_code not in CONFIG["REMEDIAL_COURSES"] and c_code not in lab_related_all, (
                    f"إعادة رفع معدل لمادة غير مسموحة (مختبر/تدريب/استدراكي) للطالب {st['student_file_id']}: {c_code}"
                )
                assert first_att["grade"] is not None and first_att["grade"] < 68, (
                    f"علامة المحاولة الأولى لإعادة رفع المعدل ليست < 68 للطالب {st['student_file_id']} في {c_code}: {first_att['grade']}"
                )
                assert second_att["grade"] is not None and second_att["grade"] >= first_att["grade"] + 8, (
                    f"علامة الإعادة الثانية ليست أعلى بـ 8 على الأقل للطالب {st['student_file_id']} في {c_code}: {first_att['grade']} -> {second_att['grade']}"
                )
                assert st["gpa_tier_ar"] in ("جيد", "جيد جداً"), (
                    f"طالب إعادة رفع المعدل خارج فئتي جيد/جيد جداً: {st['student_file_id']} ({st['gpa_tier_ar']})"
                )
                student_retake_cnt += 1
        assert student_retake_cnt <= 1, f"أكثر من مادة معادة لرفع المعدل لنفس الطالب {st['student_file_id']}"
        if student_retake_cnt == 1:
            retake_students_by_cohort[st["cohort_birth_year"]] += 1

        # التأكد أن الساعات المنجزة تحسب كل مادة ناجحة مرة واحدة فقط
        unique_passed_hours = sum(prog_rows[c]["credit_hours"] for c in seen_passed_codes if c in prog_rows)
        assert st["backend_student"]["completedHours"] == unique_passed_hours, (
            f"عدم تطابق الساعات المنجزة الفريدة للطالب {st['student_file_id']}: {st['backend_student']['completedHours']} != {unique_passed_hours}"
        )

        if per_course_fails:
            top_f = max(per_course_fails.values())
            max_fail_seen_same_course = max(max_fail_seen_same_course, top_f)
            assert top_f <= CONFIG["MAX_FAILS_SAME_COURSE"], f"رسوب فوق مرتين بنفس المادة: {st['student_file_id']}"

        # لجميع الأجيال على خطة 2026 المنفصلة: التأكد أن علامة كل مختبر مستقلة ومختلفة عن علامة محاضرته
        if not is_legacy:
            for lec_c, lab_c in analyzer.bundle_lec_to_lab.items():
                if lec_c in attempts_by_code and lab_c in attempts_by_code:
                    lec_gs = {a["grade"] for a in attempts_by_code[lec_c] if a["grade"] is not None}
                    for la in attempts_by_code[lab_c]:
                        if la["grade"] is not None:
                            assert la["grade"] not in lec_gs, (
                                f"تطابق علامة المختبر ({lab_c}={la['grade']}) مع المحاضرة ({lec_c}) للطالب {st['student_file_id']}"
                            )

    if any(s["cohort_birth_year"] == 2007 for s in students):
        s2007 = [s for s in students if s["cohort_birth_year"] == 2007]
        assert sum(1 for s in s2007 if s.get("has_full_online_semester")) == 2, "عدد الفصل العادي الأونلاين الكامل لـ 2007 ليس 2!"
        assert sum(1 for s in s2007 if s.get("has_full_online_summer")) == 20, "عدد الصيفي الأونلاين الكامل لـ 2007 ليس 20!"
        rem_sem2_failed_st = [
            s for s in s2007
            if any(
                sh["status"] == "completed" and sh["academic_year"] == "2025/2026" and sh["term"] == "SECOND"
                and any(x["course_code"] in CONFIG["REMEDIAL_COURSES"] and x["status"] == "failed" for x in sh["courses"])
                for sh in s["semesters_history"]
            )
        ]
        assert 5 <= len(rem_sem2_failed_st) <= 10, f"عدد رسوب الاستدراكي في 2025/2026 SECOND خارج (5–10): {len(rem_sem2_failed_st)}"
        rem_unretaken_st = [
            s for s in rem_sem2_failed_st
            if any(rc not in s["passed_set"] for rc in CONFIG["REMEDIAL_COURSES"])
        ]
        assert 1 <= len(rem_unretaken_st) <= 2, f"عدد الطلاب الراسبين بالاستدراكي دون إعادة خارج (1–2): {len(rem_unretaken_st)}"

    for c_yr in {s["cohort_birth_year"] for s in students if s["backend_student"]["entryYear"] < 2026}:
        r_cnt = retake_students_by_cohort[c_yr]
        expected_retake = CONFIG.get("IMPROVEMENT_RETAKE_COUNT_BY_COHORT", {}).get(c_yr)
        if expected_retake is not None:
            assert r_cnt == expected_retake, f"عدد طلاب إعادة رفع المعدل في جيل {c_yr} ({r_cnt}) لا يطابق المطلوب ({expected_retake})"
        else:
            assert 2 <= r_cnt <= 6, f"عدد طلاب إعادة رفع المعدل في جيل {c_yr} خارج النطاق (2–6): {r_cnt}"

    f_rules = CONFIG["FAILURE_DISTRIBUTION_RULES"]
    assert sum(univ_elec_fail_courses.values()) <= f_rules["UNIV_ELECTIVE_MAX_TOTAL"]
    assert all(v <= f_rules["UNIV_ELECTIVE_MAX_PER_COURSE"] for v in univ_elec_fail_courses.values())
    assert sum(univ_comp_fail_courses.values()) <= f_rules["UNIV_COMPULSORY_MAX_TOTAL"]
    for uc_code, uc_cnt in univ_comp_fail_courses.items():
        assert uc_code in f_rules["UNIV_COMPULSORY_ALLOWED_CAPS"]
        assert uc_cnt <= f_rules["UNIV_COMPULSORY_ALLOWED_CAPS"][uc_code]
    assert failed_by_cat["تخصص اختياري"] == 0

    # فحص ملف الباكاند مع schema.prisma
    allowed_student_keys = {
        "universityId", "passwordHash", "role", "isActive",
        "name", "majorCode", "entryYear", "gpa", "completedHours", "batchRank",
    }
    allowed_enrollment_keys = {
        "studentUid", "courseCode", "academicYear", "term", "status", "grade",
    }
    for bs in backend_disk["students"]:
        assert set(bs.keys()) == allowed_student_keys
        assert bs["role"] == "STUDENT" and bs["isActive"] is True
        assert bs["passwordHash"] == CONFIG["DEFAULT_PASSWORD_HASH"]
        assert bs["majorCode"] in {"CIS", "SE", "CS", "DS", "CYB"}

    enr_unique_keys = set()
    for enr in backend_disk["enrollments"]:
        assert set(enr.keys()) == allowed_enrollment_keys
        assert enr["status"] in {"PASSED", "FAILED"}
        ukey = (enr["studentUid"], enr["courseCode"], enr["academicYear"], enr["term"])
        assert ukey not in enr_unique_keys
        enr_unique_keys.add(ukey)

    # فحص توافق student_optimizer بنسبة 100%
    parse_ok = assess_ok = 0
    for st in students:
        raw_disk = json.loads((opt_dir / f"{st['student_file_id']}.json").read_text(encoding="utf-8"))
        assert "passwordHash" not in raw_disk and "semesters" not in raw_disk and "universityId" not in raw_disk
        req = parse_request(raw_disk)
        parse_ok += 1
        elig = assess(table, req)
        assert elig.completed_hours == st["backend_student"]["completedHours"]
        if st["cohort_birth_year"] == 2008:
            assert elig.completed_hours == 0
            assert raw_disk == {"program_id": st["program_id"], "previously_enrolled": []}, (
                f"ملف جيل 2008 في students_optimizer_json يحتوي حقولاً غير مطلوبة: {raw_disk}"
            )
        assert len(elig.offered) > 0
        assess_ok += 1

    by_cohort: dict[int, list[dict]] = defaultdict(list)
    for st in students:
        by_cohort[st["cohort_birth_year"]].append(st)

    to_plan: list[dict] = []
    if full_plan_test:
        to_plan = list(students)
    else:
        for c, grp in sorted(by_cohort.items()):
            step = max(1, len(grp) // sample_per_cohort)
            to_plan.extend(grp[::step][:sample_per_cohort] if len(grp) > sample_per_cohort else grp)

    plan_ok = 0
    for st in to_plan:
        raw_disk = json.loads((opt_dir / f"{st['student_file_id']}.json").read_text(encoding="utf-8"))
        res = plan(table, parse_request(raw_disk))
        assert res["status"] == "ok"
        plan_ok += 1

    print("=" * 78)
    print(f"✅ جميع الاختبارات الصارمة (Assertions) نجحت 100% على {len(students)} طالباً:")
    print("   [PASS] صفر طلاب CYBER في أجيال 2004–2006")
    print(f"   [PASS] الرقم الجامعي فريد 100% ({len(uids)}/{len(uids)}) والهاش الموحّد ثابت كما هو")
    print("   [PASS] صفر تكرار للاسم الأول مع اسم الأب")
    print("   [PASS] سقف المعدل الواقعي (<= 93.90) وسقف التسعينات المسموح للجيل محترم 100%")
    print("   [PASS] صفر مواد داخل أي فصل مؤجل (deferred) + التدريب الميداني منفرد دائماً")
    print("   [PASS] سقف الساعات محترم 100% (<= 10 للصيفي، <= 18 للفصل العادي) شاملة الحزم")
    print("   [PASS] شرط الساعات المقطوعة (>= 90 لـ 390 و 490) محترم 100%")
    print("   [PASS] اقتران حزم (النظري + المختبر) لطلاب 2004–2006 بنفس الفصل ونفس الحالة 100%")
    print(f"   [PASS] أقصى تكرار رسوب لنفس المادة عند طالب واحد = {max_fail_seen_same_course} (الحد <= 2)")
    print(f"   [PASS] سلامة التسلسل الزمني (السنة والفصل) في students_ai_timeline.json 100%")
    print(f"   [PASS] تطابق حرفي لملف الباكاند مع schema.prisma ({len(backend_disk['enrollments'])} سجل فريد)")
    print(f"   [PASS] student_optimizer: parse_request={parse_ok}/{len(students)}, assess={assess_ok}/{len(students)}, plan={plan_ok}/{len(to_plan)}")
    print("=" * 78)

    # طباعة ملخص موجات الفصول لأهم المواد المشتركة
    print("\n🌊 ملخص توزيع الفصول (FIRST مقابل SECOND مقابل SUMMER) لأهم المواد المشتركة:")
    sample_analyzer = next(iter(analyzers.values()))
    for kc in CONFIG["WAVE_SETTINGS"]["KEY_WAVE_REPORT_COURSES"]:
        cnts = term_wave_counts.get(kc, Counter())
        c_first = cnts.get("FIRST", 0)
        c_second = cnts.get("SECOND", 0)
        c_summer = cnts.get("SUMMER", 0)
        tot_kc = c_first + c_second + c_summer
        cname = table.names.get(kc, kc)
        w_type = sample_analyzer.natural_wave.get(kc, "?")
        print(
            f"   • {kc} ({cname:<34}) [موجة {w_type:<8}]: "
            f"FIRST={c_first:>3} | SECOND={c_second:>3} | SUMMER={c_summer:>2} (إجمالي={tot_kc})"
        )

    total_fails = sum(failed_unit_counter.values())
    print(f"\n📉 توزيع وحدات الرسوب عبر الخطة (إجمالي = {total_fails} موزعة على {len(failed_unit_counter)} مادة/حزمة مختلفة):")
    print(f"   • حسب الفئة       : {dict(failed_by_cat)}")
    print(f"   • حسب مستوى السنة : { {f'سنة {k}': v for k, v in sorted(failed_by_level.items())} }")
    for code, cnt in failed_unit_counter.most_common(10):
        cname = table.names.get(code, code)
        print(f"   • {code} ({cname}) [سنة {ProgramAnalyzer.course_level(code)}]: {cnt} مرة")

    for c, grp in sorted(by_cohort.items()):
        maj_cnt = Counter(s["program_id"] for s in grp)
        tier_cnt = Counter(s["gpa_tier_ar"] for s in grp)
        track_cnt = Counter(s["track_label_ar"] for s in grp)
        style_cnt = Counter(s["tree_style_ar"] for s in grp)
        rem_cnt = Counter(s["remedial_required_count"] for s in grp)
        online_sem_cnt = sum(1 for s in grp if s.get("has_full_online_semester"))
        prior_study_cnt = sum(1 for s in grp if s.get("prior_study_unlock_used"))
        retake_imp_cnt = sum(1 for s in grp if s.get("has_improvement_retake"))
        exc_90_cnt = sum(1 for s in grp if s["backend_student"]["gpa"] >= 90.0)
        exc_84_89_cnt = sum(1 for s in grp if 84.0 <= s["backend_student"]["gpa"] < 90.0)
        max_gpa_seen = max((s["backend_student"]["gpa"] for s in grp), default=0.0)
        fail_avg = {
            t_ar: round(sum(s["failed_attempts_count"] for s in grp if s["gpa_tier_ar"] == t_ar) / len([s for s in grp if s["gpa_tier_ar"] == t_ar]), 2)
            for t_ar in ["امتياز", "جيد جداً", "جيد", "مقبول", "متعثر"]
            if any(s["gpa_tier_ar"] == t_ar for s in grp)
        }
        print(f"\n📊 ملخص جيل {c} (العدد = {len(grp)}):")
        print(f"   • التخصصات (AI)     : {dict(maj_cnt)}")
        print(f"   • التخصصات (Backend): {dict(Counter(s['backend_student']['majorCode'] for s in grp))}")
        print(f"   • التقديرات         : {dict(tier_cnt)}")
        print(f"   • تفصيل الامتياز    : 84..89.99 = {exc_84_89_cnt} | 90..93.90 = {exc_90_cnt} | أعلى معدل = {max_gpa_seen:.2f}")
        print(f"   • فصل أونلاين كامل  : {online_sem_cnt} طلاب | إعادة رفع المعدل: {retake_imp_cnt} طلاب | الدراسة السابقة: {prior_study_cnt} طلاب")
        print(f"   • متوسط الرسوب      : {fail_avg}")
        print(f"   • المسارات          : {dict(track_cnt)}")
        print(f"   • أنماط الشجرة      : {dict(style_cnt)}")
        print(f"   • الاستدراكي (0..3) : {dict(sorted(rem_cnt.items()))}")


def merge_saved_cohorts(cohorts_to_merge: list[int], password_hash: str):
    """دمج المخرجات المعزولة للأجيال المعتمدة من مجلدات by_cohort/<cohort>/ في المجلد الرئيسي."""
    merged_opt_dir = OUTPUT_DIR / "students_optimizer_json"
    merged_opt_dir.mkdir(parents=True, exist_ok=True)
    for old_f in merged_opt_dir.glob("*.json"):
        old_f.unlink()

    all_ai_students = []
    all_backend_students = []
    all_backend_enrollments = []
    all_csv_rows = []
    csv_headers: list[str] = []

    for c in sorted(cohorts_to_merge):
        c_dir = OUTPUT_DIR / "by_cohort" / str(c)
        if not c_dir.exists():
            raise SystemExit(f"مجلد الجيل {c} غير موجود بعد في {c_dir}")
        for jf in sorted((c_dir / "students_optimizer_json").glob("*.json")):
            (merged_opt_dir / jf.name).write_text(jf.read_text(encoding="utf-8"), encoding="utf-8")

        ai_c = json.loads((c_dir / "students_ai_timeline.json").read_text(encoding="utf-8"))
        all_ai_students.extend(ai_c["students"])

        bk_c = json.loads((c_dir / "students_backend.json").read_text(encoding="utf-8"))
        all_backend_students.extend(bk_c["students"])
        all_backend_enrollments.extend(bk_c["enrollments"])

        with (c_dir / "students_summary.csv").open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames and len(reader.fieldnames) > len(csv_headers):
                csv_headers = list(reader.fieldnames)
            all_csv_rows.extend(list(reader))

    (OUTPUT_DIR / "students_ai_timeline.json").write_text(
        json.dumps(
            {
                "currentSemester": f"{CONFIG['CURRENT_ACADEMIC_YEAR']} {CONFIG['CURRENT_TERM']}",
                "totalStudents": len(all_ai_students),
                "students": all_ai_students,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (OUTPUT_DIR / "students_backend.json").write_text(
        json.dumps(
            {
                "defaultPassword": CONFIG["DEFAULT_PASSWORD"],
                "passwordHash": password_hash,
                "students": all_backend_students,
                "enrollments": all_backend_enrollments,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with (OUTPUT_DIR / "students_summary.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_headers)
        writer.writeheader()
        for row in all_csv_rows:
            writer.writerow({k: row.get(k, "") for k in csv_headers})

    print(f"✅ تم الدمج النهائي بنجاح لـ {len(all_backend_students)} طالباً ({len(all_backend_enrollments)} سجل تسجيل).")


def main():
    parser = argparse.ArgumentParser(description="توليد وفحص بيانات طلاب Masar على مراحل معزولة.")
    parser.add_argument("--cohorts", "--cohort", dest="cohorts", type=int, nargs="+", default=[2005])
    parser.add_argument("--full-plan-test", action="store_true")
    parser.add_argument("--merge-all", action="store_true", help="دمج كل الأجيال المحفوظة وحساب لوحة الشرف الكلية")
    args = parser.parse_args()

    if CONFIG.get("DEFAULT_PASSWORD") == "Masar@123" and CONFIG.get("DEFAULT_PASSWORD_HASH"):
        password_hash = CONFIG["DEFAULT_PASSWORD_HASH"]
    else:
        password_hash = compute_bcryptjs_hash(CONFIG["DEFAULT_PASSWORD"], CONFIG["BCRYPT_ROUNDS"])

    if args.merge_all:
        merge_saved_cohorts(sorted(CONFIG["COHORTS"].keys()), password_hash)
        return

    invalid = [c for c in args.cohorts if c not in CONFIG["COHORTS"]]
    if invalid:
        raise SystemExit(f"أجيال غير معروفة في CONFIG: {invalid}")

    target_dir = (
        OUTPUT_DIR / "by_cohort" / str(args.cohorts[0])
        if len(args.cohorts) == 1
        else OUTPUT_DIR
    )

    students, table, analyzers = generate_cohorts(args.cohorts, password_hash)
    paths = save_outputs(students, password_hash, target_dir, include_honor_board=False, table=table)
    run_automated_tests(
        students,
        table,
        analyzers,
        password_hash,
        target_dir,
        full_plan_test=args.full_plan_test,
    )

    print("\n🔐 كلمة المرور الافتراضية الموحّدة للباكاند:")
    print(f"   • النص الأصلي (DEFAULT_PASSWORD): {CONFIG['DEFAULT_PASSWORD']}")
    print(f"   • الهاش الموحّد (passwordHash)  : {password_hash}")
    print(f"\n📁 الملفات الناتجة المعزولة في ({target_dir}):")
    print(f"   1) لتشغيل student_optimizer  : {paths['opt_dir']}")
    print(f"   2) لطالب AI (التسلسل الزمني) : {paths['ai_timeline']}")
    print(f"   3) لطالب الباكاند (Prisma)   : {paths['backend_json']}")
    print(f"   4) للمعاينة في Excel         : {paths['csv']}")


if __name__ == "__main__":
    main()
