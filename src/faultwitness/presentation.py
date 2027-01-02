"""Static reports. Treat source, paths, IDs and exceptions as untrusted text."""

import base64
import hashlib
import re
from collections import Counter
from html import escape


def h(text):
    return escape(str(text))


def score(data):
    return f"{data['score']:.1f}%" if data["score"] is not None else "нет данных"


def repeat(data, row):
    return (
        f"faultwitness scan . --only {row['id']} --mode {data['mode']} "
        f"--adapter {data['adapter']} --no-cache"
    )


def suggestion(row):
    op = row["operator"]
    if op == "boundary":
        for line in row["diff"].splitlines():
            if line.startswith("-") and not line.startswith("---") and row["before"] in line:
                match = re.search(r"(\w+)\s*[<>]=?\s*(-?\d+(?:\.\d+)?)", line)
                if match:
                    return f"Проверьте {match[1]} = {match[2]} и ближайшие значения по обе стороны."
        return "Проверьте равенство на границе и соседние значения."
    return {
        "default": "Сравните вызов без аргумента и с явно переданным значением.",
        "index": "Проверьте первый и последний элементы, а также пустую коллекцию.",
        "slice": "Сравните длину и крайние элементы результата среза.",
        "logic": "Проверьте обе комбинации с разными значениями операндов.",
        "return": "Проверьте значение и тип результата, в том числе отличие от None.",
        "exception": "Проверьте допустимый вход и ожидаемый тип исключения на неверном входе.",
        "membership": "Проверьте коллекцию с элементом и без него.",
        "arithmetic": "Проверьте ненулевое смещение обоих знаков.",
    }.get(op, "Сравните поведение на двух входах, для которых эта замена даёт разные результаты.")


def markdown(data):
    lines = [
        "# FaultWitness",
        "",
        f"Run {data['run_id']} · {data['mode']} · {data['adapter']}",
        f"Score {score(data)} · {data['eligible']}/{len(data['rows'])} assessed · exit {data['exit']}",
        f"Partial {data['partial']} · cached {data['cached']} · source run {data['origin']}",
        "",
        "    " + h(data["problem"] or data["counts"]),
    ]
    if "planned" in data:
        lines[3] = (
            f"Score {score(data)} | {data['eligible']}/{data['planned']} assessed | exit {data['exit']}"
        )
        lines += [
            "",
            f"Mutation attempts: {data['attempted']}/{data['planned']}; "
            f"unattempted: {data['unattempted']}; observation phases: {data['phase_count']}",
        ]
        if data["preflight"]:
            lines += ["", "Preflight blocked: no mutation trials were attempted."]
    for row in data["rows"]:
        lines += [
            "",
            f"## {row['verdict']} · {row['id']}",
            "",
            "    " + h(f"{row['file']}:{row['line']} / {row['function']}"),
            "    " + h(row["reason"]),
            "    " + h(suggestion(row)),
            "    " + repeat(data, row),
            "",
        ] + ["    " + h(s) for s in row["diff"].splitlines()]
    return "\n".join(lines) + "\n"


def badge(name):
    return f'<span class="tag {h(name)}">{h(name)}</span>'


REASONS = {
    "identical direct assertion in selected and full runs": "То же утверждение сработало в отдельном и полном запусках. Оба контроля прошли.",
    "complete suite passed with unchanged test outcomes and controls": "Полный набор прошёл. Результаты всех тестов совпали с исходными и восстановленными.",
    "matching full-suite failures with passing controls": "Полный набор дважды обнаружил изменение. Оба контроля прошли.",
    "outcomes, failure sites or complete message hashes differ": "Между раундами различаются результаты, места исключений или полные сообщения.",
    "no passing test visited the source lines": "Ни один проходящий тест не выполнил эти строки.",
    "quick preview, no restored control or repeat": "Быстрая проверка без восстановления и повтора.",
    "worker did not return usable evidence": "Исполнитель не вернул пригодных данных.",
    "invalid original control": "Сначала исправьте сбои исходного набора.",
    "selected and full suite disagree": "Выбранные тесты дали другие результаты в полном наборе.",
    "failure without reproducible test evidence or changed subtests": "Недостаточно данных для подтверждения обнаружения.",
}


def details(data, row):
    file = h(row["file"])
    change = "".join(
        f'<span class="{"plus" if line.startswith("+") else "minus" if line.startswith("-") else "ctx"}">'
        f"{h(line)}</span>"
        for line in row["diff"].splitlines()
    )
    phases = []
    for item in row["observations"]:
        errors = []
        for failure in item["failures"]:
            site = failure["site"]
            where = (
                f"{site['file']}:{site['span'][0]} · {site['method']}"
                if site
                else str(failure["location"] or "")
            )
            errors.append(
                h(f"{failure['test']} · {failure['type']} · {failure['phase']} · {where}")
            )
        label = f"{item['round']} · {item['phase']} · {item['scope']} · exit {item['exit']}"
        phases.append(f"<li>{h(label)} · {item['seconds']:.3f} s <b>{'<br>'.join(errors)}</b></li>")
    pairs = "".join(f"<li>{h(p['test'])} · {h(p['verdict'])}</li>" for p in row["pairs"])
    command = repeat(data, row)
    return f"""<details class="case" id="m{row["id"]}" data-file="{file}" data-fn="{h(row["function"])}"
        data-status="{row["verdict"]}" data-time="{row["seconds"]}" data-line="{row["line"]}">
    <summary>{badge(row["verdict"])}<span><b>{file}:{row["line"]}</b>
    <small>{h(row["function"])} · {row["operator"]}</small></span>
    <code>{h(row["before"])} → {h(row["after"])}</code><span>{row["seconds"]:.2f} s</span></summary>
    <div class="info"><p><strong>{h(REASONS.get(row["reason"], row["reason"]))}</strong> · {h(row["scope"])}</p>
    <pre>{change}</pre><p class="tip">{h(suggestion(row))} {h(row.get("annotation", ""))} {h(row.get("hint", ""))}</p>
    <h3>Тесты</h3><ul>{pairs or h(", ".join(row["selected"]) or "Нет выбранных тестов")}</ul>
    <h3>Наблюдения</h3><ol>{"".join(phases) or "Фазы не запускались"}</ol>
    <h3>Повтор из корня проекта</h3><code class="cmd">{command}</code>
    </div></details>"""


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f2f5f8;color:#14243a;font:15px/1.55 system-ui,sans-serif}
main,header>div{max-width:1160px;margin:auto;padding:20px 30px}
header{background:#102638;color:#fff;border-top:4px solid #43d5b0}
header>div,.bar,nav,summary,.stats{display:flex;align-items:center;gap:14px}
header>div{justify-content:space-between}header b{font-size:21px;letter-spacing:-.7px}
a{color:#86e3cf;text-decoration:underline;text-underline-offset:4px}
h1{font-size:29px;letter-spacing:-1px;margin:6px 0}h3{font-size:15px}
.meta,small{display:block;color:#546881;font-size:13px;overflow-wrap:anywhere}
.stats{align-items:stretch;margin:20px 0}.stats>div{background:white;border:1px solid #d5dee6;
padding:14px 20px;flex:1;border-radius:12px}.stats b{font-size:26px;display:block}
.stats div:first-child{background:#153853;color:white}.stats div:nth-child(3){border-bottom:3px solid #d18725}
.bar{margin:16px 0;gap:9px;flex-wrap:wrap}
input,select{font:inherit;background:white;padding:9px;border:1px solid #aebdcb;border-radius:7px;
color:#19334b;min-width:0;max-width:235px}input{flex:1;min-width:165px}
:focus-visible{outline:3px solid #03766b;outline-offset:3px}
details{border:1px solid #d5dee6;border-radius:9px;background:white;margin:8px 0;overflow-wrap:anywhere}
summary{padding:14px;cursor:pointer}summary:hover{background:#e8f4f4}
summary:before{content:'+';color:#245673;font-size:18px}details[open]>summary:before{content:'−'}
.case summary{display:grid;grid-template-columns:16px 150px minmax(0,1.3fr) minmax(0,1fr) 74px}
summary code{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tag{background:#e3eaf3;font:600 12px monospace;border-radius:6px;padding:6px 9px;width:fit-content}
.CAUGHT,.KILLED{background:#d7f3e7;color:#005947}.SURVIVED{background:#ffebc5;color:#804305}
.FLAKY,.TIMEOUT,.BASELINE_FAIL,.RUNNER_ERROR,.RESTORE_FAIL{background:#fde6e6;color:#942829}
.info{padding:0 24px 20px}pre{padding:16px 0;background:#102638;color:#d0dbe7;overflow:auto;
font:14px/1.7 Consolas,monospace;border-radius:9px}pre span{display:block;width:max-content;min-width:100%;min-height:1.7em;padding:0 15px}
.plus{color:#a7f8d3;background:#163e40}.minus{color:#ffbdb2;background:#492f40}
.tip,.warn{background:#e1f3f1;border-left:4px solid #167368;padding:12px}.warn{background:#fff1cf;border-color:#c4771b}
.cmd{display:block;padding:13px;background:#eff4fa;border-radius:6px;user-select:all}
table{width:100%;border-collapse:collapse;table-layout:fixed}td,th{text-align:left;padding:7px;border-bottom:1px solid #eee}
[hidden]{display:none!important}@media(max-width:720px){main,header>div{padding:14px}.stats{display:grid;
grid-template-columns:1fr 1fr}.stats>div{padding:10px}.stats b{font-size:19px}
.case summary{grid-template-columns:12px 1fr}.case summary>*{grid-column:2}
header>div,nav{flex-wrap:wrap}.bar>*{max-width:100%}}
"""
SCRIPT = """
const get=id=>document.getElementById(id);
const items=[...document.querySelectorAll('.case')];
function apply(){
 const query=get('search').value.toLowerCase(), key=get('sort').value;
 items.sort((a,b)=>key==='time'?b.dataset.time-a.dataset.time:
 key==='line'?a.dataset.line-b.dataset.line:a.dataset[key].localeCompare(b.dataset[key]));
 let count=0;
 for(const el of items){
   el.hidden=!(el.textContent.toLowerCase().includes(query)&&
    ['status','file','fn'].every(k=>!get(k).value||get(k).value===el.dataset[k]));
   if(!el.hidden)count++;
   get('list').append(el);
 }
 get('found').textContent=count+' / '+items.length;
}
document.querySelectorAll('input,select').forEach(el=>el.addEventListener('input',apply));
apply();
"""


def selector(rows, key, label, field=None):
    counts = Counter(r[field or key] for r in rows)
    options = "".join(
        f'<option value="{h(k)}">{h(k)} ({v})</option>' for k, v in sorted(counts.items())
    )
    return f'<select id="{key}" aria-label="{label}"><option value="">{label}</option>{options}</select>'


def html(data):
    rows = data["rows"]
    warnings = []
    if data["partial"]:
        warnings.append("Неполная оценка. В расчёт входят только CAUGHT, KILLED и SURVIVED.")
    if data["mode"] == "quick":
        warnings.append("Предварительный запуск без подтверждающих повторов.")
    if data["cached"]:
        warnings.append("Повторно использованы наблюдения запуска " + data["origin"] + ".")
    if data["problem"]:
        warnings.append(data["problem"] + ". Проверьте импорты, зависимости и выбор адаптера.")
    if not rows and not data.get("preflight"):
        warnings.append("Нет применимых замен. Проверьте исходники и исключения.")
    if "planned" in data:
        warnings.append(
            f"Mutation attempts: {data['attempted']}/{data['planned']}; "
            f"unattempted: {data['unattempted']}; observation phases: {data['phase_count']}."
        )
        if data["preflight"]:
            warnings.append("Preflight blocked: no mutation trials were attempted.")
    notice = "".join(f'<p class="warn">{h(x)}</p>' for x in warnings)
    stats = [
        ("Mutation score", score(data)),
        ("Обнаружено", data["detected"]),
        ("Выжило", data["counts"].get("SURVIVED", 0)),
        ("Без покрытия", data["counts"].get("UNCOVERED", 0)),
        ("Оценено", f"{data['eligible']} / {data.get('planned', len(rows))}"),
    ]
    metrics = "".join(f"<div>{k}<b>{v}</b></div>" for k, v in stats)
    cases = "".join(details(data, r) for r in rows)
    tests = "".join(
        f"<tr><td>{h(t['id'])}</td><td>{h(t['status'])}</td>"
        f"<td>{'OK' if t['trace'] else '?'}</td><td>{t['seconds']:.3f} s</td></tr>"
        for t in data["tests"]
    )
    uncovered = ", ".join(h(f"{p}:{n}") for p, n in data["uncovered"])
    omitted = "".join(
        f"<li>{h(x['file'])} · byte {x['start']} · {h(x['reason'])}</li>" for x in data["skipped"]
    )
    token = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{token}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FaultWitness · {data["run_id"][:8]}</title><style>{STYLE}</style></head>
<body><header><div><b>FaultWitness</b><nav><a href="report.json">JSON</a>
<a href="report.md">Markdown</a></nav></div></header>
<main><h1>Проверка тестов</h1><div class="meta">{data["adapter"]} · {data["mode"]} ·
exit {data["exit"]} · {data["run_id"]}</div>
<div class="stats">{metrics}</div>{notice}
<details><summary>Исходные тесты ({len(data["tests"])})</summary><div class="info">
<table><tr><th>ID</th><th>Исход</th><th>Трасса</th><th>Время</th></tr>{tests}</table></div></details>
<details><summary>Пропуски и ограничения анализа</summary><div class="info">
<p>Строки замен без покрытия · {uncovered or "нет"}</p><p>Наблюдение строки не доказывает
вычисление каждого операнда. Потоки и дочерние процессы могут быть невидимы. Возможны эквивалентные
замены. Два повтора не исключают редкий сбой. При повторе сохраните пользовательские исключения и тайм-аут.</p>
<p>Отфильтровано · {len(data["skipped"])}</p><ul>{omitted}</ul></div></details>
<h2>Замены <small id="found" aria-live="polite"></small></h2>
<div class="bar"><input id="search" type="search" aria-label="Поиск" placeholder="Тест, строка, ID…">
{selector(rows, "status", "Все исходы", "verdict")}{selector(rows, "file", "Все файлы")}
{selector(rows, "fn", "Все функции", "function")}
<select id="sort" aria-label="Сортировка"><option value="file">По файлу</option>
<option value="line">По строке</option><option value="time">Сначала долгие</option>
<option value="status">По исходу</option></select></div>
<section id="list">{cases}</section>
<p class="meta">Перед передачей проверьте фрагменты кода и ID. Каталог private содержит исходники.
Контрольные суммы проверяют согласованность, авторство ими не подтверждается.</p></main>
<script>{SCRIPT}</script></body></html>"""
