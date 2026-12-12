"""Generate Arabic and English run guides from an archived Massar input/result pair."""
import argparse
import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def guide(data, result, arabic):
    def label(en, ar):
        return ar if arabic else en

    metadata = result['run_metadata']
    plan = result.get('section_plan', {})
    projection = data.get('enrollment_projection', {})
    title = label('Massar scheduling report', 'تقرير مسار للجدولة')
    fields = [
        (label('Run (UTC)', 'تاريخ التشغيل'), metadata['generated_at']),
        (label('Solver status', 'حالة الحل'), result['status']),
        (label('Estimated students', 'عدد الطلبة التقديري'), projection.get('estimated_students', '—')),
        (label('Degree-plan semesters', 'عدد فصول الخطة'), data.get('enrollment_generation', {}).get('plan_semesters', '—')),
        (label('Scheduled teaching sections', 'الشعب ذات اللقاءات'), plan.get('opened_sections',len(result['assignments']))),
        (label('Section lower bound', 'الحد الأدنى لعدد الشعب'), result.get('required_sections_lower_bound','—')),
        (label('Minimum proven', 'إثبات أقل عدد من الشعب'), label('Yes','نعم') if plan.get('minimum_proven') else label('No','لا')),
        (label('Teacher constraints', 'قيود المدرسين'), label('Enabled','مفعلة') if data['teachers_enabled'] else label('Disabled','معطلة')),
        (label('Modeled violations', 'مخالفات القيود الممثلة'), (result.get('validation') or {}).get('hard_rule_violations','—')),
    ]
    rows = ''.join(f'<tr><th>{key}</th><td>{html.escape(str(value))}</td></tr>' for key,value in fields)
    issues = ''.join(f'<li><bdi>{html.escape(i["code"])}</bdi> ({i["count"]})</li>'
                     for i in result.get('data_quality', {}).get('issues', []))
    advice = label('Verify registrations, room inventory, staff availability and external meetings with the responsible departments before official release.',
                   'قبل نشر الجدول الرسمي، تحقّق من التسجيلات وسعات القاعات وتفرغ المدرسين ومواعيد الأقسام الأخرى.')
    lang, direction = ('ar','rtl') if arabic else ('en','ltr')
    return f'''<!doctype html><html lang="{lang}" dir="{direction}"><head><meta charset="utf-8">
<title>{title}</title><style>body {{font-family:sans-serif;margin:2em}} th,td {{padding:.35em .8em;border-bottom:1px solid #bbb;text-align:start}}</style></head>
<body><h1>{title}</h1><table>{rows}</table><h2>{label("Data quality","جودة البيانات")}</h2>
<ul>{issues}</ul><p>{advice}</p></body></html>'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path, help='Published run directory')
    parser.add_argument('--output', default=ROOT/'extra information'/'docs', type=Path)
    args = parser.parse_args()
    data = json.loads((args.run/'input_snapshot.json').read_text())
    result = json.loads((args.run/'result.json').read_text())
    digest = hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    if digest != result['run_metadata']['input_sha256']:
        parser.error('Input snapshot differs from the fingerprint in result.json.')
    args.output.mkdir(exist_ok=True, parents=True)
    for suffix in ('EN','AR'):
        (args.output/f'Massar_Optimizer_V2_{suffix}.html').write_text(guide(data,result,suffix=='AR'),encoding='utf-8')


if __name__ == '__main__':
    main()
